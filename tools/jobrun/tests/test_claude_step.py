import json
import os
import signal
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))

from jobrun import checklist as cl  # noqa: E402
from jobrun import claude_step as cs  # noqa: E402

STUB = os.path.join(HERE, "stub_claude.py")
STEP_REVIEW = next(s for s in cl.CLEAN_STEPS if s.id == "review")
STEP_NOTES = next(s for s in cl.NOTES_STEPS if s.id == "notes")


class CheckTrim(unittest.TestCase):
    def test_trim_answers(self):
        ok = [{"id": "trim", "start": 3, "end": None}, {"id": "trim", "start": None, "end": 41}]
        for a in ok:
            self.assertEqual(cs.ANSWER_CHECKS["trim"](a), [])
        for a in ({"id": "trim", "start": True, "end": 2}, {"id": "trim", "start": 0, "end": 2},
                  {"id": "trim", "start": 1}, {"id": "trim", "end": 1}, {"id": "trim", "start": "3", "end": 1}):
            self.assertTrue(cs.ANSWER_CHECKS["trim"](a), a)


def cands(n):
    return [{"id": "c%d" % i, "t0": 10.0 * i, "t1": 10.0 * i + 5, "why": "picture"}
            for i in range(1, n + 1)]


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.projdir = os.path.join(self.work, "projects", "film", "runs", "req1")
        os.makedirs(self.projdir)
        self.plan = os.path.join(self._tmp.name, "plan.json")
        self.calls = os.path.join(self._tmp.name, "calls.json")
        env = {"CLAUDE_BIN": STUB, "STUB_PLAN": self.plan, "STUB_CALLS": self.calls,
               "JOB_WORK": self.work}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        cs.register_validators()

    def set_plan(self, *actions):
        with open(self.plan, "w") as f:
            json.dump(list(actions), f)

    def ncalls(self):
        if not os.path.exists(self.calls):
            return 0
        with open(self.calls) as f:
            return len(json.load(f))

    def out(self, name="guides.json"):
        return os.path.join(self.projdir, "scratch", name)

    def ask_guides(self, timeout=60):
        return cs.ask("guides", {"title": "Film", "movie_file": "Film (2001).mkv"},
                      self.out(), timeout=timeout, projdir=self.projdir)

    def run_review(self, items, size=8):
        return cs.run_batched("review", items, "review",
                              {"movie": "/videos/in/Film.mkv",
                               "guide_file": "/work/x/guides.json",
                               "scene_actions": {"nudity": "cut"}},
                              self.projdir, size=size)


class AskTest(Base):
    def test_ask_reads_only_out_file(self):
        # stdout carries a plausible answer; only the file counts
        self.set_plan({"write": {"ok": True, "from": "file"}})
        self.assertEqual(self.ask_guides(), {"ok": True, "from": "file"})
        # chat answer with no file is not an answer
        self.set_plan({"stdout": json.dumps({"result": '{"ok": true}'})})
        os.unlink(self.calls)
        with self.assertRaises(cl.Invalid) as e:
            self.ask_guides()
        self.assertIn("no answer file", str(e.exception))

    def test_ask_deletes_stale_out_file(self):
        os.makedirs(os.path.dirname(self.out()), exist_ok=True)
        with open(self.out(), "w") as f:
            json.dump({"ok": True, "old": 1}, f)
        self.set_plan({})  # writes nothing
        with self.assertRaises(cl.Invalid):
            self.ask_guides()

    def test_prose_answer_is_invalid(self):
        self.set_plan({"write": "I looked at the guides and found two scenes."})
        with self.assertRaises(cl.Invalid) as e:
            self.ask_guides()
        self.assertIn("not JSON", str(e.exception))
        self.set_plan({"write": [1, 2]})
        with self.assertRaises(cl.Invalid):
            self.ask_guides()
        self.set_plan({"write": '{"ok": true, "items": ['})  # half-written
        with self.assertRaises(cl.Invalid):
            self.ask_guides()

    def test_ask_timeout_raises(self):
        pidf = os.path.join(self._tmp.name, "pid")
        self.set_plan({"sleep": 30, "write": {"ok": True}})
        t = time.monotonic()
        with mock.patch.dict(os.environ, {"STUB_PID": pidf}):
            with self.assertRaises(cs.StepTimeout):
                self.ask_guides(timeout=1)
        self.assertLess(time.monotonic() - t, 15)
        with open(pidf) as f:
            pid = int(f.read())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertFalse(os.path.exists(self.out()))

    def test_command_shape_and_log(self):
        self.set_plan({"write": {"ok": True}})
        self.ask_guides()
        with open(self.calls) as f:
            call = json.load(f)[0]
        argv = call["argv"]
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.projdir))
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        tools = argv[argv.index("--allowedTools") + 1:]
        self.assertIn("Bash(docker exec video-editor:*)", tools)
        self.assertIn("Write(/%s/scratch/**)" % self.projdir, tools)
        self.assertIn("Edit(/%s/scratch/**)" % self.projdir, tools)
        self.assertFalse([t for t in tools if t.startswith(("Write", "Edit"))
                          and "/scratch/" not in t])
        self.assertIn("WebSearch", tools)
        self.assertTrue(all(t.startswith("Bash(docker exec video-editor")
                            for t in tools if t.startswith("Bash")))
        self.assertNotIn("Bash", tools)
        logs = [n for n in os.listdir(os.path.join(self.projdir, "scratch"))
                if n.endswith(".log")]
        self.assertEqual(logs, ["guides-1.log"])

    def test_batch_tools_override(self):
        # a caller may narrow the allow-list for its calls; the default stays as above
        self.set_plan({"answer_all": True})
        narrow = ["Read(/%s/scratch/**)" % self.projdir, "Write(/%s/scratch/**)" % self.projdir]
        cs.run_batched("review", cands(2), "review",
                       {"movie": "/videos/in/Film.mkv", "guide_file": "/work/x/guides.json",
                        "scene_actions": {"nudity": "cut"}}, self.projdir, tools=narrow)
        with open(self.calls) as f:
            argv = json.load(f)[0]["argv"]
        self.assertEqual(argv[argv.index("--allowedTools") + 1:], narrow)

    def test_out_file_must_be_in_scratch(self):
        for bad in (os.path.join(self._tmp.name, "elsewhere.json"),
                    os.path.join(self.projdir, "steps", "01-guides.json")):
            with self.assertRaises(ValueError):
                cs.ask("guides", {"title": "x", "movie_file": "y"}, bad,
                       projdir=self.projdir)

    def test_interrupt_kills_claude_and_reraises(self):
        pidf = os.path.join(self._tmp.name, "pid")
        self.set_plan({"sleep": 30, "write": {"ok": True}})

        def on_alarm(signum, frame):
            raise SystemExit("stopped")  # what the runner's SIGTERM handler does
        old = signal.signal(signal.SIGALRM, on_alarm)
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        signal.alarm(2)
        t = time.monotonic()
        with mock.patch.dict(os.environ, {"STUB_PID": pidf}):
            with self.assertRaises(SystemExit):
                self.ask_guides(timeout=60)
        signal.alarm(0)
        self.assertLess(time.monotonic() - t, 15)
        with open(pidf) as f:
            pid = int(f.read())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)


class PromptTest(Base):
    def test_prompts_fill_and_end_with_stop(self):
        common = cs.common_inputs(self.projdir, self.out("a.json"))
        cases = {"guides": {"title": "Film", "movie_file": "Film.mkv"},
                 "review": {"movie": "/videos/in/F.mkv", "guide_file": "g.json", "scene_actions": "{}",
                            "batch_file": "b.json", "batch_ids": '["c1"]'},
                 "notes": {"movie": "/videos/in/F.mkv", "batch_file": "b.json",
                           "batch_ids": '["m1"]'}}
        for name, extra in cases.items():
            text = cs.fill(name, dict(common, **extra))
            self.assertTrue(text.rstrip().endswith(
                "Write the file, then stop. Do not do any other step."), name)
            self.assertIn(os.path.join(cs.skills_dir(), ""), text[:600], name)
            self.assertIn("Output file: " + self.out("a.json"), text, name)
            with self.assertRaises(KeyError):
                cs.fill(name, common)

    def test_lucky_prompt_has_kill_after_sex_rule(self):
        text = cs.fill("lucky", dict(cs.common_inputs(self.projdir, self.out("a.json")), movie="/m.mkv",
                                     recheck="no", batch_file="/b.json", batch_ids="[]"))
        for rule in (
                "When a kill or attack follows sex, the sex ends at the last sex sound or sex "
                "line in the captions, or where the attacker appears, whichever is first. "
                "Keep from there.",
                "After that, cut only shots that show breasts, butts or genitals. Backs and "
                "shoulders are fine.",
                "A shot with no sex and no nudity at the start (for example the killer "
                "watching) is kept."):
            self.assertIn(rule, text)
        self.assertIn('"captions"', text)

    def test_container_path(self):
        c = cs.common_inputs(self.projdir, self.out("a.json"))
        self.assertEqual(c["container_scratch"], "/work/projects/film/runs/req1/scratch")


class BatchTest(Base):
    def test_batches_size_8(self):
        self.assertEqual([len(b) for b in cs.batches(list(range(20)))], [8, 8, 4])
        self.assertEqual([len(b) for b in cs.batches(list(range(16)))], [8, 8])
        self.assertEqual(cs.batches([]), [])
        self.assertEqual(cs.batches([1, 2, 3], size=2), [[1, 2], [3]])

    def test_batch_all_answered_merged_in_order(self):
        self.set_plan({"answer_all": True})
        res = self.run_review(cands(10))
        self.assertTrue(res["ok"])
        self.assertEqual([a["id"] for a in res["answers"]], ["c%d" % i for i in range(1, 11)])
        self.assertEqual(self.ncalls(), 2)
        cl.record(self.projdir, STEP_REVIEW, res)  # validator agrees

    def test_batch_missing_id_is_invalid(self):
        # Review Focus 1: a batch that skips a candidate fails at once
        self.set_plan({"answer_all": True, "drop": ["c3"]})
        with self.assertRaises(cl.Invalid) as e:
            self.run_review(cands(5))
        self.assertIn("c3", str(e.exception))
        self.assertIn("missing", str(e.exception))
        self.assertEqual(self.ncalls(), 1)

    def test_runner_retry_reasks_only_the_bad_batch(self):
        # batch 1 fine, batch 2 drops an id -> Invalid; the step retry asks batch 2 only
        self.set_plan({"answer_all": True}, {"answer_all": True, "drop": ["c9"]},
                      {"answer_all": True})
        with self.assertRaises(cl.Invalid) as e:
            self.run_review(cands(10))
        self.assertIn("batch 2", str(e.exception))
        self.assertIn("c9, c10", str(e.exception))
        res = self.run_review(cands(10))
        self.assertEqual(self.ncalls(), 3)
        self.assertEqual(len(res["answers"]), 10)

    def test_batch_extra_id_is_invalid(self):
        self.set_plan({"answer_all": True, "extra": ["c99"]})
        with self.assertRaises(cl.Invalid) as e:
            self.run_review(cands(3))
        self.assertIn("c99", str(e.exception))
        self.assertIn("extra", str(e.exception))

    def test_batch_prose_is_invalid(self):
        self.set_plan({"write": "Here are my decisions: cut c1."})
        with self.assertRaises(cl.Invalid):
            self.run_review(cands(2))
        self.assertEqual(self.ncalls(), 1)

    def test_id_only_answer_rejected(self):
        self.set_plan({"answer_all": True, "id_only": True})
        with self.assertRaises(cl.Invalid) as e:
            self.run_review(cands(2))
        self.assertIn("action", str(e.exception))

    def test_bad_action_rejected(self):
        self.set_plan({"answer_all": True, "answer": {"action": "delete"}})
        with self.assertRaises(cl.Invalid):
            self.run_review(cands(2))

    def test_bad_times_and_conf_rejected(self):
        for bad in ({"start": 20.0, "end": 10.0}, {"start": -1.0}, {"end": "15"},
                    {"conf": 1.5}, {"note": ""}, {"note": "sex scene"}, {"unsure": "yes"},
                    {"story_note": 3}, {"category": "kissing"}, {"category": None}):
            self.set_plan({"answer_all": True, "answer": bad})
            with self.assertRaises(cl.Invalid, msg=str(bad)):
                self.run_review(cands(1))

    def test_answer_span_must_be_near_its_candidate(self):
        # M1: an answer span must overlap the candidate t0..t1 +-60 s, else the step retry
        # asks again
        items = [{"id": "c1", "t0": 600.0, "t1": 620.0, "why": "picture"}]
        for start, end in ((100.0, 110.0), (700.0, 720.0)):
            self.set_plan({"answer_all": True, "answer": {"start": start, "end": end}})
            with self.assertRaises(cl.Invalid, msg=(start, end)) as e:
                self.run_review(items)
            self.assertIn("candidate", str(e.exception))
        for k, (start, end) in enumerate(((530.0, 541.0), (675.0, 690.0), (610.0, 615.0))):
            self.set_plan({"answer_all": True, "answer": {"start": start, "end": end}})
            items = [dict(items[0], id="ok%d" % k)]  # a new batch each time (no reuse)
            self.assertEqual(self.run_review(items)["answers"][0]["start"], start)

    def test_blur_needs_unsure(self):
        self.set_plan({"answer_all": True, "answer": {"action": "blur"}})
        with self.assertRaises(cl.Invalid) as e:
            self.run_review(cands(2))
        self.assertIn("unsure", str(e.exception))
        self.set_plan({"answer_all": True, "answer": {"action": "pan", "unsure": True}})
        res = self.run_review(cands(2))
        self.assertEqual(res["answers"][0]["action"], "pan")

    def test_valid_batch_file_reused_after_restart(self):
        # first run: batch 1 fine, batch 2 never answers -> job fails partway
        self.set_plan({"answer_all": True}, {})
        with self.assertRaises(cl.Invalid):
            self.run_review(cands(10))
        self.assertEqual(self.ncalls(), 2)
        # restart: only batch 2 is asked again
        os.unlink(self.calls)
        self.set_plan({"answer_all": True})
        res = self.run_review(cands(10))
        self.assertEqual(self.ncalls(), 1)
        self.assertEqual(len(res["answers"]), 10)

    def test_batch_file_not_reused_when_items_changed(self):
        self.set_plan({"answer_all": True})
        self.run_review(cands(3))
        os.unlink(self.calls)
        items = cands(3)
        items[0]["t1"] = 99.0
        self.run_review(items)
        self.assertEqual(self.ncalls(), 1)

    def test_batch_file_not_reused_when_other_inputs_changed(self):
        guide = os.path.join(self._tmp.name, "guides.json")
        with open(guide, "w") as f:
            json.dump({"items": []}, f)
        self.set_plan({"answer_all": True})

        def run(movie="/videos/in/Film.mkv"):
            return cs.run_batched("review", cands(3), "review",
                                  {"movie": movie, "guide_file": guide,
                                   "scene_actions": {}}, self.projdir)
        run()
        run()
        self.assertEqual(self.ncalls(), 1)  # same inputs: reused
        with open(guide, "w") as f:
            json.dump({"items": [{"text": "sex scene", "sources": ["x"]}]}, f)
        run()
        self.assertEqual(self.ncalls(), 2)  # guide content changed
        run(movie="/videos/in/Other.mkv")
        self.assertEqual(self.ncalls(), 3)  # movie changed

    def test_duplicate_input_ids_rejected(self):
        with self.assertRaises(ValueError):
            self.run_review([{"id": "c1"}, {"id": "c1"}])


class ValidatorTest(Base):
    def test_union_rule(self):
        self.set_plan({"answer_all": True})
        res = self.run_review(cands(4))
        short = {"ok": True, "answers": res["answers"][:3]}
        with self.assertRaises(cl.Invalid) as e:
            cl.record(self.projdir, STEP_REVIEW, short)
        self.assertIn("c4", str(e.exception))
        extra = {"ok": True, "answers": res["answers"] + [{"id": "zz"}]}
        with self.assertRaises(cl.Invalid):
            cl.record(self.projdir, STEP_REVIEW, extra)
        cl.record(self.projdir, STEP_REVIEW, res)

    def test_validator_checks_answer_fields(self):
        self.set_plan({"answer_all": True})
        res = self.run_review(cands(2))
        res["answers"][1] = {"id": "c2"}
        with self.assertRaises(cl.Invalid):
            cl.record(self.projdir, STEP_REVIEW, res)

    def test_old_recorded_notes_reply_still_valid_on_resume(self):
        ids = cs.ids_path(self.projdir, "notes")
        os.makedirs(os.path.dirname(ids), exist_ok=True)
        with open(ids, "w") as f:
            json.dump(["m1"], f)
        old = {"ok": True, "answers": [{"id": "m1", "status": "done", "change": None,
                                        "reply": "Kissing only, so it stays. " * 6}]}
        self.assertTrue(STEP_NOTES.validate(old, self.projdir))
        self.assertEqual(STEP_NOTES.validate_recorded(old, self.projdir), [])

    def test_notes_answer_checks(self):
        ids = cs.ids_path(self.projdir, "notes")
        os.makedirs(os.path.dirname(ids), exist_ok=True)
        with open(ids, "w") as f:
            json.dump(["m1"], f)
        good = [{"id": "m1", "status": "done", "reply": "Moved it.", "change": {"end": 12.5}},
                {"id": "m1", "status": "done", "reply": "Yes, it stays in.", "change": None},
                {"id": "m1", "status": "done", "reply": "ok",
                 "change": {"start": 1, "end": 2, "mode": "mute", "gain_db": -6}},
                {"id": "m1", "status": "done", "reply": "Please check.", "change": None,
                 "needs_ed": True},
                {"id": "m1", "status": "done", "reply": "She undresses.", "change": None}]
        for a in good:
            cl.record(self.projdir, STEP_NOTES, {"ok": True, "answers": [a]})
        bad = [{"id": "m1"},
               {"id": "m1", "status": "open", "reply": "x", "change": None},
               {"id": "m1", "status": "done", "reply": "", "change": None},
               {"id": "m1", "status": "done", "reply": "x" * 121, "change": None},
               {"id": "m1", "status": "done", "reply": "x"},
               {"id": "m1", "status": "done", "reply": "x", "change": {"by": "claude"}},
               {"id": "m1", "status": "done", "reply": "x", "change": {"end": "12"}},
               {"id": "m1", "status": "done", "reply": "x", "change": {"mode": 3}},
               {"id": "m1", "status": "done", "reply": "x", "change": [1]},
               {"id": "m1", "status": "done", "reply": "x", "change": {"mode": "fade"}},
               {"id": "m1", "status": "done", "reply": "x", "change": None, "needs_ed": 1},
               {"id": "m1", "status": "done", "reply": "x", "change": {"end": 3},
                "needs_ed": True}]
        for a in bad:
            with self.assertRaises(cl.Invalid, msg=str(a)):
                cl.record(self.projdir, STEP_NOTES, {"ok": True, "answers": [a]})

    def test_no_ids_file_means_nothing_asked(self):
        cl.record(self.projdir, STEP_NOTES, {"ok": True, "answers": []})
        with self.assertRaises(cl.Invalid):
            cl.record(self.projdir, STEP_NOTES, {"ok": True, "answers": [{"id": "m1"}]})
        with self.assertRaises(cl.Invalid):
            cl.record(self.projdir, STEP_NOTES, {"ok": True})


if __name__ == "__main__":
    unittest.main()
