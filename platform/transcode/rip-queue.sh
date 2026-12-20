#!/usr/bin/env bash
# rip-queue.sh - the automatic convert queue. Run by rip-queue.timer every 10 minutes (as rupesh).
# Converts, one at a time and oldest first, files imported after CONVERT_SINCE that are too big:
#   movies over 13 GB -> 11 GB; episodes over 6.5 GB per hour of runtime -> 5.5 GB per hour.
# Each conversion: rip.sh (GPU when free, pauses for other GPU apps) -> checks (length, HDR, decode)
# -> original copied to the archive and size-checked -> library file replaced when nobody is watching it
# -> Radarr/Sonarr rescan -> (movies) torrent and its files removed. On any failure the original stays.
#   rip-queue.sh             do the next one (exits at once if a run is already busy)
#   rip-queue.sh --dry-run   only list what would be converted
#   rip-queue.sh --retry KEY forget a failed item (e.g. movie-220) so the next run tries it again
set -euo pipefail
ENV_FILE=${ENV_FILE:-/etc/homelab/transcode.env}
# shellcheck disable=SC1090
. "$ENV_FILE"
export RADARR_URL RADARR_KEY SONARR_URL SONARR_KEY
B=${TRANSCODE_DIR:-/srv/homelab/data/transcode}
BIN=$B/bin; export STATE_DIR=$B/state
export KUBECONFIG=${KUBECONFIG:-$HOME/.kube/homelab}
log(){ echo "$(date '+%F %T') $*"; }
state(){ python3 "$BIN/pick.py" write-state --dir "$STATE_DIR" --key "$1" "${@:2}"; }

DRY=0
case ${1:-} in
  --dry-run) DRY=1 ;;
  --retry) [ -n "${2:-}" ] || { echo "usage: $0 --retry KEY"; exit 2; }
           rm -f "$STATE_DIR/$2.json"; log "$2 will be tried again on the next run"; exit 0 ;;
  "") ;;
  *) echo "usage: $0 [--dry-run | --retry KEY]"; exit 2 ;;
esac
mkdir -p "$STATE_DIR" "$B/work" "$B/out" "$B/logs"
exec 9>"$B/rip-queue.lock"
flock -n 9 || { log "another run is busy"; exit 0; }

# item FIELD  read a field of the current item JSON ($ITEM)
item(){ python3 -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print(v if v is not None else "")' "$ITEM" "$1"; }

# playing PATH  true if Jellyfin says someone is watching this file (or Jellyfin can't be asked: play safe)
playing(){
  local s; s=$(curl -sf -m 10 -H "Authorization: MediaBrowser Token=\"$JELLYFIN_KEY\"" "$JELLYFIN_URL/Sessions") || return 0
  python3 -c 'import json,sys
p="/media"+sys.argv[1][len("/srv/homelab/data/media"):]
sys.exit(0 if any((x.get("NowPlayingItem") or {}).get("Path")==p for x in json.load(sys.stdin)) else 1)' "$1" <<<"$s"
}

# side_data FILE  the HDR metadata types in the first frames, one per line
side_data(){
  ffprobe -v error -select_streams v:0 -read_intervals "%+#3" -show_frames -show_entries frame=side_data_list \
    -of compact "$1" 2>/dev/null | tr '|' '\n' | grep -oE 'side_data_type=(Dolby Vision RPU Data|HDR Dynamic Metadata SMPTE2094-40.*|Mastering display metadata)' | sort -u
}
duration(){ ffprobe -v error -show_entries format=duration -of csv=p=0 "$1"; }

# verify SRC OUT  same length (±2 s), same HDR metadata, no decode errors at 5 points
verify(){
  local a b miss errs=0 t
  a=$(duration "$1"); b=$(duration "$2")
  python3 -c "import sys; sys.exit(0 if abs($a-$b) <= 2 else 1)" || { log "length differs: $a vs $b"; return 1; }
  miss=$(comm -23 <(side_data "$1") <(side_data "$2"))
  [ -z "$miss" ] || { log "HDR metadata missing in output: $miss"; return 1; }
  for f in 0.02 0.25 0.5 0.75 0.97; do
    t=$(python3 -c "print(int($b*$f))")
    errs=$((errs + $(ffmpeg -v error -ss "$t" -i "$2" -t 5 -map 0:v:0 -map 0:a? -f null - 2>&1 | wc -l)))
  done
  [ "$errs" = 0 ] || { log "decode errors: $errs"; return 1; }
}

# swap KEY  archive the original, put the smaller copy in its place, tell Radarr/Sonarr
swap(){
  local key=$1 path out arch new kind id
  ITEM=$B/out/$key.item.json; out=$B/out/$key.mkv
  path=$(item path); arch=$(item archive_dir); kind=$(item kind); id=$(item id)
  if playing "$path"; then log "$key is being watched (or Jellyfin did not answer): swap on a later run"; return 0; fi
  mkdir -p "$arch"
  rsync -t --partial "$path" "$arch/$(basename "$path")"
  [ "$(stat -c %s "$path")" = "$(stat -c %s "$arch/$(basename "$path")")" ] || { log "archive copy size differs"; return 1; }
  new=${path%.*}.mkv
  mv -f "$out" "$new"
  [ "$new" = "$path" ] || rm -f "$path"
  if [ "$kind" = movie ]; then
    curl -sf -m 30 -H "X-Api-Key: $RADARR_KEY" -H 'Content-Type: application/json' \
      -d "{\"name\":\"RefreshMovie\",\"movieIds\":[$id]}" "$RADARR_URL/api/v3/command" >/dev/null
    remove_torrents "$id"
  else
    curl -sf -m 30 -H "X-Api-Key: $SONARR_KEY" -H 'Content-Type: application/json' \
      -d "{\"name\":\"RescanSeries\",\"seriesId\":$(item series_id)}" "$SONARR_URL/api/v3/command" >/dev/null
  fi
  state "$key" --status done --progress 100
  rm -f "$ITEM"
  log "DONE $key: $(du -h "$new" | cut -f1) in the library, original in $arch"
}

# remove_torrents MOVIE_ID  delete the movie's torrents and their files (only what's in the library is seeded)
remove_torrents(){
  local hashes h qb
  hashes=$(curl -sf -m 30 -H "X-Api-Key: $RADARR_KEY" "$RADARR_URL/api/v3/history/movie?movieId=$1" |
    python3 -c 'import json,sys; print(" ".join(sorted({x["downloadId"].lower() for x in json.load(sys.stdin) if x.get("downloadId")})))') || return 0
  qb=$(kubectl -n qbittorrent get pod -l app=qbittorrent -o name 2>/dev/null | head -1)
  [ -n "$qb" ] || qb=$(kubectl -n qbittorrent get pod -o name 2>/dev/null | head -1)
  for h in $hashes; do
    kubectl -n qbittorrent exec "${qb#pod/}" -- curl -s -d "hashes=$h&deleteFiles=true" \
      http://localhost:8081/api/v2/torrents/delete >/dev/null 2>&1 && log "removed torrent $h" || true
  done
}

# 0. we hold the lock, so nothing is converting: anything still marked so was cut off (reboot, crash)
if [ $DRY = 0 ]; then
  for k in $(python3 "$BIN/pick.py" reset-stale --dir "$STATE_DIR"); do
    log "$k was cut off: queued again"; rm -f "$B/out/$k.mkv"
  done
fi

# 1. finished, checked conversions (state "swap") waiting for nobody to be watching
if [ $DRY = 0 ]; then
  for f in "$B"/out/*.item.json; do
    [ -e "$f" ] || continue
    k=$(basename "$f" .item.json)
    [ "$(python3 "$BIN/pick.py" status --dir "$STATE_DIR" --key "$k")" = swap ] && [ -e "$B/out/$k.mkv" ] && swap "$k" || true
  done
fi

# 2. what needs converting
python3 "$BIN/pick.py" fetch --since "$CONVERT_SINCE" > "$B/work/catalog.json"
mapfile -t C < <(python3 "$BIN/pick.py" candidates --since "$CONVERT_SINCE" --catalog "$B/work/catalog.json" --state-dir "$STATE_DIR")
if [ ${#C[@]} = 0 ]; then log "nothing to convert"; exit 0; fi
if [ $DRY = 1 ]; then
  for c in "${C[@]}"; do python3 -c "import json,sys; c=json.loads(sys.argv[1]); print('%s: %s %.1f GB -> %.1f GB' % (c['key'], c['title'], c['size']/1e9, c['target_gb']))" "$c"; done
  exit 0
fi
for c in "${C[@]}"; do   # show them all as queued on the card
  k=$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["key"])' "$c"); state "$k" --status queued
done

# 3. convert the first one
ITEM=$(mktemp "$B/work/item.XXXX"); printf '%s' "${C[0]}" > "$ITEM"
KEY=$(item key); SRC=$(item path); OUT=$B/out/$KEY.mkv; LOG=$B/logs/$KEY.log
mv "$ITEM" "$B/out/$KEY.item.json"; ITEM=$B/out/$KEY.item.json
log "converting $KEY ($(item title)), log: $LOG"
if ! STATE_KEY=$KEY "$BIN/rip.sh" "$SRC" "$OUT" "$(item target_gb)" >>"$LOG" 2>&1; then
  state "$KEY" --status failed; rm -f "$OUT" "$ITEM"; log "FAILED $KEY: rip failed, original kept (see $LOG)"; exit 1
fi
if ! verify "$SRC" "$OUT" >>"$LOG" 2>&1; then
  state "$KEY" --status failed; rm -f "$OUT" "$ITEM"; log "FAILED $KEY: checks failed, original kept (see $LOG)"; exit 1
fi
state "$KEY" --status swap --progress 100 --stage "waiting to replace the big file"
swap "$KEY"
