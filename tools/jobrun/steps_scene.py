"""Scene steps of the clean job: guides -> subs -> scan -> scan2 -> candidates -> review.

Each impl is callable(projdir, req) -> output dict (see runner.py); the runner
validates and records it. register(register_impl) installs the impls and the
validators below (runner._load_impls calls it). Times only: no step output
holds frame images or their paths.

All Leave    When every scene action in the request filters is "leave" the job
            is words only: guides, scan, scan2, candidates and review record a
            valid result with skipped: "all scene types on Leave" and run
            nothing. subs still runs (the words step needs it).
guides      claude_step.ask("guides") -> scratch/guides.json, recorded with
            needs added: {ok, sites_tried, items:[{text, sources, t0?, t1?, category?}],
            needs}. Valid if items is non-empty or sites_tried names >= 4
            different sites. Also writes project.guide_items =
            [{text, sources, t0?, t1?, category?, found_mark_id: null}]
            (projects.set_guide_items, no rev bump); the marks step (Task 7)
            fills found_mark_id. No items adds the needs line NO_GUIDE_NEED.
subs        Best sidecar .srt next to the movie (most bracketed sound notes,
            scenefind's rule); if none has >= 5 notes, ask the editor API
            (/api/sub_fetch) once and look again. A found .srt is time-matched
            with /api/align_subs; the result is cached in scenefind's own
            finds/<slug>/align.json (same format), so the scan step does not
            align again. Output {ok, srt (host path)|null, hi, shift, drift,
            notes, needs}. A non-hearing-impaired .srt is still given (the
            words step can use it) but the sound scan skips it, so it gets
            the same needs line as no .srt. needs lines are appended to
            project.job.needs (projects.add_needs: under the project lock,
            never changes rev) and also kept in the output, because the runner
            clears job.needs when a job resumes; the report step should
            gather needs from step outputs.
scan        scenefind.py <movie> --max 999 run in the foreground (no --bg),
            cwd its folder, 6 h timeout; with --scan-json only when the runner's
            own cache finds/<slug>_<hash>/scan.json has a sidecar scan.meta.json
            matching the movie's name, size and mtime (scenefind's folder slug is
            cut to 40 characters and can be another film's). Its candidates.json is copied in
            without the contact-sheet fields: {ok, candidates:[{kind, start,
            end, body, n, notes}], kept, left_out, finds_dir, scan_json,
            sound_json, report}; left_out is the count report.md says
            scenefind dropped over --max (0 when it says nothing).
scan2       tools/scan2.py in the video-editor container (docker exec, nice 19)
            over the whole film at 1 frame/s, 6 h timeout. The script writes
            times and scores only to scratch/scan2.json; ranges are made here
            by vit_ranges (pure, tested on the host; the script does not merge).
            A complete scratch/scan2.json for the same movie is reused.
            Output {ok, fps, thr, frames, hits, ranges:[{t0, t1, max, n}],
            scores_file}.
candidates  merge_candidates(scan, scan2 ranges, timed guide items): merged
            when within 10 s, ids c001..., why from picture/sound/vit/guide.
            evidence: true when a merged part is a scenefind STRONG, a PICTURE
            with body >= 0.6, or a scan2 range with n >= 2 (ruling R37; the marks step
            uses it for "leave" answers).
            Guide items without t0 make no candidate; the review prompt sees
            them in the guides output file.
review      claude_step.run_batched over the candidates (batches of 8) with
            prompts/review.md; inputs: movie (container path), guide_file (the
            recorded guides output), scene_actions. When every scene action
            is "leave" it records {ok, answers:[]} without asking and removes
            a stale scratch/review-ids.json (ruling R10).

notes       (notes job) The notes Ed sent are req["snapshot"] (ruling R31:
            server.py puts [{id, mode, start, end, status, note}] of the open
            marks in the request at Send, after giving id-less marks an id).
            The full marks are also snapshot once per run in
            scratch/notes-snapshot.json (projects.update_marks; reused on
            retry/restart); an old request with no snapshot uses its open
            marks (status "open": a note, an S/N mark, or pins). A sent note
            whose mark is gone at step start is dropped with a log line.
            Items: {id, mode (word), start, end, by, note, reason?, pins?}. claude_step.run_batched (batches of 8,
            prompts/notes.md, input movie) must answer every id; answers are
            {id, status: "done", reply, change: null | {start?, end?, mode?,
            gain_db?}, needs_ed?}. All answers go in ONE projects.update_marks
            write, each touching only its own mark (by id):
              - reply goes to mark.reply, status "done";
              - change (mode word -> C/M/B/P) is applied to that mark only,
                Ed's marks too (the prompt tells Claude to change his marks
                only when his note asks); a new pan, or a blur without a
                shape, adds a need line (Ed sets it in the mark tool);
              - a mark that differs from what Ed sent or from the step-start
                snapshot (Ed edited it after Send) gets the reply but no
                change, plus the need "Mark changed since notes were sent:
                m:ss" when a change was given; it stays open if Ed rewrote
                its note, and keeps his status if he set it OK;
              - needs_ed: true (Claude could not act), a change that gives
                no valid span, or a gain_db change not allowed by ruling R33
                (only on a resulting M mark, only < 0, never on a swear mute:
                is_swear_mute): reply only, status stays "open", a need line;
              - an answer for a mark that is gone is dropped with a log line.
            A mark already equal to its answered form (a restart after the
            write) is left alone, so a rerun writes nothing twice.
            Output {ok, answers, done, changed, open, dropped, needs}.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

import editorconf
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import reasons

HERE = os.path.dirname(os.path.abspath(__file__))
_marker = os.path.join(os.path.dirname(HERE), "marker")
if _marker not in sys.path:
    sys.path.insert(0, _marker)
import projects  # noqa: E402

API = os.environ.get("EDITOR_API", "http://%s:8766" % editorconf.LAN_IP)
IN_DIR = os.environ.get("JOB_VIDEOS_IN", editorconf.VIDEOS + "/in/movies")
CONTAINER_IN = "/videos/in/movies"
SCENEFIND = os.environ.get("JOB_SCENEFIND") or os.path.join(claude_step.work_root(), "scenefind.py")
FINDS_DIR = os.path.join(os.path.dirname(SCENEFIND), "finds")
SCAN2_SCRIPT = os.environ.get("JOB_SCAN2", "/work/tools/scan2.py")
EDITOR = "video-editor"

SCAN_TIMEOUT = 6 * 3600
SCAN2_TIMEOUT = 6 * 3600
SUB_FETCH_POLLS = 60      # x 5 s, as scenefind
ALIGN_POLLS = 240         # x 5 s, as scenefind
MIN_SOUND_NOTES = 5       # scenefind: fewer bracketed notes = not hearing-impaired
SCAN2_FPS = 1.0
SCAN2_THR = 0.6
SCAN2_GAP = 5.0           # hits this close (s) form one range
MERGE_WITHIN = 10.0       # candidates this close (s) are merged
MAX_CANDIDATE = 120.0     # a merged chain longer than this (s) is split at its widest gaps
GUIDE_CATEGORIES = ("nudity", "sex_seen", "hot_heavy", "sex_heard")   # the filter scene keys
GUIDE_PAD = 60.0          # guide times are rough: look this far (s) each side
WHY_ORDER = ("picture", "sound", "vit", "guide")
EVIDENCE_BODY = 0.6       # PICTURE body score that counts as real evidence (ruling R37)
SCAN_KINDS = {"STRONG": ("picture", "sound"), "PICTURE": ("picture",), "SOUND": ("sound",)}
SCENE_FIELDS = ("kind", "start", "end", "body", "n", "notes")

SKIPPED = "all scene types on Leave"
SCAN_MAX = 999            # scenefind --max: keep every candidate
NOT_DONE = "NOT DONE:"   # these needs go first in every report; they never stop the job
NO_GUIDE_NEED = ("NOT DONE: parents-guide check, no guide lists this film; "
                 "scene list is from the detectors only.")
NO_SUBS_NEED = ("NOT DONE: sex-sound scan, no hearing-impaired captions found (tried: %s). "
                "Add a .srt with [sound] notes next to the movie and press Retry to run it.")
NO_SUBS_PREFIX = "NOT DONE: sex-sound scan"
SUBS_TRIED = "yts-subs, OpenSubtitles"


def no_subs_need(tried=None):
    """The NO_SUBS_NEED line naming the sources the fetch tried."""
    return NO_SUBS_NEED % ((tried or "").strip() or SUBS_TRIED)


def _tried(msg):
    """The sources a sub fetch reported ("... (tried: a, b)" or "tried: a, b"), or None."""
    m = re.search(r"tried: ([^)\n]+)", msg or "")
    return m.group(1).strip() if m else None
ALIGN_NEED = "subtitles not time-matched (shift 0 used): check sound-scan and swear times"

_BR = re.compile(r"[\[\(][^\]\)]{2,60}[\]\)]")  # scenefind's bracketed sound note


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def _sleep(s):
    time.sleep(s)


# ---- editor API (patched in tests) ----

def _post(path, body):
    r = urllib.request.Request(API + path, json.dumps(body).encode(),
                               {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=60).read())


def _get(path):
    return json.loads(urllib.request.urlopen(API + path, timeout=60).read())


def _wait_job(jid, polls):
    j = {}
    for _ in range(polls):
        j = _get("/api/job/" + jid)
        if j.get("state") != "running":
            break
        _sleep(5)
    return j


# ---- helpers ----

def finds_slug(movie):
    """scenefind's folder name for a movie (mirrors scenefind.py; two films whose names
    share the first 40 characters share it)."""
    return re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(movie)[0]).strip("_")[:40]


def cache_slug(movie):
    """The runner's own picture-scan cache folder: scenefind's slug plus a short hash of
    the full file name, so it is never shared between two films."""
    return "%s_%s" % (finds_slug(movie), hashlib.sha1(movie.encode("utf-8")).hexdigest()[:8])


def movie_stamp(movie):
    """{movie, size, mtime} of the file in /videos/in, or None if it cannot be read."""
    try:
        st = os.stat(os.path.join(IN_DIR, movie))
    except OSError:
        return None
    return {"movie": movie, "size": st.st_size, "mtime": st.st_mtime}


def _scan_cache(movie):
    d = os.path.join(FINDS_DIR, cache_slug(movie))
    return os.path.join(d, "scan.json"), os.path.join(d, "scan.meta.json")


def cached_scan(movie):
    """Path of a picture scan made from this very file (name, size and mtime match its
    sidecar), else None."""
    scan, meta = _scan_cache(movie)
    stamp = movie_stamp(movie)
    prev = _read_json(scan)
    if (stamp is None or _read_json(meta) != stamp
            or not (isinstance(prev, dict) and isinstance(prev.get("samples"), list))):
        return None
    return scan


def keep_scan(movie, src, stamp):
    """Copy scenefind's fresh scan.json into the runner's cache with its sidecar (stamp
    taken before the scan). Best effort: a missing cache only costs a new scan."""
    scan, meta = _scan_cache(movie)
    data = _read_json(src)
    if stamp is None or stamp != movie_stamp(movie) or not (
            isinstance(data, dict) and isinstance(data.get("samples"), list)):
        return
    try:
        os.makedirs(os.path.dirname(scan), exist_ok=True)
        if os.path.exists(meta):
            os.unlink(meta)  # the sidecar goes last, so a cut-short copy never matches
        _write_json(scan, data)
        _write_json(meta, stamp)
    except OSError:
        pass


def title_query(movie):
    """scenefind's search text for a movie file name.

    Mirrors title_query() in scenefind.py (lines 49-56), which cannot be
    imported: it runs main() at import."""
    t = re.sub(r"[._]+", " ", os.path.splitext(movie)[0])
    e = re.search(r"\bS(\d{1,2})E(\d{1,3})\b", t, re.I)
    if e and e.start() > 0:      # a TV episode: "<series> SxxExx"
        return "%s S%02dE%02d" % (t[:e.start()].strip(" ([-"), int(e.group(1)), int(e.group(2)))
    m = re.search(r"\b(19|20)\d\d\b", t)
    return (t[:m.start()] if m and m.start() > 0 else t).strip(" ([-")


def best_srt(movie):
    """(name, bracketed note count) of the best .srt next to the movie, or None.

    Mirrors best_srt() in scenefind.py (lines 23-29), same BR regex (line 18)."""
    stem = os.path.splitext(movie)[0]
    best = None
    try:
        names = sorted(os.listdir(IN_DIR))
    except OSError:
        return None
    for f in names:
        if f.startswith(stem) and f.lower().endswith(".srt"):
            with open(os.path.join(IN_DIR, f), encoding="utf-8", errors="ignore") as fh:
                n = len(_BR.findall(fh.read()))
            if best is None or n > best[1]:
                best = (f, n)
    return best


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path, obj):
    claude_step._write_json(path, obj)


def _scratch(projdir, name):
    return os.path.join(projdir, "scratch", name)


def _step_output(projdir, step_id):
    step = next(s for s in cl.CLEAN_STEPS if s.id == step_id)
    data = _read_json(cl.out_path(projdir, step))
    if not isinstance(data, dict):
        raise cl.Invalid(["no recorded output from step %s" % step_id])
    return data


def add_needs(root, slug, lines):
    """projects.add_needs (append, no duplicates, no rev bump); nothing for no lines."""
    if lines:
        projects.add_needs(root, slug, lines)


def _run(name, argv, timeout, log_path, cwd=None, on_kill=None):
    """Run argv, output to log_path (text). Returns (exit code, last log lines).

    Timeout -> kill the process group, call on_kill, raise claude_step.StepTimeout (an
    Invalid). Any other exception while waiting (SIGTERM) also kills it, then re-raises."""
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            claude_step._kill_group(proc)
            if on_kill:
                on_kill()
            raise claude_step.StepTimeout(["%s: no result within %d s" % (name, timeout)])
        except BaseException:
            claude_step._kill_group(proc)
            if on_kill:
                on_kill()
            raise
    with open(log_path, encoding="utf-8", errors="replace") as f:
        tail = [l.strip() for l in f.read().splitlines() if l.strip()][-3:]
    return rc, " | ".join(tail)[-400:]


def _log(projdir, stem):
    scratch = os.path.join(projdir, "scratch")
    os.makedirs(scratch, exist_ok=True)
    return claude_step._log_path(scratch, stem)


def scene_actions(req):
    """{scene key: action} from the request's filters (else the project's)."""
    prof = req.get("filters")
    if not isinstance(prof, dict):
        try:
            prof = projects.load(req["root"], req["slug"]).get("filters")
        except (OSError, ValueError, KeyError):
            prof = None
    scenes = prof.get("scenes") if isinstance(prof, dict) else None
    if not isinstance(scenes, dict):
        return {}
    return {k: v.get("value") for k, v in scenes.items() if isinstance(v, dict)}


def all_leave(req):
    """True when every scene action in the filters is Leave (words-only job)."""
    actions = scene_actions(req)
    return bool(actions) and all(v == "leave" for v in actions.values())


def _skipped(**fields):
    return dict({"ok": True, "skipped": SKIPPED}, **fields)


# ---- pure merges ----

def vit_ranges(scores, thr=SCAN2_THR, gap=SCAN2_GAP, step=1.0 / SCAN2_FPS):
    """[[t, score], ...] -> [{t0, t1, max, n}] for scores >= thr.

    Hits no more than `gap` s apart form one range; a range ends one sample
    step after its last hit."""
    out = []
    for t, s in sorted((float(t), float(s)) for t, s in scores):
        if s < thr:
            continue
        if out and t - out[-1]["last"] <= gap:
            r = out[-1]
            r["last"] = t
            r["max"] = max(r["max"], s)
            r["n"] += 1
        else:
            out.append({"t0": t, "last": t, "max": s, "n": 1})
    return [{"t0": round(r["t0"], 3), "t1": round(r["last"] + step, 3),
             "max": round(r["max"], 4), "n": r["n"]} for r in out]


def split_chain(parts, cap=MAX_CANDIDATE):
    """Split a merged chain of (t0, t1, ...) parts (sorted by t0) that spans more than
    `cap` s at its widest internal gap, again for each half, until every piece is at most
    `cap` s or has no real gap (ruling I4: run 4's c001 grew to 137 s). Only a positive gap
    (nothing on either side covers it) is a split point, so pieces never overlap; a chain
    with no real gap stays one piece with the combined evidence."""
    if len(parts) < 2 or max(p[1] for p in parts) - parts[0][0] <= cap:
        return [parts]
    best, end = None, parts[0][1]
    for k in range(1, len(parts)):
        gap = parts[k][0] - end
        if best is None or gap > best[0]:
            best = (gap, k)
        end = max(end, parts[k][1])
    if best[0] <= 0:
        return [parts]
    k = best[1]
    return split_chain(parts[:k], cap) + split_chain(parts[k:], cap)


def merge_candidates(scan, vit, guide_items, within=MERGE_WITHIN, pad=GUIDE_PAD):
    """Union of scenefind candidates, ViT ranges and timed guide items.

    Spans no more than `within` s apart are merged; a merged chain over MAX_CANDIDATE s
    is split at its widest gaps (split_chain). Each result gets id
    c001.., why (subset of picture/sound/vit/guide, fixed order), notes and
    evidence (ruling R37: some part is STRONG, PICTURE with body >= EVIDENCE_BODY,
    or a ViT range of at least 2 frames)."""
    raw = []
    for c in scan:
        why = SCAN_KINDS.get(c.get("kind"), ("picture",))
        ev = c.get("kind") == "STRONG" or (c.get("kind") == "PICTURE" and _num(c.get("body"))
                                           and c["body"] >= EVIDENCE_BODY)
        raw.append((float(c["start"]), float(c["end"]), why, list(c.get("notes") or []), ev))
    for r in vit:
        raw.append((float(r["t0"]), float(r["t1"]), ("vit",), ["vit max %.2f" % r["max"]],
                    _num(r.get("n")) and r["n"] >= 2))  # one ViT frame is not evidence
    for g in guide_items:
        if not _num(g.get("t0")):
            continue
        t0 = float(g["t0"])
        t1 = float(g["t1"]) if _num(g.get("t1")) and g["t1"] >= t0 else t0
        raw.append((max(0.0, t0 - pad), t1 + pad, ("guide",), ["guide: " + g["text"]], False))
    raw.sort(key=lambda x: (x[0], x[1]))
    chains = []
    for part in raw:
        part = (max(0.0, part[0]),) + part[1:]
        if chains and part[0] - max(p[1] for p in chains[-1]) <= within:
            chains[-1].append(part)
        else:
            chains.append([part])
    merged = []
    for chain in chains:
        for piece in split_chain(chain):
            merged.append({"t0": piece[0][0], "t1": max(p[1] for p in piece),
                           "why": {w for p in piece for w in p[2]},
                           "notes": list(dict.fromkeys(n for p in piece for n in p[3])),
                           "evidence": any(p[4] for p in piece)})
    out = []
    for i, m in enumerate(merged, 1):
        t0 = round(m["t0"], 1)
        t1 = max(round(m["t1"], 1), t0 + 1.0)
        c = {"id": "c%03d" % i, "t0": t0, "t1": t1,
             "why": [w for w in WHY_ORDER if w in m["why"]]}
        if m["notes"]:
            c["notes"] = m["notes"]
        c["evidence"] = m["evidence"]
        out.append(c)
    return out


# ---- impls ----

def guides_impl(projdir, req):
    if all_leave(req):
        return _skipped(sites_tried=[], items=[], needs=[])
    try:
        title = projects.load(req["root"], req["slug"]).get("title")
    except (OSError, ValueError, KeyError):
        title = None
    if not _text(title):
        title = projects.title_from_file(req["movie"])
    data = claude_step.ask("guides", {"title": title, "movie_file": req["movie"]},
                           _scratch(projdir, "guides.json"), projdir=projdir)
    data.pop("skipped", None)  # only this module may mark a step skipped
    errors = validate_guides(data, projdir)
    if errors:
        raise cl.Invalid(errors)  # before touching the project
    needs = [] if data["items"] else [NO_GUIDE_NEED]
    keys = ("text", "sources", "t0", "t1", "category")
    projects.set_guide_items(req["root"], req["slug"],
                             [dict({k: it[k] for k in keys if k in it}, found_mark_id=None)
                              for it in data["items"]])
    add_needs(req["root"], req["slug"], needs)
    return dict(data, needs=needs)


def align(movie, name):
    """(shift, drift, msg) for a sidecar .srt; cached in scenefind's align.json.

    Mirrors align() in scenefind.py (lines 30-48): same API call and cache format."""
    out = os.path.join(FINDS_DIR, finds_slug(movie))
    cf = os.path.join(out, "align.json")
    c = _read_json(cf)
    if isinstance(c, dict) and c.get("name") == name:
        return float(c["shift"]), float(c["drift"]), str(c.get("msg", "")) + " (cached)"
    try:
        jid = _post("/api/align_subs", {"file": movie, "kind": "sidecar", "name": name})["id"]
        j = _wait_job(jid, ALIGN_POLLS)
    except Exception as e:
        return 0.0, 0.0, "ALIGN FAILED: %s" % e
    if j.get("state") != "done":
        return 0.0, 0.0, "ALIGN FAILED: %s" % j.get("msg")
    r = (float(j.get("shift") or 0), float(j.get("drift") or 0), str(j.get("msg", "")))
    try:
        os.makedirs(out, exist_ok=True)
        _write_json(cf, {"name": name, "shift": r[0], "drift": r[1], "msg": r[2]})
    except OSError:
        pass  # the cache only saves the scan step a second alignment
    return r


def subs_impl(projdir, req):
    movie = req["movie"]
    notes, needs = [], []
    b = best_srt(movie)
    tried = None
    fetched = False
    if not (b and b[1] >= MIN_SOUND_NOTES):
        try:
            jid = _post("/api/sub_fetch", {"file": movie, "query": title_query(movie)})["id"]
            j = _wait_job(jid, SUB_FETCH_POLLS)
            fetched = True
            tried = _tried(j.get("msg")) or tried
            notes.append("sub fetch: %s %s" % (j.get("state"), j.get("msg") or ""))
        except Exception as e:
            notes.append("sub fetch failed: %s" % e)
        b = best_srt(movie)
    srt, shift, drift, hi = None, 0.0, 0.0, False
    if b:
        srt = os.path.join(IN_DIR, b[0])
        hi = b[1] >= MIN_SOUND_NOTES
        shift, drift, msg = align(movie, b[0])
        notes.append("%s: %d sound notes; time match: %s" % (b[0], b[1], msg))
        if msg.startswith("ALIGN FAILED"):
            needs.append(ALIGN_NEED)
    else:
        notes.append("no .srt next to the movie")
    if not hi:
        needs.append(no_subs_need(tried if fetched else "none, caption fetch did not run"))
    add_needs(req["root"], req["slug"], needs)
    # kept on the project too: the lucky job (another run folder) reads the captions from it
    projects.set_subs(req["root"], req["slug"], {"srt": srt, "hi": hi, "shift": shift,
                                                 "drift": drift,
                                                 "alignment_ok": ALIGN_NEED not in needs})
    return {"ok": True, "srt": srt, "hi": hi, "shift": shift, "drift": drift,
            "notes": "; ".join(n.strip() for n in notes), "needs": needs}


def _left_out(report):
    """Candidates scenefind dropped over --max, from its report.md (0 if not said)."""
    try:
        with open(report, encoding="utf-8", errors="replace") as f:
            m = re.search(r"^(\d+) lower-ranked candidates were left out", f.read(), re.M)
    except OSError:
        return 0
    return int(m.group(1)) if m else 0


def scan_impl(projdir, req):
    if all_leave(req):
        return _skipped(candidates=[])
    movie = req["movie"]
    fdir = os.path.join(FINDS_DIR, finds_slug(movie))
    paths = {k: os.path.join(fdir, k + ".json") for k in ("scan", "sound", "candidates")}
    argv = [sys.executable, SCENEFIND, movie, "--max", str(SCAN_MAX)]
    stamp = movie_stamp(movie)
    reuse = cached_scan(movie)  # never scenefind's own folder: another film may share it
    if reuse:
        argv += ["--scan-json", reuse]
    start = time.time()
    rc, tail = _run("scenefind", argv, SCAN_TIMEOUT, _log(projdir, "scan"),
                    cwd=os.path.dirname(SCENEFIND))
    if rc != 0:
        raise cl.Invalid(["scenefind exit %s: %s" % (rc, tail)])
    try:
        fresh = os.path.getmtime(paths["candidates"]) >= start - 2
    except OSError:
        fresh = False
    cands = _read_json(paths["candidates"]) if fresh else None
    if not isinstance(cands, list):
        raise cl.Invalid(["scenefind wrote no new candidates.json: %s" % tail])
    if not reuse:
        keep_scan(movie, paths["scan"], stamp)
    sounds = _read_json(paths["sound"])
    report = os.path.join(fdir, "report.md")
    kept = [{k: c[k] for k in SCENE_FIELDS if k in c} for c in cands if isinstance(c, dict)]
    return {"ok": True, "candidates": kept, "kept": len(kept), "left_out": _left_out(report),
            "sound_notes": len(sounds) if isinstance(sounds, list) else 0,
            "finds_dir": fdir, "scan_json": paths["scan"], "sound_json": paths["sound"],
            "report": report}


def scan2_argv(movie, out, fps, thr, ranges=None):
    """docker exec command for scan2.py (movie: container path; out: host path;
    ranges: [[a, b]] seconds, else the whole film)."""
    argv = ["docker", "exec", EDITOR, "nice", "-n", "19", "python3", SCAN2_SCRIPT,
            movie, claude_step.container_path(out), "%g" % fps, "%g" % thr]
    if ranges:
        argv.append(",".join("%.2f-%.2f" % (a, b) for a, b in ranges))
    return argv


def _kill_scan2(out):
    try:
        subprocess.run(["docker", "exec", EDITOR, "pkill", "-f",
                        "scan2.py .* " + re.escape(claude_step.container_path(out))],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def _scan2_done(data, movie, fps, ranges=None):
    return (isinstance(data, dict) and data.get("done") is True and data.get("video") == movie
            and data.get("fps") == fps and isinstance(data.get("scores"), list)
            and (data.get("ranges") or None) == ([list(r) for r in ranges] if ranges else None))


def scan2_impl(projdir, req):
    if all_leave(req):
        return _skipped(fps=SCAN2_FPS, thr=SCAN2_THR, frames=0, hits=0, ranges=[])
    movie = CONTAINER_IN + "/" + req["movie"]
    out = _scratch(projdir, "scan2.json")
    data = _read_json(out)
    if not _scan2_done(data, movie, SCAN2_FPS):
        try:
            os.unlink(out)
        except FileNotFoundError:
            pass
        rc, tail = _run("scan2.py", scan2_argv(movie, out, SCAN2_FPS, SCAN2_THR), SCAN2_TIMEOUT,
                        _log(projdir, "scan2"), on_kill=lambda: _kill_scan2(out))
        if rc != 0:
            raise cl.Invalid(["scan2.py exit %s: %s" % (rc, tail)])
        data = _read_json(out)
        if not _scan2_done(data, movie, SCAN2_FPS):
            raise cl.Invalid(["scan2.py wrote no complete result: %s" % tail])
    scores = data["scores"]
    ranges = vit_ranges(scores, SCAN2_THR, SCAN2_GAP, 1.0 / SCAN2_FPS)
    return {"ok": True, "fps": SCAN2_FPS, "thr": SCAN2_THR, "frames": len(scores),
            "hits": sum(1 for _, s in scores if s >= SCAN2_THR), "ranges": ranges,
            "scores_file": out}


def candidates_impl(projdir, req):
    if all_leave(req):
        return _skipped(candidates=[])
    scan = _step_output(projdir, "scan")["candidates"]
    vit = _step_output(projdir, "scan2")["ranges"]
    items = _step_output(projdir, "guides").get("items") or []
    cands = merge_candidates(scan, vit, items)
    return {"ok": True, "candidates": cands,
            "summary": "%d candidates (%d guide items without a time)"
            % (len(cands), sum(1 for g in items if not _num(g.get("t0"))))}


def review_impl(projdir, req):
    if all_leave(req):
        try:
            os.unlink(claude_step.ids_path(projdir, "review"))
        except FileNotFoundError:
            pass
        return _skipped(answers=[])
    actions = scene_actions(req)
    cands = _step_output(projdir, "candidates")["candidates"]
    guides = cl.out_path(projdir, next(s for s in cl.CLEAN_STEPS if s.id == "guides"))
    inputs = {"movie": CONTAINER_IN + "/" + req["movie"], "guide_file": guides,
              "scene_actions": actions}
    items = [{k: v for k, v in c.items() if k != "evidence"} for c in cands]  # marks step only
    return claude_step.run_batched("review", items, "review", inputs, projdir)


# ---- notes ----

NOTE_MARK_MODES = {"cut": "C", "mute": "M", "blur": "B", "pan": "P"}
MODE_WORDS = {"C": "cut", "M": "mute", "B": "blur", "P": "pan", "S": "sound note",
              "N": "note", "D": "delete blur"}
CHANGED_NEED = "Mark changed since notes were sent: %s"
NOTE_NEED = "Note at %s: answered"   # ruling P7: no Claude text in a Needs line
BAD_CHANGE_NEED = "Note at %s: change not applied (%s)"
REPLY_LEFT_OUT = "reply left out"
PAN_NEED = "pan at %s: set the edge and centre in the mark tool"  # as steps_draft.pan_needs
BLUR_NEED = "blur at %s: draw the blur in the mark tool"


SWEAR_REASON = reasons.reason("word", "detector hit")   # the words step's mutes (steps_draft.word_marks)
LEGACY_SWEAR_REASON = "swear word"   # reason of mutes made before Plan 3 (resume, old projects)
WORD_SLACK = 0.05              # s: a mute covers a word with this slack (review.js mutes())
GAIN_MIN, GAIN_MAX = -60.0, -1.0   # dB range of a lowered (not silenced) mute (ruling R33)
MUSIC_REPLY = "music level changes come with the music tool"


def is_swear_mute(m, words=()):
    """A swear mute: the words step made it, or it covers a word of the Words found list
    (project.words, as the mark tool's own word mutes do). It must stay fully silent."""
    if not (isinstance(m, dict) and m.get("mode") == "M"):
        return False
    if m.get("by") == "claude" and m.get("reason") in (SWEAR_REASON, LEGACY_SWEAR_REASON):
        return True
    st, en = m.get("start"), m.get("end")
    if not (_num(st) and _num(en)):
        return False
    return any(isinstance(w, dict) and _num(w.get("t")) and _num(w.get("end"))
               and st <= w["t"] + WORD_SLACK and en >= w["end"] - WORD_SLACK for w in words)


def mute_gain(m, words=()):
    """dB an M mark is lowered by instead of silenced (gain_db < 0, clamped to -60..-1), or
    None: silence. A swear mute is always silent."""
    if not (isinstance(m, dict) and m.get("mode") == "M" and _num(m.get("gain_db"))
            and m["gain_db"] < 0) or is_swear_mute(m, words):
        return None
    return min(GAIN_MAX, max(GAIN_MIN, float(m["gain_db"])))


def gain_errors(new, before, words=()):
    """Why a note's gain_db change is not allowed (ruling R33), or None."""
    if new.get("mode") != "M":
        return "a level change works only on a mute"
    if not (_num(new.get("gain_db")) and new["gain_db"] < 0):
        return "a level change must lower the sound (negative dB)"
    if is_swear_mute(before, words) or is_swear_mute(new, words):
        return "a swear mute stays fully silent"
    return None


def mmss(t):
    t = int(max(0, t)) if _num(t) else 0
    return "%d:%02d" % (t // 60, t % 60)


def is_open_note(m):
    """An open request for the notes job: status "open", as the mark tool counts them
    for Send notes (a note, an S/N mark, or pins; the job never sets status)."""
    return isinstance(m, dict) and m.get("status") == "open"


def note_item(m, words=()):
    """What Claude is shown for one open note (no frames, times only)."""
    it = {"id": m["id"], "mode": MODE_WORDS.get(m.get("mode"), m.get("mode")),
          "start": m.get("start"), "end": m.get("end"),
          "by": "claude" if m.get("by") == "claude" else "ed", "note": m.get("note") or ""}
    if m.get("by") == "claude" and _text(m.get("reason")):
        it["reason"] = m["reason"]
    if m.get("pins"):
        it["pins"] = m["pins"]
    if _num(m.get("gain_db")):
        it["gain_db"] = m["gain_db"]
    if is_swear_mute(m, words):
        it["swear"] = True
    return it


def notes_snapshot(projdir, root, slug):
    """The marks as they were when this run first asked about the notes (kept in scratch)."""
    path = _scratch(projdir, "notes-snapshot.json")
    snap = _read_json(path)
    if isinstance(snap, dict) and isinstance(snap.get("marks"), list):
        return snap["marks"]
    got = []

    def fn(marks):  # update_marks gives id-less marks an id (written only if it did)
        got[:] = marks
        return marks
    projects.update_marks(root, slug, fn)
    _write_json(path, {"marks": got})
    return got


def _change_errors(m):
    st, en = m.get("start"), m.get("end")
    if not (_num(st) and _num(en) and st >= 0):
        return "start and end must be seconds"
    if m.get("mode") in ("C", "M", "B", "P") and not st < en:
        return "end must be after start"
    if not st <= en:
        return "end must not be before start"
    return None


def film_duration(movie):
    """The film's length in seconds (ffprobe in the container, cached), or None."""
    from jobrun import steps_draft  # steps_draft imports this module
    try:
        d = steps_draft.probe(movie)["dur"]
    except (cl.Invalid, OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None
    return d if _num(d) and d > 0 else None


def answered(snap, a, words=(), dur=None):
    """(the snapshot mark with answer a applied, outcome, need line or None).

    outcome: "changed", "done" or "open". With the film's length `dur` known, a changed
    end past it is clamped to it and a changed start at or past it is not applied."""
    m = dict(snap, reply=reasons.clean_story(a["reply"]) or REPLY_LEFT_OUT)
    at = mmss(snap.get("start"))
    if a.get("needs_ed"):
        m["status"] = "open"
        return m, "open", NOTE_NEED % at
    ch = a.get("change") or {}
    if not ch:
        m["status"] = "done"
        return m, "done", None
    new = dict(m, status="done")
    for k in ("start", "end", "gain_db"):
        if k in ch:
            new[k] = ch[k]
    if "mode" in ch:
        new["mode"] = NOTE_MARK_MODES[ch["mode"]]
        if new["mode"] in ("B", "P") and not isinstance(new.get("pts"), list):
            new["pts"] = []
    if dur and ("start" in ch or "end" in ch) and _num(new.get("start")):
        if new["start"] >= dur:
            new = None
        elif _num(new.get("end")) and new["end"] > dur:
            new["end"] = round(float(dur), 3)
    why = ("the time is past the end of the film (%s)" % mmss(dur) if new is None
           else _change_errors(new))
    if not why and "gain_db" in ch:
        why = gain_errors(new, snap, words)
    if why:
        need = BAD_CHANGE_NEED % (at, why)
        m["status"] = "open"
        m["reply"] = "Not changed: %s. %s" % (why, m["reply"])
        return m, "open", need
    need = None
    if new["mode"] == "P" and snap.get("mode") != "P":
        need = PAN_NEED % mmss(new["start"])
    elif new["mode"] == "B" and not any(isinstance(q, dict) and q.get("w") for q in new["pts"]):
        need = BLUR_NEED % mmss(new["start"])   # the blur step tracks only untouched claude marks
    return new, "changed", need


def _sent(m):
    return {k: m.get(k) for k in projects.NOTE_SNAPSHOT_KEYS}


def sent_notes(req, full):
    """The open notes as Ed sent them: the request's snapshot (server.py, ruling R31), or for
    an old request without one, the open marks of the step-start snapshot."""
    snap = req.get("snapshot")
    if isinstance(snap, list):
        return [r for r in snap if isinstance(r, dict) and _text(r.get("id"))]
    return [_sent(m) for m in full if is_open_note(m) and m.get("id")]


def apply_notes(root, slug, full, sent, answers, log, words=(), dur=None):
    """Write every answer in one locked update_marks; returns the outcome lists.

    full: step-start marks (the base an answer is applied to); sent: {id: fields at Send}.
    A mark is untouched when it still equals its step-start form and that form still has
    the fields Ed sent; anything else is an edit made after Send."""
    base_by = {m["id"]: m for m in full if isinstance(m, dict) and m.get("id")}
    res = {"done": [], "changed": [], "open": [], "dropped": [], "needs": []}

    def fn(marks):
        for k in res:
            del res[k][:]
        where = {m.get("id"): i for i, m in enumerate(marks) if isinstance(m, dict)}
        for a in answers:
            i = where.get(a["id"])
            if i is None or a["id"] not in base_by:
                res["dropped"].append(a["id"])
                continue
            cur, base, at_send = marks[i], base_by[a["id"]], sent[a["id"]]
            want, outcome, need = answered(base, a, words, dur)
            if cur == want or (cur == base and _sent(base) == at_send):
                marks[i] = want                # untouched, or already applied (restart)
            else:                              # Ed edited it after sending notes
                outcome = "done"
                marks[i] = dict(cur, reply=want["reply"])
                if a.get("needs_ed"):
                    outcome, need = "open", NOTE_NEED % mmss(cur.get("start"))
                    marks[i]["status"] = "open"
                elif cur.get("note") != at_send.get("note"):
                    outcome, need = "open", None   # his newer note still waits for an answer
                else:
                    if cur.get("status") == "open":   # never undo his OK
                        marks[i]["status"] = "done"
                    need = (CHANGED_NEED % mmss(at_send.get("start"))
                            if a.get("change") else None)
            res[outcome].append(a["id"])
            if outcome == "changed":
                res["done"].append(a["id"])
            if need:
                res["needs"].append(need)
        return marks
    projects.update_marks(root, slug, fn)
    for i in res["dropped"]:
        log("notes: answer for mark %s dropped: the mark no longer exists" % i)
    return res


def notes_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    proj = projects.load(root, slug)
    src = (proj.get("source") or {}).get("file")
    movie = src if _text(src) else CONTAINER_IN + "/" + str(req.get("movie"))
    full = notes_snapshot(projdir, root, slug)
    base_by = {m["id"]: m for m in full if isinstance(m, dict) and m.get("id")}
    sent = {r["id"]: r for r in sent_notes(req, full)}
    gone = [i for i in sent if i not in base_by]   # deleted before the step started
    for i in gone:
        projects.job_update(root, slug, log="notes: note on mark %s dropped: the mark no "
                            "longer exists" % i)
    words = proj.get("words") if isinstance(proj.get("words"), list) else []
    items = [note_item(dict(base_by[i], **r), words) for i, r in sent.items() if i in base_by]
    data = claude_step.run_batched("notes", items, "notes", {"movie": movie}, projdir)
    if not items:
        return dict(data, done=[], changed=[], open=[], dropped=gone, needs=[],
                    summary="no open notes")
    res = apply_notes(root, slug, full, sent, data["answers"],
                      lambda line: projects.job_update(root, slug, log=line), words,
                      film_duration(movie))
    res["dropped"] = gone + res["dropped"]
    add_needs(root, slug, res["needs"])
    return dict(data, summary="%d notes answered, %d marks changed, %d left open, %d dropped"
                % (len(items), len(res["changed"]), len(res["open"]), len(res["dropped"])),
                **res)


# ---- validators ----

def _ok(data):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    return []


def validate_guides(data, projdir, legacy=False):
    """legacy=True (a recorded output, checked on resume): items may lack a category."""
    e = _ok(data)
    if e:
        return e
    sites, items = data.get("sites_tried"), data.get("items")
    if not isinstance(sites, list) or not all(_text(s) for s in sites):
        e.append("sites_tried must be a list of site names")
    if not isinstance(items, list):
        return e + ["items must be a list"]
    for i, it in enumerate(items):
        if not isinstance(it, dict) or not _text(it.get("text")):
            e.append("item %d: text must be a non-empty string" % i)
            continue
        src = it.get("sources")
        if not isinstance(src, list) or not all(_text(s) for s in src):
            e.append("item %d: sources must be a list of site names" % i)
        for k in ("t0", "t1"):
            if k in it and not (_num(it[k]) and it[k] >= 0):
                e.append("item %d: %s must be seconds (a number)" % (i, k))
        if it.get("category") not in GUIDE_CATEGORIES and not (legacy and "category" not in it):
            e.append("item %d: category must be one of %s" % (i, "/".join(GUIDE_CATEGORIES)))
    if "needs" in data and not (isinstance(data["needs"], list)
                                and all(_text(n) for n in data["needs"])):
        e.append("needs must be a list of strings")
    if (not e and not items and data.get("skipped") != SKIPPED
            and len({s.strip().lower() for s in sites}) < 4):
        e.append("no items and fewer than 4 sites tried")
    return e


def validate_subs(data, projdir):
    e = _ok(data)
    if e:
        return e
    if data.get("srt") is not None and not _text(data.get("srt")):
        e.append("srt must be a path or null")
    if not (_num(data.get("shift")) and _num(data.get("drift"))):
        e.append("shift and drift must be numbers")
    if not isinstance(data.get("notes"), str):
        e.append("notes must be a string")
    needs = data.get("needs")
    if not isinstance(needs, list) or not all(_text(n) for n in needs):
        e.append("needs must be a list of strings")
    elif data.get("srt") is None and not any(n.startswith(NO_SUBS_PREFIX) for n in needs):
        e.append("srt null needs a line starting %r" % NO_SUBS_PREFIX)
    return e


def _span_errors(rows, a, b, label):
    e = []
    for i, r in enumerate(rows):
        if not (isinstance(r, dict) and _num(r.get(a)) and _num(r.get(b))
                and 0 <= r[a] <= r[b]):
            e.append("%s %d: %s/%s must be numbers with 0 <= %s <= %s" % (label, i, a, b, a, b))
    return e


def validate_scan(data, projdir):
    e = _ok(data)
    if e:
        return e
    c = data.get("candidates")
    if not isinstance(c, list):
        return ["candidates must be a list"]
    return _span_errors(c, "start", "end", "candidate")


def validate_scan2(data, projdir):
    e = _ok(data)
    if e:
        return e
    skipped = data.get("skipped") == SKIPPED
    if not (isinstance(data.get("frames"), int) and (data["frames"] > 0 or skipped)):
        e.append("frames must be a positive count (the whole film is scanned)")
    r = data.get("ranges")
    if not isinstance(r, list):
        return e + ["ranges must be a list"]
    if skipped and r:
        e.append("a skipped scan2 has no ranges")
    return e + _span_errors(r, "t0", "t1", "range")


def validate_candidates(data, projdir):
    e = _ok(data)
    if e:
        return e
    cands = data.get("candidates")
    if not isinstance(cands, list):
        return ["candidates must be a list"]
    seen = set()
    for i, c in enumerate(cands):
        if not isinstance(c, dict):
            e.append("candidate %d must be an object" % i)
            continue
        cid = c.get("id")
        if not (isinstance(cid, str) and re.fullmatch(r"c\d{3,}", cid)) or cid in seen:
            e.append("candidate %d: id must be a unique c001-style id" % i)
        seen.add(cid)
        if not (_num(c.get("t0")) and _num(c.get("t1")) and 0 <= c["t0"] < c["t1"]):
            e.append("candidate %s: t0 < t1 (seconds) required" % cid)
        why = c.get("why")
        if not (isinstance(why, list) and why and all(w in WHY_ORDER for w in why)):
            e.append("candidate %s: why must list some of %s" % (cid, "/".join(WHY_ORDER)))
        if "evidence" in c and not isinstance(c["evidence"], bool):  # absent: older output
            e.append("candidate %s: evidence must be true or false" % cid)
    return e


IMPLS = {"guides": guides_impl, "subs": subs_impl, "scan": scan_impl, "scan2": scan2_impl,
         "candidates": candidates_impl, "review": review_impl, "notes": notes_impl}
VALIDATORS = {"guides": validate_guides, "subs": validate_subs, "scan": validate_scan,
              "scan2": validate_scan2, "candidates": validate_candidates}
OLD_SUBS_NEED = "subtitles need clicks: sound scan skipped"   # before the NOT DONE wording


def _legacy_subs(data, projdir):
    """A recorded subs output with the old needs line (checked on resume)."""
    if isinstance(data, dict) and isinstance(data.get("needs"), list):
        needs = [OLD_SUBS_NEED if n == OLD_SUBS_NEED else n for n in data["needs"]]
        if data.get("srt") is None and OLD_SUBS_NEED in needs:
            data = dict(data, needs=[no_subs_need() if n == OLD_SUBS_NEED else n for n in needs])
    return validate_subs(data, projdir)


RESUME_VALIDATORS = {"subs": _legacy_subs, "guides": lambda data, projdir: validate_guides(data, projdir, legacy=True)}


def register(register_impl):
    """Install the impls (via the runner's register_impl) and validators.

    The review and notes validators come from claude_step.register_validators()."""
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn, resume=RESUME_VALIDATORS.get(sid))
