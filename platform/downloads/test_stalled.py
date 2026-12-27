import unittest
import stalled as s

H = 3600
MB = 1_000_000


def torrent(**k):
    t = dict(hash="aa", name="x", state="stalledDL", completed=0, amount_left=1000 * MB, private=False,
             category="sonarr", time_active=0, last_activity=0, progress=0.5)
    t.update(k)
    return t


def run(entry, t, start, hours, rate=0, step=600):
    """Tick every 10 minutes for some hours, downloading at rate bytes/s. Returns the end time."""
    now = start
    for _ in range(int(hours * H / step)):
        now += step
        t["completed"] += rate * step
        t["amount_left"] -= rate * step
        s.tick(entry, t, now)
    return now


class Clock(unittest.TestCase):
    def test_first_sight_counts_idle_time_it_already_had(self):
        e = {}
        s.tick(e, torrent(last_activity=1000, time_active=15 * H), 1000 + 20 * H)
        self.assertEqual(e["clock"], 15 * H)

    def test_a_gap_while_the_server_was_off_does_not_count(self):
        e, t = {}, torrent(last_activity=1000)
        s.tick(e, t, 1000)
        s.tick(e, t, 1000 + 48 * H)
        self.assertEqual(e["clock"], 0)

    def test_history_stays_small(self):
        e, t = {}, torrent(last_activity=0)
        run(e, t, 0, 100)
        self.assertLess(len(e["samples"]), 150)


class Verdict(unittest.TestCase):
    def verdict(self, hours, rate, **k):
        e, t = {}, torrent(**k)
        s.tick(e, t, 0)
        run(e, t, 0, hours, rate)
        return s.is_slow(e), s.is_dead(e, t)

    def test_new_download_is_left_alone(self):
        self.assertEqual(self.verdict(0.2, 0), (False, False))

    def test_slow_after_fifteen_minutes_not_before(self):
        e, t = {}, torrent()
        s.tick(e, t, 0)
        self.assertFalse(s.is_slow(e) or run(e, t, 0, 1 / 6, step=300) and s.is_slow(e))   # 10 minutes
        run(e, t, 600, 1 / 12, step=300)
        self.assertTrue(s.is_slow(e))                                                       # 15 minutes

    def test_no_data_for_an_hour_is_slow_not_dead(self):
        self.assertEqual(self.verdict(1, 0), (True, False))

    def test_no_data_for_a_day_is_dead(self):
        self.assertEqual(self.verdict(24.2, 0), (True, True))

    def test_fast_is_fine(self):
        self.assertEqual(self.verdict(24.2, 2 * MB, amount_left=900_000 * MB), (False, False))

    def test_slow_but_finishing_within_three_days_is_kept(self):
        self.assertEqual(self.verdict(24.2, 10_000, amount_left=2000 * MB), (True, False))

    def test_slow_with_weeks_to_go_is_dead(self):
        self.assertEqual(self.verdict(24.2, 10_000, amount_left=20_000 * MB), (True, True))

    def test_one_missing_piece_for_a_day_is_dead(self):
        self.assertEqual(self.verdict(24.2, 0, amount_left=524288, completed=1363 * MB), (True, True))


def release(**k):
    r = dict(guid="g", indexerId=1, infoHash="BB", seeders=50, rejections=[], releaseWeight=1, title="r",
             mappedEpisodeInfo=[{"id": 7}])
    r.update(k)
    return r


class Pick(unittest.TestCase):
    def pick(self, *rs, eps=(7,)):
        return s.pick_release(list(rs), "aa", set(eps))

    def test_never_the_same_torrent(self):
        self.assertIsNone(self.pick(release(infoHash="AA")))

    def test_the_stuck_download_itself_is_not_a_reason_to_reject(self):
        self.assertTrue(self.pick(release(rejections=["Release in queue is of equal or higher preference: x"])))

    def test_other_rejections_count(self):
        self.assertIsNone(self.pick(release(rejections=["Custom Formats No English or Hindi have score -10000"])))

    def test_well_shared_copy_beats_a_slightly_preferred_weak_one(self):
        got = self.pick(release(seeders=3, releaseWeight=0, guid="weak"), release(guid="strong", releaseWeight=9))
        self.assertEqual(got["guid"], "strong")

    def test_sonarrs_order_decides_between_well_shared_copies(self):
        got = self.pick(release(seeders=500, releaseWeight=5), release(guid="best", releaseWeight=2))
        self.assertEqual(got["guid"], "best")

    def test_weak_copies_only_as_last_choice_and_never_single_seeders(self):
        self.assertEqual(self.pick(release(seeders=1), release(seeders=4, guid="four"))["guid"], "four")
        self.assertIsNone(self.pick(release(seeders=1)))

    def test_a_pack_is_only_replaced_by_something_that_covers_it(self):
        one = release()
        pack = release(guid="pack", rejections=["Full season pack"], mappedEpisodeInfo=[{"id": 7}, {"id": 8}])
        self.assertIsNone(self.pick(one, eps=(7, 8)))
        self.assertEqual(self.pick(one, pack, eps=(7, 8))["guid"], "pack")
        self.assertIsNone(self.pick(pack, eps=(7,)))

    def test_movies_have_no_episodes(self):
        self.assertTrue(s.pick_release([release(mappedEpisodeInfo=None)], "aa", set()))


class Refresh(unittest.TestCase):
    def calls(self, rate=0, fail=None, **k):
        e, t, got = {}, torrent(**k), []
        s.tick(e, t, 0)
        run(e, t, 0, 0.5, rate)

        def api(path, **data):
            got.append(path.split("/")[1])
            if got[-1] == fail:
                raise OSError(fail)
        try:
            s.refresh(e, t, ["udp://x"], api, wait=0)
        except OSError:
            pass
        return got, e

    def test_no_data_is_stopped_and_started(self):
        got, e = self.calls()
        self.assertEqual(got, ["addTrackers", "stop", "start"])
        self.assertNotIn("stopped_by_us", e)

    def test_stuck_near_the_end_is_stopped_and_started(self):
        self.assertEqual(self.calls(rate=1000, progress=0.99)[0][-2:], ["stop", "start"])

    def test_slow_but_moving_is_only_asked_for_peers(self):
        self.assertEqual(self.calls(rate=1000)[0], ["addTrackers", "reannounce"])

    def test_forced_is_never_stopped(self):
        self.assertNotIn("stop", self.calls(state="forcedDL")[0])

    def test_failed_start_is_remembered(self):
        self.assertTrue(self.calls(fail="start")[1]["stopped_by_us"])

    def test_private_gets_no_trackers(self):
        self.assertNotIn("addTrackers", self.calls(private=True)[0])


class FakeArr:
    def __init__(self, releases, grabbed=True, fail=False):
        self.releases, self.grabbed, self.fail, self.calls = releases, grabbed, fail, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path.split("?")[0]))
        if path.startswith("/history"):
            return {"records": [{"eventType": "grabbed"}] if self.grabbed else []}
        if method == "GET":
            return self.releases
        if method == "POST" and self.fail:
            raise OSError("grab failed")


class Replace(unittest.TestCase):
    REC = [{"id": 5, "episodeId": 7}]

    def test_new_copy_is_fetched_before_the_old_one_goes(self):
        a = FakeArr([release()])
        self.assertTrue(s.replace(a, "sonarr", self.REC, torrent()))
        self.assertEqual(a.calls[-2:], [("POST", "/release"), ("DELETE", "/queue/5")])

    def test_nothing_better_keeps_the_old_one(self):
        a = FakeArr([])
        self.assertFalse(s.replace(a, "sonarr", self.REC, torrent()))
        self.assertNotIn("DELETE", [c[0] for c in a.calls])

    def test_failed_grab_keeps_the_old_one(self):
        a = FakeArr([release()], fail=True)
        with self.assertRaises(OSError):
            s.replace(a, "sonarr", self.REC, torrent())
        self.assertNotIn("DELETE", [c[0] for c in a.calls])

    def test_added_by_hand_is_never_replaced(self):
        a = FakeArr([release()], grabbed=False)
        self.assertFalse(s.replace(a, "sonarr", self.REC, torrent()))
        self.assertEqual([c[0] for c in a.calls], ["GET"])

    def test_dry_run_changes_nothing(self):
        a = FakeArr([release()])
        s.replace(a, "sonarr", self.REC, torrent(), dry=True)
        self.assertEqual({c[0] for c in a.calls}, {"GET"})


if __name__ == "__main__":
    unittest.main()
