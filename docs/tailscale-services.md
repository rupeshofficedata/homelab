# App names on the tailnet (Tailscale Services)

Every app has its own HTTPS name, with no port number:

| App | Address |
|---|---|
| Immich | `https://immich.<tailnet>.ts.net` |
| Nextcloud | `https://nextcloud.<tailnet>.ts.net` |
| Vaultwarden | `https://vault.<tailnet>.ts.net` |
| Jellyfin | `https://jellyfin.<tailnet>.ts.net` |
| qBittorrent | `https://qbittorrent.<tailnet>.ts.net` |
| Grafana | `https://grafana.<tailnet>.ts.net` |
| Prometheus | `https://prometheus.<tailnet>.ts.net` |
| Homarr (start page, a board per person) | `https://home.<tailnet>.ts.net` |
| Seerr (ask for movies and shows) | `https://seerr.<tailnet>.ts.net` |
| Radarr | `https://radarr.<tailnet>.ts.net` |
| Sonarr | `https://sonarr.<tailnet>.ts.net` |
| Prowlarr | `https://prowlarr.<tailnet>.ts.net` |
| "Coming to Jellyfin" card (shown inside Homarr) | `https://status.<tailnet>.ts.net` |
| Pocket ID (passkey sign-in) | `https://id.<tailnet>.ts.net` |

The names belong to the tailnet, not to one computer. After a move to a new PC,
run `bootstrap/scripts/06-tailscale-services.sh` there and the phone apps keep working.

## One-time setup in the Tailscale admin console

1. **Access controls**: add to the policy file (merge into sections that already exist):

   ```jsonc
   "tagOwners": {
     "tag:homelab": ["autogroup:admin"],
   },
   "autoApprovers": {
     "services": {
       "svc:immich": ["tag:homelab"], "svc:nextcloud": ["tag:homelab"],
       "svc:vault": ["tag:homelab"], "svc:jellyfin": ["tag:homelab"],
       "svc:qbittorrent": ["tag:homelab"], "svc:grafana": ["tag:homelab"],
       "svc:prometheus": ["tag:homelab"], "svc:home": ["tag:homelab"],
       "svc:seerr": ["tag:homelab"], "svc:radarr": ["tag:homelab"],
       "svc:sonarr": ["tag:homelab"], "svc:prowlarr": ["tag:homelab"],
       "svc:status": ["tag:homelab"], "svc:id": ["tag:homelab"],
     },
   },
   ```

   Who may reach what is in [`tailscale-policy.hujson`](tailscale-policy.hujson): admins get everything,
   family members (role **Member**) get only the 8 family services on https. Paste the whole file into the
   JSON editor; put real logins in its `tests` there only (this repo is public). The editor runs the tests
   before it saves. Family members need `svc:status` next to `svc:home`, or the "Coming to Jellyfin"
   widget stays empty for them.

2. **Services** tab: define each service (`immich`, `nextcloud`, ...) with port `tcp:443`. Leave its tags empty.

3. **Machines**, the server, **Convert to tagged machine**: `tag:homelab`.
   Only tagged machines can host services. Tagged machines never need a new login (no key expiry).

## Publish

```bash
./bootstrap/scripts/06-tailscale-services.sh          # preview
APPLY=1 ./bootstrap/scripts/06-tailscale-services.sh  # do it
```

Test from **another** device: a machine cannot reach the services it hosts itself.

Nextcloud and Vaultwarden need the names in their settings too. Their
`install.sh` scripts write them (with `app_host` from `lib.sh`) when the secrets are first made.
