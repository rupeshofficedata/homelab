# platform/backup/

The nightly encrypted backup of Immich, Vaultwarden, Nextcloud, and the settings of Jellyfin and the arr apps to the external drive, using restic.

> [!NOTE]
> This is a **systemd timer** on the host, not a Kubernetes CronJob. `restic` and `kubectl` run on the host, which mounts the drive only while the backup runs. The reason is in [decisions.md](../../docs/decisions.md#10-backup-runs-from-a-systemd-timer-not-a-cronjob).

## Files

| File | What it does |
|---|---|
| `backup.sh` | The backup. `install.sh` copies it to `/usr/local/lib/homelab/`. systemd runs it as root. |
| `homelab-backup.service` | Runs `backup.sh` once, at low CPU and disk priority |
| `homelab-backup.timer` | Starts the service every night at 02:30 (plus up to 10 random minutes). `Persistent=true` runs it at the next start if the computer was off. |
| `install.sh` | Creates the backup password, creates the restic repository, installs the settings and the units, turns the timer on |
| `vaultwarden-mirror.sh` | Every 5 minutes: if the vault changed, a safe copy goes to the 4 TB disk and to Google Drive (two restic repositories) |
| `vaultwarden-mirror.service` / `.timer` | Run the mirror every 5 minutes, at low priority |
| `install-vaultwarden-mirror.sh` | Creates both mirror repositories, installs the settings and the units, turns the timer on |
| `test-vaultwarden-mirror.sh` | Tests the mirror against a fake vault (no root, no network): `bash platform/backup/test-vaultwarden-mirror.sh` |

## What `backup.sh` does

```mermaid
flowchart TD
  a["mount /mnt/backup<br/>(unless already mounted)"] --> b{"repository<br/>'config' file there?"}
  b -- no --> x["stop: drive missing"]
  b -- yes --> c["Immich: dump + library"] --> d["Vaultwarden: safe copy + data"] --> e["Nextcloud: maintenance on, dump + files, maintenance off"]
  e --> j["Jellyfin: safe copy of the database + config folder"] --> k["Arr apps: safe copies of the databases + config folders"] --> f["Remove old snapshots<br/>(after each app)"] --> g{"Sunday?"}
  g -- yes --> h["restic check (5% of the data)"] --> i["write the success time"]
  g -- no --> i
  i --> u["unmount the drive<br/>(if this run mounted it)"]
```

Vaultwarden, Nextcloud, Jellyfin and the arr apps are skipped if they are not installed.

## Ideas worth knowing

- **The drive guard.** The empty mount point on the main disk is read-only and has no restic `config` file. A missing drive stops the job instead of filling the main disk.
- **`pg_dump` instead of copying database files.** A dump is consistent while the database runs. The library files are copied live, so a photo uploaded during the backup may be in one and not in the other.
- **`--host homelab`.** A fixed name keeps the "keep the last N snapshots" rules stable, even if the computer is renamed.
- **The success time.** `/var/lib/homelab/last-backup-success` and `homelab_backup.prom`. Prometheus reads the `.prom` file, and the `BackupStale` alert fires when it is older than 26 hours.
- **A cleanup that always runs.** `backup.sh` has a `trap cleanup EXIT`. Even after an error it turns Nextcloud maintenance mode off and deletes the temporary dumps.

## Use it

```bash
APPLY=1 ./platform/backup/install.sh          # install or update
sudo systemctl start homelab-backup.service   # run a backup now
journalctl -u homelab-backup.service -e       # read the log
systemctl list-timers homelab-backup.timer    # when is the next run?
sudo restic -r /mnt/backup/homelab-restic --password-file /etc/homelab/restic-password snapshots
```

After you change `backup.sh`, run `install.sh` again. systemd runs the installed copy.

How to restore: [docs/backup-restore.md](../../docs/backup-restore.md). How to check that it works: [docs/health-check.md](../../docs/health-check.md).

## Vaultwarden mirror (every 5 minutes)

The nightly backup alone could lose a password saved during the day. The mirror closes that gap.

- **When:** every 5 minutes. It does nothing if the vault did not change (it compares names, sizes and times of the files, including the `-wal` file that holds the newest changes).
- **What:** a safe SQLite copy of `db.sqlite3`, plus `rsa_key*`, `config.json`, `attachments/` and `sends/`. Not the old `db_*.sqlite3` copies or `icon_cache/`. It never writes into the vault folder.
- **Where:** two restic repositories, same password as the nightly backup:
  - `/srv/homelab/data/backups/vaultwarden-restic` on the 4 TB disk (a different disk from the vault)
  - `rclone:gdrive:homelab-vaultwarden-restic` in Google Drive (offsite; Google only sees encrypted files)
- **Each place on its own:** if Google is offline, the 4 TB copy is still made, and Google is tried again next time.
- **Kept:** every change for 2 days, then one per day for 30 days, then one per month for a year.
- **Alert:** `VaultwardenMirrorStale` fires when a place has had no good copy for 1 hour.

### Install

1. Make the Google login once, in your own terminal (nobody else should see the token):
   ```bash
   sudo rclone config --config /etc/homelab/rclone.conf
   ```
   Answers: `n` (new remote) → name `gdrive` → storage `drive` → client_id and client_secret: Enter →
   scope `drive.file` (only files rclone makes; it cannot see your other files) → service account: Enter →
   advanced: `n` → auto config: `n` (the server has no browser). rclone prints a command `rclone authorize "drive" "..."`:
   run it on a computer with a browser and rclone installed (Windows: `winget install Rclone.Rclone`), sign in to Google,
   and paste the result back. Shared drive: `n` → `y` to keep → `q` to quit.
2. Install: `APPLY=1 ./platform/backup/install-vaultwarden-mirror.sh`

### Use it

```bash
systemctl list-timers vaultwarden-mirror.timer    # next run
journalctl -u vaultwarden-mirror -e               # log
cat /var/lib/homelab/vaultwarden_mirror.prom      # last good copy per place (Unix time)
sudo restic -r /srv/homelab/data/backups/vaultwarden-restic --password-file /etc/homelab/restic-password snapshots
sudo RCLONE_CONFIG=/etc/homelab/rclone.conf restic -r rclone:gdrive:homelab-vaultwarden-restic --password-file /etc/homelab/restic-password snapshots
```

After you change `vaultwarden-mirror.sh`, run `install-vaultwarden-mirror.sh` again. systemd runs the installed copy.
How to restore: [docs/backup-restore.md](../../docs/backup-restore.md#vaultwarden-mirror).


- Two copies in one place for Immich, Nextcloud and Jellyfin: the live data and the drive. Only Vaultwarden has an offsite copy (Google Drive). For the rest, an offsite copy is on the [roadmap](../../docs/roadmap.md).
- The restic password is saved in `/etc/homelab/restic-password`, readable by root, so the timer can run with nobody logged in.
