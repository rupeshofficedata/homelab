#!/usr/bin/env bash
# install-vaultwarden-mirror.sh - set up the 5-minute Vaultwarden mirror: two restic repositories,
# the settings file and the timer. Safe to run again.
# Needs: the nightly backup installed first (install.sh makes the restic password file), and the
# Google login made once with rclone (the script tells you how if it is missing).
# Preview by default. Use APPLY=1 to do it.
HERE=$(cd "$(dirname "$0")" && pwd)
source "$HERE/../../bootstrap/scripts/lib.sh"
need restic rclone systemctl

PASSWORD_FILE=/etc/homelab/restic-password          # the same password as the nightly backup
LOCAL_REPO=$HOMELAB_ROOT/data/backups/vaultwarden-restic   # on the 4 TB media disk
RCLONE_CONFIG=/etc/homelab/rclone.conf              # the Google login, readable by root only
REMOTE_REPO=rclone:gdrive:homelab-vaultwarden-restic

# 1. The restic password must already be there.
sudo test -f "$PASSWORD_FILE" || die "$PASSWORD_FILE is missing: run platform/backup/install.sh first"

# 2. The Google login. Only you can make it: it opens a Google sign-in page.
if ! sudo grep -q '^\[gdrive\]' "$RCLONE_CONFIG" 2>/dev/null; then
  die "no Google Drive login yet. Make it once (answers in platform/backup/README.md):
    sudo rclone config --config $RCLONE_CONFIG
  then run this script again"
fi
run sudo chmod 600 "$RCLONE_CONFIG"

r() { sudo RCLONE_CONFIG="$RCLONE_CONFIG" restic --password-file "$PASSWORD_FILE" -r "$@"; }

# 3. The local repository on the 4 TB disk. A folder only root can open.
#    Refuse if the 4 TB disk is not mounted, so we never fill the main disk.
mountpoint -q "$HOMELAB_ROOT/data" || die "the 4 TB disk is not mounted at $HOMELAB_ROOT/data"
run sudo install -d -m 700 "$(dirname "$LOCAL_REPO")" "$LOCAL_REPO"
if [[ $APPLY == 1 ]] && ! sudo test -f "$LOCAL_REPO/config"; then
  r "$LOCAL_REPO" init
fi

# 4. The repository in Google Drive (made only if it is not there yet).
if [[ $APPLY == 1 ]] && ! r "$REMOTE_REPO" cat config >/dev/null 2>&1; then
  r "$REMOTE_REPO" init
fi

# 5. Write the settings file that vaultwarden-mirror.sh reads.
settings=$(mktemp)
trap 'rm -f "$settings"' EXIT
cat > "$settings" <<ENV
VAULTWARDEN_DATA_GLOB=$HOMELAB_ROOT/storage/*_vaultwarden_vaultwarden-data
PASSWORD_FILE=$PASSWORD_FILE
LOCAL_REPO=$LOCAL_REPO
REMOTE_REPO=$REMOTE_REPO
RCLONE_CONFIG=$RCLONE_CONFIG
STATE_DIR=/var/lib/homelab
ENV

# 6. Install the settings, the script and the timer. Then start the timer.
run sudo install -m 644 "$settings" /etc/homelab/vaultwarden-mirror.env
run sudo install -D -m 755 "$HERE/vaultwarden-mirror.sh" /usr/local/lib/homelab/vaultwarden-mirror.sh
run sudo install -m 644 "$HERE/vaultwarden-mirror.service" "$HERE/vaultwarden-mirror.timer" /etc/systemd/system/
run sudo systemctl daemon-reload
run sudo systemctl enable --now vaultwarden-mirror.timer
