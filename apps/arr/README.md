# arr: requests and automatic downloads

Five small apps that turn "I want to watch X" into a file in Jellyfin.

| App | What it does | Address |
|---|---|---|
| **Seerr** | The family's page. Sign in with your Jellyfin account, search, press Request. | `https://seerr.<tailnet>.ts.net` |
| **Radarr** | Movies: picks the best release, sends it to qBittorrent, files it into `/data/media/movies`. | `https://radarr.<tailnet>.ts.net` (admin) |
| **Sonarr** | The same for TV shows and anime (`/data/media/tv`). | `https://sonarr.<tailnet>.ts.net` (admin) |
| **Prowlarr** | The list of torrent sites, shared with Radarr and Sonarr. | `https://prowlarr.<tailnet>.ts.net` (admin) |
| **FlareSolverr** | A headless browser that gets Prowlarr past Cloudflare checks. | inside the cluster only |

```mermaid
flowchart LR
  f["Family member<br/>(Seerr)"] -- request --> s["Seerr"]
  s -- "email: approve?" --> r["Rupesh"]
  r -- approve --> s
  s --> ra["Radarr / Sonarr"]
  ra -- search --> p["Prowlarr"] --> fs["FlareSolverr"]
  ra -- "add torrent" --> q["qBittorrent<br/>/data/torrents"]
  q -- "done" --> ra
  ra -- "hardlink + rename" --> m["/data/media"] --> j["Jellyfin"]
  ra -- "refresh library" --> j
```

## How it is set up

- **One mount for the whole media drive.** Radarr and Sonarr see `/srv/homelab/data` as `/data`, and qBittorrent saves into the same drive. A finished download is *hardlinked* into the library: it appears instantly and takes no extra space while it seeds. This is the [TRaSH Guides](https://trash-guides.info/File-and-Folder-Structure/) layout.
- **Quality.** 2160p first, 1080p as the fallback, HEVC preferred. If a 4K release appears later, Radarr upgrades on its own. Size caps: about 40 GB per movie, 12 GB per episode.
- **Language.** A release must have English or Hindi audio. English + Hindi scores highest. Anime must have an English or Hindi dub: Japanese-only releases are rejected.
- **Approval.** Family accounts can request but not auto-approve. Rupesh gets an email for each request.
- **Seeding.** Ratio 1.0 or 7 days, then the torrent stops and is removed. The library copy stays.
- **Free space floor.** Radarr and Sonarr stop importing when less than 50 GB is free on the drive.
- **No login page in Radarr, Sonarr and Prowlarr.** Tailscale already lets only the admin reach them, so their login is
  set to `External` (`<AuthenticationMethod>` in each `config.xml`). API calls still need a key.
- **No VPN.** Downloads use the home connection.
- **Settings and history** are in the nightly backup (tag `arr`). The movies themselves are not.

The API keys that connect the apps live only in the apps' own settings, never in this repo.

## Good to know

- **4K playback.** The server's Intel GPU can decode HEVC but HEVC encoding is off, and 4K HDR tone-mapping is slow on it. TVs and phones that play 4K HEVC directly are fine. An old browser or device may stutter on a 4K file: in Seerr nothing changes, but in Jellyfin pick a lower quality or use the Jellyfin app instead of the browser.
- **A wrong or bad release** (wrong language, fake, poor quality): in Radarr or Sonarr open the movie or episode → History → the grab → **Blocklist and search**. It will never grab that release again.
- **A request that never arrives** usually means no release matched the rules (for example, no English or Hindi audio yet). Radarr and Sonarr keep looking every few hours.
- **Season numbers.** Seerr must use TVDB for shows and anime (Settings → Metadata Providers), because Sonarr does.
  With TMDB, "Bleach season 2" in Seerr is season 17 in Sonarr, and the wrong season gets downloaded.
- **Requests for the whole family**: open Seerr, sign in with the same name and password as Jellyfin, search, press Request, and wait for the "available" email.

## Files

| File | What it is |
|---|---|
| `radarr.yaml`, `sonarr.yaml` | Config volume, the app, NodePort. Mount the media drive at `/data`. |
| `prowlarr.yaml`, `seerr.yaml` | Config volume, the app, NodePort. No media access. |
| `flaresolverr.yaml` | The app and an in-cluster service. No volume, no NodePort. |
| `../../argocd/apps/arr.yaml` | The Argo CD app (`prune: false`). |
