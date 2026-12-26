import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "marker"))

from jobrun import checklist as cl  # noqa: E402
from jobrun import claude_step as cs  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_lucky  # noqa: E402
from jobrun import verify  # noqa: E402
import projects  # noqa: E402

from test_lucky import flag, leave, story  # noqa: E402

STEP = {s.id: s for s in cl.LUCKY_STEPS}
MOVIE = "Film (2001).mkv"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.root = os.path.join(self.work, "projects")
        self.slug = "film-2001"
        os.makedirs(os.path.join(self.root, self.slug))
        self.projdir = os.path.join(self.root, self.slug, "runs", "req1")
        os.makedirs(self.projdir)
        p = mock.patch.dict(os.environ, {"JOB_WORK": self.work})
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved)))
        runner._load_impls()
        self.req = {"kind": "lucky", "slug": self.slug, "movie": MOVIE, "root": self.root,
                    "projdir": self.projdir, "request_id": "req1", "mode": "lucky"}
        self.asked = []
        self.replies = {}      # id -> answer fields (default: keep as is)

    def put_marks(self, marks):
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump({"title": "Film (2001)", "slug": self.slug, "rev": 4, "marks": marks,
                       "job": {"state": "running", "step": "", "log": [], "needs": []}}, f)

    def marks(self):
        return projects.load(self.root, self.slug)["marks"]

    def fake_ask(self, prompt_name, inputs, out_file, timeout=1800, projdir=None):
        with open(inputs["batch_file"]) as f:
            items = json.load(f)["items"]
        self.asked.append((prompt_name, inputs, [i["id"] for i in items]))
        keep = {"flag": "ok", "leave_cut": "keep", "story_cut": "keep", "edges": "keep"}
        answers = [dict(self.replies.get(i["id"], {"decision": keep[i["kind"]]}), id=i["id"])
                   for i in items]
        with open(out_file, "w") as f:
            json.dump({"answers": answers}, f)
        return {"answers": answers}

    def run_step(self, sid, req=None):
        with mock.patch.object(cs, "ask", self.fake_ask):
            data = runner.IMPLS[sid](self.projdir, req or self.req)
        cl.record(self.projdir, STEP[sid], data)
        return data


class StepsTest(Base):
    def test_review_applies_answers(self):
        self.put_marks([flag("f", 10, 12), leave("l", 50, 60), story("s", 100, 130)])
        self.replies = {"f": {"decision": "cut", "unsure": True, "note": "dark"},
                        "l": {"decision": "remove"},
                        "s": {"decision": "split", "keep": [110, 120]}}
        data = self.run_step("lucky_review")
        self.assertEqual(data["items"], 3)
        self.assertEqual(data["summary"], "3 checked, 3 changed")
        self.assertTrue(all(l.startswith("Lucky: ") for l in data["lines"]))
        self.assertEqual(len(data["lines"]), 3)
        # only the unsure cut is a Needs line
        self.assertEqual(len(data["needs"]), 1)
        self.assertIn("unsure", data["needs"][0])
        ms = self.marks()
        self.assertNotIn("l", [m["id"] for m in ms])
        self.assertTrue(any(m.get("unsure") for m in ms))
        self.assertEqual(len([m for m in ms if m["mode"] == "C" and m["start"] >= 100]), 2)
        self.assertEqual(self.asked[0][0], "lucky")
        self.assertEqual(self.asked[0][1]["recheck"], "no")
        self.assertIn("Film (2001).mkv", self.asked[0][1]["movie"])
        self.assertIn("lucky", [n for n in projects.load(self.root, self.slug)["job"]["needs"]
                                if "unsure" in n][0].lower())

    def test_empty_items_asks_nothing(self):
        self.put_marks([{"id": "x", "mode": "C", "start": 1, "end": 2, "by": "ed"},
                        flag("f", 10, 12, status="ok")])
        data = self.run_step("lucky_review")
        self.assertEqual((data["ok"], data["items"], data["lines"], data["needs"]),
                         (True, 0, [], []))
        self.assertEqual(data["summary"], "0 checked, 0 changed")
        self.assertEqual(self.asked, [])
        self.assertEqual(len(self.marks()), 2)
        self.assertIsNone(cl.next_step(self.projdir, [STEP["lucky_review"]]))

    def test_recheck_only_new_flags(self):
        self.put_marks([flag("f1", 10, 12), story("s", 100, 130)])
        self.run_step("lucky_review")
        ms = self.marks() + [flag("f2", 200, 203)]
        self.put_marks(ms)
        self.replies = {"f2": {"decision": "cut"}}
        data = self.run_step("lucky_recheck")
        self.assertEqual(self.asked[-1][2], ["f2"])
        self.assertEqual(self.asked[-1][1]["recheck"], "yes")
        self.assertEqual(data["items"], 1)
        self.assertEqual(data["summary"], "1 checked, 1 changed")
        self.assertTrue(any(m["start"] == 199.5 for m in self.marks()))

    def test_recheck_with_nothing_new_asks_nothing(self):
        self.put_marks([flag("f1", 10, 12)])
        self.run_step("lucky_review")
        n = len(self.asked)
        data = self.run_step("lucky_recheck")
        self.assertEqual((len(self.asked), data["items"]), (n, 0))

    def test_resume_reuses_recorded_review(self):
        self.put_marks([flag("f", 10, 12)])
        self.replies = {"f": {"decision": "cut"}}
        self.run_step("lucky_review")
        after = self.marks()
        n = len(self.asked)
        # a restart: the recorded output is valid, so the runner never runs the step again
        self.assertEqual(cl.next_step(self.projdir, cl.LUCKY_STEPS).id, "ask_ed")
        self.assertEqual((self.marks(), len(self.asked)), (after, n))

    def test_cut_whose_edge_moved_while_queued_is_skipped(self):
        self.put_marks([leave("l", 50, 60)])
        self.replies = {"l": {"decision": "remove"}}
        real = cs.run_batched

        def batched(*a, **k):
            out = real(*a, **k)
            ms = self.marks()
            ms[0]["start"] = 48.0      # Ed dragged the edge while Claude looked
            self.put_marks(ms)
            return out
        with mock.patch.object(cs, "run_batched", batched):
            data = self.run_step("lucky_review")
        self.assertEqual(data["lines"], [])
        self.assertEqual([(m["id"], m["start"]) for m in self.marks()], [("l", 48.0)])

    def test_story_item_carries_story_text_not_system_note(self):
        from jobrun import reasons
        self.put_marks([story("s", 100, 130, note=reasons.STORY_LEFT_OUT + " · she tells him")])
        self.run_step("lucky_review")
        items = steps_lucky._items(self.marks())
        self.assertEqual(items[0]["story"], "she tells him")

    def test_item_whose_mark_changed_while_queued_is_dropped(self):
        self.put_marks([flag("f", 10, 12), leave("l", 50, 60)])
        self.replies = {"f": {"decision": "cut"}, "l": {"decision": "remove"}}
        real = cs.run_batched

        def batched(*a, **k):
            out = real(*a, **k)
            ms = self.marks()      # Ed edits while queued: the flag is now his, the cut a flag kind
            ms[0]["by"] = "ed"
            ms[1] = flag("l", 50, 60)
            self.put_marks(ms)
            return out
        with mock.patch.object(cs, "run_batched", batched):
            data = self.run_step("lucky_review")
        self.assertEqual(data["lines"], [])
        self.assertEqual(len(self.marks()), 2)

    def test_validator_rejects_split_on_flag(self):
        items = [{"id": "f", "kind": "flag", "start": 10, "end": 12, "category": "Nudity"}]
        bad = cs.lucky_answer_errors({"id": "f", "decision": "split", "keep": [10.2, 11.5]}, items[0])
        self.assertTrue(bad)
        self.assertTrue(cs.lucky_answer_errors({"id": "f", "decision": "cut", "keep": [1, 2]}, items[0]))
        self.assertEqual(cs.lucky_answer_errors({"id": "f", "decision": "ok"}, items[0]), [])
        self.assertEqual(cs.lucky_answer_errors({"id": "f", "decision": "cut", "unsure": True,
                                                 "note": "x" * 120}, items[0]), [])
        self.assertTrue(cs.lucky_answer_errors({"id": "f", "decision": "cut", "note": "x" * 121}, items[0]))
        self.assertTrue(cs.lucky_answer_errors({"id": "f", "decision": "cut", "unsure": "yes"}, items[0]))
        st = {"id": "s", "kind": "story_cut", "start": 100, "end": 130, "category": "Heavy petting"}
        self.assertEqual(cs.lucky_answer_errors({"id": "s", "decision": "split", "keep": [110, 120]}, st), [])
        self.assertTrue(cs.lucky_answer_errors({"id": "s", "decision": "split"}, st))
        self.assertTrue(cs.lucky_answer_errors({"id": "s", "decision": "split", "keep": [110]}, st))
        self.assertTrue(cs.lucky_answer_errors({"id": "s", "decision": "split", "keep": ["a", 2]}, st))
        self.assertTrue(cs.lucky_answer_errors({"id": "s", "decision": "remove"}, st))

    def test_batch_rejects_duplicate_and_unasked_ids(self):
        self.put_marks([flag("f", 10, 12)])

        def ask_dup(prompt_name, inputs, out_file, timeout=1800, projdir=None):
            with open(out_file, "w") as f:
                json.dump({"answers": [{"id": "f", "decision": "ok"},
                                       {"id": "f", "decision": "ok"}]}, f)
            return {}
        with mock.patch.object(cs, "ask", ask_dup):
            with self.assertRaises(cl.Invalid):
                runner.IMPLS["lucky_review"](self.projdir, self.req)

        def ask_extra(prompt_name, inputs, out_file, timeout=1800, projdir=None):
            with open(out_file, "w") as f:
                json.dump({"answers": [{"id": "f", "decision": "ok"},
                                       {"id": "zz", "decision": "ok"}]}, f)
            return {}
        with mock.patch.object(cs, "ask", ask_extra):
            with self.assertRaises(cl.Invalid):
                runner.IMPLS["lucky_review"](self.projdir, self.req)

    def test_recorded_output_validator(self):
        v = STEP["lucky_review"].validate
        self.assertEqual(v({"ok": True, "items": 0, "lines": [], "needs": []}, self.projdir), [])
        self.assertTrue(v({"ok": True, "items": 0}, self.projdir))
        self.assertTrue(v({"ok": False, "items": 0, "lines": [], "needs": []}, self.projdir))

    def test_prompt_fills_with_the_two_step_inputs(self):
        text = cs.fill("lucky", dict(cs.common_inputs(self.projdir, "/o.json"), movie="/m.mkv",
                                     recheck="yes", batch_file="/b.json", batch_ids="[]"))
        self.assertIn("Recheck: yes", text)
        self.assertIn("/m.mkv", text)


class AskEd(Base):
    """Normal and Quick check: Claude's unsure answers wait for Ed's gallery (Task 5)."""

    def setUp(self):
        super().setUp()
        from jobrun import steps_gallery
        self.G = steps_gallery
        self.show = os.path.join(self._tmp.name, "show")
        os.makedirs(self.show)
        self.builds = []
        for name, fn in (("SHOW_ROOT", self.show), ("build_gallery", self.fake_build),
                         ("film_length", lambda movie: 600.0)):
            p = mock.patch.object(steps_gallery, name, fn)
            p.start()
            self.addCleanup(p.stop)
        self.req = dict(self.req, mode="quick")

    def fake_build(self, projdir, req, frames, question, render_button, kind="review"):
        gid = "%s-%s-2026121%dT000000Z" % (req["slug"], kind, len(self.builds))
        self.builds.append({"frames": frames, "question": question,
                            "render_button": render_button, "kind": kind})
        d = os.path.join(self.show, gid)
        os.makedirs(d)
        shown = [dict(f, label="", file="x.jpg", hidden=None) for f in frames]
        with open(os.path.join(d, "gallery.json"), "w") as f:
            json.dump({"id": gid, "kind": kind, "slug": req["slug"], "frames": shown}, f)
        return {"id": gid, "url": self.G.url_of(gid), "dir": d, "shown": len(frames), "hidden": 0}

    def answer(self, gid, pick):
        with open(os.path.join(self.show, gid, "gallery.json")) as f:
            frames = json.load(f)["frames"]
        rows = [{"t": fr["t"], "choice": pick(fr), "note": "", "dots": []} for fr in frames]
        with open(os.path.join(self.show, gid, "answer.json"), "w") as f:
            json.dump({"render": False, "frames": rows}, f)

    def review_with_unsure(self):
        self.put_marks([flag("f", 10, 12), leave("l", 50, 60)])
        self.replies = {"f": {"decision": "cut", "unsure": True},
                        "l": {"decision": "remove", "unsure": True}}
        return self.run_step("lucky_review")

    def test_quick_unsure_held_back_lucky_applied(self):
        data = self.review_with_unsure()
        self.assertEqual([i["id"] for i in data["ask"]], ["f", "l"])
        self.assertEqual(data["needs"], [])
        self.assertEqual(self.marks(), [flag("f", 10, 12), leave("l", 50, 60)])   # nothing yet
        # normal holds back too
        self.req = dict(self.req, mode="normal")
        self.assertEqual(len(self.review_with_unsure()["ask"]), 2)
        # lucky applies them as before: unsure = cut
        self.req = dict(self.req, mode="lucky")
        data = self.review_with_unsure()
        self.assertEqual(data["ask"], [])
        self.assertEqual(len(data["needs"]), 2)
        self.assertTrue(any(m.get("unsure") for m in self.marks()))
        self.assertIn("l", [m["id"] for m in self.marks()])

    def test_ask_ed_no_items(self):
        self.put_marks([flag("f", 10, 12)])
        self.replies = {"f": {"decision": "cut"}}
        self.run_step("lucky_review")
        data = self.run_step("ask_ed")
        self.assertEqual((data["ok"], data["asked"]), (True, 0))
        self.assertEqual(self.builds, [])

    def test_ask_ed_pauses_with_gallery(self):
        self.review_with_unsure()
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        gid = cm.exception.gallery_id
        self.assertIn("-ask-", gid)
        b = self.builds[0]
        self.assertEqual((b["kind"], b["render_button"], b["question"]),
                         ("ask", False, "Claude is still unsure here: Keep or Skip?"))
        self.assertEqual({f["mark_id"] for f in b["frames"]}, {"f", "l"})
        with open(os.path.join(self.projdir, "scratch", "ask_ed.json")) as f:
            self.assertEqual(json.load(f)["gallery_id"], gid)
        # resumed with no answer yet: paused again, nothing rebuilt, nothing recorded
        with self.assertRaises(cl.Paused) as cm2:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.assertEqual((cm2.exception.gallery_id, len(self.builds)), (gid, 1))
        self.assertEqual(cl.next_step(self.projdir, cl.LUCKY_STEPS).id, "ask_ed")
        # the gallery folder was cleaned away: a retry builds a new one
        import shutil
        shutil.rmtree(os.path.join(self.show, gid))
        with self.assertRaises(cl.Paused):
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.assertEqual(len(self.builds), 2)

    def ask_frames(self):
        from jobrun import gallery
        items = [{"id": "f", "start": 10, "end": 12}, {"id": "l", "start": 50, "end": 60}]
        return gallery.ask_frames(items, 600.0)

    def test_ask_ed_leaves_out_frames_ed_answered(self):
        # Ed 12-17: never asked again; his earlier answers count for the frames left out
        self.review_with_unsure()
        projects.add_verdicts(self.root, self.slug, [
            {"t": f["t"], "choice": "skip"} for f in self.ask_frames() if f["mark_id"] == "l"])
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.assertEqual({f["mark_id"] for f in self.builds[0]["frames"]}, {"f"})
        self.answer(cm.exception.gallery_id, lambda fr: "keep")
        data = self.run_step("ask_ed")
        self.assertFalse([l for l in data["lines"] if "not fully answered" in l], data["lines"])
        ms = {m["id"]: m for m in self.marks()}
        self.assertTrue(ms["l"]["touched"])           # decided by Ed's earlier Not clean
        self.assertLessEqual(ms["l"]["start"], 50.0)

    def test_ask_ed_everything_answered_makes_no_gallery(self):
        self.review_with_unsure()
        projects.add_verdicts(self.root, self.slug, [
            {"t": f["t"], "choice": "keep" if f["mark_id"] == "f" else "skip"}
            for f in self.ask_frames()])
        data = runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.assertEqual(self.builds, [])
        self.assertEqual((data["ok"], data["asked"]), (True, 2))
        self.assertFalse([l for l in data["lines"] if "not fully answered" in l], data["lines"])
        self.assertEqual(runner.IMPLS["ask_ed"](self.projdir, self.req), data)   # never twice

    def test_ask_ed_applies_answer_on_resume(self):
        self.review_with_unsure()
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        gid = cm.exception.gallery_id
        projects.add_needs(self.root, self.slug, ["Gallery ready: " + self.G.url_of(gid)])
        # Ed: the flag frames all Keep but one left blank; the cut all Skip
        self.answer(gid, lambda fr: (None if fr["t"] == 12.5 else "keep") if fr["mark_id"] == "f"
                    else "skip")
        data = self.run_step("ask_ed")
        self.assertEqual((data["ok"], data["asked"]), (True, 2))
        self.assertTrue(data["lines"])
        ms = {m["id"]: m for m in self.marks()}
        # the cut Ed fully answered stays, decided by Ed: touched, so a later pass leaves it
        self.assertTrue(ms["l"]["touched"])
        self.assertLessEqual(ms["l"]["start"], 50.0)
        # the flag was partly answered: Claude's unsure rule cuts it
        self.assertEqual(ms["f"]["status"], "done")
        self.assertTrue(any(m.get("unsure") and m["mode"] == "C" for m in ms.values()))
        self.assertIn("Gallery: 0:10.0 not fully answered; Claude's unsure rule cut it",
                      data["lines"])
        job = projects.load(self.root, self.slug)["job"]
        self.assertNotIn("Gallery ready: " + self.G.url_of(gid), job["needs"])
        self.assertTrue(any("not fully answered" in l for l in job["log"]))
        # the recorded output stands: a resume never applies it twice
        self.assertEqual(cl.next_step(self.projdir, cl.LUCKY_STEPS).id, "marks")
        again = runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.assertEqual(again, data)

    def test_ask_ed_mark_changed_while_waiting(self):
        self.review_with_unsure()
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        ms = self.marks()
        ms[1]["start"] = 49.0                    # Ed dragged the cut while the job waited
        self.put_marks(ms)
        self.answer(cm.exception.gallery_id, lambda fr: "keep")
        data = self.run_step("ask_ed")
        self.assertIn("Gallery answer for 0:50.0 not applied: you changed this mark", data["lines"])
        self.assertIn("Gallery answer for 0:50.0 not applied: you changed this mark", data["needs"])
        self.assertEqual({m["id"]: m for m in self.marks()}["l"]["start"], 49.0)

    def test_ask_ed_killed_after_apply_not_applied_twice(self):
        self.review_with_unsure()
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.answer(cm.exception.gallery_id, lambda fr: "skip")
        real = projects.update_marks

        def killed(*a, **k):
            real(*a, **k)
            raise SystemExit(143)            # the runner is stopped right after the write
        with mock.patch.object(projects, "update_marks", killed):
            with self.assertRaises(SystemExit):
                runner.IMPLS["ask_ed"](self.projdir, self.req)
        after = self.marks()
        self.assertIn(cm.exception.gallery_id,
                      projects.load(self.root, self.slug)["applied_answers"])   # same write
        data = self.run_step("ask_ed")
        self.assertEqual(self.marks(), after)                      # not applied again
        self.assertFalse([l for l in data["lines"] if "you changed this mark" in l])
        self.assertEqual(data["asked"], 2)

    def test_ask_ed_killed_before_apply_with_ed_save_still_applies(self):
        self.review_with_unsure()
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed"](self.projdir, self.req)
        self.answer(cm.exception.gallery_id, lambda fr: "skip")

        def killed(*a, **k):
            raise SystemExit(143)            # stopped before the marks were written
        with mock.patch.object(projects, "update_marks", killed):
            with self.assertRaises(SystemExit):
                runner.IMPLS["ask_ed"](self.projdir, self.req)
        # Ed saves an unrelated mark meanwhile: the rev moves
        ms = self.marks() + [{"id": "x", "mode": "N", "start": 300, "end": 301, "by": "ed"}]
        projects.save_marks(self.root, self.slug, ms, None)
        data = self.run_step("ask_ed")
        self.assertNotIn("Gallery answer was applied before a restart", data["lines"])
        ms = {m["id"]: m for m in self.marks()}
        self.assertTrue(ms["l"].get("touched"))                    # Ed's Skip cells applied
        self.assertTrue([m for m in ms.values() if m.get("by") == "ed" and m["mode"] == "C"])

    def test_ask_ed2_after_recheck(self):
        self.put_marks([flag("f1", 10, 12)])
        self.run_step("lucky_review")
        self.put_marks(self.marks() + [flag("f2", 200, 203)])
        self.replies = {"f2": {"decision": "cut", "unsure": True}}
        data = self.run_step("lucky_recheck")
        self.assertEqual([i["id"] for i in data["ask"]], ["f2"])
        with self.assertRaises(cl.Paused) as cm:
            runner.IMPLS["ask_ed2"](self.projdir, self.req)
        self.answer(cm.exception.gallery_id, lambda fr: "keep")
        out = self.run_step("ask_ed2")
        self.assertEqual(out["asked"], 1)
        self.assertEqual({m["id"]: m for m in self.marks()}["f2"]["status"], "ok")


class ValidatorEdges(unittest.TestCase):
    def test_validator_edges_spans(self):
        it = {"id": "e", "kind": "edges", "start": 100, "end": 130, "category": "Sex scene"}
        ok = lambda **k: cs.lucky_answer_errors(dict({"id": "e"}, **k), it)
        self.assertEqual(ok(decision="keep"), [])
        self.assertEqual(ok(decision="spans", spans=[[101, 105]]), [])
        self.assertEqual(ok(decision="spans", spans=[[101, 105], [110, 112], [120, 121], [125, 126]]), [])
        self.assertTrue(ok(decision="spans"))
        self.assertTrue(ok(decision="spans", spans=[]))
        self.assertTrue(ok(decision="spans", spans=[[1, 2]] * 5))
        self.assertTrue(ok(decision="spans", spans=[[105, 101]]))
        self.assertTrue(ok(decision="spans", spans=[[101, 105], [104, 110]]))
        self.assertTrue(ok(decision="spans", spans=[[101, "a"]]))
        self.assertTrue(ok(decision="spans", spans=[[101]]))
        self.assertTrue(ok(decision="keep", spans=[[101, 105]]))
        self.assertTrue(ok(decision="split", keep=[105, 110]))
        self.assertTrue(ok(decision="cut"))


class EdgesStep(Base):
    def test_edges_applied_with_film_duration(self):
        self.put_marks([{"id": "a", "mode": "C", "start": 452.5, "end": 517.0, "by": "claude",
                         "reason": "Sex scene: guide lists it"}])
        self.replies = {"a": {"decision": "spans", "spans": [[455.0, 460.0], [470.0, 475.0]]}}
        with mock.patch.object(steps_lucky.steps_scene, "film_duration", return_value=5000.0):
            data = self.run_step("lucky_review")
        self.assertEqual([(m["start"], m["end"]) for m in self.marks()],
                         [(454.5, 460.5), (469.5, 475.5)])
        self.assertEqual(data["lines"], ["Lucky: cut 7:32–8:37 now 7:34–7:40, 7:49–7:55 (checked start and stop)"])

    def test_recheck_does_not_offer_edges(self):
        self.put_marks([{"id": "a", "mode": "C", "start": 452.5, "end": 517.0, "by": "claude",
                         "reason": "Sex scene: guide lists it"}])
        self.run_step("lucky_review")
        self.asked.clear()
        data = self.run_step("lucky_recheck")
        self.assertEqual((self.asked, data["items"]), ([], 0))


SRT = ("1\n00:01:25,000 --> 00:01:26,000\n[radio plays]\n\n"
       "2\n00:01:29,500 --> 00:01:31,000\n[moaning]\n\n"
       "3\n00:02:05,000 --> 00:02:06,000\n<i>[screams]</i>\n\n"
       "4\n00:02:09,000 --> 00:02:10,000\n[thunder]\n")
SEX = {"id": "a", "mode": "C", "start": 100.0, "end": 120.0, "by": "claude",
       "reason": "Sex scene: guide lists it"}


class Captions(Base):
    """Edges items carry the hearing-impaired cues near the cut (Crystal Lake lesson)."""

    def setUp(self):
        super().setUp()
        self.srt = os.path.join(self._tmp.name, "Film (2001).en.hi.srt")
        with open(self.srt, "w") as f:
            f.write(SRT)

    def batch_items(self):
        self.seen = []
        real = self.fake_ask

        def ask(prompt_name, inputs, out_file, timeout=1800, projdir=None):
            with open(inputs["batch_file"]) as f:
                self.seen += json.load(f)["items"]
            return real(prompt_name, inputs, out_file, timeout, projdir)
        with mock.patch.object(cs, "ask", ask), \
                mock.patch.object(steps_lucky.steps_scene, "film_duration", return_value=5000.0):
            data = runner.IMPLS["lucky_review"](self.projdir, self.req)
        cl.record(self.projdir, STEP["lucky_review"], data)
        return {i["id"]: i for i in self.seen}

    def subs(self, **kw):
        return dict({"srt": self.srt, "hi": True, "shift": 2.0, "drift": 0.0}, **kw)

    def test_edges_item_has_captions_in_window(self):
        self.put_marks([SEX, flag("f", 300, 305)])
        projects.set_subs(self.root, self.slug, self.subs())
        items = self.batch_items()
        # cues shifted by +2 s; kept when they touch 90..130 (mark start-10 .. end+10)
        self.assertEqual(items["a"]["captions"], [
            {"t0": 91.5, "t1": 93.0, "text": "[moaning]"},
            {"t0": 127.0, "t1": 128.0, "text": "[screams]"}])
        self.assertNotIn("captions", items["f"])

    def test_edges_captions_from_an_older_clean_run(self):
        # a project cleaned before the subs result was kept on it: the clean run's output
        self.put_marks([SEX])
        old = os.path.join(self.root, self.slug, "runs", "20261201T000000-film-2001-clean")
        step = next(s for s in cl.CLEAN_STEPS if s.id == "subs")
        os.makedirs(os.path.dirname(cl.out_path(old, step)))
        with open(cl.out_path(old, step), "w") as f:
            json.dump(dict(self.subs(), ok=True, notes="", needs=[]), f)
        self.assertEqual([c["text"] for c in self.batch_items()["a"]["captions"]],
                         ["[moaning]", "[screams]"])

    def test_edges_item_no_captions_empty_list(self):
        self.put_marks([SEX])
        self.assertEqual(self.batch_items()["a"]["captions"], [])      # nothing recorded
        for subs in (self.subs(hi=False), self.subs(srt=None),
                     self.subs(srt=self.srt + ".gone")):
            projects.set_subs(self.root, self.slug, subs)
            self.assertEqual(steps_lucky._items(self.marks(), steps_lucky._captions(
                projects.load(self.root, self.slug), self.projdir)[0])[0]["captions"], [])


    def needs(self):
        return projects.load(self.root, self.slug)["job"]["needs"]

    def test_alignment_failure_gives_empty_captions(self):
        self.put_marks([SEX])
        projects.set_subs(self.root, self.slug, self.subs(alignment_ok=False))
        self.assertEqual(self.batch_items()["a"]["captions"], [])
        self.assertEqual(self.needs(), [steps_lucky.NO_CAPTIONS_NEED % "subtitles not time-matched"])
        self.assertEqual(steps_lucky.NO_CAPTIONS_NEED % "x",
                         "Lucky edge check had no usable captions (x); cut edges judged from "
                         "pictures only")
        # the words step found no usable match either
        projects.set_subs_align(self.root, self.slug, {"shift": 0.0, "drift": 0.0,
                                                       "source": "none"})
        self.assertEqual(steps_lucky._captions(projects.load(self.root, self.slug),
                                               self.projdir)[0], [])

    def test_words_step_chosen_shift_is_used(self):
        self.put_marks([SEX])
        projects.set_subs(self.root, self.slug, self.subs(alignment_ok=False))
        projects.set_subs_align(self.root, self.slug, {"shift": 5.0, "drift": 0.0,
                                                       "source": "whisper"})
        caps = self.batch_items()["a"]["captions"]
        self.assertEqual([(c["t0"], c["text"]) for c in caps],
                         [(90.0, "[radio plays]"), (94.5, "[moaning]"), (130.0, "[screams]")])
        self.assertEqual(self.needs(), [])

    def test_missing_srt_says_so_once_no_hi_says_nothing(self):
        self.put_marks([SEX, dict(SEX, id="b", start=300.0, end=320.0)])
        projects.set_subs(self.root, self.slug, self.subs(srt=self.srt + ".gone"))
        items = self.batch_items()
        self.assertEqual((items["a"]["captions"], items["b"]["captions"]), ([], []))
        self.assertEqual(self.needs(), [steps_lucky.NO_CAPTIONS_NEED % "subtitle file missing"])
        projects.update(self.root, self.slug, job={"needs": []})
        projects.set_subs(self.root, self.slug, self.subs(hi=False))
        self.batch_items()
        self.assertEqual(self.needs(), [])

if __name__ == "__main__":
    unittest.main()
