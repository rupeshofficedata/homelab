#!/usr/bin/env bash
# vaultwarden-mirror.sh - a copy of the password vault within minutes of any change.
# A systemd timer runs it every 5 minutes. If the Vaultwarden data changed since the last good run,
# it makes a safe copy and saves it with restic (encrypted) to two places, each on its own:
#   LOCAL_REPO   a folder on the 4 TB media disk (a different disk from the vault)
#   REMOTE_REPO  Google Drive, through rclone
# If one place fails, the other still gets the copy, and the failed one is tried again next time.
# It only reads the vault folder; it never writes there.
# Settings come from /etc/homelab/vaultwarden-mirror.env (written by install-vaultwarden-mirror.sh).
set -euo pipefail

source "${VW_MIRROR_ENV:-/etc/homelab/vaultwarden-mirror.env}"
# Variables in the env file:
#   VAULTWARDEN_DATA_GLOB PASSWORD_FILE LOCAL_REPO REMOTE_REPO STATE_DIR
#   RCLONE_CONFIG (optional: where rclone keeps the Google login)
#   STAGING_DIR   (optional: where the copy waits for restic; default /var/tmp/vaultwarden-mirror)
# MIRROR_TIMEOUT (environment, optional): longest time one restic call may take (default 15m).

export RESTIC_PASSWORD_FILE=$PASSWORD_FILE
export RESTIC_CACHE_DIR=${CACHE_DIRECTORY:-/var/cache/restic}   # systemd provides this folder
[[ -n ${RCLONE_CONFIG:-} ]] && export RCLONE_CONFIG

TAG=vaultwarden-mirror
TAG_HOST=homelab   # a fixed name keeps the "keep" rules stable, even if the PC is renamed
STAGING=${STAGING_DIR:-/var/tmp/vaultwarden-mirror}
LIMIT=${MIRROR_TIMEOUT:-15m}   # a hung upload must not block the next runs (and the other place)

mkdir -p "$STATE_DIR"

# Only one run at a time. If the last run is still busy (a slow upload), skip this turn.
exec 9> "$STATE_DIR/vaultwarden-mirror.lock"
if ! flock -n 9; then
  echo "the last run is still running, skipping this one"
  exit 0
fi

# --- Helper functions ------------------------------------------------------------

# sqlite_copy SOURCE TARGET  Safe copy of a SQLite database that is in use (SQLite's online backup).
# It also takes in the changes that still sit in the -wal file.
sqlite_copy() {
  python3 -I -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()' "$1" "$2"
}

# vault_files FOLDER  List what we copy: the database (+ its -wal), the key, the settings,
# attachments and Sends. Not the old db_*.sqlite3 copies, icon_cache or tmp.
vault_files() {
  local dir=$1
  find "$dir" -maxdepth 1 -type f \( -name db.sqlite3 -o -name db.sqlite3-wal -o -name 'rsa_key*' -o -name config.json \)
  find "$dir/attachments" "$dir/sends" -type f 2>/dev/null || true
}

# fingerprint FOLDER  Changes when any copied file changes (name, size or time).
fingerprint() { vault_files "$1" | xargs -r -d '\n' stat -c '%n %s %Y.%y' | sort | sha256sum | cut -d' ' -f1; }

# mark_ok TARGET  Remember that TARGET (local or remote) holds the latest data now.
mark_ok() { date +%s > "$STATE_DIR/vaultwarden-mirror-last-$1"; }

# write_metric  The .prom file is read by Prometheus. The alert VaultwardenMirrorStale fires when it gets old.
write_metric() {
  local target file=$STATE_DIR/vaultwarden_mirror.prom
  for target in local remote; do
    [[ -f $STATE_DIR/vaultwarden-mirror-last-$target ]] || continue
    echo "homelab_vaultwarden_mirror_last_success_timestamp_seconds{target=\"$target\"} $(cat "$STATE_DIR/vaultwarden-mirror-last-$target")"
  done > "$file.tmp"
  mv "$file.tmp" "$file"
}

# save_to TARGET REPO FOLDER  Back FOLDER up to REPO. Once a day also delete old snapshots.
save_to() {
  local target=$1 repo=$2 folder=$3 today
  (cd "$folder" && timeout "$LIMIT" restic -r "$repo" backup . --tag "$TAG" --host "$TAG_HOST" --quiet) || return 1
  today=$(date +%F)
  if [[ $(cat "$STATE_DIR/vaultwarden-mirror-pruned-$target" 2>/dev/null) != "$today" ]]; then
    # Every change of the last 2 days, then one per day for 30 days, then one per month for a year.
    #: all mirror snapshots form one series, whatever folder they came from.
    timeout "$LIMIT" restic -r "$repo" forget --host "$TAG_HOST" --tag "$TAG" --group-by host,tags \
      --keep-within 2d --keep-daily 30 --keep-monthly 12 --prune --quiet || return 1
    echo "$today" > "$STATE_DIR/vaultwarden-mirror-pruned-$target"
  fi
}

# --- 1. Is Vaultwarden there? ---------------------------------------------------------
vault=$(compgen -G "$VAULTWARDEN_DATA_GLOB" | head -1 || true)
if [[ -z $vault ]]; then
  echo "Vaultwarden is not installed (no folder matches $VAULTWARDEN_DATA_GLOB), nothing to do"
  exit 0
fi

# --- 2. Anything new since the last good run? ------------------------------------------
# The fingerprint is saved only after both places got the copy, so "same fingerprint"
# also means both places are up to date.
now_print=$(fingerprint "$vault")
if [[ $now_print == "$(cat "$STATE_DIR/vaultwarden-mirror.fingerprint" 2>/dev/null)" ]]; then
  mark_ok local; mark_ok remote; write_metric
  exit 0
fi

# --- 3. Safe copy into a private staging folder ------------------------------------------
# Always the same folder: restic then sees one series and only reads what changed.
# Wiped first, so a copy left by a killed run never lingers.
staging=$STAGING
rm -rf "$staging"
mkdir -m 700 "$staging"                  # readable by us only: it holds the vault copy
trap 'rm -rf "$staging"' EXIT
sqlite_copy "$vault/db.sqlite3" "$staging/db.sqlite3"
for item in "$vault"/rsa_key* "$vault/config.json" "$vault/attachments" "$vault/sends"; do
  [[ -e $item ]] && cp -a "$item" "$staging/"
done

# --- 4. Save it to both places, each on its own -----------------------------------------
failed=()
if save_to local  "$LOCAL_REPO"  "$staging"; then mark_ok local;  else failed+=(local);  fi
if save_to remote "$REMOTE_REPO" "$staging"; then mark_ok remote; else failed+=(remote); fi
write_metric

if (( ${#failed[@]} > 0 )); then
  echo "saving failed for: ${failed[*]} (will try again in 5 minutes)" >&2
  exit 1
fi
echo "$now_print" > "$STATE_DIR/vaultwarden-mirror.fingerprint"
echo "vault changed: saved to local and remote"
