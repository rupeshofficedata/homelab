#!/usr/bin/env bash
# test_rip_exit.sh - rip.sh must exit 0 after a good encode even though its pause watcher has already
# stopped by itself (it ends when the pod is deleted): the EXIT trap's kill must not fail the script.
here=$(cd "$(dirname "$0")" && pwd)
trap_line=$(grep -m1 "pause_watcher & PW_PID" "$here/rip.sh" | sed 's/^pause_watcher & PW_PID=\$!; //')
[ -n "$trap_line" ] || { echo "FAIL: EXIT trap line not found in rip.sh"; exit 1; }
bash -c "set -euo pipefail; sleep 0.1 & PW_PID=\$!; $trap_line; sleep 0.3; true"
rc=$?
[ $rc = 0 ] && echo "ok: exit 0 when the watcher is already gone" || { echo "FAIL: exit $rc when the watcher is already gone"; exit 1; }
