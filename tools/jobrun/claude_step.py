"""Judgment steps: one small headless `claude -p` call per step or per batch.

The only accepted answer is the JSON object Claude writes to `out_file`;
the chat text it prints is saved to a log for debugging and never parsed.

ask(prompt_name, inputs, out_file, timeout=1800, projdir=None) -> dict
    Fills prompts/<prompt_name>.md, deletes a stale out_file, runs
      claude -p <prompt> --output-format json --permission-mode dontAsk
             --add-dir <skills> --allowedTools <allow-list>
    with cwd = projdir, then reads out_file. Missing / not JSON / not an
    object -> checklist.Invalid. Timeout -> StepTimeout (an Invalid), after
    killing the whole process group. stdout/stderr tails go to
    projdir/scratch/<out stem>-<n>.log (text only).

batches(items, size=8) -> list of lists.

run_batched(step_id, items, prompt_name, inputs, projdir, size=8, timeout=1800)
    Every item needs a unique `id`. The ids are stored in
    scratch/<step>-ids.json (the step validator checks against it). Batch k
    gets scratch/<step>-bNN-in.json ({"items": [...]}) and must write
    scratch/<step>-bNN.json = {"answers": [{"id": ...}, ...]} whose ids are
    exactly the batch ids. A wrong answer (missing/extra/duplicate ids,
    prose, no file) is asked once more, then Invalid naming the ids; a
    timeout is not re-asked here (the runner's second try covers it).
    A batch whose in-file matches the current items and whose answer file
    is already valid is reused, so a restart redoes only unfinished
    batches. Returns {"ok": True, "answers": [...]} in input order.

Validators for `review` and `notes` (installed by register_validators(), which
the step modules call when they register their impls): ok is true and the
answer ids equal scratch/<step>-ids.json exactly; with no ids file, only
an empty answers list is valid (nothing was asked).

Placeholders: templates use {name} for simple identifiers; every one must be
given (KeyError otherwise). ask() adds: out_file, projdir, scratch,
container_projdir, container_scratch, skills_dir. run_batched() adds
batch_file and batch_ids. Per prompt the caller supplies:
    guides: title, movie_file
    review: movie (container path), guide_file
    notes:  movie (container path)

Env: CLAUDE_BIN (else ~/.local/bin/claude if present, else `claude` on PATH),
JOB_WORK (host work root, mounted at /work in the video-editor container),
JOB_SKILLS (skills folder; else the repo's skills/).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile

from jobrun import checklist as cl

HERE = os.path.dirname(os.path.abspath(__file__))
PROMPTS = os.path.join(HERE, "prompts")
DEFAULT_WORK = "/srv/mergerfs/storage/storage/videos/library/editor/work"
CONTAINER_WORK = "/work"
REPO_SKILLS = "/home/claude-code/video-editor/skills"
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
    s = os.path.abspath(skills_dir())
    return ["Bash(docker exec video-editor:*)", "WebSearch", "WebFetch",
            "Read(/%s/**)" % p, "Write(/%s/**)" % p, "Edit(/%s/**)" % p,
            "Read(/%s/**)" % s, "Glob", "Grep"]


def command(prompt, projdir):
    return ([claude_bin(), "-p", prompt, "--output-format", "json",
             "--permission-mode", "dontAsk", "--add-dir", skills_dir(),
             "--allowedTools"] + allowed_tools(projdir))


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


def ask(prompt_name, inputs, out_file, timeout=1800, projdir=None):
    projdir = projdir or inputs.get("projdir")
    if not projdir:
        raise ValueError("ask needs projdir")
    if not _inside(out_file, projdir):
        raise ValueError("out_file must be inside the project folder: %s" % out_file)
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
    proc = subprocess.Popen(command(prompt, projdir), cwd=projdir,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True)
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        out, err = proc.communicate()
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


def _batch_answers(out_file, batch_ids):
    data = read_answer(out_file)
    errors = id_errors(data.get("answers"), batch_ids)
    if errors:
        raise cl.Invalid(["%s: %s" % (os.path.basename(out_file), e) for e in errors])
    return data["answers"]


def run_batched(step_id, items, prompt_name, inputs, projdir, size=8, timeout=1800):
    ids = [it["id"] for it in items]
    if len({json.dumps(i) for i in ids}) != len(ids):
        raise ValueError("%s: duplicate item ids" % step_id)
    _write_json(ids_path(projdir, step_id), ids)
    scratch = os.path.join(projdir, "scratch")
    by_id = {}
    for k, batch in enumerate(batches(items, size), 1):
        batch_ids = [it["id"] for it in batch]
        in_file = os.path.join(scratch, "%s-b%02d-in.json" % (step_id, k))
        out_file = os.path.join(scratch, "%s-b%02d.json" % (step_id, k))
        answers = None
        if _read_json(in_file) == {"items": batch}:
            try:
                answers = _batch_answers(out_file, batch_ids)
            except cl.Invalid:
                answers = None
        if answers is None:
            _write_json(in_file, {"items": batch})
            args = dict(inputs, batch_file=in_file,
                        batch_ids=json.dumps(batch_ids, ensure_ascii=False))
            for attempt in (1, 2):
                try:
                    ask(prompt_name, args, out_file, timeout=timeout, projdir=projdir)
                    answers = _batch_answers(out_file, batch_ids)
                    break
                except StepTimeout:
                    raise
                except cl.Invalid as e:
                    if attempt == 2:
                        raise cl.Invalid(["%s batch %d: %s" % (step_id, k, m)
                                          for m in e.errors])
        for a in answers:
            by_id[json.dumps(a["id"])] = a
    return {"ok": True, "answers": [by_id[json.dumps(i)] for i in ids]}


def _union_validator(step_id):
    def validate(data, projdir):
        if not isinstance(data, dict) or data.get("ok") is not True:
            return ["output must have ok: true"]
        want = _read_json(ids_path(projdir, step_id))
        if want is None:
            want = []
        return id_errors(data.get("answers"), want)
    return validate


def register_validators(step_ids=("review", "notes")):
    """Install the union-of-ids validator for the batch steps. Called by the
    step modules that use run_batched (not at import, so tests of other
    modules keep the default validator)."""
    for sid in step_ids:
        cl.register(sid, _union_validator(sid))
