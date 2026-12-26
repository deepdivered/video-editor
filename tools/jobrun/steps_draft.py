"""marks -> blur -> draft steps (both jobs; the notes job's marks step is a pass-through).

Each impl is callable(projdir, req) -> output dict (see runner.py). register()
installs impls and validators (runner._load_impls). Pure parts (mapping, filter
strings, per-frame plans, naming) are tested on the host; tools/draft.py runs
in the video-editor container and only applies the plan.

marks   Clean job: review answers + word mutes -> claude marks, written with
        projects.merge_claude_marks (one rev bump, none if nothing changed;
        Ed's and touched marks kept and not repeated; a re-run keeps ids, no
        duplicates). Answer action -> mode: cut C, blur B, pan P, mute M,
        leave no mark. Each answer names its category (a filter scene key,
        ruling R24): when Ed set that type to Leave there is no mark; when the
        answer's action differs from his choice, the answer's action is kept
        with unsure: true. A "leave" answer on a type Ed cuts/blurs/mutes/pans
        still gets Ed's mark (ruling R36): by claude, unsure, conf at most
        0.5, reason "<Category>: Claude would leave" (ruling P2), and a needs line
        "Claude would leave <Category> m:ss–m:ss; your setting cuts it:
        check" - only when the candidate has evidence (candidates output) or
        the leave's conf is below 0.8 (ruling R37). Pan answers have no edge
        or centre: P mark with no dots, unsure, note PAN_NOTE and a needs line.
        One M mark per word mute row (unchecked rows unsure). Every mark has
        by "claude", reason and conf, and no status (status "open" means a
        note for the notes job). guide_items[].found_mark_id is set from the
        answers' guide_item (projects.set_guide_found: no rev bump).
        Output {ok, ids, review_ids, word_ids, guide_found, needs}.
        Notes/lucky job: only M marks for ticked swears heard in parts the previous draft
        cut and the marks now keep (notes_marks; none without the rescan cache). Ids of those.
blur    (heavy) Claude B marks without shapes (untouched, no keyframes):
        nude_scan.py over their ranges (one call, cached in scratch), then
        auto_blur.py's CSRT tracking with EXPORT_MARKS/EXPORT_ONLY per mark,
        whose exported keyframes become the mark's pts {t,id,x,y,w,h,a} (one
        id per tracked event; auto_blur's own blur style pad is in the box).
        So the mark tool shows and edits the same blur the draft bakes in.
        A mark with no detector hit (or nothing tracked) keeps no shapes,
        gets unsure: true and a needs line. Marks change -> one rev bump.
        Output {ok, blurs:[{id,start,end,hits,keyframes}], no_hits, needs}.
draft   (heavy) Render plan from the project's current marks (scratch/
        draft-plan.json), then tools/draft.py in the container: 640 wide,
        -preset veryfast; silent ranges (M and C marks) faded over 25 ms
        (an M mark with gain_db < 0, clamped to -60..-1, is lowered by that
        much instead of silenced, same fades, overlaps merged at the lower
        dB; never a swear mute; rulings R32, R33);
        blurs (B keyframes) and pans (P dots, cropped like the mark tool's pan
        preview inside the picture area) baked in; C ranges 85% black with a
        red "CUT m:ss" label. A blur with no shape or a pan with no edge gets
        the same dim cover ("BLUR: no shape" / "PAN: not set"), sound kept,
        so the draft never shows what it was meant to hide. Frame times
        follow the video stream's start (plan t0). Output /videos/out/drafts/
        <Title> - draft N (low-res).mp4, N picked by draft.py. Valid if the
        file exists and its duration is within 1 s of the source (ffprobe in
        the container). scratch/draft-result.json holds the plan hash: a
        draft this run made from the same plan (same marks, area, source)
        that still validates is reused, so a restart makes no new N; changed
        marks (e.g. verify_mutes widening a mute) render a new N. A result
        left "pending" (draft.py stopped while publishing) is finished by
        draft.py. Does not touch project drafts[] or job state (report step).
"""
import datetime
import hashlib
import json
import math
import os
import re
import subprocess
import time

import editorconf
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import guard
from jobrun import pan
from jobrun import reasons
from jobrun import steps_scene as ss
from jobrun import steps_words as sw
from jobrun import voice
from jobrun import words as W

projects = ss.projects

EDITOR = ss.EDITOR
VIDEOS_HOST = os.environ.get("JOB_VIDEOS", editorconf.VIDEOS)
CONTAINER_VIDEOS = "/videos"
DRAFT_DIR = CONTAINER_VIDEOS + "/out/drafts"
DRAFT_SCRIPT = os.environ.get("JOB_DRAFT", "/work/tools/draft.py")
NUDE_SCAN = os.environ.get("JOB_NUDE_SCAN", "/work/tools/nude_scan.py")
AUTO_BLUR = os.environ.get("JOB_AUTO_BLUR", "/work/tools/auto_blur.py")

DRAFT_W = 640
FADE = 0.025          # s: mute fade to and from 0 volume
DIM = 0.85            # cut overlay: 85% black
DUR_SLACK = 1.0       # s: draft duration vs source
AREA_FRAMES = 16      # frames sampled for the picture area (as the mark tool)
AREA_W = 160
SCAN_TIMEOUT = 4 * 3600
TRACK_TIMEOUT = 2 * 3600
DRAFT_TIMEOUT = 10 * 3600
PROBE_TIMEOUT = 120

MODES = {"cut": "C", "blur": "B", "pan": "P", "mute": "M"}
ED_VERB = {"cut": "cuts", "blur": "blurs", "pan": "pans", "mute": "mutes"}
LEAVE_CONF = 0.5      # top conf of a mark made over Claude's "leave" (ruling R36)
SURE_LEAVE = 0.8      # a leave this sure on a candidate with no real evidence stands (R37)
PAN_NOTE = "Pan: set the edge and centre"
NO_SHAPE = "BLUR: no shape"   # draft cover over a blur with no keyframes
NO_PAN = "PAN: not set"       # draft cover over a pan with no edge/arrow
WORD_CONF = {"whisper": 0.9, "subtitle-estimate": 0.5}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def mmss(t):
    t = int(max(0, t))
    return "%d:%02d" % (t // 60, t % 60)


# ---- marks: pure ----

def evidence_of(cands):
    """{candidate id: evidence} from the candidates step output (ruling R37)."""
    return {c["id"]: c["evidence"] for c in cands or []
            if isinstance(c, dict) and isinstance(c.get("evidence"), bool)}


def overruled_leave(a, actions, evidence=None):
    """Ed's action when the answer is "leave" on a category he cuts/blurs/mutes/pans, else None.

    Ruling R36: Ed's choice wins; the mark is made and he checks it. Ruling R37: only
    when the candidate has real detector evidence or the leave is not sure
    (conf < SURE_LEAVE); a candidate with no evidence flag (older output) counts as
    evidence."""
    if a.get("action") != "leave":
        return None
    chosen = actions.get(a.get("category"))
    if chosen not in MODES:
        return None
    if (evidence or {}).get(a.get("id"), True) or not (_num(a.get("conf"))
                                                       and a["conf"] >= SURE_LEAVE):
        return chosen
    return None


def makes_mark(a, actions, evidence=None):
    """An answer becomes a mark unless Ed set its category to Leave, or it is a leave
    that Ed's setting does not overrule."""
    if actions.get(a.get("category")) == "leave":
        return False
    return a.get("action") in MODES or overruled_leave(a, actions, evidence) is not None


def leave_needs(answers, actions, evidence=None):
    """Needs lines for the leave answers overruled by Ed's setting (rulings R36, R37)."""
    return ["Claude would leave %s %s–%s; your setting %s it: check"
            % (reasons.CATEGORY[a["category"]], mmss(a["start"]), mmss(a["end"]),
               ED_VERB[chosen])
            for a in answers for chosen in [overruled_leave(a, actions, evidence)] if chosen]


def answer_note(a):
    """The fixed reason note of a review answer. An answer recorded before Plan 3 has a
    free `reason` and no `note`: it counts as "Claude unsure" (its text is not used)."""
    note = a.get("note")
    return note if note in reasons.REASON_NOTES else "Claude unsure"


def review_marks(answers, actions, evidence=None):
    """(marks, guide items) for the answers that make a mark, in answer order.

    The answer's category (a filter scene key) picks Ed's choice: Leave -> no mark;
    a leave answer on a category Ed cuts/blurs/mutes/pans -> Ed's action, unsure, conf at
    most LEAVE_CONF, reason "<Category>: Claude would leave" (rulings R36, P2), when the candidate
    has evidence or the leave is not sure (R37; evidence: {id: bool}); another different
    action than his choice -> the answer's action, unsure (R24).
    guide items[i] is the answer's guide_item text (or None) for marks[i]."""
    marks, guide = [], []
    for a in answers:
        if not makes_mark(a, actions, evidence):
            continue
        chosen = actions.get(a.get("category"))
        overruled = overruled_leave(a, actions, evidence)
        if overruled:
            m = {"mode": MODES[overruled], "start": float(a["start"]),
                 "end": float(a["end"]), "by": "claude",
                 "reason": reasons.reason(a["category"], "Claude would leave"),
                 "conf": min(a["conf"], LEAVE_CONF), "unsure": True}
        else:
            m = {"mode": MODES[a["action"]], "start": float(a["start"]),
                 "end": float(a["end"]), "by": "claude",
                 "reason": reasons.reason(a["category"], answer_note(a)), "conf": a["conf"],
                 "unsure": bool(a.get("unsure")) or (chosen is not None
                                                     and chosen != a["action"])}
        mode = m["mode"]
        notes = []
        if mode in ("B", "P"):
            m["pts"] = []
        if mode == "P":
            m["unsure"] = True
            notes.append(PAN_NOTE)
        if _text(a.get("story_note")):
            notes.append(reasons.clean_story(a["story_note"]) or reasons.STORY_LEFT_OUT)
        if notes:
            m["note"] = " · ".join(notes)
        marks.append(m)
        guide.append(a["guide_item"] if _text(a.get("guide_item")) else None)
    return marks, guide


def word_marks(rows):
    """One M mark per word mute row; rows heard only on the subtitle line are unsure."""
    return [{"mode": "M", "start": r["t"], "end": r["end"], "by": "claude",
             "reason": ss.SWEAR_REASON, "conf": WORD_CONF.get(r.get("source"), 0.5),
             "unsure": bool(r.get("unchecked")), "note": r.get("form") or r["word"]}
            for r in rows]


def pan_needs(marks):
    return ["pan at %s: set the edge and centre in the mark tool" % mmss(m["start"])
            for m in marks if m["mode"] == "P" and not pan._dots(m)]


# ---- draft plan: pure ----

def _span(m):
    s, e = m.get("start"), m.get("end")
    return (float(s), float(e)) if _num(s) and _num(e) and s <= e else None


def unset_cover(m):
    """Draft cover label for a mark that cannot hide what it is for yet, else None."""
    if m.get("mode") == "B" and not any(isinstance(q, dict) and q.get("w")
                                        for q in m.get("pts") or []):
        return NO_SHAPE
    if m.get("mode") == "P" and pan.pan_size(m) is None:
        return NO_PAN
    return None


def mute_gain(m, words=()):
    """dB an M mark is lowered by (ruling R33: gain_db < 0 clamped to -60..-1, never a swear
    mute), or None: silenced as usual."""
    return ss.mute_gain(m, words)


def gain_ranges(marks, words=(), fade=FADE):
    """[start, end, dB] of M marks lowered instead of silenced; overlapping (or touching
    within 2 fades) ranges are merged and keep the lower dB."""
    spans = sorted([sp[0], sp[1], g] for m in marks for g in [mute_gain(m, words)]
                   if g is not None for sp in [_span(m)] if sp and sp[1] > sp[0])
    out = []
    for a, b, g in spans:
        if out and a <= out[-1][1] + 2 * fade:
            out[-1][1] = max(out[-1][1], b)
            out[-1][2] = min(out[-1][2], g)
        else:
            out.append([a, b, g])
    return out


def silent_ranges(marks, fade=FADE, words=()):
    """Merged [start, end] of M and C marks (cuts are silent in the draft); an M mark with
    gain_db is lowered, not silenced (gain_ranges)."""
    spans = sorted(sp for m in marks if isinstance(m, dict) and m.get("mode") in ("M", "C")
                   and mute_gain(m, words) is None
                   for sp in [_span(m)] if sp and sp[1] > sp[0])
    out = []
    for a, b in spans:
        if out and a <= out[-1][1] + 2 * fade:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def mute_filter(ranges, fade=FADE, gains=()):
    """ffmpeg -af: each range faded to 0 volume over `fade` s before it and back after it;
    each gains [start, end, dB] range faded the same way down to 10^(dB/20) instead.

    asetnsamples keeps audio frames at 64 samples so eval=frame follows the fade."""
    if not ranges and not gains:
        return ""
    parts = ["asetnsamples=n=64:p=0"]
    for a, b in ranges:
        parts.append("volume=volume='clip(max((%.3f-t)/%g,(t-%.3f)/%g),0,1)'"
                     ":eval=frame:enable='between(t,%.3f,%.3f)'"
                     % (a, fade, b, fade, a - fade, b + fade))
    for a, b, db in gains:
        low = 10 ** (db / 20.0)
        parts.append("volume=volume='%.6f+%.6f*clip(max((%.3f-t)/%g,(t-%.3f)/%g),0,1)'"
                     ":eval=frame:enable='between(t,%.3f,%.3f)'"
                     % (low, 1 - low, a, fade, b, fade, a - fade, b + fade))
    return ",".join(parts)


def _cuts(marks):
    return [m for m in marks if isinstance(m, dict) and m.get("mode") == "C" and _span(m)]


def _cut_of(cuts, t):
    best = None
    for m in cuts:
        if m["start"] <= t <= m["end"] and (best is None or m["end"] > best["end"]):
            best = m
    return best


def cut_label(marks, t):
    """review-ui.js cutLabel: "CUT m:ss" (length of the containing cut) or None."""
    c = _cut_of(_cuts(marks), t)
    if not c:
        return None
    n = c["end"] - c["start"]
    if n < 1:
        return "CUT 0:00." + str(max(0, pan.js_round(n * 10)))
    s = pan.js_round(n)
    return "CUT %d:%02d" % (s // 60, s % 60)


def cut_overlays(marks):
    """[{t0, t1, label}]: the stretches the draft covers (dim + label), with the label shown there.

    Cuts ("CUT m:ss"); also, so the draft never shows what they were meant to hide, blurs
    with no shape (NO_SHAPE) and pans with no edge (NO_PAN). A cut's label wins."""
    cuts = _cuts(marks)
    covers = [(m, unset_cover(m)) for m in marks if isinstance(m, dict) and _span(m)
              and m["end"] > m["start"] and unset_cover(m)]
    pts = sorted({float(v) for m in cuts + [c for c, _ in covers] for v in (m["start"], m["end"])})
    out = []
    for a, b in zip(pts, pts[1:]):
        mid = (a + b) / 2
        label = cut_label(cuts, mid) or next(
            (lab for m, lab in covers if m["start"] <= mid <= m["end"] and lab == NO_SHAPE),
            None) or next((lab for m, lab in covers if m["start"] <= mid <= m["end"]), None)
        if label is None:
            continue
        if out and out[-1]["t1"] == a and out[-1]["label"] == label:
            out[-1]["t1"] = b
        else:
            out.append({"t0": a, "t1": b, "label": label})
    return out


def _frames(start, end, fps, t0=0.0):
    return range(max(0, pan.js_round((start - t0) * fps)), pan.js_round((end - t0) * fps) + 1)


def frame_time(fi, fps, t0=0.0):
    """Movie time of draft frame fi (t0: time of the first video frame)."""
    return t0 + fi / fps


def blur_frames(marks, fps, t0=0.0):
    """{frame: [[x, y, w, h, a, shape, style], ...]} from B keyframes (centre, fractions).

    Same glide as the mark tool and auto_blur.py: each id holds its first/last
    keyframe outside them and is linear between."""
    out = {}
    for m in marks:
        if not isinstance(m, dict) or m.get("mode") != "B" or not _span(m):
            continue
        kf = [q for q in (m.get("pts") or []) if q.get("w")]
        for idv in sorted({q.get("id") or 0 for q in kf}):
            K = sorted((q for q in kf if (q.get("id") or 0) == idv), key=lambda q: q["t"])
            for fi in _frames(m["start"], m["end"], fps, t0):
                t = frame_time(fi, fps, t0)
                if t <= K[0]["t"]:
                    q = K[0]
                elif t >= K[-1]["t"]:
                    q = K[-1]
                else:
                    i = max(j for j in range(len(K) - 1) if K[j]["t"] <= t)
                    w = (t - K[i]["t"]) / (K[i + 1]["t"] - K[i]["t"])
                    q = {k: K[i][k] * (1 - w) + K[i + 1][k] * w for k in "xywh"}
                    q["a"] = (K[i].get("a") or 0) * (1 - w) + (K[i + 1].get("a") or 0) * w
                out.setdefault(fi, []).append([q["x"], q["y"], q["w"], q["h"], q.get("a") or 0,
                                               m.get("shape") or "oval", m.get("style") or None])
    return out


def has_pan(marks):
    return any(isinstance(m, dict) and m.get("mode") == "P" and _span(m)
               and pan.pan_size(m) is not None for m in marks)


def pan_frames(marks, fps, area, t0=0.0):
    """{frame: [x, y, w, h]} crop window (frame fractions), like the mark tool's pan preview:
    first P mark covering the frame, one size per pan, scaled back into `area`."""
    out = {}
    for m in marks:
        if not isinstance(m, dict) or m.get("mode") != "P" or not _span(m):
            continue
        s = pan.pan_size(m, area)
        if s is None:
            continue
        for fi in range(max(0, math.ceil((m["start"] - t0) * fps)),
                        math.floor((m["end"] - t0) * fps) + 1):
            t = frame_time(fi, fps, t0)
            if fi in out or not (m["start"] <= t <= m["end"]):
                continue
            c = pan.pan_crop(pan.pan_edge(m, t), s, area)
            if c:
                out[fi] = [c["x"], c["y"], c["w"], c["h"]]
    return out


def accumulate(frames, W, H):
    """Brightest value (max of R, G, B) per row and per column over rgb24 frames."""
    rows, cols = [0] * H, [0] * W
    for data in frames:
        for y in range(H):
            o = y * W * 3
            for x in range(W):
                p = o + x * 3
                v = max(data[p], data[p + 1], data[p + 2])
                if v > rows[y]:
                    rows[y] = v
                if v > cols[x]:
                    cols[x] = v
    return rows, cols


def _float(v, default=0.0):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _ratio(s, default=1.0):
    try:
        a, b = str(s).replace(":", "/").split("/")
        a, b = float(a), float(b)
        return a / b if a > 0 and b > 0 else default
    except (ValueError, TypeError):
        return default


def draft_size(src):
    """(640, even height) for the source's display shape."""
    dar = src["w"] * _ratio(src.get("sar")) / src["h"]
    return DRAFT_W, max(2, pan.js_round(DRAFT_W / dar / 2) * 2)


# ---- container calls (patched in tests) ----

def host_path(container_path):
    """/videos/... -> host path (VIDEOS_HOST)."""
    if container_path == CONTAINER_VIDEOS or container_path.startswith(CONTAINER_VIDEOS + "/"):
        return VIDEOS_HOST + container_path[len(CONTAINER_VIDEOS):]
    return container_path


_PROBES = {}
MATRIX = {"bt709": "bt709", "smpte170m": "bt601", "bt470bg": "bt601"}  # ffprobe color_space


def _stat_key(path):
    hp = host_path(path)
    try:
        st = os.stat(hp)
        return (path, st.st_size, st.st_mtime)
    except OSError:
        return None


def probe(path):
    """{dur, w, h, fps, sar, start, vstart, matrix} of a container path (ffprobe in the
    container), cached by size/mtime. fps is avg_frame_rate (r_frame_rate if that is unset);
    start is the file's start_time and vstart the video stream's (seconds); matrix is the
    video's colour matrix ("bt709" or "bt601") when the file tags one, else None."""
    key = _stat_key(path)
    if key and key in _PROBES:
        return _PROBES[key]
    r = subprocess.run(["docker", "exec", EDITOR, "ffprobe", "-v", "error", "-select_streams",
                        "v:0", "-show_entries",
                        "stream=width,height,avg_frame_rate,r_frame_rate,sample_aspect_ratio,"
                        "start_time,color_space:format=duration,start_time",
                        "-of", "json", path], capture_output=True, text=True,
                       timeout=PROBE_TIMEOUT)
    if r.returncode != 0:
        raise cl.Invalid(["ffprobe %s: %s" % (path, r.stderr.strip()[-300:])])
    j = json.loads(r.stdout or "{}")
    st = (j.get("streams") or [{}])[0]
    fmt = j.get("format") or {}
    fps = st.get("avg_frame_rate")
    if _ratio(fps, 0) <= 0:
        fps = st.get("r_frame_rate") if _ratio(st.get("r_frame_rate"), 0) > 0 else "25/1"
    out = {"dur": float(fmt.get("duration") or 0),
           "w": int(st.get("width") or 0), "h": int(st.get("height") or 0),
           "fps": fps, "sar": st.get("sample_aspect_ratio") or "1:1",
           "start": _float(fmt.get("start_time")), "vstart": _float(st.get("start_time")),
           "matrix": MATRIX.get(st.get("color_space"))}
    if key:
        _PROBES[key] = out
    return out


def _grab_frame(movie, t, W, H):
    r = subprocess.run(["docker", "exec", EDITOR, "nice", "-n", "19", "ffmpeg", "-v", "error",
                        "-ss", "%.3f" % t, "-i", movie, "-frames:v", "1", "-vf",
                        "scale=%d:%d" % (W, H), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, timeout=PROBE_TIMEOUT)
    return r.stdout if r.returncode == 0 and len(r.stdout) == W * H * 3 else None


def picture_area(projdir, movie, src):
    """Picture inside the black bars (cached per movie in scratch)."""
    cache = ss._scratch(projdir, "draft-area.json")
    c = ss._read_json(cache)
    if isinstance(c, dict) and c.get("movie") == movie and isinstance(c.get("area"), dict):
        return c["area"]
    W = AREA_W
    H = max(1, pan.js_round(AREA_W * src["h"] / (src["w"] * _ratio(src.get("sar")))))
    frames = [f for f in (_grab_frame(movie, src["dur"] * i / (AREA_FRAMES + 1), W, H)
                          for i in range(1, AREA_FRAMES + 1)) if f]
    if len(frames) < 8:  # the mark tool also waits for 8 frames
        area = dict(pan.FULL)
    else:
        area = pan.picture_area(*accumulate(frames, W, H))
    ss._write_json(cache, {"movie": movie, "area": area, "frames": len(frames)})
    return area


def nude_scan_argv(movie, ranges, out):
    return ["docker", "exec", EDITOR, "nice", "-n", "19", "python3", NUDE_SCAN, movie,
            claude_step.container_path(out), ",".join("%.2f-%.2f" % (a, b) for a, b in ranges)]


def auto_blur_argv(movie, hits, m, out, export):
    """auto_blur.py export-only run over one B mark (hits/out/export: host paths)."""
    cp = claude_step.container_path
    return ["docker", "exec", "-e", "EXPORT_MARKS=" + cp(export), "-e", "EXPORT_ONLY=1",
            EDITOR, "nice", "-n", "19", "python3", AUTO_BLUR, movie, cp(hits),
            "%.3f" % m["start"], "%.3f" % (m["end"] - m["start"]), cp(out), "-"]


def draft_argv(plan):
    return ["docker", "exec", EDITOR, "nice", "-n", "19", "python3", DRAFT_SCRIPT,
            claude_step.container_path(plan)]


def _pkill(script, path):
    try:
        subprocess.run(["docker", "exec", EDITOR, "pkill", "-f",
                        script + " .*" + re.escape(claude_step.container_path(path))],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def _movie(req, proj):
    src = (proj.get("source") or {}).get("file")
    if _text(src):
        return src
    return ss.CONTAINER_IN + "/" + req["movie"]


# ---- impls ----

UNCOVERED_PAD = 0.5   # s each side of an uncovered span that Whisper listens to
UNCOVERED_CONF = 0.9
MIN_PIECE = 0.05      # s: a shorter kept piece of a word is not muted


def _c_spans(marks):
    return _merged([list(_span(m)) for m in marks or []
                    if isinstance(m, dict) and m.get("mode") == "C" and _span(m)])


def uncovered_spans(old_marks, new_marks):
    """[[a, b]]: film parts the old marks cut and the new marks keep (pure)."""
    out = []
    for a, b in _c_spans(old_marks):
        at = a
        for c, d in _c_spans(new_marks):
            if d <= at or c >= b:
                continue
            if c > at:
                out.append([at, c])
            at = max(at, d)
        if at < b:
            out.append([at, b])
    return [[round(a, 3), round(b, 3)] for a, b in out if b - a > 0.001]


def uncovered_mutes(marks, words, ticked, spans):
    """M marks for ticked swears heard (Whisper words) inside spans, outside every C mark and
    under no M mark already (pure). Mark = the word's own t0..t1."""
    from jobrun import verify as V   # verify imports this module
    cuts = _c_spans(marks)
    mutes = [_span(m) for m in marks or [] if isinstance(m, dict) and m.get("mode") == "M"
             and _span(m)]
    out = []
    for h in sorted(V.heard(words, ticked), key=lambda h: h["t0"]):
        a, b = h["t0"], h["t1"]
        if not any(a < y and b > x for x, y in spans):
            continue
        pieces, at = [], a
        for x, y in cuts:   # the word minus the cuts (a kept sliver at an edge still plays)
            if y <= at or x >= b:
                continue
            if x > at:
                pieces.append((at, x))
            at = max(at, y)
        if at < b:
            pieces.append((at, b))
        for pa, pb in pieces:
            if pb - pa < MIN_PIECE or any(pa < y and pb > x for x, y in mutes):
                continue
            out.append({"mode": "M", "start": round(pa, 3), "end": round(pb, 3),
                        "by": "claude", "reason": ss.SWEAR_REASON, "conf": UNCOVERED_CONF,
                        "unsure": False, "note": h["word"]})
            mutes.append((pa, pb))
    return out


def _merge_words(fresh, film):
    """fresh Whisper words plus film words that overlap no fresh word (fresh wins)."""
    keep = [w for w in film if not any(w["t0"] < f["t1"] and w["t1"] > f["t0"] for f in fresh)]
    return fresh + keep


def _previous_c_marks(req, proj):
    """The picture marks of the previous draft (verify's rescan cache), [] when none."""
    from jobrun import verify as V
    c = V._read_cache(req, V._cache_stamp(req, proj))
    return c["marks"] if c else None


def _film_words(projdir, spans):
    """Words of the clean run's film-wide scratch file that start inside the spans."""
    runs = os.path.dirname(os.path.abspath(projdir))
    out = []
    try:
        paths = sorted(
            (os.path.join(runs, d, "scratch", "word-times-film.json") for d in os.listdir(runs)),
            key=lambda p: os.path.getmtime(p) if os.path.exists(p) else 0)
    except OSError:
        return out
    for p in paths[-1:]:
        data = ss._read_json(p)
        for w in data if isinstance(data, list) else []:
            if (isinstance(w, dict) and _num(w.get("t0")) and _num(w.get("t1"))
                    and any(w["t0"] < b and w["t1"] > a for a, b in spans)):
                out.append(w)
    return out


GUARD_POLL = 60   # seconds between guard checks (the runner's own poll)


def _wait_guard(root, slug):
    """Block until no heavy job runs and RAM is free: the runner's rule for a heavy step,
    kept here because only this step's Whisper pass is heavy, and only sometimes."""
    said = None
    while True:
        what = guard.heavy_busy()
        reason = ("waiting: %s is running" % what if what else
                  None if guard.ram_ok() else "waiting: less than 3 GB RAM available")
        if reason is None:
            return
        if reason != said:
            projects.job_update(root, slug, log=reason)
            said = reason
        time.sleep(GUARD_POLL)


def notes_marks(projdir, req):
    """Notes/lucky marks step: a swear on Ed's ticked list in a part the old draft cut and
    the marks now keep gets an M mark (Whisper over those parts, original movie). Marks
    are appended under the project lock; nothing else changes."""
    root, slug = req["root"], req["slug"]
    empty = {"ok": True, "ids": []}
    proj = projects.load(root, slug)
    old = _previous_c_marks(req, proj)
    ticked = sw.W.ticked_words(sw._profile(req))
    if old is None or not ticked:
        return empty
    spans = uncovered_spans(old, proj.get("marks"))
    if not spans:
        return empty
    try:
        dur = probe(_movie(req, proj))["dur"]
    except Exception:  # no duration: no upper clip
        dur = None
    wins = _merged([[max(0.0, a - UNCOVERED_PAD),
                     b + UNCOVERED_PAD if dur is None else min(dur, b + UNCOVERED_PAD)]
                    for a, b in spans])
    _wait_guard(root, slug)   # Whisper is heavy: one heavy job at a time
    words = _merge_words(sw._whisper_words(projdir, _movie(req, proj), wins, "uncovered-words"),
                         _film_words(projdir, wins))
    ids, needs = [], []

    def fn(marks):
        del ids[:], needs[:]   # fn may be called again
        new = uncovered_mutes(marks, words, ticked, wins)
        for n in new:
            n["id"] = projects._new_id()
            ids.append(n["id"])
            needs.append("Swear muted at %s (part no longer cut)" % mmss(n["start"]))
        return marks + new
    projects.update_marks(root, slug, fn)
    ss.add_needs(root, slug, needs)
    return {"ok": True, "ids": ids, "needs": needs,
            "summary": "%d swear mutes in parts no longer cut" % len(ids)}


def marks_impl(projdir, req):
    if req.get("kind") != "clean":
        return notes_marks(projdir, req)  # notes/lucky: only swears in parts no longer cut
    root, slug = req["root"], req["slug"]
    answers = ss._step_output(projdir, "review").get("answers") or []
    rows = ss._step_output(projdir, "words").get("mutes") or []
    actions = ss.scene_actions(req)
    evidence = evidence_of(ss._step_output(projdir, "candidates").get("candidates"))
    rmarks, guide = review_marks(answers, actions, evidence)
    wmarks = word_marks(rows)
    ids = []
    projects.merge_claude_marks(root, slug, rmarks + wmarks, ids)
    found = {}
    for g, mid in zip(guide, ids):
        if g:
            found.setdefault(g, mid)
    n = projects.set_guide_found(root, slug, found) if found else 0
    needs = leave_needs(answers, actions, evidence) + pan_needs(rmarks)
    ss.add_needs(root, slug, needs)
    return {"ok": True, "ids": ids, "review_ids": ids[:len(rmarks)],
            "word_ids": ids[len(rmarks):], "guide_found": n, "needs": needs,
            "summary": "%d scene marks, %d word mutes" % (len(rmarks), len(wmarks))}


def needs_tracking(m):
    return (isinstance(m, dict) and m.get("mode") == "B" and m.get("by") == "claude"
            and not m.get("touched") and _span(m) is not None
            and not any(isinstance(q, dict) and q.get("w") for q in (m.get("pts") or [])))


def _merged(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _covers(want, done):
    """A finished scan of done["ranges"] also answers want["ranges"] if each lies inside one."""
    return (isinstance(done, dict) and done.get("movie") == want["movie"]
            and isinstance(done.get("ranges"), list)
            and all(any(r[0] <= a and b <= r[1] for r in done["ranges"])
                    for a, b in want["ranges"]))


def _cached_run(projdir, name, want, argv, timeout, script, out, check, reuse=None,
                kill_path=None):
    """Run argv unless scratch/<name>.done.json matches want (== or reuse(want, done))
    and check(out's JSON) holds; returns out's JSON. On timeout/SIGTERM the container
    process is killed by its script name and kill_path (default out), which must be in argv."""
    done = ss._scratch(projdir, name + ".done.json")
    data = ss._read_json(out)
    prev = ss._read_json(done)
    if (prev == want or (reuse and reuse(want, prev))) and check(data):
        return data
    for p in (out, done):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    rc, tail = ss._run(name, argv, timeout, ss._log(projdir, name),
                       on_kill=lambda: _pkill(script, kill_path or out))
    data = ss._read_json(out)
    if rc != 0 or not check(data):
        raise cl.Invalid(["%s exit %s, no result: %s" % (name, rc, tail)])
    ss._write_json(done, want)
    return data


def blur_pts(exported):
    """Mark-tool B keyframes from auto_blur's exported marks: one id per tracked event."""
    pts = []
    for k, em in enumerate(exported):
        for p in em.get("pts") or []:
            pts.append({"t": p["t"], "id": k, "x": p["x"], "y": p["y"], "w": p["w"],
                        "h": p["h"], "a": 0})
    return sorted(pts, key=lambda p: (p["t"], p["id"]))


def blur_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    proj = projects.load(root, slug)
    movie = _movie(req, proj)
    targets = [m for m in proj.get("marks") or [] if needs_tracking(m) and m.get("id")]
    if not targets:
        return {"ok": True, "blurs": [], "no_hits": [], "needs": [],
                "summary": "no blur marks to track"}
    ranges = _merged([list(_span(m)) for m in targets])
    hits_file = ss._scratch(projdir, "blur-hits.json")
    hits = _cached_run(projdir, "blur-scan", {"movie": movie, "ranges": ranges},
                       nude_scan_argv(movie, ranges, hits_file), SCAN_TIMEOUT, "nude_scan.py",
                       hits_file, lambda d: isinstance(d, dict) and isinstance(d.get("hits"), list),
                       reuse=_covers)
    patch, blurs, no_hits, needs = {}, [], [], []
    for m in targets:
        a, b = _span(m)
        n = sum(1 for h in hits["hits"] if a <= h.get("t", -1) <= b)
        pts, shape = [], None
        if n:
            stem = "blur-" + m["id"]
            export = ss._scratch(projdir, stem + "-marks.json")
            dummy = ss._scratch(projdir, stem + ".mp4")  # never written (EXPORT_ONLY)
            data = _cached_run(projdir, stem, {"movie": movie, "start": a, "end": b, "hits": n},
                               auto_blur_argv(movie, hits_file, m, dummy, export),
                               TRACK_TIMEOUT, "auto_blur.py", export,
                               lambda d: isinstance(d, dict) and isinstance(d.get("marks"), list),
                               kill_path=dummy)
            pts = blur_pts(data["marks"])
            shape = next((e.get("shape") for e in data["marks"] if e.get("shape")), None)
        if pts:
            patch[m["id"]] = dict({"pts": pts}, **({"shape": shape} if shape and not m.get("shape")
                                                   else {}))
        else:
            no_hits.append(m["id"])
            needs.append("blur at %s: %s; draw the blur in the mark tool"
                         % (mmss(a), "no detector hits" if not n else "nothing could be tracked"))
            if m.get("unsure") is not True:
                patch[m["id"]] = {"unsure": True}
        blurs.append({"id": m["id"], "start": a, "end": b, "hits": n, "keyframes": len(pts)})
    if patch:
        spans = {m["id"]: _span(m) for m in targets}

        def fn(marks):
            for x in marks:
                if x.get("id") in patch and needs_tracking(x) and _span(x) == spans[x["id"]]:
                    x.update(patch[x["id"]])
            return marks
        projects.update_marks(root, slug, fn)
    ss.add_needs(root, slug, needs)
    return {"ok": True, "blurs": blurs, "no_hits": no_hits, "needs": needs,
            "summary": "%d blurs tracked, %d without hits" % (len(blurs) - len(no_hits),
                                                             len(no_hits))}


RUN_KEYS = ("result", "tag", "rev", "hash")  # plan keys that do not change the picture or sound


def plan_hash(plan):
    """Hash of everything that makes the draft (marks that feed it, area, source, size)."""
    body = {k: v for k, v in plan.items() if k not in RUN_KEYS}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def build_plan(proj, movie, src, area, result_file, tag, bed=None):
    """Render plan. Mark times are movie times; the first video frame is at t0 = the video
    stream's start minus the file's (ffmpeg shifts both streams by the file start, so the
    audio filter's t is movie time too), and draft frame k shows movie time t0 + k / fps."""
    marks = [m for m in proj.get("marks") or [] if isinstance(m, dict)]
    words = proj.get("words") if isinstance(proj.get("words"), list) else []
    fps = _ratio(src["fps"], 25.0)
    t0 = max(0.0, src.get("vstart", 0.0) - src.get("start", 0.0))
    W, H = draft_size(src)
    title = proj.get("title") if _text(proj.get("title")) else projects.title_from_file(
        os.path.basename(movie))
    plan = {"movie": movie, "title": title, "out_dir": DRAFT_DIR, "tag": tag,
            "result": claude_step.container_path(result_file),
            "width": W, "height": H, "src_width": src["w"], "fps": src["fps"],
            "start_time": src.get("start", 0.0), "t0": t0, "dim": DIM,
            "af": mute_filter(silent_ranges(marks, words=words), gains=gain_ranges(marks, words)),
            "overlays": cut_overlays(marks),
            "blurs": {str(k): v for k, v in sorted(blur_frames(marks, fps, t0).items())},
            "pans": {str(k): v for k, v in sorted(pan_frames(marks, fps, area, t0).items())},
            "area": area, "rev": proj.get("rev", 0)}
    if bed:   # the sound without voices under the swear mutes (voice.py)
        plan["bed"] = bed
    plan["hash"] = plan_hash(plan)
    return plan


def picture_marks(marks):
    """The C/B/P marks with a valid span: what changes the draft's picture."""
    return [m for m in marks or [] if isinstance(m, dict) and m.get("mode") in ("C", "B", "P")
            and _span(m)]


def _draft_output(res, movie, rev, marks, voice_ranges=()):
    """voice: the mutes that took out voices only (the rest of the sound still plays there).
    pic_marks: the picture marks this draft was built from (the rescan cache keys on them,
    not on what Ed has edited since)."""
    return {"ok": True, "draft": host_path(res["path"]), "name": res["name"], "n": res["n"],
            "movie": movie, "rev": rev, "pic_marks": picture_marks(marks),
            "voice": [list(r) for r in voice_ranges]}


def made_at(path):
    """UTC mtime of a file as YYYY-MM-DDTHH:MM:SSZ, or None when it is not there."""
    try:
        ts = os.path.getmtime(path)
    except OSError:
        return None
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def run_drafts_path(projdir):
    return os.path.join(projdir, "run-drafts.json")  # never reset by a rerun


def note_run_draft(projdir, out):
    """Append the published draft {name, made_at} to the run's list (once per name and
    made_at), so a rerun's earlier drafts are still known when the job is ready."""
    got = ss._read_json(run_drafts_path(projdir))
    got = got if isinstance(got, list) else []
    row = {"name": out["name"], "made_at": made_at(out["draft"])}
    if row not in got:
        ss._write_json(run_drafts_path(projdir), got + [row])


def draft_impl(projdir, req):
    out = _make_draft(projdir, req)
    note_run_draft(projdir, out)
    return out


def keep_probe(req, movie, src):
    """Ruling P24: the probe goes into project source.probe with the movie's host size and
    mtime, so the mark tool server (no docker there) can use it while the file is unchanged.
    No rev bump; a failed write never fails the draft."""
    try:
        st = os.stat(host_path(movie))
        projects.set_source_probe(req["root"], req["slug"], {
            "fps": src.get("fps"), "vstart": src.get("vstart"), "start": src.get("start"),
            "duration": src.get("dur"), "size": st.st_size, "mtime": st.st_mtime})
    except (OSError, ValueError):
        pass


def _make_draft(projdir, req):
    proj = projects.load(req["root"], req["slug"])
    movie = _movie(req, proj)
    result_file = ss._scratch(projdir, "draft-result.json")
    src = probe(movie)
    if not (src["dur"] > 0 and src["w"] > 0 and src["h"] > 0):
        raise cl.Invalid(["ffprobe gave no duration/size for %s" % movie])
    keep_probe(req, movie, src)
    marks = proj.get("marks") or []
    area = picture_area(projdir, movie, src) if has_pan(marks) else dict(pan.FULL)
    vb = voice.make_bed(projdir, req, movie, marks, proj.get("words"))
    ss.add_needs(req["root"], req["slug"], [vb["note"]] if vb["note"] else [])
    plan = build_plan(proj, movie, src, area, result_file, req.get("request_id") or "run",
                      vb["bed"])
    prev = ss._read_json(result_file)
    if isinstance(prev, dict) and not prev.get("pending"):
        if (prev.get("hash") == plan["hash"] and _text(prev.get("path"))
                and _text(prev.get("name"))):
            out = _draft_output(prev, movie, prev.get("rev", plan["rev"]), marks,
                                vb["ranges"])
            if not validate_draft(out, projdir):
                return out  # this run already drafted these marks: no new N
        os.unlink(result_file)  # an older draft (recorded before) or a bad file
    # a pending result (draft.py stopped while publishing) is left for draft.py to finish
    plan_file = ss._scratch(projdir, "draft-plan.json")
    ss._write_json(plan_file, plan)
    rc, tail = ss._run("draft.py", draft_argv(plan_file), DRAFT_TIMEOUT,
                       ss._log(projdir, "draft"), on_kill=lambda: _pkill("draft.py", plan_file))
    res = ss._read_json(result_file)
    if rc != 0 or not (isinstance(res, dict) and _text(res.get("path"))
                       and not res.get("pending") and res.get("hash") == plan["hash"]):
        raise cl.Invalid(["draft.py exit %s, no draft: %s" % (rc, tail)])
    res["rev"] = plan["rev"]
    ss._write_json(result_file, res)
    return _draft_output(res, movie, plan["rev"], marks, vb["ranges"])


# ---- validators ----

def _ok(data):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    return []


def _needs_errors(data):
    if "needs" in data and not (isinstance(data["needs"], list)
                                and all(_text(n) for n in data["needs"])):
        return ["needs must be a list of strings"]
    return []


def validate_marks(data, projdir):
    e = _ok(data)
    if e:
        return e
    ids = data.get("ids")
    if not (isinstance(ids, list) and all(_text(i) for i in ids)):
        return ["ids must be a list of mark ids"]
    if len(set(ids)) != len(ids):
        e.append("ids must be unique")
    e += _needs_errors(data)
    req = ss._read_json(os.path.join(projdir, "request.json"))
    if isinstance(req, dict) and req.get("kind") == "clean":
        try:
            answers = ss._step_output(projdir, "review").get("answers") or []
            rows = ss._step_output(projdir, "words").get("mutes") or []
            evidence = evidence_of(ss._step_output(projdir, "candidates").get("candidates"))
        except cl.Invalid as x:
            return e + x.errors
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
        actions = ss.scene_actions(dict(req, root=root))
        want = sum(1 for a in answers if makes_mark(a, actions, evidence)) + len(rows)
        if len(ids) != want:
            e.append("%d marks written, %d expected (every answer and every mute)"
                     % (len(ids), want))
    return e


def validate_blur(data, projdir):
    e = _ok(data)
    if e:
        return e
    blurs, no_hits = data.get("blurs"), data.get("no_hits")
    if not isinstance(blurs, list) or not isinstance(no_hits, list):
        return ["blurs and no_hits must be lists"]
    for i, b in enumerate(blurs):
        if not (isinstance(b, dict) and _text(b.get("id")) and _num(b.get("start"))
                and _num(b.get("end")) and isinstance(b.get("hits"), int)
                and isinstance(b.get("keyframes"), int)):
            e.append("blur %d needs {id, start, end, hits, keyframes}" % i)
    if not set(no_hits) <= {b.get("id") for b in blurs if isinstance(b, dict)}:
        e.append("no_hits must name blurs in the list")
    return e + _needs_errors(data)


def validate_draft(data, projdir, live=True):
    """live=False (an already-recorded output): shape only; the file is not probed."""
    e = _ok(data)
    if e:
        return e
    path, name, movie = data.get("draft"), data.get("name"), data.get("movie")
    if not (_text(path) and _text(name) and _text(movie) and isinstance(data.get("n"), int)):
        return ["draft needs {draft, name, n, movie}"]
    if os.path.basename(path) != name or not name.endswith(" (low-res).mp4"):
        e.append("draft name must be '<Title> - draft N (low-res).mp4'")
    if not live:
        return e
    if not os.path.isfile(path):
        return e + ["draft file %s does not exist" % path]
    cpath = DRAFT_DIR + "/" + name
    try:
        got, want = probe(cpath)["dur"], probe(movie)["dur"]
    except (cl.Invalid, OSError, ValueError, subprocess.SubprocessError) as x:
        return e + ["cannot probe draft: %s" % x]
    if not (want > 0 and abs(got - want) <= DUR_SLACK):
        e.append("draft duration %.2f s is not within %g s of the source's %.2f s"
                 % (got, DUR_SLACK, want))
    return e


IMPLS = {"marks": marks_impl, "blur": blur_impl, "draft": draft_impl}
VALIDATORS = {"marks": validate_marks, "blur": validate_blur, "draft": validate_draft}
RESUME_VALIDATORS = {"draft": lambda data, projdir: validate_draft(data, projdir, live=False)}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn, resume=RESUME_VALIDATORS.get(sid))
