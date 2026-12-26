#!/usr/bin/env bash
# install.sh - make the secret for Pocket ID: its address and the key that protects its data.
# Run it once, before Argo CD deploys the app (argocd/apps/pocket-id.yaml).
# Keep the key: without it, a restored Pocket ID database is useless. The address must not change later:
# passkeys are tied to it.
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sops openssl tailscale python3

SECRET_FILE=secrets/pocket-id.enc.yaml

pocket_id_secret() {
  cat <<YAML
apiVersion: v1
kind: Secret
metadata: {name: pocket-id, namespace: pocket-id}
stringData:
  APP_URL: "https://$(app_host id)"
  ENCRYPTION_KEY: "$(openssl rand -hex 32)"
YAML
}

create_namespace pocket-id
create_secret_file "$SECRET_FILE" pocket_id_secret
apply_secret "$SECRET_FILE"
log "next: Argo CD deploys the app; then APPLY=1 ./bootstrap/scripts/06-tailscale-services.sh publishes svc:id"
log "then open https://id.<tailnet>.ts.net AT ONCE: the first visitor becomes the admin"
