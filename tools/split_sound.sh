#!/bin/bash
# split_sound.sh IN OUT_DIR: one sound or video file -> voice.wav, music.wav, effects.wav.
# The voice model takes the voices out first, then CDX23 splits what is left (Ed, 2026-12-25:
# CDX23 alone puts shouting into the music or effects). About 5 + 3 minutes per minute of sound:
# use short stretches. Heavy: refuses to start next to another heavy job.
set -euo pipefail
[ $# = 2 ] && [ -f "$1" ] || { echo "usage: split_sound.sh IN OUT_DIR" >&2; exit 2; }
IN=$(realpath "$1"); mkdir -p "$2"; OUT=$(realpath "$2"); HERE=$(dirname "$(realpath "$0")")
STEMS=${STEMS_DIR:-$(cd "$HERE" && python3 -c 'import editorconf; print(editorconf.CONFIG)')/stems}
busy=$(cd "$HERE" && python3 -c 'from jobrun import guard; print(guard.heavy_busy() or "")')
[ -z "$busy" ] || { echo "busy: $busy" >&2; exit 3; }
run() { docker run --rm --name "stems-split-$$" --network none --user "$(id -u):$(id -g)" \
  --memory 6g --memory-swap 6g --cpus 6 --cpu-shares 256 -e HOME=/tmp -e NUMBA_CACHE_DIR=/tmp \
  -v "$OUT:/out" "$@"; }
trap 'docker rm -f "stems-split-$$" >/dev/null 2>&1 || true' INT TERM
run -v "$IN:/in/$(basename "$IN"):ro" -v "$STEMS/voice:/voice:ro" -v "$HERE/voice_split.py:/voice_split.py:ro" \
  --entrypoint python stems:cpu /voice_split.py --file "/in/$(basename "$IN")" /out/tmp
mkdir -p "$OUT/tmp_a"
run -v "$STEMS/cdx23:/app:ro" -w /app stems:cpu inference.py --input_audio /out/tmp_novoice.wav --output_folder /out/tmp_a
mv "$OUT/tmp_voice.wav" "$OUT/voice.wav"
mv "$OUT/tmp_a/tmp_novoice_music.wav" "$OUT/music.wav"
mv "$OUT/tmp_a/tmp_novoice_effect.wav" "$OUT/effects.wav"
rm -f "$OUT/tmp_novoice.wav" "$OUT"/tmp_a/tmp_novoice_*.wav; rmdir "$OUT/tmp_a"
ls -l "$OUT"
