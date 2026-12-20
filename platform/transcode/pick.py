#!/usr/bin/env python3
"""pick.py - helpers for the automatic convert queue (rip-queue.sh). Standard library only.

  pick.py fetch --since ISO                 Radarr movies + new Sonarr episode files as JSON (env: RADARR_URL ...)
  pick.py candidates --since ISO --catalog F --state-dir D
                                            one JSON line per file to convert, oldest first
  pick.py write-state --dir D --key K [--status S] [--progress P] [--eta ISO] [--stage TEXT]
  pick.py update-speed --dir D --height H --runtime-min R --elapsed-min E
  pick.py progress --dir D --key K --duration S   copy stdin to stdout, turning ffmpeg "time=" lines into state
  pick.py reset-stale --dir D               (queue lock held) mark cut-off conversions queued again
  pick.py status --dir D --key K            print the state's status ("" if none)
State files are read by apps/request-status (same shape: key, status, progress, eta, updated).
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

MOVIE_MAX = 13e9
MOVIE_TARGET_GB = 11
TV_MAX_PER_HOUR = 6.5e9
TV_TARGET_GB_PER_HOUR = 5.5
DEFAULT_SPEED = {"2160": 1.5, "1080": 4.0}
BUSY = ("converting", "paused", "waiting", "swap", "done", "failed")
HOST_DATA = "/srv/homelab/data"
ARCHIVE = "/srv/drive/4tb-archive"
IST = timezone(timedelta(hours=5, minutes=30))


def parse_time(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


def runtime_min(s):
    if not s:
        return None
    try:
        parts = [float(x) for x in str(s).split(":")]
    except ValueError:
        return None
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    mins = secs / 60 if len(parts) > 1 else parts[0]
    return mins if mins > 0 else None


def host_path(p):
    return HOST_DATA + p[len("/data"):] if p.startswith("/data/") else p


def height_of(media_info):
    try:
        w, h = (int(x) for x in str(media_info.get("resolution", "0x0")).split("x"))
    except ValueError:
        return 1080
    return 2160 if (w >= 3200 or h >= 2000) else 1080


def candidates(movies, episode_files, since, states):
    out = []
    for m in movies:
        f = m.get("movieFile") or {}
        added = parse_time(f.get("dateAdded"))
        if not m.get("hasFile") or not added or added < since or f.get("size", 0) <= MOVIE_MAX:
            continue
        key = f"movie-{m['id']}"
        if (states.get(key) or {}).get("status") in BUSY:
            continue
        mi = f.get("mediaInfo") or {}
        name = f"{m.get('title')} ({m.get('year')})"
        out.append({"key": key, "kind": "movie", "id": m["id"], "title": name,
                    "path": host_path(os.path.join(m["path"], f["relativePath"])), "size": f["size"],
                    "runtime_min": runtime_min(mi.get("runTime")) or m.get("runtime"),
                    "height": height_of(mi), "target_gb": MOVIE_TARGET_GB, "added": f["dateAdded"],
                    "archive_dir": f"{ARCHIVE}/movies-oversize/{name}"})
    for f in episode_files:
        added = parse_time(f.get("dateAdded"))
        rt = runtime_min((f.get("mediaInfo") or {}).get("runTime"))
        if not added or added < since or not rt or not f.get("episodeIds"):
            continue
        if f.get("size", 0) <= TV_MAX_PER_HOUR * rt / 60:
            continue
        key = f"episode-{f['episodeIds'][0]}"
        if (states.get(key) or {}).get("status") in BUSY:
            continue
        out.append({"key": key, "kind": "episode", "id": f["id"], "series_id": f.get("seriesId"),
                    "episode_ids": list(f["episodeIds"]), "title": os.path.basename(f["path"]),
                    "path": host_path(f["path"]), "size": f["size"], "runtime_min": rt,
                    "height": height_of(f.get("mediaInfo") or {}),
                    "target_gb": round(TV_TARGET_GB_PER_HOUR * rt / 60, 3), "added": f["dateAdded"],
                    "archive_dir": f"{ARCHIVE}/tv-oversize/{f.get('seriesTitle')}/Season {f.get('seasonNumber', 0):02d}"})
    out.sort(key=lambda c: parse_time(c["added"]))
    return out


# ---------- state files ----------
def write_state(d, key, **fields):
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{key}.json")
    try:
        with open(path) as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        st = {}
    st.update({k: v for k, v in fields.items() if v is not None})
    st["key"], st["updated"] = key, datetime.now(IST).isoformat(timespec="seconds")
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        json.dump(st, fh)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def read_states(d):
    out = {}
    try:
        names = os.listdir(d)
    except OSError:
        return out
    for n in names:
        if n.endswith(".json") and n != "speed.json":
            try:
                with open(os.path.join(d, n)) as fh:
                    st = json.load(fh)
                out[st["key"]] = st
            except (OSError, ValueError, KeyError, TypeError):
                pass
    return out


def reset_stale(d):
    """Call only while holding the queue lock: a conversion still marked running was cut off. Back to queued."""
    out = []
    for key, st in read_states(d).items():
        if st.get("status") in ("converting", "paused", "waiting"):
            write_state(d, key, status="queued", progress=0, eta="")
            out.append(key)
    return out


def status_of(d, key):
    return (read_states(d).get(key) or {}).get("status", "")


def update_speed(d, height, runtime_min, elapsed_min):
    path = os.path.join(d, "speed.json")
    speed = dict(DEFAULT_SPEED)
    try:
        with open(path) as fh:
            speed.update(json.load(fh))
    except (OSError, ValueError):
        pass
    cls = "2160" if int(height) >= 1440 else "1080"
    if elapsed_min > 0:
        speed[cls] = round(0.7 * float(speed[cls]) + 0.3 * (runtime_min / elapsed_min), 4)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    with os.fdopen(fd, "w") as fh:
        json.dump(speed, fh)
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


# ---------- progress ----------
TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")


def ffmpeg_time(line):
    m = TIME_RE.search(line)
    return int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None


def follow_progress(inp, out, d, key, duration_s, clock=time.monotonic, every_s=30):
    first, last, n = None, None, 0            # rate counts from the first encoded frame, not from metadata reading
    for line in inp:
        t = ffmpeg_time(line)
        if t is None:
            out.write(line); out.flush()
            continue
        n += 1
        if n % 300 == 1:                      # keep the log short
            out.write(line); out.flush()
        now = clock()
        if last is not None and now - last < every_s:
            continue
        last = now
        eta = None
        if first is None:
            first = (t, now)
        elapsed = now - first[1]
        if elapsed > 0 and t > first[0]:
            rate = (t - first[0]) / elapsed
            eta = (datetime.now(IST) + timedelta(seconds=(duration_s - t) / rate + 600)).isoformat(timespec="seconds")
        write_state(d, key, status="converting", progress=round(min(100.0, 100 * t / duration_s), 1), eta=eta)


# ---------- fetch (live) ----------
def _get(url, key):
    with urlopen(Request(url, headers={"X-Api-Key": key}), timeout=30) as r:
        return json.loads(r.read())


def fetch(since, env=os.environ, get=_get):
    r, rk, n, nk = env["RADARR_URL"], env["RADARR_KEY"], env["SONARR_URL"], env["SONARR_KEY"]
    movies = get(f"{r}/api/v3/movie", rk)
    files = []
    for s in get(f"{n}/api/v3/series", nk):
        new = [f for f in get(f"{n}/api/v3/episodefile?seriesId={s['id']}", nk)
               if (parse_time(f.get("dateAdded")) or since) >= since]
        if not new:
            continue
        by_file = {}
        for e in get(f"{n}/api/v3/episode?seriesId={s['id']}", nk):
            if e.get("episodeFileId"):
                by_file.setdefault(e["episodeFileId"], []).append(e["id"])
        for f in new:
            f["episodeIds"] = sorted(by_file.get(f["id"], []))
            f["seriesTitle"] = s.get("title")
            files.append(f)
    return {"movies": movies, "episode_files": files}


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fetch"); p.add_argument("--since", required=True)
    p = sub.add_parser("candidates")
    p.add_argument("--since", required=True); p.add_argument("--catalog", required=True)
    p.add_argument("--state-dir", required=True)
    p = sub.add_parser("write-state")
    p.add_argument("--dir", required=True); p.add_argument("--key", required=True)
    p.add_argument("--status"); p.add_argument("--progress", type=float); p.add_argument("--eta")
    p.add_argument("--stage")
    p = sub.add_parser("update-speed")
    p.add_argument("--dir", required=True); p.add_argument("--height", type=int, required=True)
    p.add_argument("--runtime-min", type=float, required=True); p.add_argument("--elapsed-min", type=float, required=True)
    p = sub.add_parser("progress")
    p.add_argument("--dir", required=True); p.add_argument("--key", required=True)
    p.add_argument("--duration", type=float, required=True)
    p = sub.add_parser("reset-stale"); p.add_argument("--dir", required=True)
    p = sub.add_parser("status"); p.add_argument("--dir", required=True); p.add_argument("--key", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "fetch":
        json.dump(fetch(parse_time(a.since)), sys.stdout)
    elif a.cmd == "candidates":
        cat = json.load(open(a.catalog))
        for c in candidates(cat["movies"], cat["episode_files"], parse_time(a.since), read_states(a.state_dir)):
            print(json.dumps(c))
    elif a.cmd == "write-state":
        write_state(a.dir, a.key, status=a.status, progress=a.progress, eta=a.eta, stage=a.stage)
    elif a.cmd == "update-speed":
        update_speed(a.dir, a.height, a.runtime_min, a.elapsed_min)
    elif a.cmd == "reset-stale":
        for k in reset_stale(a.dir):
            print(k)
    elif a.cmd == "status":
        print(status_of(a.dir, a.key))
    elif a.cmd == "progress":
        follow_progress(sys.stdin, sys.stdout, a.dir, a.key, a.duration)


if __name__ == "__main__":
    main()
