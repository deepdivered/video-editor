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
            needs added: {ok, sites_tried, items:[{text, sources, t0?, t1?}],
            needs}. Valid if items is non-empty or sites_tried names >= 4
            different sites. Also writes project.guide_items =
            [{text, sources, t0?, t1?, found_mark_id: null}]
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
            cwd its folder, 6 h timeout; with --scan-json when finds/<slug>/scan.json
            already holds a picture scan. Its candidates.json is copied in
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
            Guide items without t0 make no candidate; the review prompt sees
            them in the guides output file.
review      claude_step.run_batched over the candidates (batches of 8) with
            prompts/review.md; inputs: movie (container path), guide_file (the
            recorded guides output), scene_actions. When every scene action
            is "leave" it records {ok, answers:[]} without asking and removes
            a stale scratch/review-ids.json (ruling R10).
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

from jobrun import checklist as cl
from jobrun import claude_step

HERE = os.path.dirname(os.path.abspath(__file__))
_marker = os.path.join(os.path.dirname(HERE), "marker")
if _marker not in sys.path:
    sys.path.insert(0, _marker)
import projects  # noqa: E402

API = os.environ.get("EDITOR_API", "http://192.168.1.111:8766")
IN_DIR = os.environ.get("JOB_VIDEOS_IN", "/srv/mergerfs/storage/storage/videos/in")
CONTAINER_IN = "/videos/in"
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
GUIDE_PAD = 60.0          # guide times are rough: look this far (s) each side
WHY_ORDER = ("picture", "sound", "vit", "guide")
SCAN_KINDS = {"STRONG": ("picture", "sound"), "PICTURE": ("picture",), "SOUND": ("sound",)}
SCENE_FIELDS = ("kind", "start", "end", "body", "n", "notes")

SKIPPED = "all scene types on Leave"
SCAN_MAX = 999            # scenefind --max: keep every candidate
NO_GUIDE_NEED = "no parents guide lists this film: scene list is detector-only"
NO_SUBS_NEED = "subtitles need clicks: sound scan skipped"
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
    """scenefind's folder name for a movie."""
    return re.sub(r"[^A-Za-z0-9]+", "_", os.path.splitext(movie)[0]).strip("_")[:40]


def title_query(movie):
    """scenefind's search text for a movie file name.

    Mirrors title_query() in scenefind.py (lines 49-52), which cannot be
    imported: it runs main() at import."""
    t = re.sub(r"[._]+", " ", os.path.splitext(movie)[0])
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

    Timeout -> kill the process group, call on_kill, raise Invalid. Any other
    exception while waiting (SIGTERM) also kills it, then re-raises."""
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
            raise cl.Invalid(["%s: no result within %d s" % (name, timeout)])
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


def merge_candidates(scan, vit, guide_items, within=MERGE_WITHIN, pad=GUIDE_PAD):
    """Union of scenefind candidates, ViT ranges and timed guide items.

    Spans no more than `within` s apart are merged. Each result gets id
    c001.., why (subset of picture/sound/vit/guide, fixed order) and notes."""
    raw = []
    for c in scan:
        why = SCAN_KINDS.get(c.get("kind"), ("picture",))
        raw.append((float(c["start"]), float(c["end"]), why, list(c.get("notes") or [])))
    for r in vit:
        raw.append((float(r["t0"]), float(r["t1"]), ("vit",), ["vit max %.2f" % r["max"]]))
    for g in guide_items:
        if not _num(g.get("t0")):
            continue
        t0 = float(g["t0"])
        t1 = float(g["t1"]) if _num(g.get("t1")) and g["t1"] >= t0 else t0
        raw.append((max(0.0, t0 - pad), t1 + pad, ("guide",), ["guide: " + g["text"]]))
    raw.sort(key=lambda x: (x[0], x[1]))
    merged = []
    for t0, t1, why, notes in raw:
        t0 = max(0.0, t0)
        if merged and t0 - merged[-1]["t1"] <= within:
            m = merged[-1]
            m["t1"] = max(m["t1"], t1)
            m["why"].update(why)
            m["notes"] += [n for n in notes if n not in m["notes"]]
        else:
            merged.append({"t0": t0, "t1": t1, "why": set(why), "notes": list(notes)})
    out = []
    for i, m in enumerate(merged, 1):
        t0 = round(m["t0"], 1)
        t1 = max(round(m["t1"], 1), t0 + 1.0)
        c = {"id": "c%03d" % i, "t0": t0, "t1": t1,
             "why": [w for w in WHY_ORDER if w in m["why"]]}
        if m["notes"]:
            c["notes"] = m["notes"]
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
    keys = ("text", "sources", "t0", "t1")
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
    if not (b and b[1] >= MIN_SOUND_NOTES):
        try:
            jid = _post("/api/sub_fetch", {"file": movie, "query": title_query(movie)})["id"]
            j = _wait_job(jid, SUB_FETCH_POLLS)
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
        needs.append(NO_SUBS_NEED)
    add_needs(req["root"], req["slug"], needs)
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
    prev = _read_json(paths["scan"])
    if isinstance(prev, dict) and isinstance(prev.get("samples"), list):
        argv += ["--scan-json", paths["scan"]]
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
    sounds = _read_json(paths["sound"])
    report = os.path.join(fdir, "report.md")
    kept = [{k: c[k] for k in SCENE_FIELDS if k in c} for c in cands if isinstance(c, dict)]
    return {"ok": True, "candidates": kept, "kept": len(kept), "left_out": _left_out(report),
            "sound_notes": len(sounds) if isinstance(sounds, list) else 0,
            "finds_dir": fdir, "scan_json": paths["scan"], "sound_json": paths["sound"],
            "report": report}


def scan2_argv(movie, out, fps, thr):
    """docker exec command for scan2.py (movie: container path; out: host path)."""
    return ["docker", "exec", EDITOR, "nice", "-n", "19", "python3", SCAN2_SCRIPT,
            movie, claude_step.container_path(out), "%g" % fps, "%g" % thr]


def _kill_scan2(out):
    try:
        subprocess.run(["docker", "exec", EDITOR, "pkill", "-f",
                        "scan2.py .* " + re.escape(claude_step.container_path(out))],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def _scan2_done(data, movie, fps):
    return (isinstance(data, dict) and data.get("done") is True and data.get("video") == movie
            and data.get("fps") == fps and isinstance(data.get("scores"), list))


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
    return claude_step.run_batched("review", cands, "review", inputs, projdir)


# ---- validators ----

def _ok(data):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    return []


def validate_guides(data, projdir):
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
    elif data.get("srt") is None and NO_SUBS_NEED not in needs:
        e.append("srt null needs the line %r" % NO_SUBS_NEED)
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
    return e


IMPLS = {"guides": guides_impl, "subs": subs_impl, "scan": scan_impl, "scan2": scan2_impl,
         "candidates": candidates_impl, "review": review_impl}
VALIDATORS = {"guides": validate_guides, "subs": validate_subs, "scan": validate_scan,
              "scan2": validate_scan2, "candidates": validate_candidates}


def register(register_impl):
    """Install the impls (via the runner's register_impl) and validators.

    The review validator comes from claude_step.register_validators()."""
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn)
