# platform/

Services that support the apps.

```text
platform/
  backup/       the nightly backup (restic + systemd timer)
  downloads/    every 5 minutes: refreshes slow downloads and replaces dead ones
  gpu-metrics/  every 30 seconds: GPU use per app and Immich AI progress, for Grafana
  health/       every 15 minutes: mails you when an app is broken or a disk starts to fail
  jellyfin-lan/ Jellyfin on the home Wi-Fi (port 8096) for smart TVs and AirPlay
  monitoring/   Prometheus and Grafana (deployed by Argo CD)
  transcode/    the automatic convert queue: shrinks oversized new movies and episodes on the GPU
```

- The backup job checks that the drive is there before it writes, and fails with a clear message if it is not. See [backup/README.md](backup/README.md).
- Monitoring has three alerts: backup older than 26 hours, `/srv` above 80% full, and swap above 50% for 30 minutes. See [monitoring/README.md](monitoring/README.md).
- Oversized new downloads are converted when the GPU is free; originals go to the archive. See [transcode/README.md](transcode/README.md).
- A download that stays dead for a day is swapped for another copy, if there is one. See [downloads/README.md](downloads/README.md).
- A broken app (Argo not Healthy, a crash loop, out of memory) is mailed to you after 15 minutes, once, and again when it is fixed. Disk warnings from `smartd` are mailed the same way. See [health/README.md](health/README.md).
- Grafana's "GPU and Immich AI" dashboard shows each GPU's load and memory per app (Immich, LLM, Jellyfin, transcode) and Immich Smart Search progress. See [gpu-metrics/README.md](gpu-metrics/README.md).
- Smart TVs and AirPlay cannot use Tailscale, so Jellyfin alone is also reachable on the home network (port 8096, home subnet only). See [jellyfin-lan/README.md](jellyfin-lan/README.md).
