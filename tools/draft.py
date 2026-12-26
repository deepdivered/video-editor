"""draft.py: low-res draft of a movie from a render plan (runs in the video-editor container).

usage: python3 draft.py plan.json

The plan (written by tools/jobrun/steps_draft.py) holds everything already
worked out: movie, title, out_dir, tag, result, width, height, fps, dim, af
(ffmpeg audio filter: silent ranges with 25 ms fades), overlays [{t0, t1,
label}], blurs {frame: [[x, y, w, h, a, shape, style], ...]} (centre and size
as frame fractions), pans {frame: [x, y, w, h]} (crop window, frame fractions)
and area (the picture inside the bars). Frame k is at k / fps.

Per frame: blurs (auto_blur.py's look: default from /work/marks/blur_style.json,
a blur's own style over it, sizes in 1080p pixels scaled to the draft), then
the pan (crop scaled back into the picture area only, so the bars stay), then
the cut overlay (dim black + red label). ffmpeg decodes at width x height and
encodes libx264 -preset veryfast with the source audio through `af`.

publish() and finish_pending() take a naming (name(title, n), next_number(names, title));
render_final.py passes its own, so both scripts share one publish path.

Output: <out_dir>/<Title> - draft N (low-res).mp4 with N one above the highest
existing draft of that title, picked after the render (a reserved name, then
an atomic replace), so an interrupted render never takes a number. The result
{name, n, path, hash} goes to plan["result"]; it is first written with
pending: true (and the temp file) before the name is reserved, and a run that
finds a pending result finishes that publish first (finish_pending), so no
draft N is left unrecorded. Frame k shows movie time t0 + k / fps (plan t0:
the video stream's start), and the encoder offsets the video by t0 to match
the audio. Only cv2/numpy work
needs the container; the naming functions are pure (tested on the host).
"""
import collections
import json
import math
import os
import re
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from blur_rules import clean_style, merge_style  # noqa: E402

STYLE_FILE = "/work/marks/blur_style.json"
LOOK = {"effect": "mb", "cell": 28, "sigma": 15, "darken": 0, "pad": 0.5, "feather": 20,
        "shape": "rect"}
BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


# ---- naming (pure) ----

def safe_title(title):
    t = BAD_CHARS.sub("-", str(title or "")).strip(" .")
    return re.sub(r"\s+", " ", t) or "Draft"


def draft_name(title, n):
    return "%s - draft %d (low-res).mp4" % (safe_title(title), n)


def next_draft_number(names, title):
    """1 + the highest N among '<title> - draft N (low-res).mp4' in names (1 if none)."""
    rx = re.compile(r"^%s - draft (\d+) \(low-res\)\.mp4$" % re.escape(safe_title(title)))
    ns = [int(m.group(1)) for m in map(rx.match, names) if m]
    return max(ns) + 1 if ns else 1


Naming = collections.namedtuple("Naming", "name next_number")
DRAFT_NAMING = Naming(draft_name, next_draft_number)  # publish()'s default; render_final.py has its own


def write_json(path, obj):
    with open(path + ".tmp", "w") as f:
        json.dump(obj, f)
    os.replace(path + ".tmp", path)


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


_PUBLISH_KEYS = ("name", "n", "path", "hash", "pending", "tmp")


def publish(tmp, out_dir, title, result, h, naming=DRAFT_NAMING, extra=None):
    """Move tmp to the next free draft name; returns the result {name, n, path, hash}.

    The name is written to `result` as pending before it is reserved, so a stop at any
    point leaves a record finish_pending() can complete: no draft N goes unrecorded."""
    n = naming.next_number(os.listdir(out_dir), title)
    while True:
        name = naming.name(title, n)
        final = os.path.join(out_dir, name)
        res = dict(extra or {}, name=name, n=n, path=out_dir + "/" + name, hash=h)
        write_json(result, dict(res, pending=True, tmp=tmp))
        try:
            fd = os.open(final, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o664)
        except FileExistsError:
            n += 1
            continue
        os.close(fd)
        os.replace(tmp, final)
        os.chmod(final, 0o664)
        write_json(result, res)
        return res


def finish_pending(result, title, naming=DRAFT_NAMING):
    """Complete a publish that stopped after its pending record; returns the result or None.

    tmp still there -> the render was whole (pending is written after it): move it to
    the recorded name (or the next free one if that name holds another draft).
    tmp gone and the name exists -> it was moved already."""
    p = read_json(result)
    if not (isinstance(p, dict) and p.get("pending")):
        return None
    final, tmp = p["path"], p.get("tmp")
    if tmp and os.path.exists(tmp):
        if os.path.exists(final) and os.path.getsize(final) > 0:
            return publish(tmp, os.path.dirname(final), title, result, p["hash"], naming,
                           {k: v for k, v in p.items() if k not in _PUBLISH_KEYS})
        os.replace(tmp, final)
        os.chmod(final, 0o664)
    elif not (os.path.exists(final) and os.path.getsize(final) > 0):
        os.remove(result)  # never published: nothing to record
        if os.path.exists(final):
            os.remove(final)  # our empty reservation
        return None
    res = {k: v for k, v in p.items() if k not in ("pending", "tmp")}
    write_json(result, res)
    return res


class Cover:
    """Overlay lookup for frames in time order (overlays sorted, not overlapping)."""

    def __init__(self, overlays):
        self.o = sorted(overlays, key=lambda o: o["t0"])
        self.i = 0

    def at(self, t):
        while self.i < len(self.o) and self.o[self.i]["t1"] < t:
            self.i += 1
        if self.i < len(self.o) and self.o[self.i]["t0"] <= t:
            return self.o[self.i]
        return None


def frame_rate(fps):
    num, den = (str(fps).split("/") + ["1"])[:2]
    return float(num) / float(den)


# ---- frame work (container) ----

def _cv():
    sys.path.insert(0, "/work/tools/pylibs_contrib")
    sys.path.insert(1, "/work/tools/pylibs")
    import cv2
    import numpy as np
    return cv2, np


def load_look():
    look = dict(LOOK)
    try:
        with open(STYLE_FILE) as f:
            look.update(clean_style(json.load(f)))
    except (OSError, ValueError):
        pass
    return look


def style_blur(cv2, np, r, look, k, shape=None, rot=None, own=None):
    """auto_blur.py's style_blur with its pixel sizes scaled by k (draft width / source width)."""
    S = merge_style(look, own)
    h, w = r.shape[:2]
    eff = S["effect"]
    o = r
    shape = shape or S["shape"]
    cell, sigma, fe = max(1.0, S["cell"] * k), S["sigma"] * k, int(S.get("feather", 0) * k)
    if eff == "k":
        o = np.zeros_like(r)
    else:
        if eff in ("mb", "m"):
            sm = cv2.resize(r, (max(1, int(w // cell)), max(1, int(h // cell))),
                            interpolation=cv2.INTER_AREA)
            o = cv2.resize(sm, (w, h), interpolation=cv2.INTER_NEAREST)
        if eff in ("mb", "b") and sigma > 0:
            o = cv2.GaussianBlur(o, (0, 0), sigma)
    if S["darken"] > 0:
        o = (o * (1 - S["darken"])).astype(np.uint8)
    m = np.zeros((h, w), np.uint8)
    if rot:
        Wd, Hd, ang, cx, cy = rot
        hw, hh = max(1, Wd / 2 - fe), max(1, Hd / 2 - fe)
        if shape == "oval":
            cv2.ellipse(m, (int(cx), int(cy)), (int(hw), int(hh)), math.degrees(ang), 0, 360, 255, -1)
        else:
            c, s = math.cos(ang), math.sin(ang)
            pts = np.array([[cx + sx * hw * c - sy * hh * s, cy + sx * hw * s + sy * hh * c]
                            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))], np.int32)
            cv2.fillConvexPoly(m, pts, 255)
    elif shape == "oval":
        cv2.ellipse(m, (w // 2, h // 2), (max(1, w // 2 - fe), max(1, h // 2 - fe)), 0, 0, 360, 255, -1)
    else:
        cv2.rectangle(m, (fe, fe), (max(fe + 1, w - fe), max(fe + 1, h - fe)), 255, -1)
    if fe > 0:
        m = cv2.GaussianBlur(m, (0, 0), fe / 2)
    a = (m.astype(np.float32) / 255)[:, :, None]
    return (o * a + r * (1 - a)).astype(np.uint8)


def apply_blurs(cv2, np, f, boxes, look, k):
    """Drawn-shape branch of auto_blur.py (centre/size fractions -> pixels)."""
    H0, W0 = f.shape[:2]
    for qx, qy, qw, qh, ang, shp, own in boxes:
        x, y, w, h = int((qx - qw / 2) * W0), int((qy - qh / 2) * H0), int(qw * W0), int(qh * H0)
        if abs(ang) > 0.004:
            cx, cy = x + w / 2, y + h / 2
            ca, sa = math.cos(ang), math.sin(ang)
            if shp == "oval":
                hx, hy = math.hypot(w / 2 * ca, h / 2 * sa), math.hypot(w / 2 * sa, h / 2 * ca)
            else:
                hx, hy = abs(w / 2 * ca) + abs(h / 2 * sa), abs(w / 2 * sa) + abs(h / 2 * ca)
            x0, y0 = int(max(0, cx - hx)), int(max(0, cy - hy))
            x1, y1 = int(min(W0, cx + hx)), int(min(H0, cy + hy))
            if x1 - x0 >= 4 and y1 - y0 >= 4:
                f[y0:y1, x0:x1] = style_blur(cv2, np, f[y0:y1, x0:x1], look, k, shp,
                                             (w, h, ang, cx - x0, cy - y0), own)
            continue
        x0, y0, x1, y1 = max(0, x), max(0, y), min(W0, x + w), min(H0, y + h)
        if x1 - x0 >= 4 and y1 - y0 >= 4:
            f[y0:y1, x0:x1] = style_blur(cv2, np, f[y0:y1, x0:x1], look, k, shp, None, own)
    return f


def _box(r, W, H):
    x0, y0 = int(round(r["x"] * W)), int(round(r["y"] * H))
    x1, y1 = int(round((r["x"] + r["w"]) * W)), int(round((r["y"] + r["h"]) * H))
    x0, y0 = min(max(0, x0), W - 1), min(max(0, y0), H - 1)
    return x0, y0, max(x0 + 1, min(W, x1)), max(y0 + 1, min(H, y1))


def apply_pan(cv2, f, crop, area):
    """The mark tool's drawPanView: the crop window scaled into the picture area; bars stay."""
    H, W = f.shape[:2]
    sx0, sy0, sx1, sy1 = _box(dict(zip("xywh", crop)), W, H)
    dx0, dy0, dx1, dy1 = _box(area, W, H)
    part = cv2.resize(f[sy0:sy1, sx0:sx1], (dx1 - dx0, dy1 - dy0), interpolation=cv2.INTER_LINEAR)
    out = f.copy()
    out[dy0:dy1, dx0:dx1] = part
    return out


def apply_cut(cv2, np, f, label, dim):
    f = (f.astype(np.float32) * (1 - dim)).astype(np.uint8)
    H, W = f.shape[:2]
    scale = W / 640.0
    (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 1.2 * scale, 2)
    cv2.putText(f, label, ((W - tw) // 2, (H + th) // 2), cv2.FONT_HERSHEY_SIMPLEX,
                1.2 * scale, (0, 0, 255), max(1, int(round(2 * scale))), cv2.LINE_AA)
    return f


def _read_exact(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def bed_graph(plan, movie_i, bed_i, post=""):
    """-filter_complex for a plan with a "bed" (tools/voice_split.py: the sound without voices
    under each swear mute, stored 12 dB down): the muted movie sound plus the bed, then `post`.
    amix ignores timestamps, so the movie's sound is made gapless from 0 first."""
    fmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    return ("[%d:a:0]%s%s,aresample=async=1:min_hard_comp=0.01:first_pts=0,"
            "asetnsamples=n=1024:p=0[m];[%d:a:0]%s,volume=4[b];"
            "[m][b]amix=inputs=2:duration=first:normalize=0%s[a]"
            % (movie_i, plan["af"] + "," if plan.get("af") else "", fmt, bed_i, fmt,
               "," + post if post else ""))


def render(plan, tmp):
    cv2, np = _cv()
    W, H, fps = plan["width"], plan["height"], plan["fps"]
    rate, t0 = frame_rate(fps), float(plan.get("t0") or 0)
    look, k = load_look(), W / float(plan.get("src_width") or 1920)
    blurs = {int(i): v for i, v in plan["blurs"].items()}
    pans = {int(i): v for i, v in plan["pans"].items()}
    cover = Cover(plan["overlays"])
    area = plan["area"]
    dec = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", plan["movie"],
                            "-map", "0:v:0", "-vf", "scale=%d:%d,fps=%s" % (W, H, fps),
                            "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    enc_cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
               "-s", "%dx%d" % (W, H), "-r", str(fps)]
    if t0:
        enc_cmd += ["-itsoffset", "%.6f" % t0]  # frame 0 is the video stream's first frame
    enc_cmd += ["-i", "-", "-i", plan["movie"]]
    if plan.get("bed"):
        enc_cmd += ["-i", plan["bed"], "-filter_complex", bed_graph(plan, 1, 2),
                    "-map", "0:v", "-map", "[a]"]
    else:
        enc_cmd += ["-map", "0:v", "-map", "1:a:0?"]
        if plan.get("af"):
            enc_cmd += ["-af", plan["af"]]
    enc_cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "96k", "-ac", "2", "-movflags", "+faststart",
                "-f", "mp4", tmp]
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
    size, fi = W * H * 3, 0
    try:
        while True:
            raw = _read_exact(dec.stdout, size)
            if raw is None:
                break
            t = t0 + fi / rate
            cut = cover.at(t)
            if fi in blurs or fi in pans or cut:
                f = np.frombuffer(raw, np.uint8).reshape(H, W, 3).copy()
                if fi in blurs:
                    f = apply_blurs(cv2, np, f, blurs[fi], look, k)
                if fi in pans:
                    f = apply_pan(cv2, f, pans[fi], area)
                if cut:
                    f = apply_cut(cv2, np, f, cut["label"], plan.get("dim", 0.85))
                raw = f.tobytes()
            enc.stdin.write(raw)
            fi += 1
            if fi % 5000 == 0:
                print("frame %d (%.0f s)" % (fi, t), flush=True)
        enc.stdin.close()
        rc_enc, rc_dec = enc.wait(), dec.wait()
    except BaseException:
        for p in (dec, enc):
            p.kill()
        raise
    if rc_dec != 0 or rc_enc != 0 or fi == 0:
        raise RuntimeError("ffmpeg failed (decode %s, encode %s, %d frames)" % (rc_dec, rc_enc, fi))
    print("frames", fi, flush=True)


def _on_term(signum, frame):
    raise SystemExit(128 + signum)


def main(argv):
    signal.signal(signal.SIGTERM, _on_term)
    with open(argv[1]) as f:
        plan = json.load(f)
    out_dir = plan["out_dir"]
    os.makedirs(out_dir, exist_ok=True)
    result = plan["result"]
    done = finish_pending(result, plan["title"])
    if done and done["hash"] == plan["hash"]:
        print("draft (finished publishing)", json.dumps(done), flush=True)
        return 0
    # an older pending draft is now published under its own N; render this plan anew
    tmp = os.path.join(out_dir, ".draft-%s.tmp.mp4" % re.sub(r"[^A-Za-z0-9_.-]", "_", plan["tag"]))
    try:
        if os.path.exists(tmp):
            os.unlink(tmp)  # left by an interrupted render of this same run
        render(plan, tmp)
        res = publish(tmp, out_dir, plan["title"], result, plan["hash"])
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print("draft", json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
