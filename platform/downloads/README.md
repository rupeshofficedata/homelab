# platform/downloads/

Every 10 minutes: **helps slow downloads, replaces dead ones.**

| When | What happens |
|---|---|
| Under 100 KB/s for 30 minutes | Adds public trackers and asks all trackers for new people to download from. Again every hour while it stays slow. |
| 24 hours with no data, or so slow that it needs 3 more days | Looks for another copy in Sonarr/Radarr, with the usual quality and language rules. |
| Another good copy exists | Fetches that one, then removes the old one and blocks it, so it is never picked again. |
| No other copy | Keeps the old one, keeps refreshing, looks again the next day. |

- Only time in which the download was really active counts, not waiting in the queue or a switched-off server.
- Copies with 10 or more people sharing are preferred, because Sonarr and Radarr hardly look at that.
- Downloads you added to qBittorrent yourself are refreshed but never replaced. Finished ones are never touched.
- Private torrents never get extra trackers.
- The tracker list is [ngosang/trackerslist](https://github.com/ngosang/trackerslist) (`trackers_best.txt`). qBittorrent
  downloads it (Settings → BitTorrent) and also adds it to every new download.

## Use

```bash
APPLY=1 ./platform/downloads/install.sh      # install or update (without APPLY=1 it only shows the steps)
journalctl -u stalled-downloads --since today   # what it did
```

Tests: `cd platform/downloads && python3 -m unittest`
