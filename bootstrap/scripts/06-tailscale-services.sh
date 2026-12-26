#!/usr/bin/env bash
# 06-tailscale-services.sh - give every app its own HTTPS name on the tailnet,
# e.g. https://immich.tail1234.ts.net, with Tailscale Services.
# The names belong to the tailnet, not to this PC: after a move to another
# computer, run this script there and every phone app keeps working.
# Preview by default. Use APPLY=1 to do it.
#
# Needs, once, in the Tailscale admin console (see docs/tailscale-services.md):
#   - this machine tagged tag:homelab
#   - each service below defined in the Services tab (port tcp:443)
#   - autoApprovers for the services in the access policy
source "$(dirname "$0")/lib.sh"
need tailscale

# service name    local NodePort (127.0.0.1 only, see k3s-config.yaml)
SERVICES=(
  "immich       30283"
  "nextcloud    30443"
  "vault        30222"
  "jellyfin     30096"
  "qbittorrent  30081"
  "grafana      30300"
  "prometheus   30900"
  "home         30575"
  "seerr        30055"
  "radarr       30787"
  "sonarr       30989"
  "prowlarr     30969"
  "status       30580"   # "Coming to Jellyfin" card (apps/request-status), shown in Homarr
  "id           30141"   # Pocket ID: passkey sign-in (apps/pocket-id)
  # "chat       30880"   # Open WebUI: the first sign-up becomes admin, publish when you can sign up at once
)

for line in "${SERVICES[@]}"; do
  read -r name port <<<"$line"
  run sudo tailscale serve --service="svc:$name" --https=443 "http://127.0.0.1:$port"
done

log "Published as https://<name>.$(tailnet_name | cut -d. -f2-). Check from another device: a machine cannot reach its own services."
