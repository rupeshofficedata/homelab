# apps/request-status/

The **"Coming to Jellyfin"** card that sits on both Homarr boards (iFrame widget). For every movie or
show someone asked for in Seerr it shows who asked, which step it is at
(Waiting for approval → Searching → Downloading → Converting, only when needed → Ready to watch),
the file (for example `4K HDR10+ · 10.9 GB · English + Hindi`) and roughly when it can be watched.
Items stay for 7 days after they are ready. Everyone sees every request, so nobody asks twice.
How the steps and estimates work: [docs/request-status.md](../../docs/request-status.md).

## Files

| File | What it does |
|---|---|
| `status.py` | Turns the data into the card (no network). Tests: `test_status.py` |
| `server.py` | Fetches Seerr, Radarr, Sonarr once a minute, keeps the last good copy if one is down, serves `/` and `/healthz`. Tests: `test_server.py` |
| `request-status.yaml` | Deployment (`python:3.13-alpine`, standard library only, non-root, read-only, 96 Mi memory limit), private NodePort 30580 |
| `kustomization.yaml` | Puts the two Python files into the ConfigMap the pod runs (Argo CD builds it with Kustomize) |
| `install.sh` | Creates `secrets/request-status.enc.yaml` (API keys, Homarr and Seerr addresses). Run it before Argo CD syncs the app. |

## Notes

- **Family never reach Radarr or Sonarr.** The card is made on the server; they only see the finished page.
- **Only Homarr can show it** (header `frame-ancestors https://home.<tailnet>.ts.net`).
- **Convert progress** comes from JSON files in `/srv/homelab/data/transcode/state/`, written by
  `platform/transcode/rip-queue.sh`. The pod mounts that folder read-only.
- Published with `bootstrap/scripts/06-tailscale-services.sh` (`svc:status` → `127.0.0.1:30580`).
- Run the tests: `cd apps/request-status && python3 -m unittest`
