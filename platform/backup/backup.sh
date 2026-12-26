#!/usr/bin/env bash
# backup.sh - the nightly backup. It copies Immich, Vaultwarden, Nextcloud, Jellyfin and the arr apps to the
# external drive with restic (an encrypted backup tool).
# install.sh copies it to /usr/local/lib/homelab/. systemd runs it as root every night.
# Settings come from /etc/homelab/backup.env (written by install.sh).
set -euo pipefail

source /etc/homelab/backup.env
# Variables in backup.env:
#   REPO PASSWORD_FILE KUBECONFIG MOUNT STATE_DIR
#   IMMICH_LIBRARY_GLOB VAULTWARDEN_DATA_GLOB NEXTCLOUD_APP_GLOB NEXTCLOUD_FILES
#   JELLYFIN_CONFIG_GLOB ARR_CONFIG_GLOB HOMARR_DATA_GLOB (optional: older backup.env files do not have them)

export RESTIC_REPOSITORY=$REPO
export RESTIC_PASSWORD_FILE=$PASSWORD_FILE
export RESTIC_CACHE_DIR=${CACHE_DIRECTORY:-/var/cache/restic}   # systemd provides this folder
export KUBECONFIG

TAG_HOST=homelab   # a fixed name keeps "keep the last N" rules stable, even if the PC is renamed

dump_dir=$(mktemp -d -p /var/tmp)    # holds the database dumps until restic has saved them
nextcloud_is_locked=no
we_mounted_drive=no                  # unmount at the end only a mount this script made

# Always runs when the script ends, even after an error.
cleanup() {
  if [[ $nextcloud_is_locked == yes ]]; then
    nextcloud_occ maintenance:mode --off >/dev/null 2>&1 || true   # never leave Nextcloud locked
  fi
  rm -rf "$dump_dir"
  if [[ $we_mounted_drive == yes ]]; then
    sync; umount "$MOUNT" 2>/dev/null || true   # the drive is idle (safe to unplug) until the next run
  fi
}
trap cleanup EXIT

fail() { echo "$*" >&2; exit 1; }

# --- Helper functions ------------------------------------------------------------

# first_match PATTERN  Print the first folder that matches the pattern (empty if none).
# The app volumes have a generated name, so we find them with a pattern.
first_match() { compgen -G "$1" | head -1 || true; }

# dump_database NAMESPACE POD FILE  Save a copy of a Postgres database into FILE.
# A dump is safe while the database runs. Copying the live database files is not.
dump_database() {
  local namespace=$1 pod=$2 file=$3
  kubectl -n "$namespace" exec "$pod" -- \
    sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$file"
  [[ -s $file ]] || fail "the database dump is empty: $file"
}

# nextcloud_occ ARGS...  Run Nextcloud's command line tool (occ) inside its pod.
nextcloud_occ() {
  kubectl -n nextcloud exec deploy/nextcloud -c nextcloud -- su -s /bin/sh www-data -c "php occ $*"
}

# sqlite_copy SOURCE TARGET  Safe copy of a SQLite database that is in use (SQLite's online backup).
sqlite_copy() {
  python3 -I -c 'import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
src.backup(dst); dst.close(); src.close()' "$1" "$2"
}

# keep_recent TAG MONTHS  Delete old snapshots. Keep 7 daily, 4 weekly and MONTHS monthly ones.
keep_recent() {
  restic forget --host "$TAG_HOST" --tag "$1" --group-by host,tags --keep-daily 7 --keep-weekly 4 --keep-monthly "$2" --prune
}

# --- 1. Is the drive there? ----------------------------------------------------------
# The drive is "noauto" in /etc/fstab: it is mounted only while a backup runs, so it is
# idle the rest of the day. If someone already mounted it, use that mount and leave it.
# A real backup repository has a file called "config". The empty folder on the main disk
# does not, so a missing drive stops the backup here and can never fill the main disk.
if ! mountpoint -q "$MOUNT"; then
  mount "$MOUNT" && we_mounted_drive=yes || true
fi
[[ -f $REPO/config ]] || fail "backup repository not found at $REPO (is the drive plugged in?)"

# --- 2. Immich: photo library + database ---------------------------------------------
library=$(first_match "$IMMICH_LIBRARY_GLOB")
[[ -n $library ]] || fail "Immich library folder not found: $IMMICH_LIBRARY_GLOB"
dump_database immich immich-postgres-0 "$dump_dir/immich.pgdump"
restic backup "$library" "$dump_dir/immich.pgdump" --tag immich --host "$TAG_HOST"
keep_recent immich 6

# --- 3. Vaultwarden: passwords ---------------------------------------------------------
# Skipped when the app is not installed.
# The SQLite file is in use, so ask the app for a safe copy first.
vaultwarden_data=$(first_match "$VAULTWARDEN_DATA_GLOB")
if [[ -n $vaultwarden_data ]]; then
  kubectl -n vaultwarden exec deploy/vaultwarden -- /vaultwarden backup
  restic backup "$vaultwarden_data" --tag vaultwarden --host "$TAG_HOST"
  keep_recent vaultwarden 12
fi

# --- 4. Nextcloud: files + database ----------------------------------------------------
# Skipped when the app is not installed.
# Maintenance mode stops writes, so the database and the files match each other.
nextcloud_app=$(first_match "$NEXTCLOUD_APP_GLOB")
if [[ -n $nextcloud_app ]]; then
  nextcloud_occ maintenance:mode --on
  nextcloud_is_locked=yes
  dump_database nextcloud nextcloud-postgres-0 "$dump_dir/nextcloud.pgdump"
  restic backup "$nextcloud_app" "$NEXTCLOUD_FILES" "$dump_dir/nextcloud.pgdump" --tag nextcloud --host "$TAG_HOST"
  nextcloud_occ maintenance:mode --off
  nextcloud_is_locked=no
  keep_recent nextcloud 12
fi

# --- 5. Jellyfin: users, settings, watch history ------------------------------------
# Skipped when the app is not installed. Movies and shows are not saved here.
# The database is in use: save safe copies and leave out the live files and the logs.
# Scrubbing previews (data/trickplay, ~8 GB) are left out too: Jellyfin rebuilds them.
jellyfin_config=$(first_match "${JELLYFIN_CONFIG_GLOB:-/nonexistent}")
if [[ -n $jellyfin_config ]]; then
  mkdir -p "$dump_dir/jellyfin-db"
  for db in "$jellyfin_config"/data/*.db; do
    [[ -e $db ]] && sqlite_copy "$db" "$dump_dir/jellyfin-db/$(basename "$db")"
  done
  restic backup "$jellyfin_config" "$dump_dir/jellyfin-db" --tag jellyfin --host "$TAG_HOST" \
    --exclude "$jellyfin_config/data/*.db" --exclude "$jellyfin_config/data/*.db-*" \
    --exclude "$jellyfin_config/log" --exclude "$jellyfin_config/data/transcodes" \
    --exclude "$jellyfin_config/data/trickplay"
  keep_recent jellyfin 6
fi

# --- 6. Arr apps: Radarr, Sonarr, Prowlarr, Seerr settings and history ---------------
# Skipped when the apps are not installed. Each app has its own config volume.
# Same idea as Jellyfin: safe copies of the databases, then the folders without the live
# database files, the logs, the poster cache and the apps' own zip backups.
mapfile -t arr_configs < <(compgen -G "${ARR_CONFIG_GLOB:-/nonexistent}" || true)
if (( ${#arr_configs[@]} )); then
  arr_excludes=()
  for dir in "${arr_configs[@]}"; do
    app=${dir##*_arr_}   # e.g. radarr-config
    mkdir -p "$dump_dir/arr-db/$app"
    for db in "$dir"/*.db "$dir"/db/*.sqlite3; do
      [[ -e $db && $(basename "$db") != logs.db ]] && sqlite_copy "$db" "$dump_dir/arr-db/$app/$(basename "$db")"
    done
    # Anchored to the app folder, so the safe copies in $dump_dir are kept.
    for x in "*.db" "*.db-*" "db/*.sqlite3*" logs MediaCover Backups cache; do
      arr_excludes+=(--exclude "$dir/$x")
    done
  done
  restic backup "${arr_configs[@]}" "$dump_dir/arr-db" --tag arr --host "$TAG_HOST" "${arr_excludes[@]}"
  keep_recent arr 6
fi

# --- 6b. Homarr: start page users, boards and the app keys it stores ------------------------
# Skipped when the app is not installed. The saved app keys are encrypted with the key in
# secrets/homarr.enc.yaml, so a restore needs that secret too. Redis is only a cache.
homarr_data=$(first_match "${HOMARR_DATA_GLOB:-/nonexistent}")
if [[ -n $homarr_data ]]; then
  mkdir -p "$dump_dir/homarr-db"
  sqlite_copy "$homarr_data/db/db.sqlite" "$dump_dir/homarr-db/db.sqlite"
  restic backup "$homarr_data" "$dump_dir/homarr-db" --tag homarr --host "$TAG_HOST" \
    --exclude "$homarr_data/db/db.sqlite" --exclude "$homarr_data/db/db.sqlite-*" --exclude "$homarr_data/redis"
  keep_recent homarr 6
fi

# --- 6c. Pocket ID: users, passkeys and connected apps ----------------------------------------
# Skipped when the app is not installed. A restore also needs the key in secrets/pocket-id.enc.yaml.
pocket_id_data=$(first_match "${POCKET_ID_DATA_GLOB:-/nonexistent}")
if [[ -n $pocket_id_data ]]; then
  mkdir -p "$dump_dir/pocket-id-db"
  for db in "$pocket_id_data"/*.db; do
    [[ -e $db ]] && sqlite_copy "$db" "$dump_dir/pocket-id-db/$(basename "$db")"
  done
  restic backup "$pocket_id_data" "$dump_dir/pocket-id-db" --tag pocket-id --host "$TAG_HOST" \
    --exclude "$pocket_id_data/*.db" --exclude "$pocket_id_data/*.db-*"
  keep_recent pocket-id 6
fi

# --- 7. Integrity check (Sundays) ----------------------------------------------------
# Check the repository structure and read a random 5% of the data.
# Over many weeks this finds damage without reading everything each time.
if [[ $(date +%u) == 7 ]]; then restic check --read-data-subset=5%; fi

# --- 8. Record that the backup worked --------------------------------------------------
# The .prom file is read by Prometheus. The alert BackupStale fires when it gets old.
mkdir -p "$STATE_DIR"
now=$(date +%s)
echo "$now" > "$STATE_DIR/last-backup-success"
echo "homelab_backup_last_success_timestamp_seconds $now" > "$STATE_DIR/homelab_backup.prom.tmp"
mv "$STATE_DIR/homelab_backup.prom.tmp" "$STATE_DIR/homelab_backup.prom"
