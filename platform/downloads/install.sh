#!/usr/bin/env bash
# install.sh - set up the job that refreshes slow downloads and replaces dead ones (see README.md).
#  - turns on qBittorrent's own "add trackers from a URL to new downloads" (the job uses the same list)
#  - copies stalled.py to /usr/local/lib/homelab and starts stalled-downloads.timer (every 10 minutes)
# Needs platform/transcode/install.sh first (/etc/homelab/transcode.env holds the Radarr and Sonarr keys).
# Preview by default. APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sudo python3

HERE=$(cd "$(dirname "$0")" && pwd)
LIST=https://raw.githubusercontent.com/ngosang/trackerslist/master/trackers_best.txt
sudo -n test -f /etc/homelab/transcode.env || die "run platform/transcode/install.sh first"

run kubectl -n qbittorrent exec deploy/qbittorrent -- curl -sSf http://localhost:8081/api/v2/app/setPreferences \
  --data-urlencode "json={\"add_trackers_from_url_enabled\": true, \"add_trackers_url\": \"$LIST\"}"
run sudo -n install -D -m 0755 "$HERE/stalled.py" /usr/local/lib/homelab/stalled.py
run sudo -n install -m 0644 "$HERE/stalled-downloads.service" "$HERE/stalled-downloads.timer" /etc/systemd/system/
run sudo -n systemctl daemon-reload
run sudo -n systemctl enable --now stalled-downloads.timer
log "check: systemctl list-timers stalled-downloads.timer ; journalctl -u stalled-downloads"
