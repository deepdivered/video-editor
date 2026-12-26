"""Job runner: takes queued requests one at a time and walks the fixed checklist.

Queue: <root>/queue/<stamp>-<slug>-<kind>.json, written by the mark tool
(projects.queue_request). <root> is $JOB_WORK/projects. Dotfiles are ignored.
After a job the request moves to queue/done/ or queue/failed/; nothing in
failed/ is run again on its own.

Run folder (ruling R1): projdir = <root>/<slug>/runs/<request file stem>/.
A copy of the request is kept there as request.json; step outputs go to
projdir/steps/NN-<id>.json (checklist.out_path). After a restart the same
request file is still in queue/, so the same folder is used and next_step()
continues at the first step without a valid output.

Step implementations (later tasks): `impl` maps step id -> callable(projdir, req)
returning the step's output data (a dict). The runner validates and writes it
with checklist.record; an impl never writes its own NN-<id>.json. `req` is the
request body (kind, slug, made_at, and for clean: movie, filters) plus:
    req['root']        projects root (for projects.load / job_update / update_marks)
    req['slug']        project slug
    req['projdir']     this run's folder (same as the projdir argument)
    req['request_id']  the request file stem (the run folder's name)
One impl serves both checklists; an impl that differs by job (e.g. `marks`,
ruling R6) branches on req['kind']. Register impls in IMPLS with register_impl
(main() imports the impl modules in _load_impls()).

Per step: wait on the guard if the step is heavy, call the impl, record().
An invalid result or an exception gets one more try (checklist.Stop gets none); a second failure sets
job.state 'needs you' with needs ['<id>: <errors>'] and stops. A step with no
impl stops the same way. An impl may raise checklist.Rerun(from_step, reason, keys):
the runner applies reset_from and carries on, at most once per budget key
per run (keys default to the raising step's id; one rerun may use several
keys, ruling R29), counted in projdir/steps/reruns.json; a rerun that needs
a key already used stops the job as 'needs you'. The count and reset go
through steps/rerun-pending.json, so a runner killed between them finishes
the reset at its next start instead of stopping. The runner sets 'running' and the current
step; it never sets 'ready' or 'rendered' (the report steps do: report for clean and notes
jobs, render_report for a render job, ruling P4). A render request carries the marks Ed
approved (steps_render); no render step reads the live marks.

A gallery job (kind "gallery", ruling R3) never changes job.step, job.request or Needs it did
not add: the runner sets only "running", and a stop appends "Gallery not made: <why>" and puts
back the state from before (the request's prev_state); publishing does the same on success.

YouTube jobs (yt_start, yt_continue, yt_render; tools/youtube/steps.py): when one is done,
youtube.steps.after_job sets what comes next: yt_start stops at "waiting" with the Needs line
"⏸ Waiting for you in Claude — paste: YouTube project: <slug>" (lucky: it queues yt_continue);
yt_continue sets "ready" (lucky: it queues yt_render). A yt_render job keeps the open Needs lines.
yt_continue's last step (yt_pick_galleries, not under lucky) builds one pick gallery per ask item that has a
"pick" (youtube.ask_gallery).
A yt_notes job (Process notes) keeps the open Needs lines too, also when it fails: it adds one
"yt_notes: <why>" line, which goes when the next YouTube job starts. Done, the project gets the state
from before back (the request's prev_state) before the request leaves queue/, so a killed runner
never leaves it "running"; nothing is queued after it.

Pause (Task 5): a step that raises checklist.Paused(gallery id) (ask_ed in Normal and Quick
check) parks the request in queue/waiting/ (the body gets waiting_for: <gallery id>), keeps the
run folder, sets "waiting for you" with the Needs line "Gallery ready: <url>", and the lock is
released. Before picking, every run checks (watch):
  YouTube drop    youtube.watch_in.scan: a recording in videos/in/youtube stable for 60 s gets a "new"
                  project for the pre-run page (state in <root>/yt_drop_state.json); nothing is queued.
                  --loop also runs it every 30 s in a daemon thread (start_drop_watch), so new
                  recordings are listed while a long job runs.
  queue/waiting/  answer.json in the gallery folder -> back to queue/ (resumes at the paused
                  step, which applies it); gallery or run folder gone -> failed/, "needs you",
                  "Gallery gone: press Retry to ask again" (once: the request has left waiting/;
                  the line goes when the job's next run starts).
  review galleries  job.gallery kind "review", not applied, answer.json there and no apply request
                  for it in queue/, waiting/ or failed/, and no other request of the film queued,
                  running or waiting -> an "apply" request {gallery, prev_state}.
                  APPLY_STEPS end in report ("ready"); render: true in the answer (Ed's Render
                  click on a gallery with the button) then queues the render like the lucky auto render,
                  extra {gallery: id}. answer.json stays after the apply (job.gallery.applied
                  is the guard), so a later send is a late file.
  YouTube picks   a YouTube project's pick galleries (youtube.ask_gallery.answered: answer.json there,
                  not applied yet) not named by a yt_apply request in queue/, waiting/ or failed/, and no
                  other request of the project queued, running or waiting -> one "yt_apply" request
                  {galleries: [ids]} (YT_APPLY_STEPS: apply the picks, a fresh preview, galleries for
                  picks still open; "ready").
  orphan picks    an answered <slug>-pick-* gallery no item uses (not applied, no .orphan-seen), the project
                  idle and not "needs you" -> one Needs line "Pick answer not used (the question was asked
                  again): <q>".
  late answers    answer-late-*.json not yet in the gallery's .late-seen -> one Needs line.
  superseded      answer.json or answer-scene-*.json in a gallery on job.superseded_galleries (a newer review gallery
                  replaced it unanswered), no .superseded-seen there yet -> one Needs line
                  (" (your Render tap was not used)" when it asked to render). Never applied.

The try count is not kept across restarts: if the runner is killed during
a step's second try, that step gets two fresh tries after the restart.

Lock: queue/.running holds "<pid>\n<boot id>\n". It is stale (taken over)
when its pid is dead, is our own pid, is a live process that is not a
runner, or when it was written in another boot. SIGTERM (systemctl stop)
raises SystemExit, so the lock is released and the request stays in queue/
for resume.

Usage: python3 runner.py --once   (process at most one request, then exit)
       python3 runner.py --loop   (service: poll the queue every 10 s)
"""
import argparse
import importlib
import json
import os
import re
import signal
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.dirname(HERE), os.path.join(os.path.dirname(HERE), "marker")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from jobrun import checklist as cl  # noqa: E402
from jobrun import approval, guard  # noqa: E402
import projects  # noqa: E402

STEPS = {"clean": cl.CLEAN_STEPS, "notes": cl.NOTES_STEPS,
         "lucky": cl.LUCKY_STEPS, "render": cl.RENDER_STEPS, "gallery": cl.GALLERY_STEPS,
         "apply": cl.APPLY_STEPS, "yt_start": cl.YT_START_STEPS,
         "yt_continue": cl.YT_CONTINUE_STEPS, "yt_render": cl.YT_RENDER_STEPS,
         "yt_apply": cl.YT_APPLY_STEPS, "yt_notes": cl.YT_NOTES_STEPS}
YT_KINDS = ("yt_start", "yt_continue", "yt_render", "yt_apply", "yt_notes")
YT_NOTES_LINE = "yt_notes: "    # how the Needs line of a failed notes pass starts
LOCK = ".running"
BAD_FILE_WAIT = 30      # seconds an empty/unparseable request is retried
GUARD_POLL = 60         # seconds between guard checks while waiting
QUEUE_POLL = 10         # seconds between queue checks in --loop
MAX_NEEDS_TEXT = 600
CLAUDE_RETRY_WAIT = 180  # seconds before a Claude step's second try (a busy/limited API)
BOOT_ID_PATH = "/proc/sys/kernel/random/boot_id"
WAITING = "waiting for you"
GONE = "Gallery gone: press Retry to ask again"
LATE_SEEN = ".late-seen"
SUPERSEDED_SEEN = ".superseded-seen"
YT_DROP = None          # the YouTube drop folder; None: youtube.steps.YT_IN (tests point it at a temp dir)
YT_CLOCK = time.time
YT_DROP_STATE = "yt_drop_state.json"

IMPLS = {}


def register_impl(step_id, fn):
    IMPLS[step_id] = fn


def _load_impls():
    """Import the step modules and install their impls and validators."""
    from jobrun import (claude_step, steps_draft, steps_gallery, steps_lucky, steps_render,
                        steps_scene, steps_words, verify)
    claude_step.register_validators()  # review/notes batch validators (ruling R9)
    steps_scene.register(register_impl)
    steps_words.register(register_impl)
    steps_draft.register(register_impl)
    verify.register(register_impl)
    steps_render.register(register_impl)
    steps_lucky.register(register_impl)
    steps_gallery.register(register_impl)
    try:   # movie jobs never depend on tools/youtube: without it YouTube jobs stop as "no implementation"
        importlib.import_module("youtube.steps").register(register_impl)
    except Exception:
        _say("YouTube steps not loaded (YouTube jobs will stop): %s" % traceback.format_exc())


def _say(msg):
    print(msg, flush=True)


# ---- queue ----

def _read_request(path):
    """Parsed request dict, or None if empty/unparseable. Raises FileNotFoundError."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        body = json.loads(text)
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def _mkdirs(path):
    """makedirs with projects' umask-proof 2775 for every level we create."""
    missing = []
    while not os.path.isdir(path):
        missing.append(path)
        path = os.path.dirname(path)
    for p in reversed(missing):
        projects._mkdir(p)


def _move(path, sub):
    d = os.path.join(os.path.dirname(path), sub)
    _mkdirs(d)
    dest = os.path.join(d, os.path.basename(path))
    os.replace(path, dest)
    return dest


def _auto_render(root, slug, extra=None):
    """After a lucky job (or an apply job whose answer has Ed's Render click): queue the render
    for the current marks, the way Approve & render does (the runner is the only caller; never
    the page). A refusal or any error leaves the job as it is plus one Needs line."""
    try:
        rev = projects.load(root, slug).get("rev", 0)
        projects.queue_render(root, slug, rev, approval.blockers,
                              extra={"lucky": True} if extra is None else extra)
        _say("[%s] auto render queued" % slug)
    except Exception as e:
        body = getattr(e, "body", None)
        if isinstance(body, dict) and body.get("error"):
            why = str(body["error"])
            blockers = [b for b in body.get("blockers") or [] if isinstance(b, dict)]
            if blockers:
                from jobrun import steps_draft
                why += ": " + ", ".join(
                    "%s at %s" % (b.get("why"), steps_draft.mmss(b.get("t") or 0))
                    for b in blockers[:5])
        else:
            why = "%s: %s" % (type(e).__name__, e)
        _say("[%s] auto render not started: %s" % (slug, why))
        try:
            projects.add_needs(root, slug, ["Auto render not started: " + why])
        except Exception:
            _say(traceback.format_exc())


def _yt_after(root, slug, kind, body):
    """A finished YouTube job: wait for Ed in Claude, or (lucky) queue the next job
    (youtube.steps.after_job; body is the request). An error: "needs you" plus one Needs line."""
    try:
        importlib.import_module("youtube.steps").after_job(root, slug, kind, body)
    except Exception as e:
        _say(traceback.format_exc())
        try:
            if kind == "yt_notes":
                _notes_failed(root, slug, "%s: %s" % (type(e).__name__, e))
                return
            projects.add_needs(root, slug, ["Next step not started: %s: %s" % (type(e).__name__, e)])
            projects.job_update(root, slug, state="needs you")
        except Exception:
            _say(traceback.format_exc())


def _notes_failed(root, slug, why, **job):
    """A notes pass that stopped: one more Needs line, the others stay (the wait line of a waiting project)."""
    projects.add_needs(root, slug, [YT_NOTES_LINE + why])
    projects.job_update(root, slug, state="needs you", **job)


def _drop_notes_line(root, slug):
    """The line of an earlier failed notes pass goes when the next YouTube job starts."""
    needs = (projects.load(root, slug).get("job") or {}).get("needs") or []
    old = [n for n in needs if isinstance(n, str) and n.startswith(YT_NOTES_LINE)]
    if old:
        projects.remove_needs(root, slug, old)


def pick(queue_dir, sleep=time.sleep, clock=time.monotonic, wait=BAD_FILE_WAIT):
    """Path of the oldest readable request, or None.

    Dotfiles are skipped. An empty or unparseable file (a request still being
    written) is re-read every second for up to `wait` seconds; if it is still
    bad it moves to failed/ and the next file is tried.
    """
    try:
        names = sorted(n for n in os.listdir(queue_dir)
                       if n.endswith(".json") and not n.startswith("."))
    except FileNotFoundError:
        return None
    for name in names:
        path = os.path.join(queue_dir, name)
        if not os.path.isfile(path):
            continue
        start = clock()
        while True:
            try:
                if _read_request(path) is not None:
                    return path
            except FileNotFoundError:
                break
            if clock() - start >= wait:
                try:
                    _move(path, "failed")
                    _say("request %s still empty or not JSON after %d s: moved to failed/"
                         % (name, wait))
                except FileNotFoundError:
                    pass
                break
            sleep(1)
    return None


# ---- lock ----

def _boot_id():
    try:
        with open(BOOT_ID_PATH) as f:
            return f.read().strip()
    except OSError:
        return ""


def _runner_alive(pid):
    """True if pid is another live process that looks like a runner (pids get reused)."""
    if pid == os.getpid():
        return False  # a leftover from an earlier life of this same pid
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    try:
        return b"runner.py" in _cmdline(pid)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def _cmdline(pid):
    with open("/proc/%d/cmdline" % pid, "rb") as f:
        return f.read()


def _lock_held(text, age):
    """Is a lock with this content (and age in s) held by a live runner?"""
    parts = text.split()
    if not parts or not parts[0].isdigit():
        return age < 10  # just created, pid not written yet
    if len(parts) > 1:
        boot = _boot_id()
        if boot and parts[1] != boot:
            return False  # written before a reboot
    return _runner_alive(int(parts[0]))


def acquire_lock(queue_dir):
    """Create queue/.running (O_EXCL) holding our pid and boot id. Takes over a stale lock."""
    path = os.path.join(queue_dir, LOCK)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o664)
        except FileExistsError:
            try:
                with open(path) as f:
                    held = f.read()
                age = time.time() - os.path.getmtime(path)
            except FileNotFoundError:
                continue
            if _lock_held(held, age):
                return False
            _say("taking over stale lock (%s)" % (" ".join(held.split()) or "empty"))
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            continue
        with os.fdopen(fd, "w") as f:
            f.write("%d\n%s\n" % (os.getpid(), _boot_id()))
        return True
    return False


def release_lock(queue_dir):
    path = os.path.join(queue_dir, LOCK)
    try:
        with open(path) as f:
            parts = f.read().split()
            if not parts or parts[0] != str(os.getpid()):
                return
        os.unlink(path)
    except FileNotFoundError:
        pass


# ---- one job ----

def _write_json(path, obj):
    d = os.path.dirname(path)
    _mkdirs(d)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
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


def _reruns_path(projdir):
    return os.path.join(projdir, "steps", "reruns.json")


def _load_reruns(projdir):
    try:
        with open(_reruns_path(projdir), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _pending_path(projdir):
    return os.path.join(projdir, "steps", "rerun-pending.json")


def _apply_rerun(projdir, steps, counts, from_step):
    """Count, reset, done. rerun-pending.json (new counts + from step) is written first,
    so a runner killed part way finishes the reset at its next start (finish_pending)."""
    _write_json(_pending_path(projdir), {"counts": counts, "from": from_step})
    _write_json(_reruns_path(projdir), counts)
    cl.reset_from(projdir, steps, from_step)
    os.unlink(_pending_path(projdir))


def finish_pending(projdir, steps):
    """Complete a rerun a killed runner had counted but maybe not reset. True if one was."""
    try:
        with open(_pending_path(projdir), encoding="utf-8") as f:
            p = json.load(f)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        os.unlink(_pending_path(projdir))
        return False
    if (isinstance(p, dict) and isinstance(p.get("counts"), dict)
            and p.get("from") in [s.id for s in steps]):
        _apply_rerun(projdir, steps, p["counts"], p["from"])
        return True
    os.unlink(_pending_path(projdir))
    return False


def _summary(data):
    if isinstance(data, dict):
        s = data.get("summary")
        if isinstance(s, str) and s.strip():
            return s.strip()
        counts = ["%s=%d" % (k, len(v)) for k, v in data.items()
                  if isinstance(v, list) and k != "ok"]
        if counts:
            return ", ".join(counts)
    return "ok"


def _wait_guard(log, busy, ram_ok, sleep, poll):
    """Block until no heavy job runs and RAM is free. Logs once per reason."""
    said = None
    while True:
        what = busy()
        if what:
            reason = "waiting: %s is running" % what
        elif not ram_ok():
            reason = "waiting: less than 3 GB RAM available"
        else:
            return
        if reason != said:
            log(reason)
            said = reason
        sleep(poll)


def run_job(req, steps, impl, busy=guard.heavy_busy, ram_ok=guard.ram_ok,
            sleep=time.sleep, poll=GUARD_POLL):
    """Walk `steps` for one request. Returns 'done', 'needs you' or 'waiting' (a step raised
    checklist.Paused; req['waiting_for'] is then its gallery id)."""
    root, slug, projdir = req["root"], req["slug"], req["projdir"]
    total = len(steps)

    def log(line):
        _say("[%s] %s" % (slug, line))
        projects.job_update(root, slug, log=line)

    def stop(step, errors):
        text = "; ".join(str(e) for e in errors) or "failed"
        if len(text) > MAX_NEEDS_TEXT:
            text = text[:MAX_NEEDS_TEXT] + "..."
        if gal:
            _gallery_failed(root, slug, req, text,
                            log="%d/%d %s: gallery not made: %s" % (step.n, total, step.id, text))
            return "needs you"
        line = "%s: %s" % (step.id, text)
        _say("[%s] needs you: %s" % (slug, line))
        if req.get("kind") == "yt_notes":
            _notes_failed(root, slug, text, step=step.id,
                          log="%d/%d %s: needs you: %s" % (step.n, total, step.id, text))
            return "needs you"
        projects.job_update(root, slug, state="needs you", step=step.id,
                            needs=[line], log="%d/%d %s: needs you: %s"
                            % (step.n, total, step.id, text))
        return "needs you"

    # job.request names this request before anything can raise, so Retry takes back
    # exactly the request that failed (final review I1, ruling P30 M4)
    gal = req.get("kind") == "gallery"   # R3: a gallery leaves job.step and job.request alone
    rid = req.get("request_id")
    if rid and not gal:
        projects.job_update(root, slug, request=rid + ".json")
        projects.remove_needs(root, slug, [GONE])   # Retry: the ask is made again
    if req.get("kind") in YT_KINDS:
        _drop_notes_line(root, slug)
    if finish_pending(projdir, steps):
        log("finished a rerun reset that was cut short")
    started = False
    while True:
        step = cl.next_step(projdir, steps)
        if step is None:
            return "done"
        if gal:
            projects.job_update(root, slug, state="running")
        elif started:
            projects.job_update(root, slug, state="running", step=step.id)
        elif req.get("kind") in ("lucky", "apply", "yt_render", "yt_apply", "yt_notes"):  # they add to the open needs
            projects.job_update(root, slug, state="running", step=step.id)
            started = True
        else:  # clear old needs only when there is work to do
            projects.job_update(root, slug, state="running", step=step.id, needs=[])
            started = True
        fn = impl.get(step.id)
        if fn is None:
            return stop(step, ["no implementation for %s" % step.id])
        errors = None
        rerun = None
        paused = None
        for attempt in (1, 2):
            if step.heavy:
                _wait_guard(log, busy, ram_ok, sleep, poll)
            try:
                data = fn(projdir, req)
                cl.record(projdir, step, data)
                errors = None
                break
            except cl.Rerun as r:
                rerun = r
                break
            except cl.Paused as p:   # waits for Ed's gallery answer; nothing recorded
                paused = p
                break
            except cl.Stop as e:  # trying again would not help (e.g. a 12 h render timed out)
                errors = e.errors or ["stopped"]
                break
            except cl.Invalid as e:
                errors = e.errors or ["invalid output"]
            except Exception as e:  # a crashing impl counts as an invalid attempt
                errors = ["%s: %s" % (type(e).__name__, e)]
            if attempt == 1:
                wait = CLAUDE_RETRY_WAIT if step.kind in ("claude", "batch") else 0
                log("%d/%d %s: try 1 failed, running once more%s: %s"
                    % (step.n, total, step.id,
                       " after waiting %g min" % (wait / 60.0) if wait else "",
                       "; ".join(map(str, errors))[:MAX_NEEDS_TEXT]))
                if wait:
                    sleep(wait)
        if paused is not None:
            from jobrun import steps_gallery
            url = steps_gallery.url_of(paused.gallery_id)
            projects.add_needs(root, slug, [steps_gallery.READY + url])
            projects.job_update(root, slug, state=WAITING, step=step.id,
                                log="%d/%d %s: waiting for you: %s" % (step.n, total, step.id, url))
            req["waiting_for"] = paused.gallery_id
            return "waiting"
        if rerun is not None:
            reruns = _load_reruns(projdir)
            keys = rerun.keys or [step.id]
            used = [k for k in keys if reruns.get(k, 0) >= 1]
            if used:
                return stop(step, ["asked for a second rerun (%s) from %s: %s"
                                   % (", ".join(used), rerun.from_step, rerun.reason)])
            if rerun.from_step not in [s.id for s in steps]:
                return stop(step, ["asked to rerun from unknown step %r: %s"
                                   % (rerun.from_step, rerun.reason)])
            for k in keys:
                reruns[k] = reruns.get(k, 0) + 1
            _apply_rerun(projdir, steps, reruns, rerun.from_step)
            log("%d/%d %s: rerun from %s: %s"
                % (step.n, total, step.id, rerun.from_step, rerun.reason))
            continue
        if errors:
            return stop(step, errors)
        log("%d/%d %s: %s" % (step.n, total, step.id, _summary(data)))


def _gallery_failed(root, slug, req, why, log=None):
    """A gallery job that stopped: one appended Needs line, the state as it was (R3)."""
    from jobrun import steps_gallery
    projects.add_needs(root, slug, ["Gallery not made: " + why])
    projects.job_update(root, slug, state=steps_gallery.prev_state(req), log=log)


def _project_exists(root, slug):
    try:
        return os.path.isfile(projects._path(root, slug))
    except ValueError:
        return False


def _file_failed(root, path, slug, why, kind=None):
    """Move a request that cannot run to failed/; tell the project if there is one."""
    name = os.path.basename(path)
    _say("request %s: %s: moved to failed/" % (name, why))
    if _project_exists(root, slug):
        try:
            if kind == "yt_notes":
                _notes_failed(root, slug, why, request=name)
            else:
                projects.job_update(root, slug, state="needs you", request=name,
                                    needs=["request %s: %s" % (name, why)])
        except Exception:
            _say(traceback.format_exc())
    _move(path, "failed")
    return "failed"


# ---- waiting requests, review answers and late answers (Task 5) ----

def _park(qd, path, body, gid):
    """queue/<name> -> queue/waiting/<name> with waiting_for: gid. The new file is written
    before the old one goes, so the film never looks idle (stale_busy)."""
    dest = os.path.join(qd, "waiting", os.path.basename(path))
    _write_json(dest, dict(body, waiting_for=gid))
    os.unlink(path)


def _gallery_dir(gid):
    from jobrun import steps_gallery
    if not (isinstance(gid, str) and gid and "/" not in gid and gid not in (".", "..")):
        return None
    return os.path.join(steps_gallery.SHOW_ROOT, gid)


def _gallery_gone(root, path, slug, gid):
    from jobrun import steps_gallery
    name = os.path.basename(path)
    _move(path, os.path.join("..", "failed"))   # queue/waiting/<name> -> queue/failed/<name>
    _say("[%s] waiting request %s: gallery or run folder gone: moved to failed/" % (slug, name))
    if _project_exists(root, slug):
        if isinstance(gid, str) and gid:
            projects.remove_needs(root, slug, [steps_gallery.READY + steps_gallery.url_of(gid)])
        projects.add_needs(root, slug, [GONE])
        projects.job_update(root, slug, state="needs you", request=name, log=GONE)


def check_waiting(root):
    """Each waiting request: answered -> back to queue/; gallery or run folder gone -> failed/."""
    qd = os.path.join(root, "queue")
    wd = os.path.join(qd, "waiting")
    try:
        names = sorted(n for n in os.listdir(wd) if n.endswith(".json") and not n.startswith("."))
    except OSError:
        return
    for name in names:
        path = os.path.join(wd, name)
        try:
            body = _read_request(path)
        except FileNotFoundError:
            continue
        slug = body.get("slug") if body else None
        gid = body.get("waiting_for") if body else None
        gdir = _gallery_dir(gid)
        try:
            projdir = os.path.join(root, slug, "runs", name[:-len(".json")])
        except TypeError:
            projdir = None
        if not (gdir and os.path.isdir(gdir) and projdir and os.path.isdir(projdir)):
            _gallery_gone(root, path, slug, gid)
        elif os.path.isfile(os.path.join(gdir, "answer.json")):
            os.replace(path, os.path.join(qd, name))
            _say("[%s] gallery answered: %s queued again" % (slug, name))
            projects.job_update(root, slug, state="queued",
                                log="gallery answered: the job goes on")


def _project_slugs(root):
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    return [n for n in names if n != "queue" and not n.startswith(".")
            and os.path.isfile(os.path.join(root, n, "project.json"))]


APPLY_NAME = re.compile(r"-apply(-\d+)?\.json$")   # queue_request adds -N on a same-second clash


def _apply_requested(qd, slug, gid):
    for folder in (qd, os.path.join(qd, "waiting"), os.path.join(qd, "failed")):
        for n in projects._requests_for(folder, slug):
            if not APPLY_NAME.search(n):
                continue
            try:
                body = _read_request(os.path.join(folder, n))
            except FileNotFoundError:
                continue
            if body and body.get("gallery") == gid:
                return True
    return False


def check_review(root, slug):
    """A review gallery Ed answered -> one apply request (R3: the state never changes here)."""
    job = projects.load(root, slug).get("job") or {}
    g = job.get("gallery") if isinstance(job, dict) else None
    if not (isinstance(g, dict) and g.get("kind") == "review" and g.get("applied") is False):
        return
    gdir = _gallery_dir(g.get("id"))
    if not gdir or not os.path.isfile(os.path.join(gdir, "answer.json")):
        return
    qd = os.path.join(root, "queue")
    if projects._active_requests(root, slug):   # the film is busy: a later loop queues it
        return
    if _apply_requested(qd, slug, g["id"]):
        return
    projects.queue_request(root, "apply", slug, {"gallery": g["id"], "prev_state": job.get("state")})
    _say("[%s] gallery %s answered: apply queued" % (slug, g["id"]))


YT_APPLY_NAME = re.compile(r"-yt_apply(-\d+)?\.json$")


def _yt_apply_named(qd, slug):
    """Gallery ids named by this project's yt_apply requests in queue/, waiting/ and failed/."""
    out = set()
    for folder in (qd, os.path.join(qd, "waiting"), os.path.join(qd, "failed")):
        for n in projects._requests_for(folder, slug):
            if not YT_APPLY_NAME.search(n):
                continue
            try:
                body = _read_request(os.path.join(folder, n))
            except FileNotFoundError:
                continue
            gs = body.get("galleries") if body else None
            out.update(g for g in gs or [] if isinstance(g, str))
    return out


def check_picks(root, slug):
    """A YouTube project's answered pick galleries -> one yt_apply request (once per gallery: a failed
    one is never queued again by itself)."""
    if projects.load(root, slug).get("kind") != "youtube":
        return
    gids = importlib.import_module("youtube.ask_gallery").answered(root, slug)
    if not gids or projects._active_requests(root, slug):   # busy: a later loop queues it
        return
    named = _yt_apply_named(os.path.join(root, "queue"), slug)
    new = [g for g in gids if g not in named]
    if new:
        projects.queue_request(root, "yt_apply", slug, {"galleries": new})
        _say("[%s] pick gallery answered: yt_apply queued (%s)" % (slug, ", ".join(new)))


def check_orphan_picks(root, slug):
    """An answered pick gallery no item uses any more (a re-run asked the question again and its pick step
    found no gallery to carry over) -> one Needs line (<gallery>/.orphan-seen). Only while nothing of the
    project is queued, running or waiting (its pick step may still link the gallery) or needs Ed's Retry."""
    proj = projects.load(root, slug)
    if proj.get("kind") != "youtube" or (proj.get("job") or {}).get("state") == "needs you":
        return
    if projects._active_requests(root, slug):
        return
    ag = importlib.import_module("youtube.ask_gallery")
    for gid, q in ag.orphans(root, slug):
        line = ag.ORPHAN % q
        projects.add_needs(root, slug, [line])
        projects.job_update(root, slug, log="%s (%s)" % (line, gid))
        ag.mark_orphan(gid)


def _late_seen(gdir):
    try:
        with open(os.path.join(gdir, LATE_SEEN), encoding="utf-8") as f:
            return set(f.read().split())
    except OSError:
        return set()


def check_late(root, slug, shows):
    """One Needs line per late answer file not reported before (kept in <gallery>/.late-seen)."""
    from jobrun import steps_gallery
    for gid in shows:
        if not gid.startswith(slug + "-"):
            continue
        gdir = os.path.join(steps_gallery.SHOW_ROOT, gid)
        try:
            late = sorted(n for n in os.listdir(gdir)
                          if n.startswith("answer-late-") and n.endswith(".json"))
        except OSError:
            continue
        new = [n for n in late if n not in _late_seen(gdir)]
        if not new or (steps_gallery._read_dict(os.path.join(gdir, "gallery.json")) or {}).get(
                "slug") != slug:
            continue
        projects.add_needs(root, slug, [steps_gallery.LATE])
        projects.job_update(root, slug, log="%s (%s)" % (steps_gallery.LATE, ", ".join(new)))
        with open(os.path.join(gdir, LATE_SEEN), "a", encoding="utf-8") as f:
            f.write("".join(n + "\n" for n in new))


def check_superseded(root, slug):
    """One Needs line per superseded review gallery (job.superseded_galleries) whose folder
    holds an answer.json or a scene answer not reported before (<gallery>/.superseded-seen).
    Never applied."""
    from jobrun import steps_gallery
    job = projects.load(root, slug).get("job") or {}
    for gid in job.get("superseded_galleries") or []:
        gdir = _gallery_dir(gid) if isinstance(gid, str) else None
        if not gdir or os.path.exists(os.path.join(gdir, SUPERSEDED_SEEN)):
            continue
        try:     # the whole answer, or scenes the scene page sent one at a time
            names = sorted(n for n in os.listdir(gdir) if n == "answer.json"
                           or (n.startswith("answer-scene-") and n.endswith(".json")))
        except OSError:
            continue
        answers = [a for a in (steps_gallery._read_dict(os.path.join(gdir, n)) for n in names)
                   if a is not None]
        if not answers or (steps_gallery._read_dict(os.path.join(gdir, "gallery.json"))
                           or {}).get("slug") != slug:
            continue
        line = steps_gallery.SUPERSEDED + (
            steps_gallery.SUPERSEDED_RENDER if any(a.get("render") is True for a in answers)
            else "")
        projects.add_needs(root, slug, [line])
        projects.job_update(root, slug, log="%s (%s)" % (line, gid))
        with open(os.path.join(gdir, SUPERSEDED_SEEN), "w", encoding="utf-8") as f:
            f.write("answer.json\n")


def scan_drop(root):
    """New recordings in the YouTube drop folder become "new" projects (youtube.watch_in.scan: listed once
    stable for 60 s; no job starts by itself)."""
    watch_in = importlib.import_module("youtube.watch_in")
    drop = YT_DROP if YT_DROP is not None else importlib.import_module("youtube.steps").YT_IN
    for slug in watch_in.scan(drop, root, os.path.join(root, YT_DROP_STATE), YT_CLOCK()):
        _say("[%s] new YouTube recording, waiting on the pre-run page" % slug)


DROP_SCAN_EVERY = 30   # seconds between drop folder scans of the watcher thread


def start_drop_watch(root, interval=DROP_SCAN_EVERY, stop=None):
    """A daemon thread that scans the YouTube drop folder every `interval` s, also while a job runs
    (a movie render can take hours). It never takes the queue lock: watch_in's own lock serialises
    it with the scan in watch() and the chat start. An error is logged; the thread goes on."""
    import threading
    stop = stop or threading.Event()

    def loop():
        while not stop.is_set():
            try:
                scan_drop(root)
            except Exception:
                _say(traceback.format_exc())
            stop.wait(interval)
    t = threading.Thread(target=loop, name="yt-drop-watch", daemon=True)
    t.start()
    return t


def watch(root):
    """The checks run before each pick; one that fails is logged and never stops the runner."""
    from jobrun import steps_gallery
    try:
        scan_drop(root)
    except Exception:
        _say(traceback.format_exc())
    try:
        check_waiting(root)
    except Exception:
        _say(traceback.format_exc())
    try:
        shows = sorted(os.listdir(steps_gallery.SHOW_ROOT))
    except OSError:
        shows = []
    for slug in _project_slugs(root):
        for fn in (lambda: check_review(root, slug), lambda: check_late(root, slug, shows),
                   lambda: check_superseded(root, slug), lambda: check_picks(root, slug),
                   lambda: check_orphan_picks(root, slug)):
            try:
                fn()
            except Exception:
                _say(traceback.format_exc())


GALLERY_NAME = re.compile(r"-gallery(-\d+)?\.json$")   # -N on a same-second clash


def _quick_gallery_queued(qd, slug):
    """A queued gallery request with the Render button (a Quick-check one) for this film. A
    plain Make gallery request does not count."""
    for n in projects._requests_for(qd, slug):
        if not GALLERY_NAME.search(n):
            continue
        try:
            body = _read_request(os.path.join(qd, n))
        except FileNotFoundError:
            continue
        if body and body.get("render_button") is True:
            return True
    return False


def _applied_render(projdir):
    """The apply job's gallery id when Ed's answer asked to render, else None."""
    try:
        with open(cl.out_path(projdir, cl.APPLY_STEPS[0]), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data.get("gallery") if isinstance(data, dict) and data.get("render") is True else None


def _applied_follow_up(projdir):
    """The apply job's follow-up gallery {render_button} when an edge went past the last frame
    Ed saw, else None."""
    try:
        with open(cl.out_path(projdir, cl.APPLY_STEPS[0]), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    f = data.get("follow_up") if isinstance(data, dict) else None
    return f if isinstance(f, dict) else None


def run_once(root, impl=None, **opts):
    """Process at most one request.

    Returns None (queue empty), 'locked' (another runner holds the lock),
    'done', 'needs you', 'waiting' (parked for Ed's gallery answer) or 'failed' (bad request
    or runner error).
    """
    impl = IMPLS if impl is None else impl
    qd = os.path.join(root, "queue")
    if not os.path.isdir(qd):
        return None
    if not acquire_lock(qd):
        return "locked"
    try:
        watch(root)
        path = pick(qd)
        if path is None:
            return None
        try:
            body = _read_request(path)
        except FileNotFoundError:
            return None
        name = os.path.basename(path)
        slug = body.get("slug") if body else None
        kind = body.get("kind") if body else None
        if not _project_exists(root, slug):
            return _file_failed(root, path, slug, "no project %r" % (slug,))
        if kind not in STEPS:
            return _file_failed(root, path, slug, "unknown job kind %r" % (kind,))
        stem = name[:-len(".json")]
        projdir = os.path.join(root, slug, "runs", stem)
        try:
            _write_json(os.path.join(projdir, "request.json"), body)
        except OSError as e:
            return _file_failed(root, path, slug, "cannot set up run folder: %s" % (e,), kind)
        req = dict(body, root=root, slug=slug, projdir=projdir, request_id=stem)
        _say("[%s] start %s job (%s)" % (slug, kind, stem))
        try:
            result = run_job(req, STEPS[kind], impl, **opts)
        except Exception as e:
            _say(traceback.format_exc())
            try:
                why = "runner error: %s: %s" % (type(e).__name__, e)
                if kind == "gallery":
                    _gallery_failed(root, slug, body, why)
                elif kind == "yt_notes":
                    _notes_failed(root, slug, why)
                else:
                    projects.job_update(root, slug, state="needs you", needs=[why])
            except Exception:
                pass
            result = "failed"
        if result == "waiting":
            _park(qd, path, body, req["waiting_for"])
            _say("[%s] waiting for Ed's gallery answer" % slug)
            return result
        if result == "done" and kind == "yt_notes":   # before the move: killed here, the job is picked up again
            _yt_after(root, slug, kind, body)
        _move(path, "done" if result == "done" else "failed")
        _say("[%s] %s" % (slug, result))
        if result == "done" and kind == "apply":
            gid = _applied_render(projdir)
            if gid:
                _auto_render(root, slug, extra={"gallery": gid})
            follow = _applied_follow_up(projdir)
            if follow is not None:   # Ed 12-17: the edge goes on past what he saw
                projects.queue_request(root, "gallery", slug, {
                    "scope": "edges", "render_button": follow.get("render_button") is True,
                    "prev_state": "ready"})
        if result == "done" and kind in YT_KINDS and kind != "yt_notes":
            _yt_after(root, slug, kind, body)
        if result == "done" and kind == "lucky":
            mode = cl.mode_of(body)
            if mode == "lucky":
                _auto_render(root, slug)
            elif mode == "quick" and not _quick_gallery_queued(qd, slug):
                projects.queue_request(root, "gallery", slug, {"scope": "edges", "render_button": True,
                                                                 "prev_state": "ready"})
        return result
    finally:
        release_lock(qd)


def _on_sigterm(signum, frame):
    raise SystemExit(128 + signum)


def install_sigterm():
    """systemctl stop sends SIGTERM: exit through finally blocks (lock released)."""
    signal.signal(signal.SIGTERM, _on_sigterm)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--once", action="store_true", help="process at most one request and exit")
    g.add_argument("--loop", action="store_true", help="poll the queue every 10 s")
    ap.add_argument("--root", help="projects root (default $JOB_WORK/projects)")
    a = ap.parse_args(argv)
    root = a.root
    if not root:
        work = os.environ.get("JOB_WORK")
        if not work:
            ap.error("set JOB_WORK or pass --root")
        root = os.path.join(work, "projects")
    install_sigterm()
    _load_impls()
    if a.once:
        r = run_once(root)
        _say("result: %s" % (r or "queue empty"))
        return 0
    start_drop_watch(root)
    while True:
        try:
            r = run_once(root)
        except Exception:
            _say(traceback.format_exc())
            r = None
        if r in (None, "locked"):
            time.sleep(QUEUE_POLL)


if __name__ == "__main__":
    sys.exit(main())
