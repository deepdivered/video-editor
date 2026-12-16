"""Fixed, ordered checklist for the job runner.

A step is done only when its output file exists and passes its validator.
`next_step` returns the first step that is not done, and nothing else may run.
`projdir` is a per-run folder; outputs live in `projdir/steps/NN-<id>.json`.
"""
import json
import os
import tempfile
from dataclasses import dataclass, field
from typing import Callable, Optional


class Invalid(Exception):
    """Output failed validation. `.errors` is a list of messages."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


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


def register(step_id, fn):
    """Install the validator for a step id (later tasks call this)."""
    VALIDATORS[step_id] = fn


@dataclass(frozen=True)
class Step:
    id: str
    n: int
    kind: str  # 'script' | 'claude' | 'batch'
    heavy: bool = False
    validate: Callable = field(default=None, compare=False)

    def __post_init__(self):
        if self.validate is None:
            sid = self.id
            # looked up at call time so register() works after import
            object.__setattr__(
                self, "validate",
                lambda data, projdir: VALIDATORS.get(sid, _default_validator)(data, projdir))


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


def out_path(projdir, step):
    return os.path.join(projdir, "steps", "%02d-%s.json" % (step.n, step.id))


def _check(step, data, projdir):
    """Run the validator; a validator that raises counts as invalid."""
    try:
        return list(step.validate(data, projdir))
    except Exception as e:  # wrong-shaped data must not crash the runner
        return ["validator error: %r" % (e,)]


def _is_done(projdir, step):
    try:
        with open(out_path(projdir, step), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return False
    return not _check(step, data, projdir)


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
