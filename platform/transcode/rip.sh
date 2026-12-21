#!/bin/bash
# Usage: rip.sh SOURCE.mkv OUTPUT.mkv [TARGET_GB=11]
# Re-encodes video on the GTX 1080 (HEVC Main10), keeps HDR10/HDR10+/DV, copies English+Hindi audio/subs.
# Optional env STATE_DIR + STATE_KEY: keep a state file up to date for the "Coming to Jellyfin" card
# (waiting / converting with % and estimate / paused / failed; rip-queue.sh marks done).
# Lives in platform/transcode/ in the repo; install.sh copies it to /srv/homelab/data/transcode/bin.
set -euo pipefail
SRC=$(realpath "$1"); OUT="$2"; TGB=${3:-11}
export KUBECONFIG=~/.kube/homelab
D=/srv/homelab/data; DR=/srv/drive
if [[ "$SRC" == $D/* ]]; then PSRC=/data${SRC#$D}; elif [[ "$SRC" == $DR/* ]]; then PSRC=/drive${SRC#$DR}; else echo "source must be under $D or $DR"; exit 1; fi
NAME=$(basename "${SRC%.*}" | tr -c 'A-Za-z0-9\n' '-' | cut -c1-40 | tr 'A-Z' 'a-z')
W=$D/transcode/work/$NAME; PW=/data/transcode/work/$NAME; rm -rf "$W"; mkdir -p "$W"
log(){ echo "$(date '+%F %T') $*"; }
BIN=$(dirname "$(realpath "$0")")
state(){ [ -n "${STATE_KEY:-}" ] && python3 "$BIN/pick.py" write-state --dir "$STATE_DIR" --key "$STATE_KEY" "$@" || true; }
trap 'state --status failed' ERR
is_rip(){ readlink /proc/$1/cwd 2>/dev/null | grep -q '/transcode/work/' && tr '\0' ' ' < /proc/$1/cmdline 2>/dev/null | grep -q hevc_nvenc; }
rip_running(){ for p in $(nvidia-smi --query-compute-apps=pid --format=csv,noheader); do is_rip $p && return 0; done; return 1; }
other_gpu_apps(){ for p in $(nvidia-smi --query-compute-apps=pid --format=csv,noheader); do is_rip $p || echo $p; done; }
my_ffmpeg(){ for p in $(pgrep -u "$(id -u)" -x ffmpeg); do [ "$(readlink /proc/$p/cwd 2>/dev/null)" = "$PW" ] && tr '\0' ' ' < /proc/$p/cmdline | grep -q hevc_nvenc && echo $p; done; }
pause_watcher(){ # pause our encoder while anything else uses the GPU, resume when free again
  set +e +o pipefail; local paused=0 freec=0 p
  while kubectl -n transcode get pod $POD >/dev/null 2>&1; do
    p=$(my_ffmpeg | head -1)
    if [ -n "$p" ]; then
      if [ -n "$(other_gpu_apps)" ]; then freec=0; [ $paused = 0 ] && { kill -STOP $p && paused=1 && log "PAUSED: GPU needed by another app" && state --status paused; }
      elif [ $paused = 1 ]; then freec=$((freec+1)); [ $freec -ge 2 ] && { kill -CONT $p && paused=0 && log "RESUMED: GPU free" && state --status converting; }; fi
    fi
    sleep 15
  done; }
# --- wait for a free GPU (no compute apps, <10% busy, twice in a row) ---
free=0; until [ $free -ge 2 ]; do
  apps=$(other_gpu_apps | wc -l); util=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits)
  if [ "$apps" = 0 ] && [ "$util" -lt 10 ] && ! rip_running; then free=$((free+1)); else free=0; log "GPU busy (apps=$apps util=$util%), waiting"; state --status waiting; sleep 240; fi
  [ $free -lt 2 ] && sleep 20
done; log "GPU free, starting"; START=$(date +%s); state --status converting --progress 0
# --- probe: ffprobe for timing/bitrates, mkvmerge for track ids ---
mkvmerge -J "$SRC" > "$W/probe.json"
ffprobe -v error -show_format -show_streams -of json "$SRC" > "$W/ffprobe.json"
read -r DUR FPS AUD SUB ABPS HDR HEIGHT < <(python3 - "$W/probe.json" "$W/ffprobe.json" <<'PY'
import json,sys
mk=json.load(open(sys.argv[1])); ff=json.load(open(sys.argv[2])); ok=('eng','hin','en','hi')
dur=float(ff['format']['duration'])
v=[x for x in ff['streams'] if x['codec_type']=='video'][0]; fps=v.get('avg_frame_rate') or v['r_frame_rate']
t=mk['tracks']; lang=lambda x:(x['properties'].get('language') or 'und')
a=[x for x in t if x['type']=='audio' and lang(x) in ok] or [x for x in t if x['type']=='audio'][:1]
s=[x for x in t if x['type']=='subtitles' and lang(x) in ok]
fa={i:x for i,x in enumerate([x for x in ff['streams'] if x['codec_type']=='audio'])}
mka=[x['id'] for x in t if x['type']=='audio']
abps=0
for x in a:
    st=fa.get(mka.index(x['id']),{})
    abps+=int(st.get('bit_rate') or st.get('tags',{}).get('BPS') or 768000)
hdr=1 if v.get('color_transfer') in ('smpte2084','arib-std-b67') else 0
print(f"{dur:.0f} {fps} {','.join(str(x['id']) for x in a)} {','.join(str(x['id']) for x in s) or '-'} {abps} {hdr} {v.get('height') or 1080}")
PY
)
# HDR10+ / DV detection via the tools on a short sample
KBPS=$(python3 -c "print(int(($TGB*8e9*0.985 - $ABPS*$DUR)/$DUR/1000))")
log "duration=${DUR}s audio_tracks=$AUD subs=$SUB audio_bps=$ABPS -> video ${KBPS} kbps"
IMG=$(kubectl -n jellyfin get deploy -o jsonpath='{.items[0].spec.template.spec.containers[0].image}' 2>/dev/null)
POD=rip-$(date +%s)
# sample metadata detection inside the pod first
cat <<YAML | kubectl apply -f - >/dev/null 2>&1
apiVersion: v1
kind: Pod
metadata: {name: $POD, namespace: transcode, labels: {app: rip}}
spec:
  runtimeClassName: nvidia
  restartPolicy: Never
  securityContext: {runAsUser: 1000, runAsGroup: 1000}
  containers:
  - name: ff
    image: $IMG
    command: ["sh","-c"]
    args:
    - |
      F=/usr/lib/jellyfin-ffmpeg/ffmpeg; cd "$PW"
      \$F -v error -i "$PSRC" -map 0:v:0 -frames:v 200 -c copy -bsf:v hevc_mp4toannexb -f hevc sample.hevc
      DV=0; /tools/dovi_tool extract-rpu sample.hevc -o r.bin >/dev/null 2>&1 && [ -s r.bin ] && DV=1; rm -f r.bin
      H=0; /tools/hdr10plus_tool extract sample.hevc -o h.json >/dev/null 2>&1 && [ -s h.json ] && grep -q SceneInfo h.json && H=1; rm -f h.json
      rm -f sample.hevc; echo "DETECT DV=\$DV HDR10PLUS=\$H"
      exec sh /tools/encode-in-pod.sh "$PSRC" "$PW" $KBPS \$DV \$H $HDR
    env: [{name: NVIDIA_DRIVER_CAPABILITIES, value: "compute,video,utility"}]
    resources: {limits: {nvidia.com/gpu: 1, memory: 4Gi}}
    volumeMounts: [{name: data, mountPath: /data}, {name: drive, mountPath: /drive, readOnly: true}, {name: tools, mountPath: /tools}]
  volumes:
  - {name: data, hostPath: {path: $D, type: Directory}}
  - {name: drive, hostPath: {path: $DR, type: Directory}}
  - {name: tools, hostPath: {path: $D/transcode/bin, type: Directory}}
YAML
# poll_log POD  every POLL_S (30) s print the pod's newest ffmpeg status line, until the pod stops;
# then the rest of its log (errors, ENCODE_DONE). Not "kubectl logs -f": ffmpeg ends its status lines
# with \r only, and -f holds those back until a newline, so the card would sit at 0 % until the end.
poll_log(){
  local ph
  while ph=$(kubectl -n transcode get pod "$1" -o jsonpath='{.status.phase}' 2>/dev/null) && { [ "$ph" = Running ] || [ "$ph" = Pending ]; }; do
    kubectl -n transcode logs "$1" --tail=1 2>/dev/null | tr '\r' '\n' | grep 'time=' | tail -1
    sleep "${POLL_S:-30}"
  done
  kubectl -n transcode logs "$1" 2>/dev/null | tr '\r' '\n' | grep -v '^frame=' || true
}
log "pod $POD started"; sleep 15
pause_watcher & PW_PID=$!; trap 'kill $PW_PID 2>/dev/null || true' EXIT   # the watcher may have ended already (pod gone)
if [ -n "${STATE_KEY:-}" ]; then
  poll_log $POD | python3 "$BIN/pick.py" progress --dir "$STATE_DIR" --key "$STATE_KEY" --duration "$DUR" || true
else
  poll_log $POD || true
fi
until ph=$(kubectl -n transcode get pod $POD -o jsonpath='{.status.phase}' 2>/dev/null); [ "$ph" = Succeeded ] || [ "$ph" = Failed ]; do sleep 10; done
[ "$ph" = Succeeded ] && kubectl -n transcode logs $POD 2>/dev/null | grep -q ENCODE_DONE || { log "encode FAILED"; state --status failed; exit 1; }
kubectl -n transcode delete pod $POD --wait=false >/dev/null 2>&1
# --- mux: new video + original English/Hindi audio + subs + chapters ---
SUBARG=(--no-subtitles); [ "$SUB" != - ] && SUBARG=(--subtitle-tracks "$SUB")
mkvmerge -q -o "$OUT" --default-duration 0:${FPS}p "$W/final.hevc" --no-video --audio-tracks "$AUD" "${SUBARG[@]}" --no-attachments "$SRC"
log "DONE $OUT $(du -h "$OUT" | cut -f1)"
[ -n "${STATE_KEY:-}" ] && python3 "$BIN/pick.py" update-speed --dir "$STATE_DIR" --height "$HEIGHT" \
  --runtime-min "$(( DUR / 60 ))" --elapsed-min "$(( ($(date +%s) - START) / 60 + 1 ))" || true
