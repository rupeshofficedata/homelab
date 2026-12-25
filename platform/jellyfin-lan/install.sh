#!/usr/bin/env bash
# install.sh - make Jellyfin reachable on the home network, for TVs and AirPlay (see README.md).
#  - installs jellyfin-lan.socket + .service: port 8096 -> 127.0.0.1:30096 (Jellyfin's NodePort)
#  - opens port 8096 in ufw for the home subnet ONLY (LAN_SUBNET, default 192.168.0.0/24)
# Preview by default. APPLY=1 to do it. Undo: UNINSTALL=1 APPLY=1 ./install.sh
HERE=$(cd "$(dirname "$0")" && pwd)   # before lib.sh, which changes folder
source "$HERE/../../bootstrap/scripts/lib.sh"
need sudo
LAN_SUBNET=${LAN_SUBNET:-192.168.0.0/24}

if [[ ${UNINSTALL:-0} == 1 ]]; then
  run sudo -n systemctl disable --now jellyfin-lan.socket jellyfin-lan.service
  run sudo -n rm -f /etc/systemd/system/jellyfin-lan.socket /etc/systemd/system/jellyfin-lan.service
  run sudo -n systemctl daemon-reload
  run sudo -n ufw delete allow proto tcp from "$LAN_SUBNET" to any port 8096
  exit 0
fi

[[ -x /usr/lib/systemd/systemd-socket-proxyd ]] || die "systemd-socket-proxyd not found"
run sudo -n install -m 0644 "$HERE/jellyfin-lan.socket" "$HERE/jellyfin-lan.service" /etc/systemd/system/
run sudo -n systemctl daemon-reload
run sudo -n systemctl enable --now jellyfin-lan.socket
run sudo -n ufw allow proto tcp from "$LAN_SUBNET" to any port 8096 comment 'Jellyfin on the home network'
log "check: curl -s http://\$(hostname -I | cut -d' ' -f1):8096/health   (expect Healthy)"
