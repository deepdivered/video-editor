"""Loudness inside ranges of a draft, for the job runner's verify_mutes step.

Runs in the video-editor container.
Usage: python3 verify_draft.py <draft> <ranges.json> <out.json>

ranges.json is [[start, end], ...] in seconds (one per mute mark, in order).
Each range's audio (first audio stream, mono, 16 kHz) is decoded on its own
with ffmpeg and its RMS taken. out.json gets [{t0, t1, db}] in the same
order, written atomically; db is dBFS, or null when the range is digitally
silent or too short to measure. A draft with no audio stream is not an
error: every range gets db null and no_audio true (the job adds a need).
"""
import json
import math
import os
import subprocess
import sys

SR = 16000
MIN_LEN = 0.01  # s


def rms_db(movie, a, b):
    import numpy as np
    if b - a < MIN_LEN:
        return None
    argv = ["ffmpeg", "-v", "error", "-nostdin"]
    if a > 0:
        argv += ["-ss", "%.3f" % a]
    argv += ["-i", movie, "-t", "%.3f" % (b - a), "-map", "0:a:0", "-vn", "-ac", "1",
             "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(argv, capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32)
    if not len(x):
        return None
    rms = float(np.sqrt(np.mean(np.square(x.astype(np.float64)))))
    return round(20 * math.log10(rms), 1) if rms > 0 else None


def has_audio(movie):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                        "stream=index", "-of", "csv=p=0", movie],
                       capture_output=True, text=True, check=True)
    return bool(r.stdout.strip())


def main():
    movie, ranges_file, out = sys.argv[1:4]
    with open(ranges_file) as f:
        ranges = json.load(f)
    sound = has_audio(movie)
    res = []
    for a, b in ranges:
        if sound:
            res.append({"t0": a, "t1": b, "db": rms_db(movie, float(a), float(b))})
        else:
            res.append({"t0": a, "t1": b, "db": None, "no_audio": True})
    tmp = out + ".tmp"
    with open(tmp, "w") as f:
        json.dump(res, f)
    os.replace(tmp, out)
    print("done %d ranges" % len(res), flush=True)


if __name__ == "__main__":
    main()
