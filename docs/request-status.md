# "Coming to Jellyfin": what the card shows

The card sits on the Family and Admin boards in Homarr. It lists every movie or show someone asked
for in Seerr that is not ready yet, plus the ones that became ready in the last 7 days.
Everyone sees every request, so check the card before asking for something again.

## The steps

| Step | Means |
|---|---|
| **Waiting for approval** | Asked for in Seerr; Rupesh has not approved it yet. |
| **Searching** | Approved. Radarr/Sonarr are looking for a good copy (8–13 GB for a movie, at most 6.5 GB per hour for TV, English or Hindi audio). Some take days. |
| **Downloading** | A copy was found. The bar shows how much is downloaded. |
| **Converting** | Only when the only good copy was too big. The GPU makes a smaller copy that looks the same. The movie is **already watchable** during this step; the smaller file replaces it later. |
| **Ready to watch** | It's in Jellyfin. |

Under the title: the file, for example `4K HDR10+ · 10.9 GB · English + Hindi`, and for shows `Season 2 · 6 of 10 episodes`.

## How the time is worked out

- **Downloading:** qBittorrent's own estimate (through Radarr/Sonarr). A download with no peers has no estimate.
- **Will it be converted?** If the file is bigger than 13 GB (movie) or 6.5 GB per hour (episode).
  Then the estimate adds: the conversions ahead of it + length ÷ GPU speed + 10 minutes.
  GPU speed starts at 1.5× real time for 4K and 4× for 1080p, and learns from every finished conversion
  (`/srv/homelab/data/transcode/state/speed.json`). While the AI chat or Immich uses the GPU, the conversion
  pauses ("paused — GPU busy, continues by itself"), so the time can slip.
- **Into Jellyfin:** Radarr and Sonarr tell Jellyfin about each new file straight away (`apps/arr/configure-media.sh`).
- **"not known yet — still looking"** means there is no honest estimate yet (no copy found). **"still downloading"** means it is in the download queue, but waiting or stalled.

The card refreshes every minute. If Seerr, Radarr or Sonarr is down, it keeps the last thing it knew and says
"updated N min ago" at the top.

## When a conversion fails

Nothing is lost: the original stays in the library and stays watchable. To see why and try again:

```bash
ls /srv/homelab/data/transcode/state/                 # movie-<radarr id>.json / episode-<sonarr id>.json, "status": "failed"
less /srv/homelab/data/transcode/logs/movie-220.log    # what went wrong
/srv/homelab/data/transcode/bin/rip-queue.sh --retry movie-220   # try again on the next run (every 10 minutes)
journalctl -u rip-queue -n 50                          # recent queue runs
```

## Where the big originals go

| What | Where |
|---|---|
| Movies | `/srv/drive/4tb-archive/movies-oversize/<Title (Year)>/` |
| Episodes | `/srv/drive/4tb-archive/tv-oversize/<Series>/Season NN/` |

Each copy is size-checked before the library file is replaced. More detail: `platform/transcode/README.md`.
