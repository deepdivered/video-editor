"""Word times for the job runner's words step (runs in the video-editor container).

Usage: python3 word_times.py <movie> <windows.json> <out.json>

windows.json is [[start, end], ...] in seconds; end null means to the end of
the film ([[0, null]] = whole film, used when there is no subtitle). Each
window's audio is decoded with ffmpeg (mono 16 kHz) and transcribed with
faster-whisper (model small, CPU int8, /models, English,
word_timestamps=True; VAD only for whole-film windows). Writes
[{w, t0, t1, p}] (word text, start, end in film seconds, probability),
sorted by t0, atomically at the end, so a present out.json is complete.
"""
import json
import os
import subprocess
import sys

import numpy as np
from faster_whisper import WhisperModel

SR = 16000


def audio(movie, start, end):
    argv = ["ffmpeg", "-v", "error", "-nostdin"]
    if start > 0:
        argv += ["-ss", "%.3f" % start]
    argv += ["-i", movie]
    if end is not None:
        argv += ["-t", "%.3f" % max(0.0, end - start)]
    argv += ["-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(argv, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def main():
    movie, windows_file, out = sys.argv[1:4]
    with open(windows_file) as f:
        windows = json.load(f)
    model = WhisperModel("small", device="cpu", compute_type="int8", download_root="/models")
    words = []
    for n, (start, end) in enumerate(windows, 1):
        start = max(0.0, float(start))
        end = None if end is None else float(end)
        a = audio(movie, start, end)
        if not len(a):
            continue
        segs, _ = model.transcribe(a, language="en", word_timestamps=True,
                                   vad_filter=end is None, condition_on_previous_text=False)
        for s in segs:
            for w in s.words or []:
                words.append({"w": w.word, "t0": round(start + w.start, 3),
                              "t1": round(start + w.end, 3), "p": round(w.probability, 3)})
        print("window %d/%d done (%d words)" % (n, len(windows), len(words)), flush=True)
    words.sort(key=lambda w: w["t0"])
    tmp = out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(words, f)
    os.replace(tmp, out)
    print("done %d words" % len(words), flush=True)


if __name__ == "__main__":
    main()
