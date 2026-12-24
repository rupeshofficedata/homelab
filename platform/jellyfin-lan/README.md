# platform/jellyfin-lan

Makes Jellyfin reachable **on the home Wi-Fi** at `http://<server LAN IP>:8096`, for devices that
cannot run Tailscale: smart TVs (the LG / Samsung Jellyfin apps) and AirPlay from the Jellyfin
iPhone app, where the TV fetches the video itself.

This is the one exception to "apps are never published to the LAN" (see `bootstrap/k3s-config.yaml`).
Outside the home nothing changes: Jellyfin stays Tailscale-only.

| File | What it does |
|---|---|
| `jellyfin-lan.socket` | listens on TCP 8096 (IPv4) |
| `jellyfin-lan.service` | `systemd-socket-proxyd` forwards each connection to `127.0.0.1:30096`, Jellyfin's loopback NodePort. Runs as a throwaway user with no privileges |
| `install.sh` | installs both units and adds one ufw rule: port 8096 from the home subnet only |

```bash
./platform/jellyfin-lan/install.sh                 # preview
APPLY=1 ./platform/jellyfin-lan/install.sh         # do it
LAN_SUBNET=192.168.1.0/24 APPLY=1 ./platform/jellyfin-lan/install.sh   # other home subnet
UNINSTALL=1 APPLY=1 ./platform/jellyfin-lan/install.sh                 # undo
```

Notes
- Plain HTTP, home network only. Jellyfin logins still apply.
- The server's LAN IP should be reserved in the router (it is), so the TV app's saved address keeps working.
- On the TV: install Jellyfin from the LG Content Store / Samsung store, add server `http://<server LAN IP>:8096`.
- iPhone AirPlay from the Jellyfin app works at home when the app uses the LAN address
  (add it as a second server in the app); screen mirroring works anywhere.
