"""render_final.py: full-quality final render from a plan, cuts removed (runs in the video-editor container).

usage: python3 render_final.py plan.json

The plan is draft.py's plan (tools/jobrun/steps_draft.build_plan: movie, title, out_dir,
tag, result, hash, width, height, src_width, fps, t0, af, blurs, pans, area) plus
cuts [[a, b]] (movie time, merged, sorted and snapped to the frame grid by jobrun/approval.merged_cuts(marks, fps, t0)
does the same) and full: true (source size, so the blur look scale k is 1). Frame k shows movie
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
import math
import os
import re
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import draft  # noqa: E402
from jobrun import approval  # noqa: E402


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
    return ("%.9f" % x).rstrip("0").rstrip(".") or "0"


CHUNK = 40  # ffmpeg's expression parser fails somewhere between 80 and 100 terms


def keep_expr(cuts, pad=0.0):
    """ffmpeg expression true for what stays: not(gte(t,a)*lt(t,b)+...); "" with no cuts.
    A cut is [a, b): a belongs to the cut, b is kept (approval.out_time's rule). pad moves
    both edges earlier (video uses half a frame so a frame on the grid never sits on an
    edge)."""
    if not cuts:
        return ""
    return "not(%s)" % "+".join("gte(t,%s)*lt(t,%s)" % (_num(a - pad), _num(b - pad))
                                for a, b in cuts)


def pts_expr(cuts, pad=0.0):
    """setpts/asetpts expression: source time minus the cut time before it. Timestamps are
    mapped, not counted, so partial audio frames and late starts cannot drift."""
    return "PTS-(%s)/TB" % "+".join("gte(T,%s)*%s" % (_num(b - pad), _num(b - a))
                                    for a, b in cuts)


def _chunks(cuts):
    return [cuts[i:i + CHUNK] for i in range(0, len(cuts), CHUNK)]


def keep_exprs(cuts, pad=0.0):
    """keep_expr per group of at most CHUNK cuts: chained select/aselect filters."""
    return [keep_expr(c, pad) for c in _chunks(cuts)]


def pts_exprs(cuts, pad=0.0):
    """pts_expr per group, latest group first: a later shift never moves an earlier threshold."""
    return [pts_expr(c, pad) for c in reversed(_chunks(cuts))]


def plan_cuts(plan):
    return approval.snap_cuts(plan.get("cuts") or [], plan["fps"], float(plan.get("t0") or 0))


def _filters(name, exprs):
    return ",".join("%s='%s'" % (name, e) for e in exprs)


def in_cut(t, cuts):
    return any(a <= t < b for a, b in cuts)


def video_offset(t0, rate, cuts):
    """Output time of the first kept video frame: its movie time minus the cuts before it."""
    t, fi = float(t0), 0
    for a, b in cuts:
        if a <= t < b:
            fi = int(math.ceil((b - t0) * rate - 1e-9))
            t = t0 + fi / rate
    removed = sum(b - a for a, b in cuts if b <= t)
    return max(0.0, t - removed)


def needs_frames(plan):
    return bool(plan.get("blurs") or plan.get("pans"))


def check_full(plan):
    """A full-quality plan renders at the source's own size: refuse anything else."""
    if not plan.get("full"):
        return
    sw, sh = plan.get("src_width"), plan.get("src_height")
    if not (sw and sh):
        raise ValueError("full plan needs src_width and src_height")
    if (plan["width"], plan["height"]) != (sw, sh):
        raise ValueError("full plan is %dx%d, the source is %dx%d"
                         % (plan["width"], plan["height"], sw, sh))


# ---- colour ----

def matrix_of(plan):
    """The source's colour matrix: plan["matrix"] (bt709 or bt601), else by size (HD = bt709)."""
    m = plan.get("matrix")
    if m in ("bt709", "bt601"):
        return m
    return "bt709" if (plan.get("width") or 0) >= 1280 or (plan.get("height") or 0) > 576 else "bt601"


def color_tags(plan):
    c = "bt709" if matrix_of(plan) == "bt709" else "smpte170m"
    return ["-colorspace", c, "-color_primaries", c, "-color_trc", c]


# ---- ffmpeg command lines (pure) ----

def encode_args(tmp, fps, plan):
    return ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-profile:v", "high",
            "-level", "4.1", "-pix_fmt", "yuv420p", "-r", str(fps)] + color_tags(plan) + [
            "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-ar", "48000",
            "-movflags", "+faststart", "-f", "mp4", tmp]


def cut_filter(plan):
    """The cut selection with mapped timestamps; aresample fills the gaps a partial frame
    leaves and starts the sound at 0 (a late start stays as silence)."""
    cuts = plan_cuts(plan)
    if not cuts:
        return ""
    return ",".join([_filters("aselect", keep_exprs(cuts)), _filters("asetpts", pts_exprs(cuts)),
                     "aresample=async=1:min_hard_comp=0.01:first_pts=0"])


def audio_filter(plan):
    """The mute filter first, then the cuts."""
    return ",".join(x for x in (plan.get("af"), cut_filter(plan)) if x)


def audio_args(plan, movie_i, bed_i):
    """(extra input args, map and filter args) of the sound. With a bed (the sound without
    voices under each swear mute) it is mixed in after the mutes and before the cuts."""
    if plan.get("bed"):
        return (["-i", plan["bed"]],
                ["-filter_complex", draft.bed_graph(plan, movie_i, bed_i, cut_filter(plan)),
                 "-map", "[a]"])
    af = audio_filter(plan)
    return [], ["-map", "%d:a:0?" % movie_i] + (["-af", af] if af else [])


def plain_cmd(plan, tmp):
    fps = plan["fps"]
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-nostats", "-progress", "pipe:1", "-y",
           "-i", plan["movie"]]
    more, sound = audio_args(plan, 0, 1)
    cmd += more + ["-map", "0:v:0"] + sound + ["-sn", "-map_chapters", "-1"]
    cuts = plan_cuts(plan)
    if cuts:
        pad = 0.5 / draft.frame_rate(fps)
        cmd += ["-vf", _filters("select", keep_exprs(cuts, pad)) + ","
                + _filters("setpts", pts_exprs(cuts, pad))]
    return cmd + encode_args(tmp, fps, plan)


def loop_cmds(plan, tmp):
    """(decoder argv, encoder argv) of the frame loop, at the plan's width x height. Colour
    is converted with the source's matrix both ways and the output is tagged."""
    W, H, fps = plan["width"], plan["height"], plan["fps"]
    m = matrix_of(plan)
    dec = ["ffmpeg", "-nostdin", "-v", "error", "-i", plan["movie"], "-map", "0:v:0",
           "-vf", "scale=%d:%d:in_color_matrix=%s:out_color_matrix=%s,fps=%s" % (W, H, m, m, fps),
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    enc = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", "%dx%d" % (W, H), "-r", str(fps)]
    off = video_offset(plan.get("t0") or 0.0, draft.frame_rate(fps), plan_cuts(plan))
    if off > 0:
        enc += ["-itsoffset", "%.6f" % off]
    more, sound = audio_args(plan, 1, 2)
    enc += ["-i", "-", "-i", plan["movie"]] + more + ["-map", "0:v"] + sound + [
            "-sn", "-map_chapters", "-1",
            "-vf", "scale=out_color_matrix=%s:out_range=tv,format=yuv420p" % m]
    return dec, enc + encode_args(tmp, fps, plan)


def probe_length(path):
    """Duration in seconds of a media file (ffprobe)."""
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    try:
        return round(float(r.stdout.strip()), 3)
    except ValueError:
        raise RuntimeError("ffprobe gave no duration for %s" % path)


# ---- rendering ----

def render_plain(plan, tmp):
    proc = subprocess.Popen(plain_cmd(plan, tmp), stdout=subprocess.PIPE, text=True)
    frame, secs, last = 0, 0.0, 0
    try:
        for line in proc.stdout:
            k, _, v = line.strip().partition("=")
            try:
                if k == "frame":
                    frame = int(v)
                elif k == "out_time_us":
                    secs = int(v) / 1e6
            except ValueError:
                continue
            if k == "progress" and frame // 5000 > last:
                last = frame // 5000
                print("frame %d (%.0f s)" % (frame, secs), flush=True)
        rc = proc.wait()
    except BaseException:
        proc.kill()
        proc.wait()
        raise
    if rc != 0:
        raise RuntimeError("ffmpeg failed (exit %s)" % rc)


def render_frames(plan, tmp):
    cv2, np = draft._cv()
    W, H, fps = plan["width"], plan["height"], plan["fps"]
    rate, t0 = draft.frame_rate(fps), float(plan.get("t0") or 0)
    look, k = draft.load_look(), W / float(plan.get("src_width") or W)
    blurs = {int(i): v for i, v in plan["blurs"].items()}
    pans = {int(i): v for i, v in plan["pans"].items()}
    cuts, area = plan_cuts(plan), plan["area"]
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
    check_full(plan)
    # an older pending render is now published under its own N; render this plan anew
    tmp = os.path.join(out_dir, ".render-%s.tmp.mp4" % re.sub(r"[^A-Za-z0-9_.-]", "_", plan["tag"]))
    try:
        if os.path.exists(tmp):
            os.unlink(tmp)  # left by an interrupted render of this same run
        render(plan, tmp)
        try:
            length = probe_length(tmp)
        except RuntimeError:
            length = None  # the file is whole; publish it, the check step measures it again
        res = draft.publish(tmp, out_dir, plan["title"], result, plan["hash"], RENDER_NAMING,
                            {"length": length})
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print("render", json.dumps(res), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
