#!/usr/bin/env bash
# install.sh - make the secret for the "Coming to Jellyfin" card (apps/request-status).
# Run it once, before Argo CD deploys the app (argocd/apps/request-status.yaml).
# The Seerr, Radarr and Sonarr keys are read from each app's own config file (needs sudo); they are never printed.
# The Jellyfin key you make yourself: Jellyfin -> Dashboard -> API Keys -> "+" -> name it request-status,
# then paste it when asked (the typing is hidden).
# To change a key: delete secrets/request-status.enc.yaml and run this again.
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sops sudo python3 tailscale

SECRET_FILE=secrets/request-status.enc.yaml
STORAGE=${STORAGE:-/srv/homelab/storage}

# app_key APP  Print the API key from APP's config volume (arr_<app>-config).
app_key() {
  local dir; dir=$(sudo -n sh -c "ls -d $STORAGE/*_arr_$1-config" 2>/dev/null | head -1)
  [[ -n $dir ]] || die "no config folder for $1 under $STORAGE"
  if [[ $1 == seerr ]]; then
    sudo -n python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["main"]["apiKey"])' "$dir/settings.json"
  else
    sudo -n python3 -c 'import re,sys; print(re.search(r"<ApiKey>([^<]+)</ApiKey>", open(sys.argv[1]).read()).group(1))' "$dir/config.xml"
  fi
}

request_status_secret() {
  local jf
  read -rsp "Jellyfin API key for request-status (hidden): " jf; echo >&2
  [[ -n $jf ]] || die "no Jellyfin key given"
  cat <<YAML
apiVersion: v1
kind: Secret
metadata: {name: request-status, namespace: request-status}
stringData:
  SEERR_KEY: "$(app_key seerr)"
  RADARR_KEY: "$(app_key radarr)"
  SONARR_KEY: "$(app_key sonarr)"
  JELLYFIN_KEY: "$jf"
  FRAME_ANCESTOR: "https://$(app_host home)"
  SEERR_PUBLIC: "https://$(app_host seerr)"
YAML
}

create_namespace request-status
create_secret_file "$SECRET_FILE" request_status_secret
apply_secret "$SECRET_FILE"
log "next: Argo CD deploys the app; then APPLY=1 ./bootstrap/scripts/06-tailscale-services.sh publishes svc:status"
