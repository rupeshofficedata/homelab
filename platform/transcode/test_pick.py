"""Tests for pick.py (run: cd platform/transcode && python3 -m unittest -v test_pick)."""
import io
import json
import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone

import pick

SINCE = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def movie(mid=1, size=20e9, added=None, runtime=120, title="Eternals", year=2021, res="3840x2160", rt="2:00:00"):
    return {"id": mid, "title": title, "year": year, "runtime": runtime, "hasFile": True,
            "path": f"/data/media/movies/{title} ({year})",
            "movieFile": {"size": int(size), "dateAdded": iso(added or SINCE + timedelta(hours=1)),
                          "relativePath": f"{title} ({year}).mkv",
                          "mediaInfo": {"runTime": rt, "resolution": res}}}


def epfile(fid=5, size=7e9, added=None, rt="1:00:00", eps=(50,), series="Show", season=1):
    return {"id": fid, "seriesId": 9, "seasonNumber": season, "size": int(size),
            "dateAdded": iso(added or SINCE + timedelta(hours=1)),
            "path": f"/data/media/tv/{series}/Season {season:02d}/{series} - S01E0{fid}.mkv",
            "mediaInfo": {"runTime": rt, "resolution": "1920x1080"},
            "episodeIds": list(eps), "seriesTitle": series}


def cands(movies=(), files=(), states=None):
    return pick.candidates(list(movies), list(files), SINCE, states or {})


class Candidates(unittest.TestCase):
    def test_movie_over_13gb_picked(self):
        c = cands([movie(size=13.1e9)])
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0]["key"], "movie-1")
        self.assertEqual(c[0]["target_gb"], 11)
        self.assertEqual(c[0]["path"], "/srv/homelab/data/media/movies/Eternals (2021)/Eternals (2021).mkv")
        self.assertEqual(c[0]["height"], 2160)

    def test_movie_at_13gb_not_picked(self):
        self.assertEqual(cands([movie(size=13e9)]), [])

    def test_movie_without_file_skipped(self):
        m = movie(); m["hasFile"] = False
        self.assertEqual(cands([m]), [])

    def test_episode_ratio_threshold(self):
        c = cands(files=[epfile(size=6.6e9, rt="1:00:00")])
        self.assertEqual(c[0]["key"], "episode-50")
        self.assertAlmostEqual(c[0]["target_gb"], 5.5)
        self.assertEqual(cands(files=[epfile(size=6.4e9, rt="1:00:00")]), [])
        c = cands(files=[epfile(size=5.0e9, rt="45:00")])
        self.assertAlmostEqual(c[0]["target_gb"], 4.125)
        self.assertAlmostEqual(c[0]["runtime_min"], 45)

    def test_episode_unknown_runtime_skipped(self):
        self.assertEqual(cands(files=[epfile(size=50e9, rt="")]), [])
        f = epfile(size=50e9); f["mediaInfo"] = {}
        self.assertEqual(cands(files=[f]), [])

    def test_multi_episode_file_key_uses_first_episode(self):
        c = cands(files=[epfile(size=14e9, rt="2:00:00", eps=(60, 61))])
        self.assertEqual(c[0]["key"], "episode-60")
        self.assertEqual(c[0]["episode_ids"], [60, 61])

    def test_before_since_skipped(self):
        self.assertEqual(cands([movie(added=SINCE - timedelta(minutes=1))]), [])
        self.assertEqual(cands(files=[epfile(added=SINCE - timedelta(minutes=1))]), [])

    def test_done_failed_converting_skipped(self):
        for st in ("done", "failed", "converting", "paused", "waiting", "swap"):
            self.assertEqual(cands([movie()], states={"movie-1": {"status": st}}), [], st)
        self.assertEqual(len(cands([movie()], states={"movie-1": {"status": "queued"}})), 1)

    def test_oldest_request_first(self):
        a = movie(mid=1, added=SINCE + timedelta(hours=3))
        b = movie(mid=2, added=SINCE + timedelta(hours=1), title="B")
        e = epfile(added=SINCE + timedelta(hours=2), size=9e9)
        self.assertEqual([c["key"] for c in cands([a, b], [e])], ["movie-2", "episode-50", "movie-1"])

    def test_archive_dir_names(self):
        self.assertEqual(cands([movie()])[0]["archive_dir"],
                         "/srv/drive/4tb-archive/movies-oversize/Eternals (2021)")
        self.assertEqual(cands(files=[epfile(series="Black Clover", season=2)])[0]["archive_dir"],
                         "/srv/drive/4tb-archive/tv-oversize/Black Clover/Season 02")

    def test_runtime_parse(self):
        self.assertEqual(pick.runtime_min("1:33:49"), 93 + 49 / 60)
        self.assertEqual(pick.runtime_min("44:12"), 44.2)
        self.assertIsNone(pick.runtime_min(""))
        self.assertIsNone(pick.runtime_min("0:00:00"))
        self.assertIsNone(pick.runtime_min(None))


class States(unittest.TestCase):
    def test_state_write_is_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            pick.write_state(d, "movie-1", status="queued")
            stop = threading.Event()
            bad = []

            def reader():
                while not stop.is_set():
                    try:
                        with open(os.path.join(d, "movie-1.json")) as f:
                            json.load(f)
                    except ValueError:
                        bad.append(1)

            t = threading.Thread(target=reader)
            t.start()
            for i in range(300):
                pick.write_state(d, "movie-1", status="converting", progress=i / 3)
            stop.set(); t.join()
            self.assertEqual(bad, [])
            self.assertEqual([f for f in os.listdir(d) if f.endswith(".tmp")], [])

    def test_write_state_merges(self):
        with tempfile.TemporaryDirectory() as d:
            pick.write_state(d, "movie-1", status="converting", progress=40, eta="2026-12-20T20:00:00+05:30")
            pick.write_state(d, "movie-1", status="paused")
            st = json.load(open(os.path.join(d, "movie-1.json")))
        self.assertEqual((st["key"], st["status"], st["progress"]), ("movie-1", "paused", 40))
        self.assertIn("updated", st)

    def test_reset_stale_after_crash(self):
        # the queue holds the lock, so anything still "converting" is left over from a crash or reboot
        with tempfile.TemporaryDirectory() as d:
            for k, st in (("movie-1", "converting"), ("movie-2", "paused"), ("movie-3", "waiting"),
                          ("movie-4", "queued"), ("movie-5", "done"), ("movie-6", "failed"), ("movie-7", "swap")):
                pick.write_state(d, k, status=st, progress=50)
            self.assertEqual(sorted(pick.reset_stale(d)), ["movie-1", "movie-2", "movie-3"])
            got = {k: v["status"] for k, v in pick.read_states(d).items()}
        self.assertEqual(got, {"movie-1": "queued", "movie-2": "queued", "movie-3": "queued", "movie-4": "queued",
                               "movie-5": "done", "movie-6": "failed", "movie-7": "swap"})

    def test_status_of(self):
        with tempfile.TemporaryDirectory() as d:
            pick.write_state(d, "movie-1", status="swap")
            self.assertEqual(pick.status_of(d, "movie-1"), "swap")
            self.assertEqual(pick.status_of(d, "movie-9"), "")

    def test_update_speed_rolling(self):
        with tempfile.TemporaryDirectory() as d:
            pick.update_speed(d, 2160, runtime_min=150, elapsed_min=50)   # measured 3.0 vs default 1.5
            sp = json.load(open(os.path.join(d, "speed.json")))
        self.assertAlmostEqual(sp["2160"], 0.7 * 1.5 + 0.3 * 3.0)
        self.assertEqual(sp["1080"], 4.0)


class Progress(unittest.TestCase):
    def test_progress_writes_percent_and_eta(self):
        with tempfile.TemporaryDirectory() as d:
            clock = iter([0, 600]).__next__   # second frame 10 minutes after the first
            lines = io.StringIO("== encode on GPU\nframe=1 time=00:00:01.00 speed=1x\n"
                                "frame=2 time=00:15:00.00 speed=1.5x\nENCODE_DONE v\n")
            out = io.StringIO()
            pick.follow_progress(lines, out, d, "movie-1", duration_s=3600, clock=clock, every_s=0)
            st = json.load(open(os.path.join(d, "movie-1.json")))
        self.assertEqual(st["status"], "converting")
        self.assertAlmostEqual(st["progress"], 25.0)
        self.assertIsNotNone(st["eta"])   # 15 min encoded in 10 min -> 30 more min
        self.assertIn("ENCODE_DONE", out.getvalue())

    def test_progress_rate_ignores_time_before_encode(self):
        # 300 s of metadata reading before the first frame must not slow the estimate
        with tempfile.TemporaryDirectory() as d:
            clock = iter([300, 900]).__next__
            lines = io.StringIO("frame=1 time=00:00:00.04 x\nframe=2 time=00:15:00.00 x\n")
            pick.follow_progress(lines, io.StringIO(), d, "movie-1", duration_s=3600, clock=clock, every_s=0)
            st = json.load(open(os.path.join(d, "movie-1.json")))
        eta = pick.parse_time(st["eta"])
        # 900 s of video in 600 s -> rate 1.5 -> 2700 s left = 1800 s, plus 600 s finish
        left = (eta - datetime.now(pick.IST)).total_seconds()
        self.assertAlmostEqual(left, 2400, delta=30)

    def test_parse_time(self):
        self.assertEqual(pick.ffmpeg_time("frame=9 time=01:02:03.50 bitrate"), 3723.5)
        self.assertIsNone(pick.ffmpeg_time("no time here"))


if __name__ == "__main__":
    unittest.main()
