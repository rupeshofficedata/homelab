# platform/gpu-metrics/

GPU and Immich AI numbers for Grafana. A 30-second timer on the server writes them to
`/var/lib/homelab/gpu.prom`, and node-exporter hands them to Prometheus (the same path as the backup status).

Grafana: **Dashboards → GPU and Immich AI** (the dashboard lives in `platform/monitoring/dashboard-gpu.yaml`).

## Files

| File | What it does |
|---|---|
| `gpu_metrics.py` | Reads `nvidia-smi`, `intel_gpu_top` and the Immich database, writes the `.prom` file. Installed as `/usr/local/bin/homelab-gpu-metrics` |
| `gpu-metrics.service` / `.timer` | Run it every 30 s, as root |
| `install.sh` | Installs `intel-gpu-tools` if missing, the script and the timer. Preview by default, `APPLY=1` to do it |
| `test_gpu_metrics.py` | Unit tests (`python3 -m unittest`), run by `.github/validate.sh` |

## What it measures

| Part | Numbers |
|---|---|
| **NVIDIA GTX 1080** | load %, memory used and total, temperature, power, video encoder and decoder % |
| **NVIDIA, per app** | memory and load % for each app on the card: Immich machine learning, Immich server (video), LLM (llama-swap), transcode pods |
| **Intel HD 530** | how busy each engine is (Video, Render/3D, ...), frequency, idle %, and per app (Jellyfin, transcode) |
| **Immich Smart Search** | items indexed and items in total. Live Photo video halves are left out: Immich does not index them |

How "per app" works: each GPU process's `/proc/PID/cgroup` names its container, and `crictl ps` says
which pod that container belongs to. The pod name loses its random ending (`llama-swap-865f89d54c-vhphq` → `llama-swap`),
so graphs stay the same line across restarts. A process outside Kubernetes is shown as `host/<service name>`.

Labels are `k8s_namespace` and `workload`, not `namespace` and `pod`: Prometheus adds node-exporter's own
`namespace` and `pod` labels to every number it reads, and the two would clash.

## Install

```bash
./platform/gpu-metrics/install.sh            # preview
APPLY=1 ./platform/gpu-metrics/install.sh    # do it
sudo homelab-gpu-metrics --print             # see the numbers now
```

After you change `gpu_metrics.py`, run `APPLY=1 ./platform/gpu-metrics/install.sh` again so the installed copy matches.

## Check

- `cat /var/lib/homelab/gpu.prom` shows numbers, and `homelab_gpu_metrics_last_run_timestamp_seconds` is recent
- `systemctl list-timers gpu-metrics.timer` shows the next run within 30 s
- `homelab_gpu_nvidia_up`, `homelab_gpu_intel_up` and `homelab_immich_metrics_up` are 1. A 0 means that part failed (the rest is still written)

## Limits

- A program that uses the GPU for less than 30 s can fall between two readings.
- Per-app load on the NVIDIA card comes from `nvidia-smi pmon`, which samples for about one second.
- The Immich count runs `psql` inside `immich-postgres-0` through `kubectl exec` (read-only `select count(*)`).
- On a PC without an NVIDIA or Intel GPU, that part just reports `_up 0`.
