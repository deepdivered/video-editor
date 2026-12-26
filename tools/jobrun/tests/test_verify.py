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

from jobrun import checklist as cl  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_draft as sd  # noqa: E402
from jobrun import verify as V  # noqa: E402
import projects  # noqa: E402

STEP = {s.id: s for s in cl.CLEAN_STEPS}
NSTEP = {s.id: s for s in cl.NOTES_STEPS}
LSTEP = {s.id: s for s in cl.LUCKY_STEPS}
MOVIE = "Film (2001).mkv"
STUB = os.path.join(HERE, "stub_claude.py")
REAL = {n: getattr(V, n) for n in ("heard_words", "loudness", "picture_hits", "movie_hits")}


def loose(step):
    return cl.Step(id=step.id, n=step.n, kind=step.kind, validate=lambda d, p: [])


def M(i, start, end, by="claude", **kw):
    return dict({"id": i, "mode": "M", "start": start, "end": end, "by": by,
                 "reason": "swear word", "conf": 0.9}, **kw)


def B(i, start, end, **kw):
    return dict({"id": i, "mode": "B", "start": start, "end": end, "by": "claude",
                 "reason": "nudity", "conf": 0.7, "pts": []}, **kw)


def word(w, t0, t1, p=0.9):
    return {"w": w, "t0": t0, "t1": t1, "p": p}


class Base(unittest.TestCase):
    kind = "clean"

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
        p = mock.patch.dict(os.environ, {"JOB_WORK": self.work, "JOB_VIDEOS": self.videos})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(V.sd, "VIDEOS_HOST", self.videos)  # never the real drafts folder
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved_impls = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved_impls)))
        runner._load_impls()
        self.write_project(marks=[])
        self.req = {"kind": self.kind, "slug": self.slug, "movie": MOVIE,
                    "root": self.root, "projdir": self.projdir, "request_id": "req1"}
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": self.kind, "slug": self.slug, "movie": MOVIE}, f)
        self.drafts_dir = os.path.join(self.videos, "out", "drafts")
        os.makedirs(self.drafts_dir)
        self.set_draft(1)
        # container calls: Whisper words, loudness, detector hits
        self.words, self.dbs, self.hits, self.no_audio = [], {}, [], False
        self.calls = []

        def heard_words(projdir, draft, windows):
            self.calls.append(("whisper", draft, windows))
            return list(self.words)

        def loudness(projdir, draft, ranges):
            self.calls.append(("rms", draft, ranges))
            return [self.dbs.get(tuple(r)) for r in ranges], self.no_audio

        def picture_hits(projdir, draft, ranges, step):
            self.calls.append(("scan", draft, ranges, step))
            return list(self.hits)

        self.movie_boxes = []

        def movie_hits(projdir, movie, ranges, step):
            self.calls.append(("fixscan", movie, ranges, step))
            return list(self.movie_boxes)
        def grab_frames(movie, times, folder, prefix, width):
            self.calls.append(("frames", movie, prefix, list(times)))
            os.makedirs(folder, exist_ok=True)
            out = []
            for t in times:
                path = os.path.join(folder, "%s-%09.3f.jpg" % (prefix, t))
                open(path, "wb").close()
                out.append({"t": t, "file": path})
            return out
        self.rescan, self.vit = [], []

        def rescan_hits(projdir, draft, ranges, step):
            self.calls.append(("rescan", draft, ranges, step))
            return list(self.rescan)

        def vit_scores(projdir, draft, ranges=None):
            self.calls.append(("vit", draft, ranges))
            return list(self.vit)
        # stub claude: one action per call, the last repeats
        self.plan = os.path.join(self._tmp.name, "plan.json")
        self.claude_calls = os.path.join(self._tmp.name, "claude-calls.json")
        self.claude([{"write": {"still_shows": [101.0]}}])
        p = mock.patch.dict(os.environ, {"CLAUDE_BIN": STUB, "STUB_PLAN": self.plan,
                                         "STUB_CALLS": self.claude_calls})
        p.start()
        self.addCleanup(p.stop)
        for name, fn in (("heard_words", heard_words), ("loudness", loudness),
                         ("grab_frames", grab_frames),
                         ("picture_hits", picture_hits), ("movie_hits", movie_hits),
                         ("movie_info", lambda movie: (1920, 1080, 24000 / 1001, 5400.0)),
                         ("draft_info", lambda draft: (24000 / 1001, 5400.0)),
                         ("rescan_hits", rescan_hits), ("vit_scores", vit_scores)):
            p = mock.patch.object(V, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def rerun_done(self, *keys):
        """What the runner leaves after a rerun: the keys counted in steps/reruns.json."""
        path = os.path.join(self.projdir, "steps", "reruns.json")
        data = {}
        if os.path.exists(path):
            with open(path) as f:
                data = json.load(f)
        for k in keys:
            data[k] = data.get(k, 0) + 1
        with open(path, "w") as f:
            json.dump(data, f)

    def claude(self, plan):
        with open(self.plan, "w") as f:
            json.dump(plan, f)

    def asked(self):
        """Modes Claude was asked, in order."""
        import re
        if not os.path.exists(self.claude_calls):
            return []
        with open(self.claude_calls) as f:
            calls = json.load(f)
        return [re.search(r'mode "(\w+)"', c["argv"][c["argv"].index("-p") + 1]).group(1)
                for c in calls]

    def steps(self):
        return {"clean": STEP, "lucky": LSTEP}.get(self.kind, NSTEP)

    def write_project(self, **fields):
        proj = {"title": "Film (2001)", "slug": self.slug, "rev": 4, "marks": [],
                "source": {"file": "/videos/in/movies/" + MOVIE}, "filters": projects.defaults(),
                "guide_items": [], "drafts": [],
                "job": {"state": "running", "step": "", "log": [], "needs": []}}
        proj.update(fields)
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump(proj, f)

    def project(self):
        return projects.load(self.root, self.slug)

    def set_draft(self, n):
        name = "Film (2001) - draft %d (low-res).mp4" % n
        path = os.path.join(self.drafts_dir, name)
        open(path, "wb").close()
        self.draft = {"ok": True, "draft": path, "name": name, "n": n,
                      "movie": "/videos/in/movies/" + MOVIE, "rev": self.project()["rev"]}
        cl.record(self.projdir, loose(self.steps()["draft"]), self.draft)
        return name

    def record(self, sid, data):
        cl.record(self.projdir, self.steps()[sid], data)

    def marks(self):
        return {m["id"]: m for m in self.project()["marks"]}


# ---- the brief's tests ----

class BriefTests(Base):
    def test_mute_fails_when_word_heard(self):
        marks = [M("a", 10.0, 10.5), M("b", 20.0, 20.4)]
        found = V.heard([word("oh", 9.5, 9.8), word("fucking", 10.1, 10.4),
                         word("hello", 20.0, 20.3)], ["fuck"])
        res = V.mute_results(marks, found, [None, None])
        self.assertEqual([(r["id"], r["ok"], r["heard"]) for r in res],
                         [("a", False, ["fucking"]), ("b", True, [])])

    def test_mute_fails_when_loud(self):
        marks = [M("a", 10.0, 10.5), M("b", 20.0, 20.4), M("c", 30.0, 30.4)]
        res = V.mute_results(marks, [], [-31.5, -72.0, None])
        self.assertEqual([r["ok"] for r in res], [False, True, True])
        self.assertEqual(res[0]["db"], -31.5)

    def test_gain_mute_checked_by_whisper_only(self):
        quiet = dict(reason="crowd shouting")   # not a swear mute
        marks = [M("a", 10.0, 10.5, gain_db=-12, **quiet), M("b", 20.0, 20.4, gain_db=-12, **quiet),
                 M("c", 30.0, 30.4), M("d", 40.0, 40.4, gain_db=-12)]   # d: swear mute, silent
        found = V.heard([word("fuck", 20.1, 20.3)], ["fuck"])
        res = V.mute_results(marks, found, [-31.5] * 4)
        self.assertEqual([r["ok"] for r in res], [True, False, False, False])
        self.assertEqual(res[0]["db"], -31.5)

    def test_gain_mute_flagged_not_widened(self):
        self.write_project(marks=[M("a", 10.0, 10.5, gain_db=-12, reason="crowd shouting")])
        self.words = [word("fuck", 10.1, 10.3)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual((data["failed"], data["unsure"], data.get("rerun")), (["a"], ["a"], None))
        m = self.marks()
        self.assertEqual((m["a"]["start"], m["a"]["end"]), (10.0, 10.5))
        self.assertEqual(len([x for x in self.project()["marks"] if x["mode"] == "S"]), 1)
        self.assertEqual(data["needs"], ["Swear still heard at 0:10"])

    def test_word_left_by_the_voice_splitter_makes_that_mute_fully_silent(self):
        self.write_project(marks=[M("a", 10.0, 10.5), M("b", 20.0, 20.4), M("c", 30.0, 30.4)])
        self.draft["voice"] = [[10.0, 10.5], [20.0, 20.4]]   # c was silenced as before
        cl.record(self.projdir, loose(self.steps()["draft"]), self.draft)
        self.words = [word("fuck", 10.1, 10.3), word("fuck", 30.1, 30.3)]
        self.dbs = {(20.0, 20.4): -25.0}                      # music still plays under b
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual((data["failed"], data["widened"]), (["a", "c"], ["a", "c"]))
        m = self.marks()
        self.assertEqual([m[i].get("full_mute") for i in "abc"], [True, None, None])

    def test_widen_once_then_flag(self):
        self.write_project(marks=[M("a", 10.0, 10.5), M("b", 20.0, 20.4)])
        self.words = [word("fuck", 10.1, 10.3)]
        first = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", first)  # valid: the rerun is asked by verify_picture
        self.assertEqual((first["rerun"], first["widened"], first["unsure"]), (True, ["a"], []))
        with self.assertRaises(cl.Rerun) as r:  # one rerun for both verify steps
            V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual((r.exception.from_step, r.exception.keys), ("draft", ["verify_mutes"]))
        m = self.marks()
        self.assertEqual((m["a"]["start"], m["a"]["end"]), (9.85, 10.65))
        self.assertEqual((m["b"]["start"], m["b"]["end"]), (20.0, 20.4))
        self.assertNotIn("unsure", m["a"])
        # the draft is made again (new N) and the word is still heard
        self.rerun_done("verify_mutes")
        self.set_draft(2)
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        m = self.marks()
        self.assertEqual((m["a"]["start"], m["a"]["end"]), (9.85, 10.65))  # not widened again
        self.assertIs(m["a"]["unsure"], True)
        self.assertEqual((data["attempt"], data["failed"], data["widened"], data["unsure"]),
                         (2, ["a"], ["a"], ["a"]))
        self.assertEqual(data["needs"], ["Swear still heard at 0:09"])
        self.assertIn("Swear still heard at 0:09", self.project()["job"]["needs"])
        s_marks = [x for x in self.project()["marks"] if x["mode"] == "S"]
        self.assertEqual(len(s_marks), 1)
        self.assertEqual((s_marks[0]["start"], s_marks[0]["end"], s_marks[0]["by"],
                          s_marks[0]["unsure"], s_marks[0]["note"]),
                         (9.85, 10.65, "claude", True, "swear may still be heard"))
        V.verify_mutes_impl(self.projdir, self.req)  # again (resume): no second S mark
        self.assertEqual(len([x for x in self.project()["marks"] if x["mode"] == "S"]), 1)

    def test_picture_hits_outside_cuts_only(self):
        # only blurs are checked: a cut is dimmed in the draft and never scanned
        self.write_project(marks=[
            {"id": "c1", "mode": "C", "start": 50.0, "end": 80.0, "by": "claude"},
            B("b1", 100.0, 105.0, by="ed"), B("b2", 200.0, 204.0)])
        self.hits = [60.0, 60.5, 61.0,      # inside the cut: ignored
                     101.0, 101.5,          # two samples in a row inside b1
                     202.0]                 # one sample only inside b2
        data = V.verify_picture_impl(self.projdir, self.req)
        self.record("verify_picture", data)
        scan = [c for c in self.calls if c[0] == "scan"]
        self.assertEqual(len(scan), 1)
        self.assertEqual(scan[0][2], [[100.0, 105.0], [200.0, 204.0]])
        self.assertEqual(scan[0][1], "/videos/out/drafts/" + self.draft["name"])
        self.assertEqual(scan[0][3], 12)  # every 0.5 s at 23.976 fps
        self.assertEqual(data["flagged"], [{"id": "b1", "t": 101.0}])
        self.assertEqual(data["fixed"], [])  # Ed's mark: flag only, never patched
        self.assertFalse([c for c in self.calls if c[0] == "fixscan"])
        self.assertEqual(data["needs"], ["Blur may miss at 1:41"])
        m = self.marks()
        self.assertIs(m["b1"]["unsure"], True)
        self.assertEqual((m["b1"]["start"], m["b1"]["end"], m["b1"]["pts"]), (100.0, 105.0, []))
        self.assertNotIn("unsure", m["b2"])
        self.assertNotIn("unsure", m["c1"])

    def test_report_deletes_frame_images_in_scratch(self):
        # M3: contact sheets and frames never outlive the job (Ed never wants frames kept)
        scratch = os.path.join(self.projdir, "scratch")
        os.makedirs(os.path.join(scratch, "blurfix", "b1"))
        files = {n: os.path.join(scratch, n) for n in ("c001-coarse.jpg", "review-b01.json")}
        files["deep"] = os.path.join(scratch, "blurfix", "b1", "orig-000101.000.jpg")
        for f in files.values():
            open(f, "w").close()
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": []})
        self.record("report", V.report_impl(self.projdir, self.req))
        self.assertFalse(os.path.exists(files["c001-coarse.jpg"]))
        self.assertFalse(os.path.exists(files["deep"]))
        self.assertTrue(os.path.exists(files["review-b01.json"]))

    def test_not_done_lines_first_in_report(self):
        nd1 = "NOT DONE: parents-guide check, no guide lists this film; scene list is from the detectors only."
        nd2 = "NOT DONE: sex-sound scan, no hearing-impaired captions found (tried: yts-subs). Add a .srt with [sound] notes next to the movie and press Retry to run it."
        self.write_project(marks=[], job={"state": "running", "needs": ["subs: pick a subtitle", nd2]})
        cl.record(self.projdir, loose(STEP["guides"]), {"ok": True, "needs": [nd1]})
        cl.record(self.projdir, loose(STEP["blur"]), {"ok": True, "needs": ["blur at 1:40: draw the blur"]})
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": ["Swear still heard at 0:10"]})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 0, "fixed": [],
                                       "flagged": [], "needs": []})
        data = V.report_impl(self.projdir, self.req)
        self.assertEqual(data["needs"][:2], [nd1, nd2])
        self.assertEqual(data["needs"][2:], ["blur at 1:40: draw the blur", "Swear still heard at 0:10",
                                              "subs: pick a subtitle"])
        self.assertEqual(self.project()["job"]["state"], "queued")

    def test_report_lists_needs(self):
        self.write_project(marks=[M("a", 10.0, 10.5), B("b1", 100.0, 105.0),
                                  {"id": "c1", "mode": "C", "start": 50.0, "end": 80.0,
                                   "by": "ed"}],
                           job={"state": "running", "needs": ["subs: pick a subtitle"]})
        cl.record(self.projdir, loose(STEP["guides"]),
                  {"ok": True, "needs": ["no parents guide lists this film"]})
        cl.record(self.projdir, loose(STEP["blur"]),
                  {"ok": True, "needs": ["blur at 1:40: draw the blur", "subs: pick a subtitle"]})
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 2,
                                     "checked": 1, "passed": 0, "failed": ["a"],
                                     "widened": ["a"], "unsure": ["a"],
                                     "results": [{"id": "a", "start": 10.0, "end": 10.5,
                                                  "heard": ["fuck"], "db": None, "ok": False}],
                                     "needs": ["Swear still heard at 0:10"]})
        self.record("verify_picture", {"ok": True, "checked": 1, "step": 12, "fixed": [],
                                       "flagged": [], "needs": []})
        rev = self.project()["rev"]
        data = V.report_impl(self.projdir, self.req)
        self.record("report", data)
        self.assertEqual(data["needs"], ["no parents guide lists this film",
                                         "blur at 1:40: draw the blur", "subs: pick a subtitle",
                                         "Swear still heard at 0:10"])
        proj = self.project()
        self.assertEqual(sorted(proj["job"]["needs"]), sorted(data["needs"]))
        self.assertEqual(proj["job"]["state"], "queued")
        self.assertEqual(proj["rev"], rev)
        self.assertEqual(data["counts"], {"B": 1, "C": 1, "M": 1})
        self.assertIn("4 needs", proj["job"]["log"][-2])
        self.assertIn("M 1", proj["job"]["log"][-2])
        d = proj["drafts"]
        self.assertEqual(len(d), 1)
        self.assertEqual((d[0]["name"], d[0]["n"], d[0]["path"], d[0]["file"], d[0]["from_rev"]),
                         (self.draft["name"], 1, self.draft["draft"],
                          "/videos/out/drafts/" + self.draft["name"], 4))
        self.assertRegex(d[0]["made_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


# ---- verify_mutes ----

class VerifyMutesTest(Base):
    def test_all_silent_passes_without_rerun(self):
        self.write_project(marks=[M("a", 10.0, 10.5), M("b", 10.6, 11.0)])
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertEqual((data["checked"], data["passed"], data["failed"], data["attempt"]),
                         (2, 2, [], 1))
        whisper = [c for c in self.calls if c[0] == "whisper"]
        self.assertEqual(whisper[0][2], [[9.5, 11.5]])  # +-0.5 s, overlapping windows merged
        self.assertEqual(whisper[0][1], "/videos/out/drafts/" + self.draft["name"])
        rms = [c for c in self.calls if c[0] == "rms"]
        self.assertEqual(rms[0][2], [[10.0, 10.5], [10.6, 11.0]])

    def test_repeats_get_one_result_each(self):
        # "fuck, fuck": two mutes side by side, each its own result
        self.write_project(marks=[M("a", 10.0, 10.3), M("b", 10.35, 10.7)])
        self.words = [word("fuck,", 10.4, 10.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual([r["id"] for r in data["results"]], ["a", "b"])
        self.assertEqual(data["widened"], ["b"])
        m = self.marks()
        self.assertEqual((m["a"]["start"], m["b"]["start"]), (10.0, 10.2))  # only b widened

    def test_low_probability_and_unrelated_words_pass(self):
        self.write_project(marks=[M("a", 10.0, 10.5), M("b", 20.0, 20.5)])
        self.words = [word("fuck", 10.1, 10.3, p=0.2), word("class", 20.1, 20.4),
                      word("fuck", 30.0, 30.3)]  # heard, but outside every mute
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual(data["failed"], [])

    def test_no_ticked_words_checks_loudness_only(self):
        prof = projects.defaults()
        for c in prof["words"].values():
            for w in c.get("words", {}):
                c["words"][w] = False
        self.write_project(marks=[M("a", 10.0, 10.5)], filters=prof)
        self.words = [word("fuck", 10.1, 10.3)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual(data["failed"], [])
        self.assertFalse([c for c in self.calls if c[0] == "whisper"])
        self.assertTrue([c for c in self.calls if c[0] == "rms"])

    def test_no_mutes_is_valid_and_runs_nothing(self):
        self.write_project(marks=[B("b1", 1.0, 2.0)])
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertEqual(data["checked"], 0)
        self.assertEqual(self.calls, [])

    def test_ed_mute_is_flagged_not_widened(self):
        # ruling R30: Ed's (or touched) mutes are never widened; S mark + need at once,
        # and Ed's own mark keeps its state (no unsure)
        self.write_project(marks=[M("a", 10.0, 10.5, by="ed"),
                                  M("t", 20.0, 20.4, touched=True)])
        self.words = [word("fuck", 10.1, 10.3), word("shit", 20.1, 20.3)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertNotIn("rerun", data)
        self.assertEqual((data["widened"], data["unsure"]), ([], ["a", "t"]))
        m = self.marks()
        self.assertEqual((m["a"]["start"], m["a"]["end"]), (10.0, 10.5))
        self.assertNotIn("unsure", m["a"])
        self.assertNotIn("unsure", m["t"])
        s_marks = [x for x in self.project()["marks"] if x["mode"] == "S"]
        self.assertEqual(sorted(x["start"] for x in s_marks), [10.0, 20.0])
        self.assertEqual(data["needs"], ["Swear still heard at 0:10", "Swear still heard at 0:20"])

    def test_claude_mute_moved_by_ed_mid_step_is_not_widened(self):
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.words = [word("fuck", 10.1, 10.3)]
        real = projects.update_marks
        calls = []

        def moved(root, slug, fn):  # Ed saves a moved mark just before the widen
            calls.append(fn)

            def fn2(marks):
                for x in marks:
                    if x["id"] == "a" and len(calls) > 1:
                        x["start"] = 11.0
                return fn(marks)
            return real(root, slug, fn2)
        with mock.patch.object(projects, "update_marks", moved):
            V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual(self.marks()["a"]["start"], 11.0)

    def test_mixed_failures_widen_claude_flag_ed(self):
        self.write_project(marks=[M("a", 10.0, 10.5), M("e", 20.0, 20.4, by="ed")])
        self.words = [word("fuck", 10.1, 10.3), word("fuck", 20.1, 20.3)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertEqual((data["rerun"], data["widened"], data["unsure"]), (True, ["a"], ["e"]))

    def test_no_sound_needs_a_line(self):
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.no_audio = True
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertIn(V.NO_SOUND, data["needs"])
        self.assertFalse([c for c in self.calls if c[0] == "whisper"])

    def test_stopped_before_rerun_asks_again(self):
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.words = [word("fuck", 10.1, 10.3)]
        V.verify_mutes_impl(self.projdir, self.req)
        # restart: rerun not counted yet -> still a pending rerun, no second widen
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertIs(data["rerun"], True)
        self.assertEqual(self.marks()["a"]["start"], 9.85)

    def test_killed_before_widen_widens_on_resume(self):
        # repro A: state written, killed before the marks were widened
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.words = [word("fuck", 10.1, 10.3)]
        with mock.patch.object(V, "_widen_marks", side_effect=SystemExit(143)):
            with self.assertRaises(SystemExit):
                V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual(self.marks()["a"]["start"], 10.0)
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertIs(data["rerun"], True)
        self.assertEqual(self.marks()["a"]["start"], 9.85)

    def test_rerun_done_with_same_draft_name_checks_and_flags(self):
        # the draft was reused (same plan hash, same name): the key in reruns.json decides
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.words = [word("fuck", 10.1, 10.3)]
        V.verify_mutes_impl(self.projdir, self.req)
        self.rerun_done("verify_mutes")
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertNotIn("rerun", data)
        self.assertEqual(data["unsure"], ["a"])

    def test_id_less_mark_gets_an_id_and_is_checked(self):
        self.write_project(marks=[{"mode": "M", "start": 5.0, "end": 5.4, "by": "ed"}])
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual(data["checked"], 1)
        self.assertTrue(self.project()["marks"][0]["id"])

    def test_validator_wants_one_result_per_mute(self):
        res = [{"id": "a", "start": 1.0, "end": 2.0, "heard": [], "db": None, "ok": True}]
        good = {"ok": True, "attempt": 1, "checked": 1, "passed": 1, "failed": [],
                "widened": [], "unsure": [], "results": res, "needs": []}
        self.assertEqual(V.validate_verify_mutes(good, self.projdir), [])
        self.assertTrue(V.validate_verify_mutes(dict(good, results=res * 2, checked=2,
                                                     passed=2), self.projdir))
        bad = dict(res[0], ok=False)
        self.assertTrue(V.validate_verify_mutes(dict(good, results=[bad], passed=0),
                                                self.projdir))  # failed not listed

    def test_runner_widens_once_then_flags(self):
        """Through run_job: verify_mutes -> Rerun(draft) -> new draft N -> flagged, then done."""
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.words = [word("fuck", 10.1, 10.3)]
        steps = [s for s in cl.CLEAN_STEPS if s.id in ("draft", "verify_mutes",
                                                         "verify_picture")]
        n = [1]

        def draft_impl(projdir, req):
            n[0] += 1
            self.set_draft(n[0])
            return self.draft
        cl.register("draft", lambda d, p: [])
        os.rename(cl.out_path(self.projdir, STEP["draft"]),
                  cl.out_path(self.projdir, STEP["draft"]) + ".x")
        with mock.patch.object(runner, "_say"):
            out = runner.run_job(self.req, steps, {"draft": draft_impl,
                                                   "verify_mutes": V.verify_mutes_impl,
                                                   "verify_picture": V.verify_picture_impl},
                                 busy=lambda: None, ram_ok=lambda: True)
        self.assertEqual(out, "done")
        self.assertEqual(n[0], 3)  # drafted twice
        with open(cl.out_path(self.projdir, STEP["verify_mutes"])) as f:
            data = json.load(f)
        self.assertEqual((data["attempt"], data["unsure"]), (2, ["a"]))
        self.assertEqual(data["draft"], "Film (2001) - draft 3 (low-res).mp4")
        self.assertIs(self.marks()["a"]["unsure"], True)


class LooseSwearTest(Base):
    """Ruling R34: a swear placed from the subtitle only is listened for in the draft."""

    def words_rows(self, *rows):
        cl.record(self.projdir, loose(STEP["words"]), {"ok": True, "mutes": list(rows)})

    def est(self, wt, wend):
        return {"word": "shit", "form": "SHIT", "t": wt - 0.08, "end": wend + 0.12,
                "wt": wt, "wend": wend, "source": "subtitle-estimate", "unchecked": True,
                "hit": 0, "line": "SHIT.", "line_i": 0}

    def setUp(self):
        super().setUp()
        # the subtitle-estimate mute sits 12.6 s late, over nothing; the word is at 550.3
        self.write_project(marks=[M("e", 562.88, 564.68, unsure=True)])
        self.words_rows(self.est(550.4, 552.0))

    def test_estimate_windows_and_loose_swears(self):
        self.assertEqual(V.estimate_windows([self.est(550.4, 552.0),
                                             dict(self.est(1, 2), source="whisper")]),
                         [[548.4, 554.0]])
        m = [{"mode": "M", "start": 10.0, "end": 11.0}, {"mode": "C", "start": 20.0, "end": 30.0}]
        hits = [{"word": "shit", "form": "shit", "t0": t, "t1": t + 0.3, "p": 0.9}
                for t in (10.2, 25.0, 40.0, 40.1, 90.0)]
        self.assertEqual([h["t0"] for h in V.loose_swears(hits, m, [[0, 50]])], [40.0])

    def test_heard_but_unmuted_swear_gets_a_mute_and_one_rerun(self):
        self.words = [word("Shit.", 550.3, 550.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        whisper = [c for c in self.calls if c[0] == "whisper"]
        self.assertEqual(whisper[0][2], [[548.4, 554.0], [562.38, 565.18]])
        self.assertIs(data["rerun"], True)
        self.assertEqual(V.validate_verify_mutes(data, self.projdir), [])
        self.assertEqual(data["loose"], [{"start": 550.22, "end": 550.72}])
        self.assertEqual(len(data["added"]), 1)
        new = self.marks()[data["added"][0]]
        self.assertEqual((new["mode"], new["start"], new["end"], new["by"], new["unsure"],
                          new["reason"]), ("M", 550.22, 550.72, "claude", True, "Swear word: detector hit"))
        self.assertEqual(data["needs"], [])
        # resumed before the rerun: asks again, no second mark
        again = V.verify_mutes_impl(self.projdir, self.req)
        self.assertIs(again["rerun"], True)
        self.assertEqual(sum(1 for m in self.project()["marks"] if m["mode"] == "M"), 2)
        # the re-rendered draft is silent there: passes, nothing flagged
        self.rerun_done("verify_mutes")
        self.words = []
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertNotIn("rerun", data)
        self.assertEqual((data["checked"], data["failed"], data["needs"]), (2, [], []))

    def test_still_heard_after_rerun_flags(self):
        self.words = [word("Shit.", 550.3, 550.6)]
        first = V.verify_mutes_impl(self.projdir, self.req)
        self.rerun_done("verify_mutes")
        data = V.verify_mutes_impl(self.projdir, self.req)  # still heard inside the new mute
        self.record("verify_mutes", data)
        self.assertEqual(data["unsure"], first["added"])
        self.assertEqual(V.validate_verify_mutes(data, self.projdir), [])
        self.assertEqual(data["needs"], ["Swear still heard at 9:10"])
        s = [m for m in self.project()["marks"] if m["mode"] == "S"]
        self.assertEqual([(x["start"], x["end"]) for x in s], [(550.22, 550.72)])

    def test_heard_outside_when_rerun_used_flags_at_once(self):
        self.rerun_done("verify_mutes")  # the budget went on an earlier widen
        self.words = [word("Shit.", 550.3, 550.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.assertNotIn("rerun", data)
        self.assertEqual(data["added"], [])
        self.assertEqual(data["needs"], ["Swear still heard at 9:10"])
        s = [m for m in self.project()["marks"] if m["mode"] == "S"]
        self.assertEqual([(x["start"], x["end"], x["unsure"]) for x in s],
                         [(550.22, 550.72, True)])

    def test_validator_checks_loose_and_added(self):
        self.words = [word("Shit.", 550.3, 550.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertEqual(V.validate_verify_mutes(data, self.projdir), [])
        self.assertTrue(V.validate_verify_mutes(dict(data, loose=[{"start": 5.0}]),
                                                self.projdir))
        self.assertTrue(V.validate_verify_mutes(dict(data, loose=[{"start": 5, "end": 4}]),
                                                self.projdir))
        self.assertTrue(V.validate_verify_mutes(dict(data, added=["mnothere1"]),
                                                self.projdir))

    def test_ed_deletes_added_mute_after_record_next_step_moves_on(self):
        # I1: Ed deletes a false-hit mute the job added (during verify_picture); the recorded
        # verify_mutes stays done, the runner goes on to the next step (also on requeue)
        self.words = [word("Shit.", 550.3, 550.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        added = data["added"][0]
        proj = self.project()
        self.write_project(marks=[m for m in proj["marks"] if m["id"] != added])
        steps = [STEP["verify_mutes"], STEP["verify_picture"], STEP["report"]]
        self.assertEqual(cl.next_step(self.projdir, steps).id, "verify_picture")
        # the full check at record time still wants the added mutes in the marks
        self.assertTrue(V.validate_verify_mutes(data, self.projdir))

    def test_draft_and_report_stay_done_when_live_state_changes(self):
        # I1: a recorded draft/report is not re-run because the file or the project changed
        cl.record(self.projdir, loose(STEP["report"]),
                  {"ok": True, "draft": self.draft["name"], "counts": {}, "needs": []})
        os.unlink(self.draft["draft"])          # Ed removed the draft file
        self.write_project(marks=[], drafts=[])  # and the project lists no draft
        steps = [STEP["draft"], STEP["report"]]
        self.assertIsNone(cl.next_step(self.projdir, steps))
        self.assertTrue(STEP["draft"].validate(self.draft, self.projdir))  # full check
        self.assertTrue(STEP["draft"].validate_recorded(dict(self.draft, name="x.mp4"),
                                                        self.projdir))

    def test_missing_draft_on_resume_says_start_a_new_job(self):
        # re-review: the recorded draft step stays done (I1) but its file is gone
        os.unlink(self.draft["draft"])
        for impl in (V.verify_mutes_impl, V.verify_picture_impl):
            with self.assertRaises(cl.Invalid) as e:
                impl(self.projdir, self.req)
            self.assertIn("start a new job", str(e.exception))
        steps = [STEP["verify_mutes"]]
        self.assertEqual(runner.run_job(self.req, steps, {"verify_mutes": V.verify_mutes_impl},
                                        busy=lambda: None, ram_ok=lambda: True,
                                        sleep=lambda s: None), "needs you")
        self.assertIn("start a new job", self.project()["job"]["needs"][0])

    def test_added_skipped_for_a_mark_at_its_span_is_not_reported(self):
        # resumed: the state recorded an added mute, but an M mark already sits at its span
        self.write_project(marks=[M("e", 562.88, 564.68), M("z", 550.22, 550.72)])
        os.makedirs(os.path.join(self.projdir, "scratch"), exist_ok=True)
        with open(os.path.join(self.projdir, "scratch", V.STATE), "w") as f:
            json.dump({"widened": {}, "draft": self.draft["name"],
                       "added": [dict(V.loose_mute({"t0": 550.3, "t1": 550.6, "form": "Shit"}),
                                      id="mx")]}, f)
        self.assertEqual(V._add_mutes(self.root, self.slug,
                                      [{"id": "mx", "mode": "M", "start": 550.22,
                                        "end": 550.72}]), [])
        self.words = [word("Shit.", 550.3, 550.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertNotIn("mx", data["added"])
        self.assertNotIn("mx", self.marks())
        self.assertEqual(V.validate_verify_mutes(data, self.projdir), [])
        self.assertEqual(data["widened"], ["z"])  # the mark there is still heard: widened

    def test_inside_a_cut_is_not_loose(self):
        self.write_project(marks=[M("e", 562.88, 564.68),
                                  {"id": "c", "mode": "C", "start": 549.0, "end": 552.0,
                                   "by": "ed"}])
        self.words = [word("Shit.", 550.3, 550.6)]
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.assertNotIn("rerun", data)
        self.assertEqual((data["loose"], data["needs"]), ([], []))

    def test_report_leaves_out_a_cleared_need(self):
        need = "subtitles not time-matched (shift 0 used): check sound-scan and swear times"
        self.write_project(marks=[], job={"state": "running", "needs": [need]})
        cl.record(self.projdir, loose(STEP["subs"]), {"ok": True, "needs": [need]})
        cl.record(self.projdir, loose(STEP["words"]),
                  {"ok": True, "mutes": [], "needs": ["Swear at 9:10 not heard: check"],
                   "needs_cleared": [need]})
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": []})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 12, "fixed": [],
                                       "flagged": [], "needs": []})
        data = V.report_impl(self.projdir, self.req)
        self.assertEqual(data["needs"], ["Swear at 9:10 not heard: check"])
        self.assertNotIn(need, self.project()["job"]["needs"])

    def test_report_drops_left_in_needs_ed_marked_ok(self):
        ok_r, open_r = {"start": 51.0, "end": 51.5}, {"start": 142.0, "end": 142.5}
        ok_line, open_line = V.left_need(ok_r), V.left_need(open_r)
        marks = [dict(V.left_mark(ok_r), id="n1", status="ok"), dict(V.left_mark(open_r), id="n2")]
        self.write_project(marks=marks, job={"state": "running", "needs": [ok_line]})
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": []})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 12, "fixed": [],
                                       "flagged": [], "needs": [ok_line, open_line]})
        data = V.report_impl(self.projdir, self.req)
        self.assertEqual(data["needs"], [open_line])
        self.assertEqual(self.project()["job"]["needs"], [open_line])


# ---- verify_picture ----

class VerifyPictureTest(Base):
    def test_no_blurs_checks_no_blur(self):
        self.write_project(marks=[M("a", 1.0, 2.0)])
        data = V.verify_picture_impl(self.projdir, self.req)
        self.record("verify_picture", data)
        self.assertEqual((data["checked"], data["flagged"], data["left"]), (0, [], []))
        self.assertEqual({c[0] for c in self.calls}, {"rescan", "vit"})  # whole-draft rescan only

    def test_blur_flags_need_two_in_a_row(self):
        marks = [B("x", 0.0, 10.0), B("y", 20.0, 30.0)]
        self.assertEqual(V.blur_flags(marks, [1.0, 2.0, 3.0, 21.0, 21.5]),
                         [{"id": "y", "t": 21.0}])
        self.assertEqual(V.blur_flags(marks, [4.0, 4.5, 4.9]), [{"id": "x", "t": 4.0}])

    def test_output_is_times_only(self):
        self.write_project(marks=[B("b1", 100.0, 105.0, touched=True)])
        self.hits = [101.0, 101.5]
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(set(data), {"ok", "draft", "checked", "step", "fixed", "flagged",
                                     "cleared", "left", "needs", "summary"})
        self.assertEqual(set(data["flagged"][0]), {"id", "t"})

    def claude_miss(self):
        kf = {"t": 101.0, "id": 0, "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2, "a": 0}
        far = dict(kf, t=104.5)
        self.write_project(marks=[B("b1", 100.0, 105.0, pts=[kf, far])], rev=7)
        self.hits = [101.0, 101.5, 102.0]
        self.movie_boxes = [{"t": 101.2, "d": [{"c": "X", "s": 0.8, "b": [960, 540, 192, 108]}]},
                            {"t": 300.0, "d": [{"c": "X", "s": 0.8, "b": [0, 0, 10, 10]}]}]

    def test_claude_miss_is_patched_then_rerun(self):
        self.claude_miss()
        with self.assertRaises(cl.Rerun) as r:
            V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(r.exception.from_step, "draft")
        fix = [c for c in self.calls if c[0] == "fixscan"]
        self.assertEqual(fix[0][1], "/videos/in/movies/" + MOVIE)  # the original, not the draft
        self.assertEqual(fix[0][2], [[100.5, 102.5]])       # missed span +-0.5 s
        self.assertEqual(fix[0][3], 12)
        proj = self.project()
        self.assertEqual(proj["rev"], 8)  # one bump
        m = proj["marks"][0]
        self.assertEqual((m["start"], m["end"]), (99.7, 105.3))
        self.assertEqual([(q["t"], q["w"]) for q in m["pts"]], [(101.0, 0.25), (104.5, 0.2)])
        self.assertNotIn("unsure", m)
        # the new shapes live in their own mark over the missed span only, so they do not
        # hold over the whole parent mark in the draft
        add = proj["marks"][1]
        self.assertEqual((add["mode"], add["start"], add["end"], add["by"]),
                         ("B", 100.5, 102.5, "claude"))
        self.assertTrue(add["id"] and add["reason"] and add["conf"])
        self.assertIs(add["unsure"], True)
        # box 192x108 at (960, 540), pad 0.5 each side -> 0.2 x 0.2 of the frame, centred
        self.assertEqual(add["pts"], [{"t": 101.2, "id": 0, "x": 0.55, "y": 0.55, "w": 0.2,
                                       "h": 0.2, "a": 0}])
        frames = V.sd.blur_frames([add], 25.0)
        span = V.sd._frames(100.5, 102.5, 25.0)
        self.assertEqual((min(frames), max(frames)), (span[0], span[-1]))
        self.assertLess(max(frames), 103 * 25)  # nothing held to the parent's end (105.3 s)

    def test_second_miss_flags_without_patching_again(self):
        self.claude_miss()
        with self.assertRaises(cl.Rerun):
            V.verify_picture_impl(self.projdir, self.req)
        before = self.marks()["b1"]
        self.rerun_done("verify_picture")
        self.set_draft(2)
        self.hits = [101.0, 101.5]
        data = V.verify_picture_impl(self.projdir, self.req)
        self.record("verify_picture", data)
        self.assertEqual(data["fixed"], ["b1"])
        self.assertIn({"id": "b1", "t": 101.0}, data["flagged"])
        after = self.marks()["b1"]
        self.assertEqual((after["start"], after["end"], after["pts"]),
                         (before["start"], before["end"], before["pts"]))
        self.assertIs(after["unsure"], True)
        self.assertEqual(len([c for c in self.calls if c[0] == "fixscan"]), 1)

    def test_fixed_but_stopped_before_rerun_asks_again(self):
        self.claude_miss()
        with self.assertRaises(cl.Rerun):
            V.verify_picture_impl(self.projdir, self.req)
        start = self.marks()["b1"]["start"]
        with self.assertRaises(cl.Rerun):
            V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(self.marks()["b1"]["start"], start)  # not patched twice

    def test_claude_boxes_are_merged(self):
        self.claude_miss()
        self.claude([{"write": {"boxes": [{"t": 101.0, "x": 0.3, "y": 0.4, "w": 0.1, "h": 0.2},
                                          {"t": 101.0, "x": 0.7, "y": 0.4, "w": 0.1, "h": 0.2}]}}])
        with self.assertRaises(cl.Rerun):
            V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(self.asked(), ["boxes"])
        add = [x for x in self.project()["marks"] if x["id"] != "b1"][0]
        pts = add["pts"]
        self.assertEqual(sorted(q["id"] for q in pts), [0, 1, 2])  # detector 0, Claude 1, 2
        claude = sorted((q["id"], q["x"]) for q in pts if q["id"] >= 1)
        self.assertEqual(claude, [(1, 0.3), (2, 0.7)])
        frames = [c for c in self.calls if c[0] == "frames"]
        self.assertEqual([(c[1], c[2]) for c in frames],
                         [("/videos/in/movies/" + MOVIE, "orig"),
                          ("/videos/out/drafts/" + self.draft["name"], "draft")])
        self.assertEqual(frames[0][3], [100.5, 101.0, 101.5, 102.0, 102.5])
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "scratch", "blurfix")))

    def test_claude_boxes_failure_keeps_detector_fix(self):
        self.claude_miss()
        self.claude([{"write": "I see a blur"}])
        with self.assertRaises(cl.Rerun):
            V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(sorted(q["id"] for q in self.marks()["b1"]["pts"]), [0, 0])
        add = [x for x in self.project()["marks"] if x["id"] != "b1"][0]
        self.assertEqual([q["id"] for q in add["pts"]], [0])  # detector box only

    def test_claude_says_clean_no_flag(self):
        self.write_project(marks=[B("b1", 100.0, 105.0, by="ed")])
        self.hits = [101.0, 101.5]
        self.claude([{"write": {"still_shows": []}}])
        data = V.verify_picture_impl(self.projdir, self.req)
        self.record("verify_picture", data)
        self.assertEqual((data["flagged"], data["cleared"], data["needs"]), ([], 1, []))
        self.assertNotIn("unsure", self.marks()["b1"])
        self.assertEqual(self.asked(), ["still_shows"])
        frames = [c for c in self.calls if c[0] == "frames"]
        self.assertEqual({c[2] for c in frames}, {"draft"})  # draft frames only
        self.assertFalse(os.path.exists(os.path.join(self.projdir, "scratch", "blurfix")))

    def test_claude_failure_flags(self):
        self.write_project(marks=[B("b1", 100.0, 105.0, by="ed")])
        self.hits = [101.0, 101.5]
        self.claude([{"stdout": "no file written"}])
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(data["flagged"], [{"id": "b1", "t": 101.0}])
        self.assertIs(self.marks()["b1"]["unsure"], True)

    def test_claude_out_of_range_answer_flags(self):
        self.write_project(marks=[B("b1", 100.0, 105.0, by="ed")])
        self.hits = [101.0, 101.5]
        self.claude([{"write": {"still_shows": [400.0]}}])
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(data["flagged"], [{"id": "b1", "t": 101.0}])

    def test_blurfix_answer_checks(self):
        from jobrun import claude_step as cs
        ok = {"boxes": [{"t": 99.6, "x": 0.5, "y": 0.5, "w": 1.0, "h": 0.1}]}
        self.assertEqual(cs.check_blurfix_boxes(ok, 100.0, 105.0), [])
        self.assertEqual(cs.check_blurfix_boxes({"boxes": []}, 100.0, 105.0), [])
        for bad in ({"t": 99.4, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1},
                    {"t": 101, "x": 1.2, "y": 0.5, "w": 0.1, "h": 0.1},
                    {"t": 101, "x": 0.5, "y": 0.5, "w": 0.0, "h": 0.1},
                    {"t": 101, "x": 0.5, "y": 0.5, "w": 0.1}):
            self.assertTrue(cs.check_blurfix_boxes({"boxes": [bad]}, 100.0, 105.0), bad)
        self.assertTrue(cs.check_blurfix_boxes({"boxes": ok["boxes"] * 41}, 100.0, 105.0))
        self.assertTrue(cs.check_blurfix_boxes("prose", 100.0, 105.0))
        self.assertEqual(cs.check_blurfix_still({"still_shows": [101.5]}, 100.0, 105.0), [])
        self.assertTrue(cs.check_blurfix_still({"still_shows": [106.0]}, 100.0, 105.0))
        self.assertTrue(cs.check_blurfix_still({"still_shows": "none"}, 100.0, 105.0))

    def test_runner_fixes_once_then_flags(self):
        self.claude_miss()
        steps = [s for s in cl.CLEAN_STEPS if s.id in ("draft", "verify_picture")]
        n = [1]

        def draft_impl(projdir, req):
            n[0] += 1
            self.set_draft(n[0])
            return self.draft
        cl.register("draft", lambda d, p: [])
        os.rename(cl.out_path(self.projdir, STEP["draft"]),
                  cl.out_path(self.projdir, STEP["draft"]) + ".x")
        with mock.patch.object(runner, "_say"):
            out = runner.run_job(self.req, steps, {"draft": draft_impl,
                                                   "verify_picture": V.verify_picture_impl},
                                 busy=lambda: None, ram_ok=lambda: True)
        self.assertEqual(out, "done")
        self.assertEqual(n[0], 3)
        self.assertIs(self.marks()["b1"]["unsure"], True)

    def test_container_calls_use_the_draft(self):
        seen = []

        def cached_run(projdir, name, want, argv, timeout, script, out, check, **kw):
            seen.append((name, want, argv, script))
            return ({"hits": [{"t": 1.5, "d": [{"b": [1, 2, 3, 4]}]}]} if script == "nude_scan.py"
                    else [{"db": None}])
        draft = "/videos/out/drafts/d.mp4"
        with mock.patch.object(V.sd, "_cached_run", cached_run):
            self.assertEqual(REAL["picture_hits"](self.projdir, draft, [[1.0, 2.0]], 12), [1.5])
            self.assertEqual(REAL["loudness"](self.projdir, draft, [[1.0, 1.4]]), ([None], False))
            self.assertEqual(REAL["movie_hits"](self.projdir, "/videos/in/f.mkv", [[1.0, 2.0]],
                                                12)[0]["d"][0]["b"], [1, 2, 3, 4])
        (n1, w1, a1, s1), (n2, w2, a2, s2), (n3, w3, a3, s3) = seen
        self.assertNotEqual(n1, n3)  # draft scan and original scan cached apart
        self.assertIn("/videos/in/f.mkv", a3)
        self.assertEqual(a1[:6], ["docker", "exec", "video-editor", "nice", "-n", "19"])
        self.assertEqual(a1[-2:], ["12", "0.25"])
        self.assertIn(draft, a1)
        self.assertEqual(w1, {"movie": draft, "ranges": [[1.0, 2.0]], "step": 12})
        self.assertEqual(a2[:6], ["docker", "exec", "video-editor", "nice", "-n", "19"])
        self.assertEqual((a2[7], a2[8], s2), (V.VERIFY_SCRIPT, draft, "verify_draft.py"))


class RescanTest(Base):
    """Whole-draft rescan outside C and B ranges (brief, ruling R29)."""

    def setUp(self):
        super().setUp()
        self.write_project(marks=[
            {"id": "c1", "mode": "C", "start": 50.0, "end": 80.0, "by": "claude"},
            B("b1", 100.0, 105.0, by="ed"), M("m1", 300.0, 300.4)], rev=6)

    def test_hits_left_in_become_N_marks(self):
        self.rescan = [60.0, 400.0, 400.5, 401.0, 103.0]   # 60 in the cut, 103 in the blur
        self.vit = [(401.5, 0.7), (402.0, 0.9), (900.0, 0.59), (70.0, 0.99), (2000.0, 0.6)]
        data = V.verify_picture_impl(self.projdir, self.req)
        self.record("verify_picture", data)
        rescan = [c for c in self.calls if c[0] == "rescan"]
        self.assertEqual(rescan[0][2], [[0.0, 50.0], [80.0, 100.0], [105.0, 5400.0]])
        self.assertEqual(rescan[0][1], "/videos/out/drafts/" + self.draft["name"])
        self.assertEqual(data["left"], [{"start": 400.0, "end": 402.5},
                                        {"start": 2000.0, "end": 2000.5}])
        n = [x for x in self.project()["marks"] if x["mode"] == "N"]
        self.assertEqual([(x["start"], x["end"], x["by"], x["unsure"], x["note"]) for x in n],
                         [(400.0, 402.5, "claude", True, "possible nudity left in, check"),
                          (2000.0, 2000.5, "claude", True, "possible nudity left in, check")])
        self.assertTrue(all(x["id"] and x["reason"] and x["conf"] for x in n))
        self.assertEqual(self.project()["rev"], 7)  # one locked write for all of them
        self.assertEqual(data["needs"], ["Possible nudity left in 6:40–6:42: check",
                                         "Possible nudity left in at 33:20: check"])
        self.assertEqual(self.asked(), [])  # no Claude check, no fix for these
        self.assertFalse([c for c in self.calls if c[0] in ("fixscan", "frames")])

    def test_rescan_twice_adds_no_duplicates(self):
        self.rescan = [400.0, 400.5]
        V.verify_picture_impl(self.projdir, self.req)
        rev = self.project()["rev"]
        V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(len([x for x in self.project()["marks"] if x["mode"] == "N"]), 1)
        self.assertEqual(self.project()["rev"], rev)

    def test_hit_ranges_merge_within_five_seconds(self):
        self.assertEqual(V.hit_ranges([5.0, 6.0, 7.5, 3.0, 12.5, 18.0], 100.0),
                         [{"start": 3.0, "end": 13.0}, {"start": 18.0, "end": 18.5}])
        self.assertEqual(V.outside([[0.0, 10.0], [20.0, 30.0]], 30.0), [[10.0, 20.0]])


class ChangedSpansTest(unittest.TestCase):
    def test_changed_spans_detects_move_add_delete(self):
        old = [B("b1", 100.0, 105.0), {"id": "c1", "mode": "C", "start": 50.0, "end": 60.0},
               {"id": "p1", "mode": "P", "start": 300.0, "end": 310.0, "pts": []}]
        new = [B("b1", 200.0, 205.0), {"id": "c2", "mode": "C", "start": 0.0, "end": 1.0},
               {"id": "p1", "mode": "P", "start": 300.0, "end": 310.0, "pts": []}]
        self.assertEqual(V.changed_spans(old, new),
                         [[0.0, 3.0], [48.0, 62.0], [98.0, 107.0], [198.0, 207.0]])
        self.assertEqual(V.changed_spans(old, old), [])
        self.assertEqual(V.changed_spans([], []), [])

    def test_changed_spans_sees_pts_shape_style_and_pad(self):
        old = [B("b1", 100.0, 105.0, pts=[{"t": 100.0, "w": 0.1}], shape="oval")]
        for edit in ({"pts": [{"t": 100.0, "w": 0.2}]}, {"shape": "box"}, {"style": "pixel"},
                     {"mode": "C"}):
            new = [dict(old[0], **edit)]
            self.assertEqual(V.changed_spans(old, new), [[98.0, 107.0]], edit)
        self.assertEqual(V.changed_spans([], old, pad=0.5), [[99.5, 105.5]])
        # touching padded spans merge
        two = [B("x", 10.0, 11.0), B("y", 14.0, 15.0)]
        self.assertEqual(V.changed_spans([], two), [[8.0, 17.0]])

    def test_changed_spans_ignores_mutes_and_notes(self):
        old = [B("b1", 100.0, 105.0, reason="Blur: short", note="a"), M("m1", 10.0, 11.0)]
        new = [B("b1", 100.0, 105.0, reason="Blur: detector hit", note="b", unsure=True,
                 conf=0.2, by="ed"), M("m1", 12.0, 13.0),
               M("m2", 40.0, 41.0), {"id": "n1", "mode": "S", "start": 5.0, "end": 6.0,
                                      "status": "open"},
               {"id": "n2", "mode": "N", "start": 7.0, "end": 8.0}]
        self.assertEqual(V.changed_spans(old, new), [])


class RescanCacheTest(Base):
    """Ed 2026-12-15: Send notes rescans only the parts whose marks changed."""
    kind = "notes"

    def setUp(self):
        super().setUp()
        self.vin = os.path.join(self._tmp.name, "in")
        os.makedirs(self.vin)
        self.movie_file = os.path.join(self.vin, MOVIE)
        with open(self.movie_file, "wb") as f:
            f.write(b"x" * 10)
        p = mock.patch.object(V.ss, "IN_DIR", self.vin)
        p.start()
        self.addCleanup(p.stop)
        self.cut = {"id": "c1", "mode": "C", "start": 50.0, "end": 80.0, "by": "claude"}
        self.marks = [self.cut, B("b1", 100.0, 105.0, by="ed"), M("m1", 300.0, 300.4)]
        self.write_project(marks=self.marks, rev=6)
        self.cache = os.path.join(self.root, self.slug, "rescan.json")
        self.built_from(self.marks)

    def built_from(self, marks):
        """The draft step's record of the marks it was built from."""
        self.draft = dict(self.draft, pic_marks=V._picture_marks(marks))
        cl.record(self.projdir, loose(self.steps()["draft"]), self.draft)

    def run_notes(self, marks=None, hits=(), vit=(), built=None):
        if marks is not None:
            self.write_project(marks=marks, rev=7)
        self.built_from(self.project()["marks"] if built is None else built)
        self.rescan, self.vit = list(hits), list(vit)
        self.calls.clear()
        data = V.verify_picture_impl(self.projdir, self.req)
        self.record("verify_picture", data)
        return data

    def scans(self, name="rescan"):
        return [c[2] for c in self.calls if c[0] == name]

    def first_run(self):
        self.run_notes(hits=[400.0, 400.5, 900.0], vit=[(2000.0, 0.7)])

    def test_first_run_scans_whole_and_writes_cache(self):
        self.first_run()
        self.assertEqual(self.scans(), [[[0.0, 50.0], [80.0, 100.0], [105.0, 5400.0]]])
        with open(self.cache) as f:
            c = json.load(f)
        self.assertEqual((c["movie"], c["size"]), (MOVIE, 10))
        self.assertEqual(c["mtime"], os.stat(self.movie_file).st_mtime)
        self.assertEqual([m["id"] for m in c["marks"]], ["c1", "b1"])
        self.assertEqual(c["hits"], [400.0, 400.5, 900.0, 2000.0])

    def test_notes_rescan_scans_only_changed(self):
        self.first_run()
        moved = [self.cut, B("b1", 200.0, 205.0, by="ed"), M("m1", 300.0, 300.4)]
        self.run_notes(moved)
        want = [[98.0, 107.0], [198.0, 200.0], [205.0, 207.0]]  # the blur itself is excluded
        self.assertEqual(self.scans(), [want])
        self.assertEqual(self.scans("vit"), [want])
        with open(self.cache) as f:
            self.assertEqual(json.load(f)["marks"][1]["start"], 200.0)

    def test_notes_rescan_reuses_cached_hits_outside(self):
        self.first_run()
        moved = [self.cut, B("b1", 200.0, 205.0, by="ed")]
        data = self.run_notes(moved, hits=[101.0])
        self.assertEqual(data["left"], [{"start": 101.0, "end": 101.5},
                                        {"start": 400.0, "end": 401.0},
                                        {"start": 900.0, "end": 900.5},
                                        {"start": 2000.0, "end": 2000.5}])
        with open(self.cache) as f:
            self.assertEqual(json.load(f)["hits"], [101.0, 400.0, 400.5, 900.0, 2000.0])

    def test_hits_inside_new_cut_dropped(self):
        self.first_run()
        marks = self.marks + [{"id": "c2", "mode": "C", "start": 890.0, "end": 910.0,
                               "by": "ed"}]
        data = self.run_notes(marks)
        self.assertEqual(self.scans(), [[[888.0, 890.0], [910.0, 912.0]]])
        self.assertEqual([r["start"] for r in data["left"]], [400.0, 2000.0])

    def test_removed_cut_is_rescanned(self):
        self.first_run()
        data = self.run_notes([self.marks[1]], hits=[60.0])
        self.assertEqual(self.scans(), [[[48.0, 82.0]]])
        self.assertEqual(data["left"][0], {"start": 60.0, "end": 60.5})

    def test_mute_only_change_scans_nothing(self):
        self.first_run()
        data = self.run_notes([self.cut, self.marks[1], M("m1", 310.0, 310.4)])
        self.assertEqual(self.scans(), [])
        self.assertEqual(self.scans("vit"), [])
        self.assertEqual([r["start"] for r in data["left"]], [400.0, 900.0, 2000.0])

    def test_edit_between_draft_and_verify_stays_unscanned_no_more(self):
        """Ed deletes a cut after the draft was built: the draft still had it dimmed, so the
        cache must not claim that range was scanned (review round 1)."""
        live = [self.marks[1], self.marks[2]]                    # the cut is gone
        self.run_notes(live, hits=[60.0], built=self.marks)      # the draft still has it
        self.assertEqual(self.scans(), [[[0.0, 50.0], [80.0, 100.0], [105.0, 5400.0]]])
        with open(self.cache) as f:
            self.assertEqual([m["id"] for m in json.load(f)["marks"]], ["c1", "b1"])
        data = self.run_notes(live, hits=[60.0])                 # next draft has no cut
        self.assertEqual(self.scans(), [[[48.0, 82.0]]])
        self.assertEqual(data["left"][0], {"start": 60.0, "end": 60.5})

    def test_draft_without_record_does_whole_rescan_and_no_cache(self):
        self.first_run()
        os.unlink(self.cache)
        self.draft.pop("pic_marks")
        cl.record(self.projdir, loose(self.steps()["draft"]), self.draft)
        self.rescan, self.vit = [], []
        self.calls.clear()
        V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(len(self.scans()), 1)
        self.assertFalse(os.path.exists(self.cache))

    def test_slivers_shorter_than_a_sample_are_not_sent_to_vit(self):
        self.first_run()
        marks = self.marks + [{"id": "c3", "mode": "C", "start": 700.0, "end": 700.2,
                               "by": "ed"}]
        self.run_notes(marks)
        self.assertEqual(self.scans("vit"), [[[698.0, 700.0], [700.2, 702.2]]])
        # nothing but slivers: vit is not called at all (never the whole film)
        self.assertEqual(V.long_enough([[1.0, 1.2], [3.0, 3.5]]), [[3.0, 3.5]])

    def test_cache_write_failure_never_fails_the_job(self):
        with mock.patch.object(V.ss, "_write_json", side_effect=TypeError("boom")):
            data = self.run_notes(hits=[400.0])
        self.assertEqual(data["left"][0]["start"], 400.0)

    def test_cache_mismatch_does_whole_rescan(self):
        whole = [[[0.0, 50.0], [80.0, 100.0], [105.0, 5400.0]]]
        self.first_run()
        os.utime(self.movie_file, (1, 1))               # a different mtime
        self.run_notes()
        self.assertEqual(self.scans(), whole)
        with open(self.movie_file, "ab") as f:          # a different size
            f.write(b"y")
        self.run_notes()
        self.assertEqual(self.scans(), whole)
        with open(self.cache, "w") as f:                # corrupt
            f.write("{nope")
        self.run_notes()
        self.assertEqual(self.scans(), whole)
        with open(self.cache, "w") as f:                # wrong shape
            json.dump({"movie": MOVIE, "size": 11, "mtime": 1, "marks": "x", "hits": [1]}, f)
        self.run_notes()
        self.assertEqual(self.scans(), whole)

    def test_clean_job_does_whole_rescan(self):
        self.first_run()
        proj = self.project()
        self.calls.clear()
        V._rescan(self.projdir, proj, "/d.mp4", 12, 5400.0, dict(self.req, kind="clean"))
        self.assertEqual(self.scans(), [[[0.0, 50.0], [80.0, 100.0], [105.0, 5400.0]]])

    def test_no_cache_without_movie_file_and_no_write_when_invalid(self):
        os.unlink(self.movie_file)
        self.first_run()
        self.assertFalse(os.path.exists(self.cache))
        with open(self.movie_file, "wb") as f:
            f.write(b"x" * 10)
        with mock.patch.object(V.cl, "_check", return_value=["bad"]):
            V.verify_picture_impl(self.projdir, self.req)
        self.assertFalse(os.path.exists(self.cache))


class RescanMergeTest(Base):
    """Ruling R36: rescan hits <= 5 s apart make one N mark and one need."""

    def setUp(self):
        super().setUp()
        self.write_project(marks=[M("m1", 300.0, 300.4)], rev=6)
        # 20 hit groups across 0:22-2:37, gaps of 4.5 s (the live run gave 20 N marks)
        self.rescan = [22.0 + 7.0 * i + d for i in range(20) for d in (0.0, 2.5)]
        self.rescan[-1] = 157.0

    def n_marks(self):
        return [x for x in self.project()["marks"] if x["mode"] == "N"]

    def test_twenty_nearby_hits_make_one_N_mark(self):
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(data["left"], [{"start": 22.0, "end": 157.5}])
        self.assertEqual([(x["start"], x["end"]) for x in self.n_marks()], [(22.0, 157.5)])
        self.assertEqual(data["needs"], ["Possible nudity left in 0:22–2:37: check"])

    def test_short_range_keeps_at_form(self):
        self.rescan = [400.0, 400.5]
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(data["needs"], ["Possible nudity left in at 6:40: check"])

    def test_merged_range_over_old_small_N_marks_adds_none(self):
        olds = [dict(id="n%d" % i, mode="N", start=22.0 + 7.0 * i, end=23.0 + 7.0 * i,
                     by="claude", unsure=True) for i in range(3)]
        self.write_project(marks=[M("m1", 300.0, 300.4)] + olds, rev=6)
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(len(self.n_marks()), 3)
        self.assertEqual(self.project()["rev"], 6)
        self.assertEqual(data["needs"], ["Possible nudity left in 0:22–2:37: check"])

    def test_deleted_merged_mark_not_raised_again(self):
        V.verify_picture_impl(self.projdir, self.req)
        projects.update_marks(self.root, self.slug,
                              lambda ms: [m for m in ms if m["mode"] != "N"])
        self.rescan = [40.0, 41.0, 90.0]   # inside the range Ed deleted
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(self.n_marks(), [])
        self.assertEqual(data["needs"], [])


class CombinedRerunTest(Base):
    def test_mutes_and_blur_fix_share_one_rerun(self):
        kf = {"t": 101.0, "id": 0, "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2, "a": 0}
        self.write_project(marks=[M("a", 10.0, 10.5), B("b1", 100.0, 105.0, pts=[kf])])
        self.words = [word("fuck", 10.1, 10.3)]
        self.hits = [101.0, 101.5]
        steps = [s for s in cl.CLEAN_STEPS if s.id in ("draft", "verify_mutes",
                                                         "verify_picture")]
        n = [1]

        def draft_impl(projdir, req):
            n[0] += 1
            self.set_draft(n[0])
            return self.draft
        cl.register("draft", lambda d, p: [])
        os.rename(cl.out_path(self.projdir, STEP["draft"]),
                  cl.out_path(self.projdir, STEP["draft"]) + ".x")
        with mock.patch.object(runner, "_say"):
            out = runner.run_job(self.req, steps, {"draft": draft_impl,
                                                   "verify_mutes": V.verify_mutes_impl,
                                                   "verify_picture": V.verify_picture_impl},
                                 busy=lambda: None, ram_ok=lambda: True)
        self.assertEqual(out, "done")
        self.assertEqual(n[0], 3)  # the first draft + ONE re-render for both
        with open(os.path.join(self.projdir, "steps", "reruns.json")) as f:
            self.assertEqual(json.load(f), {"verify_mutes": 1, "verify_picture": 1})
        m = self.marks()
        self.assertIs(m["a"]["unsure"], True)
        self.assertIs(m["b1"]["unsure"], True)
        self.assertEqual(m["b1"]["start"], 99.7)  # patched once


class SameNameDraftTest(Base):
    """The draft step reuses its file (same plan hash -> same name): reruns.json decides."""

    def run_steps(self):
        steps = [s for s in cl.CLEAN_STEPS if s.id in ("draft", "verify_mutes",
                                                         "verify_picture")]
        made = []

        def draft_impl(projdir, req):  # always the same draft back
            made.append(1)
            cl.record(projdir, loose(STEP["draft"]), self.draft)
            return self.draft
        cl.register("draft", lambda d, p: [])
        os.rename(cl.out_path(self.projdir, STEP["draft"]),
                  cl.out_path(self.projdir, STEP["draft"]) + ".x")
        with mock.patch.object(runner, "_say"):
            out = runner.run_job(self.req, steps, {"draft": draft_impl,
                                                   "verify_mutes": V.verify_mutes_impl,
                                                   "verify_picture": V.verify_picture_impl},
                                 busy=lambda: None, ram_ok=lambda: True)
        return out, len(made)

    def test_killed_before_widen_then_same_draft_finishes(self):
        # repro A: killed after the state write, before the widen
        self.write_project(marks=[M("a", 10.0, 10.5)])
        self.words = [word("fuck", 10.1, 10.3)]
        with mock.patch.object(V, "_widen_marks", side_effect=SystemExit(143)):
            with self.assertRaises(SystemExit):
                V.verify_mutes_impl(self.projdir, self.req)
        out, n = self.run_steps()
        self.assertEqual(out, "done")
        self.assertEqual(self.marks()["a"]["start"], 9.85)  # widened on resume
        self.assertIs(self.marks()["a"]["unsure"], True)

    def test_ed_touches_blur_during_fix_then_same_draft_finishes(self):
        # repro B: the fix is skipped (Ed touched the mark), the draft comes back unchanged
        self.write_project(marks=[B("b1", 100.0, 105.0, pts=[
            {"t": 101.0, "id": 0, "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2, "a": 0}])])
        self.hits = [101.0, 101.5]
        real = V._fix_blurs

        def touch_then_fix(*a, **kw):
            out = real(*a, **kw)
            projects.update_marks(self.root, self.slug, lambda ms: [
                dict(m, touched=True) for m in ms])
            return out
        with mock.patch.object(V, "_fix_blurs", touch_then_fix):
            out, n = self.run_steps()
        self.assertEqual(out, "done")
        self.assertEqual(n, 2)
        m = self.marks()
        self.assertEqual(m["b1"]["start"], 100.0)  # Ed's touch wins: not patched
        self.assertEqual(len(m), 1)                # and no extra blur added
        self.assertIs(m["b1"]["unsure"], True)


class CleanupTest(Base):
    def test_blurfix_left_over_is_deleted_at_start(self):
        old = os.path.join(self.projdir, "scratch", "blurfix", "b9")
        os.makedirs(old)
        open(os.path.join(old, "orig-0101.000.jpg"), "wb").close()
        seen = []
        real = V._verify_picture

        def spy(projdir, req):
            seen.append(os.path.exists(old))
            return real(projdir, req)
        with mock.patch.object(V, "_verify_picture", spy):
            V.verify_picture_impl(self.projdir, self.req)
        self.assertEqual(seen, [False])

    def test_failed_delete_is_logged(self):
        os.makedirs(os.path.join(self.projdir, "scratch", "blurfix", "b9"))
        with mock.patch.object(V.shutil, "rmtree", side_effect=OSError("busy")):
            V.verify_picture_impl(self.projdir, self.req)
        self.assertTrue(any("could not delete scratch/blurfix" in l
                            for l in self.project()["job"]["log"]))


class LeftRangesTest(Base):
    def setUp(self):
        super().setUp()
        self.write_project(marks=[{"id": "n1", "mode": "N", "start": 399.0, "end": 400.2,
                                   "by": "ed"}])

    def test_overlapping_N_mark_is_not_added_again(self):
        self.rescan = [400.0, 400.5, 900.0]
        data = V.verify_picture_impl(self.projdir, self.req)
        ns = [x for x in self.project()["marks"] if x["mode"] == "N"]
        self.assertEqual(sorted(x["start"] for x in ns), [399.0, 900.0])
        self.assertEqual(len(data["left"]), 2)  # both still need a look

    def test_range_ed_deleted_is_not_marked_again(self):
        self.rescan = [900.0]
        V.verify_picture_impl(self.projdir, self.req)
        projects.update_marks(self.root, self.slug, lambda ms: [
            m for m in ms if not (m["mode"] == "N" and m["start"] == 900.0)])  # Ed deletes it
        self.rescan = [900.0, 900.5]  # a later run finds it again, a little longer
        data = V.verify_picture_impl(self.projdir, self.req)
        self.assertFalse([x for x in self.project()["marks"] if x["start"] == 900.0])
        self.assertEqual(data["left"], [])
        self.assertEqual(data["needs"], [])


class DraftTimeTest(unittest.TestCase):
    """Draft time == movie time, so verify needs no t0 shift (draft.py render command)."""

    def test_video_offset_by_t0_audio_and_mutes_in_movie_time(self):
        import draft
        from jobrun import steps_draft as sd
        src = {"dur": 100.0, "w": 1920, "h": 1080, "fps": "25/1", "sar": "1:1",
               "start": 1.0, "vstart": 1.08}
        proj = {"title": "Film", "rev": 1, "marks": [{"mode": "M", "start": 5.0, "end": 5.5}]}
        plan = sd.build_plan(proj, "/videos/in/f.mkv", src, dict(sd.pan.FULL), "/x/r.json", "t")
        cmds = []

        class P:
            def __init__(self, argv, **kw):
                cmds.append(argv)
                self.stdout = mock.Mock(read=lambda n: b"")
                self.stdin = mock.Mock()

            def wait(self):
                return 0

            def kill(self):
                pass
        with mock.patch.object(draft, "_cv", lambda: (None, None)), \
                mock.patch.object(draft.subprocess, "Popen", P), \
                self.assertRaises(RuntimeError):
            draft.render(plan, "/tmp/never.mp4")
        enc = cmds[1]
        k = enc.index("-itsoffset")
        self.assertEqual(enc[k + 1:k + 4], ["0.080000", "-i", "-"])  # video starts at t0
        m = enc.index("/videos/in/f.mkv")
        self.assertNotIn("-itsoffset", enc[k + 2:m])  # the movie's audio is not shifted
        self.assertNotIn("-ss", enc)
        self.assertIn("(5.000-t)", enc[enc.index("-af") + 1])  # mutes at movie times


class VerifyDraftScriptTest(unittest.TestCase):
    def test_no_audio_stream_records_null_db(self):
        import verify_draft
        with tempfile.TemporaryDirectory() as d:
            rf, out = os.path.join(d, "r.json"), os.path.join(d, "o.json")
            with open(rf, "w") as f:
                json.dump([[1.0, 1.5], [2.0, 2.4]], f)
            res = mock.Mock(stdout="", returncode=0)
            with mock.patch.object(verify_draft.subprocess, "run", return_value=res), \
                    mock.patch.object(sys, "argv", ["verify_draft.py", "d.mp4", rf, out]), \
                    mock.patch("builtins.print"):
                verify_draft.main()
            with open(out) as f:
                self.assertEqual(json.load(f), [
                    {"t0": 1.0, "t1": 1.5, "db": None, "no_audio": True},
                    {"t0": 2.0, "t1": 2.4, "db": None, "no_audio": True}])


# ---- report ----

class ReportTest(Base):
    def setUp(self):
        super().setUp()
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": []})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 0, "fixed": [],
                                       "flagged": [], "needs": []})

    def test_report_twice_adds_one_draft(self):
        V.report_impl(self.projdir, self.req)
        data = V.report_impl(self.projdir, self.req)
        self.record("report", data)
        self.assertEqual(len(self.project()["drafts"]), 1)
        self.assertEqual(self.project()["job"]["state"], "queued")

    def test_next_draft_is_appended(self):
        self.write_project(drafts=[{"name": "Film (2001) - draft 0 (low-res).mp4", "n": 0}])
        V.report_impl(self.projdir, self.req)
        self.assertEqual([d["n"] for d in self.project()["drafts"]], [0, 1])

    def test_validator_rejects_pending_mutes(self):
        V.report_impl(self.projdir, self.req)
        data = {"ok": True, "draft": self.draft["name"], "counts": {}, "needs": []}
        self.assertEqual(V.validate_report(data, self.projdir), [])
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "rerun": True, "checked": 0, "passed": 0, "failed": [],
                                     "widened": ["a"], "unsure": [], "results": [],
                                     "needs": []})
        self.assertIn("verify_mutes still waits for its draft rerun",
                      V.validate_report(data, self.projdir))

    def test_validator_wants_draft_in_project(self):
        data = {"ok": True, "draft": self.draft["name"], "counts": {}, "needs": []}
        self.assertTrue(V.validate_report(data, self.projdir))
        V.report_impl(self.projdir, self.req)
        self.assertEqual(V.validate_report(data, self.projdir), [])


class OldDraftsTest(Base):
    """Ed 2026-12-15: a replaced draft is deleted when the job is ready."""
    NAME = "Film (2001) - draft %d (low-res).mp4"

    def setUp(self):
        super().setUp()
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": []})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 0, "fixed": [],
                                       "flagged": [], "needs": []})

    def make(self, n):
        path = os.path.join(self.drafts_dir, self.NAME % n)
        open(path, "wb").close()
        return path

    def entry(self, n, made_at=None):
        """A drafts[] record of the file on disk (made_at as add_draft stores it)."""
        return {"name": self.NAME % n, "n": n,
                "made_at": made_at or V._made(os.path.join(self.drafts_dir, self.NAME % n))}

    def old(self, entries, run=(), keep=3):
        return V.old_drafts({"drafts": entries}, list(run), self.NAME % keep,
                            "Film (2001)", self.drafts_dir)

    def paths(self, *ns):
        return [os.path.join(self.drafts_dir, self.NAME % n) for n in ns]

    def test_old_drafts_keeps_newest(self):
        for n in (1, 2, 3, 4):
            self.make(n)
        self.assertEqual(self.old([self.entry(n) for n in (1, 2, 3, 4)]), self.paths(1, 2))

    def test_old_drafts_only_this_title_pattern(self):
        self.make(2)
        other = os.path.join(self.drafts_dir, "Other Film - draft 1 (low-res).mp4")
        open(other, "wb").close()
        entries = [{"name": os.path.basename(other), "made_at": V._made(other)},
                   {"name": "Film (2001) - Clean.mp4", "made_at": "x"},
                   {"name": "../" + self.NAME % 1, "made_at": "x"},
                   self.entry(2)]
        self.assertEqual(self.old(entries), self.paths(2))

    def test_old_drafts_includes_same_run_rerun_drafts(self):
        self.make(2)
        self.assertEqual(self.old([], run=[self.entry(2)]), self.paths(2))

    def test_old_drafts_never_follows_a_link_out(self):
        outside = os.path.join(self._tmp.name, "precious.mp4")
        open(outside, "wb").close()
        os.symlink(outside, self.paths(0)[0])
        self.assertEqual(self.old([{"name": self.NAME % 0, "made_at": V._made(outside)}]), [])
        self.write_project(drafts=[{"name": self.NAME % 0, "n": 0,
                                    "made_at": V._made(outside)}])
        V.report_impl(self.projdir, self.req)
        self.assertTrue(os.path.exists(outside))
        self.assertTrue(os.path.islink(self.paths(0)[0]))

    def test_old_drafts_skips_a_file_that_is_not_the_recorded_one(self):
        # project A's old record "draft 2" must not take project B's live "draft 2"
        self.make(2)
        self.assertEqual(self.old([self.entry(2, made_at="2020-01-01T00:00:00Z")]), [])
        self.assertEqual(self.old([], run=[self.entry(2, made_at="2020-01-01T00:00:00Z")]), [])
        self.assertEqual(self.old([{"name": self.NAME % 2, "n": 2}]), [])  # no made_at at all

    def test_report_keeps_another_projects_reused_number(self):
        live_b = self.make(0)
        self.write_project(drafts=[{"name": self.NAME % 0, "n": 0,
                                    "made_at": "2020-01-01T00:00:00Z"}])
        V.report_impl(self.projdir, self.req)
        self.assertTrue(os.path.exists(live_b))
        self.assertFalse(self.project()["drafts"][0].get("deleted"))

    def test_report_deletes_old_drafts_and_records_them(self):
        old1 = self.make(0)
        other = os.path.join(self.drafts_dir, "Other Film - draft 1 (low-res).mp4")
        final = os.path.join(self.drafts_dir, "Film (2001) - Clean.mp4")
        for p in (other, final):
            open(p, "wb").close()
        self.write_project(drafts=[self.entry(0)])
        V.report_impl(self.projdir, self.req)
        self.assertFalse(os.path.exists(old1))
        for kept in (other, final, self.draft["draft"]):
            self.assertTrue(os.path.exists(kept), kept)
        proj = self.project()
        self.assertEqual([(d["n"], d.get("deleted", False)) for d in proj["drafts"]],
                         [(0, True), (1, False)])
        self.assertEqual(proj["job"]["log"][-1], "deleted 1 old draft")
        self.assertEqual(proj["rev"], 4)

    def test_report_twice_deletes_and_logs_once(self):
        self.make(0)
        self.write_project(drafts=[self.entry(0)])
        V.report_impl(self.projdir, self.req)
        log = list(self.project()["job"]["log"])
        V.report_impl(self.projdir, self.req)
        new = self.project()["job"]["log"][len(log):]
        self.assertFalse([l for l in new if "deleted" in l], new)
        self.assertEqual(len(self.project()["drafts"]), 2)

    def test_report_missing_old_file_is_recorded_without_a_log_line(self):
        self.write_project(drafts=[{"name": self.NAME % 0, "n": 0,
                                    "made_at": "2020-01-01T00:00:00Z"}])
        data = V.report_impl(self.projdir, self.req)
        self.assertTrue(data["ok"])
        self.assertTrue(self.project()["drafts"][0]["deleted"])
        self.assertFalse([l for l in self.project()["job"]["log"] if "old draft" in l])

    def test_report_skips_entries_already_deleted(self):
        path = self.make(0)
        self.write_project(drafts=[dict(self.entry(0), deleted=True)])
        V.report_impl(self.projdir, self.req)
        self.assertTrue(os.path.exists(path))

    def test_run_drafts_survive_two_reruns(self):
        steps = self.steps()
        names = []
        for n in (5, 6, 7):
            path = self.make(n)
            out = {"name": self.NAME % n, "draft": path, "n": n}
            sd.note_run_draft(self.projdir, out)
            names.append(self.NAME % n)
            cl.record(self.projdir, loose(steps["draft"]), dict(self.draft, **out))
            if n < 7:
                cl.reset_from(self.projdir, list(steps.values()), "draft")
        got = [d["name"] for d in V._run_drafts(self.projdir, self.kind)]
        self.assertEqual(got, names)

    def test_report_deletes_the_run_earlier_drafts(self):
        e5, e6 = self.make(5), self.make(6)
        for n in (5, 6):
            sd.note_run_draft(self.projdir, {"name": self.NAME % n,
                                              "draft": self.paths(n)[0], "n": n})
        self.set_draft(7)
        V.report_impl(self.projdir, self.req)
        self.assertFalse(os.path.exists(e5) or os.path.exists(e6))
        self.assertTrue(os.path.exists(self.paths(7)[0]))

    def test_run_drafts_without_a_draft_step(self):
        with mock.patch.object(V, "_steps", lambda kind: []):
            self.assertEqual(V._run_drafts(self.projdir, "render"), [])

    def test_a_failed_delete_does_not_fail_the_report(self):
        old1 = self.make(0)
        self.write_project(drafts=[self.entry(0)])
        real = os.unlink

        def unlink(path, *a, **k):
            if path == old1:
                raise PermissionError("no")
            return real(path, *a, **k)
        with mock.patch.object(V.os, "unlink", unlink):
            data = V.report_impl(self.projdir, self.req)
        self.assertTrue(data["ok"])
        self.assertTrue(os.path.exists(old1))
        self.assertIn("could not delete " + self.NAME % 0, self.project()["job"]["log"])
        self.assertFalse(self.project()["drafts"][0].get("deleted"))

    def test_hand_deleted_newest_then_reused_number_is_deleted_later(self):
        # Ed hand-deletes draft 1; the next job reuses number 1; a later job replaces it
        self.write_project(drafts=[{"name": self.NAME % 1, "n": 1,
                                    "made_at": "2020-01-01T00:00:00Z", "from_rev": 1}])
        V.report_impl(self.projdir, self.req)  # the file on disk is the new draft 1
        rec = self.project()["drafts"]
        self.assertEqual(len(rec), 1)
        self.assertEqual(rec[0]["made_at"], V._made(self.draft["draft"]))
        self.assertFalse(rec[0].get("deleted"))
        self.set_draft(2)
        V.report_impl(self.projdir, self.req)
        self.assertFalse(os.path.exists(self.paths(1)[0]))
        self.assertTrue(self.project()["drafts"][0]["deleted"])

    def test_report_deletes_only_when_ready(self):
        old1 = self.make(0)
        self.write_project(drafts=[self.entry(0)])
        os.unlink(self.draft["draft"])  # the report step fails before the job is ready
        with self.assertRaises(cl.Invalid):
            V.report_impl(self.projdir, self.req)
        self.assertTrue(os.path.exists(old1))
        self.assertNotEqual(self.project()["job"]["state"], "ready")


class NotesJobTest(Base):
    kind = "notes"

    def test_notes_job_reads_its_own_draft_step(self):
        self.write_project(marks=[M("a", 10.0, 10.5)])
        data = V.verify_mutes_impl(self.projdir, self.req)
        self.record("verify_mutes", data)
        self.record("verify_picture", V.verify_picture_impl(self.projdir, self.req))
        rep = V.report_impl(self.projdir, self.req)
        self.record("report", rep)
        self.assertEqual(rep["draft"], self.draft["name"])
        self.assertEqual(self.project()["job"]["state"], "ready")


class LuckyChainTest(Base):
    def _record_checks(self):
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": []})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 0, "fixed": [],
                                       "flagged": [], "needs": []})

    def queued(self):
        qd = os.path.join(self.root, "queue")
        return sorted(os.listdir(qd)) if os.path.isdir(qd) else []

    def test_clean_report_lucky_queues_lucky(self):
        self._record_checks()
        self.req.update({"lucky": True, "auto_render": True, "filters": {"a": 1}})
        data = V.report_impl(self.projdir, self.req)
        files = [f for f in self.queued() if f.endswith("-lucky.json")]
        self.assertEqual(len(files), 1)
        with open(os.path.join(self.root, "queue", files[0])) as f:
            body = json.load(f)
        self.assertEqual((body["kind"], body["slug"], body["movie"], body["filters"],
                          body["auto_render"]), ("lucky", self.slug, MOVIE, {"a": 1}, True))
        job = self.project()["job"]
        self.assertEqual((job["state"], job["step"]), ("queued", "report"))
        self.assertIn("lucky: Claude reviews next", job["log"])
        self.assertNotIn("ready", [job["state"]])
        self.assertTrue(data["ok"])
        self.assertEqual(len(self.project()["drafts"]), 1)   # everything else as now

    def test_clean_with_no_subs_still_chains_lucky(self):
        nd = "NOT DONE: sex-sound scan, no hearing-impaired captions found (tried: yts-subs, OpenSubtitles). Add a .srt with [sound] notes next to the movie and press Retry to run it."
        self._record_checks()
        self.write_project(job={"state": "running", "step": "", "log": [],
                                "needs": ["blur at 1:40: draw the blur", nd]})
        self.req.update({"mode": "lucky", "filters": {"a": 1}})
        data = V.report_impl(self.projdir, self.req)
        files = [f for f in self.queued() if f.endswith("-lucky.json")]
        self.assertEqual(len(files), 1)
        with open(os.path.join(self.root, "queue", files[0])) as f:
            self.assertTrue(json.load(f)["auto_render"])
        job = self.project()["job"]
        self.assertEqual((job["state"], job["step"]), ("queued", "report"))
        self.assertEqual(data["needs"][0], nd)

    def test_clean_report_lucky_twice_queues_once(self):
        self._record_checks()
        self.req["lucky"] = True
        V.report_impl(self.projdir, self.req)
        V.report_impl(self.projdir, self.req)
        self.assertEqual(len([f for f in self.queued() if f.endswith("-lucky.json")]), 1)

    def test_clean_report_always_chains_lucky_with_mode(self):
        for mode in ("normal", "quick", "lucky"):
            with self.subTest(mode=mode):
                self.setUp()
                self._record_checks()
                self.req["mode"] = mode
                V.report_impl(self.projdir, self.req)
                files = [x for x in self.queued() if x.endswith("-lucky.json")]
                self.assertEqual(len(files), 1)
                with open(os.path.join(self.root, "queue", files[0])) as fh:
                    body = json.load(fh)
                self.assertEqual(body["mode"], mode)
                self.assertIs(body["auto_render"], mode == "lucky")
                job = self.project()["job"]
                self.assertEqual((job["state"], job["step"]), ("queued", "report"))

    def test_clean_report_old_fields_map_to_mode(self):
        for fields, mode in (({"lucky": True, "auto_render": True}, "lucky"),
                             ({"lucky": True}, "quick"), ({}, "normal")):
            with self.subTest(fields=fields):
                self.setUp()
                self._record_checks()
                self.req.update(fields)
                V.report_impl(self.projdir, self.req)
                f = [x for x in self.queued() if x.endswith("-lucky.json")][0]
                with open(os.path.join(self.root, "queue", f)) as fh:
                    self.assertEqual(json.load(fh)["mode"], mode)

    def test_notes_report_ignores_lucky_flag(self):
        self.kind = "notes"
        self.req["kind"] = "notes"
        self.req["lucky"] = True
        self.set_draft(1)
        self._record_checks()
        V.report_impl(self.projdir, self.req)
        self.assertEqual([f for f in self.queued() if f.endswith("-lucky.json")], [])
        self.assertEqual(self.project()["job"]["state"], "ready")


class LuckyReportTest(Base):
    kind = "lucky"

    def test_lucky_report_keeps_not_done(self):
        nd = "NOT DONE: sex-sound scan, no hearing-impaired captions found (tried: yts-subs, OpenSubtitles). Add a .srt with [sound] notes next to the movie and press Retry to run it."
        self.record("lucky_review", {"ok": True, "items": 1, "ids": ["a"],
                                     "lines": ["Lucky: cut 1:05 kept"], "needs": [],
                                     "summary": "x"})
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": ["Swear still heard at 0:10"]})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 0, "fixed": [],
                                       "flagged": [], "needs": []})
        self.record("lucky_recheck", {"ok": True, "items": 0, "ids": [], "lines": [],
                                      "needs": [], "summary": "x"})
        self.write_project(job={"state": "running", "step": "", "log": [],
                                "needs": ["older need", nd]})  # the clean job's needs survive
        data = V.report_impl(self.projdir, self.req)
        self.assertEqual(data["needs"][0], nd)
        self.assertIn("older need", data["needs"])
        self.assertEqual(self.project()["job"]["needs"][0], nd)
        self.assertEqual(self.project()["job"]["state"], "ready")   # not "needs you"

    def test_lucky_report_lists_lucky_lines(self):
        self.record("lucky_review", {"ok": True, "items": 2, "ids": ["a", "b"],
                                     "lines": ["Lucky: cut 1:05 kept", "Lucky: flag at 2:00 unsure"],
                                     "needs": ["Lucky: flag at 2:00 unsure"], "summary": "x"})
        self.record("verify_mutes", {"ok": True, "draft": self.draft["name"], "attempt": 1,
                                     "checked": 0, "passed": 0, "failed": [], "widened": [],
                                     "unsure": [], "results": [], "needs": ["Swear still heard at 0:10"]})
        self.record("verify_picture", {"ok": True, "checked": 0, "step": 0, "fixed": [],
                                       "flagged": [], "needs": []})
        self.record("lucky_recheck", {"ok": True, "items": 1, "ids": ["c"],
                                      "lines": ["Lucky: recheck 3:00 removed"],
                                      "needs": [], "summary": "x"})
        self.write_project(job={"state": "running", "step": "", "log": [],
                                "needs": ["Lucky: flag at 2:00 unsure"]})  # add_needs already put it here
        data = V.report_impl(self.projdir, self.req)
        self.assertEqual(data["needs"], ["Lucky: cut 1:05 kept", "Lucky: flag at 2:00 unsure",
                                         "Swear still heard at 0:10", "Lucky: recheck 3:00 removed"])
        self.assertEqual(self.project()["job"]["state"], "ready")
        self.assertEqual([f for f in os.listdir(os.path.join(self.root, "queue"))
                          if f.endswith("-lucky.json")] if os.path.isdir(os.path.join(self.root, "queue")) else [], [])


class RegisterTest(Base):
    def test_runner_has_the_three_steps(self):
        for sid in ("verify_mutes", "verify_picture", "report"):
            self.assertIs(runner.IMPLS[sid], V.IMPLS[sid])
            self.assertIs(cl.VALIDATORS[sid], V.VALIDATORS[sid])


if __name__ == "__main__":
    unittest.main()
