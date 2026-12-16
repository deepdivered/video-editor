"""Notes job: the notes step answers every open note, applies replies and changes."""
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
from jobrun import steps_scene as ss  # noqa: E402
import projects  # noqa: E402

STUB = os.path.join(HERE, "stub_claude.py")
STEP = {s.id: s for s in cl.NOTES_STEPS}


def ans(i, reply="Done.", change=None, **kw):
    return dict({"id": i, "status": "done", "reply": reply, "change": change}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.root = os.path.join(self.work, "projects")
        self.slug = "film-2001"
        os.makedirs(os.path.join(self.root, self.slug))
        self.write_proj([])
        self.projdir = os.path.join(self.root, self.slug, "runs", "req1")
        os.makedirs(self.projdir)
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "notes", "slug": self.slug}, f)
        self.plan = os.path.join(self._tmp.name, "plan.json")
        self.calls = os.path.join(self._tmp.name, "calls.json")
        env = {"CLAUDE_BIN": STUB, "STUB_PLAN": self.plan, "STUB_CALLS": self.calls,
               "JOB_WORK": self.work}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved_impls = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved_impls)))
        runner._load_impls()
        p = mock.patch.object(ss, "film_duration", lambda movie: 5400.0)
        p.start()
        self.addCleanup(p.stop)
        self.req = {"kind": "notes", "slug": self.slug, "root": self.root,
                    "projdir": self.projdir, "request_id": "req1"}

    def write_proj(self, marks, rev=4):
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump({"title": "Film (2001)", "slug": self.slug, "rev": rev, "marks": marks,
                       "source": {"file": "/videos/in/Film (2001).mkv"},
                       "job": {"state": "running", "step": "", "log": [], "needs": []}}, f)

    def proj(self):
        return projects.load(self.root, self.slug)

    def marks(self):
        return {m["id"]: m for m in self.proj()["marks"]}

    def set_plan(self, *actions):
        with open(self.plan, "w") as f:
            json.dump(list(actions), f)

    def ncalls(self):
        if not os.path.exists(self.calls):
            return 0
        with open(self.calls) as f:
            return len(json.load(f))

    def prompts(self):
        with open(self.calls) as f:
            return [c["argv"][c["argv"].index("-p") + 1] for c in json.load(f)]

    def run_notes(self):
        data = ss.notes_impl(self.projdir, self.req)
        cl.record(self.projdir, STEP["notes"], data)
        return data


def ed_note(i, start, note, mode="C", end=None, **kw):
    return dict({"id": i, "mode": mode, "start": start, "end": start + 5 if end is None else end,
                 "by": "ed", "status": "open", "note": note}, **kw)


def claude_mark(i, start, note=None, status=None, **kw):
    m = {"id": i, "mode": "C", "start": start, "end": start + 5, "by": "claude",
         "reason": "sex scene", "conf": 0.9}
    if note is not None:
        m.update(note=note, touched=True)
    if status:
        m["status"] = status
    m.update(kw)
    return m


class TestNotesFilmLength(unittest.TestCase):
    """M1: a note change past the film's end is clamped (end) or not applied (start)."""

    def test_end_past_film_is_clamped(self):
        snap = ed_note("m1", 5390.0, "longer")
        new, outcome, need = ss.answered(snap, ans("m1", change={"end": 5600.0}), dur=5400.0)
        self.assertEqual((outcome, new["start"], new["end"]), ("changed", 5390.0, 5400.0))

    def test_start_past_film_is_not_applied(self):
        snap = ed_note("m1", 100.0, "move it")
        new, outcome, need = ss.answered(snap, ans("m1", change={"start": 5500.0,
                                                                 "end": 5510.0}), dur=5400.0)
        self.assertEqual(outcome, "open")
        self.assertEqual((new["start"], new["end"]), (100.0, 105.0))
        self.assertIn("past the end of the film", need)

    def test_unknown_length_changes_nothing(self):
        snap = ed_note("m1", 100.0, "longer")
        new, outcome, _ = ss.answered(snap, ans("m1", change={"end": 9999.0}), dur=None)
        self.assertEqual((outcome, new["end"]), ("changed", 9999.0))


class TestNotes(Base):
    def test_every_open_note_answered(self):
        marks = [claude_mark("m%02d" % k, 100.0 * k, note="cut more", status="open")
                 for k in range(10)]
        marks += [claude_mark("mx1", 2000.0),                       # no note
                  claude_mark("mx2", 2100.0, note="fine", status="ok"),
                  claude_mark("mx3", 2200.0, note="was done", status="done", reply="ok"),
                  ed_note("ms1", 2300.0, "", mode="S", end=2300.0),  # S: open even without text
                  ed_note("mp1", 2400.0, "", pins=[{"n": 1, "t": 2401.0, "x": 0.2, "y": 0.3}])]
        self.write_proj(marks)
        want = ["m%02d" % k for k in range(10)] + ["ms1", "mp1"]
        # first try: one id left out of batch 1 -> Invalid naming the batch
        self.set_plan({"answer_all": True, "id_only": True, "drop": ["m03"],
                       "answer": {"status": "done", "reply": "Widened.", "change": None}})
        with self.assertRaises(cl.Invalid) as e:
            ss.notes_impl(self.projdir, self.req)
        self.assertIn("m03", str(e.exception))
        self.assertEqual(self.proj()["rev"], 4)   # nothing applied from a bad batch
        # the retry answers every id
        self.set_plan({"answer_all": True, "id_only": True,
                       "answer": {"status": "done", "reply": "Widened.", "change": None}})
        data = self.run_notes()
        self.assertEqual([a["id"] for a in data["answers"]], want)
        self.assertEqual(sorted(data["done"]), sorted(want))
        got = self.marks()
        for i in want:
            self.assertEqual((got[i]["status"], got[i]["reply"]), ("done", "Widened."), i)
        self.assertNotIn("status", got["mx1"])
        self.assertEqual(got["mx2"]["status"], "ok")
        self.assertEqual(got["mx3"]["reply"], "ok")
        self.assertEqual(self.proj()["rev"], 5)   # one write for all answers
        # batches of 8: the first batch has 8 ids, the second the other 4
        self.assertIn('"m00"', self.prompts()[-2])
        self.assertIn('"ms1", "mp1"', self.prompts()[-1])

    def test_ed_mark_change_only_status_reply_when_not_asked(self):
        before = [ed_note("e1", 100.0, "is this a kiss only?"),
                  ed_note("e2", 200.0, "start this cut 2 s earlier")]
        self.write_proj(before)
        self.set_plan({"write": {"answers": [
            ans("e1", "Yes, it stays in."),
            ans("e2", "Moved the start to 3:18.", {"start": 198.0})]}})
        self.run_notes()
        got = self.marks()
        e1 = dict(before[0], status="done", reply="Yes, it stays in.")
        self.assertEqual(got["e1"], e1)           # only status and reply changed
        self.assertEqual(got["e2"]["start"], 198.0)  # his note asked for it
        self.assertEqual(got["e2"]["by"], "ed")

    def test_change_applies_to_that_mark_only(self):
        self.write_proj([claude_mark("c1", 100.0, note="this should be a mute", status="open"),
                         claude_mark("c2", 100.0),
                         ed_note("n1", 300.0, "cut from here to 5:10", mode="N", end=300.0)])
        self.set_plan({"write": {"answers": [
            ans("c1", "Made it a mute, 3 dB down.", {"mode": "mute", "gain_db": -3}),
            ans("n1", "Cut 5:00 to 5:10.", {"mode": "cut", "end": 310.0})]}})
        data = self.run_notes()
        got = self.marks()
        self.assertEqual((got["c1"]["mode"], got["c1"]["gain_db"]), ("M", -3))
        self.assertEqual(got["c2"], claude_mark("c2", 100.0))
        self.assertEqual((got["n1"]["mode"], got["n1"]["start"], got["n1"]["end"]),
                         ("C", 300.0, 310.0))
        self.assertEqual(sorted(data["changed"]), ["c1", "n1"])
        self.assertEqual(data["needs"], [])

    def test_change_past_film_end_is_clamped_in_the_project(self):
        # M1: notes_impl passes the film's length (ffprobe, stubbed to 5400 s) on
        self.write_proj([ed_note("n1", 5390.0, "cut to the end", mode="N", end=5390.0)])
        self.set_plan({"write": {"answers": [ans("n1", "Cut to the end.",
                                                 {"mode": "cut", "end": 5460.0})]}})
        self.run_notes()
        self.assertEqual(self.marks()["n1"]["end"], 5400.0)

    def test_new_blur_or_pan_adds_need(self):
        self.write_proj([ed_note("e1", 60.0, "blur this instead"),
                         ed_note("e2", 120.0, "pan to the left man")])
        self.set_plan({"write": {"answers": [ans("e1", "Now a blur.", {"mode": "blur"}),
                                              ans("e2", "Now a pan.", {"mode": "pan"})]}})
        data = self.run_notes()
        got = self.marks()
        self.assertEqual((got["e1"]["mode"], got["e1"]["pts"]), ("B", []))
        self.assertEqual(got["e2"]["mode"], "P")
        self.assertEqual(data["needs"], ["blur at 1:00: draw the blur in the mark tool",
                                         "pan at 2:00: set the edge and centre in the mark tool"])

    def test_gain_rules(self):
        swear = claude_mark("sw", 300.0, note="just lower it", status="open", mode="M",
                            reason="swear word")
        self.write_proj([
            ed_note("s1", 10.0, "music too loud", mode="S", end=10.0),
            ed_note("m1", 60.0, "lower this, don't silence it", mode="M"),
            ed_note("m2", 120.0, "make it louder", mode="M"),
            swear,
            ed_note("m3", 400.0, "softer please", mode="M"),            # covers a found word
            ed_note("m4", 500.0, "the music here", mode="S", end=500.0)])
        with open(os.path.join(self.root, self.slug, "project.json")) as f:
            p = json.load(f)
        p["words"] = [{"word": "shit", "cat": "strong", "t": 401.0, "end": 401.4, "muted": True}]
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump(p, f)
        self.set_plan({"write": {"answers": [
            ans("s1", "Lowered.", {"gain_db": -6}),
            ans("m1", "Lowered by 12 dB.", {"gain_db": -12}),
            ans("m2", "Raised.", {"gain_db": 6}),
            ans("sw", "Lowered.", {"gain_db": -6}),
            ans("m3", "Lowered.", {"gain_db": -6}),
            ans("m4", "music level changes come with the music tool", needs_ed=True)]}})
        data = self.run_notes()
        got = self.marks()
        self.assertEqual((got["m1"]["gain_db"], got["m1"]["status"]), (-12, "done"))
        for i in ("s1", "m2", "sw", "m3", "m4"):
            self.assertEqual(got[i]["status"], "open", i)
            self.assertNotIn("gain_db", got[i], i)
        self.assertEqual(got["s1"]["reply"], "Not changed: a level change works only on a mute. Lowered.")
        self.assertIn("negative dB", got["m2"]["reply"])
        self.assertIn("swear mute stays fully silent", got["sw"]["reply"])
        self.assertIn("swear mute stays fully silent", got["m3"]["reply"])
        self.assertEqual(sorted(data["open"]), ["m2", "m3", "m4", "s1", "sw"])
        self.assertEqual(len(data["needs"]), 5)
        with open(os.path.join(self.projdir, "scratch", "notes-b01-in.json")) as f:
            items = {it["id"]: it for it in json.load(f)["items"]}
        self.assertIs(items["sw"].get("swear"), True)
        self.assertIs(items["m3"].get("swear"), True)
        self.assertNotIn("swear", items["m1"])

    def test_mark_changed_since_notes_were_sent(self):
        self.write_proj([ed_note("e1", 125.0, "widen this"), ed_note("e2", 200.0, "why?")])
        self.set_plan({"stdout": "no file"})           # snapshot taken, no answer
        with self.assertRaises(cl.Invalid):
            ss.notes_impl(self.projdir, self.req)
        def ed_saves(marks):                          # Ed moves e1 while the job runs
            marks[0]["end"] = 140.0
            return marks
        projects.update_marks(self.root, self.slug, ed_saves)
        self.set_plan({"write": {"answers": [
            ans("e1", "Widened to 2:15.", {"end": 135.0}), ans("e2", "Swearing.")]}})
        data = self.run_notes()
        got = self.marks()
        self.assertEqual(got["e1"]["end"], 140.0)     # his edit wins
        self.assertEqual(got["e1"]["status"], "done")
        self.assertIn("Widened to 2:15.", got["e1"]["reply"])
        self.assertEqual(data["needs"], ["Mark changed since notes were sent: 2:05"])
        self.assertIn("Mark changed since notes were sent: 2:05", self.proj()["job"]["needs"])
        self.assertEqual(got["e2"]["status"], "done")

    def send(self):
        """What server.py does at Send notes (ruling R31)."""
        self.req["snapshot"] = projects.notes_snapshot(self.root, self.slug)["snapshot"]

    def test_edit_between_send_and_step_start_is_protected(self):
        self.write_proj([ed_note("e1", 125.0, "widen this"), ed_note("e2", 200.0, "start earlier"),
                         ed_note("e3", 300.0, "why?")])
        self.send()
        def ed_saves(marks):                          # after Send, before the job starts
            marks[0]["end"] = 140.0
            marks[1]["status"] = "ok"
            return marks[:2]                          # and deletes e3
        projects.update_marks(self.root, self.slug, ed_saves)
        self.set_plan({"write": {"answers": [
            ans("e1", "Widened to 2:15.", {"end": 135.0}),
            ans("e2", "Moved.", {"start": 198.0})]}})
        data = self.run_notes()
        got = self.marks()
        self.assertEqual((got["e1"]["end"], got["e1"]["status"]), (140.0, "done"))
        self.assertEqual((got["e2"]["start"], got["e2"]["status"]), (200.0, "ok"))
        self.assertEqual(got["e2"]["reply"], "Moved.")
        self.assertEqual(data["needs"], ["Mark changed since notes were sent: 2:05",
                                         "Mark changed since notes were sent: 3:20"])
        self.assertEqual(data["dropped"], ["e3"])
        self.assertTrue(any("e3" in l for l in self.proj()["job"]["log"]))

    def test_redrawn_blur_after_send_is_an_edit(self):
        self.write_proj([ed_note("b1", 70.0, "blur longer", mode="B", pts=[])])
        self.send()
        def ed_draws(marks):
            marks[0]["pts"] = [{"t": 71.0, "id": 0, "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2, "a": 0}]
            return marks
        projects.update_marks(self.root, self.slug, ed_draws)
        self.set_plan({"write": {"answers": [ans("b1", "Longer.", {"end": 80.0})]}})
        data = self.run_notes()
        self.assertEqual(self.marks()["b1"]["end"], 75.0)
        self.assertEqual(data["needs"], ["Mark changed since notes were sent: 1:10"])

    def test_request_snapshot_untouched_mark_is_changed(self):
        self.write_proj([ed_note("e1", 100.0, "start earlier"),
                         ed_note("e9", 400.0, "sent later", status="ok")])
        self.send()
        self.set_plan({"answer_all": True, "id_only": True,
                       "answer": {"status": "done", "reply": "Moved.", "change": {"start": 98.0}}})
        data = self.run_notes()
        self.assertEqual([a["id"] for a in data["answers"]], ["e1"])   # only what was sent
        self.assertEqual(self.marks()["e1"]["start"], 98.0)
        self.assertEqual(data["needs"], [])

    def test_note_claude_cannot_act_on_stays_open(self):
        self.write_proj([ed_note("e1", 61.0, "is the music too loud here?")])
        self.set_plan({"write": {"answers": [
            ans("e1", "I can't judge music level from here; please check it.", needs_ed=True)]}})
        data = self.run_notes()
        m = self.marks()["e1"]
        self.assertEqual(m["status"], "open")
        self.assertEqual(m["reply"], "I can't judge music level from here; please check it.")
        self.assertEqual(data["open"], ["e1"])
        self.assertEqual(data["needs"], ["Note at 1:01: answered"])   # ruling P7: no reply text

    def test_describing_reply_is_refused_and_needs_line_has_no_reply(self):
        self.write_proj([ed_note("e1", 61.0, "what is here?"), ed_note("e2", 200.0, "end sooner")])
        # a live answer with such a reply is invalid (the batch is asked again)
        self.set_plan({"write": {"answers": [
            ans("e1", "She undresses here.", needs_ed=True),
            ans("e2", "A shower scene, ends at 3:00.", {"end": 90.0})]}})
        with self.assertRaises(cl.Invalid):
            self.run_notes()
        # defence in depth: answered() still drops such a reply (e.g. a recorded old answer)
        snap = ed_note("e1", 61.0, "what is here?")
        m, _, need = ss.answered(snap, ans("e1", "She undresses here.", needs_ed=True))
        self.assertEqual(m["reply"], "reply left out")
        self.assertEqual(need, "Note at 1:01: answered")

    def test_bad_change_is_not_applied(self):
        self.write_proj([ed_note("e1", 100.0, "end it sooner")])
        self.set_plan({"write": {"answers": [ans("e1", "Ends at 1:30.", {"end": 90.0})]}})
        data = self.run_notes()
        m = self.marks()["e1"]
        self.assertEqual((m["end"], m["status"]), (105.0, "open"))
        self.assertEqual(len(data["needs"]), 1)
        self.assertTrue(data["needs"][0].startswith("Note at 1:40: change not applied"))
        self.assertNotIn("Ends at 1:30", data["needs"][0])

    def test_deleted_mark_answer_dropped_with_log(self):
        self.write_proj([ed_note("e1", 100.0, "why?"), ed_note("e2", 200.0, "why?")])
        self.set_plan({"stdout": "no file"})
        with self.assertRaises(cl.Invalid):
            ss.notes_impl(self.projdir, self.req)
        projects.update_marks(self.root, self.slug, lambda ms: ms[:1])   # Ed deletes e2
        self.set_plan({"write": {"answers": [ans("e1", "Swearing."), ans("e2", "Checked.")]}})
        data = self.run_notes()
        self.assertEqual(data["dropped"], ["e2"])
        self.assertEqual(list(self.marks()), ["e1"])
        self.assertTrue(any("e2" in l and "no longer" in l for l in self.proj()["job"]["log"]))

    def test_restart_after_apply_is_harmless(self):
        self.write_proj([ed_note("e1", 100.0, "start earlier"), ed_note("e2", 200.0, "why?")])
        self.set_plan({"write": {"answers": [ans("e1", "Moved.", {"start": 98.0}),
                                              ans("e2", "Swearing.")]}})
        first = ss.notes_impl(self.projdir, self.req)   # killed before record()
        rev = self.proj()["rev"]
        again = self.run_notes()
        self.assertEqual(self.ncalls(), 1)            # batch answer reused
        self.assertEqual(self.proj()["rev"], rev)     # nothing written twice
        self.assertEqual(again["needs"], [])
        self.assertEqual(sorted(again["changed"]), sorted(first["changed"]))
        self.assertEqual(self.marks()["e1"]["start"], 98.0)

    def test_marks_without_ids_get_ids(self):
        self.write_proj([{"mode": "N", "start": 50.0, "end": 50.0, "pts": [], "by": "ed",
                          "status": "open", "note": "cut this shot"}])
        self.set_plan({"answer_all": True, "id_only": True,
                       "answer": {"status": "done", "reply": "Cut 0:50 to 0:56.",
                                  "change": {"mode": "cut", "end": 56.0}}})
        self.run_notes()
        (m,) = self.proj()["marks"]
        self.assertTrue(m["id"].startswith("m"))
        self.assertEqual((m["mode"], m["end"], m["status"]), ("C", 56.0, "done"))

    def test_no_open_notes(self):
        self.write_proj([claude_mark("c1", 10.0)])
        data = self.run_notes()
        self.assertEqual(data["answers"], [])
        self.assertEqual(self.ncalls(), 0)
        self.assertEqual(self.proj()["rev"], 4)

    def test_item_fields_sent_to_claude(self):
        self.write_proj([claude_mark("c1", 10.0, note="widen", status="open",
                                     pins=[{"n": 1, "t": 11.0, "x": 0.5, "y": 0.5}])])
        self.set_plan({"write": {"answers": [ans("c1")]}})
        self.run_notes()
        with open(os.path.join(self.projdir, "scratch", "notes-b01-in.json")) as f:
            (item,) = json.load(f)["items"]
        self.assertEqual(item, {"id": "c1", "mode": "cut", "start": 10.0, "end": 15.0,
                                "by": "claude", "note": "widen", "reason": "sex scene",
                                "pins": [{"n": 1, "t": 11.0, "x": 0.5, "y": 0.5}]})


class TestOrder(Base):
    def test_notes_then_draft_order(self):
        ids = [s.id for s in cl.NOTES_STEPS]
        self.assertLess(ids.index("notes"), ids.index("marks"))
        self.assertLess(ids.index("marks"), ids.index("draft"))
        self.write_proj([ed_note("e1", 100.0, "start earlier")])
        self.set_plan({"write": {"answers": [ans("e1", "Moved.", {"start": 97.0})]}})
        seen = []

        def stub(sid):
            def fn(projdir, req):
                seen.append((sid, self.marks()["e1"]["start"]))
                if sid == "marks":
                    return runner.IMPLS["marks"](projdir, req)
                return {"ok": True}
            return fn
        impl = dict({sid: stub(sid) for sid in ids}, notes=runner.IMPLS["notes"])
        for sid in ids[2:]:
            cl.register(sid, lambda d, p: [])
        with mock.patch.object(runner, "_say"):
            res = runner.run_job(self.req, cl.NOTES_STEPS, impl, busy=lambda: None,
                                 ram_ok=lambda: True, sleep=lambda s: None)
        self.assertEqual(res, "done")
        self.assertEqual([s for s, _ in seen], ids[1:])
        self.assertTrue(all(start == 97.0 for _, start in seen))   # draft sees the change
        with open(cl.out_path(self.projdir, STEP["marks"])) as f:
            self.assertEqual(json.load(f), {"ok": True, "ids": []})


if __name__ == "__main__":
    unittest.main()
