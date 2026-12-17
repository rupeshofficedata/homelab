# apps/homarr/

The start page at `https://home.<tailnet>.ts.net`. Everyone logs in and sees their own board:
the **Family** board (photo slideshow, what's new, your requests, coming soon, app buttons) or,
for admins, the **Admin** board (downloads, indexers, all requests, status of every app).
Homarr replaced Homepage because Homepage cannot tell who is looking.

## Files

| File | What it does |
|---|---|
| `homarr.yaml` | PVC `homarr-data` (users, boards, saved app keys), the Deployment (pinned image, fully non-root as user 1000, 512 Mi memory limit) and a private NodePort 30575 |
| `install.sh` | Creates `secrets/homarr.enc.yaml`: the key that encrypts the app keys Homarr saves. Run it before Argo CD syncs the app. |

## Notes

- **Non-root.** The image normally starts as root and drops to `PUID`. Here it runs as user 1000 from the start.
  An init container copies `/etc/nginx` into a writable folder, because Homarr renders its nginx config there at start.
- **App keys** (Jellyfin, Seerr, Radarr, ...) are entered in Homarr's own screens and stored encrypted in its database.
  A restore needs both the database (nightly backup, tag `homarr`) and `secrets/homarr.enc.yaml`.
- **Apps are reached inside the cluster**, for example `http://seerr.arr.svc.cluster.local:5055`, not through Tailscale.
- Published with `bootstrap/scripts/06-tailscale-services.sh` (`svc:home` → `127.0.0.1:30575`).
