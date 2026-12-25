"""Tests for health_check.py. Run: python3 -m unittest discover -s platform/health"""
import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import health_check as hc

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def app(name, health="Healthy", sync="Synced", op_phase=None, op_msg=""):
    a = {"metadata": {"name": name},
         "status": {"health": {"status": health}, "sync": {"status": sync}}}
    if op_phase:
        a["status"]["operationState"] = {"phase": op_phase, "message": op_msg}
    return a


def pod(ns, name, waiting=None, last_oom_at=None, phase="Running"):
    cs = {"name": "c", "state": {"running": {}}, "lastState": {}}
    if waiting:
        cs["state"] = {"waiting": {"reason": waiting}}
    if last_oom_at:
        cs["lastState"] = {"terminated": {"reason": "OOMKilled",
                                          "finishedAt": last_oom_at.strftime("%Y-%m-%dT%H:%M:%SZ")}}
    return {"metadata": {"namespace": ns, "name": name},
            "status": {"phase": phase, "containerStatuses": [cs]}}


class FindProblems(unittest.TestCase):
    def test_all_healthy_gives_nothing(self):
        self.assertEqual(hc.find_problems([app("jellyfin")], [pod("jellyfin", "jf-1")], NOW), [])

    def test_degraded_app(self):
        self.assertEqual(hc.find_problems([app("jellyfin", health="Degraded")], [], NOW),
                         ["app jellyfin: Degraded"])

    def test_progressing_app_is_reported(self):
        # a one-off Progressing is filtered later by the "seen twice" rule
        self.assertEqual(hc.find_problems([app("nextcloud", health="Progressing")], [], NOW),
                         ["app nextcloud: Progressing"])

    def test_failed_sync(self):
        self.assertEqual(hc.find_problems([app("arr", op_phase="Failed", op_msg="bad yaml")], [], NOW),
                         ["app arr: sync Failed (bad yaml)"])

    def test_crashloop_and_image_pull(self):
        got = hc.find_problems([], [pod("arr", "sonarr-1", waiting="CrashLoopBackOff"),
                                    pod("immich", "srv-1", waiting="ImagePullBackOff")], NOW)
        self.assertEqual(got, ["pod arr/sonarr-1: CrashLoopBackOff", "pod immich/srv-1: ImagePullBackOff"])

    def test_recent_oom_is_reported_old_one_is_not(self):
        got = hc.find_problems([], [pod("jellyfin", "jf-1", last_oom_at=NOW - timedelta(minutes=10)),
                                    pod("immich", "ml-1", last_oom_at=NOW - timedelta(hours=3))], NOW)
        self.assertEqual(got, ["pod jellyfin/jf-1: OOMKilled (out of memory) in the last 30 min"])

    def test_finished_pods_are_ignored(self):
        p = pod("transcode", "rip-1", waiting="CrashLoopBackOff", phase="Failed")
        self.assertEqual(hc.find_problems([], [p], NOW), [])

    def test_pod_without_container_status(self):
        self.assertEqual(hc.find_problems([], [{"metadata": {"namespace": "a", "name": "b"},
                                                "status": {"phase": "Pending"}}], NOW), [])


class Decide(unittest.TestCase):
    def test_first_sighting_does_not_alert(self):
        new, fixed, state = hc.decide({"pending": [], "alerted": []}, ["app x: Degraded"])
        self.assertEqual((new, fixed), ([], []))
        self.assertEqual(state["pending"], ["app x: Degraded"])

    def test_second_sighting_alerts_once(self):
        state = {"pending": ["app x: Degraded"], "alerted": []}
        new, fixed, state = hc.decide(state, ["app x: Degraded"])
        self.assertEqual(new, ["app x: Degraded"])
        new, fixed, state = hc.decide(state, ["app x: Degraded"])
        self.assertEqual((new, fixed), ([], []))   # no repeat mail every 15 min

    def test_recovery_is_reported(self):
        state = {"pending": ["app x: Degraded"], "alerted": ["app x: Degraded"]}
        new, fixed, state = hc.decide(state, [])
        self.assertEqual((new, fixed), ([], ["app x: Degraded"]))
        self.assertEqual(state, {"pending": [], "alerted": []})

    def test_blip_that_clears_never_alerts(self):
        _, _, state = hc.decide({"pending": [], "alerted": []}, ["app x: Progressing"])
        new, fixed, state = hc.decide(state, [])
        self.assertEqual((new, fixed), ([], []))


class LoadState(unittest.TestCase):
    def test_missing_or_empty_file_is_a_fresh_start(self):
        import tempfile, os
        d = tempfile.mkdtemp()
        self.assertEqual(hc.load_state(os.path.join(d, "nope.json")), {})
        empty = os.path.join(d, "empty.json")
        open(empty, "w").close()
        self.assertEqual(hc.load_state(empty), {})


class Connect(unittest.TestCase):
    def test_port_465_uses_ssl_from_the_start(self):
        self.assertEqual(hc.smtp_mode(465), "ssl")

    def test_port_587_upgrades_with_starttls(self):
        self.assertEqual(hc.smtp_mode(587), "starttls")


class Message(unittest.TestCase):
    def test_subject_and_body(self):
        subj, body = hc.message(["app x: Degraded"], ["pod a/b: CrashLoopBackOff"])
        self.assertIn("1 problem", subj)
        self.assertIn("app x: Degraded", body)
        self.assertIn("Fixed now", body)
        self.assertIn("pod a/b: CrashLoopBackOff", body)

    def test_only_fixed(self):
        subj, _ = hc.message([], ["app x: Degraded"])
        self.assertIn("all fixed", subj)


class DiskWarnings(unittest.TestCase):
    HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "50homelab-spool")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.spool = tmp.name

    def hook(self, subject, text):
        env = dict(os.environ, HEALTH_SPOOL=self.spool, SMARTD_SUBJECT=subject, SMARTD_FULLMESSAGE=text)
        subprocess.run(["sh", self.HOOK], env=env, check=True)

    def test_hook_output_is_mailed_once(self):
        self.hook("SMART error (CurrentPendingSector) on HomeLab", "Device: /dev/x\n8 pending sectors")
        sent = []
        self.assertEqual(hc.mail_disk_warnings(self.spool, lambda *a: sent.append(a)), 1)
        self.assertEqual(sent, [("HomeLab disk warning: SMART error (CurrentPendingSector) on HomeLab",
                                 "Device: /dev/x\n8 pending sectors")])
        self.assertEqual(os.listdir(self.spool), [])

    def test_kept_when_mail_fails(self):
        self.hook("s", "t")

        def broken(*_):
            raise OSError("no network")
        with self.assertRaises(OSError):
            hc.mail_disk_warnings(self.spool, broken)
        self.assertEqual(len(os.listdir(self.spool)), 1)

    def test_missing_folder_is_fine(self):
        self.assertEqual(hc.mail_disk_warnings(self.spool + "/none", None), 0)


if __name__ == "__main__":
    unittest.main()
