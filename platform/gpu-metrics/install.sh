#!/usr/bin/env bash
# install.sh - set up the 30-second GPU and Immich AI metrics for Grafana (see README.md).
#  - installs intel-gpu-tools (intel_gpu_top, for the Intel iGPU numbers) if missing
#  - copies gpu_metrics.py to /usr/local/bin/homelab-gpu-metrics
#  - installs and starts gpu-metrics.timer, which writes /var/lib/homelab/gpu.prom
# node-exporter already reads /var/lib/homelab (platform/monitoring/values.yaml), and the
# "GPU and Immich AI" dashboard comes with the monitoring app (Argo CD).
# Preview by default. APPLY=1 to do it. Then: sudo homelab-gpu-metrics --print
HERE=$(cd "$(dirname "$0")" && pwd)   # before lib.sh, which changes folder
source "$HERE/../../bootstrap/scripts/lib.sh"
need sudo python3 nvidia-smi crictl kubectl

if ! command -v intel_gpu_top >/dev/null; then
  run sudo -n apt-get install -y intel-gpu-tools
fi
run sudo -n install -m 0755 "$HERE/gpu_metrics.py" /usr/local/bin/homelab-gpu-metrics
run sudo -n install -d -m 0755 -o rupesh -g rupesh /var/lib/homelab
run sudo -n install -m 0644 "$HERE/gpu-metrics.service" "$HERE/gpu-metrics.timer" /etc/systemd/system/
run sudo -n systemctl daemon-reload
run sudo -n systemctl enable --now gpu-metrics.timer
log "check: sudo homelab-gpu-metrics --print ; cat /var/lib/homelab/gpu.prom ; systemctl list-timers gpu-metrics.timer"
