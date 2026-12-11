# apps/jellyfin/

A media server for movies and shows, published on your tailnet as `https://jellyfin.<tailnet>.ts.net` (see `docs/tailscale-services.md`).

## Files

| File | What it does |
|---|---|
| `jellyfin.yaml` | A 5 Gi volume (settings and database), the Deployment (non-root, no extra privileges, 2 Gi memory limit, the Intel iGPU), the media folder `/srv/homelab/data/media` mounted **read-only** at `/media`, and a private NodePort 30096 |

Publish it: `bootstrap/scripts/06-tailscale-services.sh` (service `svc:jellyfin`).

## Where the media goes

The app reads media from the host folder `/srv/homelab/data/media`. It uses the
[TRaSH Guides](https://trash-guides.info/File-and-Folder-Structure/) layout, shared with qBittorrent
(and later Radarr/Sonarr):

```
/srv/homelab/data           one filesystem, so downloads can be hardlinked into the library
├── media/movies            Jellyfin library "Movies"  (/media/movies in the pod)
├── media/tv                Jellyfin library "Shows"   (/media/tv in the pod)
├── torrents/movies         qBittorrent downloads      (/data/torrents in its pod)
└── torrents/tv
```

- By default it is a normal folder on the main disk (`bootstrap/scripts/03-storage.sh` creates it).
- For a big library, format a separate drive as ext4 and mount it at `/srv/homelab/data`. Nothing in the
  manifests changes. Use the UUID and `nofail` (the server still boots without the drive):

  ```fstab
  # media drive (ext4)
  UUID=<uuid-from-blkid>  /srv/homelab/data  ext4  defaults,noatime,nofail,x-systemd.device-timeout=15s  0  2
  ```

  Then create the four folders on it, owned by your user. If the drive is missing, Jellyfin and qBittorrent
  wait (`hostPath` type `Directory`) instead of starting with an empty library or filling the main disk.
- **Naming:** Jellyfin matches best with `Movie Name (Year)/Movie Name (Year).mkv` and
  `Show Name (Year)/Season 01/Show Name S01E01.mkv`. Radarr and Sonarr can rename for you.
- The media mount uses `mountPropagation: HostToContainer`, so a drive mounted later shows up without a restart.

In Jellyfin: Dashboard, Libraries: **Movies** = `/media/movies`, **Shows** = `/media/tv`.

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
