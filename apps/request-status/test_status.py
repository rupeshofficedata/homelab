"""Tests for status.py (run: cd apps/request-status && python3 -m unittest -v test_status)."""
import json
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import status

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 20, 18, 0, tzinfo=IST)  # Sunday 6 pm


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def req(rid=1, status_=2, kind="movie", tmdb=100, tvdb=None, who="Shreya Kumar", created=None,
        media_status=3, seasons=()):
    return {"id": rid, "status": status_, "type": kind,
            "createdAt": iso(created or NOW - timedelta(hours=2)),
            "requestedBy": {"displayName": who},
            "media": {"tmdbId": tmdb, "tvdbId": tvdb, "status": media_status,
                      "updatedAt": iso(NOW - timedelta(hours=1))},
            "seasons": [{"seasonNumber": s} for s in seasons]}


def movie(mid=10, tmdb=100, title="Eternals", year=2021, runtime=120, file=None):
    m = {"id": mid, "tmdbId": tmdb, "title": title, "year": year, "runtime": runtime,
         "hasFile": file is not None}
    if file is not None:
        m["movieFile"] = file
    return m


def mfile(size=10.9e9, added=None, dr="HDR10Plus", res="3840x2160", langs="eng/hin"):
    return {"size": int(size), "dateAdded": iso(added or NOW - timedelta(hours=1)),
            "mediaInfo": {"videoDynamicRangeType": dr, "resolution": res, "audioLanguages": langs}}


def mqueue(mid=10, size=8e9, left=2e9, eta=None, res=2160):
    q = {"movieId": mid, "size": int(size), "sizeleft": int(left),
         "quality": {"quality": {"resolution": res}},
         "languages": [{"name": "English"}, {"name": "Hindi"}]}
    if eta is not None:
        q["estimatedCompletionTime"] = iso(eta)
    return q


def build(requests, movies=(), rqueue=(), series=(), squeue=(), episodes=None, states=None):
    return status.build_items(list(requests), list(movies), list(rqueue), list(series), list(squeue),
                              episodes or {}, states or {}, NOW)


class BuildItems(unittest.TestCase):
    def test_pending_request_waiting_for_approval(self):
        items = build([req(status_=1, media_status=2)])
        self.assertEqual(items[0]["step"], "Waiting for approval")
        self.assertIsNone(items[0]["eta"])

    def test_approved_not_in_radarr_is_searching(self):
        items = build([req()])
        self.assertEqual(items[0]["step"], "Searching")
        self.assertEqual(items[0]["eta_text"], "not known yet — still looking")
        self.assertIsNone(items[0]["file"])

    def test_approved_in_radarr_no_queue_is_searching(self):
        items = build([req()], movies=[movie()])
        self.assertEqual(items[0]["step"], "Searching")

    def test_downloading_uses_queue_eta_and_progress(self):
        eta = NOW + timedelta(hours=1)
        items = build([req()], movies=[movie()], rqueue=[mqueue(eta=eta)])
        it = items[0]
        self.assertEqual(it["step"], "Downloading")
        self.assertAlmostEqual(it["progress"], 75.0)
        self.assertEqual(it["eta"], eta)
        self.assertFalse(it["converting"])
        self.assertEqual(it["file"], "4K · 8.0 GB · English + Hindi")

    def test_oversized_download_adds_convert_time(self):
        eta = NOW + timedelta(hours=1)
        items = build([req()], movies=[movie(runtime=120)], rqueue=[mqueue(size=16e9, eta=eta)])
        # 120 min of 4K at 1.5x real time = 80 min, plus 10 min to finish
        self.assertEqual(items[0]["eta"], eta + timedelta(minutes=90))
        self.assertTrue(items[0]["will_convert"])

    def test_converting_state_shows_ready_and_shrinking(self):
        states = {"movie-10": {"key": "movie-10", "status": "converting", "progress": 40,
                               "eta": iso(NOW + timedelta(minutes=30))}}
        items = build([req(media_status=5)], movies=[movie(file=mfile(size=20e9))], states=states)
        it = items[0]
        self.assertEqual(it["step"], "Ready to watch")
        self.assertTrue(it["converting"])
        self.assertIn("being made smaller in background", it["eta_text"])
        self.assertEqual(it["progress"], 40)

    def test_paused_state_text(self):
        states = {"movie-10": {"key": "movie-10", "status": "paused", "progress": 40, "eta": None}}
        items = build([req(media_status=5)], movies=[movie(file=mfile(size=20e9))], states=states)
        self.assertIn("paused — GPU busy, continues by itself", items[0]["eta_text"])

    def test_ready_within_7_days_shown_older_hidden(self):
        new = build([req(media_status=5)], movies=[movie(file=mfile(added=NOW - timedelta(days=6)))])
        old = build([req(media_status=5)], movies=[movie(file=mfile(added=NOW - timedelta(days=8)))])
        self.assertEqual(new[0]["step"], "Ready to watch")
        self.assertEqual(new[0]["eta_text"], "ready now")
        self.assertEqual(old, [])

    def test_declined_hidden(self):
        self.assertEqual(build([req(status_=3)]), [])
        self.assertEqual(build([req(media_status=7)]), [])
        self.assertEqual(build([req(media_status=6)]), [])

    def test_unknown_runtime_no_convert_estimate(self):
        eta = NOW + timedelta(hours=1)
        items = build([req()], movies=[movie(runtime=0)], rqueue=[mqueue(size=16e9, eta=eta)])
        self.assertTrue(items[0]["will_convert"])      # movies: size alone decides
        self.assertIsNone(items[0]["eta"])
        self.assertEqual(items[0]["eta_text"], "not known yet — still downloading")

    def test_stalled_download_has_no_eta(self):
        items = build([req()], movies=[movie()], rqueue=[mqueue(eta=None)])
        self.assertEqual(items[0]["step"], "Downloading")
        self.assertIsNone(items[0]["eta"])
        self.assertEqual(items[0]["eta_text"], "not known yet — still downloading")

    def test_requester_first_name_only(self):
        self.assertEqual(build([req(who="Shreya Kumar")])[0]["requester"], "Shreya")

    def test_newest_first_active_before_ready(self):
        a = req(rid=1, tmdb=100, created=NOW - timedelta(hours=5))
        b = req(rid=2, tmdb=200, created=NOW - timedelta(hours=1))
        c = req(rid=3, tmdb=300, created=NOW - timedelta(minutes=5), media_status=5)
        items = build([a, b, c], movies=[movie(mid=30, tmdb=300, file=mfile())])
        self.assertEqual([i["tmdb"] for i in items], [200, 100, 300])


class TvItems(unittest.TestCase):
    series = [{"id": 40, "tvdbId": 900, "title": "Black Clover", "year": 2017}]

    def eps(self, have):
        return {40: [{"id": 100 + n, "seasonNumber": 2, "episodeNumber": n, "hasFile": n <= have,
                      "monitored": True, "runtime": 24,
                      "airDateUtc": iso(NOW - timedelta(days=30 - n))} for n in range(1, 11)]}

    def test_tv_downloading_counts_episodes(self):
        r = req(kind="tv", tmdb=55, tvdb=900, seasons=[2])
        q = [{"seriesId": 40, "episodeId": 107, "seasonNumber": 2, "size": 1e9, "sizeleft": 5e8,
              "estimatedCompletionTime": iso(NOW + timedelta(minutes=20))}]
        it = build([r], series=self.series, squeue=q, episodes=self.eps(6))[0]
        self.assertEqual(it["step"], "Downloading")
        self.assertEqual(it["detail"], "Season 2 · 6 of 10 episodes")
        self.assertEqual(it["eta"], NOW + timedelta(minutes=20))

    def test_tv_all_files_is_ready(self):
        r = req(kind="tv", tmdb=55, tvdb=900, seasons=[2], media_status=5)
        it = build([r], series=self.series, episodes=self.eps(10))[0]
        self.assertEqual(it["step"], "Ready to watch")

    # Bleach: requested as season 2 (TMDB numbering), but Sonarr (TVDB) downloads it as season 17.
    def renumbered(self, files_in_2=0, monitored_2=False):
        series = [dict(self.series[0], seasons=[
            {"seasonNumber": 0, "monitored": True},
            {"seasonNumber": 2, "monitored": monitored_2, "statistics": {"episodeFileCount": files_in_2}},
            {"seasonNumber": 17, "monitored": True, "statistics": {"episodeFileCount": 3}}])]
        eps = {40: [{"id": 200 + n, "seasonNumber": 17, "hasFile": n <= 3, "monitored": True,
                     "airDateUtc": iso(NOW - timedelta(days=30))} for n in range(1, 6)]
               + [{"id": 300 + n, "seasonNumber": 2, "hasFile": n <= files_in_2, "monitored": monitored_2,
                   "airDateUtc": iso(NOW - timedelta(days=30))} for n in range(1, 6)]}
        q = [{"seriesId": 40, "episodeId": 204, "seasonNumber": 17, "size": 1e9, "sizeleft": 1e9}]
        r = req(kind="tv", tmdb=55, tvdb=900, seasons=[2])
        return build([r], series=series, squeue=q, episodes=eps)[0]

    def test_tv_request_with_other_season_number_follows_sonarr(self):
        it = self.renumbered()
        self.assertEqual(it["step"], "Downloading")
        self.assertEqual(it["detail"], "Season 17 · 3 of 5 episodes")
        self.assertEqual(it["eta_text"], "not known yet — still downloading")

    def test_tv_request_keeps_its_season_when_sonarr_tracks_it_or_has_files(self):
        self.assertEqual(self.renumbered(monitored_2=True)["step"], "Searching")
        self.assertEqual(self.renumbered(files_in_2=2)["step"], "Searching")


class Helpers(unittest.TestCase):
    def test_needs_convert_thresholds(self):
        self.assertFalse(status.needs_convert(13.0e9, 150, "movie"))
        self.assertTrue(status.needs_convert(13.1e9, 150, "movie"))
        self.assertFalse(status.needs_convert(6.4e9, 60, "tv"))
        self.assertTrue(status.needs_convert(6.6e9, 60, "tv"))
        self.assertTrue(status.needs_convert(5.0e9, 45, "tv"))
        self.assertFalse(status.needs_convert(50e9, None, "tv"))
        self.assertFalse(status.needs_convert(50e9, 0, "tv"))

    def test_convert_eta(self):
        speed = {"2160": 1.5, "1080": 4.0}
        self.assertEqual(status.convert_eta(120, 2160, 0, speed, NOW), NOW + timedelta(minutes=90))
        self.assertEqual(status.convert_eta(120, 1080, 30, speed, NOW), NOW + timedelta(minutes=70))

    def test_eta_text_today_tomorrow_unknown(self):
        self.assertEqual(status.eta_text(NOW + timedelta(hours=3, minutes=40), NOW), "≈ today 9:40 pm")
        self.assertEqual(status.eta_text(NOW + timedelta(hours=13, minutes=10), NOW), "≈ tomorrow 7:10 am")
        self.assertEqual(status.eta_text(NOW + timedelta(days=1, hours=1), NOW), "≈ tomorrow 7 pm")
        self.assertEqual(status.eta_text(NOW + timedelta(days=2), NOW), "≈ Tue 6 pm")
        self.assertEqual(status.eta_text(NOW - timedelta(minutes=5), NOW), "≈ any minute now")
        self.assertEqual(status.eta_text(None, NOW), "not known yet — still looking")

    def test_file_text_hdr_and_languages(self):
        mi = {"videoDynamicRangeType": "DV HDR10Plus", "resolution": "3832x1600"}
        self.assertEqual(status.file_text(mi, 8.1e9, ["English", "English"]), "4K DV HDR10+ · 8.1 GB · English")
        mi = {"videoDynamicRangeType": "HDR10", "resolution": "1920x802"}
        self.assertEqual(status.file_text(mi, 7.8e9, ["English", "Hindi"]), "1080p HDR10 · 7.8 GB · English + Hindi")
        self.assertEqual(status.file_text({"videoDynamicRangeType": "HDR10Plus", "resolution": "3840x2160"}, 1e10, []),
                         "4K HDR10+ · 10.0 GB")
        self.assertEqual(status.file_text({"videoDynamicRangeType": "DV", "resolution": "0x1080"}, 2e9, ["Hindi"]),
                         "1080p DV · 2.0 GB · Hindi")

    def test_languages_from_codes(self):
        self.assertEqual(status.lang_names("eng/hin/eng/kor"), ["English", "Hindi", "Korean"])

    def test_read_states_and_corrupt_file_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "movie-1.json"), "w") as f:
                json.dump({"key": "movie-1", "status": "queued"}, f)
            with open(os.path.join(d, "movie-2.json"), "w") as f:
                f.write('{"key": "movie-2", "sta')
            with open(os.path.join(d, "speed.json"), "w") as f:
                json.dump({"2160": 1.4}, f)
            st = status.read_states(d)
        self.assertEqual(set(st), {"movie-1"})

    def test_read_states_missing_dir(self):
        self.assertEqual(status.read_states("/nonexistent/x"), {})

    def test_read_speed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(status.read_speed(d), {"2160": 1.5, "1080": 4.0})
            with open(os.path.join(d, "speed.json"), "w") as f:
                json.dump({"2160": 1.4}, f)
            self.assertEqual(status.read_speed(d), {"2160": 1.4, "1080": 4.0})


class Render(unittest.TestCase):
    def test_render_empty_state(self):
        out = status.render_html([], NOW, NOW, "https://seerr.example")
        self.assertIn("Nothing on the way. Ask for a movie in Seerr.", out)
        self.assertIn('href="https://seerr.example"', out)
        self.assertIn('http-equiv="refresh" content="60"', out)

    def test_render_escapes_titles(self):
        items = build([req()], movies=[movie(title="<b>x</b>")])
        out = status.render_html(items, NOW, NOW, "https://s")
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", out)
        self.assertNotIn("<b>x</b>", out)

    def test_render_steps_and_link(self):
        items = build([req()], movies=[movie()], rqueue=[mqueue(eta=NOW + timedelta(hours=1))])
        out = status.render_html(items, NOW, NOW, "https://s")
        for step in ("Requested", "Downloading", "Ready to watch"):
            self.assertIn(step, out)
        self.assertNotIn("Converting", out)  # only shown when needed
        self.assertIn('href="https://s/movie/100" target="_top"', out)
        self.assertIn("asked by Shreya", out)

    def test_render_converting_step_when_needed(self):
        items = build([req()], movies=[movie()], rqueue=[mqueue(size=16e9, eta=NOW + timedelta(hours=1))])
        self.assertIn("Converting", status.render_html(items, NOW, NOW, "https://s"))

    def test_render_updated_ago(self):
        out = status.render_html([], NOW, NOW - timedelta(minutes=3), "https://s")
        self.assertIn("updated 3 min ago", out)

    def test_text_colours_are_readable_in_light_and_dark(self):
        def lum(h):
            c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
            c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        light, dark = status.CSS.split("prefers-color-scheme:dark")
        theme = dict(re.findall(r"--(\w+):#([0-9A-Fa-f]{6})", light))
        for name, block in (("light", ""), ("dark", dark)):
            theme = {**theme, **dict(re.findall(r"--(\w+):#([0-9A-Fa-f]{6})", block))}
            bg = "ffffff" if name == "light" else theme["bg"]
            for colour in ("teal", "muted", "fg"):
                a, b = sorted((lum(theme[colour]), lum(bg)))
                self.assertGreaterEqual((b + 0.05) / (a + 0.05), 4.5, f"{colour} in {name}")

    def test_check_mark_is_text_not_emoji(self):
        out = status.render_html(build([req()]), NOW, NOW, "https://s")
        self.assertIn("\u2714\ufe0e", out)   # without it iPhones draw a dark grey emoji

    def test_max_12_rows(self):
        reqs = [req(rid=i, tmdb=1000 + i) for i in range(20)]
        items = build(reqs)
        self.assertEqual(status.render_html(items, NOW, NOW, "https://s").count('<li class="row'), 12)


if __name__ == "__main__":
    unittest.main()
