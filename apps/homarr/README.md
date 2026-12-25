# apps/homarr/

The start page at `https://home.<tailnet>.ts.net`. Everyone logs in and sees their own board:
the **Family** board (app buttons, what is coming to Jellyfin, newly added, release calendar) or,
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
- **Two addresses per app.** Integrations and the status check use the address inside the cluster
  (`http://seerr.arr.svc.cluster.local:5055`). The app's own link must be the Tailscale one
  (`https://seerr.<tailnet>.ts.net`): it is what opens on a phone, and Homarr also uses it for posters.
- **Who sees which board.** Homarr adds everyone to the `everyone` group at sign-in; its home board is Family
  (view only). Admins have Admin as their home board.
- Published with `bootstrap/scripts/06-tailscale-services.sh` (`svc:home` → `127.0.0.1:30575`).
