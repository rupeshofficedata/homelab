# apps/

One folder for each app that HomeLab runs.

```text
apps/
  immich/        photos                  (see immich/README.md)
  nextcloud/     files and sync          (see nextcloud/README.md)
  vaultwarden/   password manager        (see vaultwarden/README.md)
  jellyfin/      movies and shows        (see jellyfin/README.md)
  qbittorrent/   torrent downloads       (see qbittorrent/README.md)
  arr/           requests and downloads  (see arr/README.md)
  homarr/        start page, a board per person (see homarr/README.md)
  request-status/ "Coming to Jellyfin" card (see request-status/README.md)
  browser/       on-demand browser for Claude Code (see browser/README.md)
  llm/           private AI chat (GPU)   (see llm/README.md)
```

## Rules for every app

- Each folder holds everything for that app: the manifests (YAML files), the settings, and a short README.
- Versions are **pinned**. Renovate opens a pull request for a new version. Minor and patch updates merge by themselves after 3 days if the **validate** check passes; majors, databases and Nextcloud wait for you. Argo CD deploys what is merged. See [../platform/health/README.md](../platform/health/README.md).
- Secrets are not here. They are encrypted in [`../secrets/`](../secrets/).
- App data lives under `/srv/homelab/storage`, in volumes that k3s creates (`local-path`).
- Every app has a **NodePort** that listens on `127.0.0.1` only. `tailscale serve` makes it reachable on your tailnet.
- An `install.sh` (where there is one) creates the namespace and the encrypted private settings. It is a preview unless you set `APPLY=1`.

Argo CD deploys the apps from the files in [`../argocd/apps/`](../argocd/apps/).
