"""Fixed, ordered checklist for the job runner.

A step is done only when its output file exists and passes its validator.
`next_step` returns the first step that is not done, and nothing else may run.

Two checks per step: the full validator runs at record time; re-checking an
output that was already recorded (next_step, on every loop and on resume) uses
the step's resume validator when it has one. A resume validator checks shape
and the run folder's own files only, never live state Ed can change (project
marks, the subtitle in /videos/in, the draft file), so an edit by Ed after a
step was recorded cannot make that step run again and fail for good.
`projdir` is a per-run folder; outputs live in `projdir/steps/NN-<id>.json`.
"""
import json
import os
import tempfile
from dataclasses import dataclass, field
from typing import Callable, Optional


MODES = ("normal", "quick", "lucky")


def mode_of(req):
    """The job's mode: "normal", "quick" or "lucky". A request with no valid mode maps from the
    old fields: lucky + auto_render -> lucky, lucky alone -> quick, neither -> normal. A lucky
    request has no `lucky` field of its own; being a lucky job counts as lucky."""
    m = req.get("mode")
    if isinstance(m, str) and m in MODES:
        return m
    if req.get("lucky") is True or req.get("kind") == "lucky":
        return "lucky" if req.get("auto_render") is True else "quick"
    return "normal"


class Invalid(Exception):
    """Output failed validation. `.errors` is a list of messages."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


class Stop(Invalid):
    """A failure the runner does not try again (e.g. a 12 h render that timed out)."""


class Paused(Exception):
    """Raised by a step that waits for Ed's gallery answer (ask_ed). The runner parks the
    request in queue/waiting/ and resumes the same step when the gallery's answer.json
    appears; nothing is recorded for the step until then."""

    def __init__(self, gallery_id):
        self.gallery_id = gallery_id
        super().__init__("waiting for Ed's answer in gallery %s" % gallery_id)


class Rerun(Exception):
    """Raised by a step to ask the runner to apply reset_from(from_step).

    keys: the rerun budgets this rerun uses (default: the raising step's id).
    One rerun can cover several steps' wishes (ruling R29)."""

    def __init__(self, from_step, reason, keys=None):
        self.from_step = from_step
        self.reason = reason
        self.keys = list(keys) if keys else None
        super().__init__("rerun from %s: %s" % (from_step, reason))


def _default_validator(data, projdir):
    if not isinstance(data, dict):
        return ["output must be a JSON object"]
    if data.get("ok") is not True:
        return ["output must have ok: true"]
    return []


# step id -> callable(data, projdir) -> list[str] (empty = valid)
VALIDATORS = {}
# step id -> the check used on an already-recorded output (default: the full one)
RESUME_VALIDATORS = {}


def register(step_id, fn, resume=None):
    """Install the validator for a step id (later tasks call this). `resume`, when
    given, re-checks an already-recorded output (shape and run files only)."""
    VALIDATORS[step_id] = fn
    if resume is None:
        RESUME_VALIDATORS.pop(step_id, None)
    else:
        RESUME_VALIDATORS[step_id] = resume


def snapshot():
    """Copies of the validator registries (tests restore them with restore())."""
    return dict(VALIDATORS), dict(RESUME_VALIDATORS)


def restore(snap):
    for reg, saved in zip((VALIDATORS, RESUME_VALIDATORS), snap):
        reg.clear()
        reg.update(saved)


@dataclass(frozen=True)
class Step:
    id: str
    n: int
    kind: str  # 'script' | 'claude' | 'batch'
    heavy: bool = False
    validate: Callable = field(default=None, compare=False)
    validate_recorded: Callable = field(default=None, compare=False)

    def __post_init__(self):
        sid = self.id
        if self.validate is None:
            # looked up at call time so register() works after import
            object.__setattr__(
                self, "validate",
                lambda data, projdir: VALIDATORS.get(sid, _default_validator)(data, projdir))
            if self.validate_recorded is None:
                object.__setattr__(
                    self, "validate_recorded",
                    lambda data, projdir: (RESUME_VALIDATORS.get(sid)
                                           or VALIDATORS.get(sid, _default_validator))(
                                               data, projdir))
        if self.validate_recorded is None:  # a Step given its own validate uses it for both
            object.__setattr__(self, "validate_recorded", self.validate)


def _build(spec):
    return [Step(id=i, n=n, kind=k, heavy=h) for n, (i, k, h) in enumerate(spec, 1)]


CLEAN_STEPS = _build([
    ("guides", "claude", False),
    ("subs", "script", False),
    ("scan", "script", True),
    ("scan2", "script", True),
    ("candidates", "script", False),
    ("review", "batch", False),
    ("words", "script", True),
    ("marks", "script", False),
    ("blur", "script", True),
    ("draft", "script", True),
    ("verify_mutes", "script", True),
    ("verify_picture", "script", True),
    ("report", "script", False),
])

NOTES_STEPS = _build([
    ("notes", "claude", False),
    ("marks", "script", False),
    ("blur", "script", True),
    ("draft", "script", True),
    ("verify_mutes", "script", True),
    ("verify_picture", "script", True),
    ("report", "script", False),
])

LUCKY_STEPS = _build([
    ("lucky_review", "batch", False),
    ("ask_ed", "script", True),
    ("marks", "script", False),
    ("blur", "script", True),
    ("draft", "script", True),
    ("verify_mutes", "script", True),
    ("verify_picture", "script", True),
    ("lucky_recheck", "batch", False),
    ("ask_ed2", "script", True),
    ("report", "script", False),
])

# Ed's answer to a review gallery: applied, then a new draft and its checks; report sets ready
APPLY_STEPS = _build([
    ("gallery_apply", "script", False),
    ("marks", "script", False),
    ("blur", "script", True),
    ("draft", "script", True),
    ("verify_mutes", "script", True),
    ("verify_picture", "script", True),
    ("report", "script", False),
])

GALLERY_STEPS = _build([
    ("gallery_frames", "script", True),
    ("gallery_blur", "batch", False),
    ("gallery_publish", "script", False),
])

RENDER_STEPS = _build([
    ("render_check", "script", False),
    ("render", "script", True),
    ("check_file", "script", True),
    ("check_mutes", "script", True),
    ("check_joins", "batch", True),
    ("check_picture", "batch", True),
    ("render_report", "script", False),
])


# YouTube jobs (tools/youtube/steps.py): yt_start stops at "waiting" for Ed in Claude; yt_continue runs
# the rest after the talk (or Continue without me); yt_render only on Ed's Render, his say-so or lucky
YT_START_STEPS = _build([
    ("yt_words", "script", True),
    ("yt_transcript", "script", False),
    ("yt_trim", "batch", False),
    ("yt_cleanup", "script", True),
])

YT_CONTINUE_STEPS = _build([
    ("yt_codes", "batch", False),
    ("yt_media", "batch", False),
    ("yt_first_pass", "script", False),
    ("yt_preview", "script", True),
    ("yt_pick_galleries", "script", True),
])

YT_RENDER_STEPS = _build([
    ("yt_render", "script", True),
    ("yt_check", "script", True),
])

# Ed answered pick galleries (youtube/ask_gallery.py): his picks applied, then a fresh preview and
# galleries for picks still open (yt_pick_galleries grabs frames: heavy; nothing under lucky)
YT_APPLY_STEPS = _build([
    ("yt_apply_picks", "script", False),
    ("yt_preview", "script", True),
    ("yt_pick_galleries", "script", True),
])

# Process notes (youtube/notes_pass.py): Claude works through Ed's new notes; the edit changes, nothing
# renders, and the project goes back to the state it was in
YT_NOTES_STEPS = _build([
    ("yt_notes", "batch", False),
])


def out_path(projdir, step):
    return os.path.join(projdir, "steps", "%02d-%s.json" % (step.n, step.id))


def _check(step, data, projdir, recorded=False):
    """Run the validator (the resume one for an already-recorded output); a validator
    that raises counts as invalid."""
    fn = step.validate_recorded if recorded else step.validate
    try:
        return list(fn(data, projdir))
    except Exception as e:  # wrong-shaped data must not crash the runner
        return ["validator error: %r" % (e,)]


def _is_done(projdir, step):
    try:
        with open(out_path(projdir, step), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return not _check(step, data, projdir, recorded=True)


def next_step(projdir, steps) -> Optional[Step]:
    """First step without a valid output file, or None when all are done."""
    for step in steps:
        if not _is_done(projdir, step):
            return step
    return None


def record(projdir, step, data):
    """Validate, then write atomically. Raises Invalid without writing."""
    errors = _check(step, data, projdir)
    if errors:
        raise Invalid(errors)
    path = out_path(projdir, step)
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        # mkstemp makes 0600; the mark tool (another user) must read it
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


def reset_from(projdir, steps, step_id):
    """Rename this step's output and every later one to <name>.old."""
    ids = [s.id for s in steps]
    if step_id not in ids:
        raise KeyError(step_id)
    for step in steps[ids.index(step_id):]:
        p = out_path(projdir, step)
        if os.path.exists(p):
            os.replace(p, p + ".old")
