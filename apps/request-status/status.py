"""status.py - turn Seerr/Radarr/Sonarr data and convert-queue state into the "Coming to Jellyfin" card.

Pure functions only (no network); server.py fetches the data and calls build_items + render_html.
"""
import glob
import html
import json
import os
from datetime import datetime, timedelta

MOVIE_MAX = 13e9                   # bytes: Rupesh's 8-13 GB rule
TV_MAX_PER_HOUR = 6.5e9            # same ratio for episodes (13 GB per 2 h)
READY_DAYS = 7
MAX_ROWS = 12
DEFAULT_SPEED = {"2160": 1.5, "1080": 4.0}   # times real time, incl. pauses (measured 2026-12-20)
ACTIVE = ("queued", "waiting", "converting", "paused")

UNKNOWN = "not known yet — still looking"
DOWNLOADING = "not known yet — still downloading"
PENDING = "not known yet — waiting for approval"
PAUSED = "paused — GPU busy, continues by itself"
SHRINKING = "Ready to watch · being made smaller in background"
EMPTY = "Nothing on the way. Ask for a movie in Seerr."

LANGS = {"eng": "English", "hin": "Hindi", "kor": "Korean", "jpn": "Japanese", "spa": "Spanish",
         "fre": "French", "fra": "French", "ger": "German", "deu": "German", "ita": "Italian",
         "rus": "Russian", "tam": "Tamil", "tel": "Telugu", "chi": "Chinese", "zho": "Chinese",
         "por": "Portuguese", "ara": "Arabic", "mal": "Malayalam", "kan": "Kannada", "ben": "Bengali",
         "mar": "Marathi", "pun": "Punjabi", "urd": "Urdu", "tha": "Thai", "tur": "Turkish"}


# ---------- small helpers ----------
def parse_time(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def lang_names(codes):
    out = []
    for c in (codes or "").split("/"):
        name = LANGS.get(c.strip().lower())
        if name and name not in out:
            out.append(name)
    return out


def needs_convert(size_bytes, runtime_min, kind):
    if kind == "movie":
        return size_bytes > MOVIE_MAX
    if not runtime_min:
        return False                      # unknown length: never guess
    return size_bytes > TV_MAX_PER_HOUR * runtime_min / 60


def height_class(height):
    return "2160" if height and height >= 1440 else "1080"


def convert_eta(runtime_min, height, queue_ahead_min, speed, now):
    factor = speed.get(height_class(height)) or DEFAULT_SPEED[height_class(height)]
    return now + timedelta(minutes=queue_ahead_min + runtime_min / factor + 10)


def eta_text(eta, now):
    if eta is None:
        return UNKNOWN
    if eta <= now:
        return "≈ any minute now"
    local = eta.astimezone(now.tzinfo)
    hour = local.strftime("%I").lstrip("0") or "12"
    clock = hour + (local.strftime(":%M") if local.minute else "") + " " + local.strftime("%p").lower()
    days = (local.date() - now.date()).days
    if days == 0:
        return "≈ today " + clock
    if days == 1:
        return "≈ tomorrow " + clock
    return "≈ " + local.strftime("%a") + " " + clock


def _resolution(media_info):
    try:
        w, h = (int(x) for x in str(media_info.get("resolution", "0x0")).split("x"))
    except ValueError:
        return None, 0
    if w >= 3200 or h >= 2000:
        return "4K", 2160
    if w >= 1800 or h >= 1000:
        return "1080p", 1080
    if w >= 1200 or h >= 700:
        return "720p", 720
    return (None, h) if not (w or h) else ("SD", h)


def _hdr(dr):
    dr = (dr or "").upper()
    dv, plus = "DV" in dr, "HDR10PLUS" in dr or "HDR10+" in dr
    if dv and plus:
        return "DV HDR10+"
    if plus:
        return "HDR10+"
    if dv:
        return "DV"
    if "HDR" in dr:
        return "HDR10"
    return None


def file_text(media_info, size, languages):
    res, _ = _resolution(media_info or {})
    pic = " ".join(x for x in (res, _hdr((media_info or {}).get("videoDynamicRangeType"))) if x)
    langs = []
    for name in languages:
        if name not in langs:
            langs.append(name)
    parts = [p for p in (pic, f"{size / 1e9:.1f} GB", " + ".join(langs)) if p]
    return " · ".join(parts)


def read_states(path):
    out = {}
    for f in glob.glob(os.path.join(path, "*.json")):
        if os.path.basename(f) == "speed.json":
            continue
        try:
            with open(f) as fh:
                st = json.load(fh)
            out[st["key"]] = st
        except (OSError, ValueError, KeyError, TypeError):
            continue                      # half-written or broken: skip this tick
    return out


def read_speed(path):
    speed = dict(DEFAULT_SPEED)
    try:
        with open(os.path.join(path, "speed.json")) as fh:
            speed.update({k: float(v) for k, v in json.load(fh).items() if float(v) > 0})
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return speed


def _queue_ahead_min(states, now, exclude):
    total = 0.0
    for key, st in states.items():
        if key == exclude or st.get("status") not in ACTIVE:
            continue
        eta = parse_time(st.get("eta"))
        if eta and eta > now:
            total += (eta - now).total_seconds() / 60
    return total


# ---------- main ----------
def build_items(seerr_requests, radarr_movies, radarr_queue, sonarr_series, sonarr_queue,
                sonarr_episodes, convert_states, now, speed=None):
    speed = speed or DEFAULT_SPEED
    movies = {m.get("tmdbId"): m for m in radarr_movies}
    mqueue = {}
    for q in radarr_queue:
        mqueue.setdefault(q.get("movieId"), []).append(q)
    series = {s.get("tvdbId"): s for s in sonarr_series}
    items = []
    for r in seerr_requests:
        media = r.get("media") or {}
        if r.get("status") == 3 or media.get("status") in (6, 7):
            continue
        who = ((r.get("requestedBy") or {}).get("displayName") or "someone").split()[0]
        base = {"kind": r.get("type"), "requester": who, "requested_at": parse_time(r.get("createdAt")),
                "tmdb": media.get("tmdbId"), "progress": None, "file": None, "detail": None,
                "eta": None, "converting": False, "will_convert": False, "title": "", "year": None}
        if r.get("type") == "tv":
            item = _tv_item(r, base, series.get(media.get("tvdbId")), sonarr_queue, sonarr_episodes,
                            convert_states, now)
        else:
            item = _movie_item(r, base, movies.get(media.get("tmdbId")), mqueue, convert_states, now, speed)
        if item:
            items.append(item)
    active = sorted((i for i in items if i["step"] != "Ready to watch" or i["converting"]),
                    key=lambda i: i["requested_at"] or now, reverse=True)
    ready = sorted((i for i in items if i["step"] == "Ready to watch" and not i["converting"]),
                   key=lambda i: i.get("ready_at") or now, reverse=True)
    return active + ready


def _movie_item(r, it, m, mqueue, states, now, speed):
    if m:
        it["title"], it["year"] = m.get("title", ""), m.get("year")
    if r.get("status") == 1:
        it.update(step="Waiting for approval", eta_text=PENDING)
        return it
    if m and m.get("hasFile"):
        f = m.get("movieFile") or {}
        mi = f.get("mediaInfo") or {}
        it["file"] = file_text(mi, f.get("size", 0), lang_names(mi.get("audioLanguages")))
        it["step"] = "Ready to watch"
        st = states.get(f"movie-{m['id']}")
        if st and st.get("status") in ACTIVE:
            it["converting"] = it["will_convert"] = True
            it["progress"] = st.get("progress")
            it["eta"] = parse_time(st.get("eta"))
            it["eta_text"] = SHRINKING + (" · " + (PAUSED if st["status"] == "paused" else
                                                     "done " + eta_text(it["eta"], now)
                                                     if it["eta"] else ""))
            it["eta_text"] = it["eta_text"].rstrip(" ·")
            return it
        added = parse_time(f.get("dateAdded"))
        if added and now - added > timedelta(days=READY_DAYS):
            return None
        it["ready_at"], it["eta_text"] = added, "ready now"
        return it
    queue = mqueue.get(m["id"]) if m else None
    if not queue:
        it.update(step="Searching", eta_text=UNKNOWN)
        return it
    q = queue[0]
    size, left = q.get("size") or 0, q.get("sizeleft") or 0
    res = ((q.get("quality") or {}).get("quality") or {}).get("resolution") or 0
    it["step"] = "Downloading"
    it["progress"] = round(100 * (size - left) / size, 1) if size else 0.0
    it["file"] = file_text({"resolution": f"0x{res}"}, size,
                           [l.get("name") for l in q.get("languages") or [] if l.get("name")])
    eta = parse_time(q.get("estimatedCompletionTime"))
    it["will_convert"] = needs_convert(size, m.get("runtime"), "movie")
    if eta and it["will_convert"]:
        runtime = m.get("runtime") or 0
        eta = convert_eta(runtime, res, _queue_ahead_min(states, now, f"movie-{m['id']}"), speed,
                          max(eta, now)) if runtime else None
    it["eta"] = eta
    it["eta_text"] = eta_text(eta, now) if eta else DOWNLOADING
    return it


def _sonarr_seasons(requested, s):
    """Requests made before Seerr used TVDB can carry another season number than Sonarr (Bleach 2 = 17).

    If Sonarr neither tracks nor has the requested seasons, follow the seasons it does track.
    """
    known = {x.get("seasonNumber"): x for x in (s or {}).get("seasons") or []}
    for n in requested:
        x = known.get(n) or {}
        if x.get("monitored") or (x.get("statistics") or {}).get("episodeFileCount"):
            return requested
    return {n for n, x in known.items() if n and x.get("monitored")} or requested


def _tv_item(r, it, s, squeue, episodes, states, now):
    if s:
        it["title"], it["year"] = s.get("title", ""), s.get("year")
    if r.get("status") == 1:
        it.update(step="Waiting for approval", eta_text=PENDING)
        return it
    seasons = {x.get("seasonNumber") for x in r.get("seasons") or []}
    if seasons:
        seasons = _sonarr_seasons(seasons, s)
    eps = [e for e in (episodes.get(s["id"], []) if s else [])
           if (not seasons or e.get("seasonNumber") in seasons) and e.get("monitored", True)
           and (parse_time(e.get("airDateUtc")) or now) <= now]
    have = sum(1 for e in eps if e.get("hasFile"))
    label = "Season " + ", ".join(str(n) for n in sorted(seasons)) if seasons else "All seasons"
    if eps:
        it["detail"] = f"{label} · {have} of {len(eps)} episodes"
    ep_ids = {e.get("id") for e in eps}
    conv = [st for k, st in states.items() if k.startswith("episode-") and st.get("status") in ACTIVE
            and int(k.split("-", 1)[1]) in ep_ids]
    if eps and have == len(eps):
        it["step"] = "Ready to watch"
        if conv:
            it["converting"] = it["will_convert"] = True
            it["eta_text"] = SHRINKING
            return it
        ready = parse_time((r.get("media") or {}).get("updatedAt"))
        if ready and now - ready > timedelta(days=READY_DAYS):
            return None
        it["ready_at"], it["eta_text"] = ready, "ready now"
        return it
    q = [x for x in squeue if s and x.get("seriesId") == s["id"]
         and (not seasons or x.get("seasonNumber") in seasons)]
    if not q:
        it.update(step="Searching", eta_text=UNKNOWN)
        return it
    it["step"] = "Downloading"
    it["progress"] = round(100 * have / len(eps), 1) if eps else None
    etas = [parse_time(x.get("estimatedCompletionTime")) for x in q]
    it["eta"] = None if None in etas else max(etas)
    it["eta_text"] = eta_text(it["eta"], now) if it["eta"] else DOWNLOADING
    return it


# ---------- HTML ----------
CSS = """
:root{--gold:#E0A030;--teal:#1F6A73;--bg:#fff;--fg:#1d2326;--muted:#5d686d;--line:#e4e1da}
@media (prefers-color-scheme:dark){:root{--teal:#5FB9C4;--bg:#161b1d;--fg:#eef1f2;--muted:#9aa6ab;--line:#2a3336}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;
background:var(--bg);color:var(--fg)}h1{font-size:17px;margin:12px 14px 4px;font-weight:650}
.upd{font-size:12px;color:var(--muted);margin:0 14px 6px}ul{list-style:none;margin:0;padding:0 8px 8px}
.row{padding:10px 6px;border-top:1px solid var(--line)}.row:first-child{border-top:0}
.t{font-weight:600;color:var(--fg);text-decoration:none}.t:hover{text-decoration:underline}
.who{color:var(--muted);font-size:13px}.steps{display:flex;flex-wrap:wrap;gap:4px 12px;margin:5px 0;font-size:13px}
.s{color:var(--muted)}.s.done{color:var(--teal)}.s.now{color:var(--fg);font-weight:600}
.s.now::before{content:"";display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--gold);margin-right:5px}
.bar{height:4px;background:var(--line);border-radius:2px;overflow:hidden;margin:4px 0}
.bar i{display:block;height:100%;background:var(--gold)}.f{font-size:13px;color:var(--muted)}
.eta{font-size:14px;margin-top:3px}.ready .eta{color:var(--teal);font-weight:600}
.empty{padding:16px 14px;color:var(--muted)}.empty a{color:var(--teal)}
"""


def _ago(dt, now):
    mins = int((now - dt).total_seconds() // 60) if dt else 0
    if mins < 1:
        return "just now"
    if mins < 60:
        return f"{mins} min ago"
    if mins < 60 * 24:
        return f"{mins // 60} h ago"
    return f"{mins // 1440} d ago"


def _steps(it):
    names = ["Requested", "Downloading"] + (["Converting"] if it["will_convert"] else []) + ["Ready to watch"]
    if it["step"] == "Waiting for approval":
        names[0], cur = "Waiting for approval", 0
    elif it["step"] == "Searching":
        names[1], cur = "Searching", 1
    elif it["step"] == "Downloading":
        cur = 1
    elif it["converting"]:
        cur = names.index("Converting")
    else:
        cur = len(names)
    out = []
    for i, n in enumerate(names):
        cls = "done" if i < cur else "now" if i == cur else ""
        mark = "✔\ufe0e " if i < cur else "" if i == cur else "○ "
        out.append(f'<span class="s {cls}">{mark}{html.escape(n)}</span>')
    return "".join(out)


def render_html(items, now, updated_at, seerr_base):
    e = html.escape
    rows = []
    for it in items[:MAX_ROWS]:
        title = e(it["title"] or "Unknown title") + (f" ({it['year']})" if it.get("year") else "")
        link = f"{e(seerr_base)}/{'tv' if it['kind'] == 'tv' else 'movie'}/{it['tmdb']}"
        ready = it["step"] == "Ready to watch" and not it["converting"]
        bar = ""
        if it["progress"] is not None and not ready:
            bar = f'<div class="bar"><i style="width:{max(0, min(100, float(it["progress"]))):.0f}%"></i></div>'
        info = " · ".join(e(x) for x in (it.get("detail"), it.get("file")) if x)
        rows.append(
            f'<li class="row{" ready" if ready else ""}">'
            f'<a class="t" href="{link}" target="_top">{title}</a> '
            f'<span class="who">· asked by {e(it["requester"])}, {_ago(it["requested_at"], now)}</span>'
            f'<div class="steps">{_steps(it)}</div>{bar}'
            + (f'<div class="f">{info}</div>' if info else "")
            + f'<div class="eta">{e(it["eta_text"])}</div></li>')
    body = "<ul>" + "".join(rows) + "</ul>" if rows else (
        f'<p class="empty">{e(EMPTY)} <a href="{e(seerr_base)}" target="_top">Open Seerr</a></p>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="refresh" content="60"><title>Coming to Jellyfin</title>'
            f'<style>{CSS}</style></head><body><h1>Coming to Jellyfin</h1>'
            f'<p class="upd">updated {_ago(updated_at, now)}</p>{body}</body></html>')
