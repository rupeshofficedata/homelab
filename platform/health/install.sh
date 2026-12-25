#!/usr/bin/env bash
# install.sh - set up the 15-minute health check that mails you when an app is broken (see README.md).
#  - copies health_check.py to /usr/local/bin/homelab-health-check
#  - makes its state folder /var/lib/homelab/health (owned by rupesh)
#  - installs and starts health-check.timer
#  - adds a smartd hook, so disk warnings are mailed too. Debian's own hook (10mail) needs a mail
#    program this server does not have; it always fails, so it is switched off (kept, not executable)
# Needs platform/smtp/install.sh first (the `smtp` secret in namespace monitoring).
# Preview by default. APPLY=1 to do it. Then: homelab-health-check --test-mail
HERE=$(cd "$(dirname "$0")" && pwd)   # before lib.sh, which changes folder
source "$HERE/../../bootstrap/scripts/lib.sh"
need kubectl sudo python3

kubectl -n monitoring get secret smtp >/dev/null 2>&1 || die "no smtp secret: run platform/smtp/install.sh first"

run sudo -n install -m 0755 "$HERE/health_check.py" /usr/local/bin/homelab-health-check
run sudo -n install -d -m 0755 -o rupesh -g rupesh /var/lib/homelab/health
run sudo -n install -m 0644 "$HERE/health-check.service" "$HERE/health-check.timer" /etc/systemd/system/
run sudo -n install -d -m 0755 -o rupesh -g rupesh /var/lib/homelab/health/disk-warnings
if [[ -d /etc/smartmontools/run.d ]]; then
  run sudo -n install -m 0755 "$HERE/50homelab-spool" /etc/smartmontools/run.d/50homelab-spool
  if [[ -x /etc/smartmontools/run.d/10mail ]] && ! dpkg-statoverride --list /etc/smartmontools/run.d/10mail >/dev/null; then
    run sudo -n dpkg-statoverride --update --add root root 0644 /etc/smartmontools/run.d/10mail
  fi
else
  warn "smartmontools is not installed: no disk warnings"
fi
run sudo -n systemctl daemon-reload
run sudo -n systemctl enable --now health-check.timer
log "check: homelab-health-check --dry-run ; homelab-health-check --test-mail ; systemctl list-timers health-check.timer"
