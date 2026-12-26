"""voice_split.py: the sound without voices under each swear mute (runs in the stems:cpu container).

usage: python voice_split.py job.json      (tools/jobrun/voice.py writes the job and starts it)
       python voice_split.py --file in.wav OUT_PREFIX    whole sound -> _voice.wav, _novoice.wav

Job: {movie, ranges: [[a, b]] (movie time, merged), fade, cache, out}.

The voice model (MelBand Roformer by KimberleyJSN, MIT) works on 8 s pieces. Pieces lie on a
fixed 4 s grid: piece k covers 4k-2 .. 4k+6 s and is used for 4k .. 4k+4 s only, so every
used second has at least 2 s of sound around it. Only pieces under a range are split. Each
is kept in `cache` as piece-<k>.flac (sound minus voice, stereo 44.1 kHz), so moving or adding a
mute later splits only what is new.

Out: one FLAC from movie time 0 to just past the last range: silent, except under each range,
where it is the voice-free sound with fades that mirror steps_draft.mute_filter's (this rises
exactly as the movie's own sound falls). Samples are stored at SCALE (12 dB down, room for a
5.1 downmix above full scale); the renderers raise it again (draft.bed_graph).
"""
import json
import math
import os
import subprocess
import sys
import time

SR = 44100
CHUNK = 352800            # samples the model takes: 8 s
GRID = 4                  # s used of each piece
LEAD = 2                  # s of sound before the used part
XF = 0.05                 # s two neighbouring pieces overlap and cross-fade
SCALE = 0.25
MODEL_DIR = os.environ.get("VOICE_DIR", "/voice")


# ---- pure ----

def pieces(ranges, fade, xf=XF):
    """Grid numbers of the pieces the ranges (and their fades) need."""
    out = set()
    for a, b in ranges:
        lo, hi = max(0.0, a - fade - xf), b + fade + xf
        out.update(range(int(lo // GRID), int(hi // GRID) + 1))
    return sorted(out)


def bed_gain(t, ranges, fade):
    """How much of the voice-free sound plays at time t: 1 minus mute_filter's volume."""
    g = 0.0
    for a, b in ranges:
        g = max(g, 1.0 - min(1.0, max(0.0, (a - t) / fade, (t - b) / fade)))
    return g


# ---- sound ----

def read_sound(movie, start, n):
    """n stereo samples of the first sound track from movie time `start` (float32, may exceed 1).
    The time before 0, and before a late sound track, is silence."""
    import numpy as np
    skip = int(round(max(0.0, -start) * SR))
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", "%.6f" % max(0.0, start), "-i", movie,
           "-map", "0:a:0", "-t", "%.6f" % ((n - skip) / SR), "-af",
           "aformat=sample_fmts=fltp:channel_layouts=stereo,"
           "aresample=%d:async=1:min_hard_comp=0.01:first_pts=0" % SR, "-f", "f32le", "-"]
    r = subprocess.run(cmd, stdout=subprocess.PIPE)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg could not read the sound at %.1f s" % start)
    x = np.frombuffer(r.stdout, np.float32).reshape(-1, 2)[:n - skip]
    out = np.zeros((n, 2), np.float32)
    out[skip:skip + len(x)] = x
    return out


def load_model():
    import types
    import torch
    import yaml
    sys.path.insert(0, MODEL_DIR + "/code")
    sys.path.append(MODEL_DIR + "/libs")
    for n in ("models", "models.bs_roformer"):   # skip the packages' own __init__ (other models)
        m = types.ModuleType(n)
        m.__path__ = [MODEL_DIR + "/code/" + n.replace(".", "/")]
        sys.modules[n] = m
    from models.bs_roformer.mel_band_roformer import MelBandRoformer
    torch.set_num_threads(int(os.environ.get("VOICE_THREADS", "6")))
    with open(MODEL_DIR + "/kj.yaml") as f:
        cfg = yaml.safe_load(f.read().replace("!!python/tuple", ""))["model"]
    cfg["multi_stft_resolutions_window_sizes"] = tuple(cfg["multi_stft_resolutions_window_sizes"])
    net = MelBandRoformer(**cfg)
    sd = torch.load(MODEL_DIR + "/mel_kj.ckpt", map_location="cpu", weights_only=True)
    net.load_state_dict(sd.get("state_dict", sd), strict=True)
    return net.eval()


def voice_of(net, x):
    """The voices in one CHUNK of stereo sound."""
    import torch
    with torch.inference_mode():
        y = net(torch.tensor(x.T)[None])
    y = y.reshape(-1, 2, y.shape[-1])[0].numpy().T
    out = x * 0
    out[:len(y)] = y[:len(x)]
    return out


def write_flac(path, x):
    import soundfile as sf
    tmp = path + ".tmp"
    sf.write(tmp, x * SCALE, SR, subtype="PCM_24", format="FLAC")
    os.replace(tmp, path)


def split_piece(net, movie, k):
    """Voice-free sound for 4k - XF .. 4k + 4 + XF."""
    x = read_sound(movie, k * GRID - LEAD, CHUNK)
    rest = x - voice_of(net, x)
    a = int(round((LEAD - XF) * SR))
    return rest[a:a + int(round((GRID + 2 * XF) * SR))]


def build_bed(get, ranges, fade, out):
    """Write the bed; get(k) gives piece k's samples (SCALE already undone)."""
    import numpy as np
    import soundfile as sf
    end = int(math.ceil((ranges[-1][1] + fade + 0.1) * SR))
    ks = set(pieces(ranges, fade))
    xf, g = int(round(XF * SR)), GRID * SR
    tmp = out + ".tmp"
    with sf.SoundFile(tmp, "w", SR, 2, subtype="PCM_24", format="FLAC") as f:
        for k in range(0, (end - 1) // g + 1):
            n = min(g, end - k * g)
            y = np.zeros((n, 2), np.float32)
            if k in ks:
                p = get(k)
                y[:] = p[xf:xf + n]
                r = (np.arange(xf, dtype=np.float32) / (2 * xf))[:, None]
                if k + 1 in ks and n == g:          # fade to the next piece around the seam
                    q = get(k + 1)
                    y[g - xf:] = y[g - xf:] * (1 - r) + q[:xf] * r
                if k - 1 in ks:
                    m = min(xf, n)
                    q = get(k - 1)[xf + g:xf + g + m]
                    y[:m] = q * (0.5 - r[:m]) + y[:m] * (0.5 + r[:m])
                t = (k * g + np.arange(n)) / SR
                w = np.zeros(n)
                for a, b in ranges:
                    if b + fade > k * GRID and a - fade < (k + 1) * GRID:
                        w = np.maximum(w, 1 - np.clip(np.maximum((a - t) / fade, (t - b) / fade), 0, 1))
                y *= w[:, None].astype(np.float32)
            f.write(y * SCALE)
    os.replace(tmp, out)


def run_job(job):
    import soundfile as sf
    cache, ranges, fade = job["cache"], job["ranges"], job["fade"]
    path = lambda k: os.path.join(cache, "piece-%05d.flac" % k)  # noqa: E731
    ks = pieces(ranges, fade)
    todo = [k for k in ks if not os.path.isfile(path(k))]
    print("%d pieces, %d to split" % (len(ks), len(todo)), flush=True)
    net = load_model() if todo else None
    t0 = time.time()
    for i, k in enumerate(todo, 1):
        write_flac(path(k), split_piece(net, job["movie"], k))
        print("piece %d of %d (%.0f s)" % (i, len(todo), time.time() - t0), flush=True)
    build_bed(lambda k: sf.read(path(k), dtype="float32")[0] / SCALE, ranges, fade, job["out"])
    print("bed done", flush=True)


def run_file(src, prefix):
    """The whole sound of a file as <prefix>_voice.wav and <prefix>_novoice.wav."""
    import numpy as np
    import soundfile as sf
    net, k = load_model(), 0
    n = int(round(float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
        capture_output=True, text=True, check=True).stdout) * SR))
    with sf.SoundFile(prefix + "_voice.wav", "w", SR, 2, subtype="FLOAT") as v, \
            sf.SoundFile(prefix + "_novoice.wav", "w", SR, 2, subtype="FLOAT") as r:
        g, xf, tail, at = GRID * SR, int(round(XF * SR)), None, 0
        ramp = (np.arange(2 * xf, dtype=np.float32) / (2 * xf))[:, None]
        while at < n:
            x = read_sound(src, k * GRID - LEAD, CHUNK)
            y = voice_of(net, x)
            a = LEAD * SR - (xf if k else 0)      # piece k starts XF early, over the last tail
            if tail is not None:
                y[a:a + 2 * xf] = tail * (1 - ramp) + y[a:a + 2 * xf] * ramp
            b = LEAD * SR + g - xf
            tail = y[b:b + 2 * xf].copy()
            b = min(b, a + n - at)
            v.write(y[a:b])
            r.write((x - y)[a:b])
            at += b - a
            k += 1
            print("%d of %d s" % (min(k * GRID, n // SR), n // SR), flush=True)


def main(argv):
    import warnings
    warnings.filterwarnings("ignore", category=FutureWarning)   # torch's, once per piece: log noise
    if len(argv) == 4 and argv[1] == "--file":
        run_file(argv[2], argv[3])
    else:
        with open(argv[1]) as f:
            run_job(json.load(f))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
