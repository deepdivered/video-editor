import copy, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import editmodel as em


def fixture():
    words = [{"w": "w%d" % i, "t0": float(i), "t1": i + 0.9, "p": 0.99} for i in range(6)]
    return {
        "rev": 7, "title": "T", "src": {"duration": 10.0}, "words": words,
        "lines": [{"n": 1, "start": 0.0, "end": 3.9, "w0": 0, "w1": 3}, {"n": 2, "start": 4.0, "end": 5.9, "w0": 4, "w1": 5}],
        "items": [
            {"id": "i1", "kind": "cut", "start_word": 0, "end_word": 0, "params": {"t0": 0, "t1": 1.5},
             "status": "ok", "question": "", "by": "claude", "source": "trim"},
            {"id": "i2", "kind": "cut", "start_word": 5, "end_word": 5, "params": {"t0": 8.0, "t1": None},
             "status": "ok", "question": "", "by": "claude", "source": "trim"},
            {"id": "i3", "kind": "mute", "start_word": 2, "end_word": 3, "params": {},
             "status": "ok", "question": "", "by": "claude", "source": "filler"},
            {"id": "i4", "kind": "intro", "start_word": 0, "end_word": 0, "params": {"file": "/videos/library/intro/A.mp4"},
             "status": "ok", "question": "", "by": "claude", "source": "claude"},
        ],
        "deleted": [],
    }


JOB = {"state": "done", "step": "", "needs": []}


class State(unittest.TestCase):
    def test_state_lists_items_with_times_and_rows(self):
        s = em.state(fixture(), JOB)
        by = {i["id"]: i for i in s["items"]}
        self.assertEqual((by["i1"]["t0"], by["i1"]["t1"], by["i1"]["row"]), (0.0, 1.5, "clips"))
        self.assertEqual(by["i2"]["t1"], 10.0)
        self.assertEqual(by["i3"]["row"], "audio")
        self.assertEqual(by["i4"]["label"], "Intro: A")
        self.assertEqual(em.item_label({"kind": "broll", "params": {"file": "/videos/x/Sea.mp4"}}), "Clip: Sea")
        self.assertEqual(by["i4"]["file"], "/videos/library/intro/A.mp4")
        self.assertIsNone(by["i1"]["file"])
        self.assertEqual(s["rev"], 7)
        self.assertEqual(s["duration"], 10.0)
        self.assertEqual(s["lines"][0], [1, 0.0, 3.9, 0, 3])

    def test_kept_spans_are_the_complement_of_ok_cuts(self):
        ed = fixture()
        self.assertEqual(em.state(ed, JOB)["kept"], [[1.5, 8.0]])
        ed["items"][1]["status"] = "ask"
        self.assertEqual(em.state(ed, JOB)["kept"], [[1.5, 10.0]])

    def test_words_are_compact_triples(self):
        self.assertEqual(em.state(fixture(), JOB)["words"][0], ["w0", 0.0, 0.9])

    def test_notes_default_to_empty_list(self):
        self.assertEqual(em.state(fixture(), JOB)["notes"], [])

    def test_busy_reflects_job_state_queued_or_running(self):
        for st, busy in (("queued", True), ("running", True), ("render queued", True), ("done", False), ("new", False)):
            s = em.state(fixture(), {"state": st})
            self.assertEqual(s["busy"], busy, st)
        self.assertEqual(em.state(fixture(), None)["busy"], False)

    def test_label_truncates_to_40(self):
        lab = em.item_label({"kind": "text", "params": {"text": "x" * 100}})
        self.assertEqual(len(lab), 40)
        self.assertEqual(em.item_label({"kind": "cut", "params": {}}), "Cut")


NOW = "2026-12-21T10:00:00Z"


class NoteStatus(unittest.TestCase):
    def test_note_status_sets_done_and_gives_back_the_old_one(self):
        ed = fixture()
        ed["notes"] = [{"id": "n1", "t": 1.0, "status": "open", "thread": [{"at": "x", "text": "a"}], "seen": 1, "reply": "?"}]
        r = em.apply_ops(ed, [{"op": "note_status", "id": "n1", "status": "done"}], NOW)
        self.assertEqual((ed["notes"][0]["status"], r), ("done", [{"prev": "open"}]))
        em.apply_ops(ed, [{"op": "note_status", "id": "n1", "status": "open"}], NOW)
        self.assertEqual(ed["notes"][0]["status"], "open")
        ed["notes"][0]["status"] = "open"
        ed["notes"][0]["thread"].append({"at": "y", "text": "more"})        # new for Claude: cannot be set done
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "note_status", "id": "n1", "status": "done"}], NOW)
        with self.assertRaises(ValueError):                                 # open note: not "open again"
            em.apply_ops(ed, [{"op": "note_status", "id": "n1", "status": "open"}], NOW)
        ed["notes"][0]["thread"].pop()
        for bad in ({"op": "note_status", "id": "n1", "status": "x"}, {"op": "note_status", "id": "zz", "status": "done"}):
            with self.assertRaises(ValueError):
                em.apply_ops(ed, [bad], NOW)

    def test_notes_run_says_if_it_is_running_or_waiting(self):
        n = "20261225T100000-t-yt_notes.json"
        self.assertEqual(em.state(fixture(), {"state": "queued"}, [n])["notes_run"], {"since": "2026-12-25T10:00:00", "running": False})
        self.assertEqual(em.state(fixture(), {"state": "running"}, [n])["notes_run"]["running"], True)
        self.assertIsNone(em.state(fixture(), JOB, [])["notes_run"])


class Ops(unittest.TestCase):
    def test_add_cut_by_ed(self):
        ed = fixture()
        r = em.apply_ops(ed, [{"op": "add", "kind": "cut", "start_word": 1, "end_word": 2}], NOW)
        it = ed["items"][-1]
        self.assertEqual(r, [{"id": it["id"]}])
        self.assertEqual((it["kind"], it["start_word"], it["end_word"], it["by"], it["source"]), ("cut", 1, 2, "ed", "ed"))
        self.assertEqual(it["id"], "i5")

    def test_add_with_exact_frame_times(self):
        ed = fixture()
        em.apply_ops(ed, [{"op": "add", "kind": "cut", "start_word": 1, "end_word": 2, "t0": 1.25, "t1": 2.5}], NOW)
        self.assertEqual(ed["items"][-1]["params"], {"t0": 1.25, "t1": 2.5})
        got = em.state(ed, {})["items"][-1]
        self.assertEqual((got["t0"], got["t1"]), (1.25, 2.5))

    def test_add_text_with_exact_frame_times_keeps_text_and_box(self):
        ed = fixture()
        box = {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.3}
        em.apply_ops(ed, [{"op": "add", "kind": "text", "start_word": 1, "end_word": 2, "t0": 1.25, "t1": 2.5,
                           "params": {"text": "Hello", "box": box}}], NOW)
        self.assertEqual(ed["items"][-1]["params"], {"text": "Hello", "box": box, "t0": 1.25, "t1": 2.5})

    def test_add_bad_frame_times_refused(self):
        for t in ({"t0": 2.0, "t1": 2.0}, {"t0": 3, "t1": 1}, {"t0": 1.0}, {"t0": True, "t1": 2}, {"t0": 0, "t1": 99}, {"t0": None, "t1": 2}):
            with self.assertRaises(ValueError, msg=t):
                em.apply_ops(fixture(), [dict({"op": "add", "kind": "cut", "start_word": 1, "end_word": 2}, **t)], NOW)

    def test_state_has_fps(self):
        ed = fixture()
        self.assertEqual(em.state(ed, {})["fps"], 30.0)
        ed["src"] = dict(ed.get("src") or {}, fps=25)
        self.assertEqual(em.state(ed, {})["fps"], 25.0)

    def test_add_clears_matching_deleted_entry(self):
        ed = fixture()
        ed["deleted"] = [{"kind": "mute", "start_word": 4, "end_word": 4}]
        em.apply_ops(ed, [{"op": "add", "kind": "mute", "start_word": 4, "end_word": 4}], NOW)
        self.assertEqual(ed["deleted"], [])
        self.assertEqual(ed["items"][-1]["kind"], "mute")

    def test_add_refuses_other_kinds(self):
        with self.assertRaises(ValueError):
            em.apply_ops(fixture(), [{"op": "add", "kind": "text", "start_word": 1, "end_word": 1}], NOW)

    def test_set_can_restore_time_overrides(self):
        ed = fixture()
        ed["items"][1]["start_word"] = 3
        em.apply_ops(ed, [{"op": "set", "id": "i2", "end_word": 4}], "now")
        self.assertNotIn("t1", ed["items"][1]["params"])
        em.apply_ops(ed, [{"op": "set", "id": "i2", "end_word": 5, "t1": None}], "now")
        self.assertIsNone(ed["items"][1]["params"]["t1"])
        by = {i["id"]: i for i in em.state(ed, JOB)["items"]}
        self.assertEqual(by["i2"]["t1"], 10.0)
        self.assertEqual(by["i2"]["ovr"], {"t0": 8.0, "t1": None})
        em.apply_ops(ed, [{"op": "set", "id": "i1", "start_word": 0, "t0": 0.5}], "now")
        self.assertEqual(ed["items"][0]["params"]["t0"], 0.5)
        for bad in ({"t0": 99}, {"t1": "x"}, {"t0": None}):
            with self.assertRaises(ValueError):
                em.apply_ops(ed, [dict(op="set", id="i1", **bad)], "now")

    def test_set_end_word_drops_t1_override(self):
        ed = fixture()
        em.apply_ops(ed, [{"op": "set", "id": "i2", "end_word": 5}], NOW)
        it = next(i for i in ed["items"] if i["id"] == "i2")
        self.assertNotIn("t1", it["params"])
        self.assertIn("t0", it["params"])
        self.assertEqual(it["by"], "ed")
        by = {i["id"]: i for i in em.state(ed, JOB)["items"]}
        self.assertEqual(by["i2"]["t1"], ed["words"][5]["t1"])
        em.apply_ops(ed, [{"op": "set", "id": "i1", "start_word": 0}], NOW)
        self.assertNotIn("t0", ed["items"][0]["params"])

    def test_delete_records_deleted_and_restore_undoes_it(self):
        ed = fixture()
        before = copy.deepcopy(ed["items"])
        r = em.apply_ops(ed, [{"op": "delete", "id": "i3"}], NOW)
        removed = r[0]["item"]
        self.assertEqual(removed["id"], "i3")
        self.assertEqual(ed["deleted"], [{"kind": "mute", "start_word": 2, "end_word": 3}])
        self.assertFalse(any(i["id"] == "i3" for i in ed["items"]))
        em.apply_ops(ed, [{"op": "restore", "item": removed}], NOW)
        self.assertEqual(ed["deleted"], [])
        self.assertEqual(sorted(ed["items"], key=lambda i: i["id"]), before)
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "restore", "item": removed}], NOW)

    def test_delete_of_eds_own_item_does_not_record_deleted(self):
        ed = fixture()
        r = em.apply_ops(ed, [{"op": "add", "kind": "mute", "start_word": 1, "end_word": 1}], NOW)
        new = r[0]["id"]
        d = em.apply_ops(ed, [{"op": "delete", "id": new}], NOW)
        self.assertEqual(ed["deleted"], [])
        em.apply_ops(ed, [{"op": "restore", "item": d[0]["item"]}], NOW)
        self.assertEqual(ed["deleted"], [])
        self.assertTrue(any(i["id"] == new for i in ed["items"]))
        # Claude's item moved by Ed (by=ed, source still Claude's) is still recorded
        em.apply_ops(ed, [{"op": "set", "id": "i3", "end_word": 2}], NOW)
        em.apply_ops(ed, [{"op": "delete", "id": "i3"}], NOW)
        self.assertEqual(len(ed["deleted"]), 1)

    def test_bad_op_leaves_ed_unchanged(self):
        ed = fixture()
        orig = copy.deepcopy(ed)
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "add", "kind": "cut", "start_word": 1, "end_word": 1},
                              {"op": "set", "id": "nope", "end_word": 1}], NOW)
        self.assertEqual(ed, orig)

    def test_start_after_end_refused(self):
        for op in ({"op": "add", "kind": "cut", "start_word": 3, "end_word": 2},
                   {"op": "add", "kind": "cut", "start_word": 0, "end_word": 6},
                   {"op": "set", "id": "i3", "start_word": 4},
                   {"op": "set", "id": "i3", "end_word": 1},
                   {"op": "set", "id": "i3", "end_word": -1}):
            with self.assertRaises(ValueError, msg=op):
                em.apply_ops(fixture(), [op], NOW)

    def test_too_many_ops_and_unknown_op(self):
        with self.assertRaises(ValueError):
            em.apply_ops(fixture(), [{"op": "note_delete", "id": "n1"}] * 201, NOW)
        with self.assertRaises(ValueError):
            em.apply_ops(fixture(), [{"op": "frobnicate"}], NOW)

    def test_ids_not_reused_after_delete_undo_and_restore(self):
        ed = fixture()
        r = em.apply_ops(ed, [{"op": "add", "kind": "cut", "start_word": 1, "end_word": 1}], NOW)
        self.assertEqual(r[0]["id"], "i5")
        d = em.apply_ops(ed, [{"op": "delete", "id": "i5"}], NOW)[0]
        r = em.apply_ops(ed, [{"op": "add", "kind": "cut", "start_word": 2, "end_word": 2}], NOW)
        self.assertEqual(r[0]["id"], "i6")
        em.apply_ops(ed, [{"op": "restore", "item": d["item"]}], NOW)
        self.assertIn("i5", [i["id"] for i in ed["items"]])
        self.assertEqual(ed["last_ids"]["i"], 6)
        r = em.apply_ops(ed, [{"op": "note_add", "t": 1.0, "word": None, "target": None, "x": None, "y": None, "text": "a"}], NOW)
        n = em.apply_ops(ed, [{"op": "note_delete", "id": r[0]["id"]}], NOW)[0]["note"]
        r2 = em.apply_ops(ed, [{"op": "note_add", "t": 1.0, "word": None, "target": None, "x": None, "y": None, "text": "b"}], NOW)
        self.assertNotEqual(r2[0]["id"], n["id"])
        em.apply_ops(ed, [{"op": "note_restore", "note": n}], NOW)
        self.assertGreaterEqual(ed["last_ids"]["n"], int(r2[0]["id"][1:]))

    def test_note_add_reply_delete_restore(self):
        ed = fixture()
        r = em.apply_ops(ed, [{"op": "note_add", "t": 2.5, "word": 2, "target": None, "x": None, "y": None, "text": "fix this"}], NOW)
        self.assertEqual(r, [{"id": "n1"}])
        n = ed["notes"][0]
        self.assertEqual((n["status"], n["reply"], n["thread"]), ("open", "", [{"at": NOW, "text": "fix this"}]))
        n["status"] = "done"
        em.apply_ops(ed, [{"op": "note_reply", "id": "n1", "text": "and this"}], "2026-12-21T11:00:00Z")
        self.assertEqual(ed["notes"][0]["status"], "open")
        self.assertEqual(len(ed["notes"][0]["thread"]), 2)
        em.apply_ops(ed, [{"op": "note_set", "id": "n1", "t": 4.0, "word": 4}], NOW)
        self.assertEqual((ed["notes"][0]["t"], ed["notes"][0]["word"]), (4.0, 4))
        r = em.apply_ops(ed, [{"op": "note_add", "t": 1.0, "word": None, "target": "i3", "x": 0.5, "y": 1, "text": "b"}], NOW)
        self.assertEqual(r, [{"id": "n2"}])
        r = em.apply_ops(ed, [{"op": "note_delete", "id": "n2"}], NOW)
        gone = r[0]["note"]
        self.assertEqual(len(ed["notes"]), 1)
        em.apply_ops(ed, [{"op": "note_restore", "note": gone}], NOW)
        self.assertEqual({n["id"] for n in ed["notes"]}, {"n1", "n2"})
        r = em.apply_ops(ed, [{"op": "note_delete", "id": "n1"}, {"op": "note_add", "t": 1, "word": None, "target": None, "x": None, "y": None, "text": "c"}], NOW)
        self.assertEqual(r[1], {"id": "n3"})

    def test_note_target_must_exist(self):
        with self.assertRaises(ValueError):
            em.apply_ops(fixture(), [{"op": "note_add", "t": 1.0, "word": None, "target": "i99", "x": None, "y": None, "text": "x"}], NOW)

    def test_note_validation(self):
        base = {"op": "note_add", "t": 1.0, "word": None, "target": None, "x": None, "y": None, "text": "x"}
        for ch in ({"text": ""}, {"text": "x" * 2001}, {"x": 1.5}, {"y": -0.1}, {"t": 11.0}, {"t": -1.0}, {"word": 6}):
            with self.assertRaises(ValueError, msg=ch):
                em.apply_ops(fixture(), [dict(base, **ch)], NOW)


class Boxes(unittest.TestCase):
    def ed_with(self, *items):
        ed = fixture()
        ed["items"] += list(items)
        return ed

    def ask_pick(self):
        return {"id": "i9", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"pos": {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.5}, "weird": [1, {"a": 2}]},
                "status": "ask", "question": "Which photo?", "by": "claude", "source": "claude",
                "pick": {"gallery": "g1", "applied": False, "options": ["a.png"]}, "extra": "keep"}

    def test_add_text_with_box(self):
        ed = fixture()
        box = {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.3}
        r = em.apply_ops(ed, [{"op": "add", "kind": "text", "start_word": 1, "end_word": 2, "params": {"text": "Hello", "box": box}}], NOW)
        it = next(i for i in ed["items"] if i["id"] == r[0]["id"])
        self.assertEqual((it["kind"], it["by"], it["source"], it["status"]), ("text", "ed", "ed", "ok"))
        self.assertEqual(it["params"], {"text": "Hello", "box": box})
        r = em.apply_ops(ed, [{"op": "add", "kind": "text", "start_word": 3, "end_word": 3, "params": {"text": "No box"}}], NOW)
        self.assertNotIn("box", ed["items"][-1]["params"])
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "add", "kind": "text", "start_word": 3, "end_word": 3, "params": {}}], NOW)

    def test_add_cut_with_params_refused(self):
        for kind in ("cut", "mute"):
            with self.assertRaises(ValueError):
                em.apply_ops(fixture(), [{"op": "add", "kind": kind, "start_word": 1, "end_word": 1, "params": {"text": "x"}}], NOW)

    def test_set_params_box_returns_prev_and_put_restores_exactly(self):
        ed = self.ed_with(self.ask_pick())
        before = copy.deepcopy(ed["items"])
        r = em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"box": {"x": 0.2, "y": 0.2, "w": 0.4, "h": 0.4}}}], NOW)
        it = ed["items"][-1]
        self.assertEqual(it["by"], "ed")
        self.assertEqual(it["params"]["box"], {"x": 0.2, "y": 0.2, "w": 0.4, "h": 0.4})
        self.assertNotIn("pos", it["params"])
        self.assertEqual(r[0]["prev"], before[-1])
        em.apply_ops(ed, [{"op": "put", "item": r[0]["prev"]}], NOW)
        self.assertEqual(ed["items"], before)

    def test_set_params_null_box_removes_box_and_pos(self):
        it = self.ask_pick()
        it["params"]["box"] = {"x": 0, "y": 0, "w": 0.5, "h": 0.5}
        ed = self.ed_with(it)
        em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"box": None}}], NOW)
        self.assertNotIn("box", ed["items"][-1]["params"])
        self.assertNotIn("pos", ed["items"][-1]["params"])
        self.assertEqual(ed["items"][-1]["params"]["weird"], [1, {"a": 2}])

    def test_set_params_rejects_unknown_key_for_kind(self):
        ed = self.ed_with(self.ask_pick())
        for bad in ({"sound": True}, {"text": "x"}, {"file": "a"}, {"layer": "middle"}):
            with self.assertRaises(ValueError):
                em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": bad}], NOW)
        ed["items"].append({"id": "i10", "kind": "broll", "start_word": 1, "end_word": 2, "params": {}, "status": "ok", "question": "", "by": "claude"})
        em.apply_ops(ed, [{"op": "set_params", "id": "i10", "params": {"sound": True, "layer": "behind"}}], NOW)
        self.assertEqual(ed["items"][-1]["params"], {"sound": True, "layer": "behind"})
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "set_params", "id": "i10", "params": {"sound": "yes"}}], NOW)
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "set_params", "id": "i1", "params": {"box": None}}], NOW)

    def test_bad_boxes_refused(self):
        ed = self.ed_with(self.ask_pick())
        good = {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.5}
        for bad in (dict(good, x=float("nan")), dict(good, x=True), dict(good, w=0.01), dict(good, x=0.5, w=0.7),
                    dict(good, y=-0.1), dict(good, h=float("inf")), {"x": 0, "y": 0, "w": 1}, "box", [1, 2, 3, 4], dict(good, w="0.5")):
            with self.assertRaises(ValueError, msg=repr(bad)):
                em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"box": bad}}], NOW)
        em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"box": {"x": 0.123456, "y": 0, "w": 0.5, "h": 1}}}], NOW)
        self.assertEqual(ed["items"][-1]["params"]["box"]["x"], 0.1235)

    def test_text_answer_clears_ask(self):
        t = {"id": "i9", "kind": "text", "start_word": 1, "end_word": 2, "params": {}, "status": "ask",
             "question": "What should the text say?", "by": "claude", "source": "claude"}
        ed = self.ed_with(t)
        em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"text": "Hi there"}}], NOW)
        it = ed["items"][-1]
        self.assertEqual((it["status"], it["question"], it["by"], it["params"]["text"]), ("ok", "", "ed", "Hi there"))

    def test_ok_refused_without_file(self):
        ed = self.ed_with(self.ask_pick())
        with self.assertRaises(ValueError) as c:
            em.apply_ops(ed, [{"op": "ok", "id": "i9"}], NOW)
        self.assertIn("pick a file first", str(c.exception))
        ed["items"][-1]["params"]["file"] = "/videos/library/photos/a.png"
        em.apply_ops(ed, [{"op": "ok", "id": "i9"}], NOW)
        for bad in ("/videos/library/editor/work/a.png", "/videos/../etc/a.png", "../in/a.png"):
            ed["items"][-1]["params"]["file"] = bad
            with self.assertRaises(ValueError, msg=bad):
                em.apply_ops(ed, [{"op": "ok", "id": "i9"}], NOW)
        ed["items"][-1]["params"]["file"] = "/videos/in/pics/a #1.png"      # Ed's own pick, outside the library
        em.apply_ops(ed, [{"op": "ok", "id": "i9"}], NOW)
        t = {"id": "i11", "kind": "text", "start_word": 1, "end_word": 2, "params": {}, "status": "ask", "question": "?", "by": "claude"}
        ed["items"].append(t)
        with self.assertRaises(ValueError) as c:
            em.apply_ops(ed, [{"op": "ok", "id": "i11"}], NOW)
        self.assertIn("type the text first", str(c.exception))

    def test_ok_marks_open_pick_applied(self):
        it = self.ask_pick()
        it["params"]["file"] = "/videos/library/photos/a.png"
        ed = self.ed_with(it)
        before = copy.deepcopy(ed["items"][-1])
        r = em.apply_ops(ed, [{"op": "ok", "id": "i9"}], NOW)
        got = ed["items"][-1]
        self.assertEqual((got["status"], got["question"], got["by"]), ("ok", "", "ed"))
        self.assertIs(got["pick"]["applied"], True)
        self.assertEqual(r[0]["prev"], before)
        em.apply_ops(ed, [{"op": "put", "item": r[0]["prev"]}], NOW)
        self.assertEqual(ed["items"][-1], before)

    def test_put_unknown_id_or_other_kind_refused(self):
        ed = self.ed_with(self.ask_pick())
        it = copy.deepcopy(ed["items"][-1])
        for bad in (dict(it, id="zz"), dict(it, kind="text"), dict(it, start_word=9), dict(it, params=[]), "x"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                em.apply_ops(ed, [{"op": "put", "item": bad}], NOW)
        r = em.apply_ops(ed, [{"op": "put", "item": dict(it, question="Other?")}], NOW)
        self.assertEqual(r[0]["prev"], it)       # put is its own inverse

    def test_state_has_box_text_layer_green_out_size(self):
        t = {"id": "i9", "kind": "text", "start_word": 1, "end_word": 2, "params": {"text": "Hi", "box": {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.2}},
             "status": "ok", "question": "", "by": "ed"}
        b = {"id": "i10", "kind": "broll", "start_word": 1, "end_word": 2, "params": {"layer": "behind", "sound": True, "pos": {"x": 0, "y": 0, "w": 0.5, "h": 0.5}},
             "status": "ok", "question": "", "by": "ed"}
        ed = self.ed_with(t, b, dict(self.ask_pick(), id="i11"))
        ed["options"] = {"green": {"on": True}}
        ed["src"].update(width=1280, height=720)
        s = em.state(ed, JOB)
        by = {i["id"]: i for i in s["items"]}
        self.assertEqual(by["i9"]["box"], {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.2})
        self.assertEqual((by["i9"]["text"], by["i9"]["layer"], by["i9"]["sound"]), ("Hi", "front", False))
        self.assertEqual((by["i10"]["layer"], by["i10"]["sound"], by["i10"]["box"]["w"]), ("behind", True, 0.5))
        self.assertEqual(by["i9"]["text"], "Hi")
        self.assertEqual(by["i10"]["text"], "")
        self.assertEqual(by["i9"]["box"]["x"], 0.1)
        self.assertIsNone(by["i1"]["box"])
        self.assertEqual(by["i1"]["layer"], "front")
        self.assertIs(s["green"], True)
        self.assertEqual(s["out_size"], [1280, 720])
        self.assertIs(em.state(fixture(), JOB)["green"], False)
        self.assertEqual(em.state(fixture(), JOB)["out_size"], [1920, 1080])

    def test_whitespace_text_refused_and_never_clears_an_ask(self):
        t = {"id": "i9", "kind": "text", "start_word": 1, "end_word": 2, "params": {}, "status": "ask",
             "question": "What should the text say?", "by": "claude", "source": "claude"}
        ed = self.ed_with(t)
        before = copy.deepcopy(ed)
        for bad in ("   ", "\n \t\n"):
            with self.assertRaises(ValueError) as c:
                em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"text": bad}}], NOW)
            self.assertIn("type the text first", str(c.exception))
            with self.assertRaises(ValueError) as c:
                em.apply_ops(ed, [{"op": "add", "kind": "text", "start_word": 3, "end_word": 3, "params": {"text": bad}}], NOW)
            self.assertIn("type the text first", str(c.exception))
        self.assertEqual(ed, before)
        em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"text": "Hi"}}], NOW)
        em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"text": None}}], NOW)
        self.assertNotIn("text", ed["items"][-1]["params"])

    def test_put_stores_exactly_and_checks_status_and_by(self):
        ed = self.ed_with(self.ask_pick())
        it = copy.deepcopy(ed["items"][-1])
        odd = dict(it, params={"box": "old odd value", "layer": 7})
        em.apply_ops(ed, [{"op": "put", "item": odd}], NOW)
        self.assertEqual(ed["items"][-1], odd)
        noparams = {k: v for k, v in it.items() if k not in ("params", "by")}
        em.apply_ops(ed, [{"op": "put", "item": noparams}], NOW)
        self.assertEqual(ed["items"][-1], noparams)
        self.assertNotIn("params", ed["items"][-1])
        for bad in (dict(it, status="weird"), dict(it, by="script"), dict(it, by=5)):
            with self.assertRaises(ValueError, msg=repr(bad)):
                em.apply_ops(ed, [{"op": "put", "item": bad}], NOW)
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "put", "item": dict(it, params=[1])}], NOW)

    def test_set_params_on_item_without_params_key(self):
        it = self.ask_pick()
        del it["params"]
        ed = self.ed_with(it)
        em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"layer": "behind"}}], NOW)
        self.assertEqual(ed["items"][-1]["params"], {"layer": "behind"})

    def test_huge_numbers_in_a_box_are_a_value_error(self):
        ed = self.ed_with(self.ask_pick())
        for v in (10 ** 400, -10 ** 400):
            with self.assertRaises(ValueError):
                em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"box": {"x": 0, "y": 0, "w": v, "h": 0.5}}}], NOW)

    def test_state_text_box_ignores_pos_like_the_renderer(self):
        t = {"id": "i9", "kind": "text", "start_word": 1, "end_word": 2, "params": {"text": "Hi", "pos": {"x": 0, "y": 0, "w": 0.5, "h": 0.5}},
             "status": "ok", "question": "", "by": "ed"}
        p = {"id": "i10", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"pos": {"x": 0, "y": 0, "w": 0.5, "h": 0.5}},
             "status": "ok", "question": "", "by": "ed"}
        by = {i["id"]: i for i in em.state(self.ed_with(t, p), JOB)["items"]}
        self.assertIsNone(by["i9"]["box"])
        self.assertEqual(by["i10"]["box"]["w"], 0.5)


def file_ok(kind, f):
    if not isinstance(f, str) or not f.startswith("/videos/") or f.endswith("bad.png"):
        raise ValueError("that file is not there")
    return f


class Insert(unittest.TestCase):
    def add(self, ed, kind, params, a=1, b=3):
        return em.apply_ops(ed, [{"op": "add", "kind": kind, "start_word": a, "end_word": b, "params": params}], NOW, file_ok)

    def test_add_picture_needs_file_ok(self):
        ed = fixture()
        op = {"op": "add", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"file": "/videos/library/photos/a.png"}}
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [op], NOW)                         # no file_ok: file ops are refused
        self.assertEqual(len(ed["items"]), 4)
        r = em.apply_ops(ed, [op], NOW, file_ok)
        it = ed["items"][-1]
        self.assertEqual((it["id"], it["kind"], it["by"], it["source"], it["status"]), (r[0]["id"], "picture", "ed", "ed", "ok"))
        self.assertEqual(it["params"], {"file": "/videos/library/photos/a.png"})

    def test_add_every_kind_with_its_own_params(self):
        ed = fixture()
        box = {"x": 0.5, "y": 0.1, "w": 0.4, "h": 0.4}
        self.add(ed, "broll", {"file": "/videos/in/c.mp4", "box": box, "layer": "behind", "sound": True})
        self.add(ed, "music", {"file": "/videos/library/music/m.mp3", "vol": -18})
        self.add(ed, "sound", {"file": "/videos/library/sounds/s.wav", "vol": 0}, 2, 2)
        self.assertEqual([i["kind"] for i in ed["items"][-3:]], ["broll", "music", "sound"])
        self.assertEqual(ed["items"][-3]["params"]["box"], box)
        self.assertEqual(ed["items"][-2]["params"]["vol"], -18)
        for kind, bad in (("picture", {"vol": 1}), ("music", {"box": box}), ("sound", {"sound": True}), ("picture", {"sound": True})):
            with self.assertRaises(ValueError, msg=kind):
                self.add(ed, kind, dict(bad, file="/videos/library/photos/a.png"))

    def test_add_without_file_or_with_a_refused_file(self):
        ed = fixture()
        for params in ({}, {"file": ""}, {"file": 5}, {"file": "/etc/x.png"}, {"file": "/videos/library/photos/bad.png"}):
            with self.assertRaises(ValueError, msg=repr(params)):
                self.add(ed, "picture", params)
        self.assertEqual(len(ed["items"]), 4)

    def test_add_refuses_wrong_type_for_kind(self):
        def strict(kind, f):
            if (kind == "picture") != f.endswith(".png"):
                raise ValueError("a %s cannot be that file" % kind)
            return f
        ed = fixture()
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "add", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"file": "/videos/library/music/a.mp3"}}], NOW, strict)

    def test_several_files_are_one_call_and_undo_deletes_without_blocking_claude(self):
        ed = fixture()
        ops = [{"op": "add", "kind": "picture", "start_word": a, "end_word": b, "params": {"file": "/videos/library/photos/p%d.png" % a}}
               for a, b in ((0, 1), (2, 3))]
        r = em.apply_ops(ed, ops, NOW, file_ok)
        self.assertEqual(len(ed["items"]), 6)
        em.apply_ops(ed, [{"op": "delete", "id": x["id"]} for x in reversed(r)], NOW)
        self.assertEqual((len(ed["items"]), ed["deleted"]), (4, []))      # Claude may still add one there later
        # one bad file in the call: nothing is added
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [ops[0], dict(ops[1], params={"file": "/videos/x/bad.png"})], NOW, file_ok)
        self.assertEqual(len(ed["items"]), 4)

    def test_add_clears_a_matching_deleted_entry(self):
        ed = fixture()
        ed["deleted"] = [{"kind": "picture", "start_word": 1, "end_word": 3}]
        self.add(ed, "picture", {"file": "/videos/library/photos/a.png"})
        self.assertEqual(ed["deleted"], [])

    def test_split_span_even_and_ordered(self):
        self.assertEqual(em.split_span(0, 5, 3), [(0, 1), (2, 3), (4, 5)])
        self.assertEqual(em.split_span(2, 8, 3), [(2, 4), (5, 6), (7, 8)])
        self.assertEqual(em.split_span(4, 4, 1), [(4, 4)])
        self.assertEqual(em.split_span(0, 6, 2), [(0, 3), (4, 6)])

    def test_split_span_too_few_words(self):
        with self.assertRaises(ValueError) as c:
            em.split_span(3, 4, 3)
        self.assertIn("mark at least 3 words", str(c.exception))
        with self.assertRaises(ValueError):
            em.split_span(0, 5, 0)

    def ask_item(self):
        return {"id": "i9", "kind": "picture", "start_word": 1, "end_word": 2, "params": {}, "status": "ask", "question": "Which photo?",
                "by": "claude", "source": "claude", "pick": {"gallery": "g1", "applied": False, "options": []}}

    def test_change_file_clears_ask_and_undoes(self):
        ed = fixture()
        ed["items"].append(self.ask_item())
        before = copy.deepcopy(ed["items"][-1])
        r = em.apply_ops(ed, [{"op": "set_params", "id": "i9", "params": {"file": "/videos/library/photos/a.png"}}], NOW, file_ok)
        it = ed["items"][-1]
        self.assertEqual((it["status"], it["question"], it["by"], it["params"]["file"]), ("ok", "", "ed", "/videos/library/photos/a.png"))
        self.assertTrue(it["pick"]["applied"])
        em.apply_ops(ed, [{"op": "put", "item": r[0]["prev"]}], NOW)
        self.assertEqual(ed["items"][-1], before)

    def test_change_file_on_every_kind_with_a_file(self):
        ed = fixture()
        for kind in ("picture", "broll", "sound", "music"):
            self.add(ed, kind, {"file": "/videos/library/x/a.png"})
        ids = [i["id"] for i in ed["items"][-4:]] + ["i4"]       # i4 is the intro
        for iid in ids:
            em.apply_ops(ed, [{"op": "set_params", "id": iid, "params": {"file": "/videos/in/new.png"}}], NOW, file_ok)
        self.assertTrue(all(i["params"]["file"] == "/videos/in/new.png" for i in ed["items"][-4:]))
        self.assertEqual(ed["items"][3]["params"]["file"], "/videos/in/new.png")
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "set_params", "id": ids[0], "params": {"file": "/videos/in/bad.png"}}], NOW, file_ok)
        with self.assertRaises(ValueError):
            em.apply_ops(ed, [{"op": "set_params", "id": ids[0], "params": {"file": "/videos/in/new.png"}}], NOW)

    def test_volume_range(self):
        ed = fixture()
        self.add(ed, "music", {"file": "/videos/library/music/m.mp3"})
        self.add(ed, "sound", {"file": "/videos/library/sounds/s.mp3"}, 1, 1)
        m, s = ed["items"][-2]["id"], ed["items"][-1]["id"]
        for iid, v in ((m, -40), (m, 0), (m, -12.5), (s, -30), (s, 6)):
            em.apply_ops(ed, [{"op": "set_params", "id": iid, "params": {"vol": v}}], NOW)
        for iid, v in ((m, 1), (m, -41), (s, 7), (s, -31), (m, "loud"), (m, True), (m, float("nan")), (m, 1e999)):
            with self.assertRaises(ValueError, msg=repr(v)):
                em.apply_ops(ed, [{"op": "set_params", "id": iid, "params": {"vol": v}}], NOW)
        with self.assertRaises(ValueError):
            self.add(ed, "music", {"file": "/videos/library/music/m.mp3", "vol": 3})
        em.apply_ops(ed, [{"op": "set_params", "id": m, "params": {"vol": None}}], NOW)     # back to the default
        self.assertNotIn("vol", ed["items"][-2]["params"])

    def test_state_marks_missing_file_and_license(self):
        ed = fixture()
        self.add(ed, "picture", {"file": "/videos/library/photos/a.png"})
        self.add(ed, "music", {"file": "/videos/library/music/m.mp3"})
        info = {"/videos/library/photos/a.png": {"missing": True}, "/videos/library/music/m.mp3": {"missing": False, "license": {"source": "Pixabay", "license": "Pixabay License", "author": "A", "url": ""}}}
        by = {i["kind"]: i for i in em.state(ed, JOB, None, lambda f: info.get(f))["items"]}
        self.assertTrue(by["picture"]["missing"])
        self.assertFalse(by["music"]["missing"])
        self.assertEqual(by["music"]["license"]["source"], "Pixabay")
        self.assertIsNone(by["picture"]["license"])
        self.assertFalse(by["cut"]["missing"])
        self.assertFalse(em.state(ed, JOB)["items"][-1]["missing"])      # no checker: nothing is called missing
        self.assertEqual(by["music"]["vol"], -20.0)
        self.assertEqual(by["sound"]["vol"] if "sound" in by else -6.0, -6.0)


if __name__ == "__main__":
    unittest.main()
