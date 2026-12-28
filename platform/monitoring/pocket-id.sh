#!/usr/bin/env bash
# pocket-id.sh - add "Sign in with Pocket ID" (passkey) to Grafana. Password login stays on.
# First make the group and the client in Pocket ID: see "Connect Grafana" in apps/pocket-id/README.md.
# It asks for the client ID and secret, stores them encrypted in secrets/grafana-pocket-id.enc.yaml
# and sends them to the cluster. The other settings are in values.yaml.
# Run it again to change the secret.
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sops tailscale python3

NAMESPACE=${NAMESPACE:-monitoring}
SECRET_FILE=secrets/grafana-pocket-id.enc.yaml

if [[ $APPLY != 1 ]]; then
  log "would ask for the client ID and secret, write $SECRET_FILE, apply it and restart Grafana"
  exit 0
fi

# Typed here, never written to disk unencrypted, never shown.
read -rp  "Client ID from Pocket ID: " client_id
read -rsp "Client secret (hidden): " client_secret; echo
[[ $client_id =~ ^[A-Za-z0-9-]+$ && $client_secret =~ ^[A-Za-z0-9_-]+$ ]] \
  || die "client ID or secret is missing or has odd characters"

sops -e --filename-override "$SECRET_FILE" --input-type yaml --output-type yaml /dev/stdin > "$SECRET_FILE.tmp" <<YAML \
  || { rm -f "$SECRET_FILE.tmp"; die "could not encrypt $SECRET_FILE"; }
apiVersion: v1
kind: Secret
metadata: {name: grafana-pocket-id, namespace: $NAMESPACE}
stringData:
  enabled: "true"
  client-id: "$client_id"
  client-secret: "$client_secret"
  auth-url: "https://$(app_host id)/authorize"
YAML
unset client_secret
mv "$SECRET_FILE.tmp" "$SECRET_FILE"
apply_secret "$SECRET_FILE"

# Environment variables are read at start.
run kubectl -n "$NAMESPACE" rollout restart deploy/monitoring-grafana
run kubectl -n "$NAMESPACE" rollout status deploy/monitoring-grafana --timeout=5m
log "done: open Grafana in a private window and choose 'Sign in with Pocket ID'"
log "then commit $SECRET_FILE (encrypted)"
