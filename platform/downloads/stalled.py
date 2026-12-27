#!/usr/bin/env python3
"""stalled.py - help slow downloads, replace dead ones. Run by stalled-downloads.timer every 5 minutes.

1. Slow for 15 minutes: add public trackers (not to private torrents) and ask all trackers for new peers, hourly.
   Got nothing at all, or stuck near the end (95%+): also stop and start it, which drops the old connections.
2. Dead (24 hours in which it got nothing, or so little that it needs 3 more days): look for another copy in
   Sonarr/Radarr. Only if there is a good one: fetch that, then remove and blocklist the old one.
   No other copy: keep it, keep refreshing, look again the next day.
Downloads added to qBittorrent by hand are refreshed, never replaced. Finished downloads are never touched.

  stalled.py                    one round
  stalled.py --dry-run          say what it would do, change nothing
  stalled.py --replace HASH     replace this one now, without waiting for the 24 hours
"""
import argparse
import json
import os
import subprocess
import time
import urllib.parse
import urllib.request

WINDOW = 24 * 3600         # judge a download on its last 24 active hours
SLOW_AFTER = 900           # seconds of slow speed before refreshing
SLOW_RATE = 100_000        # bytes/s
MAX_WAIT = 3 * 86400       # dead if the rest would take longer than this
REFRESH_EVERY = 3600
NEAR_END = 0.95
SEARCH_EVERY = 86400       # after "no other copy", search again a day later
MAX_GAP = 1800             # a longer gap between rounds (server off) does not count as waiting
MAX_REPLACE = 2            # per round
GOOD_SEEDERS, MIN_SEEDERS = 10, 2
ACTIVE = {"downloading", "stalledDL", "metaDL", "forcedDL", "forcedMetaDL"}


def log(msg):
    print(msg, flush=True)


def tick(entry, t, now):
    """Add one measurement. entry["clock"] counts only seconds the download was really active."""
    if "clock" not in entry:
        idle = now - t["last_activity"] if t["last_activity"] > 0 else 0
        entry["clock"] = max(0, min(idle, t["time_active"])) if t["state"] != "downloading" else 0
        entry["samples"] = [[0, t["completed"]]]
    else:
        gap = now - entry["seen"]
        entry["clock"] += gap if gap <= MAX_GAP else 0
    entry["seen"] = now
    if entry["samples"][-1][0] < entry["clock"]:
        entry["samples"].append([entry["clock"], t["completed"]])
    while len(entry["samples"]) > 1 and entry["samples"][1][0] <= entry["clock"] - WINDOW:
        entry["samples"].pop(0)


def gained(entry, seconds):
    """Bytes received in the last `seconds` active seconds; None if not watched that long."""
    old = [c for clock, c in entry["samples"] if clock <= entry["clock"] - seconds]
    return entry["samples"][-1][1] - old[-1] if old else None


def is_slow(entry):
    g = gained(entry, SLOW_AFTER)
    return g is not None and g < SLOW_RATE * SLOW_AFTER


def is_dead(entry, t):
    g = gained(entry, WINDOW)
    if g is None or g >= SLOW_RATE * WINDOW:   # big but moving well is not dead
        return False
    return g <= 0 or t["amount_left"] / (g / WINDOW) > MAX_WAIT


def pick_release(releases, old_hash, episodes):
    """The best other copy that Sonarr/Radarr accepts, well shared ones first."""
    pack = len(episodes) > 1

    def ok(r):
        why = [x for x in r.get("rejections") or []
               if not x.startswith("Release in queue") and not (pack and x == "Full season pack")]
        covers = {e["id"] for e in r.get("mappedEpisodeInfo") or []}
        return (not why and episodes <= covers and (r.get("infoHash") or "").lower() != old_hash.lower()
                and (r.get("seeders") or 0) >= MIN_SEEDERS)
    good = [r for r in releases if ok(r)]
    strong = [r for r in good if r["seeders"] >= GOOD_SEEDERS]
    if strong:
        return min(strong, key=lambda r: r["releaseWeight"])
    return max(good, key=lambda r: r["seeders"], default=None)


def replace(arr, app, records, t, dry=False):
    """Fetch another copy, then remove and blocklist this one. True if replaced."""
    h = t["hash"].upper()
    if not any(r["eventType"] == "grabbed" for r in arr("GET", f"/history?pageSize=10&downloadId={h}")["records"]):
        log(f"added by hand, not replacing: {t['name']}")
        return False
    first = records[0]
    query = f"episodeId={first['episodeId']}" if app == "sonarr" else f"movieId={first['movieId']}"
    episodes = {r["episodeId"] for r in records} if app == "sonarr" else set()
    new = pick_release(arr("GET", f"/release?{query}"), h, episodes)
    if not new:
        log(f"no other good copy yet, keeping: {t['name']}")
        return False
    log(f"{'would replace' if dry else 'replacing'}: {t['name']}\n  with: {new['title']} ({new['seeders']} sharing)")
    if dry:
        return False
    arr("POST", "/release", {"guid": new["guid"], "indexerId": new["indexerId"]})
    arr("DELETE", f"/queue/{first['id']}?removeFromClient=true&blocklist=true&skipRedownload=true")
    return True


def arr_api(app):
    base, key = os.environ[f"{app.upper()}_URL"], os.environ[f"{app.upper()}_KEY"]

    def call(method, path, body=None):
        req = urllib.request.Request(f"{base}/api/v3{path}", method=method,
                                     data=json.dumps(body).encode() if body else None,
                                     headers={"X-Api-Key": key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            raw = r.read()
        return json.loads(raw) if raw.strip() else None
    return call


def qbt(path, **data):
    """qBittorrent answers without a password only from inside its own pod."""
    cmd = ["kubectl", "-n", "qbittorrent", "exec", "deploy/qbittorrent", "--",
           "curl", "-sSf", "-m", "30", f"http://localhost:8081/api/v2/{path}"]
    for k, v in data.items():
        cmd += ["--data-urlencode", f"{k}={v}"]
    out = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60).stdout
    return json.loads(out) if out[:1] in ("[", "{") else out


def needs_restart(entry, t):
    """Stuck: no data at all, or slow with only the last pieces missing. Forced ones would lose their force."""
    return not t["state"].startswith("forced") and (gained(entry, SLOW_AFTER) <= 0 or t["progress"] >= NEAR_END)


def refresh(entry, t, trackers, api=qbt, wait=5):
    if trackers and not t["private"]:
        api("torrents/addTrackers", hash=t["hash"], urls="\n".join(trackers))
    if not needs_restart(entry, t):
        api("torrents/reannounce", hashes=t["hash"])
        return
    entry["stopped_by_us"] = True      # saved: if starting fails, the next round starts it
    api("torrents/stop", hashes=t["hash"])
    time.sleep(wait)
    start(entry, t, api)


def start(entry, t, api=qbt):
    api("torrents/start", hashes=t["hash"])
    entry.pop("stopped_by_us", None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--replace", metavar="HASH")
    args = ap.parse_args()
    path = os.path.join(os.environ.get("STATE_DIRECTORY", "/var/lib/homelab-downloads"), "state.json")
    try:
        with open(path) as f:
            state = json.load(f)
    except FileNotFoundError:
        state = {}

    if qbt("transfer/info")["connection_status"] == "disconnected":
        log("qBittorrent has no internet: skipping this round")
        return
    torrents = [t for t in qbt("torrents/info") if t["progress"] < 1]
    prefs = qbt("app/preferences")
    trackers = [x.strip() for x in prefs.get("add_trackers_url_list", "").splitlines() if x.strip()]
    now, replaced = int(time.time()), 0

    for t in torrents:
        h, app = t["hash"], t["category"]
        forced = bool(args.replace) and args.replace.lower() == h
        if args.replace and not forced:
            continue
        entry = state.setdefault(h, {})
        if not forced:
            if entry.get("stopped_by_us") and t["state"] == "stoppedDL" and not args.dry_run:
                log(f"starting again: {t['name']}")
                try:
                    start(entry, t)
                except (OSError, subprocess.SubprocessError) as e:
                    log(f"could not start {t['name']}: {e}")
            if t["state"] not in ACTIVE:
                entry["seen"] = now if "clock" in entry else 0   # waiting its turn: the clock stands still
                continue
            tick(entry, t, now)
        try:
            due = is_dead(entry, t) and now - entry.get("searched", 0) >= SEARCH_EVERY if not forced else True
            if due and app in ("sonarr", "radarr") and replaced < MAX_REPLACE:
                arr = arr_api(app)
                records = [r for r in arr("GET", "/queue?pageSize=1000")["records"]
                           if (r.get("downloadId") or "").lower() == h]
                if records:
                    entry["searched"] = now
                    if replace(arr, app, records, t, args.dry_run):
                        replaced += 1
                        state.pop(h)
                        continue
            if not forced and is_slow(entry) and now - entry.get("refreshed", 0) >= REFRESH_EVERY:
                log(f"{'would refresh' if args.dry_run else 'refreshing'}: {t['name']}")
                if not args.dry_run:
                    entry["refreshed"] = now
                    refresh(entry, t, trackers)
        except (OSError, subprocess.SubprocessError, KeyError) as e:
            log(f"problem with {t['name']}: {type(e).__name__}: {e}")   # one bad item must not stop the rest

    if args.dry_run:
        return
    alive = {t["hash"] for t in torrents}
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({h: e for h, e in state.items() if h in alive and "clock" in e}, f)
    os.replace(tmp, path)


if __name__ == "__main__":
    main()
