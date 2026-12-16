import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "marker"))

from jobrun import checklist as cl  # noqa: E402
from jobrun import guard, runner  # noqa: E402
import projects  # noqa: E402

NOTES_IDS = [s.id for s in cl.NOTES_STEPS]


def ok_impl(calls, ids):
    def make(sid):
        def fn(projdir, req):
            calls.append(sid)
            return {"ok": True}
        return fn
    return {sid: make(sid) for sid in ids}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, "projects")
        self.slug = "test-movie"
        os.makedirs(os.path.join(self.root, self.slug))
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump({"slug": self.slug, "rev": 3, "marks": [],
                       "job": {"state": "notes queued", "step": "", "log": []}}, f)
        self.qd = os.path.join(self.root, "queue")
        self.sleeps = []
        quiet = mock.patch.object(runner, "_say", lambda msg: None)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        wait = mock.patch.object(runner, "CLAUDE_RETRY_WAIT", 0)
        wait.start()
        self.addCleanup(wait.stop)

    def queue(self, kind="notes"):
        return projects.queue_request(self.root, kind, self.slug, {})

    def opts(self, **kw):
        o = dict(busy=lambda: None, ram_ok=lambda: True, sleep=self.sleeps.append)
        o.update(kw)
        return o

    def job(self):
        return projects.load(self.root, self.slug)["job"]

    def projdir(self, path):
        stem = os.path.basename(path)[:-len(".json")]
        return os.path.join(self.root, self.slug, "runs", stem)


class RunnerTest(Base):
    def test_runs_all_steps_in_order(self):
        path = self.queue()
        calls = []
        res = runner.run_once(self.root, ok_impl(calls, NOTES_IDS), **self.opts())
        self.assertEqual(res, "done")
        self.assertEqual(calls, NOTES_IDS)
        pd = self.projdir(path)
        for s in cl.NOTES_STEPS:
            self.assertTrue(os.path.exists(cl.out_path(pd, s)), s.id)
        with open(os.path.join(pd, "request.json")) as f:
            self.assertEqual(json.load(f)["slug"], self.slug)
        self.assertTrue(os.path.exists(os.path.join(self.qd, "done", os.path.basename(path))))
        self.assertFalse(os.path.exists(path))
        job = self.job()
        self.assertIn("1/7 notes: ok", job["log"])
        self.assertIn("7/7 report: ok", job["log"])
        self.assertEqual(job["state"], "running")  # 'ready' is the report step's job
        self.assertEqual(projects.load(self.root, self.slug)["rev"], 3)

    def test_req_carries_root_slug_projdir(self):
        path = self.queue()
        seen = {}

        def notes(projdir, req):
            seen.update(req, projdir=projdir)
            return {"ok": True}
        impl = ok_impl([], NOTES_IDS)
        impl["notes"] = notes
        runner.run_once(self.root, impl, **self.opts())
        self.assertEqual(seen["root"], self.root)
        self.assertEqual(seen["slug"], self.slug)
        self.assertEqual(seen["kind"], "notes")
        self.assertEqual(seen["projdir"], self.projdir(path))
        self.assertEqual(seen["request_id"], os.path.basename(path)[:-5])

    def test_stops_after_second_invalid_and_sets_needs(self):
        path = self.queue()
        calls = []
        impl = ok_impl(calls, NOTES_IDS)

        def bad(projdir, req):
            calls.append("marks")
            return {"ok": False}
        impl["marks"] = bad
        res = runner.run_once(self.root, impl, **self.opts())
        self.assertEqual(res, "needs you")
        self.assertEqual(calls, ["notes", "marks", "marks"])
        job = self.job()
        self.assertEqual(job["state"], "needs you")
        self.assertEqual(job["step"], "marks")
        self.assertEqual(len(job["needs"]), 1)
        self.assertIn("marks", job["needs"][0])
        self.assertIn("ok: true", job["needs"][0])
        self.assertTrue(os.path.exists(os.path.join(self.qd, "failed", os.path.basename(path))))
        self.assertFalse(os.path.exists(path))
        # failed/ is not picked up again
        self.assertIsNone(runner.run_once(self.root, impl, **self.opts()))

    def test_invalid_then_valid_continues(self):
        self.queue()
        calls = []
        impl = ok_impl(calls, NOTES_IDS)
        tries = []

        def flaky(projdir, req):
            tries.append(1)
            return {"ok": len(tries) > 1}
        impl["blur"] = flaky
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(len(tries), 2)

    def test_exception_counts_as_invalid_attempt(self):
        self.queue()
        n = []

        def boom(projdir, req):
            n.append(1)
            raise RuntimeError("claude -p timed out")
        impl = ok_impl([], NOTES_IDS)
        impl["notes"] = boom
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "needs you")
        self.assertEqual(len(n), 2)
        self.assertIn("claude -p timed out", self.job()["needs"][0])

    def test_claude_step_waits_before_second_try(self):
        # I5: a Claude step's second try waits CLAUDE_RETRY_WAIT s; a script step does not
        self.queue()
        n = []

        def flaky(projdir, req):
            n.append(1)
            return {"ok": len(n) > 1}
        impl = ok_impl([], NOTES_IDS)
        impl["notes"] = flaky   # kind claude
        with mock.patch.object(runner, "CLAUDE_RETRY_WAIT", 180):
            self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(self.sleeps, [180])
        self.assertTrue(any("after waiting 3 min" in l for l in self.job()["log"]))

    def test_script_step_retries_at_once(self):
        self.queue()
        tries = []

        def flaky(projdir, req):
            tries.append(1)
            return {"ok": len(tries) > 1}
        impl = ok_impl([], NOTES_IDS)
        impl["marks"] = flaky
        with mock.patch.object(runner, "CLAUDE_RETRY_WAIT", 180):
            self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(self.sleeps, [])

    def test_missing_impl_needs_you(self):
        self.queue()
        impl = ok_impl([], NOTES_IDS)
        del impl["draft"]
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "needs you")
        self.assertEqual(self.job()["needs"], ["draft: no implementation for draft"])

    def test_resume_skips_done_steps(self):
        path = self.queue()
        calls = []
        impl = ok_impl(calls, NOTES_IDS)

        def crash(projdir, req):
            raise KeyboardInterrupt  # service killed mid-step
        impl["draft"] = crash
        with self.assertRaises(KeyboardInterrupt):
            runner.run_once(self.root, impl, **self.opts())
        self.assertEqual(calls, ["notes", "marks", "blur"])
        self.assertTrue(os.path.exists(path))  # still queued
        self.assertFalse(os.path.exists(os.path.join(self.qd, ".running")))
        calls.clear()
        impl = ok_impl(calls, NOTES_IDS)
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(calls, ["draft", "verify_mutes", "verify_picture", "report"])
        self.assertEqual(os.listdir(os.path.join(self.root, self.slug, "runs")),
                         [os.path.basename(path)[:-5]])

    def test_rerun_resets_and_continues_once(self):
        path = self.queue()
        calls = []
        impl = ok_impl(calls, NOTES_IDS)

        def vm(projdir, req):
            calls.append("verify_mutes")
            if calls.count("verify_mutes") == 1:
                raise cl.Rerun("draft", "mute at 12.3 s still audible")
            return {"ok": True}
        impl["verify_mutes"] = vm
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(calls, NOTES_IDS[:5] + ["draft", "verify_mutes",
                                                 "verify_picture", "report"])
        pd = self.projdir(path)
        with open(os.path.join(pd, "steps", "reruns.json")) as f:
            self.assertEqual(json.load(f), {"verify_mutes": 1})
        self.assertTrue(any("rerun from draft" in l for l in self.job()["log"]))

    def test_second_rerun_from_same_step_needs_you(self):
        self.queue()
        calls = []
        impl = ok_impl(calls, NOTES_IDS)

        def vm(projdir, req):
            calls.append("verify_mutes")
            raise cl.Rerun("draft", "still audible")
        impl["verify_mutes"] = vm
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "needs you")
        self.assertEqual(calls.count("draft"), 2)
        self.assertEqual(calls.count("verify_mutes"), 2)
        job = self.job()
        self.assertTrue(job["needs"][0].startswith("verify_mutes:"))
        self.assertIn("still audible", job["needs"][0])

    def test_rerun_keys_share_budgets(self):
        self.queue()
        calls = []
        impl = ok_impl(calls, NOTES_IDS)

        def vp(projdir, req):
            calls.append("verify_picture")
            if calls.count("verify_picture") == 1:
                raise cl.Rerun("draft", "both", keys=["verify_mutes", "verify_picture"])
            if calls.count("verify_picture") == 2:
                raise cl.Rerun("draft", "mutes again", keys=["verify_mutes"])
            return {"ok": True}
        impl["verify_picture"] = vp
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "needs you")
        self.assertIn("second rerun (verify_mutes)", self.job()["needs"][0])
        self.assertEqual(calls.count("draft"), 2)

    def test_killed_between_count_and_reset_finishes_reset(self):
        path = self.queue()
        pd = self.projdir(path)
        steps = {s.id: s for s in cl.NOTES_STEPS}
        for sid in ("notes", "marks", "blur", "draft", "verify_mutes"):
            cl.record(pd, steps[sid], {"ok": True})
        os.makedirs(os.path.join(pd, "steps"), exist_ok=True)
        with open(os.path.join(pd, "steps", "rerun-pending.json"), "w") as f:
            json.dump({"counts": {"verify_picture": 1}, "from": "draft"}, f)
        calls = []
        self.assertEqual(runner.run_once(self.root, ok_impl(calls, NOTES_IDS), **self.opts()),
                         "done")
        self.assertEqual(calls, ["draft", "verify_mutes", "verify_picture", "report"])
        with open(os.path.join(pd, "steps", "reruns.json")) as f:
            self.assertEqual(json.load(f), {"verify_picture": 1})
        self.assertFalse(os.path.exists(os.path.join(pd, "steps", "rerun-pending.json")))

    def test_bad_request_goes_to_failed(self):
        os.makedirs(self.qd, exist_ok=True)
        p = os.path.join(self.qd, "20261215T000000-x-bogus.json")
        with open(p, "w") as f:
            json.dump({"kind": "bogus", "slug": self.slug}, f)
        self.assertEqual(runner.run_once(self.root, {}, **self.opts()), "failed")
        self.assertTrue(os.path.exists(os.path.join(self.qd, "failed", os.path.basename(p))))

    def test_finished_job_does_not_flip_back_to_running(self):
        path = self.queue()
        stem = os.path.basename(path)[:-5]
        pd = os.path.join(self.root, self.slug, "runs", stem)
        for st in cl.NOTES_STEPS:
            cl.record(pd, st, {"ok": True})
        projects.job_update(self.root, self.slug, state="ready", needs=["keep me"])
        self.assertEqual(runner.run_once(self.root, {}, **self.opts()), "done")
        self.assertEqual(self.job()["state"], "ready")
        self.assertEqual(self.job()["needs"], ["keep me"])

    def test_rerun_count_written_before_reset(self):
        path = self.queue()
        pd = self.projdir(path)
        seen = []
        real = cl.reset_from

        def spy(projdir, steps, sid):
            seen.append(os.path.exists(os.path.join(projdir, "steps", "reruns.json")))
            return real(projdir, steps, sid)
        impl = ok_impl([], NOTES_IDS)
        n = []

        def vm(projdir, req):
            n.append(1)
            if len(n) == 1:
                raise cl.Rerun("draft", "x")
            return {"ok": True}
        impl["verify_mutes"] = vm
        with mock.patch.object(cl, "reset_from", spy):
            self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(seen, [True])
        self.assertTrue(os.path.isdir(pd))

    def test_bad_kind_with_project_sets_needs(self):
        os.makedirs(self.qd, exist_ok=True)
        name = "20261215T000000-test-movie-bogus.json"
        with open(os.path.join(self.qd, name), "w") as f:
            json.dump({"kind": "bogus", "slug": self.slug}, f)
        self.assertEqual(runner.run_once(self.root, {}, **self.opts()), "failed")
        job = self.job()
        self.assertEqual(job["state"], "needs you")
        self.assertTrue(job["needs"][0].startswith("request %s: " % name))
        self.assertIn("bogus", job["needs"][0])

    def test_valid_kind_without_project_goes_to_failed(self):
        os.makedirs(self.qd, exist_ok=True)
        for i, slug in enumerate(["no-such-movie", 42, None]):
            p = os.path.join(self.qd, "2026121%dT000000-x-notes.json" % i)
            with open(p, "w") as f:
                json.dump({"kind": "notes", "slug": slug}, f)
            self.assertEqual(runner.run_once(self.root, {}, **self.opts()), "failed")
            self.assertTrue(os.path.exists(os.path.join(self.qd, "failed",
                                                        os.path.basename(p))))

    def test_setup_error_files_request_in_failed(self):
        path = self.queue()

        def boom(p, obj):
            raise PermissionError(13, "Permission denied", p)
        with mock.patch.object(runner, "_write_json", boom):
            self.assertEqual(runner.run_once(self.root, ok_impl([], NOTES_IDS),
                                             **self.opts()), "failed")
        self.assertTrue(os.path.exists(os.path.join(self.qd, "failed", os.path.basename(path))))
        job = self.job()
        self.assertEqual(job["state"], "needs you")
        self.assertIn("Permission denied", job["needs"][0])

    def test_sigterm_releases_lock_and_keeps_request(self):
        path = self.queue()
        started = os.path.join(self._tmp.name, "started")
        driver = os.path.join(self._tmp.name, "driver.py")
        with open(driver, "w") as f:
            f.write(DRIVER)
        proc = subprocess.Popen([sys.executable, driver, os.path.join(HERE, "..", ".."),
                                 self.root, started],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        self.addCleanup(proc.wait)
        for _ in range(500):
            if os.path.exists(started):
                break
            time.sleep(0.01)
        self.assertTrue(os.path.exists(started))
        self.assertTrue(os.path.exists(os.path.join(self.qd, ".running")))
        proc.terminate()
        _, err = proc.communicate(timeout=20)
        self.assertEqual(proc.returncode, 128 + 15, err)
        self.assertFalse(os.path.exists(os.path.join(self.qd, ".running")))
        self.assertTrue(os.path.exists(path))  # left in queue for resume
        self.assertEqual(self.job()["state"], "running")

    def test_heavy_step_waits_while_busy(self):
        self.queue()
        answers = ["harvest-books", "harvest-books", None, None, None, None, None]
        busy_calls = []

        def busy():
            busy_calls.append(1)
            return answers.pop(0)
        res = runner.run_once(self.root, ok_impl([], NOTES_IDS),
                              **self.opts(busy=busy))
        self.assertEqual(res, "done")
        self.assertEqual(self.sleeps, [60, 60])
        waits = [l for l in self.job()["log"] if l.startswith("waiting")]
        self.assertEqual(waits, ["waiting: harvest-books is running"])
        # light steps (notes, marks, report) never ask the guard
        heavy = sum(1 for s in cl.NOTES_STEPS if s.heavy)
        self.assertEqual(len(busy_calls), heavy + 2)

    def test_heavy_step_waits_on_low_ram(self):
        self.queue()
        ram = [False, False, False] + [True] * 10
        res = runner.run_once(self.root, ok_impl([], NOTES_IDS),
                              **self.opts(ram_ok=lambda: ram.pop(0)))
        self.assertEqual(res, "done")
        self.assertEqual(self.sleeps, [60, 60, 60])
        waits = [l for l in self.job()["log"] if l.startswith("waiting")]
        self.assertEqual(len(waits), 1)


DRIVER = """
import os, sys, time
sys.path.insert(0, sys.argv[1])
from jobrun import runner
root, started = sys.argv[2], sys.argv[3]

def slow(projdir, req):
    open(started, "w").close()
    time.sleep(30)

_load = runner._load_impls

def load_then_slow():  # the real impls load in main(); the slow stand-in replaces notes
    _load()
    runner.register_impl("notes", slow)

runner._load_impls = load_then_slow
sys.exit(runner.main(["--once", "--root", root]))
"""


class LuckyStepsTest(unittest.TestCase):
    def test_lucky_steps_order(self):
        self.assertEqual([s.id for s in cl.LUCKY_STEPS],
                         ["lucky_review", "marks", "blur", "draft", "verify_mutes",
                          "verify_picture", "lucky_recheck", "report"])
        self.assertIs(runner.STEPS["lucky"], cl.LUCKY_STEPS)
        by = {s.id: s for s in cl.LUCKY_STEPS}
        self.assertEqual((by["lucky_review"].kind, by["lucky_recheck"].kind), ("batch", "batch"))
        notes = {s.id: s for s in cl.NOTES_STEPS}
        for sid in ("marks", "blur", "draft", "verify_mutes", "verify_picture", "report"):
            self.assertEqual((by[sid].kind, by[sid].heavy), (notes[sid].kind, notes[sid].heavy))

    def test_verify_knows_lucky(self):
        from jobrun import verify
        self.assertIs(verify._steps("lucky"), cl.LUCKY_STEPS)


class LuckyNeedsTest(Base):
    def test_lucky_start_keeps_clean_needs(self):
        need = "Subtitle swear at 4:10 unsure"
        projects.job_update(self.root, self.slug, needs=[need])
        seen = {}

        def lucky_review(projdir, req):
            seen["during"] = list(self.job().get("needs") or [])
            projects.add_needs(self.root, self.slug, [need, "Lucky: cut 1:00-1:05 (unsure)"])
            return {"ok": True}
        impl = ok_impl([], [s.id for s in cl.LUCKY_STEPS])
        impl["lucky_review"] = lucky_review
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv"})
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(seen["during"], [need])
        self.assertEqual(self.job()["needs"], [need, "Lucky: cut 1:00-1:05 (unsure)"])

    def test_notes_start_still_clears_needs(self):
        projects.job_update(self.root, self.slug, needs=["old"])
        self.queue("notes")
        runner.run_once(self.root, ok_impl([], NOTES_IDS), **self.opts())
        self.assertEqual(self.job().get("needs"), [])


class AutoRenderTest(Base):
    def lucky_impl(self, state="ready", marks=None):
        impl = ok_impl([], [s.id for s in cl.LUCKY_STEPS])

        def report(projdir, req):
            projects.job_update(self.root, self.slug, state=state, step="report")
            return {"ok": True}
        impl["report"] = report
        return impl

    def run_lucky(self, auto_render, **kw):
        projects.queue_request(self.root, "lucky", self.slug,
                               {"movie": "m.mkv", "mode": "lucky" if auto_render else "normal",
                                "auto_render": auto_render})
        return runner.run_once(self.root, self.lucky_impl(**kw), **self.opts())

    def renders(self):
        return [f for f in os.listdir(self.qd) if f.endswith("-render.json")]

    def test_runner_auto_render_queues_render(self):
        rev = projects.load(self.root, self.slug)["rev"]
        self.assertEqual(self.run_lucky(True), "done")
        self.assertEqual(len(self.renders()), 1)
        with open(os.path.join(self.qd, self.renders()[0])) as f:
            body = json.load(f)
        self.assertEqual((body["kind"], body["approved_rev"], body["lucky"]),
                         ("render", rev, True))
        self.assertEqual(self.job()["state"], "render queued")
        self.assertTrue(os.listdir(os.path.join(self.qd, "done")))   # the lucky request moved first

    def test_runner_auto_render_refused_needs_line(self):
        proj = projects.load(self.root, self.slug)
        proj["marks"] = [{"id": "n1", "mode": "N", "start": 5.0, "end": 6.0, "by": "claude"}]
        projects.save_marks(self.root, self.slug, proj["marks"], 3)
        with mock.patch("jobrun.approval.blockers",
                        lambda p: [{"t": 65.0, "why": "Open note"}]):
            self.assertEqual(self.run_lucky(True), "done")
        self.assertEqual(self.renders(), [])
        job = self.job()
        self.assertEqual(job["state"], "ready")
        self.assertTrue(any(n.startswith("Auto render not started: fix these first")
                            for n in job["needs"]), job["needs"])
        self.assertIn("Open note", " ".join(job["needs"]))

    def test_runner_auto_render_refused_when_not_ready(self):
        self.assertEqual(self.run_lucky(True, state="needs you"), "done")
        self.assertEqual(self.renders(), [])
        self.assertTrue(self.job()["needs"][-1].startswith("Auto render not started: "))
        self.assertEqual(self.job()["state"], "needs you")

    def test_runner_no_auto_render_no_render(self):
        self.assertEqual(self.run_lucky(False), "done")
        self.assertEqual(self.renders(), [])
        self.assertEqual(self.job()["state"], "ready")

    def galleries(self):
        return [f for f in os.listdir(self.qd) if f.endswith("-gallery.json")]

    def test_runner_after_lucky_by_mode(self):
        self.assertEqual(self.run_lucky(True), "done")
        self.assertEqual((len(self.renders()), self.galleries()), (1, []))

    def test_runner_after_lucky_quick_queues_gallery(self):
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv", "mode": "quick"})
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        self.assertEqual(self.renders(), [])
        g = self.galleries()
        self.assertEqual(len(g), 1)
        with open(os.path.join(self.qd, g[0])) as f:
            body = json.load(f)
        self.assertEqual((body["kind"], body["scope"], body["render_button"], body["prev_state"]),
                         ("gallery", "edges", True, "ready"))

    def test_runner_after_lucky_quick_no_second_gallery(self):
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv", "mode": "quick"})
        projects.queue_request(self.root, "gallery", self.slug, {"scope": "edges"})
        g = self.galleries()[0]   # a later stamp, so the lucky job is picked first
        os.rename(os.path.join(self.qd, g), os.path.join(self.qd, "99999999T999999-" + g.split("-", 1)[1]))
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        self.assertEqual(len(self.galleries()), 1)

    def test_runner_after_lucky_normal_does_nothing(self):
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv", "mode": "normal"})
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        self.assertEqual((self.renders(), self.galleries()), ([], []))

    def test_runner_after_old_lucky_request_maps(self):
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv", "auto_render": False})
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        self.assertEqual((self.renders(), len(self.galleries())), ([], 1))   # old lucky alone = quick

    def test_runner_auto_render_only_for_lucky_kind(self):
        projects.queue_request(self.root, "notes", self.slug, {"auto_render": True})
        impl = ok_impl([], NOTES_IDS)
        runner.run_once(self.root, impl, **self.opts())
        self.assertEqual(self.renders(), [])

    def test_runner_failed_lucky_job_no_render(self):
        projects.queue_request(self.root, "lucky", self.slug, {"mode": "lucky", "auto_render": True})
        impl = self.lucky_impl()
        impl["blur"] = lambda projdir, req: (_ for _ in ()).throw(RuntimeError("boom"))
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "needs you")
        self.assertEqual(self.renders(), [])


class PickTest(Base):
    def setUp(self):
        super().setUp()
        os.makedirs(self.qd)
        self.t = [0.0]

    def clock(self):
        return self.t[0]

    def write(self, name, body):
        p = os.path.join(self.qd, name)
        with open(p, "w") as f:
            f.write(body)
        return p

    def test_pick_ignores_dotfiles_and_waits_on_empty(self):
        self.write(".tmpabc.json", '{"kind":"notes"}')
        self.write(".running", "123")
        empty = self.write("20261215T000001-a-notes.json", "")
        self.write("20261215T000002-b-notes.json", '{"kind":"notes","slug":"b"}')
        os.makedirs(os.path.join(self.qd, "done"))

        def sleep(s):
            self.t[0] += s
            with open(empty, "w") as f:
                f.write('{"kind":"notes","slug":"a"}')
        self.assertEqual(runner.pick(self.qd, sleep=sleep, clock=self.clock), empty)
        self.assertLessEqual(self.t[0], 30)

    def test_pick_gives_up_on_bad_file_after_30s(self):
        bad = self.write("20261215T000001-a-notes.json", "{not json")
        good = self.write("20261215T000002-b-notes.json", '{"kind":"notes","slug":"b"}')

        def sleep(s):
            self.t[0] += s
        self.assertEqual(runner.pick(self.qd, sleep=sleep, clock=self.clock), good)
        self.assertGreaterEqual(self.t[0], 30)
        self.assertTrue(os.path.exists(os.path.join(self.qd, "failed", os.path.basename(bad))))

    def test_pick_oldest_and_empty_queue(self):
        self.assertIsNone(runner.pick(self.qd))
        b = self.write("20261215T000002-b-notes.json", '{"slug":"b"}')
        self.write("20261215T000003-c-notes.json", '{"slug":"c"}')
        self.assertEqual(runner.pick(self.qd), b)
        self.assertIsNone(runner.pick(os.path.join(self.qd, "missing")))


class LockTest(Base):
    def lock_with(self, pid):
        os.makedirs(self.qd, exist_ok=True)
        with open(os.path.join(self.qd, ".running"), "w") as f:
            f.write(str(pid))

    def test_one_job_at_a_time_lock(self):
        path = self.queue()
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                                  "runner.py"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        for _ in range(200):  # wait until the child has exec'd
            with open("/proc/%d/cmdline" % other.pid, "rb") as f:
                if b"runner.py" in f.read():
                    break
            time.sleep(0.01)
        self.lock_with(other.pid)
        calls = []
        self.assertEqual(runner.run_once(self.root, ok_impl(calls, NOTES_IDS), **self.opts()),
                         "locked")
        self.assertEqual(calls, [])
        self.assertTrue(os.path.exists(path))

    def test_stale_lock_is_taken_over(self):
        self.queue()
        dead = subprocess.Popen([sys.executable, "-c", "pass", "runner.py"])
        dead.wait()
        self.lock_with(dead.pid)
        self.assertEqual(runner.run_once(self.root, ok_impl([], NOTES_IDS), **self.opts()),
                         "done")
        self.assertFalse(os.path.exists(os.path.join(self.qd, ".running")))

    def test_lock_held_by_reused_pid_is_stale(self):
        self.queue()
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        self.lock_with(other.pid)  # alive, but not a runner (pid reused after a reboot)
        self.assertEqual(runner.run_once(self.root, ok_impl([], NOTES_IDS), **self.opts()),
                         "done")

    def runner_child(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                                  "runner.py"])
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        for _ in range(200):  # wait until the child has exec'd
            with open("/proc/%d/cmdline" % other.pid, "rb") as f:
                if b"runner.py" in f.read():
                    break
            time.sleep(0.01)
        return other

    def test_lock_held_by_own_pid_is_stale(self):
        # SIGTERM skipped finally, and after a reboot the service got the same pid
        self.queue()
        self.lock_with(os.getpid())
        # make our own process look exactly like the service
        p = mock.patch.object(runner, "_cmdline", lambda pid: b"python3\0runner.py\0--loop")
        p.start()
        self.addCleanup(p.stop)
        self.assertEqual(runner.run_once(self.root, ok_impl([], NOTES_IDS), **self.opts()),
                         "done")

    def test_lock_from_another_boot_is_stale(self):
        boot = os.path.join(self._tmp.name, "boot_id")
        with open(boot, "w") as f:
            f.write("boot-now\n")
        p = mock.patch.object(runner, "BOOT_ID_PATH", boot)
        p.start()
        self.addCleanup(p.stop)
        self.queue()
        other = self.runner_child()
        self.lock_with("%d\nboot-now" % other.pid)
        self.assertEqual(runner.run_once(self.root, ok_impl([], NOTES_IDS), **self.opts()),
                         "locked")
        self.lock_with("%d\nboot-before" % other.pid)
        self.assertEqual(runner.run_once(self.root, ok_impl([], NOTES_IDS), **self.opts()),
                         "done")

    def test_lock_excludes_second_holder(self):
        os.makedirs(self.qd)
        self.assertTrue(runner.acquire_lock(self.qd))
        with open(os.path.join(self.qd, ".running")) as f:
            parts = f.read().split()
        self.assertEqual(parts[0], str(os.getpid()))
        self.assertEqual(parts[1], runner._boot_id())
        runner.release_lock(self.qd)
        self.assertFalse(os.path.exists(os.path.join(self.qd, ".running")))


class GuardTest(unittest.TestCase):
    def test_heavy_busy_names(self):
        self.assertIsNone(guard.heavy_busy(names=lambda: ["video-editor", "jellyfin"],
                                           extra=[]))
        for n in ("harvest-books", "grid-3", "bakeoff-a", "stems", "stems-run"):
            self.assertEqual(guard.heavy_busy(names=lambda: ["caddy", n], extra=[]), n)
        self.assertIsNone(guard.heavy_busy(names=lambda: ["my-harvest-x"], extra=[]))

    def test_heavy_busy_docker_failure_counts_as_busy(self):
        def fail():
            raise OSError("docker: not found")
        self.assertIn("docker ps failed", guard.heavy_busy(names=fail))

    def test_heavy_busy_extra_hook(self):
        self.assertEqual(guard.heavy_busy(names=lambda: [], extra=[lambda: None,
                                                                   lambda: "render x"]),
                         "render x")

    def test_editor_busy(self):
        self.assertIn(guard.editor_busy, guard.EXTRA_CHECKS)
        self.assertEqual(
            guard.editor_busy(ps=lambda: "123 ffmpeg -i /videos/in/a.mkv out.mp4\n9 whisper\n"),
            "video-editor: 123 ffmpeg -i /videos/in/a.mkv out.mp4")
        self.assertIsNone(guard.editor_busy(ps=lambda: ""))

        def down():
            raise subprocess.TimeoutExpired("docker", 60)
        self.assertIsNone(guard.editor_busy(ps=down))
        self.assertEqual(guard.heavy_busy(names=lambda: [], extra=[
            lambda: guard.editor_busy(ps=lambda: "7 python3 scenefind.py\n")]),
            "video-editor: 7 python3 scenefind.py")

    def test_editor_busy_ignores_zombies(self):
        # dead children the container never reaped use nothing; they must not hold the queue
        self.assertIsNone(guard.editor_busy(ps=lambda: "53579 [ffmpeg] <defunct>\n53620 [ffmpeg] <defunct>\n"))
        self.assertEqual(
            guard.editor_busy(ps=lambda: "53579 [ffmpeg] <defunct>\n88 ffmpeg -i a.mkv b.mp4\n"),
            "video-editor: 88 ffmpeg -i a.mkv b.mp4")

    def test_editor_pattern_covers_runner_scripts(self):
        # M2: an orphaned Whisper/scan/draft process from a killed run must be waited for
        import re
        for cmd in ("python3 /work/tools/word_times.py --in a.mkv",
                    "python3 /work/tools/scan2.py a.mkv",
                    "python3 /work/tools/draft.py --project x",
                    "python3 /work/tools/verify_draft.py x"):
            self.assertTrue(re.search(guard.EDITOR_PATTERN, cmd), cmd)
        self.assertFalse(re.search(guard.EDITOR_PATTERN, "bash -l"))

    def test_ram_ok(self):
        with tempfile.NamedTemporaryFile("w", suffix="meminfo", delete=False) as f:
            f.write("MemTotal:       32000000 kB\nMemFree:  100 kB\n"
                    "MemAvailable:    3500000 kB\n")
        self.addCleanup(os.unlink, f.name)
        self.assertTrue(guard.ram_ok(meminfo=f.name))
        self.assertFalse(guard.ram_ok(min_gb=4, meminfo=f.name))
        self.assertFalse(guard.ram_ok(meminfo="/nonexistent/meminfo"))


if __name__ == "__main__":
    unittest.main()
