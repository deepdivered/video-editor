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
        -50 dBFS (verify_draft.py); an M mark with gain_db (lowered, not
        silenced; rulings R32, R33) is checked by Whisper only and never
        widened: a failure is flagged at once. Every mark gets its own result; repeats
        are never merged. Only Claude's own untouched mutes are widened (ruling
        R30); Ed's or touched ones that fail get the S mark and need at once,
        without unsure on Ed's mark. Failed Claude mutes are widened by 0.15 s
        each side, once
        (scratch/verify-mutes-state.json remembers which), and the output says
        rerun: true; verify_picture then raises the one Rerun("draft") that
        covers both steps (ruling R29), so the draft re-renders as a new N. A
        mark that fails again, or fails when the one rerun is used, stays as
        it is with unsure: true, an S mark "swear may still be heard", reason "Swear word: still heard in draft" (by
        claude, unsure; not added twice) and the need "Swear still heard at
        m:ss". Whether the rerun was done is read from steps/reruns.json (the
        draft may come back under the same name); a resumed step before the
        rerun re-applies the widen (idempotent). A draft with no sound gets
        the need NO_SOUND and no Whisper.
        Loose swears (ruling R34): Whisper also re-hears the draft over each
        of the words step's subtitle-estimate rows +-2 s (one call with the
        mute windows). A ticked form heard there (p >= 0.3) that overlaps no
        M or C mark gets a new M mark (by claude, unsure, reason "Swear word:
        detector hit", words.mutes margins) once, recorded in the state file and
        re-applied on resume, sharing the widen's rerun; heard outside any
        mute again, or when the rerun is used, it gets the S mark and the
        need "Swear still heard at m:ss". Output {ok, draft, checked,
        passed, failed, widened, added, loose:[{start, end}], unsure,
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
        only). Both sets of boxes become keyframes of a NEW B mark over the
        missed span only (detector: auto_blur's pad baked in; Claude's boxes
        as given, one id per shape), so they do not hold over the whole
        parent; the parent's shapes in
        the missed span grow 25%, the mark is extended 0.3 s each side
        (clamped to the movie), under the lock (one rev bump), only if Ed has
        not moved it. scratch/verify-picture-state.json records the fix; a
        resumed step re-applies it (idempotent) until reruns.json shows the
        verify_picture rerun done. Ed's or touched marks are never patched. A fix and/or verify_mutes' rerun:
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
        hits inside C/B dropped; hits <= 5 s apart form one range (ruling
        R36), each a new N mark (by claude, unsure, note "possible nudity
        left in, check"; one locked write) and a need ("Possible nudity left
        in m:ss–m:ss: check", or "... at m:ss ..." for 1 s or less). A range
        overlapping an N mark, or one the job marked before (project left_ranges, kept when Ed deletes the
        mark), gets no new mark, and a deleted one no need.
        No fix and no Claude check for these. Output {ok, draft, checked,
        step, fixed:[ids], flagged:[{id, t}], cleared, left:[{start, end}],
        needs}: times only.
report  Gathers needs from every earlier step output (ruling R16) and the
        project's job.needs, de-duplicated, less any line a step lists in
        needs_cleared (the words step's self-alignment clears the subs
        step's ALIGN_NEED, ruling R34), written with projects.add_needs;
        appends {n, file, made_at, from_rev} (spec; file is the container
        path server.py plays) plus name and path to project drafts[] once per
        name (projects.add_draft, no rev bump); sets job state 'ready' with a
        one-line summary (marks by mode, mutes, needs). Safe to run again.
"""
import datetime
import json
import os
import re
import shutil
import subprocess

import draft as draft_naming  # tools/draft.py: safe_title (pure naming)
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import reasons
from jobrun import steps_draft as sd
from jobrun import steps_scene as ss
from jobrun import steps_words as sw
from jobrun import voice
from jobrun import words as W

projects = ss.projects

VERIFY_SCRIPT = os.environ.get("JOB_VERIFY_DRAFT", "/work/tools/verify_draft.py")

PAD = 0.5            # s each side of a mute that Whisper re-hears
P_HEARD = 0.3        # a ticked form heard at this probability or more fails the mute
DB_MAX = -50.0       # dBFS: a mute louder than this fails
WIDEN = 0.15         # s added each side of a failed mute (once)
EST_PAD = 2.0        # s each side of a subtitle-estimate word that Whisper re-hears (R34)
SAMPLE_EVERY = 0.5   # s between picture samples inside a blur
NUDE_THR = 0.25      # nude_scan.py's threshold (as the blur step)
RUN = 2              # consecutive firing samples that flag a blur
VIT_THR = 0.6        # ViT (scan2.py) score that counts as a hit, as the scan2 step
LEFT_GAP = 5.0       # s: rescan hits this close form one range (ruling R36)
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
STEPS = {"clean": cl.CLEAN_STEPS, "notes": cl.NOTES_STEPS,
         "lucky": cl.LUCKY_STEPS, "apply": cl.APPLY_STEPS}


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


def in_voice(m, ranges):
    """True when the mute took out voices only (a range of voice.make_bed covers it): music and
    effects still play there, so its loudness says nothing."""
    a, b = _span(m)
    return any(r[0] <= a + 0.001 and r[1] >= b - 0.001 for r in ranges or ())


def mute_results(marks, matches, dbs, db_max=DB_MAX, words=(), voice_ids=()):
    """One result per mark: heard forms overlapping it, its dB (None = silent), ok. Mutes that
    took out voices only (voice_ids) and lowered ones are checked by Whisper only."""
    out = []
    for m, db in zip(marks, dbs):
        a, b = _span(m)
        forms = [h["form"] for h in matches if h["t0"] < b and h["t1"] > a]
        loud = (db is not None and db > db_max and sd.mute_gain(m, words) is None
                and m["id"] not in voice_ids)
        out.append({"id": m["id"], "start": a, "end": b, "heard": forms, "db": db,
                    "ok": not forms and not loud})
    return out


def estimate_windows(rows, pad=EST_PAD):
    """[[wt - pad, wend + pad]] of the words step's subtitle-estimate rows (ruling R34):
    swears Whisper did not hear in the film, placed from the subtitle only."""
    return [[round(max(0.0, r["wt"] - pad), 3), round(r["wend"] + pad, 3)] for r in rows
            if isinstance(r, dict) and r.get("source") == "subtitle-estimate"
            and sd._num(r.get("wt")) and sd._num(r.get("wend"))]


def loose_swears(matches, marks, windows):
    """Heard matches inside a window that overlap no M or C mark: swears the draft still
    plays. Overlapping matches count once."""
    out = []
    for h in sorted(matches, key=lambda h: h["t0"]):
        if not any(h["t0"] < b and h["t1"] > a for a, b in windows):
            continue
        if any(h["t0"] < _span(m)[1] and h["t1"] > _span(m)[0] for m in marks):
            continue
        if out and h["t0"] < out[-1]["t1"]:
            continue
        out.append(h)
    return out


def loose_mute(h):
    """The M mark for a heard-but-unmuted swear (words.mutes margins), unsure."""
    return {"mode": "M", "start": round(max(0.0, h["t0"] - W.PRE), 3),
            "end": round(h["t1"] + W.POST, 3), "by": "claude", "reason": ss.SWEAR_REASON,
            "conf": 0.5, "unsure": True, "note": h["form"]}


def widen(m, pad=WIDEN):
    return {"start": round(max(0.0, m["start"] - pad), 3), "end": round(m["end"] + pad, 3)}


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


def fix_patch(m, miss, dur, grow=GROW, extend=EXTEND, near=PAD):
    """{start, end, pts} for a missed blur: the shapes in the missed span (+-near s)
    grown by `grow`, the mark extended `extend` s each side (clamped to 0..dur)."""
    a, b = miss["t"] - near, miss["t1"] + near
    pts = []
    for q in m.get("pts") or []:
        q = dict(q)
        if q.get("w") and sd._num(q.get("t")) and a <= q["t"] <= b:
            q["w"] = round(min(1.0, q["w"] * (1 + grow)), 4)
            q["h"] = round(min(1.0, q["h"] * (1 + grow)), 4)
        pts.append(q)
    end = m["end"] + extend
    return {"start": round(max(0.0, m["start"] - extend), 3),
            "end": round(min(dur, end) if dur > 0 else end, 3), "pts": pts}


def fix_mark(m, lo, hi, new_pts, dur):
    """A new B mark over the missed span only, holding the new keyframes, so the extra
    shapes do not hold over the whole parent mark (blur_frames holds an id's first and
    last keyframe to the mark's edges). None when there are no new keyframes."""
    if not new_pts:
        return None
    return {"id": projects._new_id(), "mode": "B", "start": round(lo, 3),
            "end": round(min(dur, hi) if dur > 0 else hi, 3), "by": "claude",
            "reason": reasons.reason("blur", "check the edges"), "conf": 0.6, "unsure": True,
            "shape": m.get("shape") or "rect", "note": FIX_NOTE % m["id"],
            "pts": sorted(new_pts, key=lambda q: (q["t"], q["id"]))}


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


FIX_NOTE = "added by the draft check to blur %s"
LEFT_NOTE = "possible nudity left in, check"
LEFT_NEED = "Possible nudity left in at %s: check"
LEFT_NEED_RANGE = "Possible nudity left in %s–%s: check"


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


def left_need(r):
    """Needs line for a rescan range: range form when it is longer than 1 s."""
    if r["end"] - r["start"] > 1.0:
        return LEFT_NEED_RANGE % (sd.mmss(r["start"]), sd.mmss(r["end"]))
    return LEFT_NEED % sd.mmss(r["start"])


def ok_left_needs(marks):
    """Needs lines of 'possible nudity left in' N marks Ed has OK'd or marked done."""
    return {left_need(m) for m in marks
            if isinstance(m, dict) and m.get("mode") == "N" and m.get("note") == LEFT_NOTE
            and m.get("status") in ("ok", "done") and _span(m)}


def left_mark(r):
    return {"mode": "N", "start": r["start"], "end": r["end"], "by": "claude",
            "reason": reasons.reason("nudity", "possible nudity left in"), "note": LEFT_NOTE,
            "conf": 0.5, "unsure": True}


# ---- pure: report ----

def gather_needs(lists):
    """Lines from several needs lists in order, each once."""
    out = []
    for lines in lists:
        for line in lines or []:
            if isinstance(line, str) and line.strip() and line not in out:
                out.append(line)
    return out


def not_done_first(needs):
    """"NOT DONE:" lines first (in order), then the rest (in order)."""
    return ([n for n in needs if n.startswith(ss.NOT_DONE)]
            + [n for n in needs if not n.startswith(ss.NOT_DONE)])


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
    if sd._text(d.get("draft")) and not os.path.isfile(d["draft"]):
        # the recorded draft step stays done on resume (shape check), so nothing remakes it
        raise cl.Invalid(["the draft %s is gone, so it cannot be checked: start a new job"
                          % d["name"]])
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
    """(dBFS per range in order, None = silent; True if the draft has no sound at all)."""
    rfile = ss._scratch(projdir, "verify-rms-ranges.json")
    out = ss._scratch(projdir, "verify-rms.json")
    ss._write_json(rfile, ranges)
    data = sd._cached_run(projdir, "verify-rms", {"movie": draft, "ranges": ranges},
                          verify_argv(draft, rfile, out), RMS_TIMEOUT, "verify_draft.py", out,
                          lambda d: isinstance(d, list) and len(d) == len(ranges))
    dbs = [r.get("db") if isinstance(r, dict) else None for r in data]
    return dbs, any(isinstance(r, dict) and r.get("no_audio") for r in data)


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


def vit_scores(projdir, draft, ranges=None):
    """[[t, score]] of scan2.py (ViT, same preprocessing as the scan2 step) over the ranges
    of the draft (the whole draft with none) at 2 frames/s; frames are read in memory only."""
    out = ss._scratch(projdir, "verify-vit.json")
    fps = 1.0 / SAMPLE_EVERY
    ranges = [[round(a, 2), round(b, 2)] for a, b in ranges] if ranges else None
    data = sd._cached_run(projdir, "verify-vit", {"movie": draft, "fps": fps, "ranges": ranges},
                          ss.scan2_argv(draft, out, fps, VIT_THR, ranges), SCAN_TIMEOUT,
                          "scan2.py", out, lambda d: ss._scan2_done(d, draft, fps, ranges))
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
NO_SOUND = "Draft has no sound: mutes could not be checked"


def still_heard_mark(m):
    """S mark the brief asks for at a mute that is still heard after the one widen."""
    return {"mode": "S", "start": m["start"], "end": m["end"], "by": "claude",
            "reason": reasons.reason("word", "still heard in draft"), "note": S_NOTE,
            "conf": 0.5, "unsure": True}


def _flag_mutes(root, slug, marks):
    """One S mark at each mute (not added twice) and unsure: true on Claude's own untouched
    ones, in one locked write. A span without an id (a loose swear) gets the S mark only."""
    if not marks:
        return
    ids = {m["id"] for m in marks if m.get("id")}

    def fn(cur):
        have = {(x.get("start"), x.get("end")) for x in cur
                if isinstance(x, dict) and x.get("mode") == "S" and x.get("by") == "claude"}
        for x in cur:
            if (isinstance(x, dict) and x.get("id") in ids and fixable(x)
                    and x.get("unsure") is not True):
                x["unsure"] = True  # Ed's or touched mutes keep their own state (ruling R30)
        for m in marks:
            if (m["start"], m["end"]) not in have:
                cur.append(dict(still_heard_mark(m), id=projects._new_id()))
                have.add((m["start"], m["end"]))
        return cur
    projects.update_marks(root, slug, fn)


def _add_mutes(root, slug, added):
    """Add each recorded loose-swear mute unless its id or an M mark at its span is there
    (idempotent). Returns the ids of the recorded mutes that are now marks (appended now or
    before); one skipped for another M mark at its span is left out."""
    got = []

    def fn(marks):
        del got[:]
        have = {x.get("id") for x in marks if isinstance(x, dict)}
        spans = {(x.get("start"), x.get("end")) for x in marks
                 if isinstance(x, dict) and x.get("mode") == "M"}
        for a in added:
            if a["id"] in have:
                got.append(a["id"])
            elif (a["start"], a["end"]) not in spans:
                marks.append(dict(a))
                spans.add((a["start"], a["end"]))
                got.append(a["id"])
        return marks
    if added:
        projects.update_marks(root, slug, fn)
    return got


def _estimate_rows(projdir, kind):
    """The words step's mute rows (clean job only; [] when there is none)."""
    if not any(s.id == "words" for s in _steps(kind)):
        return []
    try:
        rows = _output(projdir, kind, "words").get("mutes")
    except cl.Invalid:
        return []
    return rows if isinstance(rows, list) else []


def _widen_marks(root, slug, spans):
    """Widen each recorded mark still at its recorded span and still Claude's own untouched
    mark (idempotent: a widened mark no longer matches)."""
    def fn(marks):
        for m in marks:
            if isinstance(m, dict) and m.get("id") in spans and fixable(m):
                old = spans[m["id"]]
                if _span(m) == (old["start"], old["end"]):
                    m.update(widen(m))
                    if old.get("full"):
                        m[voice.FULL] = True
        return marks
    projects.update_marks(root, slug, fn)


def _ensure_ids(root, slug):
    """Give id-less marks (e.g. new ones Ed drew) an id; no write when all have one."""
    projects.update_marks(root, slug, lambda marks: marks)


def _rerun_used(projdir, key):
    """Has this run already re-rendered the draft for `key`? (the runner's steps/reruns.json)"""
    r = ss._read_json(os.path.join(projdir, "steps", "reruns.json"))
    return isinstance(r, dict) and isinstance(r.get(key), int) and r[key] >= 1


def verify_mutes_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    d, draft = _draft(projdir, req)
    _ensure_ids(root, slug)
    proj = projects.load(root, slug)
    marks = _marks(proj, "M")
    est = estimate_windows(_estimate_rows(projdir, req.get("kind")))
    state_path = ss._scratch(projdir, STATE)
    state = ss._read_json(state_path)
    state = state if isinstance(state, dict) else {}
    widened = state.get("widened") or {}
    added = state.get("added") or []
    used = _rerun_used(projdir, "verify_mutes")
    base = {"ok": True, "draft": d["name"], "attempt": 2 if used else 1,
            "widened": sorted(widened), "added": [a["id"] for a in added], "loose": []}
    if not marks and not est:
        return dict(base, checked=0, passed=0, failed=[], unsure=[], results=[], needs=[],
                    summary="no mutes to check")
    if (widened or added) and not used:
        # changed before a stop, the rerun not done yet: make sure the change is in, ask again
        _widen_marks(root, slug, widened)
        got = _add_mutes(root, slug, added)
        if widened or got:
            return dict(base, added=got, rerun=True, checked=0, passed=0, failed=[],
                        unsure=[], results=[], needs=[],
                        summary="mutes widened or added, draft to be made again")
        added, base["added"] = [], []  # nothing was added: check as a first pass
    dbs, silent = (loudness(projdir, draft, [[m["start"], m["end"]] for m in marks])
                   if marks else ([], False))
    ticked = sw.W.ticked_words(sw._profile(req))
    windows = [list(w) for w in sd._merged(mute_windows(marks) + est)]
    words = heard_words(projdir, draft, windows) if ticked and not silent else []
    found = proj.get("words") if isinstance(proj.get("words"), list) else []
    matches = heard(words, ticked)
    voiced = {m["id"] for m in marks if in_voice(m, d.get("voice"))}
    results = mute_results(marks, matches, dbs, words=found, voice_ids=voiced)
    # a ticked word heard near a subtitle-only swear but under no M/C mark (ruling R34)
    loose = loose_swears(matches, marks + _marks(proj, "C"), est)
    by_id = {m["id"]: m for m in marks}
    failed = [r["id"] for r in results if not r["ok"]]
    first = not (widened or added or used)
    # only Claude's own untouched mutes are widened, once (ruling R30); the rest flag at once
    # a lowered (gain_db) mute is never widened: flag it at once (S mark + need)
    to_widen = ([i for i in failed if fixable(by_id[i]) and sd.mute_gain(by_id[i], found) is None]
                if first else [])
    to_add = [dict(loose_mute(h), id=projects._new_id()) for h in loose] if first else []
    flag = [i for i in failed if i not in to_widen]
    still = [] if to_add else [{"start": loose_mute(h)["start"], "end": loose_mute(h)["end"]}
                               for h in loose]
    _flag_mutes(root, slug, [by_id[i] for i in flag] + still)
    needs = ["Swear still heard at %s" % sd.mmss(m["start"])
             for m in [by_id[i] for i in flag] + still]
    if silent:
        needs.append(NO_SOUND)
    ss.add_needs(root, slug, needs)
    out = dict(base, checked=len(results), passed=len(results) - len(failed), failed=failed,
               unsure=flag, results=results, needs=needs,
               loose=[{"start": loose_mute(h)["start"], "end": loose_mute(h)["end"]}
                      for h in loose])
    if to_widen or to_add:
        # a word still heard after its voice was taken out: that mute goes fully silent
        spans = {i: dict({"start": by_id[i]["start"], "end": by_id[i]["end"]},
                         **({"full": True} if i in voiced else {})) for i in to_widen}
        ss._write_json(state_path, {"widened": spans, "added": to_add, "draft": d["name"]})
        _widen_marks(root, slug, spans)
        got = _add_mutes(root, slug, to_add)
        to_add = [a for a in to_add if a["id"] in got]
    if to_widen or to_add:
        # verify_picture asks for the one rerun that covers both (ruling R29)
        why = []
        if to_widen:
            why.append("%d mutes still heard, widened by %g s: %s"
                       % (len(to_widen), WIDEN, ", ".join(to_widen)))
        if to_add:
            why.append("%d swears heard outside any mute, muted at %s"
                       % (len(to_add), ", ".join(sd.mmss(a["start"]) for a in to_add)))
        return dict(out, widened=sorted(spans), added=got, rerun=True,
                    summary="; ".join(why))
    return dict(out, summary="%d mutes checked, %d failed%s" % (
        len(results), len(failed),
        ", %d swears heard outside any mute" % len(loose) if loose else ""))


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
        new = box_keyframes(hits, W0, H0, lo, hi, 0)
        folder = os.path.join(projdir, "scratch", BLURFIX, m["id"])
        times = sample_times(lo, hi)
        frames = ([dict(f, kind="original") for f in grab_frames(movie, times, folder, "orig",
                                                                 ORIG_W)]
                  + [dict(f, kind="draft") for f in grab_frames(draft, times, folder, "draft",
                                                                sd.DRAFT_W)])
        ans = ask_blurfix(projdir, "boxes", m, frames, m["start"], m["end"]) if frames else None
        new += claude_keyframes((ans or {}).get("boxes") or [], 1)
        patches[m["id"]] = {"span": [m["start"], m["end"]],
                            "patch": fix_patch(m, x, dur),
                            "add": fix_mark(m, lo, hi, new, dur),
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
    """Apply recorded fixes (idempotent: a patched mark no longer has its recorded span, an
    added mark is not added twice). Only Claude's own untouched marks are changed."""
    def fn(marks):
        ids = {m.get("id") for m in marks if isinstance(m, dict)}
        for m in list(marks):
            p = patches.get(m.get("id")) if isinstance(m, dict) else None
            if not (p and fixable(m)):
                continue
            if list(_span(m) or ()) == p["span"]:
                m.update(p["patch"])
            add = p.get("add")
            if add and add["id"] not in ids:
                marks.append(dict(add))
                ids.add(add["id"])
        return marks
    projects.update_marks(root, slug, fn)


def _clear_frames(projdir, req):
    """Delete scratch/blurfix (frames never outlive the step); a failed delete is logged."""
    folder = os.path.join(projdir, "scratch", BLURFIX)
    if not os.path.exists(folder):
        return
    try:
        shutil.rmtree(folder)
    except OSError as e:
        projects.job_update(req["root"], req["slug"],
                            log="verify_picture: could not delete scratch/%s: %s" % (BLURFIX, e))


def verify_picture_impl(projdir, req):
    _clear_frames(projdir, req)  # left over from a stopped run
    try:
        return _verify_picture(projdir, req)
    finally:
        _clear_frames(projdir, req)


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
    if mutes.get("rerun") is True and not _rerun_used(projdir, "verify_mutes"):
        # one rerun covers both steps (ruling R29)
        keys.append("verify_mutes")
        why.append(str(mutes.get("summary") or "mutes widened"))
    fps, dur = draft_info(draft)
    step = max(1, int(round(fps * SAMPLE_EVERY)))
    misses = []
    used = _rerun_used(projdir, "verify_picture")
    if marks and fixed and not used:
        # patched before a stop, the rerun not done yet: make sure the fix is in, ask again
        _apply_fixes(root, slug, fixed)
        keys.append("verify_picture")
        why.append("blurs patched: %s" % ", ".join(sorted(fixed)))
    elif marks:
        ranges = sd._merged([list(_span(m)) for m in marks])
        misses = blur_misses(marks, picture_hits(projdir, draft, ranges, step))
        by_id = {m["id"]: m for m in marks}
        to_fix = [x for x in misses if not (fixed or used) and fixable(by_id[x["id"]])]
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
    found, cache = _rescan(projdir, proj, draft, step, dur, req, d.get("pic_marks"))
    left = _add_left_marks(root, slug, found)
    needs = (["Blur may miss at %s" % sd.mmss(f["t"]) for f in flagged]
             + [left_need(r) for r in left])
    ss.add_needs(root, slug, needs)
    result = dict(base, checked=len(marks), step=step, flagged=flagged, needs=needs,
                  cleared=len(misses) - len(flagged), left=left,
                  summary="%d blurs checked, %d fixed, %d may miss; %d possible nudity left in"
                          % (len(marks), len(fixed), len(flagged), len(left)))
    _save_rescan_cache(req, projdir, result, cache)
    return result


PIC_MODES = ("C", "B", "P")
# fields of a C/B/P mark that do not change the picture (everything else counts)
NOT_PICTURE = ("id", "by", "reason", "conf", "note", "unsure", "status", "answer", "reply")
CHANGE_PAD = 2.0     # s each side of a changed mark that the notes rescan covers
CACHE = "rescan.json"


_picture_marks = sd.picture_marks


def _sig(m):
    return json.dumps({k: v for k, v in m.items() if k not in NOT_PICTURE and k != "id"},
                      sort_keys=True, default=str)


def changed_spans(old_marks, new_marks, pad=CHANGE_PAD):
    """[[a, b]] merged spans of C/B/P marks added, removed or changed (start, end, mode, pts,
    shape, style ...; not reasons or notes) between the lists, padded, clipped at 0.
    M, S and N marks do not change the picture."""
    def keyed(marks):
        return {(m.get("id") or _sig(m)): m for m in _picture_marks(marks)}
    old, new = keyed(old_marks), keyed(new_marks)
    spans = []
    for k in set(old) | set(new):
        o, n = old.get(k), new.get(k)
        if o is not None and n is not None and _sig(o) == _sig(n):
            continue
        spans += [_span(m) for m in (o, n) if m is not None]
    return sd._merged([[round(max(0.0, a - pad), 3), round(b + pad, 3)] for a, b in spans])


def _clip(spans, ranges):
    """Pieces of the spans that lie inside the ranges."""
    out = []
    for a, b in spans:
        for c, d in ranges:
            lo, hi = max(a, c), min(b, d)
            if hi > lo:
                out.append([round(lo, 3), round(hi, 3)])
    return sd._merged(out)


def _cache_path(req):
    return os.path.join(req["root"], req["slug"], CACHE)


def _cache_stamp(req, proj):
    name = req.get("movie") or os.path.basename((proj.get("source") or {}).get("file") or "")
    return ss.movie_stamp(name) if name else None


def _read_cache(req, stamp):
    """The saved rescan if it fits this very movie file, else None (never raises)."""
    c = ss._read_json(_cache_path(req))
    ok = (isinstance(c, dict) and stamp and all(c.get(k) == stamp[k]
                                                for k in ("movie", "size", "mtime"))
          and isinstance(c.get("marks"), list) and all(isinstance(m, dict) for m in c["marks"])
          and isinstance(c.get("hits"), list) and all(sd._num(t) for t in c["hits"]))
    return c if ok else None


def _save_rescan_cache(req, projdir, result, cache):
    """Write the rescan cache once the step's output validates; a failure here never fails the job."""
    if not cache:
        return
    step = next(s for s in _steps(req.get("kind")) if s.id == "verify_picture")
    if cl._check(step, result, projdir):
        return
    try:
        ss._write_json(_cache_path(req), cache)
    except Exception:  # the cache never fails a job
        pass


def long_enough(ranges, least=SAMPLE_EVERY):
    """Ranges of at least one ViT sample (scan2.py reads no frame from a shorter one)."""
    return [r for r in ranges if r[1] - r[0] >= least]


def _rescan(projdir, proj, draft, step, dur, req, built=None):
    """Whole-draft rescan (brief, ruling R29) outside C and B ranges -> (hit ranges
    [{start, end}], cache to save). A notes job with a cache for this movie rescans only
    inside changed_spans and reuses the cached hits elsewhere (Ed 2026-12-15).
    built: the picture marks the draft was made from (the draft step's record); the draft is
    scanned against those, not the live marks. None (an old record): live marks, no cache."""
    pic = _picture_marks(proj.get("marks") if built is None else built)
    excluded = sd._merged([list(_span(m)) for m in pic if m["mode"] in ("C", "B")])
    full = outside(excluded, dur)
    stamp = _cache_stamp(req, proj) if built is not None else None
    cache = _read_cache(req, stamp) if req.get("kind") in ("notes", "lucky", "apply") else None
    times = []
    if cache:
        spans = changed_spans(cache["marks"], pic)
        ranges = _clip(spans, full)
        times = [t for t in cache["hits"] if not any(a <= t <= b for a, b in spans)]
    else:
        ranges = full
    if ranges:
        times += rescan_hits(projdir, draft, ranges, step)
        vit_ranges = long_enough(ranges)
        if vit_ranges:
            times += [t for t, sc in vit_scores(projdir, draft, vit_ranges) if sc >= VIT_THR]
    times = sorted(t for t in times if not any(a <= t <= b for a, b in excluded))
    saved = dict(stamp, marks=pic, hits=times) if stamp else None
    return hit_ranges(times, dur), saved


def _overlaps(r, x):
    return r["start"] <= x["end"] and r["end"] >= x["start"]


def _add_left_marks(root, slug, found):
    """N marks for rescan ranges, in one locked write. A range overlapping an N mark that
    is there, or a range the job marked before (project left_ranges, kept even after Ed
    deletes the mark), gets no new mark. Returns the ranges that have an N mark now
    (the needs), so a range Ed deleted is not raised again."""
    if not found:
        return []
    seen = projects.load(root, slug).get("left_ranges") or []
    added = []

    def fn(cur):
        ns = [{"start": x["start"], "end": x["end"]} for x in cur
              if isinstance(x, dict) and x.get("mode") == "N" and _span(x)]
        for r in found:
            if any(_overlaps(r, x) for x in ns + seen):
                continue
            cur.append(dict(left_mark(r), id=projects._new_id()))
            ns.append(r)
            added.append(r)
        return cur
    projects.update_marks(root, slug, fn)
    if added:
        projects.add_left_ranges(root, slug, added)
    now = [{"start": x["start"], "end": x["end"]} for x in projects.load(root, slug)["marks"]
           if isinstance(x, dict) and x.get("mode") == "N" and _span(x)]
    return [r for r in found if any(_overlaps(r, x) for x in now)]


def _made(path):
    got = sd.made_at(path)
    return got or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


FRAME_EXTS = (".jpg", ".jpeg", ".png")


def delete_frames(projdir):
    """Remove every frame image / contact sheet under this run's scratch/ (Ed never wants
    frames kept). Other scratch files (answers, logs) stay."""
    for d, _, names in os.walk(os.path.join(projdir, "scratch")):
        for n in names:
            if n.lower().endswith(FRAME_EXTS):
                try:
                    os.unlink(os.path.join(d, n))
                except OSError:
                    pass


def _run_drafts(projdir, kind):
    """[{name, made_at}] of every draft this run published, in order (run-drafts.json,
    which a rerun does not reset; the draft step's own output covers an older run)."""
    got = ss._read_json(sd.run_drafts_path(projdir))
    rows = [r for r in got if isinstance(r, dict) and sd._text(r.get("name"))] \
        if isinstance(got, list) else []
    step = next((s for s in _steps(kind) if s.id == "draft"), None)
    data = ss._read_json(cl.out_path(projdir, step)) if step else None
    if isinstance(data, dict) and sd._text(data.get("name")) and sd._text(data.get("draft")):
        row = {"name": data["name"], "made_at": sd.made_at(data["draft"])}
        if row not in rows:
            rows.append(row)
    return rows


def old_drafts(proj, run_drafts, keep_name, title, drafts_dir):
    """Host paths of this project's earlier drafts to delete. Pure but for file checks.

    A candidate is a record {name, made_at} from proj['drafts'] (not already deleted) or
    run_drafts. It is listed only when its name matches
    '<safe title> - draft N (low-res).mp4' exactly, it is not keep_name and not newer, it
    is a regular file (not a link) whose real path is inside the real drafts_dir, and
    the file is the recorded one (mtime == made_at: draft numbers come round again, and
    another project with the same title may own that name now). Absent files are not listed."""
    rx = re.compile(r"^%s - draft (\d+) \(low-res\)\.mp4$"
                    % re.escape(draft_naming.safe_title(title)))
    keep = rx.match(keep_name or "")
    if not keep:
        return []
    real_dir = os.path.realpath(drafts_dir)
    recs = [d for d in proj.get("drafts") or [] if isinstance(d, dict) and not d.get("deleted")]
    out = []
    for rec in recs + [r for r in run_drafts or [] if isinstance(r, dict)]:
        name = rec.get("name")
        m = rx.match(name) if isinstance(name, str) else None
        if not m or name == keep_name or int(m.group(1)) > int(keep.group(1)):
            continue
        path = os.path.join(drafts_dir, name)
        if path in out or os.path.islink(path) or not os.path.isfile(path):
            continue
        if os.path.dirname(os.path.realpath(path)) != real_dir:
            continue
        if not sd._text(rec.get("made_at")) or sd.made_at(path) != rec["made_at"]:
            continue
        out.append(path)
    return out


def delete_old_drafts(projdir, req, proj, d, log):
    """Delete old_drafts(...) from the real drafts folder and mark them deleted in
    drafts[]. A drafts[] record whose file is absent is marked too. log(line) gets
    "could not delete <name>" for a file that stays. Returns how many files were removed."""
    movie = d.get("movie") or ""
    title = proj.get("title") if sd._text(proj.get("title")) else projects.title_from_file(
        os.path.basename(movie))
    folder = sd.host_path(sd.DRAFT_DIR)
    removed, marked = 0, []
    for path in old_drafts(proj, _run_drafts(projdir, req.get("kind")), d["name"], title,
                           folder):
        try:
            os.unlink(path)
            removed += 1
        except FileNotFoundError:
            pass
        except OSError:
            log("could not delete " + os.path.basename(path))
            continue
        marked.append(os.path.basename(path))
    for rec in proj.get("drafts") or []:
        if (isinstance(rec, dict) and not rec.get("deleted") and sd._text(rec.get("name"))
                and rec["name"] != d["name"]
                and not os.path.lexists(os.path.join(folder, rec["name"]))):
            marked.append(rec["name"])
    if marked:
        projects.mark_drafts_deleted(req["root"], req["slug"], marked)
    return removed


def report_impl(projdir, req):
    root, slug, kind = req["root"], req["slug"], req.get("kind")
    delete_frames(projdir)
    lists, cleared = [], set()
    for step in _steps(kind):
        if step.id == "report":
            break
        data = ss._read_json(cl.out_path(projdir, step))
        if (kind == "lucky" and step.id in ("lucky_review", "lucky_recheck")
                and isinstance(data, dict) and isinstance(data.get("lines"), list)):
            lists.append(data["lines"])  # every Lucky: line; gather_needs drops repeats
        if isinstance(data, dict) and isinstance(data.get("needs"), list):
            lists.append(data["needs"])
        if isinstance(data, dict) and isinstance(data.get("needs_cleared"), list):
            cleared.update(n for n in data["needs_cleared"] if isinstance(n, str))
    proj = projects.load(root, slug)
    lists.append((proj.get("job") or {}).get("needs"))
    cleared.update(ok_left_needs(proj.get("marks") or []))  # flags Ed checked stay cleared
    needs = [n for n in gather_needs(lists) if n not in cleared]
    needs = not_done_first(needs)
    if cleared:
        projects.remove_needs(root, slug, sorted(cleared))
    ss.add_needs(root, slug, needs)
    stored = (projects.load(root, slug).get("job") or {}).get("needs") or []
    projects.job_update(root, slug, needs=not_done_first(stored))  # NOT DONE lines on top
    d, _ = _draft(projdir, req)
    entry = {"n": d["n"], "file": sd.DRAFT_DIR + "/" + d["name"],
             "made_at": _made(d["draft"]), "from_rev": d.get("rev", 0),
             "name": d["name"], "path": d["draft"]}  # spec keys + name/path (ruling R29)
    projects.add_draft(root, slug, entry)
    counts = mark_counts(projects.load(root, slug).get("marks") or [])
    mutes = _output(projdir, kind, "verify_mutes")
    summary = report_summary(counts, mutes, needs)
    if kind == "clean":
        # hand off, in every mode: Claude reviews next; the lucky job's report sets ready
        mode = cl.mode_of(req)
        qd = os.path.join(root, "queue")
        if not [n for n in projects._requests_for(qd, slug) if n.endswith("-lucky.json")]:
            projects.queue_request(root, "lucky", slug, {  # once, even if report reruns
                "movie": req.get("movie"), "filters": req.get("filters"),
                "mode": mode, "auto_render": mode == "lucky"})
        projects.job_update(root, slug, state="queued", step="report",
                            log=[summary, "lucky: Claude reviews next"])
    else:
        projects.job_update(root, slug, state="ready", step="report", log=summary)
    # the job is ready: the drafts this one replaced go (Ed 2026-12-15)
    log = lambda line: projects.job_update(root, slug, log=line)  # noqa: E731
    try:
        removed = delete_old_drafts(projdir, req, proj, d, log)
        if removed:
            log("deleted %d old draft%s" % (removed, "" if removed == 1 else "s"))
    except Exception as e:  # tidying up never fails the report
        log("could not delete old drafts: %s: %s" % (type(e).__name__, e))
    return {"ok": True, "draft": d["name"], "n": d["n"], "counts": counts,
            "mutes": {"checked": mutes.get("checked", 0), "failed": mutes.get("failed") or [],
                      "unsure": mutes.get("unsure") or []},
            "needs": needs, "summary": summary}


# ---- validators ----

def _ids(v):
    return isinstance(v, list) and all(sd._text(i) for i in v)


def validate_verify_mutes(data, projdir, live=True):
    """live=False (an already-recorded output): the added mutes are not looked up in the
    project's marks; Ed may have deleted one since (ids he removed are dropped)."""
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
    if "added" in data and not _ids(data["added"]):
        e.append("added must be a list of mark ids")
    elif data.get("added") and live:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
        slug = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
        try:
            have = {m.get("id") for m in projects.load(root, slug).get("marks") or []
                    if isinstance(m, dict) and m.get("mode") == "M"}
        except (OSError, ValueError) as x:
            return e + ["cannot read project: %s" % x]
        gone = [i for i in data["added"] if i not in have]
        if gone:
            e.append("added mutes not in the project's marks: %s" % gone)
    loose_ = data.get("loose", [])
    if not (isinstance(loose_, list) and all(
            isinstance(x, dict) and sd._num(x.get("start")) and sd._num(x.get("end"))
            and 0 <= x["start"] < x["end"] for x in loose_)):
        e.append("loose must be a list of {start, end} (start < end)")
    if data.get("rerun") is True:
        if (not (data["widened"] or data.get("added"))
                or not set(data["unsure"]) <= set(failed)):
            e.append("a pending rerun needs widened or added mutes (and flags only failed "
                     "ones)")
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


def validate_report(data, projdir, live=True):
    """live=False (an already-recorded output): the project's drafts list is not read."""
    e = sd._ok(data)
    if e:
        return e
    if not (sd._text(data.get("draft")) and isinstance(data.get("counts"), dict)):
        return ["report needs {draft, counts}"]
    if not (isinstance(data.get("needs"), list) and all(sd._text(n) for n in data["needs"])):
        e.append("needs must be a list of strings")
    if live:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
        slug = os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(projdir))))
        try:
            drafts = projects.load(root, slug).get("drafts") or []
        except (OSError, ValueError) as x:
            return e + ["cannot read project: %s" % x]
        if not any(isinstance(x, dict) and x.get("name") == data["draft"] for x in drafts):
            e.append("draft %s is not in the project's drafts" % data["draft"])
    req = ss._read_json(os.path.join(projdir, "request.json"))
    kind = req.get("kind") if isinstance(req, dict) else None
    mstep = next(s for s in _steps(kind) if s.id == "verify_mutes")
    mutes = ss._read_json(cl.out_path(projdir, mstep))
    if isinstance(mutes, dict) and mutes.get("rerun") is True:
        e.append("verify_mutes still waits for its draft rerun")
    return e


IMPLS = {"verify_mutes": verify_mutes_impl, "verify_picture": verify_picture_impl,
         "report": report_impl}
VALIDATORS = {"verify_mutes": validate_verify_mutes, "verify_picture": validate_verify_picture,
              "report": validate_report}
# re-check of an already-recorded output: no live project reads (checklist, ruling I1)
RESUME_VALIDATORS = {
    "verify_mutes": lambda data, projdir: validate_verify_mutes(data, projdir, live=False),
    "report": lambda data, projdir: validate_report(data, projdir, live=False)}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn, resume=RESUME_VALIDATORS.get(sid))
