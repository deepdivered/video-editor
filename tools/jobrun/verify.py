"""verify_mutes -> verify_picture -> report (the last three steps of both jobs).

Each impl is callable(projdir, req) -> output dict (see runner.py); register()
installs impls and validators (runner._load_impls). The decisions are pure
functions tested on the host; the container work is word_times.py (Whisper),
tools/verify_draft.py (loudness) and nude_scan.py (detector), all run with
docker exec video-editor nice -n 19 and killed on timeout/SIGTERM.

verify_mutes   (heavy) Every M mark of the project is checked in the draft the
        draft step made (/videos/out/drafts/<name>). word_times.py re-hears the
        draft over each mark +-0.5 s (overlapping windows merged); a mark fails
        when a ticked form (words.forms_regex) is heard with p >= 0.3
        overlapping the mark, or when its RMS inside [start, end] is above
        -50 dBFS (verify_draft.py). Every mark gets its own result; repeats
        are never merged. Failed marks are widened by 0.15 s each side, once
        (scratch/verify-mutes-state.json remembers which), and the output says
        rerun: true; verify_picture then raises the one Rerun("draft") that
        covers both steps (ruling R29), so the draft re-renders as a new N. A
        mark that fails again, or fails when the one rerun is used, stays as
        it is with unsure: true, an S mark "swear may still be heard" (by
        claude, unsure; not added twice) and the need "Swear still heard at
        m:ss". Output {ok, draft, checked, passed, failed, widened, unsure,
        attempt, results:[{id, start, end, heard, db, ok}], needs, rerun?}.
verify_picture (heavy) nude_scan.py (NudeNet, thr 0.25 as the blur step) on the
        draft inside every B mark only, one sample every 0.5 s (C marks are
        dimmed in the draft and not checked; the detector reads frames in
        memory). A miss = the detector fires on 2 consecutive samples.
        Fix, once per run (rulings R27, R28): for Claude's own untouched B
        marks that miss, nude_scan.py runs on the ORIGINAL movie over the
        missed span +-0.5 s for real boxes, and original + draft frames (2 fps,
        same span) are saved as JPEGs in scratch/blurfix/<id>/ for a
        claude_step call (prompts/blurfix.md, mode "boxes"; answer checked by
        claude_step.check_blurfix_boxes; a failed call leaves detector boxes
        only). Both sets of boxes become new keyframes (detector: auto_blur's
        pad baked in; Claude's boxes as given, one id per shape), shapes in
        the missed span grow 25%, the mark is extended 0.3 s each side
        (clamped to the movie), under the lock (one rev bump), only if Ed has
        not moved it. scratch/verify-picture-state.json records the fix. Ed's
        or touched marks are never patched. A fix and/or verify_mutes' rerun:
        true -> one Rerun("draft", keys=[verify_mutes?, verify_picture?]):
        each budget is used once per run, so at most 2 extra drafts per job.
        Flag: for each miss left, Claude is asked once more on draft frames
        only (mode "still_shows"); the mark gets unsure: true and the need
        "Blur may miss at m:ss" when Claude confirms a time, or when the call
        fails or answers wrongly (fail safe). scratch/blurfix is deleted when
        the step ends, however it ends.
        Whole-draft rescan (brief, ruling R29): nude_scan.py (thr 0.25) on the
        draft outside C and B ranges and scan2.py (ViT, >= 0.6, same
        preprocessing as the scan2 step) over the whole draft at 2 frames/s,
        hits inside C/B dropped; hits <= 1 s apart form one range, each a new
        N mark (by claude, unsure, note "possible nudity left in, check"; one
        locked write; a range already marked is not added again) and a need.
        No fix and no Claude check for these. Output {ok, draft, checked,
        step, fixed:[ids], flagged:[{id, t}], cleared, left:[{start, end}],
        needs}: times only.
report  Gathers needs from every earlier step output (ruling R16) and the
        project's job.needs, de-duplicated, written with projects.add_needs;
        appends {n, file, made_at, from_rev} (spec; file is the container
        path server.py plays) plus name and path to project drafts[] once per
        name (projects.add_draft, no rev bump); sets job state 'ready' with a
        one-line summary (marks by mode, mutes, needs). Safe to run again.
"""
import datetime
import json
import os
import shutil
import subprocess

from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import steps_draft as sd
from jobrun import steps_scene as ss
from jobrun import steps_words as sw
from jobrun import words as W

projects = ss.projects

VERIFY_SCRIPT = os.environ.get("JOB_VERIFY_DRAFT", "/work/tools/verify_draft.py")

PAD = 0.5            # s each side of a mute that Whisper re-hears
P_HEARD = 0.3        # a ticked form heard at this probability or more fails the mute
DB_MAX = -50.0       # dBFS: a mute louder than this fails
WIDEN = 0.15         # s added each side of a failed mute (once)
SAMPLE_EVERY = 0.5   # s between picture samples inside a blur
NUDE_THR = 0.25      # nude_scan.py's threshold (as the blur step)
RUN = 2              # consecutive firing samples that flag a blur
VIT_THR = 0.6        # ViT (scan2.py) score that counts as a hit, as the scan2 step
LEFT_GAP = 1.0       # s: rescan hits this close form one range
GROW = 0.25          # a missed blur's shapes grow by this much (once)
EXTEND = 0.3         # s a missed blur is extended each side (once)
BLUR_PAD = 0.5       # auto_blur.py's default style pad (baked into keyframes)
WORDS_TIMEOUT = 4 * 3600
RMS_TIMEOUT = 2 * 3600
SCAN_TIMEOUT = 4 * 3600

STATE = "verify-mutes-state.json"
PIC_STATE = "verify-picture-state.json"
BLURFIX = "blurfix"   # scratch folder for the fix pass's frames (deleted after the step)
ORIG_W = 960          # px: original frames saved for Claude
CLAUDE_TIMEOUT = 900
FRAME_TIMEOUT = 120
STEPS = {"clean": cl.CLEAN_STEPS, "notes": cl.NOTES_STEPS}


def _span(m):
    return sd._span(m) if isinstance(m, dict) else None


def _marks(proj, mode):
    return [m for m in proj.get("marks") or []
            if isinstance(m, dict) and m.get("mode") == mode and m.get("id") and _span(m)]


# ---- pure: mutes ----

def mute_windows(marks, pad=PAD):
    """Merged [start - pad, end + pad] windows (start clamped at 0) for Whisper."""
    return [[round(a, 3), round(b, 3)] for a, b in
            sd._merged([[max(0.0, m["start"] - pad), m["end"] + pad] for m in marks])]


def heard(words, ticked, p_min=P_HEARD):
    """Ticked-form matches [{word, form, t0, t1, p}] in Whisper words, p >= p_min."""
    if not ticked:
        return []
    rx = W.forms_regex(list(ticked))
    return [h for h in W.whisper_hits(words, rx) if h["p"] >= p_min]


def mute_results(marks, matches, dbs, db_max=DB_MAX):
    """One result per mark: heard forms overlapping it, its dB (None = silent), ok."""
    out = []
    for m, db in zip(marks, dbs):
        a, b = _span(m)
        forms = [h["form"] for h in matches if h["t0"] < b and h["t1"] > a]
        loud = db is not None and db > db_max
        out.append({"id": m["id"], "start": a, "end": b, "heard": forms, "db": db,
                    "ok": not forms and not loud})
    return out


def widen(m, pad=WIDEN):
    return {"start": round(max(0.0, m["start"] - pad), 3), "end": round(m["end"] + pad, 3)}


def plan_mutes(results, widened, can_rerun):
    """(to widen, to flag) mark ids from the failed results.

    A failure not widened before is widened while a rerun is left; anything
    else that fails is flagged unsure."""
    failed = [r["id"] for r in results if not r["ok"]]
    if can_rerun:
        to_widen = [i for i in failed if i not in widened]
        if to_widen:
            return to_widen, []
    return [], failed


# ---- pure: picture ----

def blur_misses(marks, hit_times, every=SAMPLE_EVERY, run=RUN):
    """[{id, t, t1}] for B marks where the detector fired on `run` consecutive samples.

    Samples are `every` s apart; two hits count as consecutive when they are at
    most 1.5 samples apart. t..t1 is the first such run of hits (whole run)."""
    out = []
    times = sorted(hit_times)
    for m in marks:
        a, b = _span(m)
        ts = [t for t in times if a <= t <= b]
        k = 0
        while k < len(ts):
            j = k
            while j + 1 < len(ts) and ts[j + 1] - ts[j] <= every * 1.5:
                j += 1
            if j - k + 1 >= run:
                out.append({"id": m["id"], "t": round(ts[k], 3), "t1": round(ts[j], 3)})
                break
            k = j + 1
    return out


def blur_flags(marks, hit_times, every=SAMPLE_EVERY, run=RUN):
    """[{id, t}]: blur_misses without the run's end."""
    return [{"id": x["id"], "t": x["t"]} for x in blur_misses(marks, hit_times, every, run)]


def fixable(m):
    """Only Claude's own marks that Ed has not touched are patched; the rest are flag-only."""
    return m.get("by") == "claude" and not m.get("touched")


def box_keyframes(hits, W0, H0, t0, t1, kid, pad=BLUR_PAD):
    """Mark-tool B keyframes {t, id, x, y, w, h, a} from detector hits in [t0, t1].

    One keyframe per hit time: the box around all its detections, centre and
    size as fractions of the frame, auto_blur's pad baked in (as the blur step)."""
    pts = []
    for h in sorted((h for h in hits if isinstance(h, dict) and sd._num(h.get("t"))),
                    key=lambda h: h["t"]):
        boxes = [d["b"] for d in h.get("d") or [] if isinstance(d, dict)
                 and isinstance(d.get("b"), list) and len(d["b"]) == 4]
        if not boxes or not (t0 <= h["t"] <= t1):
            continue
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[0] + b[2] for b in boxes)
        y1 = max(b[1] + b[3] for b in boxes)
        w, hh = x1 - x0, y1 - y0
        pts.append({"t": round(h["t"], 3), "id": kid,
                    "x": round((x0 + w / 2) / W0, 4), "y": round((y0 + hh / 2) / H0, 4),
                    "w": round(min(1.0, w * (1 + 2 * pad) / W0), 4),
                    "h": round(min(1.0, hh * (1 + 2 * pad) / H0), 4), "a": 0})
    return pts


def fix_patch(m, miss, new_pts, dur, grow=GROW, extend=EXTEND, near=PAD):
    """{start, end, pts} for a missed blur: new keyframes added, the shapes in the
    missed span (+-near s) grown by `grow`, the mark extended `extend` s each side
    (clamped to 0..dur)."""
    a, b = miss["t"] - near, miss["t1"] + near
    pts = []
    for q in m.get("pts") or []:
        q = dict(q)
        if q.get("w") and sd._num(q.get("t")) and a <= q["t"] <= b:
            q["w"] = round(min(1.0, q["w"] * (1 + grow)), 4)
            q["h"] = round(min(1.0, q["h"] * (1 + grow)), 4)
        pts.append(q)
    pts = sorted(pts + new_pts, key=lambda q: (q.get("t", 0), q.get("id") or 0))
    end = m["end"] + extend
    return {"start": round(max(0.0, m["start"] - extend), 3),
            "end": round(min(dur, end) if dur > 0 else end, 3), "pts": pts}


def sample_times(a, b, every=SAMPLE_EVERY):
    """a, a + every, ... up to b (the times frames are saved for Claude)."""
    out, k = [], 0
    while a + k * every <= b + 1e-6:
        out.append(round(a + k * every, 3))
        k += 1
    return out


def claude_keyframes(boxes, kid):
    """Keyframes from Claude's boxes (already generous: no pad added). Boxes at the
    same time get their own ids kid, kid + 1, ... so every shape is kept."""
    pts, seen = [], {}
    for b in sorted(boxes, key=lambda b: b["t"]):
        j = seen.get(b["t"], 0)
        seen[b["t"]] = j + 1
        pts.append({"t": round(b["t"], 3), "id": kid + j, "x": round(b["x"], 4),
                    "y": round(b["y"], 4), "w": round(b["w"], 4), "h": round(b["h"], 4),
                    "a": 0})
    return pts


def confirmed(miss, answer):
    """Flag time for a miss the detector still fires on, or None when Claude says it is clean.

    No answer (Claude failed or timed out) flags at the miss's time (fail safe)."""
    if answer is None:
        return miss["t"]
    ts = sorted(t for t in answer.get("still_shows") or [])
    return round(ts[0], 3) if ts else None


LEFT_NOTE = "possible nudity left in, check"
LEFT_NEED = "Possible nudity left in at %s: check"


def outside(spans, dur):
    """[[a, b]] pieces of 0..dur not covered by the merged spans."""
    out, at = [], 0.0
    for a, b in spans:
        if a > at:
            out.append([round(at, 3), round(min(a, dur), 3)])
        at = max(at, b)
    if at < dur:
        out.append([round(at, 3), round(dur, 3)])
    return [r for r in out if r[1] > r[0]]


def hit_ranges(times, dur, gap=LEFT_GAP, every=SAMPLE_EVERY):
    """Hit times merged when at most `gap` s apart -> [{start, end}] (end: last hit + one sample)."""
    out = []
    for t in sorted(times):
        if out and t - out[-1][1] <= gap:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [{"start": round(a, 3), "end": round(min(dur, b + every) if dur > 0 else b + every, 3)}
            for a, b in out]


def left_mark(r):
    return {"mode": "N", "start": r["start"], "end": r["end"], "by": "claude",
            "reason": "possible nudity left in", "note": LEFT_NOTE, "conf": 0.5, "unsure": True}


# ---- pure: report ----

def gather_needs(lists):
    """Lines from several needs lists in order, each once."""
    out = []
    for lines in lists:
        for line in lines or []:
            if isinstance(line, str) and line.strip() and line not in out:
                out.append(line)
    return out


def mark_counts(marks):
    counts = {}
    for m in marks:
        if isinstance(m, dict) and isinstance(m.get("mode"), str):
            counts[m["mode"]] = counts.get(m["mode"], 0) + 1
    return dict(sorted(counts.items()))


def report_summary(counts, mutes, needs):
    marks = ", ".join("%s %d" % kv for kv in counts.items()) or "none"
    return ("ready: marks %s; mutes %d checked, %d still heard; %d needs"
            % (marks, mutes.get("checked", 0), len(mutes.get("unsure") or []), len(needs)))


# ---- step outputs ----

def _steps(kind):
    return STEPS.get(kind, cl.CLEAN_STEPS)


def _output(projdir, kind, step_id):
    step = next(s for s in _steps(kind) if s.id == step_id)
    data = ss._read_json(cl.out_path(projdir, step))
    if not isinstance(data, dict):
        raise cl.Invalid(["no recorded output from step %s" % step_id])
    return data


def _draft(projdir, req):
    """(draft output, container path of the draft)."""
    d = _output(projdir, req.get("kind"), "draft")
    if not sd._text(d.get("name")):
        raise cl.Invalid(["draft step recorded no draft name"])
    return d, sd.DRAFT_DIR + "/" + d["name"]


# ---- container calls (patched in tests) ----

def verify_argv(draft, ranges, out):
    cp = sd.claude_step.container_path
    return ["docker", "exec", ss.EDITOR, "nice", "-n", "19", "python3", VERIFY_SCRIPT, draft,
            cp(ranges), cp(out)]


def heard_words(projdir, draft, windows):
    """Whisper words [{w, t0, t1, p}] of the draft over the windows (cached in scratch)."""
    return sw._whisper_words(projdir, draft, windows, "verify-words")


def loudness(projdir, draft, ranges):
    """dBFS (None = silent) of the draft inside each range, in order (cached in scratch)."""
    rfile = ss._scratch(projdir, "verify-rms-ranges.json")
    out = ss._scratch(projdir, "verify-rms.json")
    ss._write_json(rfile, ranges)
    data = sd._cached_run(projdir, "verify-rms", {"movie": draft, "ranges": ranges},
                          verify_argv(draft, rfile, out), RMS_TIMEOUT, "verify_draft.py", out,
                          lambda d: isinstance(d, list) and len(d) == len(ranges))
    return [r.get("db") if isinstance(r, dict) else None for r in data]


def _scan(projdir, name, movie, ranges, step):
    out = ss._scratch(projdir, name + "-hits.json")
    argv = sd.nude_scan_argv(movie, ranges, out) + [str(step), str(NUDE_THR)]
    data = sd._cached_run(projdir, name, {"movie": movie, "ranges": ranges, "step": step},
                          argv, SCAN_TIMEOUT, "nude_scan.py", out,
                          lambda d: isinstance(d, dict) and isinstance(d.get("hits"), list))
    return [h for h in data["hits"] if isinstance(h, dict) and sd._num(h.get("t"))]


def picture_hits(projdir, draft, ranges, step):
    """Times where nude_scan.py fires on the draft inside the ranges (sample every `step`
    frames). The detector reads frames in memory: no frame file is written."""
    return [h["t"] for h in _scan(projdir, "verify-picture", draft, ranges, step)]


def movie_hits(projdir, movie, ranges, step):
    """nude_scan.py hits [{t, d:[{c, s, b}]}] on the original movie (real boxes, pixels)."""
    return _scan(projdir, "verify-fix", movie, ranges, step)


def grab_frames(movie, times, folder, prefix, width):
    """Save one JPEG per time (container ffmpeg, nice 19) in folder (inside scratch).

    Returns [{t, file}] for the frames written."""
    os.makedirs(folder, exist_ok=True)
    out = []
    for t in times:
        path = os.path.join(folder, "%s-%09.3f.jpg" % (prefix, t))
        try:
            r = subprocess.run(["docker", "exec", ss.EDITOR, "nice", "-n", "19", "ffmpeg",
                                "-v", "error", "-nostdin", "-ss", "%.3f" % t, "-i", movie,
                                "-frames:v", "1", "-vf", "scale=%d:-2" % width, "-q:v", "3",
                                "-y", claude_step.container_path(path)],
                               capture_output=True, timeout=FRAME_TIMEOUT)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0 and os.path.isfile(path):
            out.append({"t": t, "file": path})
    return out


def ask_blurfix(projdir, mode, m, frames, lo, hi):
    """Claude's checked answer (prompts/blurfix.md) for one mark, or None if it failed."""
    folder = os.path.join(projdir, "scratch", BLURFIX, m["id"])
    os.makedirs(folder, exist_ok=True)
    inp = os.path.join(folder, mode + "-frames.json")
    with open(inp, "w", encoding="utf-8") as f:
        json.dump({"frames": frames}, f)
    try:
        data = claude_step.ask("blurfix", {"mode": mode, "mark_id": m["id"], "input_file": inp,
                                           "lo": "%.2f" % lo, "hi": "%.2f" % hi},
                               os.path.join(folder, mode + ".json"), timeout=CLAUDE_TIMEOUT,
                               projdir=projdir)
    except (cl.Invalid, OSError, subprocess.SubprocessError):
        return None
    return None if claude_step.BLURFIX_CHECKS[mode](data, lo, hi) else data


def movie_info(movie):
    """(width, height, fps, duration) of the original movie."""
    p = sd.probe(movie)
    return p["w"], p["h"], sd._ratio(p["fps"], 25.0), p["dur"]


def draft_info(draft):
    """(fps, duration) of the draft."""
    p = sd.probe(draft)
    return sd._ratio(p["fps"], 25.0), p["dur"]


def rescan_hits(projdir, draft, ranges, step):
    """Times nude_scan.py fires on the draft in the ranges (the whole-draft rescan)."""
    return [h["t"] for h in _scan(projdir, "verify-rescan", draft, ranges, step)]


def vit_scores(projdir, draft):
    """[[t, score]] of scan2.py (ViT, same preprocessing as the scan2 step) over the whole
    draft at 2 frames/s; frames are read in memory only."""
    out = ss._scratch(projdir, "verify-vit.json")
    fps = 1.0 / SAMPLE_EVERY
    data = sd._cached_run(projdir, "verify-vit", {"movie": draft, "fps": fps},
                          ss.scan2_argv(draft, out, fps, VIT_THR), SCAN_TIMEOUT, "scan2.py",
                          out, lambda d: ss._scan2_done(d, draft, fps))
    return [(t, sc) for t, sc in data["scores"]]


# ---- impls ----

def _set_unsure(root, slug, ids):
    ids = set(ids)
    if not ids:
        return

    def fn(marks):
        for m in marks:
            if isinstance(m, dict) and m.get("id") in ids and m.get("unsure") is not True:
                m["unsure"] = True
        return marks
    projects.update_marks(root, slug, fn)


S_NOTE = "swear may still be heard"


def still_heard_mark(m):
    """S mark the brief asks for at a mute that is still heard after the one widen."""
    return {"mode": "S", "start": m["start"], "end": m["end"], "by": "claude",
            "reason": S_NOTE, "note": S_NOTE, "conf": 0.5, "unsure": True}


def _flag_mutes(root, slug, marks):
    """unsure: true on each mute and one S mark at it (not added twice), one locked write."""
    if not marks:
        return
    ids = {m["id"] for m in marks}

    def fn(cur):
        have = {(x.get("start"), x.get("end")) for x in cur
                if isinstance(x, dict) and x.get("mode") == "S" and x.get("by") == "claude"}
        for x in cur:
            if isinstance(x, dict) and x.get("id") in ids and x.get("unsure") is not True:
                x["unsure"] = True
        for m in marks:
            if (m["start"], m["end"]) not in have:
                cur.append(dict(still_heard_mark(m), id=projects._new_id()))
                have.add((m["start"], m["end"]))
        return cur
    projects.update_marks(root, slug, fn)


def _widen_marks(root, slug, spans):
    """Widen each mark id whose span is still the recorded one (Ed may have moved it)."""
    def fn(marks):
        for m in marks:
            if isinstance(m, dict) and m.get("id") in spans:
                old = spans[m["id"]]
                if _span(m) == (old["start"], old["end"]):
                    m.update(widen(m))
        return marks
    projects.update_marks(root, slug, fn)


def _ensure_ids(root, slug):
    """Give id-less marks (e.g. new ones Ed drew) an id; no write when all have one."""
    projects.update_marks(root, slug, lambda marks: marks)


def verify_mutes_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    d, draft = _draft(projdir, req)
    _ensure_ids(root, slug)
    proj = projects.load(root, slug)
    marks = _marks(proj, "M")
    state_path = ss._scratch(projdir, STATE)
    state = ss._read_json(state_path)
    if not isinstance(state, dict):
        state = {"widened": {}, "draft": None}
    widened = state.get("widened") or {}
    attempt = 2 if widened else 1
    base = {"ok": True, "draft": d["name"], "attempt": attempt, "widened": sorted(widened)}
    if not marks:
        return dict(base, checked=0, passed=0, failed=[], unsure=[], results=[], needs=[],
                    summary="no mutes to check")
    if widened and state.get("draft") == d["name"]:
        # widened, but the draft was not made again yet: the rerun is still to come
        return dict(base, attempt=1, rerun=True, checked=0, passed=0, failed=[], unsure=[],
                    results=[], needs=[], summary="mutes widened, draft to be made again")
    ticked = sw.W.ticked_words(sw._profile(req))
    words = heard_words(projdir, draft, mute_windows(marks)) if ticked else []
    dbs = loudness(projdir, draft, [[m["start"], m["end"]] for m in marks])
    results = mute_results(marks, heard(words, ticked), dbs)
    to_widen, flag = plan_mutes(results, widened, can_rerun=not widened)
    if to_widen:
        spans = {m["id"]: {"start": m["start"], "end": m["end"]} for m in marks
                 if m["id"] in to_widen}
        ss._write_json(state_path, {"widened": spans, "draft": d["name"]})
        _widen_marks(root, slug, spans)
        # verify_picture asks for the one rerun that covers both (ruling R29)
        failed = [r["id"] for r in results if not r["ok"]]
        return dict(base, widened=sorted(spans), rerun=True, checked=len(results),
                    passed=len(results) - len(failed), failed=failed, unsure=[],
                    results=results, needs=[],
                    summary="%d mutes still heard, widened by %g s: %s"
                            % (len(to_widen), WIDEN, ", ".join(to_widen)))
    by_id = {m["id"]: m for m in marks}
    _flag_mutes(root, slug, [by_id[i] for i in flag])
    needs = ["Swear still heard at %s" % sd.mmss(by_id[i]["start"]) for i in flag]
    ss.add_needs(root, slug, needs)
    failed = [r["id"] for r in results if not r["ok"]]
    return dict(base, checked=len(results), passed=len(results) - len(failed), failed=failed,
                unsure=flag, results=results, needs=needs,
                summary="%d mutes checked, %d failed" % (len(results), len(failed)))


def _fix_blurs(projdir, req, proj, draft, marks, misses):
    """Patch each missed Claude blur once (rulings R27, R28): detector boxes from the
    original movie plus Claude's boxes from saved original and draft frames."""
    movie = sd._movie(req, proj)
    W0, H0, fps, dur = movie_info(movie)
    step = max(1, int(round(fps * SAMPLE_EVERY)))
    ranges = sd._merged([[max(0.0, x["t"] - PAD), x["t1"] + PAD] for x in misses])
    hits = movie_hits(projdir, movie, ranges, step)
    by_id = {m["id"]: m for m in marks}
    patches = {}
    for x in misses:
        m = by_id[x["id"]]
        lo, hi = max(0.0, x["t"] - PAD), x["t1"] + PAD
        kid = max([q.get("id") or 0 for q in m.get("pts") or [] if isinstance(q, dict)] + [-1]) + 1
        new = box_keyframes(hits, W0, H0, lo, hi, kid)
        folder = os.path.join(projdir, "scratch", BLURFIX, m["id"])
        times = sample_times(lo, hi)
        frames = ([dict(f, kind="original") for f in grab_frames(movie, times, folder, "orig",
                                                                 ORIG_W)]
                  + [dict(f, kind="draft") for f in grab_frames(draft, times, folder, "draft",
                                                                sd.DRAFT_W)])
        ans = ask_blurfix(projdir, "boxes", m, frames, m["start"], m["end"]) if frames else None
        new += claude_keyframes((ans or {}).get("boxes") or [], kid + 1)
        patches[m["id"]] = {"span": [m["start"], m["end"]],
                            "patch": fix_patch(m, x, new, dur),
                            "claude": None if ans is None else len(ans["boxes"])}
    return patches


def _confirm(projdir, draft, m, miss):
    """Ask Claude whether the blur still shows in the draft frames at the miss."""
    lo, hi = max(0.0, miss["t"] - PAD), miss["t1"] + PAD
    folder = os.path.join(projdir, "scratch", BLURFIX, m["id"])
    frames = [dict(f, kind="draft") for f in grab_frames(draft, sample_times(lo, hi), folder,
                                                         "draft", sd.DRAFT_W)]
    ans = ask_blurfix(projdir, "still_shows", m, frames, m["start"], m["end"]) if frames else None
    return confirmed(miss, ans)


def _apply_fixes(root, slug, patches):
    def fn(marks):
        for m in marks:
            p = patches.get(m.get("id")) if isinstance(m, dict) else None
            if p and fixable(m) and list(_span(m) or ()) == p["span"]:
                m.update(p["patch"])
        return marks
    projects.update_marks(root, slug, fn)


def verify_picture_impl(projdir, req):
    try:
        return _verify_picture(projdir, req)
    finally:  # frames never outlive the step
        shutil.rmtree(os.path.join(projdir, "scratch", BLURFIX), ignore_errors=True)


def _verify_picture(projdir, req):
    root, slug = req["root"], req["slug"]
    d, draft = _draft(projdir, req)
    _ensure_ids(root, slug)
    proj = projects.load(root, slug)
    marks = _marks(proj, "B")
    state_path = ss._scratch(projdir, PIC_STATE)
    state = ss._read_json(state_path)
    fixed = (state.get("fixed") if isinstance(state, dict) else None) or {}
    base = {"ok": True, "draft": d["name"], "fixed": sorted(fixed)}
    keys, why = [], []
    mstep = next(s for s in _steps(req.get("kind")) if s.id == "verify_mutes")
    mutes = ss._read_json(cl.out_path(projdir, mstep)) or {}
    if mutes.get("rerun") is True:  # one rerun covers both steps (ruling R29)
        keys.append("verify_mutes")
        why.append(str(mutes.get("summary") or "mutes widened"))
    fps, dur = draft_info(draft)
    step = max(1, int(round(fps * SAMPLE_EVERY)))
    misses = []
    if marks and fixed and state.get("draft") == d["name"]:
        # patched, but the draft was not made again yet (stopped before the rerun)
        keys.append("verify_picture")
        why.append("blurs patched: %s" % ", ".join(sorted(fixed)))
    elif marks:
        ranges = sd._merged([list(_span(m)) for m in marks])
        misses = blur_misses(marks, picture_hits(projdir, draft, ranges, step))
        by_id = {m["id"]: m for m in marks}
        to_fix = [x for x in misses if not fixed and fixable(by_id[x["id"]])]
        if to_fix:
            patches = _fix_blurs(projdir, req, proj, draft, marks, to_fix)
            ss._write_json(state_path, {"fixed": patches, "draft": d["name"]})
            _apply_fixes(root, slug, patches)
            keys.append("verify_picture")
            why.append("%d blurs still showed, patched: %s"
                       % (len(to_fix), ", ".join(x["id"] for x in to_fix)))
    if keys:
        raise cl.Rerun("draft", "; ".join(why), keys=keys)
    by_id = {m["id"]: m for m in marks}
    flagged = []
    for x in misses:  # the detector fires: flag only where Claude confirms (or cannot answer)
        t = _confirm(projdir, draft, by_id[x["id"]], x)
        if t is not None:
            flagged.append({"id": x["id"], "t": t})
    _set_unsure(root, slug, [f["id"] for f in flagged])
    left = _rescan(projdir, proj, draft, step, dur)
    _add_left_marks(root, slug, left)
    needs = (["Blur may miss at %s" % sd.mmss(f["t"]) for f in flagged]
             + [LEFT_NEED % sd.mmss(r["start"]) for r in left])
    ss.add_needs(root, slug, needs)
    return dict(base, checked=len(marks), step=step, flagged=flagged, needs=needs,
                cleared=len(misses) - len(flagged), left=left,
                summary="%d blurs checked, %d fixed, %d may miss; %d possible nudity left in"
                        % (len(marks), len(fixed), len(flagged), len(left)))


def _rescan(projdir, proj, draft, step, dur):
    """Whole-draft rescan (brief, ruling R29) outside C and B ranges: hit ranges [{start, end}]."""
    excluded = sd._merged([list(_span(m)) for m in proj.get("marks") or []
                           if isinstance(m, dict) and m.get("mode") in ("C", "B") and _span(m)])
    ranges = outside(excluded, dur)
    if not ranges:
        return []
    times = rescan_hits(projdir, draft, ranges, step)
    times += [t for t, sc in vit_scores(projdir, draft) if sc >= VIT_THR]
    times = [t for t in times if not any(a <= t <= b for a, b in excluded)]
    return hit_ranges(times, dur)


def _add_left_marks(root, slug, left):
    """One N mark per range left in (one locked write; a range already marked is not added again)."""
    if not left:
        return

    def fn(cur):
        have = {(x.get("start"), x.get("end")) for x in cur
                if isinstance(x, dict) and x.get("mode") == "N" and x.get("by") == "claude"}
        for r in left:
            if (r["start"], r["end"]) not in have:
                cur.append(dict(left_mark(r), id=projects._new_id()))
                have.add((r["start"], r["end"]))
        return cur
    projects.update_marks(root, slug, fn)


def _made(path):
    try:
        ts = os.path.getmtime(path)
    except OSError:
        ts = None
    dt = (datetime.datetime.fromtimestamp(ts, datetime.timezone.utc) if ts is not None
          else datetime.datetime.now(datetime.timezone.utc))
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def report_impl(projdir, req):
    root, slug, kind = req["root"], req["slug"], req.get("kind")
    lists = []
    for step in _steps(kind):
        if step.id == "report":
            break
        data = ss._read_json(cl.out_path(projdir, step))
        if isinstance(data, dict) and isinstance(data.get("needs"), list):
            lists.append(data["needs"])
    proj = projects.load(root, slug)
    lists.append((proj.get("job") or {}).get("needs"))
    needs = gather_needs(lists)
    ss.add_needs(root, slug, needs)
    d, _ = _draft(projdir, req)
    entry = {"n": d["n"], "file": sd.DRAFT_DIR + "/" + d["name"],
             "made_at": _made(d["draft"]), "from_rev": d.get("rev", 0),
             "name": d["name"], "path": d["draft"]}  # spec keys + name/path (ruling R29)
    projects.add_draft(root, slug, entry)
    counts = mark_counts(projects.load(root, slug).get("marks") or [])
    mutes = _output(projdir, kind, "verify_mutes")
    summary = report_summary(counts, mutes, needs)
    projects.job_update(root, slug, state="ready", step="report", log=summary)
    return {"ok": True, "draft": d["name"], "n": d["n"], "counts": counts,
            "mutes": {"checked": mutes.get("checked", 0), "failed": mutes.get("failed") or [],
                      "unsure": mutes.get("unsure") or []},
            "needs": needs, "summary": summary}


# ---- validators ----

def _ids(v):
    return isinstance(v, list) and all(sd._text(i) for i in v)


def validate_verify_mutes(data, projdir):
    e = sd._ok(data)
    if e:
        return e
    res = data.get("results")
    if not isinstance(res, list):
        return ["results must be a list"]
    for k in ("failed", "widened", "unsure"):
        if not _ids(data.get(k)):
            e.append("%s must be a list of mark ids" % k)
    if e:
        return e
    for i, r in enumerate(res):
        if not (isinstance(r, dict) and sd._text(r.get("id")) and sd._num(r.get("start"))
                and sd._num(r.get("end")) and isinstance(r.get("heard"), list)
                and (r.get("db") is None or sd._num(r.get("db")))
                and isinstance(r.get("ok"), bool)):
            e.append("result %d needs {id, start, end, heard, db, ok}" % i)
    if e:
        return e
    ids = [r["id"] for r in res]
    if len(set(ids)) != len(ids):
        e.append("each mute must have exactly one result")
    if data.get("checked") != len(res):
        e.append("checked must equal the number of results")
    failed = [r["id"] for r in res if not r["ok"]]
    if data["failed"] != failed:
        e.append("failed must list every result that is not ok")
    if data.get("passed") != len(res) - len(failed):
        e.append("passed must be checked minus failed")
    if data.get("rerun") is True:
        if data["unsure"] or not data["widened"]:
            e.append("a pending rerun has widened mutes and none flagged yet")
    elif data["unsure"] != failed:
        e.append("every failed mute must be flagged unsure")
    if data.get("attempt") not in (1, 2):
        e.append("attempt must be 1 or 2")
    return e + sd._needs_errors(data)


def validate_verify_picture(data, projdir):
    e = sd._ok(data)
    if e:
        return e
    if not (isinstance(data.get("checked"), int) and data["checked"] >= 0):
        e.append("checked must be a count")
    fl = data.get("flagged")
    if not (isinstance(fl, list) and all(isinstance(f, dict) and sd._text(f.get("id"))
                                         and sd._num(f.get("t")) for f in fl)):
        return e + ["flagged must be [{id, t}]"]
    if len(fl) > (data.get("checked") or 0):
        e.append("more blurs flagged than checked")
    if not _ids(data.get("fixed")):
        e.append("fixed must be a list of mark ids")
    left = data.get("left", [])
    if not (isinstance(left, list) and all(isinstance(r, dict) and sd._num(r.get("start"))
                                           and sd._num(r.get("end")) for r in left)):
        e.append("left must be [{start, end}]")
    return e + sd._needs_errors(data)


def validate_report(data, projdir):
    e = sd._ok(data)
    if e:
        return e
    if not (sd._text(data.get("draft")) and isinstance(data.get("counts"), dict)):
        return ["report needs {draft, counts}"]
    if not (isinstance(data.get("needs"), list) and all(sd._text(n) for n in data["needs"])):
        e.append("needs must be a list of strings")
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
    slug = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
    try:
        drafts = projects.load(root, slug).get("drafts") or []
    except (OSError, ValueError) as x:
        return e + ["cannot read project: %s" % x]
    if not any(isinstance(x, dict) and x.get("name") == data["draft"] for x in drafts):
        e.append("draft %s is not in the project's drafts" % data["draft"])
    return e


IMPLS = {"verify_mutes": verify_mutes_impl, "verify_picture": verify_picture_impl,
         "report": report_impl}
VALIDATORS = {"verify_mutes": validate_verify_mutes, "verify_picture": validate_verify_picture,
              "report": validate_report}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn)
