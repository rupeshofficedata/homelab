#!/usr/bin/env bash
# 03-storage.sh - create the data folders and set up the backup drive.
# Safe to run again: it skips what already exists.
# It touches only $HOMELAB_ROOT, $BACKUP_MOUNT and one line in /etc/fstab.
# It never formats the drive and never writes files onto it.
source "$(dirname "$0")/lib.sh"
need findmnt chattr lsblk blkid

data_parent=$(dirname "$HOMELAB_ROOT")
data_fs=$(findmnt -no FSTYPE -T "$data_parent")
[[ $data_fs == btrfs || $data_fs == ext4 || $data_fs == xfs ]] || die "$data_parent is $data_fs: use btrfs, ext4 or xfs"

# --- 1. Data folders --------------------------------------------------------------
#   k3s/      k3s system files
#   storage/  app volumes (databases, photo library, settings)
#   data/     media/{movies,tv} (Jellyfin reads them) and torrents/{movies,tv} (qBittorrent
#             writes them). One folder, so downloads can be hardlinked into the library.
#             A big media drive is mounted here (see apps/jellyfin/README.md).
#   files/    user files (Nextcloud)
# On btrfs, "chattr +C" turns off copy-on-write for storage/. This is faster for databases.
# Only NEW files get the setting, so run it while the folder is still empty.
# ext4 and xfs have no copy-on-write, so there is nothing to turn off.
run sudo mkdir -p "$HOMELAB_ROOT"/{k3s,storage,files}
# Skip data/ when a drive is mounted there: never write onto it.
if ! mountpoint -q "$HOMELAB_ROOT/data"; then
  run sudo mkdir -p "$HOMELAB_ROOT"/data/{media,torrents}/{movies,tv}
  run sudo chown -R "$(id -u):$(id -g)" "$HOMELAB_ROOT/data"
fi
if [[ $data_fs == btrfs ]]; then run sudo chattr +C "$HOMELAB_ROOT/storage"; fi

# --- 2. Empty mount point for the backup drive ---------------------------------------
# "chattr +i" makes the empty folder read-only. If the drive is unplugged,
# a backup can then never fill the main disk by accident.
# The drive can still mount on top of it. Set this while nothing is mounted there.
if mountpoint -q "$BACKUP_MOUNT"; then die "$BACKUP_MOUNT is mounted. Unmount it first."; fi
run sudo mkdir -p "$BACKUP_MOUNT"
run sudo chattr +i "$BACKUP_MOUNT"

# --- 3. Add the drive to /etc/fstab ---------------------------------------------------
# noauto = never mounted by itself: backup.sh mounts it for the nightly run and unmounts it
#          after, so the drive is idle (and safe to unplug) the rest of the day.
#          (An automount would stay mounted forever: Prometheus checks every disk's free
#          space every 15 s, and each check counts as using the drive.)
# nofail = the computer still boots if the drive is unplugged.
# To look at it yourself: sudo mount /mnt/backup ... sudo umount /mnt/backup
device=$(sudo blkid -L "$BACKUP_LABEL") || die "no drive has the label '$BACKUP_LABEL'"
uuid=$(sudo blkid -s UUID -o value "$device")
mounted_at=$(findmnt -rno TARGET -S "UUID=$uuid" || true)
[[ -z $mounted_at ]] || die "the drive is already mounted at $mounted_at. Unmount it first: udisksctl unmount -b /dev/disk/by-uuid/$uuid"

if grep -q " $BACKUP_MOUNT " /etc/fstab; then
  log "/etc/fstab already has a line for $BACKUP_MOUNT: nothing to add"
else
  fstab_line="UUID=$uuid $BACKUP_MOUNT exfat uid=$(id -u),gid=$(id -g),umask=022,noauto,nofail 0 0"
  run sudo sh -c "printf '%s\n' '$fstab_line' >> /etc/fstab"
  run sudo systemctl daemon-reload
fi
