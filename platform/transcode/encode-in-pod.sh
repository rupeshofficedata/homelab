#!/bin/sh
# Runs inside the GPU pod. Args: SRC WORKDIR VIDEO_KBPS HAS_DV HAS_HDR10PLUS [IS_HDR=1]
# IS_HDR=0 (normal SDR video): no HDR colour tags, so SDR shows with the right colours.
set -eu
trap 'echo "ENCODE_FAILED line $LINENO"' ERR 2>/dev/null || true
SRC="$1"; W="$2"; KBPS="$3"; DV="$4"; H10P="$5"; HDR="${6:-1}"
COLOR="-color_primaries bt2020 -color_trc smpte2084 -colorspace bt2020nc"; [ "$HDR" = 1 ] || COLOR=""
F=/usr/lib/jellyfin-ffmpeg/ffmpeg; T=/tools
cd "$W"
annexb() { $F -v error -i "$SRC" -map 0:v:0 -c copy -bsf:v hevc_mp4toannexb -f hevc -; }
if [ "$DV" = 1 ];   then echo "== extract Dolby Vision RPU (convert to 8.1)"; annexb | $T/dovi_tool -m 2 extract-rpu - -o rpu.bin; fi
if [ "$H10P" = 1 ]; then echo "== extract HDR10+ metadata"; annexb | $T/hdr10plus_tool extract - -o hdr10plus.json; fi
echo "== encode on GPU at ${KBPS} kbps"
$F -y -hide_banner -v warning -stats -hwaccel cuda -hwaccel_output_format cuda -i "$SRC" -map 0:v:0 \
  -c:v hevc_nvenc -profile:v main10 -preset p7 -tune hq -rc vbr -multipass fullres \
  -b:v ${KBPS}k -maxrate $((KBPS*25/10))k -bufsize $((KBPS*4))k -spatial-aq 1 -aq-strength 8 -rc-lookahead 32 \
  $COLOR -f hevc video.hevc
V=video.hevc
if [ "$H10P" = 1 ]; then echo "== inject HDR10+"; $T/hdr10plus_tool inject -i $V -j hdr10plus.json -o v_h10p.hevc; V=v_h10p.hevc; fi
if [ "$DV" = 1 ];   then echo "== inject Dolby Vision"; $T/dovi_tool inject-rpu -i $V --rpu-in rpu.bin -o v_dv.hevc; V=v_dv.hevc; fi
ln -sf "$V" final.hevc; echo "ENCODE_DONE $V"
