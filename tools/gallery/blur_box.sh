#!/bin/sh
# blur_box.sh <image.jpg> x0,y0,x1,y1 [...]  - pixelate boxes (frame fractions 0-1) in place, for gallery frames
# that may show nudity. Runs ffmpeg inside the video-editor container.
img=$(readlink -f "$1"); shift
[ $# -gt 0 ] || { echo "give at least one box: x0,y0,x1,y1"; exit 2; }
new=$(mktemp) || exit 1
trap 'rm -f "$new"' EXIT
f=""; i=0; prev="[0:v]"
for b in "$@"; do
  IFS=, read -r x0 y0 x1 y1 <<EOB
$b
EOB
  i=$((i+1))
  f="$f${prev}split[a$i][b$i];[b$i]crop=iw*($x1-$x0):ih*($y1-$y0):iw*$x0:ih*$y0,scale=iw/40:-1,scale=iw*40:-1:flags=neighbor,boxblur=10[p$i];[a$i][p$i]overlay=W*$x0:H*${y0}[o$i];"
  prev="[o$i]"
done
docker exec -i video-editor ffmpeg -v error -f image2pipe -i - -filter_complex "${f%;}" -map "$prev" -q:v 3 -frames:v 1 -f image2pipe -c:v mjpeg - < "$img" > "$new" \
  && [ -s "$new" ] && cat "$new" > "$img"
