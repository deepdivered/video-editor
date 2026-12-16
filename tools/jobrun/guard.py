"""Heavy-job and RAM guard for the job runner.

heavy_busy() names the heavy work already running (or None); ram_ok() says
whether enough RAM is free. The runner waits on both before a heavy step.
"""
import subprocess

# docker container names that mean "a heavy job is running"
HEAVY_PREFIXES = ("harvest-", "grid-", "bakeoff-", "stems")

# optional extra checks: callables () -> str|None (what is running, or None)
EXTRA_CHECKS = []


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
