"""Heavy-job and RAM guard for the job runner.

heavy_busy() names the heavy work already running (or None); ram_ok() says
whether enough RAM is free. The runner waits on both before a heavy step.

Busy means: a container named harvest-*, grid-*, bakeoff-* or stems* runs,
or a render/scan/Whisper process runs inside the video-editor container
(editor_busy). The runner's own steps run one at a time and the guard is
asked before a step starts, so editor_busy only sees work started outside
the runner (a manual render or scan) or a runner script (word_times, scan2,
draft, verify_draft) orphaned by a killed run.
"""
import subprocess

# docker container names that mean "a heavy job is running"
HEAVY_PREFIXES = ("harvest-", "grid-", "bakeoff-", "stems")

EDITOR_CONTAINER = "video-editor"
EDITOR_PATTERN = "ffmpeg|nude_scan|auto_blur|scenefind|whisper|word_times|scan2|draft.py|render_final|verify_draft"


def _editor_ps():
    """pgrep -fa output inside the editor container ('' if none or container down)."""
    out = subprocess.run(["docker", "exec", EDITOR_CONTAINER, "pgrep", "-fa", EDITOR_PATTERN],
                         capture_output=True, text=True, timeout=60)
    return out.stdout if out.returncode == 0 else ""


def editor_busy(ps=_editor_ps):
    """'video-editor: <first process line>' if a render/scan runs there, else None.

    A failing docker exec (container down, pgrep found nothing) is not busy.
    """
    try:
        text = ps()
    except (OSError, subprocess.SubprocessError):
        return None
    # skip zombies ("<defunct>"): finished children the container never reaped
    lines = [l.strip() for l in (text or "").splitlines()
             if l.strip() and not l.strip().endswith("<defunct>")]
    if not lines:
        return None
    return "%s: %s" % (EDITOR_CONTAINER, lines[0][:120])


# extra checks: callables () -> str|None (what is running, or None)
EXTRA_CHECKS = [editor_busy]


def docker_names():
    """Names of running containers (the service user is in the docker group)."""
    out = subprocess.run(["docker", "ps", "--format", "{{.Names}}"],
                         capture_output=True, text=True, timeout=60, check=True)
    return [l.strip() for l in out.stdout.splitlines() if l.strip()]


def heavy_busy(names=docker_names, extra=None):
    """Name of the heavy job running now, or None.

    If docker ps itself fails we cannot tell, so we count that as busy
    (one heavy job at a time beats running two).
    """
    try:
        running = names()
    except (OSError, subprocess.SubprocessError) as e:
        return "unknown (docker ps failed: %s)" % (e,)
    for n in running:
        if n.startswith(HEAVY_PREFIXES):
            return n
    for check in (EXTRA_CHECKS if extra is None else extra):
        what = check()
        if what:
            return what
    return None


def ram_ok(min_gb=3, meminfo="/proc/meminfo"):
    """True when MemAvailable is at least min_gb GiB. Unreadable counts as not ok."""
    try:
        with open(meminfo) as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    kb = int(line.split()[1])
                    return kb >= min_gb * 1024 * 1024
    except (OSError, ValueError, IndexError):
        pass
    return False
