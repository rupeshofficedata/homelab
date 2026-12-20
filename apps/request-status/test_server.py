"""Tests for server.py (run: cd apps/request-status && python3 -m unittest -v test_server)."""
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone

import server

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 12, 20, 18, 0, tzinfo=IST)

SNAP = {"requests": [{"id": 1, "status": 2, "type": "movie", "createdAt": "2026-12-20T10:00:00Z",
                      "requestedBy": {"displayName": "Shreya"}, "media": {"tmdbId": 100, "status": 3},
                      "seasons": []}],
        "movies": [{"id": 10, "tmdbId": 100, "title": "Eternals", "year": 2021, "runtime": 157, "hasFile": False}],
        "rqueue": [], "series": [], "squeue": [], "episodes": {}}


class Clock:
    def __init__(self):
        self.t = T0

    def __call__(self):
        return self.t


class ServerTest(unittest.TestCase):
    def start(self, fetch, clock):
        srv = server.make_server(0, fetch, clock=clock, state_dir="/nonexistent",
                                 seerr_public="https://seerr.example", frame_ancestor="https://home.example")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return srv, f"http://127.0.0.1:{srv.server_address[1]}"

    def get(self, url):
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, dict(r.headers), r.read().decode()

    def test_root_returns_card_with_csp(self):
        srv, base = self.start(lambda: SNAP, Clock())
        srv.refresh()
        code, headers, body = self.get(base + "/")
        self.assertEqual(code, 200)
        self.assertEqual(headers["Content-Security-Policy"], "frame-ancestors https://home.example")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("Eternals (2021)", body)

    def test_healthz_ok(self):
        _, base = self.start(lambda: SNAP, Clock())
        code, _, body = self.get(base + "/healthz")
        self.assertEqual((code, body), (200, "ok"))

    def test_unknown_path_404(self):
        _, base = self.start(lambda: SNAP, Clock())
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get(base + "/x")
        self.assertEqual(cm.exception.code, 404)

    def test_upstream_down_keeps_last_state(self):
        calls = []

        def fetch():
            calls.append(1)
            if len(calls) > 1:
                raise OSError("radarr down")
            return SNAP

        clock = Clock()
        srv, base = self.start(fetch, clock)
        srv.refresh()
        clock.t = T0 + timedelta(minutes=2)
        srv.refresh()                      # fails, keeps the old snapshot
        _, _, body = self.get(base + "/")
        self.assertIn("Eternals (2021)", body)
        self.assertIn("updated 2 min ago", body)

    def test_before_first_fetch_shows_card(self):
        _, base = self.start(lambda: SNAP, Clock())
        code, _, body = self.get(base + "/")
        self.assertEqual(code, 200)
        self.assertIn("Coming to Jellyfin", body)


class FetchTest(unittest.TestCase):
    def test_fetch_timeout_is_10s(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok": 1}'

        def fake_urlopen(req, timeout=None):
            seen["timeout"] = timeout
            seen["key"] = req.get_header("X-api-key")
            return Resp()

        orig = server.urlopen
        server.urlopen = fake_urlopen
        try:
            self.assertEqual(server.fetch_json("http://x/api", "k1"), {"ok": 1})
        finally:
            server.urlopen = orig
        self.assertEqual(seen, {"timeout": 10, "key": "k1"})

    def test_fetch_all_gets_episodes_for_requested_series(self):
        urls = []

        def get(url, key):
            urls.append(url)
            if "/api/v1/request" in url:
                return {"results": [{"type": "tv", "media": {"tvdbId": 900}}]}
            if url.endswith("/api/v3/series"):
                return [{"id": 40, "tvdbId": 900}, {"id": 41, "tvdbId": 901}]
            if "/queue" in url:
                return {"records": []}
            if "/episode?seriesId=40" in url:
                return [{"id": 1}]
            return []

        env = {"SEERR_URL": "http://s", "RADARR_URL": "http://r", "SONARR_URL": "http://n",
               "SEERR_KEY": "a", "RADARR_KEY": "b", "SONARR_KEY": "c"}
        snap = server.fetch_all(env, get=get)
        self.assertEqual(snap["episodes"], {40: [{"id": 1}]})
        self.assertFalse(any("seriesId=41" in u for u in urls))


if __name__ == "__main__":
    unittest.main()
