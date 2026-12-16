"""Word times for the job runner's words step (runs in the video-editor container).

Usage: python3 word_times.py <movie> <windows.json> <out.json>

windows.json is [[start, end], ...] in seconds; end null means to the end of
the film ([[0, null]] = whole film). Every window is cut into pieces of at
most 10 minutes (CHUNK), so RAM stays bounded: each piece's audio is
decoded on its own with ffmpeg (mono 16 kHz, OVERLAP s longer so a word at
the cut is heard whole) and transcribed with faster-whisper (model small,
CPU int8, /models, English, word_timestamps=True; VAD only for pieces
over a minute). A piece keeps
the words that start inside it (the next piece has the rest). Times are
film seconds.

Resume: each finished piece is saved in <out>.part.json ({movie, pieces:
{"start-end": words}}); a rerun for the same movie skips saved pieces.
At the end [{w, t0, t1, p}] sorted by t0 is written to out.json atomically
(a present out.json is complete) and the part file is removed.
"""
import json
import os
import subprocess
import sys

SR = 16000
CHUNK = 600.0
OVERLAP = 5.0
VAD_OVER = 60.0   # VAD only for pieces longer than this (s); short line windows are heard whole


def duration(movie):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", movie], capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def pieces(windows, film_end):
    """[(start, end)] of at most CHUNK s covering the windows."""
    out = []
    for a, b in windows:
        a = max(0.0, float(a))
        b = film_end if b is None else min(float(b), film_end)
        while a < b:
            out.append((round(a, 3), round(min(b, a + CHUNK), 3)))
            a += CHUNK
    return out


def audio(movie, start, length):
    import numpy as np
    argv = ["ffmpeg", "-v", "error", "-nostdin"]
    if start > 0:
        argv += ["-ss", "%.3f" % start]
    argv += ["-i", movie, "-t", "%.3f" % length, "-map", "0:a:0", "-vn", "-ac", "1",
             "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(argv, capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def main():
    movie, windows_file, out = sys.argv[1:4]
    with open(windows_file) as f:
        windows = json.load(f)
    film_end = duration(movie)
    todo = pieces(windows, film_end)
    part_path = out + ".part.json"
    try:
        with open(part_path) as f:
            part = json.load(f)
        if part.get("movie") != movie or not isinstance(part.get("pieces"), dict):
            raise ValueError
    except (OSError, ValueError):
        part = {"movie": movie, "pieces": {}}
    model = None
    for n, (a, b) in enumerate(todo, 1):
        key = "%.3f-%.3f" % (a, b)
        if key in part["pieces"]:
            continue
        if model is None:
            from faster_whisper import WhisperModel
            model = WhisperModel("small", device="cpu", compute_type="int8",
                                 download_root="/models")
        length = min(b + OVERLAP, film_end) - a
        got = []
        sound = audio(movie, a, length)
        if len(sound):
            segs, _ = model.transcribe(sound, language="en", word_timestamps=True,
                                       vad_filter=b - a > VAD_OVER, condition_on_previous_text=False)
            for s in segs:
                for w in s.words or []:
                    t0 = a + w.start
                    if t0 < b or b >= film_end:
                        got.append({"w": w.word, "t0": round(t0, 3), "t1": round(a + w.end, 3),
                                    "p": round(w.probability, 3)})
        part["pieces"][key] = got
        _save(part_path, part)
        print("piece %d/%d done (%d words)" % (n, len(todo), len(got)), flush=True)
    words = sorted((w for a, b in todo for w in part["pieces"]["%.3f-%.3f" % (a, b)]),
                   key=lambda w: w["t0"])
    _save(out, words)
    try:
        os.unlink(part_path)
    except FileNotFoundError:
        pass
    print("done %d words" % len(words), flush=True)


if __name__ == "__main__":
    main()
