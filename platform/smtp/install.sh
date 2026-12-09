#!/usr/bin/env bash
# install.sh - let the apps send email through a Gmail account (app password).
# Asks for the address and the app password, stores them encrypted in
# secrets/smtp-<namespace>.enc.yaml and sends them to the cluster.
# Apps that use it: Vaultwarden (password hint, new-device alerts, invites)
# and Grafana (alerts). Nextcloud and Immich keep their mail settings in
# their own admin pages (see README.md).
# Run it again to change the account or the password.
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sops tailscale python3

NAMESPACES=(vaultwarden monitoring)   # one secret named "smtp" in each
SMTP_HOST=smtp.gmail.com
SMTP_PORT=465                         # SMTPS (TLS from the start)

if [[ $APPLY != 1 ]]; then
  for ns in "${NAMESPACES[@]}"; do
    printf '  $ write secrets/smtp-%s.enc.yaml and apply secret %s/smtp\n' "$ns" "$ns"
  done
  log "DRY RUN: nothing changes. Run again with APPLY=1 to apply."
  exit 0
fi

# Typed here, never written to disk unencrypted, never shown.
read -rp "Gmail address: " address
read -rsp "Gmail app password (16 letters, spaces are fine): " password; echo
password=${password// /}
[[ $address == *@* && ${#password} -ge 16 ]] || die "that does not look like an address and an app password"

smtp_secret() {
  cat <<YAML
apiVersion: v1
kind: Secret
metadata: {name: smtp, namespace: $1}
stringData:
  enabled: "true"
  host: "$SMTP_HOST"
  port: "$SMTP_PORT"
  host-port: "$SMTP_HOST:$SMTP_PORT"
  username: "$address"
  password: "$password"
  from: "$address"
  grafana-url: "https://$(app_host grafana)"
YAML
}

for ns in "${NAMESPACES[@]}"; do
  file=secrets/smtp-$ns.enc.yaml
  smtp_secret "$ns" | sops -e --filename-override "$file" --input-type yaml --output-type yaml /dev/stdin > "$file.tmp" \
    || { rm -f "$file.tmp"; die "could not encrypt $file"; }
  mv "$file.tmp" "$file"
  create_namespace "$ns"
  apply_secret "$file"
done
unset password

# Environment variables are read at start: restart the apps that use them.
run kubectl -n vaultwarden rollout restart deploy/vaultwarden
run kubectl -n monitoring rollout restart deploy/monitoring-grafana
log "Done. Commit the new secrets/smtp-*.enc.yaml files."
