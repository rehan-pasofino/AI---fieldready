#!/usr/bin/env bash
# Assemble the promo cut from recorded clips + cards.
#   ./assemble.sh            -> out/promo-silent.mp4 (no audio track)
#   ./assemble.sh vo.mp3     -> out/promo.mp4 (with the narration track)
# Requires ffmpeg. Captions are pre-rendered PNG pills (assets/captions/) —
# this ffmpeg build has no drawtext. Re-run any time a clip is re-recorded.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out/tmp

NAVY="0x081333"
SIZE="1600x900"
FPS=30
ENC=(-c:v libx264 -preset medium -crf 19 -pix_fmt yuv420p -r $FPS -an)

seg() { # $1 out  $2 in-clip  $3 caption key (optional)
  if [ -n "${3:-}" ]; then
    ffmpeg -y -loglevel error -i "$2" -i "assets/captions/$3.png" \
      -filter_complex "[0:v]scale=$SIZE,setsar=1[v];[v][1:v]overlay=(W-w)/2:H-h-56" \
      "${ENC[@]}" "out/tmp/$1.mp4"
  else
    ffmpeg -y -loglevel error -i "$2" -vf "scale=$SIZE,setsar=1" "${ENC[@]}" "out/tmp/$1.mp4"
  fi
  echo "  seg: $1"
}

card() { # $1 out  $2 png  $3 duration
  ffmpeg -y -loglevel error -loop 1 -t "$3" -i "$2" \
    -vf "scale=$SIZE,setsar=1,fade=t=in:d=0.4,fade=t=out:st=$(echo "$3-0.4" | bc):d=0.4" \
    "${ENC[@]}" "out/tmp/$1.mp4"
  echo "  seg: $1 (card)"
}

echo "building segments…"
card 00-intro assets/card-intro.png 3.2

seg 10-meeting    clips/meeting.webm    meeting
seg 20-tasks      clips/tasks.webm      tasks
seg 30-sop        clips/sop.webm        sop
seg 40-wcr        clips/wcr.webm        wcr

# PDF beat: full-width pan down page 1 (no zoompan — it stretches a portrait
# page to fill 16:9 and distorts it; an animated crop keeps the aspect true)
ffmpeg -y -loglevel error -loop 1 -t 4.5 -i assets/wcr-v2-page1.png -i assets/captions/pdf.png \
  -filter_complex "[0:v]fps=$FPS,scale=1600:-2,crop=1600:900:0:'(ih*0.62-900)*t/4.5',setsar=1[v];[v][1:v]overlay=(W-w)/2:H-h-56" \
  -t 4.5 "${ENC[@]}" out/tmp/45-pdf.mp4
echo "  seg: 45-pdf (zoom)"

seg 50-whitelabel clips/whitelabel.webm whitelabel

# Mobile beat: portrait clip composited on navy
ffmpeg -y -loglevel error -f lavfi -i "color=c=${NAVY}:s=$SIZE:r=$FPS" -i clips/mobile.webm -i assets/captions/mobile.png \
  -filter_complex "[1:v]scale=-2:820[ph];[0:v][ph]overlay=(W-w)/2:(H-h)/2:shortest=1[v];[v][2:v]overlay=(W-w)/2:H-h-56" \
  "${ENC[@]}" out/tmp/60-mobile.mp4
echo "  seg: 60-mobile (composite)"

card 70-cta assets/card-cta.png 4.0

echo "concatenating…"
: > out/tmp/list.txt
for f in out/tmp/[0-9]*.mp4; do echo "file '$(basename "$f")'" >> out/tmp/list.txt; done
ffmpeg -y -loglevel error -f concat -safe 0 -i out/tmp/list.txt -c copy out/promo-silent.mp4

if [ -n "${1:-}" ]; then
  ffmpeg -y -loglevel error -i out/promo-silent.mp4 -i "$1" \
    -c:v copy -c:a aac -b:a 160k -shortest out/promo.mp4
  echo "wrote out/promo.mp4 (with narration)"
else
  echo "wrote out/promo-silent.mp4"
fi
ffprobe -v error -show_entries format=duration -of csv=p=0 out/promo-silent.mp4 | xargs echo "duration:"
