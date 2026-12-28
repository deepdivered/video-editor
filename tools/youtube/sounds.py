"""Sound labels for the hearing-impaired subtitles: [music], [singing], [laughter], [applause], [cheering].

The CLI runs in the video-editor container (python3 sounds.py <movie>): ffmpeg decodes the sound to 16 kHz mono,
Google's YAMNet (Apache 2.0, work/models/yamnet.onnx, no internet) scores it every 0.48 s, and the scores of the few classes
we label are printed as JSON. spans() and free() are pure: they turn the scores into labelled stretches with no words in them, so a
label never sits on top of what somebody says."""
import json
import subprocess
import sys

MODEL = "/work/models/yamnet.onnx"
RATE, HOP, WIN = 16000, 0.48, 0.96
CHUNK = 500                      # score steps per model run (4 min): memory stays small on an hour-long recording
# label -> (YAMNet class numbers, score that starts it, shortest stretch in seconds), most telling first.
# Laughter scores low even when it is plain to hear: 7 of 8 test laughs pass 0.15, an hour of talk peaks at 0.08.
LABELS = (("laughter", (13, 14, 15, 16, 17, 18), 0.15, 0.5),
          ("applause", (58, 62), 0.35, 0.8),
          ("cheering", (61,), 0.35, 0.8),
          ("singing", (24, 25, 26, 27, 29, 30), 0.35, 1.5),
          ("music", (132,), 0.45, 1.5))
JOIN = 1.0                       # the same sound again within this time is one label
WORD_PAD = 0.1                   # room kept around spoken words
WORD_MAX = 1.0                   # Whisper stretches a word over a laugh or music after it: only this much counts as speech


def spans(scores, hop=HOP, win=WIN):
    """scores: {label: [score per step]} -> [{"label","start","end"}] by time; at every step the first label of LABELS
    that is loud enough wins. A step speaks for the middle `hop` seconds of its window."""
    n = max([len(v) for v in scores.values()] or [0])
    out = []
    for i in range(n):
        for name, _, floor, _ in LABELS:
            row = scores.get(name) or []
            if i < len(row) and row[i] >= floor:
                a = i * hop + (win - hop) / 2 if i else 0.0
                b = i * hop + (win + hop) / 2
                last = next((s for s in reversed(out) if s["label"] == name), None)
                if last and out[-1] is last and a - last["end"] <= JOIN:
                    last["end"] = b
                else:
                    out.append({"label": name, "start": a, "end": b})
                break
    return [dict(s, start=round(s["start"], 3), end=round(s["end"], 3)) for s in out]


def free(found, words, dur):
    """The parts of the labelled stretches where nobody speaks, long enough for their label."""
    least = {name: m for name, _, _, m in LABELS}
    holes, at = [], 0.0
    for w in words:
        holes.append((at, w["t0"] - WORD_PAD))
        at = max(at, min(w["t1"], w["t0"] + WORD_MAX) + WORD_PAD)
    holes.append((at, dur))
    out = []
    for s in found or []:
        for a, b in holes:
            a, b = max(a, s["start"]), min(b, s["end"], dur)
            if b - a >= least.get(s["label"], 1.0):
                out.append({"label": s["label"], "start": round(a, 3), "end": round(b, 3)})
    return sorted(out, key=lambda s: (s["start"], s["end"]))


def score(movie):
    """-> {label: [score per HOP step]}"""
    import numpy as np
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    model = ort.InferenceSession(MODEL, opts, providers=["CPUExecutionProvider"])
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", movie, "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
                          "-f", "s16le", "-"], stdout=subprocess.PIPE)
    hop, win = int(HOP * RATE), int(WIN * RATE)
    out = {name: [] for name, _, _, _ in LABELS}
    buf = np.zeros(0, dtype=np.float32)

    def run(x, steps):
        got = model.run(None, {model.get_inputs()[0].name: x})[0][:steps]
        for name, classes, _, _ in LABELS:
            out[name] += [round(float(v), 3) for v in got[:, list(classes)].max(axis=1)]
    need = (CHUNK - 1) * hop + win
    while True:
        raw = p.stdout.read(2 * need)
        if raw:
            raw = raw[:len(raw) // 2 * 2]
            buf = np.concatenate([buf, np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0])
        while len(buf) >= need:
            run(buf[:need], CHUNK)
            buf = buf[CHUNK * hop:]
        if not raw:
            break
    if len(buf) > hop:
        run(buf, 10 ** 9)
    if p.wait() != 0:
        raise SystemExit("ffmpeg could not read the sound")
    return out


def main(argv):
    json.dump({"scores": score(argv[0])}, sys.stdout)


if __name__ == "__main__":
    main(sys.argv[1:])
