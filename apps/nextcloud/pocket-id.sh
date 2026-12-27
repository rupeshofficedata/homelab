#!/usr/bin/env bash
# pocket-id.sh - add "Sign in with Pocket ID" (passkey) to Nextcloud. Password login stays on.
# First make the client in Pocket ID: see "Connect Nextcloud" in apps/pocket-id/README.md.
# It asks for the client ID and secret. Safe to run again, for example with a new secret.
# Preview by default. Use APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl

NAMESPACE=${NAMESPACE:-nextcloud}
ISSUER=${ISSUER:-http://pocket-id.pocket-id.svc.cluster.local:1411}   # inside address, as in Immich
occ() { run kubectl -n "$NAMESPACE" exec deploy/nextcloud -c nextcloud -- su -s /bin/sh www-data -c "php occ $*"; }

client_id='' client_secret=''
if [[ $APPLY == 1 ]]; then
  read -rp  "Client ID from Pocket ID: " client_id
  read -rsp "Client secret (hidden): " client_secret; echo
  [[ $client_id =~ ^[A-Za-z0-9-]+$ && -n $client_secret ]] || die "client ID or secret is missing or has odd characters"
fi

# 1. The official sign-in app.
apps=''
if [[ $APPLY == 1 ]]; then apps=$(occ app:list --enabled); fi
if [[ $apps != *user_oidc:* ]]; then occ app:install user_oidc; fi

# 2. Nextcloud blocks requests to private addresses, and Pocket ID has one.
occ config:system:set allow_local_remote_servers --value=true --type=boolean

# 3. Never create accounts: only people who already have a Nextcloud account get in.
occ config:system:set user_oidc auto_provision --value=false --type=boolean
occ "config:system:set user_oidc login_label --value='Sign in with Pocket ID'"

# 4. Connect. The Pocket ID label "nextcloud_user" says which Nextcloud account belongs to a person.
#    Not the Pocket ID username: people may change that themselves, for example to "admin".
#    The secret goes in through stdin, so it never shows up in a process list.
if [[ $APPLY == 1 ]]; then
  printf '%s' "$client_secret" | kubectl -n "$NAMESPACE" exec -i deploy/nextcloud -c nextcloud -- su -s /bin/sh www-data -c "
    OIDC_SECRET=\$(cat) php occ user_oidc:provider pocketid --clientid='$client_id' --clientsecret-env=OIDC_SECRET \
      --discoveryuri='$ISSUER/.well-known/openid-configuration' --scope='openid email profile' \
      --unique-uid=0 --mapping-uid=nextcloud_user" >/dev/null || die "Nextcloud did not accept the settings"
  log "done: open Nextcloud in a private window and choose 'Sign in with Pocket ID'"
fi
