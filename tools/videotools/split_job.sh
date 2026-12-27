#!/bin/bash
# split_job.sh CONTAINER_FILE START LENGTH OUT_DIR SPLIT_SOUND: the background part of the sound_split tool.
# Cuts the stretch (ffmpeg in the video-editor container, to stdout) and runs split_sound.sh on it. .state = running | done | failed.
set -uo pipefail
IN=$1 START=$2 LEN=$3 OUT=$4 SPLIT=$5
say() { echo "$1" > "$OUT/.state"; }
say running
docker exec video-editor nice -n 19 ffmpeg -v error -nostdin -ss "$START" -t "$LEN" -i "$IN" -map 0:a:0 -vn -ac 2 -ar 44100 -f wav pipe:1 > "$OUT/.part.wav" \
  && [ -s "$OUT/.part.wav" ] && mv "$OUT/.part.wav" "$OUT/.in.wav" && bash "$SPLIT" "$OUT/.in.wav" "$OUT" \
  && [ -s "$OUT/voice.wav" ] && [ -s "$OUT/music.wav" ] && [ -s "$OUT/effects.wav" ] && ok=1
rm -f "$OUT/.part.wav" "$OUT/.in.wav"
[ "${ok:-}" = 1 ] && say "done" || say "failed (see .log.txt in that folder)"
