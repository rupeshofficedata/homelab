#!/usr/bin/env bash
# install.sh - set up the automatic convert queue (see README.md).
#  - copies rip.sh, rip-queue.sh, pick.py, encode-in-pod.sh to /srv/homelab/data/transcode/bin
#    (dovi_tool and hdr10plus_tool already live there; the GPU pod mounts that folder as /tools)
#  - makes the `transcode` namespace for the GPU pods
#  - writes /etc/homelab/transcode.env (rupesh-only): addresses and keys for Radarr, Sonarr, Jellyfin,
#    and CONVERT_SINCE = the moment of the first install (only files imported after it are converted)
#  - installs and starts rip-queue.timer (every 10 minutes)
# Needs apps/request-status/install.sh first (it holds the Jellyfin key). Preview by default. APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sudo python3 ffprobe mkvmerge rsync flock

HERE=$(cd "$(dirname "$0")" && pwd)
BIN=/srv/homelab/data/transcode/bin
ENV_FILE=/etc/homelab/transcode.env

for f in rip.sh rip-queue.sh pick.py encode-in-pod.sh; do run install -m 0755 "$HERE/$f" "$BIN/$f"; done
# the card pod mounts state/ too; if Kubernetes made it first it is root-owned, so set the owner
run sudo -n install -d -m 0755 -o rupesh -g rupesh /srv/homelab/data/transcode/state
[[ -x $BIN/dovi_tool && -x $BIN/hdr10plus_tool ]] || warn "dovi_tool / hdr10plus_tool missing in $BIN (see README.md)"
run kubectl apply -f "$HERE/namespace.yaml"

if sudo -n test -f "$ENV_FILE"; then
  log "$ENV_FILE exists, keeping it (and its CONVERT_SINCE)"
else
  log "writing $ENV_FILE (keys not shown)"
  if [[ $APPLY == 1 ]]; then
    jf=$(kubectl -n request-status get secret request-status -o jsonpath='{.data.JELLYFIN_KEY}' | base64 -d)
    [[ -n $jf ]] || die "no Jellyfin key: run apps/request-status/install.sh first"
    sudo -n install -d -m 0755 /etc/homelab
    { echo "# made by platform/transcode/install.sh"
      echo "CONVERT_SINCE=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
      echo "RADARR_URL=http://127.0.0.1:30787"; echo "RADARR_KEY=$(app_api_key radarr)"
      echo "SONARR_URL=http://127.0.0.1:30989"; echo "SONARR_KEY=$(app_api_key sonarr)"
      echo "JELLYFIN_URL=http://127.0.0.1:30096"; echo "JELLYFIN_KEY=$jf"
    } | sudo -n install -m 0600 -o rupesh -g rupesh /dev/stdin "$ENV_FILE"
  fi
fi

run sudo -n install -m 0644 "$HERE/rip-queue.service" "$HERE/rip-queue.timer" /etc/systemd/system/
run sudo -n systemctl daemon-reload
run sudo -n systemctl enable --now rip-queue.timer
log "check: systemctl list-timers rip-queue.timer ; $BIN/rip-queue.sh --dry-run"
