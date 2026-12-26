"""The render job (Plan 3): render_check -> render -> check_file -> check_mutes ->
check_joins -> check_picture -> render_report (checklist.RENDER_STEPS).

The request is {kind: "render", slug, approved_rev, marks, words, title, movie}: marks and
words are the snapshot Ed approved. No step reads the project's live marks; a fix is a new
snapshot in the run folder (fix-1.json), never written to Ed's marks. Each impl is
callable(projdir, req) -> output dict (see runner.py); register() installs the impls and
validators. The container layer (probe, render_final.py, ffprobe of the output, Whisper,
loudness, frames, rescans) goes through the small functions under "container calls",
which the tests replace. Ed never sees nudity: every line is a check name, a fixed issue
word and times (file time and film time).

render_check  Re-checks approval.blockers on the snapshot: any blocker stops the job
        ("needs you", one line per blocker with its time). Probes the movie
        (steps_draft.probe, rulings P11/P18) and records the source, the snapshot's
        hash, the merged cuts and the expected length. The request's movie (else the
        project's source file) must resolve, links followed, inside /videos/in. Render jobs have no draft step
        and a render never reads a draft, so a stale, missing or deleted draft does not
        stop it; a job already queued or running is refused by the server (Task 7) and
        the runner runs one job at a time.
render  (heavy) The plan is steps_draft.build_plan's from the snapshot (same mutes,
        gains, blurs and pans as a draft) at source size: full: true, width/height =
        source, src_height, matrix when probed, out_dir /videos/out and cuts =
        approval.merged_cuts(marks, fps, t0). docker exec video-editor nice -n 19
        python3 render_final.py <plan> (12 h timeout; killed in the container on
        timeout or stop). scratch/render-result-<attempt>.json keeps the result: a
        published result with the same plan hash is reused (a resume makes no new
        number); a pending one is left for render_final.py to finish first. The
        published file goes into projects renders[] at once (checks null), so a later
        step that stops the job never leaves a Clean file unrecorded. A 12 h timeout
        is not tried again (checklist.Stop). When the fixed render fails, the error
        says the first file was made and kept.
check_file  (heavy) ffprobe of the output: h264 picture, aac sound, length = expected
        +-0.5 s, and the sound-end minus picture-end gap (per stream: start_time +
        duration) within 0.1 s of the source's own gap, probed the same way ("sound out
        of sync by X s"). Reported only, never fixed. MKV streams carry no per-stream
        duration: tags.DURATION (any case) is used, then format.duration. A source
        that cannot be probed counts as gap 0 and adds the line "source sync gap not
        measured" (data.notes, ending up in job.needs); it never stops the job.
check_mutes  (heavy) Each M mark of the snapshot mapped through approval.out_time (one
        wholly inside a cut is skipped, one partly inside is checked on its kept part);
        verify.py's mute check on the output: loudness (RMS above -50 dBFS fails,
        except a lowered gain_db mute) and Whisper +-0.5 s for ticked words. A failed
        silenced mute is a fix (widened by verify.WIDEN each side).
check_joins  (batch, heavy) One join per cut end (approval.joins; a cut ending within
        max(0.25 s, one frame) of the film end has none). Frames at out - 0.25 (just
        before the join), out + 0.0, 0.25 ... 5.0 s, 960 wide, into
        scratch/joins/<id>/; Claude batches of 3
        joins (prompts/joins.md) answers {id, ok, issue, conf} for every join; the
        frames are deleted when the step ends, however it ends. Whisper re-hears +-2 s
        around each join for ticked words (reported only). "leaked picture" and
        "flash of cut shot" are fixes: the cut is extended by 0.5 s past the join
        (one frame is just before the join for comparison; a leak or flash shows in the
        frames after it, so the cut is extended there, ruling P22),
        reason "<the cut's category>: check the edges" (Nudity when it has none).
check_picture  (heavy) NudeNet + ViT rescan of the whole output (verify.rescan_hits,
        vit_scores, same thresholds). Hits merge within 5 s (verify.hit_ranges). A hit
        range is a fix: a C mark over the film range +-0.5 s (by claude, unsure,
        "Nudity: possible nudity left in"); one inside a blur or pan too (ruling P21:
        Ed never sees nudity), and the report then says "Blur at m:ss missed; cut
        instead". A hit in a part Ed already decided (a Claude S/N flag he OK'd, or a
        left range whose N mark he deleted) is never a fix (ruling P29): Claude looks at
        it too (in the same batches, after the others), "no" is a detector_only line and
        "yes" or "unsure" the failed line "... : you kept this part".
        Every other hit range is shown to Claude first (prompts/hits.md, frames every 0.5 s
        over the range +-0.5 s, at most HIT_FRAMES): "yes" or "unsure" is the problem and fix
        above; "no" is no fix and a "Detector only at ...: Claude saw none" line in
        detector_only (shown in the report's needs, not a failed check).
render_report  Fixes from the checks of a file -> fix-N.json (the snapshot with
        the fixes applied) and one Rerun("render", keys=["fix"|"fix2"|"fix3"], one per
        round, each usable once in the runner's reruns record). A plain request makes at
        most two files (Clean, Clean 2); a lucky one (req["lucky"], the auto render) up to
        four (three fix rounds). Every earlier file is kept. Problems that have no fix (sync, jump in look, swear at a join)
        never cause a re-render. Then projects.add_render for each file
        made, job.needs = the file and its length, each failed check, the first file's
        line, one "Clean 2: ..." line per fix with film times (ruling P20), the "<Blur> at m:ss
        missed; cut instead" lines, the "Not checked" line and the rev line ("Marks changed after you
        approved (rev A -> B) ..." when the live rev moved on), and job state "rendered"
        (no failed check) or "needs you" (ruling P4).
"""
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess

from jobrun import approval
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import reasons
from jobrun import steps_draft as sd
from jobrun import steps_scene as ss
from jobrun import steps_words as sw
from jobrun import verify as V
from jobrun import voice

projects = ss.projects

RENDER_SCRIPT = os.environ.get("JOB_RENDER", "/work/tools/render_final.py")
OUT_DIR = sd.CONTAINER_VIDEOS + "/out"
IN_DIR = sd.CONTAINER_VIDEOS + "/in/movies"
RENDER_TIMEOUT = 12 * 3600
PROBE_TIMEOUT = 120

LENGTH_SLACK = 0.5   # s: output length vs expected
SYNC_SLACK = 0.1     # s: picture vs sound stream length
JOIN_SPAN = 5.0      # s of frames after each join
JOIN_EVERY = 0.25    # s between join frames
JOIN_W = 960         # px
JOIN_PAD = 2.0       # s each side of a join that Whisper re-hears
JOIN_BATCH = 3      # joins per Claude call (each has 22 frames)
JOINS = "joins"      # scratch folder for join frames (deleted after the step)
EXTEND = 0.5         # s a leaking cut is extended past its join
HIT_PAD = 0.5        # s each side of a picture hit range that the fix cut covers
HIT_EVERY = 0.5      # s between the frames Claude sees of a picture hit range
HIT_W = 640          # px
HIT_FRAMES = 12      # most frames of one hit range (a long range is spaced out evenly)
HIT_BATCH = 6        # hit ranges per Claude call
KEPT = "kept"        # check_picture: a hit range in a part Ed kept (line only, never a fix)
DETECTOR_ONLY_NEEDS = 3   # detector-only lines listed in Needs; the rest are one summary line
HITS = "hits"        # scratch folder for hit frames (deleted after the step)
FIX_FILE = "fix-%d.json"
# the runner's reruns budget: one key per fix round, each used once. A plain request has
# round 1 only; a lucky one (Auto render) may redo up to MAX_FIX_LUCKY times.
FIX_KEYS = ("fix", "fix2", "fix3")
MAX_FIX_PLAIN = 1
MAX_FIX_LUCKY = len(FIX_KEYS)
FIXABLE_JOIN = ("leaked picture", "flash of cut shot")
CHECKS = (("file", "check_file"), ("mutes", "check_mutes"), ("joins", "check_joins"),
          ("picture", "check_picture"))
NO_SOUND = "File check: no sound, mutes not checked"
REV_LINE = ("Marks changed after you approved (rev %s → %s); "
            "this file is the approved version")
SOURCE_GAP_LINE = "source sync gap not measured"
MUSIC_OFF = "Not checked: music level (Music tools off)"
MUSIC_ON = "Not checked: music level (no music check in renders yet)"
NAME_RX = re.compile(r"^.+ - Clean(?: \d+)?\.mp4$")


def _num(v):
    return sd._num(v)


def clock(t):
    """m:ss, or h:mm:ss from an hour."""
    t = int(max(0, t))
    h, m, s = t // 3600, t % 3600 // 60, t % 60
    return "%d:%02d:%02d" % (h, m, s) if h else "%d:%02d" % (m, s)


def snapshot_hash(marks, words):
    return hashlib.sha256(json.dumps({"marks": marks, "words": words}, sort_keys=True)
                          .encode()).hexdigest()


# ---- time map (pure) ----

def _out_clamped(t, cuts):
    """Output time of t; a time inside a cut counts as the cut's end (its join)."""
    for a, b in cuts:
        if a <= t < b:
            t = b
            break
    return approval.out_time(t, cuts)


def out_span(a, b, cuts):
    """(start, end) in the output of the kept part of source span a..b; None when the cuts
    take all of it."""
    oa, ob = _out_clamped(a, cuts), _out_clamped(b, cuts)
    return (round(oa, 3), round(ob, 3)) if ob > oa else None


def where(r, cuts):
    """"file a–b (film c–d)" for an output range {start, end}; one time for 1 s or less."""
    a, b = r["start"], r["end"]
    sa, sb = approval.src_time(a, cuts), approval.src_time(b, cuts)
    if b - a > 1.0:
        return "file %s–%s (film %s–%s)" % (sd.mmss(a), sd.mmss(b), sd.mmss(sa),
                                                    sd.mmss(sb))
    return "file %s (film %s)" % (sd.mmss(a), sd.mmss(sa))


def join_times(out, length, span=JOIN_SPAN, every=JOIN_EVERY):
    """One frame just before the join, then out + 0, every, ... span (inside the file)."""
    n = int(round(span / every))
    return [round(out + k * every, 3) for k in range(-1, n + 1)
            if 0 <= out + k * every < length]


# ---- checks (pure) ----

def end_gap(info):
    """Sound end minus picture end (s), from per-stream start + duration; None if unknown."""
    v, a = info.get("vdur"), info.get("adur")
    if not (_num(v) and _num(a)):
        return None
    vs = info.get("vstart") if _num(info.get("vstart")) else 0.0
    as_ = info.get("astart") if _num(info.get("astart")) else 0.0
    return (as_ + a) - (vs + v)


def file_problems(info, expected, source=None):
    """Lines for the rendered file's problems. Sync compares the file's sound-end minus
    picture-end gap with the source's own gap (source: file_info of the movie; a source gap
    that cannot be measured counts as 0)."""
    out = []
    if info.get("video") != "h264":
        out.append("File check: picture is %s, not h264" % (info.get("video") or "missing"))
    if not info.get("audio"):
        out.append("File check: no sound")
    elif info["audio"] != "aac":
        out.append("File check: sound is %s, not aac" % info["audio"])
    length = info.get("dur")
    if not _num(length) or abs(length - expected) > LENGTH_SLACK:
        out.append("File check: length %s, %s expected"
                   % (clock(length) if _num(length) else "unknown", clock(expected)))
    if info.get("audio"):
        gap = end_gap(info)
        own = end_gap(source or {}) if (source or {}).get("audio") else None
        if gap is None:
            out.append("File check: sound sync not measured")
        elif abs(gap - (own or 0.0)) > SYNC_SLACK:
            out.append("sound out of sync by %.2f s" % abs(gap - (own or 0.0)))
    return out


KEY_OF = {name: key for key, name in reasons.CATEGORY.items()}


def cut_category(marks, a, b):
    """Category key of the first C mark over a..b whose reason names one, else None."""
    for m in marks:
        sp = sd._span(m) if m.get("mode") == "C" else None
        reason = m.get("reason")
        if sp and sp[0] < b and sp[1] > a and isinstance(reason, str) and ": " in reason:
            key = KEY_OF.get(reason.split(": ", 1)[0])
            if key:
                return key
    return None


def kept_spans(marks, left_ranges):
    """Film spans where Ed already decided to keep the picture: Claude's N flags he OK'd
    (status ok, the approval list's KEEP; an OK'd S swear span keeps the words, not the
    picture) and the job's left ranges he removed (no mark of any mode over them in the
    snapshot: an N he turned into a blur or pan is changed in place, not removed, ruling
    P30)."""
    out = [sd._span(m) for m in marks if m.get("mode") == "N" and m.get("by") == "claude"
           and m.get("status") == "ok" and sd._span(m)]
    spans = [sd._span(m) for m in marks if sd._span(m)]
    for r in left_ranges or []:
        if not (isinstance(r, dict) and _num(r.get("start")) and _num(r.get("end"))):
            continue
        if not any(a <= r["end"] and b >= r["start"] for a, b in spans):
            out.append((r["start"], r["end"]))
    return out


def fix_lines(fixes, n=2):
    """One Needs line per fix in Clean n, film times only (ruling P20)."""
    out = []
    for f in fixes or []:
        if not isinstance(f, dict):
            continue
        if f.get("kind") == "widen" and _num(f.get("film")):
            out.append("Clean %d: mute at %s widened%s" % (
                n, sd.mmss(f["film"]), ", all sound silenced" if f.get("full") else ""))
        elif f.get("kind") == "extend" and _num(f.get("src")):
            out.append("Clean %d: cut at %s extended %g s" % (n, sd.mmss(f["src"]), EXTEND))
        elif f.get("kind") == "cut" and _num(f.get("start")) and _num(f.get("end")):
            out.append("Clean %d: cut added %s\u2013%s (possible nudity)"
                       % (n, sd.mmss(f["start"]), sd.mmss(f["end"])))
        elif f.get("kind") == "mute" and _num(f.get("start")) and _num(f.get("end")):
            out.append("Clean %d: swear muted at %s (heard at a join)"
                       % (n, sd.mmss(f["start"])))
    return out


def _clean_stop(clean, src):
    """Where a cut extended from src must stop: the start of the first span Ed marked Clean."""
    end = src + EXTEND
    for a, b in clean:
        if a < end and b > src:
            end = min(end, max(src, a))
    return round(end, 3)


def apply_fixes(marks, fixes, dur):
    """A new snapshot: the marks with the fixes applied (never the live marks)."""
    out = [dict(m) for m in marks]
    widen = {f["id"]: f for f in fixes if f.get("kind") == "widen"}
    for m in out:
        if m.get("mode") == "M" and m.get("id") in widen:
            m.update(V.widen(m))
            if widen[m["id"]].get("full"):
                m[voice.FULL] = True
    for k, f in enumerate(fixes, 1):
        if f.get("kind") == "extend":
            out.append({"id": "fix-%d" % k, "mode": "C", "start": f["src"],
                        "end": round(min(dur, f.get("end") or f["src"] + EXTEND), 3), "by": "claude",
                        "unsure": True, "conf": 0.5, "fix": "join",
                        "reason": reasons.reason(f.get("category") or "nudity",
                                                 "check the edges")})
        elif f.get("kind") == "cut":
            out.append({"id": "fix-%d" % k, "mode": "C", "start": f["start"], "end": f["end"],
                        "by": "claude", "unsure": True, "conf": 0.5, "fix": "picture",
                        "reason": reasons.reason("nudity", "possible nudity left in")})
        elif f.get("kind") == "mute":
            covered = any(m.get("mode") == "M" and sd._span(m)
                          and sd._span(m)[0] <= f["start"] + 0.001
                          and sd._span(m)[1] >= f["end"] - 0.001 for m in out)
            if not covered:
                out.append({"id": "fix-%d" % k, "mode": "M", "start": f["start"],
                            "end": f["end"], "by": "claude", "reason": ss.SWEAR_REASON,
                            "conf": 0.9, "unsure": False, "note": f.get("word") or ""})
    return out


# ---- container calls (replaced in tests) ----

def render_argv(plan_file):
    return ["docker", "exec", ss.EDITOR, "nice", "-n", "19", "python3", RENDER_SCRIPT,
            claude_step.container_path(plan_file)]


def run_render(projdir, plan_file):
    """render_final.py in the container -> (exit code, log tail). Killed there on timeout
    or when the runner stops."""
    return ss._run("render_final.py", render_argv(plan_file), RENDER_TIMEOUT,
                   ss._log(projdir, "render"),
                   on_kill=lambda: sd._pkill("render_final.py", plan_file))


def _tag_duration(stream):
    """Seconds from a stream's tags.DURATION ('HH:MM:SS.nnnnnnnnn', the key in any case,
    as MKV writes it), or None."""
    tags = stream.get("tags") if isinstance(stream.get("tags"), dict) else {}
    text = next((v for k, v in tags.items() if str(k).lower() == "duration"), None)
    if not isinstance(text, str):
        return None
    try:
        h, m, s = text.strip().split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except ValueError:
        return None


def _stream_duration(stream, fmt_dur):
    """A stream's duration: its own, else tags.DURATION, else the format duration (which
    is the longest stream's)."""
    if not stream:
        return None
    d = sd._float(stream.get("duration"), None)
    if d is None:
        d = _tag_duration(stream)
    return fmt_dur if d is None else d


def file_info(path):
    """{video, audio (codec names or None), vstart, astart, vdur, adur, dur} of a container
    path (ffprobe; per-stream start_time and duration, falling back to tags.DURATION and
    then format duration for MKV, which has no per-stream duration)."""
    r = subprocess.run(["docker", "exec", ss.EDITOR, "ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,codec_name,start_time,duration:stream_tags"
                        ":format=duration",
                        "-of", "json",
                        path], capture_output=True, text=True, timeout=PROBE_TIMEOUT)
    if r.returncode != 0:
        raise cl.Invalid(["ffprobe %s: %s" % (path, r.stderr.strip()[-300:])])
    j = json.loads(r.stdout or "{}")
    streams = j.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), {})
    dur = sd._float((j.get("format") or {}).get("duration"), None)
    return {"video": v.get("codec_name"), "audio": a.get("codec_name"),
            "vstart": sd._float(v.get("start_time"), None),
            "astart": sd._float(a.get("start_time"), None),
            "vdur": _stream_duration(v, dur), "adur": _stream_duration(a, dur), "dur": dur}


def loudness(projdir, path, ranges):
    return V.loudness(projdir, path, ranges)


def heard_words(projdir, path, windows, name):
    return sw._whisper_words(projdir, path, windows, name)


def grab_frames(movie, times, folder, prefix, width):
    return V.grab_frames(movie, times, folder, prefix, width)


def rescan_hits(projdir, path, ranges, step):
    return V.rescan_hits(projdir, path, ranges, step)


def vit_scores(projdir, path, ranges=None):
    return V.vit_scores(projdir, path, ranges)


# ---- run state ----

def _output(projdir, step_id):
    step = next(s for s in cl.RENDER_STEPS if s.id == step_id)
    data = ss._read_json(cl.out_path(projdir, step))
    if not isinstance(data, dict):
        raise cl.Invalid(["no recorded output from step %s" % step_id])
    return data


def fix_path(projdir, n=1):
    # in the run folder: a rerun never resets it. fix-N.json = what made render N+1
    return os.path.join(projdir, FIX_FILE % n)


def _fix_count(projdir):
    n = 0
    while os.path.exists(fix_path(projdir, n + 1)):
        n += 1
    return n


def _max_fix(req):
    return MAX_FIX_LUCKY if req.get("lucky") is True else MAX_FIX_PLAIN


def _snapshot(req):
    marks = req.get("marks")
    if not isinstance(marks, list):
        raise cl.Invalid(["the render request holds no approved marks"])
    return [m for m in marks if isinstance(m, dict)]


def _with_ids(marks):
    """Every mark with an id (a snapshot mark without one gets "snap-<index>")."""
    return [m if m.get("id") else dict(m, id="snap-%d" % i) for i, m in enumerate(marks)]


def _words(req):
    w = req.get("words")
    return w if isinstance(w, list) else []


def _attempt_marks(projdir, req, attempt):
    if attempt >= 2:
        fix = ss._read_json(fix_path(projdir, attempt - 1))
        if not (isinstance(fix, dict) and isinstance(fix.get("marks"), list)):
            raise cl.Invalid(["the fixed render's marks (%s) are gone"
                              % (FIX_FILE % (attempt - 1))])
        return fix["marks"]
    return _with_ids(_snapshot(req))


def _context(projdir, req, attempt=None):
    """Source, marks and cuts of one render. attempt None: the next render to make (1 + the
    fix files written); else the marks that render was made from."""
    chk = _output(projdir, "render_check")
    if attempt is None:
        attempt = 1 + _fix_count(projdir)
    src = chk["source"]
    marks = _attempt_marks(projdir, req, attempt)
    return {"chk": chk, "src": src, "marks": marks, "attempt": attempt,
            "cuts": approval.merged_cuts(marks, src["fps"], approval.source_t0(src)),
            "dur": src["dur"], "words": _words(req)}


def _rendered(projdir, req):
    r = _output(projdir, "render")
    return r, _context(projdir, req, r.get("attempt"))


def _length(projdir, r):
    f = _output(projdir, "check_file")
    return f["length"] if _num(f.get("length")) else r.get("length")


def _ticked(req):
    return sw.W.ticked_words(sw._profile(req))


# ---- impls ----

def request_movie(req, proj):
    """Container path of the request's movie (else the project's source file). It must
    resolve, links followed, to a file inside /videos/in/movies; anything else is refused."""
    m = req.get("movie")
    if not sd._text(m):
        m = (proj.get("source") or {}).get("file")
    if not sd._text(m):
        raise cl.Invalid(["the render request names no movie"])
    path = m if m.startswith("/") else IN_DIR + "/" + m
    host_in = os.path.realpath(sd.host_path(IN_DIR))
    real = os.path.realpath(sd.host_path(path))
    if real == host_in or os.path.commonpath([real, host_in]) != host_in:
        raise cl.Invalid(["movie %s is not in %s: not rendered" % (m, IN_DIR)])
    return IN_DIR + "/" + os.path.relpath(real, host_in)


def render_check_impl(projdir, req):
    marks = _snapshot(req)
    if not isinstance(req.get("approved_rev"), int):
        raise cl.Invalid(["the render request has no approved_rev"])
    found = approval.blockers({"marks": marks})
    if found:
        raise cl.Invalid(["%s at %s" % (b["why"], sd.mmss(b["t"])) for b in found])
    proj = projects.load(req["root"], req["slug"])
    movie = request_movie(req, proj)
    src = sd.probe(movie)
    if not (src["dur"] > 0 and src["w"] > 0 and src["h"] > 0):
        raise cl.Invalid(["ffprobe gave no duration/size for %s" % movie])
    title = req.get("title") if sd._text(req.get("title")) else (
        proj.get("title") if sd._text(proj.get("title"))
        else projects.title_from_file(os.path.basename(movie)))
    view = {"marks": marks, "title": title,
            "source": {"fps": src["fps"], "vstart": src.get("vstart"),
                       "start": src.get("start"), "duration": src["dur"]}}
    got = approval.approval_list(view)
    cuts = approval.merged_cuts(marks, src["fps"], approval.source_t0(src))
    c = got["counts"]
    return {"ok": True, "hash": snapshot_hash(marks, _words(req)),
            "approved_rev": req["approved_rev"], "movie": movie, "title": title,
            "source": dict(src), "cuts": cuts, "expected": got["length"], "blockers": [],
            "summary": "approved rev %d: %d cuts, %d mutes, %d blurs, %d pans; about %s"
                       % (req["approved_rev"], c["cut"], c["mute"], c["blur"], c["pan"],
                          clock(got["length"]))}


def render_plan(marks, words, title, movie, src, area, result_file, tag, rev, bed=None):
    """steps_draft.build_plan of the snapshot, at source size with the cuts removed."""
    plan = sd.build_plan({"marks": marks, "words": words, "title": title, "rev": rev},
                         movie, src, area, result_file, tag, bed)
    for k in ("overlays", "dim"):  # draft-only: cut covers
        plan.pop(k, None)
    plan.update(out_dir=OUT_DIR, width=src["w"], height=src["h"], src_height=src["h"],
                full=True, cuts=approval.merged_cuts(marks, src["fps"], plan["t0"]))
    if src.get("matrix") in ("bt709", "bt601"):
        plan["matrix"] = src["matrix"]
    plan["hash"] = sd.plan_hash(plan)
    return plan


def _render_output(res, attempt, plan, vb):
    return {"ok": True, "attempt": attempt, "name": res["name"], "n": res["n"],
            "file": res["path"], "path": sd.host_path(res["path"]), "hash": res["hash"],
            "length": res.get("length"), "rev": plan["rev"], "cuts": plan["cuts"],
            "voice": vb["ranges"], "notes": [vb["note"]] if vb["note"] else [],
            "summary": "rendered %s" % res["name"]}


def render_impl(projdir, req):
    ctx = _context(projdir, req)
    try:
        out = _render(projdir, req, ctx)
    except cl.Invalid as e:
        if ctx["attempt"] < 2:
            raise
        first = (ss._read_json(fix_path(projdir, 1)) or {}).get("first") or {}
        if ctx["attempt"] > 2:   # the last file that was made and kept
            first = (ss._read_json(fix_path(projdir, ctx["attempt"] - 1)) or {}).get("first") or {}
        raise e.__class__(["%s file %s was made and kept; the fixed render failed: %s"
                           % ("First" if ctx["attempt"] == 2 else "Last",
                              first.get("name") or "?", "; ".join(map(str, e.errors)))])
    # recorded at once: a later step that stops the job never leaves a Clean file unrecorded
    projects.add_render(req["root"], req["slug"],
                        _entry(out["n"], out["file"], out["path"], ctx["chk"]["approved_rev"],
                               out.get("length"), None))
    return out


def _render(projdir, req, ctx):
    chk, src, marks, attempt = ctx["chk"], ctx["src"], ctx["marks"], ctx["attempt"]
    area = (sd.picture_area(projdir, chk["movie"], src) if sd.has_pan(marks)
            else dict(sd.pan.FULL))
    result_file = ss._scratch(projdir, "render-result-%d.json" % attempt)
    vb = voice.make_bed(projdir, req, chk["movie"], marks, ctx["words"])
    plan = render_plan(marks, ctx["words"], chk["title"], chk["movie"], src, area, result_file,
                       "%s-%d" % (req.get("request_id") or "run", attempt), chk["approved_rev"],
                       vb["bed"])
    prev = ss._read_json(result_file)
    if isinstance(prev, dict) and not prev.get("pending"):
        if (prev.get("hash") == plan["hash"] and sd._text(prev.get("path"))
                and sd._text(prev.get("name")) and isinstance(prev.get("n"), int)):
            out = _render_output(prev, attempt, plan, vb)
            if not validate_render(out, projdir):
                return out  # this request already rendered this plan: no new number
        os.unlink(result_file)
    # a pending result (render_final.py stopped while publishing) is finished by render_final.py
    plan_file = ss._scratch(projdir, "render-plan-%d.json" % attempt)
    ss._write_json(plan_file, plan)
    try:
        rc, tail = run_render(projdir, plan_file)
    except claude_step.StepTimeout:  # a second 12 h try would not finish either
        raise cl.Stop(["render stopped after %d h; nothing was published"
                       % (RENDER_TIMEOUT // 3600)])
    res = ss._read_json(result_file)
    if rc != 0 or not (isinstance(res, dict) and sd._text(res.get("path"))
                       and sd._text(res.get("name")) and isinstance(res.get("n"), int)
                       and not res.get("pending") and res.get("hash") == plan["hash"]):
        raise cl.Invalid(["render_final.py exit %s, no file: %s" % (rc, tail)])
    return _render_output(res, attempt, plan, vb)


def check_file_impl(projdir, req):
    r, ctx = _rendered(projdir, req)
    info = file_info(r["file"])
    notes = []
    try:
        source = file_info(ctx["chk"]["movie"])   # its own sound/picture end gap is kept
    except Exception:  # noqa: BLE001 - never stops the job: gap 0 (ruling P30)
        source = None
    if source is None or (source.get("audio") and end_gap(source) is None):
        notes.append(SOURCE_GAP_LINE)
    expected = approval.expected_length(ctx["dur"], ctx["cuts"])
    failed = file_problems(info, expected, source)
    length = next((x for x in (info.get("dur"), info.get("vdur")) if _num(x)), expected)
    return {"ok": True, "file": r["name"], "length": length, "expected": expected,
            "info": info, "source": source, "failed": failed, "fixes": [], "notes": notes,
            "summary": "%s, %s: %s" % (r["name"], clock(length),
                                       "; ".join(failed) or "file checks passed")}


def check_mutes_impl(projdir, req):
    r, ctx = _rendered(projdir, req)
    cuts = ctx["cuts"]
    mapped, skipped = [], []
    voiced = {m["id"] for m in ctx["marks"] if m.get("mode") == "M" and sd._span(m)
              and V.in_voice(m, r.get("voice"))}
    for m in ctx["marks"]:
        sp = sd._span(m) if m.get("mode") == "M" else None
        if sp is None:
            continue
        o = out_span(sp[0], sp[1], cuts)
        if o is None:
            skipped.append(m["id"])
        else:
            mapped.append(dict(m, start=o[0], end=o[1], film=sp[0]))
    base = {"ok": True, "file": r["name"], "skipped": skipped}
    if not mapped:
        return dict(base, checked=0, results=[], failed=[], fixes=[], summary="no mutes to check")
    dbs, silent = loudness(projdir, r["file"], [[m["start"], m["end"]] for m in mapped])
    ticked = _ticked(req)
    words = (heard_words(projdir, r["file"], V.mute_windows(mapped), "render-mute-words")
             if ticked and not silent else [])
    results = V.mute_results(mapped, V.heard(words, ticked), dbs, words=ctx["words"],
                             voice_ids=voiced)
    failed, fixes = [], []
    for m, res in zip(mapped, results):
        res["film"] = m["film"]
        if not res["ok"]:
            failed.append("Mute at %s (file %s): still heard" % (sd.mmss(m["film"]),
                                                                 sd.mmss(m["start"])))
            if sd.mute_gain(m, ctx["words"]) is None:  # a lowered mute is never widened
                fixes.append(dict({"kind": "widen", "id": m["id"], "film": m["film"]},
                                  **({"full": True} if m["id"] in voiced else {})))
    if silent:
        failed.append(NO_SOUND)
    return dict(base, checked=len(results), results=results, failed=failed, fixes=fixes,
                summary="%d mutes checked, %d still heard, %d inside cuts"
                        % (len(results), sum(1 for x in results if not x["ok"]), len(skipped)))


def _clear_joins(projdir, req):
    folder = os.path.join(projdir, "scratch", JOINS)
    if not os.path.exists(folder):
        return
    try:
        shutil.rmtree(folder)
    except OSError as e:
        projects.job_update(req["root"], req["slug"],
                            log="check_joins: could not delete scratch/%s: %s" % (JOINS, e))


def check_joins_impl(projdir, req):
    _clear_joins(projdir, req)  # left over from a stopped run
    try:
        return _check_joins(projdir, req)
    finally:
        _clear_joins(projdir, req)


def mute_fixes(h, cuts, min_len=0.05):
    """Mute fixes (film times) for a heard word at output t0..t1: the span mapped through
    the cuts, the parts inside a cut dropped, pieces under min_len skipped."""
    a, b = approval.src_time(h["t0"], cuts), approval.src_time(h["t1"], cuts)
    pieces = [(a, b)]
    for ca, cb in cuts:
        pieces = [p for x, y in pieces
                  for p in ((x, min(y, ca)), (max(x, cb), y)) if p[1] > p[0]]
    word = str(h.get("word") or h.get("form") or "").strip()
    return [{"kind": "mute", "start": round(x, 3), "end": round(y, 3), "word": word}
            for x, y in pieces if y - x >= min_len]


def _check_joins(projdir, req):
    r, ctx = _rendered(projdir, req)
    length = _length(projdir, r)
    # a cut ending within a frame or a join frame step of the end is the end (no join there)
    slack = max(JOIN_EVERY, 1.0 / sd._ratio(ctx["src"]["fps"], 25.0))
    js = [{"id": "j%d" % i, "src": round(j["src"], 3), "out": round(j["out"], 3)}
          for i, j in enumerate(approval.joins(ctx["cuts"], ctx["dur"], slack), 1)]
    cut_of = {round(b, 3): (a, b) for a, b in ctx["cuts"]}
    base = {"ok": True, "file": r["name"], "joins": js}
    if not js:
        return dict(base, asked=[], answers=[], failed=[], fixes=[], summary="no joins")
    folder = os.path.join(projdir, "scratch", JOINS)
    clean = projects.clean_spans(projects.load(req["root"], req["slug"]))
    items, failed, fixes = [], [], []
    for j in js:
        frames = grab_frames(r["file"], join_times(j["out"], length),
                             os.path.join(folder, j["id"]), j["id"], JOIN_W)
        if frames:
            items.append({"id": j["id"], "out": j["out"], "frames": frames})
    asked = [it["id"] for it in items]
    answers = (claude_step.run_batched("check_joins", items, "joins", {"file": r["file"]},
                                       projdir, size=JOIN_BATCH)["answers"] if items else [])
    by_id = {a["id"]: a for a in answers}
    ticked = _ticked(req)
    windows = [list(w) for w in sd._merged(
        [[round(max(0.0, j["out"] - JOIN_PAD), 3), round(min(length, j["out"] + JOIN_PAD), 3)]
         for j in js])]
    hits = V.heard(heard_words(projdir, r["file"], windows, "render-joins-words"),
                   ticked) if ticked else []
    done = set()
    for j in js:
        at = "Join at file %s (film %s)" % (sd.mmss(j["out"]), sd.mmss(j["src"]))
        a = by_id.get(j["id"])
        if a is None:
            failed.append("%s: could not be checked" % at)
        elif not a["ok"]:
            end = _clean_stop(clean, j["src"])
            kept = a["issue"] in FIXABLE_JOIN and end <= j["src"] + 0.04   # Ed's word is final
            failed.append("%s: %s%s" % (at, a["issue"], ": you kept this part" if kept else ""))
            if a["issue"] in FIXABLE_JOIN and not kept:
                fix = {"kind": "extend", "src": j["src"]}
                if end < j["src"] + EXTEND:
                    fix["end"] = end
                cat = cut_category(ctx["marks"], *cut_of.get(j["src"], (j["src"], j["src"])))
                if cat:
                    fix["category"] = cat
                fixes.append(fix)
        near = [h for h in hits
                if h["t0"] < j["out"] + JOIN_PAD and h["t1"] > j["out"] - JOIN_PAD]
        if near:
            failed.append("%s: swear heard" % at)
        for h in near:
            if id(h) in done:
                continue
            done.add(id(h))
            fixes += mute_fixes(h, ctx["cuts"])
    keep = ("id", "ok", "issue", "conf")
    return dict(base, asked=asked, answers=[{k: a.get(k) for k in keep} for a in answers],
                failed=failed, fixes=fixes,
                summary="%d joins checked, %d problems" % (len(js), len(failed)))


def hit_times(rg, length, pad=HIT_PAD, every=HIT_EVERY, cap=HIT_FRAMES):
    """Frame times for a hit range: every 0.5 s over the range +- pad, inside the file, at
    most `cap` of them (evenly spaced from the first to the last)."""
    a, b = max(0.0, rg["start"] - pad), min(length, rg["end"] + pad)
    n = max(1, int((b - a) / every + 1e-9)) + 1
    ts = [round(a + k * every, 3) for k in range(n)]
    if len(ts) > cap:
        ts = [ts[int(round(k * (len(ts) - 1) / (cap - 1)))] for k in range(cap)]
    return ts


def _clear_hits(projdir, req):
    folder = os.path.join(projdir, "scratch", HITS)
    if os.path.exists(folder):
        shutil.rmtree(folder, ignore_errors=True)


def check_picture_impl(projdir, req):
    _clear_hits(projdir, req)  # left over from a stopped run
    try:
        return _check_picture(projdir, req)
    finally:
        _clear_hits(projdir, req)


def _check_picture(projdir, req):
    r, ctx = _rendered(projdir, req)
    cuts, dur = ctx["cuts"], ctx["dur"]
    length = _length(projdir, r)
    fps = sd._ratio(ctx["src"]["fps"], 25.0)
    step = max(1, int(round(fps * V.SAMPLE_EVERY)))
    whole = [[0.0, round(length, 3)]]
    times = list(rescan_hits(projdir, r["file"], whole, step))
    if V.long_enough(whole):
        times += [t for t, sc in vit_scores(projdir, r["file"], whole) if sc >= V.VIT_THR]
    covered = {"B": [], "P": []}
    for m in ctx["marks"]:
        sp = sd._span(m) if m.get("mode") in covered else None
        o = out_span(sp[0], sp[1], cuts) if sp else None
        if o:
            covered[m["mode"]].append(o)
    proj = projects.load(req["root"], req["slug"])
    # Ed's Clean in a gallery is final too (2026-12-17): a hit there is a line, never a cut
    kept = kept_spans(ctx["marks"], proj.get("left_ranges")) + projects.clean_spans(proj)

    def inside(t, mode):
        return any(a <= t <= b for a, b in covered[mode])

    def ed_kept(t):
        f = approval.src_time(t, cuts)
        return any(a <= f <= b for a, b in kept)
    times = sorted(times)
    lines, fixes = [], []
    # Ed already decided these parts: Claude looks too (Crystal Lake Clean 3: all such lines
    # were false alarms), but they are never a fix cut (ruling P29)
    kept_ts = [t for t in times if ed_kept(t)]
    times = [t for t in times if not ed_kept(t)]
    groups = (("Blur may miss", [t for t in times if inside(t, "B")]),
              ("Pan may miss", [t for t in times if not inside(t, "B") and inside(t, "P")]))
    left = [t for t in times if not inside(t, "B") and not inside(t, "P")]

    def fix_cut(rg, **extra):
        a, b = approval.src_time(rg["start"], cuts), approval.src_time(rg["end"], cuts)
        fixes.append(dict({"kind": "cut", "start": round(max(0.0, a - HIT_PAD), 3),
                           "end": round(min(dur, b + HIT_PAD), 3)}, **extra))
    # ruling P21: Ed never sees nudity, so a missed blur or pan is cut in the fixed render.
    # Claude confirms each range first: "no" is no fix (a detector_only line), "yes" and
    # "unsure" are a problem and a fix (unsure = cut, Ed).
    todo = [(label, rg) for label, ts in groups for rg in V.hit_ranges(ts, length)]
    todo += [(None, rg) for rg in V.hit_ranges(left, length)]
    todo += [(KEPT, rg) for rg in V.hit_ranges(kept_ts, length)]   # last: earlier ids stay
    folder = os.path.join(projdir, "scratch", HITS)
    items = []
    for k, (_, rg) in enumerate(todo, 1):
        iid = "h%02d" % k
        frames = grab_frames(r["file"], hit_times(rg, length), os.path.join(folder, iid),
                             iid, HIT_W)
        if frames:
            items.append({"id": iid, "start": rg["start"], "end": rg["end"], "frames": frames})
    asked = [it["id"] for it in items]
    answers = (claude_step.run_batched("check_picture", items, "hits", {"file": r["file"]},
                                       projdir, size=HIT_BATCH)["answers"] if items else [])
    said = {a["id"]: a["nudity"] for a in answers}
    detector_only = []
    for k, (label, rg) in enumerate(todo, 1):
        if said.get("h%02d" % k) == "no":
            detector_only.append((rg["start"], "Detector only at %s: Claude saw none"
                                  % where(rg, cuts)))
        elif label == KEPT:
            lines.append((rg["start"], "Possible nudity left in at %s: you kept this part"
                          % where(rg, cuts)))
        elif label:
            lines.append((rg["start"], "%s at %s" % (label, where(rg, cuts))))
            fix_cut(rg, missed=label.split()[0],
                    film=round(approval.src_time(rg["start"], cuts), 3))
        else:
            lines.append((rg["start"], "Possible nudity left in at %s" % where(rg, cuts)))
            fix_cut(rg)
    failed = [line for _, line in sorted(lines, key=lambda x: x[0])]
    return {"ok": True, "file": r["name"], "step": step, "hits": len(times), "failed": failed,
            "fixes": fixes, "asked": asked,
            "answers": [{"id": a["id"], "nudity": a["nudity"]} for a in answers],
            "detector_only": [line for _, line in sorted(detector_only, key=lambda x: x[0])],
            "summary": "%d picture hits, %d problems" % (len(times), len(failed))}


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _entry(n, file, path, approved_rev, length, checks):
    return {"n": n, "file": file, "made_at": sd.made_at(path) or _now(),
            "approved_rev": approved_rev, "length": length, "checks": checks}


def render_report_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    V.delete_frames(projdir)
    r, ctx = _rendered(projdir, req)
    outs = {key: _output(projdir, sid) for key, sid in CHECKS}
    checks = {key: [x for x in outs[key].get("failed") or [] if isinstance(x, str)]
              for key, _ in CHECKS}
    fixes = [f for key, _ in CHECKS for f in outs[key].get("fixes") or []]
    length = _length(projdir, r)
    approved = ctx["chk"]["approved_rev"]
    rnd = r["attempt"]            # fix round this file would start; fix-<rnd>.json
    if fixes and rnd <= _max_fix(req) and not V._rerun_used(projdir, FIX_KEYS[rnd - 1]):
        fix = ss._read_json(fix_path(projdir, rnd))
        if not (isinstance(fix, dict) and isinstance(fix.get("marks"), list)):
            fix = {"marks": apply_fixes(ctx["marks"], fixes, ctx["dur"]), "fixes": fixes,
                   "first": _entry(r["n"], r["file"], r["path"], approved, length, checks)}
            fix["first"]["name"] = r["name"]
            ss._write_json(fix_path(projdir, rnd), fix)
        first = fix["first"]
        projects.add_render(root, slug, {k: first.get(k) for k in (
            "n", "file", "made_at", "approved_rev", "length", "checks")})
        raise cl.Rerun("render", "%d problems with a fix in %s: rendering once more"
                       % (len(fixes), r["name"]), keys=[FIX_KEYS[rnd - 1]])
    files, first_lines, missed = [], [], []
    for k in range(1, rnd):       # every earlier file of this request, oldest first
        fix = ss._read_json(fix_path(projdir, k)) or {}
        missed += fix_lines(fix.get("fixes"), k + 1) + [
            "%s at %s missed; cut instead" % (f["missed"], sd.mmss(f["film"]))
            for f in fix.get("fixes") or []
            if isinstance(f, dict) and f.get("missed") and _num(f.get("film"))]
        first = fix.get("first")
        if isinstance(first, dict) and sd._text(first.get("file")):
            projects.add_render(root, slug, {x: first.get(x) for x in (
                "n", "file", "made_at", "approved_rev", "length", "checks")})
            files.append(first.get("name") or os.path.basename(first["file"]))
            bad = sum(len(v) for v in (first.get("checks") or {}).values())
            nxt = (ss._read_json(fix_path(projdir, k + 1)) or {}).get("first") or {}
            made = nxt.get("name") if k + 1 < rnd else r["name"]
            first_lines.append("%s file %s had %d problem%s; fixed and made again as %s"
                               % ("First" if k == 1 else "Earlier", files[-1], bad,
                                  "" if bad == 1 else "s", made))
    projects.add_render(root, slug, _entry(r["n"], r["file"], r["path"], approved, length,
                                           checks))
    files.append(r["name"])
    failed = [x for key, _ in CHECKS for x in checks[key]]
    proj = projects.load(root, slug)
    kept = [n for n in (proj.get("job") or {}).get("needs") or []
            if isinstance(n, str) and n.startswith(ss.NOT_DONE)]  # still shown after a render
    needs = kept + ["File: %s, %s" % (r["name"], clock(length))] + failed
    needs += first_lines
    needs += missed
    only = [x for x in outs["picture"].get("detector_only") or [] if isinstance(x, str)]
    needs += only[:DETECTOR_ONLY_NEEDS]
    if len(only) > DETECTOR_ONLY_NEEDS:
        needs.append("Detector only at %d more places: Claude saw none"
                     % (len(only) - DETECTOR_ONLY_NEEDS))
    needs += [x for o in (outs["file"], r) for x in o.get("notes") or [] if isinstance(x, str)]
    needs.append(MUSIC_ON if proj.get("music_tools") else MUSIC_OFF)
    if proj.get("rev") != approved:
        needs.append(REV_LINE % (approved, proj.get("rev")))
    state = "needs you" if failed else "rendered"
    summary = "%s: %s, %d failed checks" % (state, r["name"], len(failed))
    projects.job_update(root, slug, state=state, step="render_report", needs=needs,
                        log=summary)
    return {"ok": True, "state": state, "files": files, "needs": needs, "summary": summary}


# ---- validators ----

def _lines(data):
    e = []
    if not (isinstance(data.get("failed"), list) and all(sd._text(x) for x in data["failed"])):
        e.append("failed must be a list of lines")
    if not (isinstance(data.get("fixes"), list) and all(isinstance(f, dict)
                                                        for f in data["fixes"])):
        e.append("fixes must be a list")
    return e


def validate_render_check(data, projdir):
    e = sd._ok(data)
    if e:
        return e
    src = data.get("source")
    if not (isinstance(src, dict) and _num(src.get("dur")) and src["dur"] > 0
            and src.get("w") and src.get("h") and src.get("fps")):
        e.append("source needs dur, w, h and fps")
    if not (sd._text(data.get("hash")) and isinstance(data.get("approved_rev"), int)
            and sd._text(data.get("movie")) and sd._text(data.get("title"))):
        e.append("render_check needs hash, approved_rev, movie and title")
    if data.get("blockers") != []:
        e.append("blockers must be empty")
    return e


def validate_render(data, projdir, live=True):
    """live=False (an already-recorded output): shape only; the file is not looked at."""
    e = sd._ok(data)
    if e:
        return e
    if not (data.get("attempt") in (1, 2, 3, 4) and sd._text(data.get("name"))
            and isinstance(data.get("n"), int) and sd._text(data.get("file"))
            and sd._text(data.get("path")) and sd._text(data.get("hash"))):
        return ["render needs {attempt, name, n, file, path, hash}"]
    if not NAME_RX.match(data["name"]) or os.path.basename(data["path"]) != data["name"]:
        e.append("render name must be '<Title> - Clean[ N].mp4'")
    if live and not os.path.isfile(data["path"]):
        e.append("rendered file %s does not exist" % data["path"])
    return e


def validate_check(data, projdir):
    e = sd._ok(data)
    return e or _lines(data)


def validate_check_mutes(data, projdir):
    e = validate_check(data, projdir)
    if e:
        return e
    if not all(f.get("kind") == "widen" and sd._text(f.get("id")) for f in data["fixes"]):
        e.append("a mute fix is {kind: widen, id}")
    if not isinstance(data.get("results"), list):
        e.append("results must be a list")
    return e


def validate_check_joins(data, projdir):
    e = validate_check(data, projdir)
    if e:
        return e
    js, asked, answers = data.get("joins"), data.get("asked"), data.get("answers")
    if not (isinstance(js, list) and isinstance(asked, list) and isinstance(answers, list)):
        return ["joins, asked and answers must be lists"]
    if not set(asked) <= {j.get("id") for j in js if isinstance(j, dict)}:
        e.append("asked must name joins")
    e += claude_step.answer_errors(answers, asked, "joins")
    if not all((f.get("kind") == "extend" and _num(f.get("src")))
               or (f.get("kind") == "mute" and _num(f.get("start")) and _num(f.get("end"))
                   and f["start"] < f["end"]) for f in data["fixes"]):
        e.append("a join fix is {kind: extend, src} or {kind: mute, start < end, word}")
    return e


def validate_check_picture(data, projdir):
    e = validate_check(data, projdir)
    if e:
        return e
    if not all(f.get("kind") == "cut" and _num(f.get("start")) and _num(f.get("end"))
               and f["start"] < f["end"] for f in data["fixes"]):
        e.append("a picture fix is {kind: cut, start < end}")
    # an output recorded before the hit check has none of these: empty
    asked, answers, only = (data.get(k, []) for k in ("asked", "answers", "detector_only"))
    if not (isinstance(asked, list) and isinstance(answers, list) and isinstance(only, list)
            and all(sd._text(x) for x in only)):
        return e + ["asked, answers and detector_only must be lists"]
    return e + claude_step.answer_errors(answers, asked, "hits")


def validate_render_report(data, projdir):
    e = sd._ok(data)
    if e:
        return e
    if data.get("state") not in ("rendered", "needs you"):
        e.append('state must be "rendered" or "needs you"')
    if not (isinstance(data.get("files"), list) and data["files"]):
        e.append("files must name the rendered files")
    return e


IMPLS = {"render_check": render_check_impl, "render": render_impl,
         "check_file": check_file_impl, "check_mutes": check_mutes_impl,
         "check_joins": check_joins_impl, "check_picture": check_picture_impl,
         "render_report": render_report_impl}
VALIDATORS = {"render_check": validate_render_check, "render": validate_render,
              "check_file": validate_check, "check_mutes": validate_check_mutes,
              "check_joins": validate_check_joins, "check_picture": validate_check_picture,
              "render_report": validate_render_report}
RESUME_VALIDATORS = {"render": lambda data, projdir: validate_render(data, projdir, live=False)}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn, resume=RESUME_VALIDATORS.get(sid))
