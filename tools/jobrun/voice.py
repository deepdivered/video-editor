"""Swear mutes that take out only the voices (Ed, 2026-12-25): music and effects keep playing.

make_bed() runs before a draft or a final render. The movie's own sound is still silenced at
every mute (steps_draft.mute_filter); under a swear mute the "bed" plays instead: the same
sound with the voices removed by tools/voice_split.py (MelBand Roformer voice model, in the
stems:cpu container, no network). The renderers mix it in (draft.bed_graph).

Only swear mutes (steps_scene.is_swear_mute) get a bed. A mute that touches a cut, another
silent mute or a lowered one, and one marked FULL, stay fully silent. A word Whisper still
hears after its voice was taken out makes that mute FULL (verify.py, steps_render.py).

The split pieces are kept in the project folder (voice/), so the draft, its redrafts and the
final render of the same movie split each spot once: about 10 s of work per 4 s piece. When the
splitter is missing or fails, the job goes on with full silence and says so (NOTE).
"""
import hashlib
import json
import os
import subprocess
import uuid

import editorconf
from jobrun import claude_step
from jobrun import steps_draft as sd
from jobrun import steps_scene as ss

FULL = "full_mute"      # mark key: silence everything at this mute, not only the voices
IMAGE = "stems:cpu"
MODEL_VERSION = "mel_kj-1"   # part of the piece folder and bed names: change it with the model
VOICE_DIR = os.environ.get("JOB_VOICE_DIR", editorconf.CONFIG + "/stems/voice")
SCRIPT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "voice_split.py")
FOLDER = "voice"
TIMEOUT_BASE = 1800
TIMEOUT_EACH = 180      # s per mute
NOTE = "Voice splitter did not work: swears are muted with all sound (%s)"


def voice_ranges(marks, words=(), fade=None):
    """Merged [start, end] of the swear mutes that keep music and effects."""
    fade = sd.FADE if fade is None else fade
    marks = [m for m in marks or [] if isinstance(m, dict)]
    mine = [m for m in marks if ss.is_swear_mute(m, words or ()) and not m.get(FULL)]
    ids = {id(m) for m in mine}
    rest = [m for m in marks if id(m) not in ids]
    block = (sd.silent_ranges(rest, fade, words or ())
             + [g[:2] for g in sd.gain_ranges(rest, words or (), fade)])
    return [r for r in sd.silent_ranges(mine, fade, words or ())
            if not any(r[0] <= b + 2 * fade and r[1] >= a - 2 * fade for a, b in block)]


def _movie_key(movie):
    try:
        st = os.stat(sd.host_path(movie))
        body = [movie, st.st_size, int(st.st_mtime), MODEL_VERSION]
    except OSError:
        body = [movie, MODEL_VERSION]
    return hashlib.sha256(json.dumps(body).encode()).hexdigest()[:12]


def run_argv(name, folder, job_file):
    """docker argv: read-only movie, model and script; only the project's voice folder is written."""
    return ["docker", "run", "--rm", "--name", name, "--network", "none",
            "--user", "%d:%d" % (os.getuid(), os.getgid()), "--memory", "6g",
            "--memory-swap", "6g", "--cpus", "6", "--cpu-shares", "256",
            "-e", "HOME=/tmp", "-e", "NUMBA_CACHE_DIR=/tmp",
            "-v", "%s:%s:ro" % (sd.VIDEOS_HOST, sd.CONTAINER_VIDEOS),
            "-v", VOICE_DIR + ":/voice:ro", "-v", SCRIPT + ":/voice_split.py:ro",
            "-v", folder + ":/cache", "-w", "/tmp", "--entrypoint", "python", IMAGE,
            "/voice_split.py", "/cache/" + os.path.basename(job_file)]


def _stop(name):
    try:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def run_split(projdir, folder, job_file, timeout):
    """voice_split.py in its own container -> (exit code, log tail). Stopped with the runner.
    The name starts with "stems", which guard.heavy_busy counts as a heavy job."""
    name = "stems-voice-" + uuid.uuid4().hex[:8]
    return ss._run("voice_split.py", run_argv(name, folder, job_file), timeout,
                   ss._log(projdir, "voice"), on_kill=lambda: _stop(name))


def _drop_beds(folder, keep):
    for n in os.listdir(folder):
        if n.startswith("bed-") and n != keep:
            try:
                os.unlink(os.path.join(folder, n))
            except OSError:
                pass


def make_bed(projdir, req, movie, marks, words=()):
    """{bed: container path or None, ranges, note}. Never fails the job."""
    ranges = [[round(a, 3), round(b, 3)] for a, b in voice_ranges(marks, words)]
    if not ranges:
        return {"bed": None, "ranges": [], "note": None}
    key = _movie_key(movie)
    folder = os.path.join(req["root"], req["slug"], FOLDER, key)
    name = "bed-%s.flac" % hashlib.sha256(
        json.dumps([ranges, sd.FADE]).encode()).hexdigest()[:16]
    bed = os.path.join(folder, name)
    try:
        if not os.path.isfile(bed):
            if not os.path.isfile(os.path.join(VOICE_DIR, "mel_kj.ckpt")):
                raise OSError("the voice model is not installed")
            os.makedirs(folder, exist_ok=True)
            job_file = os.path.join(folder, "job.json")
            ss._write_json(job_file, {"movie": movie, "ranges": ranges, "fade": sd.FADE,
                                      "cache": "/cache", "out": "/cache/" + name})
            rc, tail = run_split(projdir, folder, job_file,
                                 TIMEOUT_BASE + TIMEOUT_EACH * len(ranges))
            if rc != 0 or not os.path.isfile(bed):
                raise OSError("exit %s: %s" % (rc, tail[-160:]))
        _drop_beds(folder, name)
    except claude_step.StepTimeout:
        return {"bed": None, "ranges": [], "note": NOTE % "it took too long"}
    except (OSError, subprocess.SubprocessError) as e:
        return {"bed": None, "ranges": [], "note": NOTE % e}
    return {"bed": claude_step.container_path(bed), "ranges": ranges, "note": None}
