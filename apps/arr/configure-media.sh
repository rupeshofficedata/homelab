#!/usr/bin/env bash
# configure-media.sh - two settings in Radarr and Sonarr that the "Coming to Jellyfin" card relies on.
#  1. Connection "Emby / Jellyfin": on every import/upgrade/rename, Jellyfin refreshes that folder at once
#     (so a new movie is watchable in a minute or two, not at the next scheduled scan).
#     Paths are mapped /data/media/ (Radarr/Sonarr) -> /media/ (Jellyfin).
#  2. Sonarr size limits for 1080p/2160p (HDTV, WEB, Bluray): at most 108 MB per minute (6.5 GB per hour,
#     the same ratio as the 13 GB movie limit), preferred 92 MB per minute (5.5 GB per hour).
# Safe to run again: it only changes what differs. Keys are read from the apps and never printed.
# A new connection needs the Jellyfin key from apps/request-status/install.sh. Preview by default; APPLY=1 to do it.
source "$(dirname "$0")/../../bootstrap/scripts/lib.sh"
need kubectl sudo python3 curl

export RADARR_URL=http://127.0.0.1:30787 SONARR_URL=http://127.0.0.1:30989
RADARR_KEY=$(app_api_key radarr); SONARR_KEY=$(app_api_key sonarr); export RADARR_KEY SONARR_KEY
JELLYFIN_KEY=$(kubectl -n request-status get secret request-status -o jsonpath='{.data.JELLYFIN_KEY}' 2>/dev/null | base64 -d || true)
export JELLYFIN_KEY APPLY

python3 - <<'PY'
import json, os, urllib.request

APPLY = os.environ.get("APPLY") == "1"
HOST, MAP_FROM, MAP_TO = "jellyfin-nodeport.jellyfin.svc.cluster.local", "/data/media/", "/media/"
EVENTS = {"radarr": ["onDownload", "onUpgrade", "onRename", "onMovieDelete", "onMovieFileDelete"],
          "sonarr": ["onDownload", "onUpgrade", "onRename", "onSeriesDelete", "onEpisodeFileDelete"]}

def call(app, path, data=None, method=None):
    url, key = os.environ[f"{app.upper()}_URL"], os.environ[f"{app.upper()}_KEY"]
    req = urllib.request.Request(url + path, method=method or ("POST" if data is not None else "GET"),
                                 data=None if data is None else json.dumps(data).encode(),
                                 headers={"X-Api-Key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
    return json.loads(body) if body else None

def say(msg):
    print(("  " if APPLY else "  would: ") + msg)

for app in ("radarr", "sonarr"):
    print(f"[{app}] Jellyfin connection")
    existing = [n for n in call(app, "/api/v3/notification") if n["implementation"] == "MediaBrowser"]
    n = existing[0] if existing else next(s for s in call(app, "/api/v3/notification/schema")
                                          if s["implementation"] == "MediaBrowser")
    want = {"host": HOST, "port": 8096, "useSsl": False, "updateLibrary": True, "notify": False,
            "mapFrom": MAP_FROM, "mapTo": MAP_TO}
    fields = {f["name"]: f for f in n["fields"]}
    changes = [k for k, v in want.items() if fields[k].get("value") != v]
    changes += [e for e in EVENTS[app] if not n.get(e)]
    if not existing:
        changes.append("apiKey")
    if not changes:
        print("  already set"); continue
    say(("update" if existing else "create") + " 'Emby / Jellyfin': " + ", ".join(changes))
    if not APPLY:
        continue
    for k, v in want.items():
        fields[k]["value"] = v
    if not existing or not fields["apiKey"].get("value"):
        if not os.environ.get("JELLYFIN_KEY"):
            raise SystemExit("no Jellyfin key: run apps/request-status/install.sh first")
        fields["apiKey"]["value"] = os.environ["JELLYFIN_KEY"]
    n["name"] = n.get("name") or "Emby / Jellyfin"
    for e in EVENTS[app]:
        n[e] = True
    if existing:
        call(app, f"/api/v3/notification/{n['id']}", n, "PUT")
    else:
        call(app, "/api/v3/notification", n)

print("[sonarr] size limits (MB per minute)")
defs = call("sonarr", "/api/v3/qualitydefinition")
todo = []
for q in defs:
    qq = q["quality"]
    if qq.get("resolution") in (1080, 2160) and "Remux" not in qq["name"] and qq["name"] != "Raw-HD":
        if q.get("maxSize") != 108 or q.get("preferredSize") != 92:
            say(f"{qq['name']}: max {q.get('maxSize')} -> 108, preferred {q.get('preferredSize')} -> 92")
            q["maxSize"], q["preferredSize"] = 108, 92
            todo.append(q)
if not todo:
    print("  already set")
elif APPLY:
    for q in todo:   # Sonarr 4 ignores the bulk /update call; one PUT per quality works
        call("sonarr", f"/api/v3/qualitydefinition/{q['id']}", q, "PUT")

if APPLY:
    for app in ("radarr", "sonarr"):
        n = next(n for n in call(app, "/api/v3/notification") if n["implementation"] == "MediaBrowser")
        call(app, "/api/v3/notification/test", n)
        print(f"[{app}] connection test: ok")
PY
