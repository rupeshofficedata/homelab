# platform/transcode/

The **automatic convert queue**. When a new movie or episode arrives that is bigger than our size rule,
the GTX 1080 makes a smaller copy that looks the same, then swaps it in. The big original goes to the archive.

| Kind | Too big when | Made into |
|---|---|---|
| Movie | over **13 GB** | about **11 GB** |
| Episode | over **6.5 GB per hour** of runtime (same ratio: 13 GB per 2 h) | **5.5 GB per hour** (45-min episode → about 4.1 GB) |

Only files imported **after the first install** (`CONVERT_SINCE` in `/etc/homelab/transcode.env`) are converted.
Older ones are left alone unless you ask.

## How one conversion goes

1. `rip-queue.timer` runs `rip-queue.sh` every 10 minutes. If a conversion is already running, it stops at once.
2. It asks Radarr and Sonarr for files over the limit, oldest first, and marks them *queued* on the
   "Coming to Jellyfin" card (`apps/request-status`). The original stays watchable the whole time.
3. `rip.sh` waits until the GPU is free (nothing else on it, under 10 % busy), then starts a GPU pod in the
   `transcode` namespace. While the AI chat or Immich needs the GPU, the conversion **pauses** and continues by itself.
   It keeps HDR10, HDR10+ and Dolby Vision (as profile 8.1), English + Hindi audio and subtitles. Normal (SDR) video stays SDR.
4. Checks: same length (±2 s), the same HDR metadata, no decode errors at 5 points.
5. When nobody is watching it in Jellyfin: copy the original to the archive and check its size, put the smaller
   file in the library, tell Radarr/Sonarr, and (movies) remove the torrent and its files.
6. If anything fails, the original stays in the library, the card shows nothing new, and the state file says `failed`.

## Files

| File | What it does |
|---|---|
| `rip-queue.sh` | The queue (above). `--dry-run` lists what it would convert; `--retry movie-220` forgets a failed item |
| `rip.sh` | One conversion: GPU wait, pause watcher, encode pod, mux with `mkvmerge` |
| `encode-in-pod.sh` | Runs in the GPU pod: keeps the HDR metadata, encodes HEVC Main10 on NVENC |
| `pick.py` | Finds what to convert, writes state files and progress, learns the GPU speed. Tests: `test_pick.py` |
| `rip-queue.service`, `rip-queue.timer` | systemd units (runs as `rupesh`) |
| `namespace.yaml` | The `transcode` namespace for the GPU pods |
| `install.sh` | Copies the scripts to `/srv/homelab/data/transcode/bin`, writes `/etc/homelab/transcode.env`, starts the timer |

## Where things are

| What | Where |
|---|---|
| Originals (movies) | `/srv/drive/4tb-archive/movies-oversize/<Title (Year)>/` |
| Originals (episodes) | `/srv/drive/4tb-archive/tv-oversize/<Series>/Season NN/` |
| Logs, one per item | `/srv/homelab/data/transcode/logs/<key>.log` |
| State (read by the card) | `/srv/homelab/data/transcode/state/<key>.json`, `speed.json` (learned GPU speed) |
| Queue runs | `journalctl -u rip-queue` |

`dovi_tool` and `hdr10plus_tool` are single binaries from their GitHub releases (quietvoid), kept in
`/srv/homelab/data/transcode/bin`. The encoder is the `jellyfin-ffmpeg` inside the Jellyfin image (works with driver 550).

Run the tests: `cd platform/transcode && python3 -m unittest`
