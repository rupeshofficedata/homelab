#!/usr/bin/env bash
# install.sh - make the encryption key Homarr uses for the app keys it stores (Jellyfin, Radarr, ...).
# Run it once, before Argo CD deploys the app (argocd/apps/homarr.yaml).
# Keep the key: without it, a restored Homarr database cannot read its saved app keys.
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sops openssl

SECRET_FILE=secrets/homarr.enc.yaml

homarr_secret() {
  cat <<YAML
apiVersion: v1
kind: Secret
metadata: {name: homarr, namespace: homarr}
stringData: {encryption-key: "$(openssl rand -hex 32)"}
YAML
}

create_namespace homarr
create_secret_file "$SECRET_FILE" homarr_secret
apply_secret "$SECRET_FILE"
