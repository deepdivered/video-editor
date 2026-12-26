"""Judgment steps: one small headless `claude -p` call per step or per batch.

The only accepted answer is the JSON object Claude writes to `out_file`;
the chat text it prints is saved to a log for debugging and never parsed.

ask(prompt_name, inputs, out_file, timeout=1800, projdir=None, tools=None) -> dict
    out_file must be inside projdir/scratch/ (Claude may write only there;
    the step impl passes the data to record()).
    Fills prompts/<prompt_name>.md, deletes a stale out_file, runs
      claude -p <prompt> --output-format json --permission-mode dontAsk
             --add-dir <skills> --allowedTools <allow-list> (tools, when given, replaces the allow-list)
    with cwd = projdir, then reads out_file. Missing / not JSON / not an
    object -> checklist.Invalid. Timeout -> StepTimeout (an Invalid), after
    killing the whole process group (any other exception while waiting,
    e.g. SIGTERM's SystemExit, also kills it, then re-raises). Write/Edit
    are allowed only in projdir/scratch/. stdout/stderr tails go to
    projdir/scratch/<out stem>-<n>.log (text only).

batches(items, size=8) -> list of lists.

run_batched(step_id, items, prompt_name, inputs, projdir, size=8, timeout=1800, tools=None)
    Every item needs a unique `id`. The ids are stored in
    scratch/<step>-ids.json (the step validator checks against it). Batch k
    gets scratch/<step>-bNN-in.json ({"items": [...]}) and must write
    scratch/<step>-bNN.json = {"answers": [{"id": ...}, ...]} whose ids are
    exactly the batch ids, each answer passing ANSWER_CHECKS[prompt_name].
    A wrong answer (missing/extra/duplicate ids, a bad field, prose, no
    file, timeout) raises Invalid naming the batch ids at once; the
    runner's one step retry is the re-ask. A batch whose in-file matches
    the current items and inputs hash (other inputs, plus the content of
    any input that names a file) and whose answer file is already valid is
    reused, so the retry or a restart re-asks only unfinished batches. Returns {"ok": True, "answers": [...]} in input order.

Validators for `review` and `notes` (installed by register_validators(), which
the step modules call when they register their impls): ok is true, the
answer ids equal scratch/<step>-ids.json exactly and every answer passes
the same per-answer check; with no ids file, only
an empty answers list is valid (nothing was asked).

Placeholders: templates use {name} for simple identifiers; every one must be
given (KeyError otherwise). ask() adds: out_file, projdir, scratch,
container_projdir, container_scratch, skills_dir. run_batched() adds
batch_file and batch_ids. Per prompt the caller supplies:
    guides: title, movie_file
    review: movie (container path), guide_file, scene_actions
    notes:  movie (container path)
    joins:  file (the rendered file, container path)
    hits:   file (the rendered file, container path)

Env: CLAUDE_BIN (else ~/.local/bin/claude if present, else `claude` on PATH),
JOB_WORK (host work root, mounted at /work in the video-editor container),
JOB_SKILLS (skills folder; else the repo's skills/).
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile

import editorconf
from jobrun import checklist as cl
from jobrun import reasons

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
DEFAULT_WORK = editorconf.WORK
CONTAINER_WORK = "/work"
REPO_SKILLS = DEFAULT_WORK + "/skills"
HOME_CLAUDE = os.path.expanduser("~/.local/bin/claude")
LOG_TAIL = 8000
MAX_PROMPT = 100_000  # argv strings over 128 KiB fail; big data goes in files
_PLACEHOLDER = re.compile(r"\{([a-z_][a-z0-9_]*)\}")


class StepTimeout(cl.Invalid):
    """The claude call ran past its timeout and was killed."""


def claude_bin():
    if os.environ.get("CLAUDE_BIN"):
        return os.environ["CLAUDE_BIN"]
    if os.path.exists(HOME_CLAUDE):
        return HOME_CLAUDE
    return shutil.which("claude") or "claude"


def work_root():
    return os.environ.get("JOB_WORK") or DEFAULT_WORK


def skills_dir():
    if os.environ.get("JOB_SKILLS"):
        return os.environ["JOB_SKILLS"]
    beside = os.path.normpath(os.path.join(HERE, "..", "..", "skills"))
    return beside if os.path.isdir(beside) else REPO_SKILLS


def container_path(host_path):
    """Path of a host file inside the video-editor container (work -> /work)."""
    rel = os.path.relpath(os.path.abspath(host_path), os.path.abspath(work_root()))
    if rel == "." or rel.startswith(".."):
        return host_path
    return CONTAINER_WORK + "/" + rel


def _inside(path, folder):
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(folder))
    return rel != "." and not rel.startswith("..")


def common_inputs(projdir, out_file):
    scratch = os.path.join(projdir, "scratch")
    return {"out_file": out_file, "projdir": projdir, "scratch": scratch,
            "container_projdir": container_path(projdir),
            "container_scratch": container_path(scratch),
            "skills_dir": skills_dir()}


def fill(prompt_name, inputs):
    """Template text with every {name} replaced; KeyError for a missing one."""
    with open(os.path.join(PROMPTS, prompt_name + ".md"), encoding="utf-8") as f:
        text = f.read()
    missing = sorted({m for m in _PLACEHOLDER.findall(text) if m not in inputs})
    if missing:
        raise KeyError("prompt %s needs %s" % (prompt_name, ", ".join(missing)))

    def sub(m):
        v = inputs[m.group(1)]
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return _PLACEHOLDER.sub(sub, text)


def allowed_tools(projdir):
    """Allow-list from the Global Constraints (rule paths: // = absolute)."""
    p = os.path.abspath(projdir)
    w = os.path.join(p, "scratch")
    s = os.path.abspath(skills_dir())
    return ["Bash(docker exec video-editor:*)", "WebSearch", "WebFetch",
            "Read(/%s/**)" % p, "Write(/%s/**)" % w, "Edit(/%s/**)" % w,
            "Read(/%s/**)" % s, "Glob", "Grep"]


def command(prompt, projdir, tools=None):
    """tools: a narrower allow-list for this call (None = allowed_tools)."""
    return ([claude_bin(), "-p", prompt, "--output-format", "json",
             "--permission-mode", "dontAsk", "--add-dir", skills_dir(),
             "--allowedTools"] + (allowed_tools(projdir) if tools is None else list(tools)))


def _mkdir(path):
    os.makedirs(path, exist_ok=True)


def _log_path(scratch, stem):
    n = 1
    while os.path.exists(os.path.join(scratch, "%s-%d.log" % (stem, n))):
        n += 1
    return os.path.join(scratch, "%s-%d.log" % (stem, n))


def _tail(b):
    text = (b or b"").decode("utf-8", "replace")
    return text[-LOG_TAIL:]


def _kill_group(proc):
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return
        try:
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


def _drain(proc):
    """Remaining output after a kill; a grandchild holding the pipes cannot hang us."""
    try:
        return proc.communicate(timeout=10)
    except (subprocess.TimeoutExpired, ValueError, OSError):
        for pipe in (proc.stdout, proc.stderr):
            try:
                pipe.close()
            except (OSError, AttributeError):
                pass
        return b"", b""


def read_answer(out_file):
    """The JSON object in out_file, or Invalid saying what is wrong."""
    try:
        with open(out_file, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        raise cl.Invalid(["no answer file %s" % os.path.basename(out_file)])
    try:
        data = json.loads(text)
    except ValueError:
        raise cl.Invalid(["answer file %s is not JSON" % os.path.basename(out_file)])
    if not isinstance(data, dict):
        raise cl.Invalid(["answer file %s is not a JSON object"
                          % os.path.basename(out_file)])
    return data


def ask(prompt_name, inputs, out_file, timeout=1800, projdir=None, tools=None):
    projdir = projdir or inputs.get("projdir")
    if not projdir:
        raise ValueError("ask needs projdir")
    if not _inside(out_file, os.path.join(projdir, "scratch")):
        raise ValueError("out_file must be inside the run's scratch/: %s" % out_file)
    prompt = fill(prompt_name, dict(inputs, **common_inputs(projdir, out_file)))
    if len(prompt.encode("utf-8")) > MAX_PROMPT:
        raise ValueError("prompt %s too long; pass data in a file" % prompt_name)
    scratch = os.path.join(projdir, "scratch")
    _mkdir(scratch)
    _mkdir(os.path.dirname(out_file))
    try:
        os.unlink(out_file)
    except FileNotFoundError:
        pass
    proc = subprocess.Popen(command(prompt, projdir, tools), cwd=projdir,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True)
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        out, err = _drain(proc)
    except BaseException:  # SIGTERM -> SystemExit, Ctrl-C: leave no claude behind
        _kill_group(proc)
        _drain(proc)
        raise
    stem = os.path.splitext(os.path.basename(out_file))[0]
    with open(_log_path(scratch, stem), "w", encoding="utf-8") as f:
        f.write("prompt: %s\nexit: %s%s\n--- stdout (tail) ---\n%s\n--- stderr (tail) ---\n%s\n"
                % (prompt_name, proc.returncode, " (timed out)" if timed_out else "",
                   _tail(out), _tail(err)))
    if timed_out:
        try:  # a half-written answer from a killed call is not an answer
            os.unlink(out_file)
        except FileNotFoundError:
            pass
        raise StepTimeout(["%s: no answer within %d s" % (prompt_name, timeout)])
    return read_answer(out_file)


def batches(items, size=8):
    return [items[i:i + size] for i in range(0, len(items), size)]


# ---- batches ----

def ids_path(projdir, step_id):
    return os.path.join(projdir, "scratch", "%s-ids.json" % step_id)


def _write_json(path, obj):
    d = os.path.dirname(path)
    _mkdir(d)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        umask = os.umask(0)
        os.umask(umask)
        os.chmod(tmp, 0o666 & ~umask)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def id_errors(answers, want_ids):
    """Messages for answers whose ids are not exactly want_ids (empty = fine)."""
    if not isinstance(answers, list):
        return ["answers must be a list"]
    if not all(isinstance(a, dict) and "id" in a for a in answers):
        return ["every answer must be an object with an id"]
    got = [a["id"] for a in answers]
    key = json.dumps
    want = {key(i) for i in want_ids}
    have = {key(i) for i in got}
    errors = []
    missing = [i for i in want_ids if key(i) not in have]
    extra = [i for i in got if key(i) not in want]
    dups = sorted({key(i) for i in got if got.count(i) > 1})
    if missing:
        errors.append("missing ids %s" % ", ".join(map(str, missing)))
    if extra:
        errors.append("extra ids %s" % ", ".join(map(str, extra)))
    if dups:
        errors.append("duplicate ids %s" % ", ".join(dups))
    return errors


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _text(v):
    return isinstance(v, str) and v.strip() != ""


REVIEW_ACTIONS = ("cut", "blur", "pan", "mute", "leave")
FILTERS_JSON = os.path.join(HERE, "..", "marker", "filters.json")


def scene_keys():
    """The filter profile's scene keys (fixed: projects.validate_profile requires the defaults' keys)."""
    with open(FILTERS_JSON, encoding="utf-8") as f:
        return tuple(json.load(f)["scenes"])
NOTE_CHANGE_KEYS = ("start", "end", "mode", "gain_db")
NOTE_MODES = ("cut", "mute", "blur", "pan")   # change.mode words (mark modes C M B P)


def _check_review(a, legacy=False):
    """Shape of one review answer. `note` (one of reasons.REASON_NOTES) is required.
    legacy=True (an output recorded by an older run, checked on resume) also accepts the
    old free `reason` text with no `note`."""
    e = []
    if a.get("action") not in REVIEW_ACTIONS:
        e.append("action must be one of %s" % "/".join(REVIEW_ACTIONS))
    st, en = a.get("start"), a.get("end")
    if not (_num(st) and _num(en) and 0 <= st < en):
        e.append("start and end must be numbers with 0 <= start < end")
    if "note" in a or not (legacy and _text(a.get("reason"))):
        if a.get("note") not in reasons.REASON_NOTES:
            e.append("note must be one of %s" % " / ".join(reasons.REASON_NOTES))
    keys = scene_keys()
    if a.get("category") not in keys:
        e.append("category must be one of %s" % "/".join(keys))
    if not (_num(a.get("conf")) and 0 <= a["conf"] <= 1):
        e.append("conf must be a number from 0 to 1")
    if "unsure" in a and not isinstance(a["unsure"], bool):
        e.append("unsure must be true or false")
    if a.get("action") in ("blur", "pan") and a.get("unsure") is not True:
        e.append("blur/pan needs unsure: true")
    for k in ("story_note", "guide_item"):
        if k in a and not isinstance(a[k], str):
            e.append("%s must be a string" % k)
    return e


def _check_note(a, legacy=False):
    """legacy=True (a recorded output, checked on resume) skips the reply wording check."""
    e = []
    if a.get("status") != "done":
        e.append('status must be "done"')
    if not _text(a.get("reply")):
        e.append("reply must be a non-empty string")
    elif not legacy and reasons.clean_story(a["reply"]) is None:
        e.append("reply must be at most %d characters"
                 % reasons.STORY_MAX)
    ch = a.get("change", "missing")
    if ch is not None:
        if not isinstance(ch, dict):
            e.append("change must be null or an object")
        else:
            bad = [k for k in ch if k not in NOTE_CHANGE_KEYS]
            if bad:
                e.append("change has unknown keys %s" % ", ".join(map(str, bad)))
            for k in ("start", "end", "gain_db"):
                if k in ch and not _num(ch[k]):
                    e.append("change.%s must be a number" % k)
            if "mode" in ch and ch["mode"] not in NOTE_MODES:
                e.append("change.mode must be one of %s" % "/".join(NOTE_MODES))
    if "needs_ed" in a and not isinstance(a["needs_ed"], bool):
        e.append("needs_ed must be true or false")
    if a.get("needs_ed") is True and ch is not None:
        e.append("needs_ed: true goes with change: null")
    return e


REVIEW_SLACK = 60.0   # s: a review answer's span must overlap its candidate +- this


def _check_review_item(a, item):
    """The answer's span overlaps its candidate's t0..t1 +- REVIEW_SLACK (else it is
    about some other scene and the step retry asks again)."""
    st, en, t0, t1 = a.get("start"), a.get("end"), item.get("t0"), item.get("t1")
    if not (_num(st) and _num(en) and _num(t0) and _num(t1)):
        return []  # the shape check names bad times
    if en < t0 - REVIEW_SLACK or st > t1 + REVIEW_SLACK:
        return ["span %.1f-%.1f is not within %g s of the candidate %.1f-%.1f"
                % (st, en, REVIEW_SLACK, t0, t1)]
    return []


JOIN_ISSUES = ("none", "leaked picture", "flash of cut shot", "jump in look or size")


def _check_join(a):
    """One render join answer {id, ok, issue, conf}: ok true exactly when issue is "none"."""
    e = []
    if not isinstance(a.get("ok"), bool):
        e.append("ok must be true or false")
    if a.get("issue") not in JOIN_ISSUES:
        e.append("issue must be one of %s" % " / ".join(JOIN_ISSUES))
    elif isinstance(a.get("ok"), bool) and a["ok"] != (a["issue"] == "none"):
        e.append('ok must be true exactly when issue is "none"')
    if not (_num(a.get("conf")) and 0 <= a["conf"] <= 1):
        e.append("conf must be a number from 0 to 1")
    return e


HIT_ANSWERS = ("yes", "no", "unsure")


def _check_hit(a):
    """One picture-hit answer {id, nudity}: yes, no or unsure."""
    if a.get("nudity") not in HIT_ANSWERS:
        return ["nudity must be one of %s" % " / ".join(HIT_ANSWERS)]
    return []


LUCKY_DECISIONS = {"flag": ("ok", "cut"), "leave_cut": ("remove", "keep"),
                   "story_cut": ("keep", "split"),
                   "edges": ("spans", "keep")}   # as lucky.DECISIONS
LUCKY_NOTE_MAX = 120


def _lucky_spans_errors(sp):
    """spans: 1-4 [from, to] pairs of numbers, from < to, ascending and not overlapping."""
    if not (isinstance(sp, list) and 1 <= len(sp) <= 4):
        return ["spans must be 1 to 4 [from, to] pairs on spans"]
    prev = None
    for p in sp:
        if not (isinstance(p, list) and len(p) == 2 and all(_num(x) for x in p)):
            return ["each span must be two numbers [from, to]"]
        if not p[0] < p[1] or (prev is not None and p[0] < prev):
            return ["spans must have from < to, ascending, not overlapping"]
        prev = p[1]
    return []


def lucky_answer_errors(a, item):
    """One lucky answer {id, decision, keep?, unsure?, note?} against the item it answers:
    decision valid for the item's kind, keep two numbers only (and always) on split,
    unsure a bool, note at most LUCKY_NOTE_MAX characters."""
    e = []
    ok = LUCKY_DECISIONS.get(item.get("kind"), ())
    d = a.get("decision")
    if d not in ok:
        e.append("decision must be one of %s for a %s" % (" / ".join(ok), item.get("kind")))
    if d == "split":
        k = a.get("keep")
        if not (isinstance(k, list) and len(k) == 2 and all(_num(x) for x in k)):
            e.append("keep must be two numbers [from, to] on split")
    elif "keep" in a:
        e.append("keep only goes with split")
    if d == "spans":
        e += _lucky_spans_errors(a.get("spans"))
    elif "spans" in a:
        e.append("spans only goes with spans")
    if "unsure" in a and not isinstance(a["unsure"], bool):
        e.append("unsure must be true or false")
    if "note" in a and not (isinstance(a["note"], str) and len(a["note"]) <= LUCKY_NOTE_MAX):
        e.append("note must be a string of at most %d characters" % LUCKY_NOTE_MAX)
    return e


def _check_trim(a):
    """yt trim answer {id, start, end}: each a line number (int) or null; both keys required."""
    e = []
    for k in ("start", "end"):
        v = a.get(k, "missing")
        if v is not None and not (isinstance(v, int) and not isinstance(v, bool) and v >= 1):
            e.append("%s must be a line number or null" % k)
    return e


# prompt / step name -> per-answer check (list of problems)
ANSWER_CHECKS = {"review": _check_review, "notes": _check_note, "joins": _check_join,
                 "hits": _check_hit, "trim": _check_trim}
# the same for an already-recorded output (resume): old free-reason reviews stay valid
LEGACY_CHECKS = {"review": lambda a: _check_review(a, legacy=True),
                 "notes": lambda a: _check_note(a, legacy=True)}
# prompt name -> check of an answer against the item it answers (batch time)
ITEM_CHECKS = {"review": _check_review_item, "lucky": lucky_answer_errors}

BLURFIX_MAX = 40   # boxes in one blurfix answer


def check_blurfix_boxes(data, lo, hi):
    """Problems in a blurfix "boxes" answer for a mark span lo..hi (s).

    {"boxes": [{t, x, y, w, h}]}: t within lo-0.5..hi+0.5, x/y in 0..1,
    w/h in (0, 1], at most BLURFIX_MAX boxes; an empty list is valid."""
    boxes = data.get("boxes") if isinstance(data, dict) else None
    if not isinstance(boxes, list):
        return ["boxes must be a list"]
    if len(boxes) > BLURFIX_MAX:
        return ["at most %d boxes" % BLURFIX_MAX]
    e = []
    for i, b in enumerate(boxes):
        if not (isinstance(b, dict) and all(_num(b.get(k)) for k in "txywh")):
            e.append("box %d needs numbers t, x, y, w, h" % i)
            continue
        if not lo - 0.5 <= b["t"] <= hi + 0.5:
            e.append("box %d: t %.2f is outside the blur" % (i, b["t"]))
        if not (0 <= b["x"] <= 1 and 0 <= b["y"] <= 1):
            e.append("box %d: x and y must be fractions 0..1" % i)
        if not (0 < b["w"] <= 1 and 0 < b["h"] <= 1):
            e.append("box %d: w and h must be fractions in (0, 1]" % i)
    return e


def check_blurfix_still(data, lo, hi):
    """Problems in a blurfix "still_shows" answer: {"still_shows": [t, ...]} within lo-0.5..hi+0.5."""
    ts = data.get("still_shows") if isinstance(data, dict) else None
    if not (isinstance(ts, list) and all(_num(t) for t in ts)):
        return ["still_shows must be a list of times"]
    if len(ts) > BLURFIX_MAX:
        return ["at most %d times" % BLURFIX_MAX]
    return ["time %.2f is outside the blur" % t for t in ts if not lo - 0.5 <= t <= hi + 0.5]


BLURFIX_CHECKS = {"boxes": check_blurfix_boxes, "still_shows": check_blurfix_still}


def answer_errors(answers, want_ids, kind, items=None, legacy=False):
    """id_errors plus the per-answer shape check for `kind` (review/notes), and with the
    asked `items`, the check of each answer against its item."""
    errors = id_errors(answers, want_ids)
    if errors:
        return errors
    check = (LEGACY_CHECKS if legacy else {}).get(kind) or ANSWER_CHECKS.get(kind)
    if check:
        for a in answers:
            errors += ["id %s: %s" % (a["id"], m) for m in check(a)]
    icheck = ITEM_CHECKS.get(kind)
    if icheck and items is not None and not errors:
        by_id = {json.dumps(it["id"]): it for it in items}
        for a in answers:
            errors += ["id %s: %s" % (a["id"], m) for m in icheck(a, by_id[json.dumps(a["id"])])]
    return errors


def _inputs_hash(inputs):
    """Hash of the other prompt inputs; a value naming a file adds its content."""
    h = hashlib.sha256()
    for k in sorted(inputs):
        v = inputs[k]
        h.update(json.dumps([k, v], sort_keys=True, ensure_ascii=False).encode())
        if isinstance(v, str) and os.path.isfile(v):
            with open(v, "rb") as f:
                h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def _batch_answers(out_file, batch, kind):
    batch_ids = [it["id"] for it in batch]
    data = read_answer(out_file)
    errors = answer_errors(data.get("answers"), batch_ids, kind, batch)
    if errors:
        raise cl.Invalid(["%s: %s" % (os.path.basename(out_file), e) for e in errors])
    return data["answers"]


def run_batched(step_id, items, prompt_name, inputs, projdir, size=8, timeout=1800, tools=None):
    ids = [it["id"] for it in items]
    if len({json.dumps(i) for i in ids}) != len(ids):
        raise ValueError("%s: duplicate item ids" % step_id)
    _write_json(ids_path(projdir, step_id), ids)
    scratch = os.path.join(projdir, "scratch")
    in_hash = _inputs_hash(inputs)
    by_id = {}
    for k, batch in enumerate(batches(items, size), 1):
        batch_ids = [it["id"] for it in batch]
        in_file = os.path.join(scratch, "%s-b%02d-in.json" % (step_id, k))
        out_file = os.path.join(scratch, "%s-b%02d.json" % (step_id, k))
        in_body = {"items": batch, "inputs_hash": in_hash}
        answers = None
        if _read_json(in_file) == in_body:
            try:
                answers = _batch_answers(out_file, batch, prompt_name)
            except cl.Invalid:
                answers = None
        if answers is None:
            _write_json(in_file, in_body)
            args = dict(inputs, batch_file=in_file,
                        batch_ids=json.dumps(batch_ids, ensure_ascii=False))
            try:
                if tools is None:
                    ask(prompt_name, args, out_file, timeout=timeout, projdir=projdir)
                else:
                    ask(prompt_name, args, out_file, timeout=timeout, projdir=projdir, tools=tools)
                answers = _batch_answers(out_file, batch, prompt_name)
            except cl.Invalid as e:  # the runner's step retry re-asks this batch
                raise e.__class__(["%s batch %d (ids %s): %s"
                                   % (step_id, k, ", ".join(map(str, batch_ids)), m)
                                   for m in e.errors])
        for a in answers:
            by_id[json.dumps(a["id"])] = a
    return {"ok": True, "answers": [by_id[json.dumps(i)] for i in ids]}


def _union_validator(step_id, legacy=False):
    def validate(data, projdir):
        if not isinstance(data, dict) or data.get("ok") is not True:
            return ["output must have ok: true"]
        want = _read_json(ids_path(projdir, step_id))
        if want is None:
            want = []
        return answer_errors(data.get("answers"), want, step_id, legacy=legacy)
    return validate


def register_validators(step_ids=("review", "notes")):
    """Install the union-of-ids validator for the batch steps. Called by the
    step modules that use run_batched (not at import, so tests of other
    modules keep the default validator)."""
    for sid in step_ids:
        cl.register(sid, _union_validator(sid), resume=_union_validator(sid, legacy=True))
