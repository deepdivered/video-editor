"""render_final.py: full-quality final render from a plan, cuts removed (runs in the video-editor container).

usage: python3 render_final.py plan.json

The plan is draft.py's plan (tools/jobrun/steps_draft.build_plan: movie, title, out_dir,
tag, result, hash, width, height, src_width, fps, t0, af, blurs, pans, area) plus
cuts [[a, b]] (movie time, merged and sorted exactly as jobrun/approval.merged_cuts
does) and full: true (source size, so the blur look scale k is 1). Frame k shows movie
time t0 + k / fps, as in draft.py; the same t0 offset maps marks to frames.

Cut frames and cut sound are dropped, not dimmed:
- no blurs and no pans: one ffmpeg run, `select`/`aselect` with the keep expression
  (setpts=N/FRAME_RATE/TB, asetpts=N/SR/TB), the mute filter `af` applied before aselect;
- otherwise draft.py's frame loop at source size: frames inside a cut are not written,
  the encoder takes the audio through `af` plus the same `aselect`.
Either way the video starts at video_offset() (the late start t0, less the cuts before
it), so sound and picture stay in step.

Encode (skill render-and-check-joins): libx264 -preset medium -crf 18 -profile:v high
-level 4.1 -pix_fmt yuv420p, aac 192k stereo 48 kHz, +faststart, MP4, no subtitles.

Output: <out_dir>/<Title> - Clean.mp4, then "Clean 2", "Clean 3" ...: never an
existing name. The number is picked after encoding through draft.py's publish (a
pending record, an O_EXCL reservation, an atomic replace), so an interrupted render
never takes a number and finish_pending completes a stopped publish first. The result
{name, n, path, hash} goes to plan["result"]. Prints "frame N (T s)" every 5000
frames in the frame loop; exits non-zero on any ffmpeg failure.
"""
import json
import os
import re
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import draft  # noqa: E402


# ---- naming (pure) ----

def render_name(title, n):
    base = draft.safe_title(title)
    return "%s - Clean.mp4" % base if n <= 1 else "%s - Clean %d.mp4" % (base, n)


def next_render_number(names, title):
    """1 + the highest N among '<title> - Clean.mp4' (N = 1) and '<title> - Clean N.mp4'."""
    rx = re.compile(r"^%s - Clean(?: (\d+))?\.mp4$" % re.escape(draft.safe_title(title)))
    ns = [int(m.group(1) or 1) for m in map(rx.match, names) if m]
    return max(ns) + 1 if ns else 1


RENDER_NAMING = draft.Naming(render_name, next_render_number)


def finish_pending(result, title):
    return draft.finish_pending(result, title, RENDER_NAMING)


# ---- cuts (pure) ----

def _num(x):
    return ("%.6f" % x).rstrip("0").rstrip(".") if x != int(x) else str(int(x))


def keep_expr(cuts):
    """ffmpeg expression true for what stays: not(between(t,a,b)+...); "" with no cuts."""
    if not cuts:
        return ""
    return "not(%s)" % "+".join("between(t,%s,%s)" % (_num(a), _num(b)) for a, b in cuts)


def in_cut(t, cuts):
    """between(t,a,b) semantics: both ends belong to the cut."""
    return any(a <= t <= b for a, b in cuts)


def video_offset(t0, rate, cuts):
    """Output time of the first kept video frame: its movie time minus the cuts before it
    (the audio starts at movie time 0, less the same cuts)."""
    t, fi = float(t0), 0
    for a, b in cuts:
        if a <= t <= b:
            fi = int((b - t0) * rate) + 1  # first frame past this cut's end
            t = t0 + fi / rate
            while in_cut(t, [[a, b]]):
                fi += 1
                t = t0 + fi / rate
    removed = sum(b - a for a, b in cuts if b < t)
    return max(0.0, t - removed)


def needs_frames(plan):
    return bool(plan.get("blurs") or plan.get("pans"))


# ---- ffmpeg command lines (pure) ----

def encode_args(tmp, fps):
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
            "-level", "4.1", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
            "-movflags", "+faststart", "-f", "mp4", tmp]


def audio_filter(plan):
    """The mute filter first, then the cut selection (asetpts closes the gaps)."""
    parts = [plan["af"]] if plan.get("af") else []
    keep = keep_expr(plan.get("cuts") or [])
    if keep:
        parts.append("aselect='%s',asetpts=N/SR/TB" % keep)
    return ",".join(parts)


def plain_cmd(plan, tmp):
    fps = plan["fps"]
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", plan["movie"],
           "-map", "0:v:0", "-map", "0:a:0?", "-sn"]
    cuts = plan.get("cuts") or []
    keep = keep_expr(cuts)
    if keep:
        off = video_offset(plan.get("t0") or 0.0, draft.frame_rate(fps), cuts)
        pts = "setpts=N/FRAME_RATE/TB" + ("+%.6f/TB" % off if off > 0 else "")
        cmd += ["-vf", "select='%s',%s" % (keep, pts)]
    af = audio_filter(plan)
    if af:
        cmd += ["-af", af]
    return cmd + encode_args(tmp, fps)


def loop_cmds(plan, tmp):
    """(decoder argv, encoder argv) of the frame loop, at the plan's width x height."""
    W, H, fps = plan["width"], plan["height"], plan["fps"]
    dec = ["ffmpeg", "-nostdin", "-v", "error", "-i", plan["movie"], "-map", "0:v:0",
           "-vf", "scale=%d:%d,fps=%s" % (W, H, fps), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    enc = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", "%dx%d" % (W, H), "-r", str(fps)]
    off = video_offset(plan.get("t0") or 0.0, draft.frame_rate(fps), plan.get("cuts") or [])
    if off > 0:
        enc += ["-itsoffset", "%.6f" % off]
    enc += ["-i", "-", "-i", plan["movie"], "-map", "0:v", "-map", "1:a:0?", "-sn"]
    af = audio_filter(plan)
    if af:
        enc += ["-af", af]
    return dec, enc + encode_args(tmp, fps)


# ---- rendering ----

def render_plain(plan, tmp):
    rc = subprocess.run(plain_cmd(plan, tmp)).returncode
    if rc != 0:
        raise RuntimeError("ffmpeg failed (exit %s)" % rc)


def render_frames(plan, tmp):
    cv2, np = draft._cv()
    W, H, fps = plan["width"], plan["height"], plan["fps"]
    rate, t0 = draft.frame_rate(fps), float(plan.get("t0") or 0)
    look, k = draft.load_look(), W / float(plan.get("src_width") or W)
    blurs = {int(i): v for i, v in plan["blurs"].items()}
    pans = {int(i): v for i, v in plan["pans"].items()}
    cuts, area = plan.get("cuts") or [], plan["area"]
    dec_cmd, enc_cmd = loop_cmds(plan, tmp)
    dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE)
    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE)
    size, fi, written = W * H * 3, 0, 0
    try:
        while True:
            raw = draft._read_exact(dec.stdout, size)
            if raw is None:
                break
            t = t0 + fi / rate
            if not in_cut(t, cuts):
                if fi in blurs or fi in pans:
                    f = np.frombuffer(raw, np.uint8).reshape(H, W, 3).copy()
                    if fi in blurs:
                        f = draft.apply_blurs(cv2, np, f, blurs[fi], look, k)
                    if fi in pans:
                        f = draft.apply_pan(cv2, f, pans[fi], area)
                    raw = f.tobytes()
                enc.stdin.write(raw)
                written += 1
            fi += 1
            if fi % 5000 == 0:
                print("frame %d (%.0f s)" % (fi, t), flush=True)
        enc.stdin.close()
        rc_enc, rc_dec = enc.wait(), dec.wait()
    except BaseException:
        for p in (dec, enc):
            p.kill()
        raise
    if rc_dec != 0 or rc_enc != 0 or written == 0:
        raise RuntimeError("ffmpeg failed (decode %s, encode %s, %d frames)" % (rc_dec, rc_enc, written))
    print("frames", written, "of", fi, flush=True)


def render(plan, tmp):
    (render_frames if needs_frames(plan) else render_plain)(plan, tmp)


def _on_term(signum, frame):
    raise SystemExit(128 + signum)


def main(argv):
    signal.signal(signal.SIGTERM, _on_term)
    with open(argv[1]) as f:
        plan = json.load(f)
    out_dir, result = plan["out_dir"], plan["result"]
    os.makedirs(out_dir, exist_ok=True)
    done = finish_pending(result, plan["title"])
    if done and done["hash"] == plan["hash"]:
        print("render (finished publishing)", json.dumps(done), flush=True)
        return 0
    # an older pending render is now published under its own N; render this plan anew
    tmp = os.path.join(out_dir, ".render-%s.tmp.mp4" % re.sub(r"[^A-Za-z0-9_.-]", "_", plan["tag"]))
    try:
        if os.path.exists(tmp):
            os.unlink(tmp)  # left by an interrupted render of this same run
        render(plan, tmp)
        res = draft.publish(tmp, out_dir, plan["title"], result, plan["hash"], RENDER_NAMING)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print("render", json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
