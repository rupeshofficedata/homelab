#!/usr/bin/env bash
# browser.sh - turn the on-demand browser (apps/browser) on and off, and help you sign in.
#   up      start it (1 copy) and wait until Claude Code can use it (http://127.0.0.1:30931/mcp)
#   down    stop it (0 copies). The profile (sign-ins) is kept.
#   status  show whether it runs
#   login   open the browser's live view for you, so YOU type a password (it never goes through chat):
#           keeps a tunnel open on the server's 127.0.0.1:9222 until Ctrl+C. Then, on your laptop:
#             ssh -L 9222:127.0.0.1:9222 homelab
#           In Chrome open chrome://inspect -> Configure... -> add localhost:9222 -> "inspect" under the tab
#           -> type in the page shown on the left. Claude must have opened the sign-in page first.
set -euo pipefail
export KUBECONFIG=${KUBECONFIG:-$HOME/.kube/homelab}
k(){ kubectl -n browser "$@" 2>/dev/null; }

case ${1:-status} in
  up)
    k scale deploy/browser --replicas=1 >/dev/null
    k rollout status deploy/browser --timeout=180s >/dev/null
    for _ in $(seq 30); do
      curl -s -m 2 -o /dev/null http://127.0.0.1:30931/mcp && { echo "browser up: http://127.0.0.1:30931/mcp"; exit 0; }
      sleep 1
    done
    echo "browser pod runs but port 30931 does not answer" >&2; exit 1 ;;
  down)
    k scale deploy/browser --replicas=0 >/dev/null; echo "browser down (sign-ins kept)" ;;
  status)
    n=$(k get deploy/browser -o jsonpath='{.status.readyReplicas}'); echo "browser: ${n:-0} running" ;;
  login)
    pod=$(k get pod -l app=browser -o jsonpath='{.items[0].metadata.name}') || true
    [[ -n ${pod:-} ]] || { echo "browser is not running: run '$0 up' first" >&2; exit 1; }
    echo "Live view on 127.0.0.1:9222 (Ctrl+C to close). On your laptop: ssh -L 9222:127.0.0.1:9222 homelab"
    echo "then Chrome -> chrome://inspect -> Configure -> localhost:9222 -> inspect"
    exec kubectl -n browser port-forward --address 127.0.0.1 "pod/$pod" 9222:9222 ;;
  *) sed -n 2,10p "$0"; exit 2 ;;
esac
