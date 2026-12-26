# Move to another computer

Use this page to rebuild HomeLab on a new computer.

> [!WARNING]
> Practise this once before you need it. The [restore drill](backup-restore.md#restore-drill) is a good dry run.

## What you need first

| Item | Where it should be | If you do not have it |
|---|---|---|
| The backup drive | At hand | There is nothing to restore from |
| The restic password | Password manager, and a copy on the drive | The backups cannot be opened |
| The age private key | Password manager, and a copy on the drive | You must create new secrets ([secrets.md](secrets.md)) |
| The repo URL | GitHub | `git clone` fails |
| Your Tailscale login | Your account | Join the devices again by hand |

## The steps

```mermaid
flowchart TD
  a["1. Install Linux and tools"] --> b["2. Clone the repo, restore the age key"]
  b --> c["3. Run scripts 01, 03 and 05"]
  c --> d["4. Install Argo CD"]
  d --> e["5. Stop the apps that write data"]
  e --> f["6. restic restore"]
  f --> g["7. Start the apps and check"]
```

### 1. Prepare the computer

Install Linux. Then install the tools: `git`, `age`, `sops`, `restic`, `tailscale`, `helm`, `kubectl`. Install Docker only if you use `02-free-ram.sh`.

```bash
sudo systemctl enable --now tailscaled
sudo tailscale up
```

### 2. Clone the repo and restore the age key

```bash
git clone <your repo url> ~/HomeLab && cd ~/HomeLab
mkdir -p ~/.config/sops/age
install -m 600 /path/to/keys.txt ~/.config/sops/age/keys.txt    # the key from your password manager or the drive
```

The repo has every manifest. The key is the only thing it does not have.

> [!WARNING]
> Do **not** run `04-secrets.sh` with `APPLY=1`. It would make a new key, and your old secrets could no longer be opened.

### 3. Storage and k3s

Plug in the drive. Then run the scripts from [getting-started.md](getting-started.md): `01-preflight.sh`, `03-storage.sh` and `05-k3s.sh`. Skip `04-secrets.sh`. Skip `02-free-ram.sh` unless you need it.

If you have a separate big drive for media and files, mount it at `/srv/homelab/data` and `/srv/homelab/files` (in `/etc/fstab`) before you start the apps. No manifest changes are needed.

### 3b. GPU: keep it or drop it

**New PC has an NVIDIA GPU** (the Debian HomeLab PC has the GTX 1080): keep the GPU parts. Install the
NVIDIA driver and `nvidia-container-toolkit` with apt **before** `05-k3s.sh`, so k3s finds the `nvidia` runtime.
Pascal cards (GTX 10xx) need driver branch 550 or 580 and CUDA 12 images. Then skip to step 4.

**New PC has no GPU**: remove the GPU parts **before** step 4:

```bash
git rm apps/immich/values-gpu.yaml argocd/apps/nvidia-gpu.yaml
git commit -m "chore: drop GPU overlay for CPU-only PC" && git push
```

Immich then goes back to the plain CPU images. Your data does not change: face and search data
live in the database, transcoded videos live in the library. Do not install nvidia-container-toolkit on a PC without a GPU.
In Immich Admin → Video Transcoding set Hardware Acceleration back to **Disabled**.

### 4. Argo CD and the apps

```bash
APPLY=1 ./argocd/install.sh
```

Then run the `install.sh` of each app that has one (Immich, Vaultwarden, Nextcloud, Homarr, Pocket ID, request-status, then `platform/transcode/install.sh`). The encrypted secret files are already in the repo, so the scripts decrypt them with your age key and apply them. Argo CD then creates all the apps, with empty data.

### 5. Pause Argo CD and stop the apps

Argo CD would start the apps again while you restore. Pause it first, then stop the apps. The databases (StatefulSets) keep running, because you need them for the restore.

```bash
kubectl -n argocd scale statefulset argocd-application-controller --replicas=0
kubectl -n immich scale deploy --all --replicas=0
kubectl -n vaultwarden scale deploy --all --replicas=0
kubectl -n nextcloud scale deploy --all --replicas=0
```

### 6. Restore the data

First restore everything into a scratch folder. This never touches live data. Put it on the data disk (`/srv`), not in `/var/tmp`: the Immich library is far bigger than the system disk, and on the same disk you can `mv` folders instead of copying them.

```bash
export RESTIC_REPOSITORY=/mnt/backup/homelab-restic
sudo -E restic snapshots
# each app has its own snapshot: "latest" alone would only restore the newest one
for app in immich nextcloud vaultwarden; do
  sudo -E restic restore latest --tag "$app" --target /srv/homelab-restore --verify   # asks for the restic password
done
```

The new cluster named its volume folders itself, so the names differ from the old server. Look at them and copy each restored folder into the matching new one:

```bash
ls /srv/homelab/storage          # new folders, e.g. pvc-<id>_immich_immich-library
find /srv/homelab-restore/srv/homelab/storage -maxdepth 1    # restored folders
sudo rsync -a /srv/homelab-restore/srv/homelab/storage/<old immich-library folder>/ /srv/homelab/storage/<new immich-library folder>/
```

Do the same for the Vaultwarden data folder and the Nextcloud app folder (`..._nextcloud_nextcloud-html`). Nextcloud user files go to `/srv/homelab/files`:

```bash
sudo rsync -a /srv/homelab-restore/srv/homelab/files/ /srv/homelab/files/
```

Then load each database dump into its running Postgres pod:

```bash
dump=$(sudo find /srv/homelab-restore -name immich.pgdump)
sudo cat "$dump" | kubectl -n immich exec -i immich-postgres-0 -- \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists'
```

Repeat with `nextcloud.pgdump` and `nextcloud-postgres-0` in the `nextcloud` namespace. Nextcloud needs three more things:

- A dump holds no database users. Nextcloud logs in as `oc_admin` with the `dbpassword` from the restored `config/config.php`, so give `oc_admin` that password in `nextcloud-postgres-0` (`ALTER ROLE oc_admin PASSWORD '...'`) before you start Nextcloud.
- If the host name changed, replace it in `config.php` (`trusted_domains` and `overwritehost`).
- The backup turns on maintenance mode. After step 7, turn it off: `kubectl -n nextcloud exec deploy/nextcloud -c nextcloud -- runuser -u www-data -- php occ maintenance:mode --off`. Finally delete the scratch folder: `sudo rm -rf /srv/homelab-restore`.

### 7. Start the apps and check

Start Argo CD again. It brings every app back to its normal state.

```bash
kubectl -n argocd scale statefulset argocd-application-controller --replicas=1
```

Then check:

- [ ] Immich opens on the tailnet
- [ ] Old photos and videos open. The photo count matches the old server.
- [ ] Albums and face groups are there (the database restored)
- [ ] The phone app uploads a new photo to the new address
- [ ] Nextcloud and Vaultwarden open, and your data is there
- [ ] The nightly backup runs once on the new computer (`APPLY=1 ./platform/backup/install.sh`, then `sudo systemctl start homelab-backup.service`)

Keep the old computer and its data until every box is ticked.
