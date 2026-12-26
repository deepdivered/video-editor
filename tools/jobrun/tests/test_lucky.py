import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "marker"))

from jobrun import lucky  # noqa: E402
from jobrun import verify  # noqa: E402


def flag(i, s, e, **kw):
    m = {"id": i, "mode": "N", "start": s, "end": e, "by": "claude",
         "reason": "Nudity: possible nudity left in", "note": verify.LEFT_NOTE}
    m.update(kw)
    return m


def leave(i, s, e, **kw):
    m = {"id": i, "mode": "C", "start": s, "end": e, "by": "claude",
         "reason": "Nudity: Claude would leave"}
    m.update(kw)
    return m


def story(i, s, e, **kw):
    m = {"id": i, "mode": "C", "start": s, "end": e, "by": "claude",
         "reason": "Heavy petting: story matters", "note": "she tells him the truth"}
    m.update(kw)
    return m


def by_id(marks, i):
    return [m for m in marks if m["id"] == i][0]


class Items(unittest.TestCase):
    def test_kinds_and_order(self):
        marks = [story("s", 100, 130), flag("f", 10, 12), leave("l", 50, 60),
                 {"id": "x", "mode": "C", "start": 1, "end": 2, "by": "claude",
                  "reason": "Swear word: detector hit"}]
        items = lucky.lucky_items(marks)
        self.assertEqual([(i["id"], i["kind"]) for i in items],
                         [("f", "flag"), ("l", "leave_cut"), ("s", "story_cut")])
        self.assertEqual(items[0]["category"], "Nudity")
        self.assertEqual((items[1]["start"], items[1]["end"]), (50, 60))

    def test_items_exclude_ok_and_ed(self):
        marks = [flag("a", 1, 2, status="ok"), flag("b", 3, 4, status="done"),
                 flag("c", 5, 6, by="ed"), leave("d", 7, 9, by="ed"),
                 story("e", 10, 20, status="ok"), flag("g", 30, 31)]
        self.assertEqual([i["id"] for i in lucky.lucky_items(marks)], ["g"])

    def test_items_exclude_touched_and_open(self):
        marks = [flag("a", 1, 2, touched=True), leave("b", 7, 9, status="open"),
                 story("c", 10, 20, touched=True), leave("d", 30, 40)]
        self.assertEqual([i["id"] for i in lucky.lucky_items(marks)], ["d"])

    def test_system_note_only_is_not_a_story_cut(self):
        from jobrun import reasons
        marks = [story("s", 10, 20, note=reasons.STORY_LEFT_OUT),
                 story("t", 30, 40, note=reasons.STORY_LEFT_OUT + " · she tells him")]
        items = lucky.lucky_items(marks)
        self.assertEqual([(i["id"], i["kind"]) for i in items], [("t", "story_cut")])


class Apply(unittest.TestCase):
    def one(self, marks, **ans):
        items = lucky.lucky_items(marks)
        return lucky.apply_lucky(marks, items, [ans])

    def test_flag_ok(self):
        new, lines = self.one([flag("f", 65, 70)], id="f", decision="ok")
        self.assertEqual(by_id(new, "f")["status"], "ok")
        self.assertEqual(lines, ["Lucky: flag at 1:05–1:10 OK, no nudity seen"])

    def test_flag_cut(self):
        new, lines = self.one([flag("f", 65, 70)], id="f", decision="cut")
        self.assertEqual(by_id(new, "f")["status"], "done")
        c = [m for m in new if m["mode"] == "C"][0]
        self.assertEqual((c["start"], c["end"], c["by"]), (64.5, 70.5, "claude"))
        self.assertEqual(c["reason"], "Nudity: lucky check")
        self.assertEqual(lines, ["Lucky: cut 1:05–1:10 (flagged)"])

    def test_flag_cut_clamped(self):
        new, _ = self.one([flag("f", 0.2, 3)], id="f", decision="cut")
        self.assertEqual([m for m in new if m["mode"] == "C"][0]["start"], 0)

    def test_unsure_flag_cuts(self):
        new, lines = self.one([flag("f", 65, 70)], id="f", decision="ok", unsure=True)
        c = [m for m in new if m["mode"] == "C"][0]
        self.assertEqual(c["reason"], "Nudity: Claude unsure")
        self.assertEqual(lines, ["Lucky: cut 1:05–1:10 (unsure)"])

    def test_remove(self):
        new, lines = self.one([leave("l", 50, 60)], id="l", decision="remove")
        self.assertEqual(new, [])
        self.assertEqual(lines, ["Lucky: removed cut 0:50–1:00 (none of it seen)"])

    def test_unsure_remove_keeps(self):
        new, lines = self.one([leave("l", 50, 60)], id="l", decision="remove", unsure=True)
        self.assertEqual(len(new), 1)
        self.assertEqual(lines, ["Lucky: kept cut 0:50–1:00"])

    def test_keep_leave_cut(self):
        new, lines = self.one([leave("l", 50, 60)], id="l", decision="keep")
        self.assertEqual(len(new), 1)
        self.assertEqual(lines, ["Lucky: kept cut 0:50–1:00"])

    def test_story_keep(self):
        new, lines = self.one([story("s", 100, 130)], id="s", decision="keep")
        self.assertEqual(new, [story("s", 100, 130)])
        self.assertEqual(lines, ["Lucky: kept cut 1:40–2:10"])

    def test_split(self):
        new, lines = self.one([story("s", 100, 130)], id="s", decision="split",
                              keep=[110, 115])
        self.assertEqual(len(new), 2)
        a, b = new
        self.assertEqual((a["id"], a["start"], a["end"]), ("s", 100, 110))
        self.assertEqual((b["start"], b["end"]), (115, 130))
        self.assertNotEqual(b["id"], "s")
        for h in (a, b):
            self.assertEqual(h["reason"], "Heavy petting: story matters")
            self.assertEqual(h["note"], "she tells him the truth")
        self.assertEqual(lines, ["Lucky: kept 1:50–1:55 inside the cut 1:40–2:10 (story moment)"])

    def test_split_bad_window_keeps_whole(self):
        for keep in ([90, 110], [110, 140], [115, 110], [110, 110.8], [None, 5], "x"):
            new, lines = self.one([story("s", 100, 130)], id="s", decision="split", keep=keep)
            self.assertEqual(new, [story("s", 100, 130)], keep)
            self.assertEqual(lines, ["Lucky: split refused, cut 1:40–2:10 kept whole"], keep)

    def test_split_refused_in_recheck(self):
        marks = [story("s", 100, 130)]
        new, lines = lucky.apply_lucky(marks, lucky.lucky_items(marks),
                                       [{"id": "s", "decision": "split", "keep": [110, 115]}],
                                       recheck=True)
        self.assertEqual(new, marks)
        self.assertEqual(lines, ["Lucky: split refused, cut 1:40–2:10 kept whole"])

    def test_unsure_story_split_keeps(self):
        new, lines = self.one([story("s", 100, 130)], id="s", decision="split",
                              keep=[110, 115], unsure=True)
        self.assertEqual(len(new), 1)
        self.assertEqual(lines, ["Lucky: kept cut 1:40–2:10"])

    def test_eds_marks_untouched(self):
        marks = [flag("f", 5, 6)]
        items = lucky.lucky_items(marks)
        live = [flag("f", 5, 6, by="ed")]
        new, lines = lucky.apply_lucky(live, items, [{"id": "f", "decision": "cut"}])
        self.assertEqual(new, live)
        self.assertEqual(lines, [])

    def test_ok_status_untouched(self):
        marks = [leave("l", 5, 9)]
        items = lucky.lucky_items(marks)
        live = [leave("l", 5, 9, status="done")]
        new, lines = lucky.apply_lucky(live, items, [{"id": "l", "decision": "remove"}])
        self.assertEqual(new, live)
        self.assertEqual(lines, [])

    def test_missing_mark_skipped(self):
        marks = [flag("f", 5, 6)]
        items = lucky.lucky_items(marks)
        new, lines = lucky.apply_lucky([], items, [{"id": "f", "decision": "ok"}])
        self.assertEqual((new, lines), ([], []))
        new, lines = lucky.apply_lucky(marks, items, [{"id": "nope", "decision": "ok"}])
        self.assertEqual(new, marks)
        self.assertEqual(lines, [])

    def test_wrong_decision_for_kind_skipped(self):
        new, lines = self.one([flag("f", 5, 6)], id="f", decision="remove")
        self.assertEqual(new[0].get("status"), None)
        self.assertEqual(lines, [])

    def test_note_cleaned(self):
        _, lines = self.one([leave("l", 50, 60)], id="l", decision="keep",
                            note="  they talk at the door ")
        self.assertEqual(lines, ["Lucky: kept cut 0:50–1:00: they talk at the door"])
        _, lines = self.one([leave("l", 50, 60)], id="l", decision="keep",
                            note="a naked figure")
        self.assertEqual(lines, ["Lucky: kept cut 0:50–1:00: a naked figure"])  # may describe
        _, lines = self.one([leave("l", 50, 60)], id="l", decision="keep", note="x" * 121)
        self.assertEqual(lines, ["Lucky: kept cut 0:50–1:00"])

    def test_input_not_mutated(self):
        marks = [flag("f", 5, 6)]
        lucky.apply_lucky(marks, lucky.lucky_items(marks), [{"id": "f", "decision": "cut"}])
        self.assertEqual(marks, [flag("f", 5, 6)])


def sexcut(i, s, e, **kw):
    m = {"id": i, "mode": "C", "start": s, "end": e, "by": "claude",
         "reason": "Sex scene: guide lists it", "note": "she tells him the truth"}
    m.update(kw)
    return m


class Edges(unittest.TestCase):
    def run_one(self, marks, dur=None, **ans):
        items = lucky.lucky_items(marks)
        return lucky.apply_lucky(marks, items, [ans], dur=dur)

    def test_edges_item_for_nudity_cut(self):
        marks = [sexcut("a", 452.5, 517.0),
                 {"id": "b", "mode": "C", "start": 10, "end": 20, "by": "claude",
                  "reason": "Nudity: detector hit"},
                 leave("c", 30, 40), story("d", 50, 60),
                 sexcut("e", 70, 80, by="ed"), sexcut("f", 90, 95, touched=True),
                 {"id": "g", "mode": "C", "start": 100, "end": 105, "by": "claude",
                  "reason": "Swear word: detector hit"}]
        items = lucky.lucky_items(marks)
        self.assertEqual([(i["id"], i["kind"]) for i in items],
                         [("b", "edges"), ("c", "leave_cut"), ("d", "story_cut"), ("a", "edges")])
        a = [i for i in items if i["id"] == "a"][0]
        self.assertEqual((a["start"], a["end"]), (452.5, 517.0))

    def test_edges_trim_shorter(self):
        new, lines = self.run_one([sexcut("a", 452.5, 517.0)], id="a", decision="spans",
                                  spans=[[480.0, 484.0]])
        self.assertEqual([(m["id"], m["start"], m["end"]) for m in new], [("a", 479.5, 484.5)])
        self.assertEqual(new[0]["reason"], "Sex scene: guide lists it")
        self.assertEqual(lines, ["Lucky: cut 7:32–8:37 now 7:59–8:04 (checked start and stop)"])

    def test_edges_split_two_spans(self):
        new, lines = self.run_one([sexcut("a", 452.5, 517.0)], id="a", decision="spans",
                                  spans=[[455.0, 460.0], [470.0, 475.0]])
        self.assertEqual([(m["start"], m["end"]) for m in new], [(454.5, 460.5), (469.5, 475.5)])
        self.assertEqual(new[0]["id"], "a")
        self.assertNotIn(new[1]["id"], ("a", None))
        for m in new:
            self.assertEqual((m["reason"], m["note"], m["by"], m["mode"]),
                             ("Sex scene: guide lists it", "she tells him the truth", "claude", "C"))
        self.assertEqual(lines, ["Lucky: cut 7:32–8:37 now 7:34–7:40, 7:49–7:55 (checked start and stop)"])

    def test_edges_grow_capped(self):
        m = sexcut("a", 100, 120)
        new, lines = self.run_one([m], id="a", decision="spans", spans=[[90.0, 130.0]], dur=1000)
        self.assertEqual([(x["start"], x["end"]) for x in new], [(89.5, 130.5)])
        for spans in ([[89.9, 110]], [[100, 130.1]], [[110, 100]], [[100, 105], [104, 110]],
                      [[100, 101]] * 5, [], "x", [[1]]):
            new, lines = self.run_one([m], id="a", decision="spans", spans=spans)
            self.assertEqual(new, [m], spans)
            self.assertEqual(lines, ["Lucky: cut 1:40–2:00 kept as is (spans not usable)"], spans)

    def test_edges_clamped_to_film(self):
        new, _ = self.run_one([sexcut("a", 0.2, 20)], id="a", decision="spans",
                              spans=[[0.1, 19.9]], dur=20.0)
        self.assertEqual([(x["start"], x["end"]) for x in new], [(0.0, 20.0)])

    def test_edges_unsure_keeps(self):
        m = sexcut("a", 100, 120)
        new, lines = self.run_one([m], id="a", decision="spans", spans=[[105, 110]], unsure=True)
        self.assertEqual(new, [m])
        self.assertEqual(lines, ["Lucky: cut 1:40–2:00 checked, kept as is"])
        new, lines = self.run_one([m], id="a", decision="keep")
        self.assertEqual((new, lines), ([m], ["Lucky: cut 1:40–2:00 checked, kept as is"]))

    def test_edges_gap_under_1s_merged(self):
        new, lines = self.run_one([sexcut("a", 100, 140)], id="a", decision="spans",
                                  spans=[[105, 110], [111.5, 115]])
        self.assertEqual([(x["start"], x["end"]) for x in new], [(104.5, 115.5)])
        new, _ = self.run_one([sexcut("a", 100, 140)], id="a", decision="spans",
                              spans=[[105, 110], [112.0, 115]])
        self.assertEqual(len(new), 2)

    def test_edges_not_applied_in_recheck(self):
        m = sexcut("a", 100, 120)
        new, lines = lucky.apply_lucky([m], lucky.lucky_items([m]),
                                       [{"id": "a", "decision": "spans", "spans": [[105, 110]]}],
                                       recheck=True)
        self.assertEqual(new, [m])


if __name__ == "__main__":
    unittest.main()
