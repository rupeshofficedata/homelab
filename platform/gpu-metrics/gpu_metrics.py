#!/usr/bin/env python3
"""gpu_metrics.py - write GPU and Immich AI numbers for Prometheus (see README.md).

Every 30 s (gpu-metrics.timer) it writes OUT, which node-exporter's textfile collector reads:
  - NVIDIA GTX 1080: load %, memory, temperature, power, video encoder/decoder %
  - per app on the NVIDIA GPU: memory and load %. Each GPU process is matched to its Kubernetes
    pod through /proc/PID/cgroup and `crictl ps`, so graphs say "llm/llama-swap", not "python"
  - Intel iGPU (Quick Sync): how busy each engine is, plus per-app load (intel_gpu_top)
  - Immich Smart Search progress: items indexed and items in total (read-only database count)
A part that fails (no Intel tool, cluster down) is skipped; the rest is still written.
The labels are k8s_namespace / workload (not namespace / pod): Prometheus adds node-exporter's
own namespace and pod labels to every number it reads.

  gpu_metrics.py           write OUT
  gpu_metrics.py --print   print the numbers instead (to check by hand)
"""
import json
import os
import re
import subprocess
import sys
import time

OUT = os.environ.get("GPU_METRICS_OUT", "/var/lib/homelab/gpu.prom")
KUBECONFIG = os.environ.get("KUBECONFIG", "/home/rupesh/.kube/homelab")
MIB = 1024 * 1024


def sh(cmd, timeout=15, env=None):
    """Run cmd, return its output, or None if it fails."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def num(s):
    """'61' -> 61.0; '[N/A]', '-' or '' -> None."""
    try:
        return float(s.strip())
    except (ValueError, AttributeError):
        return None


def esc(v):
    return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


# --- Which app owns a process ---------------------------------------------------

CGROUP_CID = re.compile(r"cri-containerd-([0-9a-f]{64})\.scope")
CGROUP_UNIT = re.compile(r"/([^/]+)\.service")
K8S_RAND = "[bcdfghjklmnpqrstvwxz2456789]"


def workload_name(pod):
    """Pod name without the random part Kubernetes adds: llama-swap-865f89d54c-vhphq -> llama-swap."""
    # Kubernetes' random parts use only these characters (no vowels, no 0/1/3), so "plugin" is safe.
    pod = re.sub(rf"-{K8S_RAND}{{6,10}}-{K8S_RAND}{{5}}$", "", pod)   # Deployment
    return re.sub(rf"-{K8S_RAND}{{5}}$", "", pod)                   # DaemonSet, Job


def containers_from_crictl(text):
    """`crictl ps -o json` -> {container id: (namespace, workload, container)}."""
    out = {}
    for c in json.loads(text).get("containers", []):
        lb = c.get("labels", {})
        out[c["id"]] = (lb.get("io.kubernetes.pod.namespace", "?"),
                        workload_name(lb.get("io.kubernetes.pod.name", "?")),
                        lb.get("io.kubernetes.container.name", "?"))
    return out


def owner(cgroup_text, containers, comm):
    """(namespace, workload, container) for a process, from its /proc/PID/cgroup text."""
    m = CGROUP_CID.search(cgroup_text or "")
    if m and m.group(1) in containers:
        return containers[m.group(1)]
    if m:
        return ("?", "unknown-container", comm)
    m = CGROUP_UNIT.search(cgroup_text or "")
    return ("host", m.group(1) if m else comm, comm)


def read_cgroup(pid):
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            return f.read()
    except OSError:
        return ""


# --- NVIDIA ----------------------------------------------------------------------

GPU_FIELDS = ["utilization.gpu", "memory.used", "memory.total", "temperature.gpu", "power.draw",
              "utilization.encoder", "utilization.decoder"]


def parse_nvidia_gpu(text):
    """nvidia-smi --query-gpu CSV line -> dict of numbers (None when not available)."""
    vals = [num(v) for v in text.strip().splitlines()[0].split(",")]
    return dict(zip(GPU_FIELDS, vals))


def parse_compute_apps(text):
    """--query-compute-apps=pid,process_name,used_memory -> {pid: (name, MiB)}."""
    out = {}
    for line in (text or "").strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 3 and parts[0].isdigit():
            out[int(parts[0])] = (os.path.basename(parts[1]), num(parts[2]) or 0.0)
    return out


def parse_pmon(text):
    """`nvidia-smi pmon -c 1 -s u` -> {pid: (sm %, enc %, dec %)}; '-' counts as 0."""
    out, cols = {}, None
    for line in (text or "").splitlines():
        if line.startswith("#"):
            if cols is None:
                cols = line.lstrip("#").split()
            continue
        f = line.split()
        if not cols or len(f) < len(cols) or not f[1].isdigit():
            continue
        row = dict(zip(cols, f))
        out[int(row["pid"])] = tuple(num(row.get(k, "-")) or 0.0 for k in ("sm", "enc", "dec"))
    return out


def nvidia_lines(containers):
    q = sh(["nvidia-smi", "--query-gpu=" + ",".join(GPU_FIELDS), "--format=csv,noheader,nounits"])
    if q is None:
        return ["homelab_gpu_nvidia_up 0"]
    g = parse_nvidia_gpu(q)
    lines = ["homelab_gpu_nvidia_up 1"]
    simple = {"utilization.gpu": ("homelab_gpu_nvidia_utilization_percent", 1),
              "memory.used": ("homelab_gpu_nvidia_memory_used_bytes", MIB),
              "memory.total": ("homelab_gpu_nvidia_memory_total_bytes", MIB),
              "temperature.gpu": ("homelab_gpu_nvidia_temperature_celsius", 1),
              "power.draw": ("homelab_gpu_nvidia_power_watts", 1),
              "utilization.encoder": ("homelab_gpu_nvidia_encoder_percent", 1),
              "utilization.decoder": ("homelab_gpu_nvidia_decoder_percent", 1)}
    for field, (name, mult) in simple.items():
        if g.get(field) is not None:
            lines.append(f"{name} {g[field] * mult:.10g}")

    apps = parse_compute_apps(sh(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory",
                                  "--format=csv,noheader,nounits"]))
    load = parse_pmon(sh(["nvidia-smi", "pmon", "-c", "1", "-s", "u"]))
    per = {}   # (ns, workload, container) -> [MiB, sm, enc, dec]
    for pid in set(apps) | set(load):
        name = apps.get(pid, ("?", 0.0))[0]
        key = owner(read_cgroup(pid), containers, name)
        acc = per.setdefault(key, [0.0, 0.0, 0.0, 0.0])
        acc[0] += apps.get(pid, ("", 0.0))[1]
        for i, v in enumerate(load.get(pid, (0.0, 0.0, 0.0))):
            acc[i + 1] += v
    for (ns, wl, ct), (mem, sm, enc, dec) in sorted(per.items()):
        lb = f'k8s_namespace="{esc(ns)}",workload="{esc(wl)}",container="{esc(ct)}"'
        lines += [f"homelab_gpu_nvidia_app_memory_bytes{{{lb}}} {mem * MIB:.10g}",
                  f"homelab_gpu_nvidia_app_utilization_percent{{{lb}}} {sm:.10g}",
                  f"homelab_gpu_nvidia_app_encoder_percent{{{lb}}} {enc:.10g}",
                  f"homelab_gpu_nvidia_app_decoder_percent{{{lb}}} {dec:.10g}"]
    return lines


# --- Intel -----------------------------------------------------------------------

def last_intel_sample(text):
    """intel_gpu_top -J prints '[' then one JSON object per period (the array never closes when
    stopped). The first period is a few ms long, so use the last complete object."""
    dec, i, last = json.JSONDecoder(), 0, None
    text = text or ""
    while True:
        j = text.find("{", i)
        if j < 0:
            return last
        try:
            last, i = dec.raw_decode(text, j)
        except ValueError:
            return last


def intel_lines(sample, containers):
    if not sample:
        return ["homelab_gpu_intel_up 0"]
    lines = ["homelab_gpu_intel_up 1"]
    for eng, v in sorted(sample.get("engines", {}).items()):
        if isinstance(v, dict) and "busy" in v:
            lines.append(f'homelab_gpu_intel_engine_busy_percent{{engine="{esc(eng)}"}} {float(v["busy"]):.10g}')
    freq = sample.get("frequency", {}).get("actual")
    if freq is not None:
        lines.append(f"homelab_gpu_intel_frequency_mhz {float(freq):.10g}")
    rc6 = sample.get("rc6", {}).get("value")
    if rc6 is not None:
        lines.append(f"homelab_gpu_intel_idle_percent {float(rc6):.10g}")
    per = {}   # (ns, workload, container, engine) -> busy %
    for cl in (sample.get("clients") or {}).values():
        pid = str(cl.get("pid", ""))
        key = owner(read_cgroup(pid) if pid.isdigit() else "", containers, cl.get("name", "?"))
        for eng, v in (cl.get("engine-classes") or {}).items():
            k = key + (eng,)
            per[k] = per.get(k, 0.0) + float(v.get("busy", 0) if isinstance(v, dict) else 0)
    for (ns, wl, ct, eng), busy in sorted(per.items()):
        lines.append(f'homelab_gpu_intel_app_busy_percent{{k8s_namespace="{esc(ns)}",workload="{esc(wl)}",'
                     f'container="{esc(ct)}",engine="{esc(eng)}"}} {busy:.10g}')
    return lines


def read_intel():
    # SIGINT after 2.5 s = two periods: a tiny first one and one full second.
    try:
        r = subprocess.run(["timeout", "-s", "INT", "2.5", "intel_gpu_top", "-J", "-s", "1000", "-o", "-"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return last_intel_sample(r.stdout)


# --- Immich Smart Search progress ------------------------------------------------

# Hidden assets are the video half of iPhone Live Photos: Immich does not index them.
IMMICH_SQL = ('select count(*) from smart_search s join asset a on a.id = s."assetId" '
              'where a."deletedAt" is null and a.visibility <> \'hidden\'; '
              'select count(*) from asset where "deletedAt" is null and visibility <> \'hidden\';')


def immich_lines():
    env = dict(os.environ, KUBECONFIG=KUBECONFIG)
    out = sh(["kubectl", "-n", "immich", "exec", "immich-postgres-0", "--", "sh", "-c",
              f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "{IMMICH_SQL.replace(chr(34), chr(92) + chr(34))}"'],
             timeout=20, env=env)
    vals = [num(v) for v in (out or "").split()]
    if len(vals) != 2 or None in vals:
        return ["homelab_immich_metrics_up 0"]
    return ["homelab_immich_metrics_up 1",
            f"homelab_immich_smart_search_indexed {vals[0]:.10g}",
            f"homelab_immich_smart_search_total {vals[1]:.10g}"]


# --- Main ------------------------------------------------------------------------

def main():
    ps = sh(["crictl", "ps", "-o", "json"])
    try:
        containers = containers_from_crictl(ps) if ps else {}
    except (ValueError, KeyError):
        containers = {}
    lines = nvidia_lines(containers) + intel_lines(read_intel(), containers) + immich_lines()
    lines.append(f"homelab_gpu_metrics_last_run_timestamp_seconds {time.time():.0f}")
    text = "\n".join(lines) + "\n"
    if "--print" in sys.argv:
        print(text, end="")
        return
    tmp = OUT + ".tmp"   # write then rename, so node-exporter never reads half a file
    with open(tmp, "w") as f:
        f.write(text)
    os.chmod(tmp, 0o644)
    os.replace(tmp, OUT)


if __name__ == "__main__":
    main()
