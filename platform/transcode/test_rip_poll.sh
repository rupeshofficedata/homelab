#!/usr/bin/env bash
# test_rip_poll.sh - poll_log (rip.sh) must pass on ffmpeg's \r-only status while the pod still runs,
# because kubectl logs -f holds those back until a newline (the end of the encode).
set -u
here=$(cd "$(dirname "$0")" && pwd); fake=$(mktemp -d); trap 'rm -rf "$fake"' EXIT
cat >"$fake/kubectl" <<'K'
#!/usr/bin/env bash
# fake kubectl: the pod runs for 2 phase checks, then Succeeded; ffmpeg status uses \r only
n=$(cat "$FAKE/n" 2>/dev/null || echo 0)
case "$*" in
  *jsonpath*) echo $((n+1)) >"$FAKE/n"; [ "$n" -lt 2 ] && printf Running || printf Succeeded ;;
  *--tail=1*) printf 'frame=1 time=00:00:%02d.00 x\rframe=2 time=00:00:%02d.00 y' $((n*10)) $((n*10+5)) ;;
  *logs*)     printf '== encode on GPU\nframe=1 time=00:00:01.00 x\rframe=9 time=00:00:30.00 z\nENCODE_DONE\n' ;;
esac
K
chmod +x "$fake/kubectl"
fn=$(sed -n '/^poll_log(){/,/^}/p' "$here/rip.sh")
[ -n "$fn" ] || { echo "FAIL: poll_log not found in rip.sh"; exit 1; }
out=$(FAKE=$fake PATH="$fake:$PATH" POLL_S=0 bash -c "$fn"$'\n''poll_log rip-x')
fail=0
check(){ grep -qF -- "$1" <<<"$out" && echo "ok: $2" || { echo "FAIL: $2"; fail=1; }; }
check 'time=00:00:15.00 y' "newest status line while running (1st poll)"
check 'time=00:00:25.00 y' "newest status line while running (2nd poll)"
check 'ENCODE_DONE'        "rest of the log after the pod stops"
grep -qE 'time=00:00:(10|20).00 x' <<<"$out" && { echo "FAIL: older status lines passed on"; fail=1; } || echo "ok: only the newest status line"
exit $fail
