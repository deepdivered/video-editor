import json
import os
import re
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
        from jobrun import steps_gallery
        self.show = os.path.join(self._tmp.name, "show")
        os.makedirs(self.show)
        show = mock.patch.object(steps_gallery, "SHOW_ROOT", self.show)
        show.start()
        self.addCleanup(show.stop)
        self.yt_in = os.path.join(self._tmp.name, "yt_in")   # never the real drop folder
        os.makedirs(self.yt_in)
        drop = mock.patch.object(runner, "YT_DROP", self.yt_in)
        drop.start()
        self.addCleanup(drop.stop)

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
                         ["lucky_review", "ask_ed", "marks", "blur", "draft", "verify_mutes",
                          "verify_picture", "lucky_recheck", "ask_ed2", "report"])
        self.assertEqual([s.id for s in cl.APPLY_STEPS],
                         ["gallery_apply", "marks", "blur", "draft", "verify_mutes",
                          "verify_picture", "report"])
        self.assertIs(runner.STEPS["apply"], cl.APPLY_STEPS)
        ask = {s.id: s for s in cl.LUCKY_STEPS}
        self.assertEqual((ask["ask_ed"].heavy, ask["ask_ed2"].heavy), (True, True))   # ruling
        self.assertIs(runner.STEPS["lucky"], cl.LUCKY_STEPS)
        by = {s.id: s for s in cl.LUCKY_STEPS}
        self.assertEqual((by["lucky_review"].kind, by["lucky_recheck"].kind), ("batch", "batch"))
        notes = {s.id: s for s in cl.NOTES_STEPS}
        for sid in ("marks", "blur", "draft", "verify_mutes", "verify_picture", "report"):
            self.assertEqual((by[sid].kind, by[sid].heavy), (notes[sid].kind, notes[sid].heavy))

    def test_verify_knows_lucky(self):
        from jobrun import verify
        self.assertIs(verify._steps("lucky"), cl.LUCKY_STEPS)
        self.assertIs(verify._steps("apply"), cl.APPLY_STEPS)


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
        return [f for f in os.listdir(self.qd) if re.search(r"-gallery(-\d+)?\.json$", f)]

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
        projects.queue_request(self.root, "gallery", self.slug, {"scope": "edges",
                                                                 "render_button": True})
        g = self.galleries()[0]   # a later stamp, so the lucky job is picked first
        os.rename(os.path.join(self.qd, g), os.path.join(self.qd, "99999999T999999-" + g.split("-", 1)[1]))
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        self.assertEqual(len(self.galleries()), 1)

    def test_quick_gallery_dedupe_numbered_name_and_render_button(self):
        # a queued Quick gallery under a -gallery-2 name (same-second clash) still counts
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv", "mode": "quick"})
        with open(os.path.join(self.qd, "99999999T999999-%s-gallery-2.json" % self.slug), "w") as f:
            json.dump({"kind": "gallery", "slug": self.slug, "scope": "edges",
                       "render_button": True}, f)
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        self.assertEqual(len(self.galleries()), 1)
        # a plain Make gallery request (no Render button) does not stop the Quick one
        for n in self.galleries():
            os.unlink(os.path.join(self.qd, n))
        projects.queue_request(self.root, "lucky", self.slug, {"movie": "m.mkv", "mode": "quick"})
        with open(os.path.join(self.qd, "99999999T999999-%s-gallery.json" % self.slug), "w") as f:
            json.dump({"kind": "gallery", "slug": self.slug, "scope": "mark", "mark": "c1"}, f)
        self.assertEqual(runner.run_once(self.root, self.lucky_impl(), **self.opts()), "done")
        bodies = []
        for n in self.galleries():
            with open(os.path.join(self.qd, n)) as f:
                bodies.append(json.load(f))
        self.assertEqual(sorted(b.get("render_button") is True for b in bodies), [False, True])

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


LUCKY_IDS = [s.id for s in cl.LUCKY_STEPS]
APPLY_IDS = [s.id for s in cl.APPLY_STEPS]


class WaitingTest(Base):
    """Task 5: an ask pause parks the request in queue/waiting/ until Ed answers."""

    GID = "test-movie-ask-20261216T120000Z"

    def gallery(self, gid=None, kind="ask", frames=(), render_button=False):
        gid = gid or self.GID
        d = os.path.join(self.show, gid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "gallery.json"), "w") as f:
            json.dump({"id": gid, "kind": kind, "slug": self.slug, "frames": list(frames),
                       "render_button": render_button}, f)
        return d

    def answer(self, gid=None, name="answer.json", **body):
        with open(os.path.join(self.show, gid or self.GID, name), "w") as f:
            json.dump(dict({"render": False, "frames": []}, **body), f)

    def pausing_impl(self, calls):
        impl = ok_impl(calls, LUCKY_IDS)
        answered = os.path.join(self.show, self.GID, "answer.json")

        def ask_ed(projdir, req):
            calls.append("ask_ed")
            if not os.path.exists(answered):
                self.gallery()
                raise cl.Paused(self.GID)
            return {"ok": True, "asked": 1, "lines": [], "needs": []}
        impl["ask_ed"] = ask_ed
        return impl

    def waiting(self):
        return sorted(os.listdir(os.path.join(self.qd, "waiting")))

    def in_queue(self):
        if not os.path.isdir(self.qd):
            return []
        return sorted(n for n in os.listdir(self.qd) if n.endswith(".json"))

    def pause(self, calls=None):
        calls = [] if calls is None else calls
        path = projects.queue_request(self.root, "lucky", self.slug, {"mode": "quick"})
        res = runner.run_once(self.root, self.pausing_impl(calls), **self.opts())
        return path, res

    def test_ask_pause_parks_request(self):
        calls = []
        path, res = self.pause(calls)
        self.assertEqual(res, "waiting")
        self.assertEqual(calls, ["lucky_review", "ask_ed"])
        self.assertEqual(self.waiting(), [os.path.basename(path)])
        self.assertEqual(self.in_queue(), [])
        job = self.job()
        self.assertEqual(job["state"], "waiting for you")
        from jobrun import steps_gallery
        self.assertIn("Gallery ready: " + steps_gallery.url_of(self.GID), job["needs"])
        self.assertFalse(os.path.exists(os.path.join(self.qd, runner.LOCK)))  # lock released
        self.assertTrue(os.path.isdir(self.projdir(path)))                  # run folder kept
        # no quick-check gallery yet: the lucky job is not done
        self.assertEqual([n for n in self.in_queue() if n.endswith("-gallery.json")], [])

    def test_waiting_request_requeued_on_answer(self):
        calls = []
        path, _ = self.pause(calls)
        name = os.path.basename(path)
        self.assertIsNone(runner.run_once(self.root, self.pausing_impl(calls), **self.opts()))
        self.assertEqual(self.waiting(), [name])                # no answer: stays parked
        self.answer()
        calls.clear()
        res = runner.run_once(self.root, self.pausing_impl(calls), **self.opts())
        self.assertEqual(res, "done")
        self.assertEqual(calls, LUCKY_IDS[1:])                  # resumed at ask_ed
        self.assertEqual(self.waiting(), [])
        self.assertTrue(os.path.exists(os.path.join(self.qd, "done", name)))

    def test_waiting_with_missing_gallery_fails_once(self):
        import shutil
        path, _ = self.pause()
        name = os.path.basename(path)
        shutil.rmtree(os.path.join(self.show, self.GID))
        runner.watch(self.root)
        self.assertEqual(self.waiting(), [])
        self.assertTrue(os.path.exists(os.path.join(self.qd, "failed", name)))
        job = self.job()
        self.assertEqual(job["state"], "needs you")
        self.assertEqual(job["needs"].count("Gallery gone: press Retry to ask again"), 1)
        log = list(job["log"])
        runner.watch(self.root)
        runner.watch(self.root)
        self.assertEqual(self.job()["log"], log)
        self.assertEqual(self.job()["needs"].count("Gallery gone: press Retry to ask again"), 1)
        # Retry: the line goes when the job's next run starts
        self.assertEqual(projects.retry_request(self.root, self.slug), name)
        runner.run_once(self.root, self.pausing_impl([]), **self.opts())
        self.assertNotIn("Gallery gone: press Retry to ask again", self.job()["needs"])
        self.assertEqual(self.waiting(), [name])                 # asked again
        os.unlink(os.path.join(self.qd, "waiting", name))
        # the run folder gone does the same
        path2, _ = self.pause()
        shutil.rmtree(self.projdir(path2))
        runner.watch(self.root)
        self.assertTrue(os.path.exists(os.path.join(self.qd, "failed", os.path.basename(path2))))

    def test_other_jobs_run_while_waiting(self):
        self.pause()
        other = "other-film"
        os.makedirs(os.path.join(self.root, other))
        with open(os.path.join(self.root, other, "project.json"), "w") as f:
            json.dump({"slug": other, "rev": 1, "marks": [], "job": {"state": "notes queued"}}, f)
        projects.queue_request(self.root, "notes", other, {})
        calls = []
        self.assertEqual(runner.run_once(self.root, ok_impl(calls, NOTES_IDS), **self.opts()),
                         "done")
        self.assertEqual(calls, NOTES_IDS)
        self.assertEqual(len(self.waiting()), 1)
        # the waiting film refuses new work and is not a left-over busy state
        job = self.job()
        self.assertIn("waiting for you", projects.BUSY_STATES)
        self.assertFalse(projects.stale_busy(self.root, self.slug, job))
        for call in (lambda: projects.queue_notes(self.root, self.slug),
                     lambda: projects.queue_render(self.root, self.slug, 3, lambda p: []),
                     lambda: projects.queue_gallery(self.root, self.slug)):
            with self.assertRaises(projects.RenderRefused) as cm:
                call()
            self.assertEqual(cm.exception.code, 409)
        with self.assertRaises(projects.RetryRefused):
            projects.retry_request(self.root, self.slug)

    # ---- review galleries ----

    RID = "test-movie-review-20261216T130000Z"

    def review(self, answer=None, late=False, rid=None, render_button=False):
        rid = rid or self.RID
        path = projects._path(self.root, self.slug)
        with open(path) as f:
            proj = json.load(f)
        proj["source"] = {"file": "/videos/in/Test Movie.mkv"}
        with open(path, "w") as f:
            json.dump(proj, f)
        projects.save_marks(self.root, self.slug,
                            [{"id": "c1", "mode": "C", "start": 100.0, "end": 104.0}], None)
        frames = [{"t": t, "label": "", "group": "g", "mark_id": "c1",
                   "side": "start" if t < 102 else "end", "edge": 100.0 if t < 102 else 104.0,
                   "file": "x.jpg", "hidden": None}
                  for t in (99.0, 99.5, 100.0, 100.5, 103.5, 104.0, 104.5, 105.0)]
        self.gallery(rid, kind="review", frames=frames, render_button=render_button)
        from jobrun import steps_gallery
        url = steps_gallery.url_of(rid)
        projects.job_update(self.root, self.slug, state="ready", needs=["Gallery ready: " + url],
                            gallery={"id": rid, "url": url, "kind": "review",
                                     "made_at": "x", "applied": False})
        if answer is not None:
            self.answer(rid, **answer)
        if late:
            self.answer(rid, name="answer-late-20261216T1301.json",
                        frames=[{"t": 99.0, "choice": "skip"}])

    def apply_impl(self, calls):
        from jobrun import steps_gallery
        impl = ok_impl(calls, APPLY_IDS)
        impl["gallery_apply"] = steps_gallery.gallery_apply_impl

        def report(projdir, req):
            calls.append("report")
            projects.job_update(self.root, self.slug, state="ready", step="report")
            return {"ok": True}
        impl["report"] = report
        return impl

    def applies(self):
        return [n for n in self.in_queue() if re.search(r"-apply(-\d+)?\.json$", n)]

    def renders(self):
        return [n for n in self.in_queue() if n.endswith("-render.json")]

    def run_apply(self):
        from jobrun import steps_gallery
        calls = []
        with mock.patch.object(steps_gallery, "film_length", lambda movie: 600.0), \
                mock.patch("jobrun.approval.blockers", lambda p: []):
            res = runner.run_once(self.root, self.apply_impl(calls), **self.opts())
        return res, calls

    def test_review_answer_queues_apply_then_render_only_if_render_true(self):
        self.review()
        runner.watch(self.root)
        self.assertEqual(self.applies(), [])                    # no answer yet
        self.assertEqual(self.job()["state"], "ready")          # R3: a review never waits
        self.answer(self.RID, frames=[{"t": 99.5, "choice": "skip"}, {"t": 100.0, "choice": "skip"}])
        runner.watch(self.root)
        runner.watch(self.root)
        self.assertEqual(len(self.applies()), 1)
        with open(os.path.join(self.qd, self.applies()[0])) as f:
            body = json.load(f)
        self.assertEqual((body["kind"], body["gallery"], body["prev_state"]),
                         ("apply", self.RID, "ready"))
        res, calls = self.run_apply()
        self.assertEqual(res, "done")
        self.assertEqual(calls, APPLY_IDS[1:])
        marks = projects.load(self.root, self.slug)["marks"]
        self.assertEqual([(m["start"], m["end"]) for m in marks], [(99.25, 104.0)])
        # Ed's answers are kept: never asked again, never overruled
        self.assertEqual([(v["t"], v["choice"]) for v in
                          projects.load(self.root, self.slug)["ed_verdicts"]],
                         [(99.5, "skip"), (100.0, "skip")])
        job = self.job()
        self.assertTrue(job["gallery"]["applied"])
        self.assertEqual(job["state"], "ready")
        self.assertFalse([n for n in job["needs"] if n.startswith("Gallery ready: ")])
        names = os.listdir(os.path.join(self.show, self.RID))
        self.assertIn("answer.json", names)            # kept: a later POST becomes a late file
        self.assertTrue([n for n in names if n.startswith("answer-applied-")])
        self.assertEqual(self.renders(), [])                    # render false: no render
        runner.watch(self.root)
        self.assertEqual(self.applies(), [])                    # applied: never again

        # the Render click (a new gallery): the same chain, then the render is queued with its id
        rid2 = "test-movie-review-20261216T140000Z"
        self.review(answer={"render": True, "frames": [{"t": 104.5, "choice": "skip"},
                                                       {"t": 105.0, "choice": "keep"}]}, rid=rid2,
                    render_button=True)
        import shutil   # both applies are stamped in the same second here: same run folder name
        shutil.rmtree(os.path.join(self.root, self.slug, "runs"))
        runner.watch(self.root)
        res, _ = self.run_apply()
        self.assertEqual(res, "done")
        self.assertEqual(len(self.renders()), 1)
        with open(os.path.join(self.qd, self.renders()[0])) as f:
            body = json.load(f)
        self.assertEqual(body["gallery"], rid2)
        self.assertEqual(self.job()["state"], "render queued")

    def galleries(self):
        return [n for n in self.in_queue() if n.endswith("-gallery.json")]

    def test_not_clean_at_the_last_frame_shown_queues_one_more_edge_gallery(self):
        # Ed 12-17: the bad part went on past what he saw: ask again, render waits for it
        self.review(answer={"render": True, "frames": [{"t": 104.5, "choice": "skip"},
                                                       {"t": 105.0, "choice": "skip"}]},
                    render_button=True)
        runner.watch(self.root)
        res, _ = self.run_apply()
        self.assertEqual(res, "done")
        self.assertEqual(self.renders(), [])
        self.assertEqual(len(self.galleries()), 1)
        with open(os.path.join(self.qd, self.galleries()[0])) as f:
            body = json.load(f)
        self.assertEqual((body["scope"], body["render_button"]), ("edges", True))
        self.assertIn("Gallery: the cut goes on past the last frame you saw at 1:45.0; "
                      "one more edge gallery queued", self.job()["log"])

    def test_clean_at_the_last_frame_shown_needs_no_more_gallery(self):
        self.review(answer={"frames": [{"t": 104.5, "choice": "skip"},
                                       {"t": 105.0, "choice": "keep"}]})
        runner.watch(self.root)
        res, _ = self.run_apply()
        self.assertEqual(res, "done")
        self.assertEqual(self.galleries(), [])

    def test_forged_render_without_button_does_not_render(self):
        self.review(answer={"render": True, "frames": [{"t": 105.0, "choice": "skip"}]})
        runner.watch(self.root)
        res, _ = self.run_apply()
        self.assertEqual(res, "done")
        self.assertEqual(self.renders(), [])
        self.assertEqual(self.job()["state"], "ready")

    def test_late_post_after_apply_reported_not_applied(self):
        self.review(answer={"frames": [{"t": 99.5, "choice": "skip"}]})
        runner.watch(self.root)
        self.run_apply()
        after = projects.load(self.root, self.slug)["marks"]
        # Ed sends again from an old tab: lanshow's first-wins makes it a late file
        from lanshow import serve  # noqa: F401  (the same first-wins rule, by os.link)
        gdir = os.path.join(self.show, self.RID)
        self.assertTrue(os.path.exists(os.path.join(gdir, "answer.json")))
        self.answer(self.RID, name="answer-late-20261216T1400.json",
                    frames=[{"t": 105.0, "choice": "skip"}])
        runner.watch(self.root)
        runner.watch(self.root)
        line = "A later gallery answer was saved but not used"
        self.assertEqual(self.job()["needs"].count(line), 1)
        self.assertEqual(self.applies(), [])                   # applied: never again
        self.assertEqual(projects.load(self.root, self.slug)["marks"], after)

    def test_apply_waits_while_film_busy(self):
        self.review(answer={"frames": []})
        projects.queue_request(self.root, "notes", self.slug, {})
        runner.watch(self.root)
        self.assertEqual(self.applies(), [])
        for n in self.in_queue():
            os.unlink(os.path.join(self.qd, n))
        runner.watch(self.root)
        self.assertEqual(len(self.applies()), 1)

    def test_apply_dedupe_sees_numbered_names(self):
        self.review(answer={"frames": []})
        os.makedirs(os.path.join(self.qd, "failed"))
        with open(os.path.join(self.qd, "failed", "20260101T000000-%s-apply-2.json" % self.slug),
                  "w") as f:
            json.dump({"kind": "apply", "slug": self.slug, "gallery": self.RID}, f)
        runner.watch(self.root)
        self.assertEqual(self.applies(), [])

    def apply_step(self):
        from jobrun import steps_gallery
        projdir = os.path.join(self.root, self.slug, "runs", "apply1")
        req = {"kind": "apply", "slug": self.slug, "gallery": self.RID, "root": self.root,
               "projdir": projdir, "request_id": "apply1"}
        with mock.patch.object(steps_gallery, "film_length", lambda movie: 600.0):
            return steps_gallery.gallery_apply_impl(projdir, req)

    def test_apply_restart_uses_token_not_rev(self):
        self.review(answer={"frames": [{"t": 99.5, "choice": "skip"}]})
        # killed before the marks were written, Ed saves meanwhile: still applied
        with mock.patch.object(projects, "update_marks", mock.Mock(side_effect=SystemExit(143))):
            with self.assertRaises(SystemExit):
                self.apply_step()
        ms = projects.load(self.root, self.slug)["marks"] + [
            {"id": "x", "mode": "N", "start": 300.0, "end": 301.0, "by": "ed"}]
        projects.save_marks(self.root, self.slug, ms, None)
        out = self.apply_step()
        cut = [m for m in projects.load(self.root, self.slug)["marks"] if m["mode"] == "C"]
        self.assertEqual([(m["start"], m["end"]) for m in cut], [(99.25, 104.0)])
        self.assertNotIn("Gallery answer was applied before a restart", out["lines"])

    def test_apply_restart_after_commit_not_reapplied(self):
        self.review(answer={"frames": [{"t": 99.5, "choice": "skip"}]})
        real = projects.update_marks

        def killed(*a, **k):
            real(*a, **k)
            raise SystemExit(143)
        with mock.patch.object(projects, "update_marks", killed):
            with self.assertRaises(SystemExit):
                self.apply_step()
        after = projects.load(self.root, self.slug)["marks"]
        self.assertIn(self.RID, projects.load(self.root, self.slug)["applied_answers"])
        out = self.apply_step()
        self.assertEqual(projects.load(self.root, self.slug)["marks"], after)
        self.assertEqual(out["lines"], ["Gallery answer was applied before a restart"])

    def test_failed_apply_not_requeued(self):
        self.review(answer={"frames": []})
        runner.watch(self.root)
        calls = []
        impl = self.apply_impl(calls)
        impl["marks"] = lambda projdir, req: {"ok": False}
        from jobrun import steps_gallery
        with mock.patch.object(steps_gallery, "film_length", lambda movie: 600.0):
            self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "needs you")
        runner.watch(self.root)
        self.assertEqual(self.applies(), [])

    def test_second_answer_not_applied(self):
        self.review(answer={"frames": [{"t": 104.5, "choice": "skip"},
                                       {"t": 105.0, "choice": "skip"}]}, late=True)
        runner.watch(self.root)
        line = "A later gallery answer was saved but not used"
        self.assertEqual(self.job()["needs"].count(line), 1)
        res, _ = self.run_apply()
        self.assertEqual(res, "done")
        marks = projects.load(self.root, self.slug)["marks"]
        self.assertEqual([(m["start"], m["end"]) for m in marks], [(100.0, 105.25)])  # 1st only
        projects.remove_needs(self.root, self.slug, [line])
        runner.watch(self.root)
        self.assertNotIn(line, self.job()["needs"])             # once per file
        self.assertTrue(os.path.exists(os.path.join(self.show, self.RID,
                                                    "answer-late-20261216T1301.json")))


    # ---- superseded review galleries ----

    RID2 = "test-movie-review-20261216T150000Z"
    OLD_LINE = ("An answer was sent on an older gallery and was not used: "
                "open the newest gallery link and send again")

    def supersede(self, render=False, render_button=False):
        """Gallery RID, then a newer review gallery RID2; Ed answers on the old one."""
        self.review(render_button=render_button)
        before = projects.load(self.root, self.slug)["marks"]
        self.review(rid=self.RID2)
        self.assertEqual(self.job()["gallery"]["id"], self.RID2)
        self.assertIn(self.RID, self.job()["superseded_galleries"])
        self.answer(self.RID, render=render, frames=[{"t": 99.5, "choice": "skip"}])
        return before

    def test_superseded_answer_gets_needs_line(self):
        before = self.supersede()
        runner.watch(self.root)
        self.assertEqual(self.job()["needs"].count(self.OLD_LINE), 1)
        self.assertEqual(self.applies(), [])                      # never applied
        self.assertEqual(projects.load(self.root, self.slug)["marks"], before)
        self.assertFalse(self.job()["gallery"]["applied"])        # the new gallery still open
        # an applied gallery is not superseded; the list keeps the last 20
        for n in range(25):
            projects.job_update(self.root, self.slug, gallery={
                "id": "test-movie-review-x%02d" % n, "url": "u", "kind": "review",
                "made_at": "x", "applied": n % 2 == 1})
        sup = self.job()["superseded_galleries"]
        self.assertLessEqual(len(sup), 20)
        self.assertFalse([g for g in sup if g.endswith(("x01", "x03"))])
        self.assertIn("test-movie-review-x22", sup)

    def test_superseded_render_not_rendered(self):
        self.supersede(render=True, render_button=True)
        runner.watch(self.root)
        self.assertEqual(self.job()["needs"].count(
            self.OLD_LINE + " (your Render tap was not used)"), 1)
        self.assertNotIn(self.OLD_LINE, self.job()["needs"])
        self.assertEqual((self.applies(), self.renders()), ([], []))
        # an apply request for the old gallery (queued before the new one came) applies nothing
        before = projects.load(self.root, self.slug)["marks"]
        projects.queue_request(self.root, "apply", self.slug,
                               {"gallery": self.RID, "prev_state": "ready"})
        res, _ = self.run_apply()
        self.assertEqual(res, "done")
        self.assertEqual(self.renders(), [])
        self.assertEqual(projects.load(self.root, self.slug)["marks"], before)
        self.assertNotEqual(self.job()["state"], "render queued")

    def test_superseded_scene_answer_gets_needs_line(self):
        # the scene page: Ed sent one scene of the old gallery (no answer.json yet)
        self.review()
        self.review(rid=self.RID2)
        self.answer(self.RID, name="answer-scene-1.json", scene=1, render=True,
                    frames=[{"t": 99.5, "choice": "skip"}])
        runner.watch(self.root)
        self.assertEqual(self.job()["needs"].count(
            self.OLD_LINE + " (your Render tap was not used)"), 1)
        self.assertEqual(self.applies(), [])

    def test_superseded_line_once(self):
        self.supersede()
        runner.watch(self.root)
        runner.watch(self.root)
        self.assertEqual(self.job()["needs"].count(self.OLD_LINE), 1)
        projects.remove_needs(self.root, self.slug, [self.OLD_LINE])
        runner.watch(self.root)
        self.assertNotIn(self.OLD_LINE, self.job()["needs"])      # reported once per gallery
        self.assertTrue(os.path.exists(os.path.join(self.show, self.RID, runner.SUPERSEDED_SEEN)))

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


YT_START_IDS = ["yt_words", "yt_transcript", "yt_trim", "yt_cleanup"]
YT_CONTINUE_IDS = ["yt_codes", "yt_media", "yt_first_pass", "yt_preview", "yt_pick_galleries"]
YT_RENDER_IDS = ["yt_render", "yt_check"]


class YouTubeJobsTest(Base):
    def setUp(self):
        super().setUp()
        from youtube import edit
        self.edit = edit
        self.slug = edit.new_project(self.root, "My Video", "my.mp4", {})

    def set_options(self, **opts):
        ed = self.edit.load(self.root, self.slug)
        ed["options"].update(opts)
        self.edit.save(self.root, self.slug, ed, ed["rev"])

    def impl(self, calls):
        return ok_impl(calls, YT_START_IDS + YT_CONTINUE_IDS + YT_RENDER_IDS)

    def queued(self):
        try:
            return sorted(n.split("-")[-1][:-len(".json")] for n in os.listdir(self.qd)
                          if n.endswith(".json"))
        except OSError:
            return []

    def test_start_steps_in_order(self):
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.YT_START_STEPS],
                         [("yt_words", "script", True), ("yt_transcript", "script", False),
                          ("yt_trim", "batch", False), ("yt_cleanup", "script", True)])
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.YT_CONTINUE_STEPS],
                         [("yt_codes", "batch", False), ("yt_media", "batch", False),
                          ("yt_first_pass", "script", False), ("yt_preview", "script", True),
                          ("yt_pick_galleries", "script", True)])
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.YT_RENDER_STEPS],
                         [("yt_render", "script", True), ("yt_check", "script", True)])
        for kind, steps in (("yt_start", cl.YT_START_STEPS), ("yt_continue", cl.YT_CONTINUE_STEPS),
                            ("yt_render", cl.YT_RENDER_STEPS)):
            self.assertIs(runner.STEPS[kind], steps)
        calls = []
        self.queue("yt_start")
        self.assertEqual(runner.run_once(self.root, self.impl(calls), **self.opts()), "done")
        self.assertEqual(calls, YT_START_IDS)

    def test_watch_lists_stable_drop_file(self):
        with open(os.path.join(self.yt_in, "New Talk.mp4"), "wb") as f:
            f.write(b"x")
        with mock.patch.object(runner, "YT_CLOCK", lambda: 1000.0):
            runner.watch(self.root)
        self.assertFalse(os.path.isdir(os.path.join(self.root, "new-talk")))
        with mock.patch.object(runner, "YT_CLOCK", lambda: 1061.0):
            runner.watch(self.root)
        P = projects.load(self.root, "new-talk")
        self.assertEqual((P["kind"], P["job"]["state"]), ("youtube", "new"))
        self.assertEqual(self.queued(), [])          # listed on the pre-run page; no job starts by itself
        self.assertTrue(os.path.isfile(os.path.join(self.root, "yt_drop_state.json")))

    def test_drop_scanned_while_a_job_runs(self):
        import threading
        mark = os.path.join(self.yt_in, "During Render.mp4")
        clock = [1000.0]
        seen = []

        def long_step(projdir, req):      # a heavy job: the drop is listed while it runs
            with open(mark, "wb") as f:
                f.write(b"x")
            for _ in range(400):
                clock[0] += 1.0
                if os.path.isdir(os.path.join(self.root, "during-render")):
                    seen.append(self.job()["state"])
                    break
                time.sleep(0.01)
            return {"ok": True}
        impl = self.impl([])
        impl["yt_words"] = long_step
        self.queue("yt_start")
        stop = threading.Event()
        with mock.patch.object(runner, "YT_CLOCK", lambda: clock[0]):
            t = runner.start_drop_watch(self.root, interval=0.01, stop=stop)
            try:
                self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
            finally:
                stop.set()
                t.join(5)
        self.assertEqual(seen, ["running"])
        self.assertFalse(t.is_alive())

    def test_drop_watch_survives_errors(self):
        import threading
        from youtube import watch_in
        stop = threading.Event()
        calls = []

        def boom(*a):
            calls.append(1)
            if len(calls) >= 3:
                stop.set()
            raise OSError("boom")
        with mock.patch.object(watch_in, "scan", boom):
            t = runner.start_drop_watch(self.root, interval=0.001, stop=stop)
            t.join(5)
        self.assertGreaterEqual(len(calls), 3)
        self.assertTrue(t.daemon)

    def test_watch_survives_drop_scan_error(self):
        from youtube import watch_in
        with mock.patch.object(watch_in, "scan", side_effect=OSError("boom")), \
                mock.patch.object(runner, "check_waiting") as cw:
            runner.watch(self.root)
        cw.assert_called_once()

    def test_start_ends_waiting_with_copy_line(self):
        self.queue("yt_start")
        runner.run_once(self.root, self.impl([]), **self.opts())
        job = self.job()
        self.assertEqual(job["state"], "waiting")
        self.assertEqual(job["needs"], ["\u23f8 Waiting for you in Claude \u2014 paste: YouTube project: %s"
                                        % self.slug])
        self.assertEqual(self.queued(), [])          # nothing more runs by itself

    def test_continue_runs_rest(self):
        self.queue("yt_start")
        runner.run_once(self.root, self.impl([]), **self.opts())
        calls = []
        self.queue("yt_continue")
        self.assertEqual(runner.run_once(self.root, self.impl(calls), **self.opts()), "done")
        self.assertEqual(calls, YT_CONTINUE_IDS)
        job = self.job()
        self.assertEqual(job["state"], "ready")
        self.assertFalse(any("Waiting for you in Claude" in n for n in job["needs"]))
        self.assertEqual(self.queued(), [])          # no render without Ed's say-so

    def test_lucky_runs_through_to_render(self):
        self.set_options(lucky=True)
        calls = []
        self.queue("yt_start")
        self.assertEqual(runner.run_once(self.root, self.impl(calls), **self.opts()), "done")
        self.assertEqual(self.queued(), ["yt_continue"])
        self.assertNotEqual(self.job()["state"], "waiting")

        def preview(projdir, req):
            calls.append("yt_preview")
            projects.add_needs(self.root, self.slug, ["Lucky: left out picture at 0:05: Which?"])
            return {"ok": True}
        impl = self.impl(calls)
        impl["yt_preview"] = preview
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(self.queued(), ["yt_render"])
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(calls, YT_START_IDS + YT_CONTINUE_IDS + YT_RENDER_IDS)
        self.assertIn("Lucky: left out picture at 0:05: Which?", self.job()["needs"])  # render keeps notes
        self.assertEqual(self.queued(), [])

    def test_load_impls_registers_youtube_steps(self):
        saved = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved)))
        runner._load_impls()
        for sid in YT_START_IDS + YT_CONTINUE_IDS + YT_RENDER_IDS:
            self.assertIn(sid, runner.IMPLS)

    def test_youtube_import_failure_keeps_movie_jobs(self):
        saved = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved)))
        runner.IMPLS.clear()
        said = []
        with mock.patch.dict(sys.modules, {"youtube.steps": None}), \
                mock.patch.object(runner, "_say", said.append):
            runner._load_impls()          # must not raise
        self.assertIn("words", runner.IMPLS)
        self.assertIn("render", runner.IMPLS)
        self.assertNotIn("yt_words", runner.IMPLS)
        self.assertTrue(any("YouTube steps not loaded" in s for s in said))
        # a YouTube job then stops with the usual message; the runner goes on
        self.queue("yt_start")
        self.assertEqual(runner.run_once(self.root, None, **self.opts()), "needs you")
        self.assertIn("yt_words: no implementation for yt_words", self.job()["needs"])

    def pick_gallery(self, answered=True):
        """An ask item with a built pick gallery (Task 8d); answered: Ed's answer.json is there."""
        gid = "%s-pick-20261218T120000Z" % self.slug
        ed = self.edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "picture", "start_word": 0, "end_word": 0, "params": {},
                        "status": "ask", "question": "Where?", "by": "script", "source": "code",
                        "pick": {"type": "frame", "t0": 1.0, "t1": 2.0, "gallery": gid}}]
        self.edit.save(self.root, self.slug, ed, ed["rev"])
        d = os.path.join(self.show, gid)
        os.makedirs(d)
        with open(os.path.join(d, "gallery.json"), "w") as f:
            json.dump({"id": gid, "kind": "pick", "slug": self.slug, "item": "i1", "cards": []}, f)
        if answered:
            with open(os.path.join(d, "answer.json"), "w") as f:
                json.dump({"pick": "c1"}, f)
        return gid

    def test_apply_steps(self):
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.YT_APPLY_STEPS],
                         [("yt_apply_picks", "script", False), ("yt_preview", "script", True),
                          ("yt_pick_galleries", "script", True)])
        self.assertIs(runner.STEPS["yt_apply"], cl.YT_APPLY_STEPS)

    def test_answered_pick_gallery_queues_one_apply(self):
        self.pick_gallery(answered=False)
        runner.watch(self.root)
        self.assertEqual(self.queued(), [])            # nothing answered yet
        gid = "%s-pick-20261218T120000Z" % self.slug
        with open(os.path.join(self.show, gid, "answer.json"), "w") as f:
            json.dump({"pick": "c1"}, f)
        runner.watch(self.root)
        runner.watch(self.root)
        self.assertEqual(self.queued(), ["yt_apply"])  # one request, however often the check runs
        names = [n for n in os.listdir(self.qd) if n.endswith(".json")]
        with open(os.path.join(self.qd, names[0])) as f:
            self.assertEqual(json.load(f)["galleries"], [gid])
        projects.add_needs(self.root, self.slug, ["Pick: other \u2192 url"])
        calls = []
        impl = ok_impl(calls, ["yt_apply_picks", "yt_preview", "yt_pick_galleries"])
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual(calls, ["yt_apply_picks", "yt_preview", "yt_pick_galleries"])
        job = self.job()
        self.assertEqual(job["state"], "ready")
        self.assertIn("Pick: other \u2192 url", job["needs"])   # an apply job keeps the open needs
        self.assertEqual(self.queued(), [])            # no render without Ed's say-so

    def test_pick_apply_waits_while_the_project_is_busy(self):
        self.pick_gallery()
        self.queue("yt_render")
        runner.watch(self.root)
        self.assertEqual(self.queued(), ["yt_render"])

    def test_failed_apply_not_queued_again(self):
        gid = self.pick_gallery()
        os.makedirs(os.path.join(self.qd, "failed"))
        with open(os.path.join(self.qd, "failed", "20261218T120001Z-%s-yt_apply.json" % self.slug), "w") as f:
            json.dump({"kind": "yt_apply", "slug": self.slug, "galleries": [gid]}, f)
        runner.watch(self.root)
        self.assertEqual(self.queued(), [])

    def test_orphan_pick_answer_one_needs_line(self):
        gid = self.pick_gallery()
        ed = self.edit.load(self.root, self.slug)
        ed["items"] = []                                 # the item was made anew without it
        self.edit.save(self.root, self.slug, ed, ed["rev"])
        projects.job_update(self.root, self.slug, state="ready")
        with open(os.path.join(self.show, gid, "gallery.json"), "w") as f:
            json.dump({"id": gid, "kind": "pick", "slug": self.slug, "item": "i1", "question": "Where?",
                       "cards": []}, f)
        runner.watch(self.root)
        runner.watch(self.root)
        line = "Pick answer not used (the question was asked again): Where?"
        self.assertEqual(self.job()["needs"].count(line), 1)
        self.assertEqual(self.queued(), [])

    def test_orphan_check_waits_while_busy(self):
        gid = self.pick_gallery()
        ed = self.edit.load(self.root, self.slug)
        ed["items"] = []
        self.edit.save(self.root, self.slug, ed, ed["rev"])
        self.queue("yt_continue")                        # its pick step may still link the gallery
        runner.watch(self.root)
        self.assertFalse(any(n.startswith("Pick answer not used") for n in self.job()["needs"]))
        self.assertFalse(os.path.exists(os.path.join(self.show, gid, ".orphan-seen")))

    def test_failed_after_job_needs_you(self):
        self.queue("yt_start")
        from youtube import steps as yt_steps
        with mock.patch.object(yt_steps, "after_job", side_effect=OSError("disk full")):
            self.assertEqual(runner.run_once(self.root, self.impl([]), **self.opts()), "done")
        job = self.job()
        self.assertEqual(job["state"], "needs you")
        self.assertIn("Next step not started: OSError: disk full", job["needs"])

    # ---- yt_notes (Process notes) ----
    WAIT = "\u23f8 Waiting for you in Claude \u2014 paste: YouTube project: %s"

    def notes_ready(self, state, needs=()):
        """A project in `state` with one open note Claude has not read."""
        ed = self.edit.load(self.root, self.slug)
        ed["notes"] = [{"id": "n1", "t": 1.0, "status": "open", "thread": [{"by": "ed", "text": "Cut this"}]}]
        self.edit.save(self.root, self.slug, ed, ed["rev"])
        projects.job_update(self.root, self.slug, state=state, needs=list(needs))

    def queue_notes(self):
        from youtube import ytjobs
        return ytjobs.queue_notes(self.root, self.slug)

    def answer_notes(self, status="done"):
        def step(projdir, req):
            ed = self.edit.load(self.root, self.slug)
            for n in ed["notes"]:
                n.update(status=status, seen=len(n["thread"]), processed_at="2999-01-01T00:00:00+00:00")
            self.edit.save(self.root, self.slug, ed, ed["rev"])
            return {"ok": True}
        return {"yt_notes": step}

    def boom(self, projdir, req):
        raise cl.Invalid(["Claude did not answer"])

    def body(self, name, sub=""):
        with open(os.path.join(self.qd, sub, name)) as f:
            return json.load(f)

    def test_notes_steps(self):
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.YT_NOTES_STEPS], [("yt_notes", "batch", False)])
        self.assertIs(runner.STEPS["yt_notes"], cl.YT_NOTES_STEPS)
        saved = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved)))
        runner._load_impls()
        from youtube import notes_pass
        self.assertIs(runner.IMPLS["yt_notes"], notes_pass.run)

    def test_notes_job_returns_to_waiting_and_keeps_wait_line(self):
        wait = self.WAIT % self.slug
        self.notes_ready("waiting", [wait, "Something else"])
        name = self.queue_notes()
        self.assertEqual(self.body(name)["prev_state"], "waiting")
        self.assertEqual(self.job()["state"], "queued")
        self.assertEqual(self.job()["needs"], [wait, "Something else"])
        seen = []
        impl = self.answer_notes()
        step = impl["yt_notes"]
        impl["yt_notes"] = lambda p, r: (seen.append(self.job()), step(p, r))[1]
        self.assertEqual(runner.run_once(self.root, impl, **self.opts()), "done")
        self.assertEqual((seen[0]["state"], seen[0]["needs"]), ("running", [wait, "Something else"]))
        job = self.job()
        self.assertEqual((job["state"], job["needs"]), ("waiting", [wait, "Something else"]))
        self.assertEqual(job["log"][-1], "notes: 1 done, 0 need you")
        self.assertEqual(self.queued(), [])

    def test_notes_job_returns_to_rendered(self):
        self.notes_ready("rendered")
        self.queue_notes()
        self.assertEqual(runner.run_once(self.root, self.answer_notes("open"), **self.opts()), "done")
        job = self.job()
        self.assertEqual((job["state"], job["log"][-1]), ("rendered", "notes: 0 done, 1 need you"))

    def test_lucky_project_notes_job_queues_no_render(self):
        self.set_options(lucky=True)
        self.notes_ready("ready")
        self.queue_notes()
        self.assertEqual(runner.run_once(self.root, self.answer_notes(), **self.opts()), "done")
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.job()["state"], "ready")

    def test_failed_notes_pass_keeps_needs_and_retry_keeps_prev_state(self):
        wait = self.WAIT % self.slug
        self.notes_ready("waiting", [wait])
        name = self.queue_notes()
        self.assertEqual(runner.run_once(self.root, {"yt_notes": self.boom}, **self.opts()), "needs you")
        job = self.job()
        self.assertEqual((job["state"], job["request"]), ("needs you", name))
        self.assertEqual(job["needs"], [wait, "yt_notes: Claude did not answer"])
        from youtube import ytjobs
        self.assertEqual(ytjobs.retry(self.root, self.slug), name)
        self.assertEqual(self.body(name)["prev_state"], "waiting")
        self.assertEqual(runner.run_once(self.root, self.answer_notes(), **self.opts()), "done")
        self.assertEqual((self.job()["state"], self.job()["needs"]), ("waiting", [wait]))   # the old failure is gone

    def test_second_notes_pass_after_a_failed_one_keeps_the_real_state(self):
        wait = self.WAIT % self.slug
        self.notes_ready("waiting", [wait])
        for _ in range(2):                    # failed twice: still the state from before the first
            name = self.queue_notes()
            self.assertEqual(self.body(name)["prev_state"], "waiting")
            self.assertEqual(runner.run_once(self.root, {"yt_notes": self.boom}, **self.opts()), "needs you")
        self.assertEqual(self.job()["needs"], [wait, "yt_notes: Claude did not answer"])
        self.queue_notes()
        self.assertEqual(runner.run_once(self.root, self.answer_notes(), **self.opts()), "done")
        self.assertEqual((self.job()["state"], self.job()["needs"]), ("waiting", [wait]))

    def test_failed_notes_line_goes_when_the_next_youtube_job_starts(self):
        from youtube import ytjobs
        self.notes_ready("ready", ["Pick: other"])
        self.queue_notes()
        runner.run_once(self.root, {"yt_notes": self.boom}, **self.opts())
        ytjobs.queue_render(self.root, self.slug)
        self.assertEqual(runner.run_once(self.root, self.impl([]), **self.opts()), "done")
        self.assertEqual(self.job()["needs"], ["Pick: other"])

    def test_notes_runner_errors_keep_the_wait_line(self):
        wait = self.WAIT % self.slug
        self.notes_ready("waiting", [wait])
        self.queue_notes()
        with mock.patch.object(runner, "run_job", side_effect=RuntimeError("bug")):
            self.assertEqual(runner.run_once(self.root, {}, **self.opts()), "failed")
        self.assertEqual(self.job()["needs"], [wait, "yt_notes: runner error: RuntimeError: bug"])
        projects.job_update(self.root, self.slug, state="waiting", needs=[wait])
        name = self.queue_notes()
        with mock.patch.object(runner, "_write_json", side_effect=OSError("full")):
            self.assertEqual(runner.run_once(self.root, {}, **self.opts()), "failed")
        job = self.job()
        self.assertEqual((job["state"], job["request"]), ("needs you", name))
        self.assertEqual(job["needs"], [wait, "yt_notes: cannot set up run folder: full"])
        from youtube import ytjobs
        self.assertEqual(ytjobs.effective_state(self.root, self.slug, job), "waiting")

    def test_notes_job_survives_a_runner_restart(self):
        wait = self.WAIT % self.slug
        self.notes_ready("waiting", [wait])
        name = self.queue_notes()

        def killed(projdir, req):
            raise SystemExit(143)
        with self.assertRaises(SystemExit):
            runner.run_once(self.root, {"yt_notes": killed}, **self.opts())
        self.assertEqual((self.job()["state"], self.queued()), ("running", ["yt_notes"]))
        # killed again, now after the state went back but before the request left queue/
        with mock.patch.object(runner, "_move", side_effect=SystemExit(143)), self.assertRaises(SystemExit):
            runner.run_once(self.root, self.answer_notes(), **self.opts())
        self.assertEqual(self.job()["state"], "waiting")
        calls = []
        self.assertEqual(runner.run_once(self.root, ok_impl(calls, ["yt_notes"]), **self.opts()), "done")
        self.assertEqual(calls, [])           # the recorded step is not run again
        self.assertEqual((self.job()["state"], self.job()["needs"]), ("waiting", [wait]))
        self.assertTrue(os.path.isfile(os.path.join(self.qd, "done", name)))

    def test_notes_state_not_put_back_blocks_nothing(self):
        wait = self.WAIT % self.slug
        self.notes_ready("waiting", [wait])
        self.queue_notes()
        from youtube import steps as yt_steps, ytjobs
        with mock.patch.object(yt_steps, "after_job", side_effect=OSError("disk full")):
            runner.run_once(self.root, self.answer_notes(), **self.opts())
        job = self.job()
        self.assertEqual((job["state"], job["needs"][0]), ("needs you", wait))
        self.assertEqual(ytjobs.effective_state(self.root, self.slug, job), "waiting")


if __name__ == "__main__":
    unittest.main()
