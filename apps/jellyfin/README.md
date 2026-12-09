# apps/jellyfin/

A media server for movies and shows, published on your tailnet as `https://jellyfin.<tailnet>.ts.net` (see `docs/tailscale-services.md`).

## Files

| File | What it does |
|---|---|
| `jellyfin.yaml` | A 5 Gi volume (settings and database), the Deployment (non-root, no extra privileges, 2 Gi memory limit, the Intel iGPU), the media folder `/srv/homelab/media` mounted **read-only**, and a private NodePort 30096 |

Publish it: `bootstrap/scripts/06-tailscale-services.sh` (service `svc:jellyfin`).

## Where the media goes

The app reads media from the host folder `/srv/homelab/media`. That folder is the only agreement between the app and the machine:

- By default it is a normal folder on the main disk.
- For a big library, format a separate drive (for example ext4), mount it at `/srv/homelab/media` in `/etc/fstab`, and copy your media in. Nothing in the manifest changes.

- **Extra drives**: mount another drive in a **subfolder**, for example `/srv/homelab/media/old-movies`.
  Jellyfin sees it as `/media/old-movies`, live (the media mount uses `mountPropagation: HostToContainer`).
  Use the UUID, `nofail` (the server still boots without the drive) and, if Jellyfin should never change it, `ro`:

  ```fstab
  # an old NTFS drive full of movies, read-only
  UUID=<uuid-from-blkid>  /srv/homelab/media/old-movies  ntfs3  ro,nofail,x-systemd.device-timeout=15s,uid=1000,gid=1000,umask=022  0  0
  ```

  Create the folder first (`sudo install -d -o $USER /srv/homelab/media/old-movies`), then `sudo systemctl daemon-reload && sudo mount -a`.

In Jellyfin: Dashboard, Libraries, add a library and choose the folder `/media` (or a subfolder like `/media/movies`).

## Hardware transcoding (Intel iGPU)

Jellyfin uses the CPU's built-in Intel GPU (Quick Sync), not the NVIDIA card. The NVIDIA card's 8 GB of VRAM
stays free for Immich ML and the LLM, and the iGPU is otherwise idle.

Needs: the iGPU on in the BIOS (Primary display **IGFX**) and `argocd/apps/intel-gpu.yaml`.

Turn it on once in Jellyfin: **Dashboard, Playback, Transcoding**:

| Setting | Value |
|---|---|
| Hardware acceleration | **Intel QuickSync (QSV)** |
| QSV device | `/dev/dri/renderD128` |
| Enable hardware decoding for | **H264** and **HEVC** only (see below) |
| Hardware encoding | on |
| Intel Low-Power H.264 / HEVC encoder | **off** (Skylake does not support it well) |
| Allow encoding in HEVC format | off (H.264 plays everywhere) |

What the HD 530 (Skylake) does in hardware, checked with `vainfo`:

| Format | Decode | Encode |
|---|---|---|
| H.264 | yes | yes |
| HEVC 8-bit | yes | yes |
| HEVC 10-bit, VP9, AV1 | **no** | no |

So **do not tick HEVC 10bit, VP9 or AV1**. For those files the CPU decodes and the iGPU still encodes.
Direct play (TVs and phone apps that support the format) never transcodes at all.

Check it works: play a file in the browser at a lower quality, then Dashboard, Activity shows `(HW)` in the transcode info.

## Known gaps

- **Media files are not backed up** (too big for the backup drive). Settings, users and watch history are: see `platform/backup/`.
