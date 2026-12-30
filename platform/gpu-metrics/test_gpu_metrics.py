"""Tests for gpu_metrics.py. Run: python3 -m unittest discover -s platform/gpu-metrics"""
import json
import unittest

import gpu_metrics as gm

CID = "78ac1790a03e4e3f29b167ec2908288758feb9e22098fc94baf31d48aecc32a5"
CGROUP_POD = ("0::/kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod7838_f488.slice/"
              f"cri-containerd-{CID}.scope\n")
CRICTL = json.dumps({"containers": [{"id": CID, "labels": {
    "io.kubernetes.pod.namespace": "immich",
    "io.kubernetes.pod.name": "immich-machine-learning-689867dc4d-6pw46",
    "io.kubernetes.container.name": "main"}}]})


class Owner(unittest.TestCase):
    def test_workload_name(self):
        self.assertEqual(gm.workload_name("llama-swap-865f89d54c-vhphq"), "llama-swap")
        self.assertEqual(gm.workload_name("intel-gpu-plugin-s2v9b"), "intel-gpu-plugin")
        self.assertEqual(gm.workload_name("immich-postgres-0"), "immich-postgres-0")

    def test_pod_process(self):
        c = gm.containers_from_crictl(CRICTL)
        self.assertEqual(gm.owner(CGROUP_POD, c, "python"), ("immich", "immich-machine-learning", "main"))

    def test_unknown_container(self):
        self.assertEqual(gm.owner(CGROUP_POD, {}, "python"), ("?", "unknown-container", "python"))

    def test_host_service(self):
        self.assertEqual(gm.owner("0::/system.slice/rip-queue.service\n", {}, "ffmpeg"),
                         ("host", "rip-queue", "ffmpeg"))

    def test_gone_process(self):
        self.assertEqual(gm.owner("", {}, "ffmpeg"), ("host", "ffmpeg", "ffmpeg"))


class Nvidia(unittest.TestCase):
    def test_gpu_line(self):
        g = gm.parse_nvidia_gpu("97, 1215, 8192, 84, 77.29, 0, [N/A]\n")
        self.assertEqual(g["utilization.gpu"], 97)
        self.assertEqual(g["memory.total"], 8192)
        self.assertIsNone(g["utilization.decoder"])

    def test_compute_apps(self):
        self.assertEqual(gm.parse_compute_apps("2156893, /opt/venv/bin/python, 1210\n"),
                         {2156893: ("python", 1210.0)})
        self.assertEqual(gm.parse_compute_apps(""), {})

    def test_pmon(self):
        text = ("# gpu         pid   type     sm    mem    enc    dec    jpg    ofa    command \n"
                "# Idx           #    C/G      %      %      %      %      %      %    name \n"
                "    0    2156893     C     90      6      -      -      -      -    python\n"
                "    0          -     -      -      -      -      -      -      -    -\n")
        self.assertEqual(gm.parse_pmon(text), {2156893: (90.0, 0.0, 0.0)})


class Intel(unittest.TestCase):
    def sample(self, busy):
        return {"engines": {"Video": {"busy": busy, "unit": "%"}}, "frequency": {"actual": 350.0},
                "rc6": {"value": 40.0}, "clients": {}}

    def test_last_sample_of_unclosed_array(self):
        text = "[\n" + json.dumps(self.sample(1.0)) + "\n" + json.dumps(self.sample(55.5)) + "\n{\"cut"
        self.assertEqual(gm.last_intel_sample(text)["engines"]["Video"]["busy"], 55.5)

    def test_no_output(self):
        self.assertIsNone(gm.last_intel_sample(""))
        self.assertEqual(gm.intel_lines(None, {}), ["homelab_gpu_intel_up 0"])

    def test_lines(self):
        s = self.sample(55.5)
        s["clients"] = {"1": {"pid": "999999999", "name": "jellyfin-ffmpeg",
                              "engine-classes": {"Video": {"busy": "30.0"}}}}
        lines = gm.intel_lines(s, {})
        self.assertIn('homelab_gpu_intel_engine_busy_percent{engine="Video"} 55.5', lines)
        self.assertIn("homelab_gpu_intel_frequency_mhz 350", lines)
        self.assertIn('homelab_gpu_intel_app_busy_percent{k8s_namespace="host",workload="jellyfin-ffmpeg",'
                      'container="jellyfin-ffmpeg",engine="Video"} 30', lines)


if __name__ == "__main__":
    unittest.main()
