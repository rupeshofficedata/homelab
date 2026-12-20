"""server.py - the "Coming to Jellyfin" card for Homarr's iFrame widget.

Every 60 s: read Seerr, Radarr, Sonarr (cluster DNS, keys from env) and the convert queue's state files.
Serves GET / (the card) and GET /healthz. Python standard library only.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request, urlopen

import status

IST = timezone(timedelta(hours=5, minutes=30))
EMPTY = {"requests": [], "movies": [], "rqueue": [], "series": [], "squeue": [], "episodes": {}}


def now_ist():
    return datetime.now(IST)


def fetch_json(url, key):
    req = Request(url, headers={"X-Api-Key": key, "Accept": "application/json"})
    with urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def fetch_all(env, get=None):
    get = get or fetch_json
    s, r, n = env["SEERR_URL"], env["RADARR_URL"], env["SONARR_URL"]
    sk, rk, nk = env["SEERR_KEY"], env["RADARR_KEY"], env["SONARR_KEY"]
    requests = get(f"{s}/api/v1/request?take=100&sort=modified&filter=all", sk).get("results", [])
    movies = get(f"{r}/api/v3/movie", rk)
    rqueue = get(f"{r}/api/v3/queue?includeMovie=false&pageSize=100", rk).get("records", [])
    series = get(f"{n}/api/v3/series", nk)
    squeue = get(f"{n}/api/v3/queue?includeEpisode=false&pageSize=200", nk).get("records", [])
    wanted = {(x.get("media") or {}).get("tvdbId") for x in requests if x.get("type") == "tv"}
    episodes = {}
    for sr in series:
        if sr.get("tvdbId") in wanted:
            episodes[sr["id"]] = get(f"{n}/api/v3/episode?seriesId={sr['id']}", nk)
    return {"requests": requests, "movies": movies, "rqueue": rqueue, "series": series,
            "squeue": squeue, "episodes": episodes}


def make_server(port, fetch, clock=now_ist, state_dir="/state", seerr_public="", frame_ancestor="'self'"):
    lock = threading.Lock()
    shared = {"snap": EMPTY, "updated": None}

    def refresh():
        try:
            snap = fetch()
        except Exception as e:  # keep the last good snapshot; the card says how old it is
            print(f"{clock().isoformat()} refresh failed: {e!r}", flush=True)
            return False
        with lock:
            shared["snap"], shared["updated"] = snap, clock()
        return True

    def page():
        with lock:
            snap, updated = shared["snap"], shared["updated"]
        now = clock()
        items = status.build_items(snap["requests"], snap["movies"], snap["rqueue"], snap["series"],
                                   snap["squeue"], snap["episodes"], status.read_states(state_dir), now,
                                   speed=status.read_speed(state_dir))
        return status.render_html(items, now, updated or now, seerr_public)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/healthz":
                return self.send(200, "ok", "text/plain")
            if self.path.split("?")[0] == "/":
                return self.send(200, page(), "text/html; charset=utf-8")
            self.send(404, "not found", "text/plain")

        def send(self, code, body, ctype):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", f"frame-ancestors {frame_ancestor}")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    srv.refresh = refresh
    return srv


def main():
    env = os.environ
    srv = make_server(int(env.get("PORT", "8080")), lambda: fetch_all(env),
                      state_dir=env.get("STATE_DIR", "/state"), seerr_public=env.get("SEERR_PUBLIC", ""),
                      frame_ancestor=env.get("FRAME_ANCESTOR", "'self'"))

    def loop():
        while True:
            srv.refresh()
            time.sleep(60)

    threading.Thread(target=loop, daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
