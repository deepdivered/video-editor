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
                    "projdir": self.projdir, "request_id": "req1"}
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
        self.assertEqual(cl.next_step(self.projdir, cl.LUCKY_STEPS).id, "marks")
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


if __name__ == "__main__":
    unittest.main()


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
