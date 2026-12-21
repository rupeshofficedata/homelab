#!/usr/bin/env bash
# install.sh - set up the 15-minute health check that mails you when an app is broken (see README.md).
#  - copies health_check.py to /usr/local/bin/homelab-health-check
#  - makes its state folder /var/lib/homelab/health (owned by rupesh)
#  - installs and starts health-check.timer
# Needs platform/smtp/install.sh first (the `smtp` secret in namespace monitoring).
# Preview by default. APPLY=1 to do it. Then: homelab-health-check --test-mail
HERE=$(cd "$(dirname "$0")" && pwd)   # before lib.sh, which changes folder
source "$HERE/../../bootstrap/scripts/lib.sh"
need kubectl sudo python3

kubectl -n monitoring get secret smtp >/dev/null 2>&1 || die "no smtp secret: run platform/smtp/install.sh first"

run sudo -n install -m 0755 "$HERE/health_check.py" /usr/local/bin/homelab-health-check
run sudo -n install -d -m 0755 -o rupesh -g rupesh /var/lib/homelab/health
run sudo -n install -m 0644 "$HERE/health-check.service" "$HERE/health-check.timer" /etc/systemd/system/
run sudo -n systemctl daemon-reload
run sudo -n systemctl enable --now health-check.timer
log "check: homelab-health-check --dry-run ; homelab-health-check --test-mail ; systemctl list-timers health-check.timer"
