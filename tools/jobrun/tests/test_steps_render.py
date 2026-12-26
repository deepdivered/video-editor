"""Render job (Plan 3, Task 6): approved snapshot -> final file -> checks -> one fix re-render.

No ffmpeg, docker or real /videos path: the container layer (probe, render_final.py,
ffprobe of the output, Whisper, loudness, frames, rescans) is stubbed; Claude is the stub CLI."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "marker"))

from jobrun import approval  # noqa: E402
from jobrun import checklist as cl  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_draft as sd  # noqa: E402
from jobrun import voice  # noqa: E402
from jobrun import steps_render as R  # noqa: E402
import projects  # noqa: E402
import render_final  # noqa: E402

REAL_FILE_INFO = R.file_info

STEP = {s.id: s for s in cl.RENDER_STEPS}
MOVIE = "Film (2001).mkv"
TITLE = "Film (2001)"
STUB = os.path.join(HERE, "stub_claude.py")
DUR = 600.0
SRC = {"dur": DUR, "w": 1920, "h": 1080, "fps": "25/1", "sar": "1:1", "start": 0.0,
       "vstart": 0.0, "matrix": "bt709"}
JOIN_OK = [{"answer_all": True, "answer": {"ok": True, "issue": "none", "conf": 0.9,
                                           "nudity": "yes"}}]   # nudity: the hits answers


def hits_plan(word):
    """Claude plan: the joins call is clean, the next call (the picture hits) answers `word`."""
    return [JOIN_OK[0], {"answer_all": True, "answer": {"nudity": word}}]


def C(i, a, b, **kw):
    return dict({"id": i, "mode": "C", "start": a, "end": b, "by": "ed"}, **kw)


def M(i, a, b, **kw):
    return dict({"id": i, "mode": "M", "start": a, "end": b, "by": "claude",
                 "reason": "Swear word: detector hit", "conf": 0.9}, **kw)


class Base(unittest.TestCase):
    snapshot = [C("c1", 10.0, 20.0), M("m1", 30.0, 31.0)]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.videos = os.path.join(self._tmp.name, "videos")
        self.root = os.path.join(self.work, "projects")
        self.slug = "film-2001"
        os.makedirs(os.path.join(self.root, self.slug))
        self.projdir = os.path.join(self.root, self.slug, "runs", "req1")
        os.makedirs(self.projdir)
        self.out_dir = os.path.join(self.videos, "out")
        os.makedirs(self.out_dir)
        for target, value in ((os.environ, {"JOB_WORK": self.work, "JOB_VIDEOS": self.videos}),):
            p = mock.patch.dict(target, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(voice, "make_bed", lambda *a: {"bed": None, "ranges": [], "note": None})
        p.start()             # never the real splitter; test_voice.py covers it
        self.addCleanup(p.stop)
        p = mock.patch.object(sd, "VIDEOS_HOST", self.videos)  # never the real /videos
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved)))
        runner._load_impls()
        # the live project: Ed moved on after approving (rev 7, another cut)
        self.live_marks = [C("c1", 10.0, 20.0), C("c9", 100.0, 200.0), M("m1", 30.0, 31.0)]
        self.write_project(marks=self.live_marks, rev=7)
        self.req = {"kind": "render", "slug": self.slug, "approved_rev": 5,
                    "marks": [dict(m) for m in self.snapshot], "words": [], "title": TITLE,
                    "movie": MOVIE, "made_at": "2026-12-16T10:00:00Z",
                    "root": self.root, "projdir": self.projdir, "request_id": "req1"}
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({k: v for k, v in self.req.items()
                       if k not in ("root", "projdir", "request_id")}, f)
        # container layer
        self.plans, self.calls = [], []
        self.info = None          # file_info override for the output
        self.infos = {}           # file_info by path
        self.dbs = {}             # (round(a,2), round(b,2)) -> dB; default silent
        self.words = []
        self.rescan, self.vit = [], []
        self.render_rc = 0
        self.render_fail_from = None   # render call number (1-based) from which it fails
        stubs = (("run_render", self.fake_render), ("file_info", self.fake_info),
                 ("loudness", self.fake_loudness), ("heard_words", self.fake_words),
                 ("grab_frames", self.fake_frames), ("rescan_hits", self.fake_rescan),
                 ("vit_scores", self.fake_vit))
        for name, fn in stubs:
            p = mock.patch.object(R, name, fn)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(sd, "probe", lambda path: dict(SRC))
        p.start()
        self.addCleanup(p.stop)
        self.claude_plan = os.path.join(self._tmp.name, "claude-plan.json")
        self.claude_calls = os.path.join(self._tmp.name, "claude-calls.json")
        self.claude(JOIN_OK)
        p = mock.patch.dict(os.environ, {"CLAUDE_BIN": STUB, "STUB_PLAN": self.claude_plan,
                                         "STUB_CALLS": self.claude_calls})
        p.start()
        self.addCleanup(p.stop)

    # ---- helpers ----

    def write_project(self, **fields):
        proj = {"title": TITLE, "slug": self.slug, "rev": 4, "marks": [],
                "source": {"file": "/videos/in/movies/" + MOVIE}, "filters": projects.defaults(),
                "guide_items": [], "drafts": [], "music_tools": False,
                "job": {"state": "queued", "step": "", "log": [], "needs": []}}
        proj.update(fields)
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump(proj, f)

    def project(self):
        return projects.load(self.root, self.slug)

    def claude(self, plan):
        with open(self.claude_plan, "w") as f:
            json.dump(plan, f)

    def claude_count(self):
        if not os.path.exists(self.claude_calls):
            return 0
        with open(self.claude_calls) as f:
            return len(json.load(f))

    def host(self, cpath):
        if cpath.startswith("/work/"):
            return os.path.join(self.work, cpath[len("/work/"):])
        return sd.host_path(cpath)

    def fake_render(self, projdir, plan_file):
        """render_final.py: publish a new Clean N under the plan's out_dir, write the result."""
        with open(plan_file) as f:
            plan = json.load(f)
        self.plans.append(plan)
        if self.render_rc or (self.render_fail_from is not None
                              and len(self.plans) >= self.render_fail_from):
            return self.render_rc or 1, "ffmpeg failed"
        out = self.host(plan["out_dir"])
        n = render_final.next_render_number(os.listdir(out), plan["title"])
        name = render_final.render_name(plan["title"], n)
        with open(os.path.join(out, name), "wb") as f:
            f.write(b"x")
        length = DUR - sum(b - a for a, b in plan["cuts"])
        with open(self.host(plan["result"]), "w") as f:
            json.dump({"name": name, "n": n, "path": plan["out_dir"] + "/" + name,
                       "hash": plan["hash"], "length": length}, f)
        return 0, "render ok"

    def expected(self):
        plan = self.plans[-1]
        return DUR - sum(b - a for a, b in plan["cuts"])

    def fake_info(self, path):
        self.calls.append(("info", path))
        if path in self.infos:
            return dict(self.infos[path])
        if path.startswith("/videos/in/movies/"):   # the source movie: picture and sound end together
            return {"video": "h264", "audio": "ac3", "vstart": 0.0, "astart": 0.0,
                    "vdur": DUR, "adur": DUR, "dur": DUR}
        if self.info:
            return dict({"vstart": 0.0, "astart": 0.0}, **self.info)
        L = self.expected()
        return {"video": "h264", "audio": "aac", "vstart": 0.0, "astart": 0.0,
                "vdur": L, "adur": L, "dur": L}

    def fake_loudness(self, projdir, path, ranges):
        self.calls.append(("rms", path, [list(r) for r in ranges]))
        return [self.dbs.get((round(a, 2), round(b, 2))) for a, b in ranges], False

    def fake_words(self, projdir, path, windows, name):
        self.calls.append(("whisper", path, [list(w) for w in windows], name))
        return list(self.words)

    def fake_frames(self, movie, times, folder, prefix, width):
        self.calls.append(("frames", movie, prefix, list(times), width))
        os.makedirs(folder, exist_ok=True)
        out = []
        for t in times:
            p = os.path.join(folder, "%s-%09.3f.jpg" % (prefix, t))
            open(p, "wb").close()
            out.append({"t": t, "file": p})
        return out

    def fake_rescan(self, projdir, path, ranges, step):
        self.calls.append(("rescan", path, ranges, step))
        return list(self.rescan)

    def fake_vit(self, projdir, path, ranges=None):
        self.calls.append(("vit", path, ranges))
        return list(self.vit)

    def run_job(self):
        with mock.patch.object(runner, "_say"):
            return runner.run_job(dict(self.req), cl.RENDER_STEPS, runner.IMPLS,
                                  busy=lambda: None, ram_ok=lambda: True,
                                  sleep=lambda s: None)

    def step(self, sid):
        """Run one step's impl and record it (as the runner does)."""
        data = runner.IMPLS[sid](self.projdir, dict(self.req))
        cl.record(self.projdir, STEP[sid], data)
        return data

    def steps_to(self, last):
        for s in cl.RENDER_STEPS:
            data = self.step(s.id)
            if s.id == last:
                return data

    def clean_files(self):
        return sorted(n for n in os.listdir(self.out_dir) if " - Clean" in n)


# ---- the brief's tests ----

class BriefTests(Base):
    def test_render_steps_order(self):
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.RENDER_STEPS], [
            ("render_check", "script", False), ("render", "script", True),
            ("check_file", "script", True), ("check_mutes", "script", True),
            ("check_joins", "batch", True), ("check_picture", "batch", True),
            ("render_report", "script", False)])
        self.assertIs(runner.STEPS["render"], cl.RENDER_STEPS)

    def test_render_check_stops_on_blockers(self):
        self.req["marks"] = [C("c1", 10.0, 20.0),
                             dict(M("s1", 70.0, 71.0), mode="S", by="ed", status="open"),
                             {"id": "b1", "mode": "B", "start": 90.0, "end": 95.0, "pts": []}]
        self.assertEqual(self.run_job(), "needs you")
        job = self.project()["job"]
        self.assertEqual(job["state"], "needs you")
        self.assertEqual(job["step"], "render_check")
        self.assertIn("Open note at 1:10", job["needs"][0])
        self.assertIn("Blur has no shape at 1:30", job["needs"][0])
        self.assertEqual(self.plans, [])                 # the render never started
        self.assertEqual(self.clean_files(), [])

    def test_render_uses_snapshot_not_live_marks(self):
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(len(self.plans), 1)
        self.assertEqual(self.plans[0]["cuts"], [[10.0, 20.0]])   # not the live 100-200 cut
        self.assertEqual(self.plans[0]["rev"], 5)
        job = self.project()["job"]
        self.assertEqual(job["state"], "rendered")
        self.assertEqual(job["needs"][-1], "Marks changed after you approved (rev 5 → 7); "
                                           "this file is the approved version")
        self.assertEqual(self.project()["marks"], self.live_marks)

    def test_render_resume_no_second_number(self):
        self.step("render_check")
        first = self.step("render")
        # killed after render_final published but before the step was recorded
        os.unlink(cl.out_path(self.projdir, STEP["render"]))
        again = self.step("render")
        self.assertEqual(again["name"], first["name"])
        self.assertEqual(len(self.plans), 1)              # render_final not run again
        self.assertEqual(self.clean_files(), ["Film (2001) - Clean.mp4"])

    def test_check_file_sync_gap_fails(self):
        self.steps_to("render")
        L = self.expected()
        self.info = {"video": "h264", "audio": "aac", "vdur": L, "adur": L + 0.3, "dur": L + 0.3}
        data = self.step("check_file")
        self.assertEqual(data["failed"], ["sound out of sync by 0.30 s"])
        self.assertEqual(data["fixes"], [])               # reported only, never auto-fixed

    def test_check_mutes_skips_mutes_in_cuts_and_maps_times(self):
        self.req["marks"] = [C("c1", 10.0, 20.0), M("m0", 12.0, 13.0), M("m1", 30.0, 31.0),
                             M("m2", 19.0, 22.0)]
        self.steps_to("check_file")
        self.dbs = {(20.0, 21.0): -20.0}                  # m1 at film 30 s = file 20 s, loud
        data = self.step("check_mutes")
        rms = [c for c in self.calls if c[0] == "rms"][-1]
        self.assertEqual(rms[2], [[20.0, 21.0], [10.0, 12.0]])   # m1, m2 (cut part dropped)
        self.assertEqual(data["skipped"], ["m0"])
        self.assertEqual([r["id"] for r in data["results"]], ["m1", "m2"])
        self.assertEqual(data["failed"], ["Mute at 0:30 (file 0:20): still heard"])
        self.assertEqual(data["fixes"], [{"kind": "widen", "id": "m1", "film": 30.0}])
        self.assertEqual(self.project()["marks"], self.live_marks)   # nothing written live

    def test_check_joins_requires_every_join(self):
        self.req["marks"] = [C("c1", 10.0, 20.0), C("c2", 40.0, 50.0)]
        self.steps_to("check_mutes")
        self.claude([{"answer_all": True, "drop": ["j2"],
                      "answer": {"ok": True, "issue": "none", "conf": 0.9}}])
        with self.assertRaises(cl.Invalid) as e:
            self.step("check_joins")
        self.assertIn("missing ids j2", str(e.exception))
        self.claude(JOIN_OK)
        data = self.step("check_joins")
        self.assertEqual([a["id"] for a in data["answers"]], ["j1", "j2"])
        self.assertEqual([(j["src"], j["out"]) for j in data["joins"]],
                         [(20.0, 10.0), (50.0, 30.0)])
        bad = dict(data, answers=data["answers"][:1])
        self.assertTrue(cl.VALIDATORS["check_joins"](bad, self.projdir))

    def test_join_frames_deleted(self):
        self.steps_to("check_mutes")
        data = self.step("check_joins")
        frames = [c for c in self.calls if c[0] == "frames"]
        self.assertEqual(frames[0][3][:3], [9.75, 10.0, 10.25])   # one frame before the join
        self.assertEqual(frames[0][3][-1], 15.0)
        self.assertEqual(frames[0][4], 960)
        self.assertTrue(data["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "scratch", "joins")))
        # also when the Claude answer is bad (the good answer is not there to reuse)
        os.unlink(os.path.join(self.projdir, "scratch", "check_joins-b01.json"))
        self.claude([{"write": "not json"}])
        with self.assertRaises(cl.Invalid):
            runner.IMPLS["check_joins"](self.projdir, dict(self.req))
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "scratch", "joins")))

    def test_report_rendered_vs_needs_you(self):
        self.assertEqual(self.run_job(), "done")
        proj = self.project()
        self.assertEqual(proj["job"]["state"], "rendered")
        self.assertEqual(len(proj["renders"]), 1)
        r = proj["renders"][0]
        self.assertEqual((r["n"], r["file"], r["approved_rev"]),
                         (1, "/videos/out/Film (2001) - Clean.mp4", 5))
        self.assertAlmostEqual(r["length"], 590.0)
        self.assertEqual(r["checks"], {"file": [], "mutes": [], "joins": [], "picture": []})
        self.assertEqual(proj["job"]["needs"][0], "File: Film (2001) - Clean.mp4, 9:50")
        self.assertIn("Not checked: music level (Music tools off)", proj["job"]["needs"])
        self.assertEqual(proj["rev"], 7)                  # add_render never bumps rev
        # an unfixable failure: needs you, no second file
        self.setUp_again()
        self.info = {"video": "h264", "audio": "aac", "vdur": 590.0, "adur": 590.5, "dur": 590.5}
        self.assertEqual(self.run_job(), "done")
        proj = self.project()
        self.assertEqual(proj["job"]["state"], "needs you")
        self.assertIn("sound out of sync by 0.50 s", proj["job"]["needs"])
        self.assertEqual(len(self.plans), 1)

    def setUp_again(self):
        """A fresh run folder and an empty out folder in the same test."""
        import shutil
        shutil.rmtree(self.projdir)
        os.makedirs(self.projdir)
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "render", "slug": self.slug}, f)
        for n in os.listdir(self.out_dir):
            os.unlink(os.path.join(self.out_dir, n))
        self.write_project(marks=self.live_marks, rev=7)
        self.plans = []

    def test_failed_check_fixes_and_rerenders_once(self):
        self.dbs = {(20.0, 21.0): -20.0, (19.85, 21.15): -20.0}   # m1 still heard, both times
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(self.clean_files(),
                         ["Film (2001) - Clean 2.mp4", "Film (2001) - Clean.mp4"])
        self.assertEqual(len(self.plans), 2)
        with open(os.path.join(self.projdir, "fix-1.json")) as f:
            fix = json.load(f)
        m1 = next(m for m in fix["marks"] if m["id"] == "m1")
        self.assertEqual((m1["start"], m1["end"]), (29.85, 31.15))
        self.assertIn("(29.850-t)", self.plans[1]["af"])  # the widened mute is in the render
        with open(os.path.join(self.projdir, "steps", "reruns.json")) as f:
            self.assertEqual(json.load(f), {"fix": 1})
        proj = self.project()
        self.assertEqual(proj["job"]["state"], "needs you")
        self.assertEqual([r["n"] for r in proj["renders"]], [1, 2])
        self.assertEqual(proj["job"]["needs"][0], "File: Film (2001) - Clean 2.mp4, 9:50")
        # the widened mute (29.85-31.15) is still heard in Clean 2: reported, no third file
        self.assertIn("Mute at 0:29 (file 0:19): still heard", proj["job"]["needs"])
        self.assertIn("First file Film (2001) - Clean.mp4 had 1 problem; fixed and made again "
                      "as Film (2001) - Clean 2.mp4", proj["job"]["needs"])
        self.assertIn("Clean 2: mute at 0:30 widened", proj["job"]["needs"])
        # the second failure is reported; a resume makes no Clean 3
        for s in cl.RENDER_STEPS:
            os.unlink(cl.out_path(self.projdir, s))
        self.req["request_id"] = "req1"
        self.assertEqual(self.run_job(), "done")
        self.assertNotIn("Film (2001) - Clean 3.mp4", self.clean_files())

    HEARD = {(20.0, 21.0): -20.0, (19.85, 21.15): -20.0, (19.7, 21.3): -20.0,
             (19.55, 21.45): -20.0}     # m1 heard in the file after each widening

    def read_json(self, *parts):
        with open(os.path.join(self.projdir, *parts)) as f:
            return json.load(f)

    def test_lucky_render_second_fix_round(self):
        self.req["lucky"] = True
        self.dbs = {k: v for k, v in self.HEARD.items() if k[0] > 19.7}   # round 3 is clean
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(self.clean_files(), ["Film (2001) - Clean 2.mp4",
                         "Film (2001) - Clean 3.mp4", "Film (2001) - Clean.mp4"])
        self.assertEqual(len(self.plans), 3)
        m1 = next(m for m in self.read_json("fix-2.json")["marks"] if m["id"] == "m1")
        self.assertEqual((m1["start"], m1["end"]), (29.7, 31.3))   # builds on fix-1's marks
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "fix-3.json")))
        self.assertEqual(self.read_json("steps", "reruns.json"), {"fix": 1, "fix2": 1})
        proj = self.project()
        self.assertEqual(proj["job"]["state"], "rendered")
        self.assertEqual([r["n"] for r in proj["renders"]], [1, 2, 3])
        self.assertEqual(proj["job"]["needs"][0], "File: Film (2001) - Clean 3.mp4, 9:50")
        self.assertIn("First file Film (2001) - Clean.mp4 had 1 problem; fixed and made again "
                      "as Film (2001) - Clean 2.mp4", proj["job"]["needs"])
        self.assertIn("Earlier file Film (2001) - Clean 2.mp4 had 1 problem; fixed and made again "
                      "as Film (2001) - Clean 3.mp4", proj["job"]["needs"])

    def test_lucky_render_stops_after_three(self):
        self.req["lucky"] = True
        self.dbs = dict(self.HEARD)
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(len(self.clean_files()), 4)
        self.assertEqual(len(self.plans), 4)
        for n in (1, 2, 3):
            self.assertTrue(os.path.exists(os.path.join(self.projdir, "fix-%d.json" % n)))
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "fix-4.json")))
        self.assertEqual(self.read_json("steps", "reruns.json"),
                         {"fix": 1, "fix2": 1, "fix3": 1})
        proj = self.project()
        self.assertEqual(proj["job"]["state"], "needs you")
        self.assertEqual([r["n"] for r in proj["renders"]], [1, 2, 3, 4])
        self.assertEqual(proj["job"]["needs"][0], "File: Film (2001) - Clean 4.mp4, 9:50")
        self.assertIn("Mute at 0:29 (file 0:19): still heard", proj["job"]["needs"][1:])
        self.assertIn("Clean 4: mute at 0:29 widened", proj["job"]["needs"])
        # a resume makes no Clean 5, and the count is read back from the run folder
        self.assertEqual(R._context(self.projdir, self.req)["attempt"], 4)
        for s in cl.RENDER_STEPS:
            os.unlink(cl.out_path(self.projdir, s))
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(len(self.clean_files()), 4)

    def test_lucky_no_new_fix_stops_early(self):
        self.req["lucky"] = True
        self.dbs = {(20.0, 21.0): -20.0}
        self.info = None
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(len(self.clean_files()), 2)      # round 2 is clean: no third file
        self.assertEqual(self.project()["job"]["state"], "rendered")

    def test_plain_render_one_fix_only(self):
        self.dbs = dict(self.HEARD)
        self.assertEqual(self.run_job(), "done")
        self.assertEqual(len(self.clean_files()), 2)
        self.assertEqual(len(self.plans), 2)
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "fix-2.json")))
        self.assertEqual(self.read_json("steps", "reruns.json"), {"fix": 1})
        self.assertEqual(self.project()["job"]["state"], "needs you")

    def test_killed_after_fix_written_asks_for_the_same_rerun(self):
        self.dbs = {(20.0, 21.0): -20.0}
        self.steps_to("check_picture")
        with self.assertRaises(cl.Rerun) as e:
            runner.IMPLS["render_report"](self.projdir, dict(self.req))
        self.assertEqual((e.exception.from_step, e.exception.keys), ("render", ["fix"]))
        with open(os.path.join(self.projdir, "fix-1.json")) as f:
            first = json.load(f)
        # the runner was killed before it applied the rerun: the report asks again
        with self.assertRaises(cl.Rerun):
            runner.IMPLS["render_report"](self.projdir, dict(self.req))
        with open(os.path.join(self.projdir, "fix-1.json")) as f:
            self.assertEqual(json.load(f), first)
        self.assertEqual(first["first"]["name"], "Film (2001) - Clean.mp4")
        self.assertEqual(first["fixes"], [{"kind": "widen", "id": "m1", "film": 30.0}])

    def test_published_file_is_recorded_before_the_checks(self):
        self.steps_to("render")
        r = self.project()["renders"]
        self.assertEqual([(x["n"], x["file"], x["checks"]) for x in r],
                         [(1, "/videos/out/Film (2001) - Clean.mp4", None)])
        self.step("render")                               # a resume adds nothing
        self.assertEqual(len(self.project()["renders"]), 1)

    def test_fix_render_fails_twice_first_file_kept_and_named(self):
        self.dbs = {(20.0, 21.0): -20.0}
        self.render_fail_from = 2                         # every render after the first fails
        self.assertEqual(self.run_job(), "needs you")
        proj = self.project()
        self.assertEqual([x["file"] for x in proj["renders"]],
                         ["/videos/out/Film (2001) - Clean.mp4"])
        self.assertEqual(proj["renders"][0]["checks"]["mutes"],
                         ["Mute at 0:30 (file 0:20): still heard"])
        self.assertTrue(proj["job"]["needs"][0].startswith(
            "render: First file Film (2001) - Clean.mp4 was made and kept; "
            "the fixed render failed: "), proj["job"]["needs"])
        self.assertEqual(self.clean_files(), ["Film (2001) - Clean.mp4"])

    def test_render_timeout_is_not_retried(self):
        n = []

        def timed_out(projdir, plan_file):
            n.append(plan_file)
            raise R.claude_step.StepTimeout(["render_final.py: no result within 43200 s"])
        self.step("render_check")
        with mock.patch.object(R, "run_render", timed_out):
            self.assertEqual(self.run_job(), "needs you")
        self.assertEqual(len(n), 1)
        self.assertEqual(self.project()["job"]["needs"],
                         ["render: render stopped after 12 h; nothing was published"])

    def test_steps_run_timeout_is_a_step_timeout(self):
        from jobrun import steps_scene as ss
        log = os.path.join(self.projdir, "scratch", "t.log")
        with self.assertRaises(R.claude_step.StepTimeout):
            ss._run("sleep", ["sleep", "5"], 0.2, log)

    def test_guard_sees_render_final(self):
        from jobrun import guard
        self.assertIn("render_final", guard.EDITOR_PATTERN)

    def test_movie_must_be_under_videos_in(self):
        for movie in ("../out/Film (2001) - Clean.mp4", "/videos/out/x.mkv", "/etc/passwd"):
            self.req["movie"] = movie
            with self.assertRaises(cl.Invalid) as e:
                runner.IMPLS["render_check"](self.projdir, dict(self.req))
            self.assertIn("not in /videos/in", str(e.exception))
        os.makedirs(os.path.join(self.videos, "in", "movies"))
        os.symlink("/etc", os.path.join(self.videos, "in", "movies", "link"))
        self.req["movie"] = "link/passwd"
        with self.assertRaises(cl.Invalid):
            runner.IMPLS["render_check"](self.projdir, dict(self.req))
        self.req["movie"] = "/videos/in/movies/" + MOVIE
        self.assertEqual(runner.IMPLS["render_check"](self.projdir, dict(self.req))["movie"],
                         "/videos/in/movies/" + MOVIE)

    def test_request_filters_win_over_the_live_project(self):
        prof = projects.defaults()
        for c in prof["words"].values():
            c["words"] = {w: False for w in c["words"]}
        self.req["filters"] = prof                        # Ed approved with no ticked words
        self.steps_to("check_joins")
        self.assertEqual([c for c in self.calls if c[0] == "whisper"], [])

    def test_fix_never_touches_live_marks(self):
        self.dbs = {(20.0, 21.0): -20.0}
        before = self.project()
        self.run_job()
        after = self.project()
        self.assertEqual(after["marks"], before["marks"])
        self.assertEqual(after["rev"], before["rev"])


# ---- more ----

class RenderPlanTest(Base):
    snapshot = [C("c1", 10.013, 20.0), M("m1", 30.0, 31.0),
                {"id": "b1", "mode": "B", "start": 40.0, "end": 40.2, "by": "ed",
                 "pts": [{"t": 40.0, "id": 0, "x": .5, "y": .5, "w": .2, "h": .2, "a": 0}]}]

    def test_plan_is_full_size_with_snapped_cuts(self):
        self.steps_to("render")
        plan = self.plans[0]
        self.assertTrue(plan["full"])
        self.assertEqual((plan["width"], plan["height"], plan["src_width"], plan["src_height"]),
                         (1920, 1080, 1920, 1080))
        self.assertEqual(plan["out_dir"], "/videos/out")
        self.assertEqual(plan["matrix"], "bt709")
        self.assertEqual(plan["cuts"], approval.merged_cuts(self.snapshot, "25/1", 0.0))
        self.assertEqual(plan["cuts"], [[10.0, 20.0]])
        self.assertEqual(sorted(plan["blurs"]), ["1000", "1001", "1002", "1003", "1004", "1005"])
        self.assertIn("(30.000-t)", plan["af"])
        self.assertEqual(plan["hash"], sd.plan_hash(plan))
        self.assertEqual(plan["movie"], "/videos/in/movies/" + MOVIE)

    def test_render_argv_is_niced_docker_exec(self):
        argv = R.render_argv(os.path.join(self.projdir, "scratch", "render-plan-1.json"))
        self.assertEqual(argv[:7], ["docker", "exec", "video-editor", "nice", "-n", "19",
                                    "python3"])
        self.assertTrue(argv[7].endswith("render_final.py"))
        self.assertEqual(argv[8], "/work/projects/film-2001/runs/req1/scratch/render-plan-1.json")

    def test_render_failure_is_invalid(self):
        self.step("render_check")
        self.render_rc = 1
        with self.assertRaises(cl.Invalid):
            self.step("render")

    def test_render_check_records_hash_and_source(self):
        data = self.step("render_check")
        self.assertEqual(data["hash"], R.snapshot_hash(self.req["marks"], []))
        self.assertEqual(data["source"]["fps"], "25/1")
        self.assertAlmostEqual(data["expected"], 590.0)


class CheckTest(Base):
    def test_check_file_codecs_and_length(self):
        self.steps_to("render")
        self.info = {"video": "hevc", "audio": None, "vdur": 580.0, "adur": None, "dur": 580.0}
        data = self.step("check_file")
        self.assertEqual(data["failed"], ["File check: picture is hevc, not h264",
                                          "File check: no sound",
                                          "File check: length 9:40, 9:50 expected"])

    def test_join_leak_extends_cut(self):
        self.steps_to("check_mutes")
        self.claude([{"answer_all": True,
                      "answer": {"ok": False, "issue": "leaked picture", "conf": 0.8}}])
        data = self.step("check_joins")
        self.assertEqual(data["failed"], ["Join at file 0:10 (film 0:20): leaked picture"])
        self.assertEqual(data["fixes"], [{"kind": "extend", "src": 20.0}])
        fixed = R.apply_fixes(self.req["marks"], data["fixes"], DUR)
        self.assertEqual(approval.merged_cuts(fixed, "25/1", 0.0), [[10.0, 20.52]])  # on the grid

    def test_join_leak_into_ed_clean_is_not_extended(self):
        # Ed marked film 20.2 Clean (19.95-20.45): the leak is a line, the cut is not extended
        self.steps_to("check_mutes")
        self.write_project(marks=self.live_marks, rev=7, ed_verdicts=[{"t": 20.2, "choice": "keep"}])
        self.claude([{"answer_all": True,
                      "answer": {"ok": False, "issue": "leaked picture", "conf": 0.8}}])
        data = self.step("check_joins")
        self.assertEqual(data["fixes"], [])
        self.assertEqual(data["failed"], ["Join at file 0:10 (film 0:20): leaked picture: "
                                          "you kept this part"])

    def test_join_extend_stops_at_ed_clean(self):
        # Ed's Clean starts at 20.25 (20.5 keep): the cut grows only up to it
        self.steps_to("check_mutes")
        self.write_project(marks=self.live_marks, rev=7, ed_verdicts=[{"t": 20.5, "choice": "keep"}])
        self.claude([{"answer_all": True,
                      "answer": {"ok": False, "issue": "leaked picture", "conf": 0.8}}])
        data = self.step("check_joins")
        self.assertEqual(data["fixes"], [{"kind": "extend", "src": 20.0, "end": 20.25}])
        fixed = R.apply_fixes(self.req["marks"], data["fixes"], DUR)
        self.assertEqual(fixed[-1]["end"], 20.25)

    def test_join_jump_is_reported_not_fixed(self):
        self.steps_to("check_mutes")
        self.claude([{"answer_all": True,
                      "answer": {"ok": False, "issue": "jump in look or size", "conf": 0.8}}])
        data = self.step("check_joins")
        self.assertEqual(data["fixes"], [])
        self.assertEqual(data["failed"], ["Join at file 0:10 (film 0:20): jump in look or size"])

    def test_join_whisper_two_seconds_each_side(self):
        self.steps_to("check_mutes")
        self.words = [{"w": "shit", "t0": 10.5, "t1": 10.8, "p": 0.9}]
        data = self.step("check_joins")
        w = [c for c in self.calls if c[0] == "whisper" and c[3] == "render-joins-words"]
        self.assertEqual(w[0][2], [[8.0, 12.0]])
        self.assertIn("Join at file 0:10 (film 0:20): swear heard", data["failed"])

    def _join_swear(self, words, marks=None):
        self.req["marks"] = marks or [C("c1", 92.8, 138.5), M("m1", 30.0, 31.0)]
        self.steps_to("check_mutes")
        self.words = words
        return self.step("check_joins")

    def test_join_swear_becomes_mute_fix(self):
        data = self._join_swear([{"w": " fuck?", "t0": 93.62, "t1": 94.2, "p": 0.9}])
        self.assertIn("Join at file 1:32 (film 2:18): swear heard", data["failed"])
        self.assertEqual(data["fixes"], [{"kind": "mute", "start": 139.34, "end": 139.92,
                                          "word": "fuck"}])
        self.assertEqual(R.fix_lines(data["fixes"]),
                         ["Clean 2: swear muted at 2:19 (heard at a join)"])
        self.assertEqual(cl.VALIDATORS["check_joins"](data, self.projdir), [])

    def test_mute_fix_adds_m_mark_next_round(self):
        data = self._join_swear([{"w": " fuck?", "t0": 93.62, "t1": 94.2, "p": 0.9}])
        fixed = R.apply_fixes(self.req["marks"], data["fixes"], DUR)
        added = [m for m in fixed if m.get("mode") == "M" and m["start"] == 139.34]
        self.assertEqual(len(added), 1)
        m = added[0]
        self.assertEqual((m["end"], m["by"], m["reason"], m["conf"], m["unsure"], m["note"]),
                         (139.92, "claude", R.ss.SWEAR_REASON, 0.9, False, "fuck"))

    def test_mute_fix_inside_cut_dropped(self):
        # (cuts sit on the 25 fps grid: 138.5 -> 138.52)
        # a word spoken across the join: only the parts outside the cut are muted
        data = self._join_swear([{"w": " fuck?", "t0": 92.5, "t1": 93.3, "p": 0.9}])
        self.assertEqual([(f["start"], f["end"]) for f in data["fixes"]],
                         [(92.5, 92.8), (138.52, 139.02)])
        # a piece under 0.05 s is skipped
        data = self._join_swear([{"w": " fuck?", "t0": 92.78, "t1": 93.3, "p": 0.9}])
        self.assertEqual([(f["start"], f["end"]) for f in data["fixes"]], [(138.52, 139.02)])

    def test_mute_fix_already_muted_no_duplicate(self):
        marks = [C("c1", 92.8, 138.5), M("m1", 139.0, 140.5)]
        data = self._join_swear([{"w": " fuck?", "t0": 93.62, "t1": 94.2, "p": 0.9}], marks)
        self.assertEqual(len(data["fixes"]), 1)
        fixed = R.apply_fixes(marks, data["fixes"], DUR)
        self.assertEqual([m for m in fixed if m["mode"] == "M"], [m for m in marks
                                                                 if m["mode"] == "M"])

    def test_picture_hit_outside_cuts_becomes_fix_cut(self):
        self.steps_to("check_joins")
        self.rescan = [50.0, 50.5, 51.0]                  # file 50 s = film 60 s
        data = self.step("check_picture")
        self.assertEqual(data["failed"],
                         ["Possible nudity left in at file 0:50–0:51 (film 1:00–1:01)"])
        self.assertEqual(data["fixes"], [{"kind": "cut", "start": 59.5, "end": 62.0}])
        fixed = R.apply_fixes(self.req["marks"], data["fixes"], DUR)
        added = fixed[-1]
        self.assertEqual((added["mode"], added["by"], added["unsure"], added["reason"]),
                         ("C", "claude", True, "Nudity: possible nudity left in"))
        scans = [c for c in self.calls if c[0] in ("rescan", "vit")]
        self.assertEqual(scans[0][2], [[0.0, 590.0]])

    def test_picture_hit_claude_no_is_not_a_problem(self):
        self.claude(hits_plan("no"))
        self.steps_to("check_joins")
        self.rescan = [50.0, 50.5, 51.0]                  # file 50 s = film 60 s
        data = self.step("check_picture")
        self.assertEqual(data["failed"], [])
        self.assertEqual(data["fixes"], [])
        self.assertEqual(data["detector_only"],
                         ["Detector only at file 0:50–0:51 (film 1:00–1:01): Claude saw none"])
        self.assertEqual(data["asked"], ["h01"])
        self.assertEqual(cl.VALIDATORS["check_picture"](data, self.projdir), [])
        frames = [c for c in self.calls if c[0] == "frames" and c[2] == "h01"][0]
        self.assertEqual(frames[3], [49.5, 50.0, 50.5, 51.0, 51.5, 52.0])   # 2 per s, range 50-51.5 +-0.5 s
        self.assertEqual(frames[4], 640)
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "scratch", "hits")))
        # the report shows the line but it is not a failed check
        self.step("render_report")
        job = self.project()["job"]
        self.assertIn(data["detector_only"][0], job["needs"])
        self.assertEqual(job["state"], "rendered")

    def test_render_report_keeps_not_done(self):
        nd = ("NOT DONE: parents-guide check, no guide lists this film; "
                      "scene list is from the detectors only.")
        projects.add_needs(self.root, self.slug, ["older need", nd])
        self.steps_to("check_picture")
        self.step("render_report")
        job = self.project()["job"]
        self.assertEqual(job["needs"][0], nd)
        self.assertEqual(job["state"], "rendered")
        self.assertTrue(any(x.startswith("File: ") for x in job["needs"]))

    def only_lines(self, n):
        self.claude(hits_plan("no"))
        self.steps_to("check_joins")
        self.rescan = [30.0 + 10 * k for k in range(n)]    # n separate ranges
        data = self.step("check_picture")
        self.assertEqual(len(data["detector_only"]), n)
        self.step("render_report")
        return data, self.project()["job"]["needs"]

    def test_detector_only_needs_capped_at_three_plus_summary(self):
        data, needs = self.only_lines(5)
        got = [x for x in needs if x.startswith("Detector only")]
        self.assertEqual(got, data["detector_only"][:3]
                         + ["Detector only at 2 more places: Claude saw none"])

    def test_detector_only_needs_three_or_fewer_has_no_summary(self):
        data, needs = self.only_lines(3)
        got = [x for x in needs if x.startswith("Detector only")]
        self.assertEqual(got, data["detector_only"])

    def test_old_picture_output_without_hit_fields_is_valid(self):
        self.steps_to("check_joins")
        data = self.step("check_picture")
        for k in ("asked", "answers", "detector_only"):
            data.pop(k)
        self.assertEqual(cl.VALIDATORS["check_picture"](data, self.projdir), [])

    def test_picture_hit_unsure_cuts(self):
        self.claude(hits_plan("unsure"))
        self.steps_to("check_joins")
        self.rescan = [50.0, 50.5, 51.0]
        data = self.step("check_picture")
        self.assertEqual(data["failed"],
                         ["Possible nudity left in at file 0:50–0:51 (film 1:00–1:01)"])
        self.assertEqual(data["fixes"], [{"kind": "cut", "start": 59.5, "end": 62.0}])
        self.assertEqual(data["detector_only"], [])

    def kept_hit(self, word, rescan=(50.0,)):
        """A hit in a left range Ed removed (film 58-63, file 50 = film 60), Claude says word."""
        self.claude(hits_plan(word))
        self.steps_to("check_joins")
        self.before = self.claude_count()
        self.write_project(marks=self.live_marks, rev=7,
                           left_ranges=[{"start": 58.0, "end": 63.0}])
        self.rescan = list(rescan)
        return self.step("check_picture")

    def test_kept_hits_sent_to_claude(self):
        # Crystal Lake Clean 3: all 15 "you kept this part" lines were false alarms
        data = self.kept_hit("no", rescan=(30.0, 50.0))
        self.assertEqual(self.claude_count(), self.before + 1)   # one batch, both ranges
        self.assertEqual(data["asked"], ["h01", "h02"])
        frames = [c for c in self.calls if c[0] == "frames" and c[2] == "h02"][0]
        self.assertEqual(frames[3], [49.5, 50.0, 50.5, 51.0])
        self.assertEqual(cl.VALIDATORS["check_picture"](data, self.projdir), [])

    def test_kept_hit_no_becomes_detector_only(self):
        data = self.kept_hit("no")
        self.assertEqual((data["failed"], data["fixes"]), ([], []))
        self.assertEqual(data["detector_only"],
                         ["Detector only at file 0:50 (film 1:00): Claude saw none"])

    def kept_line_only(self, word):
        data = self.kept_hit(word)
        self.assertEqual(data["failed"], ["Possible nudity left in at file 0:50 (film 1:00): "
                                          "you kept this part"])
        self.assertEqual((data["fixes"], data["detector_only"]), ([], []))   # ruling P29
        self.assertEqual(data["asked"], ["h01"])

    def test_ed_clean_in_gallery_is_never_a_fix(self):
        # Ed marked film 59.8-60.3 Clean in a gallery: a hit there is a line, never a cut
        self.claude(hits_plan("yes"))
        self.steps_to("check_joins")
        self.write_project(marks=self.live_marks, rev=7,
                           ed_verdicts=[{"t": 60.0, "choice": "keep"}])
        self.rescan = [50.0]
        data = self.step("check_picture")
        self.assertEqual(data["fixes"], [])
        self.assertEqual(data["failed"], ["Possible nudity left in at file 0:50 (film 1:00): "
                                          "you kept this part"])

    def test_kept_hit_yes_is_line_not_fix(self):
        self.kept_line_only("yes")

    def test_kept_hit_unsure_is_line_not_fix(self):
        self.kept_line_only("unsure")

    def test_picture_frames_capped_for_a_long_range(self):
        self.claude(hits_plan("yes"))
        self.steps_to("check_joins")
        self.rescan = [float(t) for t in range(100, 130, 3)]   # one range, 30 s
        self.step("check_picture")
        frames = [c for c in self.calls if c[0] == "frames" and c[2] == "h01"][0]
        self.assertEqual(len(frames[3]), R.HIT_FRAMES)
        self.assertEqual((frames[3][0], frames[3][-1]), (99.5, 128.0))

    def test_picture_hit_in_a_blur_is_cut_instead(self):
        # ruling P21: Ed never sees nudity; a missed blur is cut in the fixed render
        self.req["marks"] = self.req["marks"] + [
            {"id": "b1", "mode": "B", "start": 60.0, "end": 70.0, "by": "ed",
             "pts": [{"t": 60.0, "id": 0, "x": .5, "y": .5, "w": .2, "h": .2, "a": 0}]}]
        self.steps_to("check_joins")
        self.vit = [[52.0, 0.9], [53.0, 0.1]]            # file 52 = film 62, in the blur
        data = self.step("check_picture")
        self.assertEqual(data["failed"], ["Blur may miss at file 0:52 (film 1:02)"])
        self.assertEqual(data["fixes"], [{"kind": "cut", "start": 61.5, "end": 63.0,
                                          "missed": "Blur", "film": 62.0}])
        fixed = R.apply_fixes(self.req["marks"], data["fixes"], DUR)
        self.assertEqual(fixed[-1]["reason"], "Nudity: possible nudity left in")

    def test_report_says_blur_missed_cut_instead(self):
        self.req["marks"] = self.req["marks"] + [
            {"id": "b1", "mode": "B", "start": 60.0, "end": 70.0, "by": "ed",
             "pts": [{"t": 60.0, "id": 0, "x": .5, "y": .5, "w": .2, "h": .2, "a": 0}]}]
        self.vit = [[52.0, 0.9]]
        calls = []
        real = self.fake_vit

        def vit(projdir, path, ranges=None):   # the fixed render no longer shows it
            calls.append(path)
            return real(projdir, path, ranges) if len(calls) == 1 else []
        with mock.patch.object(R, "vit_scores", vit):
            self.assertEqual(self.run_job(), "done")
        needs = self.project()["job"]["needs"]
        self.assertIn("Blur at 1:02 missed; cut instead", needs)
        self.assertEqual(self.project()["job"]["state"], "rendered")
        self.assertEqual(self.plans[1]["cuts"], [[10.0, 20.0], [61.52, 63.0]])

    def test_join_fix_reason_names_the_cut_category(self):
        self.req["marks"] = [C("c1", 10.0, 20.0, by="claude", reason="Sex scene: detector hit")]
        self.steps_to("check_mutes")
        self.claude([{"answer_all": True,
                      "answer": {"ok": False, "issue": "flash of cut shot", "conf": 0.8}}])
        data = self.step("check_joins")
        self.assertEqual(data["fixes"], [{"kind": "extend", "src": 20.0, "category": "sex_seen"}])
        fixed = R.apply_fixes(self.req["marks"], data["fixes"], DUR)
        self.assertEqual(fixed[-1]["reason"], "Sex scene: check the edges")
        # a cut with no category of its own (Ed's) counts as nudity
        fixed = R.apply_fixes([], [{"kind": "extend", "src": 20.0}], DUR)
        self.assertEqual(fixed[-1]["reason"], "Nudity: check the edges")

    def test_outputs_have_times_only(self):
        self.dbs = {(20.0, 21.0): -20.0}
        self.rescan = [50.0]
        self.run_job()
        allowed = ("File: ", "Mute at ", "Join at ", "Possible nudity left in at ",
                   "Blur may miss at ", "Not checked: ", "Marks changed after you approved",
                   "sound out of sync", "File check: ", "First file ", "Clean 2: ",
                   "Blur at ")
        for line in self.project()["job"]["needs"]:
            self.assertTrue(line.startswith(allowed), line)


class FinalWaveTest(Base):
    def test_job_records_its_request(self):
        self.run_job()
        self.assertEqual(self.project()["job"]["request"], "req1.json")

    def test_clean_2_lists_every_fix_with_film_times(self):
        self.req["marks"] = [C("c1", 10.0, 20.0, by="claude", reason="Nudity: detector hit"),
                             M("m1", 30.0, 31.0)]
        self.dbs = {(20.0, 21.0): -20.0}                  # m1 heard in the first file only
        self.rescan = [50.0]                              # file 50 = film 60, first file only
        seen = []
        real = self.fake_rescan

        def rescan(projdir, path, ranges, step):
            seen.append(path)
            return real(projdir, path, ranges, step) if len(seen) == 1 else []
        self.claude([{"answer_all": True,
                      "answer": {"ok": False, "issue": "leaked picture", "conf": 0.8}},
                     {"answer_all": True, "answer": {"ok": True, "issue": "none", "conf": 0.9,
                                                    "nudity": "yes"}}])
        with mock.patch.object(R, "rescan_hits", rescan):
            self.assertEqual(self.run_job(), "done")
        needs = self.project()["job"]["needs"]
        self.assertIn("Clean 2: mute at 0:30 widened", needs)
        self.assertIn("Clean 2: cut at 0:20 extended 0.5 s", needs)
        self.assertIn("Clean 2: cut added 0:59\u20131:01 (possible nudity)", needs)
        self.assertEqual(self.project()["job"]["state"], "rendered")

    def keep_case(self, extra_marks, left_ranges=None):
        self.req["marks"] = self.req["marks"] + extra_marks
        if left_ranges is not None:
            self.write_project(marks=self.live_marks, rev=7, left_ranges=left_ranges)
        self.steps_to("check_joins")
        self.rescan = [50.0]                              # file 50 = film 60
        return self.step("check_picture")

    def test_left_range_turned_into_a_blur_is_not_kept(self):
        # Ed changed Claude's N mark into a blur: the range is not "deleted", P21 cuts the miss
        data = self.keep_case([{"id": "n1", "mode": "B", "start": 58.0, "end": 63.0, "by": "claude",
                                "pts": [{"t": 58.0, "id": 0, "x": .5, "y": .5, "w": .2, "h": .2,
                                         "a": 0}]}],
                              left_ranges=[{"start": 58.0, "end": 63.0}])
        self.assertEqual(len(data["fixes"]), 1)
        self.assertNotIn("you kept this part", " ".join(data["failed"]))

    def test_ok_swear_span_does_not_keep_the_picture(self):
        data = self.keep_case([{"id": "s1", "mode": "S", "start": 58.0, "end": 63.0,
                                "by": "claude", "status": "ok"}])
        self.assertEqual(len(data["fixes"]), 1)

    def test_deleted_left_range_hit_is_a_line_only(self):
        data = self.keep_case([], left_ranges=[{"start": 58.0, "end": 63.0}])
        self.assertEqual(data["fixes"], [])
        self.assertEqual(data["failed"],
                         ["Possible nudity left in at file 0:50 (film 1:00): you kept this part"])

    def mkv_probe(self, j, rc=0):
        return mock.patch.object(R.subprocess, "run", return_value=mock.Mock(
            returncode=rc, stdout=json.dumps(j), stderr="no such file"))

    def test_file_info_reads_mkv_duration_tags(self):
        mkv = {"streams": [
            {"codec_type": "video", "codec_name": "h264", "start_time": "0.000",
             "tags": {"DURATION": "01:39:59.500000000"}},
            {"codec_type": "audio", "codec_name": "ac3", "start_time": "0.000",
             "tags": {"duration": "01:40:00.000000000"}}],
            "format": {"duration": "6000.000"}}
        with self.mkv_probe(mkv):
            got = REAL_FILE_INFO("/videos/in/movies/x.mkv")
        self.assertEqual((got["vdur"], got["adur"], got["dur"]), (5999.5, 6000.0, 6000.0))
        # no tag at all: the format duration (the longest stream's)
        del mkv["streams"][1]["tags"]
        with self.mkv_probe(mkv):
            self.assertEqual(REAL_FILE_INFO("/videos/in/movies/x.mkv")["adur"], 6000.0)

    def test_mkv_source_with_longer_sound_passes(self):
        mkv = {"streams": [
            {"codec_type": "video", "codec_name": "h264", "start_time": "0.000",
             "tags": {"DURATION": "00:10:00.000000000"}},
            {"codec_type": "audio", "codec_name": "aac", "start_time": "0.000",
             "tags": {"DURATION": "00:10:00.500000000"}}], "format": {"duration": "600.5"}}
        with self.mkv_probe(mkv):
            self.infos["/videos/in/movies/" + MOVIE] = REAL_FILE_INFO("/videos/in/movies/" + MOVIE)
        self.steps_to("render")
        self.info = {"video": "h264", "audio": "aac", "vdur": 590.0, "adur": 590.5, "dur": 590.5}
        self.assertEqual(self.step("check_file")["failed"], [])

    def test_failed_source_probe_counts_as_no_gap(self):
        self.steps_to("render")
        real = self.fake_info

        def info(path):
            if path.startswith("/videos/in/movies/"):
                raise cl.Invalid(["ffprobe /videos/in/x: gone"])
            return real(path)
        with mock.patch.object(R, "file_info", info):
            data = self.step("check_file")
        self.assertEqual(data["failed"], [])
        self.assertEqual(data["notes"], ["source sync gap not measured"])
        for s in ("check_mutes", "check_joins", "check_picture", "render_report"):
            self.step(s)
        job = self.project()["job"]
        self.assertEqual(job["state"], "rendered")
        self.assertIn("source sync gap not measured", job["needs"])

    def test_request_is_recorded_before_anything_can_fail(self):
        with mock.patch.object(runner, "finish_pending", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.run_job()
        self.assertEqual(self.project()["job"]["request"], "req1.json")

    def test_hit_in_a_part_ed_kept_is_a_line_only(self):
        data = self.keep_case([{"id": "k1", "mode": "N", "start": 58.0, "end": 63.0,
                                "by": "claude", "status": "ok"}])
        self.assertEqual(data["failed"],
                         ["Possible nudity left in at file 0:50 (film 1:00): you kept this part"])
        self.assertEqual(data["fixes"], [])

    def test_hit_in_a_left_range_ed_removed_is_a_line_only(self):
        data = self.keep_case([], left_ranges=[{"start": 58.0, "end": 63.0}])
        self.assertEqual(data["fixes"], [])
        self.assertIn("you kept this part", data["failed"][0])
        # a left range whose N mark is still there (Ed has not decided) gets the fix
        self.setUp_fresh_checks()
        data = self.keep_case([{"id": "n1", "mode": "N", "start": 58.0, "end": 63.0,
                                "by": "claude"}], left_ranges=[{"start": 58.0, "end": 63.0}])
        self.assertEqual(len(data["fixes"]), 1)

    def setUp_fresh_checks(self):
        import shutil
        shutil.rmtree(os.path.join(self.projdir, "steps"))
        self.req["marks"] = [dict(m) for m in self.snapshot]

    def test_sync_uses_end_times_late_video_start(self):
        # t0 > 0: the source's video starts 0.5 s after its sound; the file keeps that
        self.infos["/videos/in/movies/" + MOVIE] = {"video": "h264", "audio": "aac", "vstart": 0.5,
                                             "astart": 0.0, "vdur": 599.5, "adur": 600.0,
                                             "dur": 600.0}
        self.steps_to("render")
        self.info = {"video": "h264", "audio": "aac", "vstart": 0.5, "astart": 0.0,
                     "vdur": 589.5, "adur": 590.0, "dur": 590.0}
        self.assertEqual(self.step("check_file")["failed"], [])
        self.info["adur"] = 590.3
        self.assertEqual(self.step("check_file")["failed"], ["sound out of sync by 0.30 s"])

    def test_sync_allows_the_sources_own_end_gap(self):
        self.infos["/videos/in/movies/" + MOVIE] = {"video": "h264", "audio": "aac", "vstart": 0.0,
                                             "astart": 0.0, "vdur": 600.0, "adur": 600.5,
                                             "dur": 600.5}
        self.steps_to("render")
        self.info = {"video": "h264", "audio": "aac", "vstart": 0.0, "astart": 0.0,
                     "vdur": 590.0, "adur": 590.5, "dur": 590.5}
        self.assertEqual(self.step("check_file")["failed"], [])

    def test_join_batch_of_three(self):
        self.assertEqual(R.JOIN_BATCH, 3)
        with open(os.path.join(os.path.dirname(R.__file__), "prompts", "joins.md")) as f:
            self.assertIn("just before the join", f.read())

    def test_cut_ending_near_the_film_end_has_no_join(self):
        self.req["marks"] = [C("c1", 10.0, 20.0), C("c2", 590.0, DUR - 0.2)]
        self.steps_to("check_mutes")
        data = self.step("check_joins")
        self.assertEqual([j["src"] for j in data["joins"]], [20.0])


class TimeMapTest(unittest.TestCase):
    def test_src_time_inverts_out_time(self):
        cuts = [[0.0, 5.0], [10.0, 20.0]]
        for t in (5.0, 7.5, 9.99, 20.0, 33.0):
            self.assertAlmostEqual(approval.src_time(approval.out_time(t, cuts), cuts), t)
        self.assertEqual(approval.src_time(5.0, cuts), 20.0)   # the join shows the kept side

    def test_out_span(self):
        cuts = [[10.0, 20.0]]
        self.assertEqual(R.out_span(12.0, 13.0, cuts), None)
        self.assertEqual(R.out_span(19.0, 22.0, cuts), (10.0, 12.0))
        self.assertEqual(R.out_span(5.0, 25.0, cuts), (5.0, 15.0))

    def test_approval_list_t0_defaults_like_build_plan(self):
        marks = [{"mode": "C", "start": 10.01, "end": 20.03}]
        # no file start: t0 = vstart - 0.0 = 0.5, as build_plan; the cut snaps to 10.02-20.02
        got = approval.approval_list({"marks": marks, "source": {"fps": "25/1", "vstart": 0.5,
                                                                 "duration": 100.0}})
        self.assertAlmostEqual(got["length"], 90.0)
        self.assertEqual(approval.source_t0({"vstart": 0.5}), 0.5)
        self.assertEqual(approval.source_t0({"vstart": 0.5, "start": 0.2}), 0.3)
        self.assertEqual(approval.source_t0({}), 0.0)


if __name__ == "__main__":
    unittest.main()
