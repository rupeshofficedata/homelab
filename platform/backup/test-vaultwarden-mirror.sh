#!/usr/bin/env bash
# test-vaultwarden-mirror.sh - checks vaultwarden-mirror.sh against a fake vault.
# Runs as a normal user, needs restic and python3, no network. Both "targets" are local
# restic repositories in a temporary folder (the Google one is stood in by a plain folder).
#   bash platform/backup/test-vaultwarden-mirror.sh
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
MIRROR=$HERE/vaultwarden-mirror.sh

T=$(mktemp -d)
holders=()
cleanup() { for p in "${holders[@]}"; do kill "$p" 2>/dev/null; done; rm -rf "$T"; }
trap cleanup EXIT

VAULT=$T/storage/pvc-1_vaultwarden_vaultwarden-data
LOCAL_REPO=$T/local-repo
REMOTE_REPO=$T/remote-repo
STATE=$T/state
PW=$T/password
ENV_FILE=$T/mirror.env
export CACHE_DIRECTORY=$T/cache

failures=0
ok()   { echo "ok   $1"; }
bad()  { echo "FAIL $1: $2"; failures=$((failures + 1)); }

# --- Helpers ---------------------------------------------------------------------------
snapshots() { restic -r "$1" --password-file "$PW" snapshots --json --tag vaultwarden-mirror 2>/dev/null \
                | python3 -c 'import json,sys; print(len(json.load(sys.stdin) or []))'; }
run_mirror() { VW_MIRROR_ENV=$ENV_FILE bash "$MIRROR" > "$T/out" 2>&1; echo $? > "$T/rc"; }
rc()  { cat "$T/rc"; }
prom_value() { sed -n "s/^homelab_vaultwarden_mirror_last_success_timestamp_seconds{target=\"$1\"} //p" "$STATE/vaultwarden_mirror.prom" 2>/dev/null; }
vault_sum() { (cd "$VAULT" && find . -type f -printf '%p %s %T@\n' | sort; find . -type f -exec sha256sum {} + | sort) | sha256sum; }
# add_cipher NAME  Insert a row the way Vaultwarden does: the change stays in the WAL file,
# db.sqlite3 itself is not touched (no checkpoint, the connection stays open).
add_cipher() {
  python3 -I -c 'import sqlite3, sys, time
c = sqlite3.connect(sys.argv[1]); c.execute("PRAGMA wal_autocheckpoint=0")
c.execute("INSERT INTO ciphers(name) VALUES (?)", (sys.argv[2],)); c.commit()
print("ready", flush=True); time.sleep(600)' "$VAULT/db.sqlite3" "$1" > "$T/holder.out" &
  holders+=($!)
  for _ in $(seq 50); do grep -q ready "$T/holder.out" 2>/dev/null && return; sleep 0.1; done
}

# --- Fake vault ----------------------------------------------------------------------
mkdir -p "$VAULT/icon_cache" "$STATE" "$CACHE_DIRECTORY"
python3 -I -c 'import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("PRAGMA journal_mode=WAL")
c.execute("CREATE TABLE ciphers(id INTEGER PRIMARY KEY, name TEXT)")
c.executemany("INSERT INTO ciphers(name) VALUES (?)", [("a",), ("b",), ("c",)]); c.commit()' "$VAULT/db.sqlite3"
echo "key" > "$VAULT/rsa_key.pem"
echo "png" > "$VAULT/icon_cache/x.png"
cp "$VAULT/db.sqlite3" "$VAULT/db_20260101_000000.sqlite3"
echo "test-password" > "$PW"
restic init -r "$LOCAL_REPO"  --password-file "$PW" >/dev/null
restic init -r "$REMOTE_REPO" --password-file "$PW" >/dev/null
cat > "$ENV_FILE" <<ENV
VAULTWARDEN_DATA_GLOB=$T/storage/*_vaultwarden_vaultwarden-data
PASSWORD_FILE=$PW
LOCAL_REPO=$LOCAL_REPO
REMOTE_REPO=$REMOTE_REPO
STATE_DIR=$STATE
STAGING_DIR=$T/staging
ENV

before=$(vault_sum)

# --- Tests ---------------------------------------------------------------------------
test_first_run_snapshots_both() {
  run_mirror
  [[ $(rc) == 0 ]] || { bad "${FUNCNAME[0]}" "exit $(rc): $(tail -3 "$T/out")"; return; }
  [[ $(snapshots "$LOCAL_REPO") == 1 && $(snapshots "$REMOTE_REPO") == 1 ]] || { bad "${FUNCNAME[0]}" "snapshots $(snapshots "$LOCAL_REPO")/$(snapshots "$REMOTE_REPO")"; return; }
  [[ -n $(prom_value local) && -n $(prom_value remote) ]] || { bad "${FUNCNAME[0]}" "metric lines missing"; return; }
  ok "${FUNCNAME[0]}"
}

test_no_change_no_snapshot() {
  run_mirror
  [[ $(rc) == 0 ]] || { bad "${FUNCNAME[0]}" "exit $(rc)"; return; }
  [[ $(snapshots "$LOCAL_REPO") == 1 && $(snapshots "$REMOTE_REPO") == 1 ]] || { bad "${FUNCNAME[0]}" "new snapshot made"; return; }
  ok "${FUNCNAME[0]}"
}

test_vault_folder_untouched() {
  [[ $(vault_sum) == "$before" ]] && ok "${FUNCNAME[0]}" || bad "${FUNCNAME[0]}" "vault folder changed"
}

test_wal_only_change_detected() {
  local db_mtime; db_mtime=$(stat -c %Y "$VAULT/db.sqlite3")
  sleep 1; add_cipher d
  [[ $(stat -c %Y "$VAULT/db.sqlite3") == "$db_mtime" ]] || { bad "${FUNCNAME[0]}" "setup: db.sqlite3 changed, not a WAL-only change"; return; }
  run_mirror
  [[ $(rc) == 0 ]] || { bad "${FUNCNAME[0]}" "exit $(rc)"; return; }
  [[ $(snapshots "$LOCAL_REPO") == 2 && $(snapshots "$REMOTE_REPO") == 2 ]] || { bad "${FUNCNAME[0]}" "WAL change not saved"; return; }
  ok "${FUNCNAME[0]}"
}

test_restored_db_is_complete() {
  local r=$T/restore; rm -rf "$r"
  restic -r "$REMOTE_REPO" --password-file "$PW" restore latest --target "$r" >/dev/null 2>&1
  local db; db=$(find "$r" -name db.sqlite3 | head -1)
  [[ -n $db ]] || { bad "${FUNCNAME[0]}" "no db.sqlite3 in snapshot"; return; }
  local rows; rows=$(python3 -I -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("select count(*) from ciphers").fetchone()[0])' "$db")
  [[ $rows == 4 ]] || { bad "${FUNCNAME[0]}" "rows=$rows, want 4"; return; }
  [[ -n $(find "$r" -name rsa_key.pem) ]] || { bad "${FUNCNAME[0]}" "rsa_key.pem missing"; return; }
  [[ -z $(find "$r" -name icon_cache -o -name 'db_2026*') ]] || { bad "${FUNCNAME[0]}" "icon_cache or old db_ copies included"; return; }
  ok "${FUNCNAME[0]}"
}

test_remote_failure_isolated() {
  local remote_before; remote_before=$(prom_value remote)
  mv "$REMOTE_REPO" "$T/remote-away"
  sleep 1; add_cipher e
  run_mirror
  [[ $(rc) == 1 ]] || { bad "${FUNCNAME[0]}" "exit $(rc), want 1"; mv "$T/remote-away" "$REMOTE_REPO"; return; }
  [[ $(snapshots "$LOCAL_REPO") == 3 ]] || { bad "${FUNCNAME[0]}" "local not saved while remote down"; mv "$T/remote-away" "$REMOTE_REPO"; return; }
  [[ $(prom_value remote) == "$remote_before" ]] || { bad "${FUNCNAME[0]}" "remote metric moved on failure"; mv "$T/remote-away" "$REMOTE_REPO"; return; }
  mv "$T/remote-away" "$REMOTE_REPO"
  run_mirror
  [[ $(rc) == 0 && $(snapshots "$REMOTE_REPO") == 3 ]] || { bad "${FUNCNAME[0]}" "remote not retried (exit $(rc), $(snapshots "$REMOTE_REPO") snapshots)"; return; }
  ok "${FUNCNAME[0]}"
}

test_overlap_lock() {
  exec 8> "$STATE/vaultwarden-mirror.lock"; flock 8     # this shell holds the lock, like a busy run
  local start=$SECONDS; run_mirror
  flock -u 8; exec 8>&-
  [[ $(rc) == 0 && $((SECONDS - start)) -lt 5 ]] && grep -qi "still running" "$T/out" \
    && ok "${FUNCNAME[0]}" || bad "${FUNCNAME[0]}" "exit $(rc), out: $(tail -2 "$T/out")"
}

test_missing_vault_folder() {
  local n_local; n_local=$(snapshots "$LOCAL_REPO")
  sed -i "s|^VAULTWARDEN_DATA_GLOB=.*|VAULTWARDEN_DATA_GLOB=$T/nothing/*_vaultwarden|" "$ENV_FILE"
  run_mirror
  [[ $(rc) == 0 ]] && grep -qi "not installed" "$T/out" && [[ $(snapshots "$LOCAL_REPO") == "$n_local" ]] \
    && ok "${FUNCNAME[0]}" || bad "${FUNCNAME[0]}" "exit $(rc), out: $(tail -2 "$T/out")"
}

test_same_snapshot_path() {
  # One fixed staging path: restic finds the parent snapshot, and the "keep" rules see one series.
  local paths; paths=$(restic -r "$LOCAL_REPO" --password-file "$PW" snapshots --json --tag vaultwarden-mirror \
    | python3 -c 'import json,sys; print(len({tuple(s["paths"]) for s in json.load(sys.stdin)}))')
  [[ $paths == 1 ]] && ok "${FUNCNAME[0]}" || bad "${FUNCNAME[0]}" "$paths different snapshot paths"
}

test_retention_prunes() {
  # Four old snapshots on the same day, made from different folders (like older runs).
  # restic keeps the last one of the day, plus the oldest one while the history is shorter
  # than the keep window (restic 0.18): 2 left. Without one series (--group-by) all 4 stay.
  local i
  for i in 1 2 3 4; do
    mkdir -p "$T/old$i"; echo "$i" > "$T/old$i/f"
    (cd "$T/old$i" && restic -r "$LOCAL_REPO" --password-file "$PW" backup . --tag vaultwarden-mirror --host homelab \
      --time "2026-01-05 10:0$i:00" --quiet)
  done
  rm -f "$STATE"/vaultwarden-mirror-pruned-*          # a new day: prune runs on the next change
  sleep 1; add_cipher f
  run_mirror
  local left; left=$(restic -r "$LOCAL_REPO" --password-file "$PW" snapshots --json --tag vaultwarden-mirror \
    | python3 -c 'import json,sys; print(sum(s["time"].startswith("2026-01-05") for s in json.load(sys.stdin)))')
  [[ $(rc) == 0 && $left == 2 ]] && ok "${FUNCNAME[0]}" || bad "${FUNCNAME[0]}" "exit $(rc), $left snapshots left from 2026-01-05 (want 2)"
}

test_remote_hang_bounded() {
  # A remote that never answers: a server that accepts connections and stays silent.
  local n_local; n_local=$(snapshots "$LOCAL_REPO")
  python3 -I -c 'import socket, sys
s = socket.socket(); s.bind(("127.0.0.1", 0)); s.listen(50)
open(sys.argv[1], "w").write(str(s.getsockname()[1])); conns = []
while True: conns.append(s.accept()[0])' "$T/port" & holders+=($!)
  for _ in $(seq 50); do [[ -s $T/port ]] && break; sleep 0.1; done
  cp "$ENV_FILE" "$T/env.saved"
  sed -i "s|^REMOTE_REPO=.*|REMOTE_REPO=rest:http://127.0.0.1:$(cat "$T/port")/|" "$ENV_FILE"
  sleep 1; add_cipher g
  local start=$SECONDS
  timeout 60 env VW_MIRROR_ENV="$ENV_FILE" MIRROR_TIMEOUT=3s bash "$MIRROR" > "$T/out" 2>&1; echo $? > "$T/rc"
  local took=$((SECONDS - start))
  mv "$T/env.saved" "$ENV_FILE"
  [[ $(rc) == 1 && $took -lt 30 && $(snapshots "$LOCAL_REPO") == $((n_local + 1)) ]] \
    && ok "${FUNCNAME[0]}" || bad "${FUNCNAME[0]}" "exit $(rc) after ${took}s, local $(snapshots "$LOCAL_REPO") (want $((n_local + 1)))"
}

test_first_run_snapshots_both
test_no_change_no_snapshot
test_vault_folder_untouched
test_wal_only_change_detected
test_restored_db_is_complete
test_remote_failure_isolated
test_same_snapshot_path
test_retention_prunes
test_remote_hang_bounded
test_overlap_lock
test_missing_vault_folder

if (( failures == 0 )); then echo "ALL PASS"; else echo "$failures FAILED"; exit 1; fi
