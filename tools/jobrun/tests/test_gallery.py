import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "marker"))

from jobrun import gallery  # noqa: E402
from jobrun import lucky  # noqa: E402
from jobrun import verify  # noqa: E402


def cut(i, s, e, **kw):
    m = {"id": i, "mode": "C", "start": s, "end": e}
    m.update(kw)
    return m


def frames_at(ts, mark_id="c1", side="end", edge=0.0):
    return [{"t": t, "group": "g", "mark_id": mark_id, "side": side, "edge": edge} for t in ts]


def steps(a, b):
    """a, a+0.5, ..., b (inclusive)."""
    out, t = [], a
    while t <= b + 1e-9:
        out.append(round(t, 1))
        t += 0.5
    return out


def ans(*pairs, notes=None):
    fr = [{"t": t, "choice": c, "note": "", "dots": []} for t, c in pairs]
    for n in notes or []:
        fr.append(dict({"choice": None, "note": "", "dots": []}, **n))
    return {"question": "q", "render": False, "frames": fr}


class EdgeFrames(unittest.TestCase):
    def test_edge_frames_window_and_clamp(self):
        marks = [cut("c1", 1.0, 20.0), {"id": "n1", "mode": "N", "start": 5, "end": 6}]
        fr = gallery.edge_frames(marks, 21.0)
        start = [f["t"] for f in fr if f["side"] == "start"]
        end = [f["t"] for f in fr if f["side"] == "end"]
        self.assertEqual(start, steps(0.0, 4.0))          # clamped at 0
        self.assertEqual(end, steps(17.0, 21.0))          # clamped at length
        self.assertTrue(all(f["mark_id"] == "c1" for f in fr))
        self.assertEqual({f["group"] for f in fr},
                         {"Cut 0:01.0–0:20.0, start", "Cut 0:01.0–0:20.0, end"})
        self.assertEqual({f["edge"] for f in fr if f["side"] == "start"}, {1.0})
        self.assertEqual({f["edge"] for f in fr if f["side"] == "end"}, {20.0})
        # only_id picks one cut
        marks.append(cut("c2", 452.94, 487.6))
        fr = gallery.edge_frames(marks, 600.0, only_id="c2")
        self.assertEqual(len(fr), 26)
        self.assertEqual(fr[0]["t"], 449.9)
        self.assertEqual(fr[0]["group"], "Cut 7:32.9–8:07.6, start")

    def test_dedupe_close_edges(self):
        marks = [cut("a", 10.0, 20.0), cut("b", 22.0, 30.0)]
        fr = gallery.edge_frames(marks, 100.0)
        ts = [f["t"] for f in fr]
        self.assertEqual(len(ts), len(set(ts)))
        self.assertEqual([t for t in ts if 17.0 <= t <= 25.0], steps(17.0, 25.0))
        self.assertEqual(ts, sorted(ts))
        # an edge off the 0.5 grid: frames closer than half a step are dropped
        marks = [cut("a", 10.0, 20.0), cut("b", 22.2, 30.0)]
        ts = [f["t"] for f in gallery.edge_frames(marks, 100.0)]
        for x, y in zip(ts, ts[1:]):
            self.assertGreaterEqual(y - x, 0.25)

    def test_cap_thins_evenly(self):
        fr = []
        for g, n in (("A", 600), ("B", 200)):
            fr += [{"t": len(fr) + k * 0.5, "group": g, "mark_id": g, "side": "spot",
                    "edge": 0.0} for k in range(n)]
        out = gallery.cap(fr)
        self.assertEqual(len(out), gallery.MAX_GALLERY_FRAMES)
        a = [f for f in out if f["group"] == "A"]
        b = [f for f in out if f["group"] == "B"]
        self.assertEqual((len(a), len(b)), (300, 100))
        self.assertEqual(a[0]["t"], fr[0]["t"])           # ends kept
        self.assertEqual(a[-1]["t"], fr[599]["t"])
        gaps = {round(y["t"] - x["t"], 3) for x, y in zip(a, a[1:])}
        self.assertLessEqual(max(gaps) - min(gaps), 0.5)  # even spacing
        small = fr[:10]
        self.assertEqual(gallery.cap(small), small)


class ApplyAnswer(unittest.TestCase):
    def test_keep_frames_shrink_cut(self):
        # Crystal Lake: cut 452.5-494.5, Ed keeps 487.5-494.0
        marks = [cut("c1", 452.5, 494.5, note="n", reason="Nudity: sex scene", by="claude")]
        frames = frames_at(steps(485.0, 497.5), edge=494.5)
        keep = [(t, "keep") for t in steps(487.5, 494.0)]
        new, lines = gallery.apply_answer(marks, frames, ans(*keep), 6000.0)
        self.assertEqual(len(new), 1)
        m = new[0]
        self.assertEqual((m["id"], m["start"], m["end"]), ("c1", 452.5, 487.25))
        self.assertEqual((m["note"], m["reason"], m["by"]), ("n", "Nudity: sex scene", "claude"))
        self.assertEqual(lines, ["Gallery: cut 7:32.5–8:14.5 now 7:32.5–8:07.25"])
        self.assertEqual(marks[0]["end"], 494.5)          # input not changed

    def test_skip_frames_extend_cut(self):
        marks = [cut("c1", 10.0, 20.0, reason="Nudity: x")]
        fr = gallery.edge_frames(marks, 100.0)
        new, lines = gallery.apply_answer(
            marks, fr, ans((8.5, "skip"), (9.0, "skip"), (9.5, "skip"),
                           (20.0, "skip"), (20.5, "skip"), (21.0, "skip")), 100.0)
        self.assertEqual([(m["id"], m["start"], m["end"]) for m in new], [("c1", 8.25, 21.25)])
        self.assertEqual(lines, ["Gallery: cut 0:10.0–0:20.0 now 0:08.25–0:21.25"])
        # skipping past the edge frame (20.0 not ticked) still joins the cut
        new, _ = gallery.apply_answer(marks, fr, ans((20.5, "skip"), (21.0, "skip")), 100.0)
        self.assertEqual([(m["id"], m["start"], m["end"]) for m in new], [("c1", 10.0, 21.25)])

    def test_keep_middle_splits_with_new_id(self):
        marks = [{"id": "p", "mode": "P", "start": 1, "end": 2},
                 cut("c1", 10.0, 40.0, note="n", reason="Nudity: x"),
                 {"id": "b", "mode": "B", "start": 50, "end": 51}]
        frames = frames_at(steps(18.0, 22.0), side="spot", edge=10.0)
        new, lines = gallery.apply_answer(
            marks, frames, ans((19.5, "keep"), (20.0, "keep"), (20.5, "keep")), 100.0)
        self.assertEqual([m["id"] for m in new[:3]], ["p", "c1", "b"])
        self.assertEqual(new[0], marks[0])
        self.assertEqual((new[1]["start"], new[1]["end"]), (20.75, 40.0))  # biggest piece keeps id
        self.assertEqual(len(new), 4)
        extra = new[3]
        self.assertNotEqual(extra["id"], "c1")
        self.assertEqual((extra["mode"], extra["start"], extra["end"]), ("C", 10.0, 19.25))
        self.assertEqual((extra["note"], extra["reason"]), ("n", "Nudity: x"))
        self.assertEqual(lines, ["Gallery: cut 0:10.0–0:40.0 now 0:10.0–0:19.25, 0:20.75–0:40.0"])

    def test_skip_outside_new_cut_by_ed(self):
        marks = [cut("c1", 10.0, 20.0)]
        fr = gallery.edge_frames(marks, 100.0)
        new, lines = gallery.apply_answer(marks, fr, ans((23.0, "skip")), 100.0)
        self.assertEqual(new[0], marks[0])
        self.assertEqual(len(new), 2)
        m = new[1]
        self.assertEqual((m["mode"], m["by"], m["reason"], m["start"], m["end"]),
                         ("C", "ed", "Ed: gallery", 22.75, 23.25))
        self.assertTrue(m["id"])
        self.assertEqual(lines, ["Gallery: new cut 0:22.75–0:23.25"])

    def test_skip_joins_two_cuts(self):
        marks = [cut("a", 10.0, 20.0), cut("b", 21.0, 30.0)]
        fr = gallery.edge_frames(marks, 100.0)
        new, lines = gallery.apply_answer(marks, fr, ans((20.5, "skip")), 100.0)
        self.assertEqual([(m["id"], m["start"], m["end"]) for m in new], [("a", 10.0, 30.0)])
        self.assertIn("Gallery: cuts joined at 0:21.0", lines)

    def test_keep_whole_cut_back_in(self):
        marks = [cut("c1", 10.0, 11.0)]
        fr = gallery.edge_frames(marks, 100.0)
        new, lines = gallery.apply_answer(marks, fr, ans((10.0, "keep"), (10.5, "keep"),
                                                         (11.0, "keep")), 100.0)
        self.assertEqual(new, [])
        self.assertEqual(lines, ["Gallery: kept 0:10.0–0:11.0 back in"])

    def test_unknown_times_ignored(self):
        marks = [cut("c1", 10.0, 20.0)]
        fr = gallery.edge_frames(marks, 100.0)
        answer = ans((50.0, "skip"), (15.0, "keep"), (21.0, "maybe"))
        answer["frames"] += [{"t": "x", "choice": "skip"}, "junk", {"choice": "keep"}]
        new, lines = gallery.apply_answer(marks, fr, answer, 100.0)
        self.assertEqual(new, marks)
        self.assertEqual(lines, [])
        self.assertEqual(gallery.apply_answer(marks, fr, None, 100.0), (marks, []))

    def test_notes_and_dots_go_to_nearest_mark(self):
        marks = [cut("c1", 10.0, 20.0),
                 {"id": "n1", "mode": "N", "start": 40.0, "end": 41.0, "note": "old"},
                 {"id": "m1", "mode": "M", "start": 38.0, "end": 39.5}]
        fr = gallery.edge_frames(marks, 100.0) + frames_at([39.0], side="spot", edge=39.0)
        answer = ans(notes=[
            {"t": 22.0, "note": "face shot here"},
            {"t": 39.0, "note": "", "dots": [{"x": 0.5, "y": 0.25, "text": "knife"}]},
            {"t": 17.0, "note": "too early", "dots": [{"x": 0.1, "y": 0.9, "text": "arm"}]},
        ])
        new, lines = gallery.apply_answer(marks, fr, answer, 100.0)
        by = {m["id"]: m for m in new}
        self.assertEqual(by["c1"]["note"],
                         "Ed (gallery 0:22.0): face shot here · "
                         "Ed (gallery 0:17.0): too early; dot (0.10,0.90): arm")
        self.assertEqual(by["n1"]["note"], "old · Ed (gallery 0:39.0): dot (0.50,0.25): knife")
        self.assertNotIn("note", by["m1"])
        self.assertEqual((by["c1"]["start"], by["c1"]["end"]), (10.0, 20.0))

    def test_apply_after_marks_changed_warns(self):
        old = [cut("c1", 10.0, 20.0), cut("c2", 50.0, 60.0)]
        fr = gallery.edge_frames(old, 100.0)
        # Ed moved c1's end in the mark tool and deleted c2 while the gallery waited
        live = [cut("c1", 10.0, 18.0)]
        new, lines = gallery.apply_answer(live, fr, ans((20.0, "skip"), (20.5, "skip")), 100.0)
        self.assertEqual([(m["id"], m["start"], m["end"]) for m in new],
                         [("c1", 10.0, 18.0), (new[1]["id"], 19.75, 20.75)])
        self.assertEqual(lines[:3], ["Marks changed since the gallery was made: check 0:20.0",
                                     "Marks changed since the gallery was made: check 0:50.0",
                                     "Marks changed since the gallery was made: check 1:00.0"])
        # tiny drift (under 0.05 s) is not a change
        live = [cut("c1", 10.0, 20.04), cut("c2", 50.0, 60.0)]
        _, lines = gallery.apply_answer(live, fr, ans((20.5, "skip")), 100.0)
        self.assertFalse([x for x in lines if x.startswith("Marks changed")])


def flag(i, s, e):
    return {"id": i, "mode": "N", "start": s, "end": e, "by": "claude",
            "reason": "Nudity: possible nudity left in", "note": verify.LEFT_NOTE}


def leave(i, s, e):
    return {"id": i, "mode": "C", "start": s, "end": e, "by": "claude",
            "reason": "Nudity: Claude would leave"}


def edges(i, s, e):
    return {"id": i, "mode": "C", "start": s, "end": e, "by": "claude",
            "reason": "Nudity: detector hit"}


class ApplyAsk(unittest.TestCase):
    def setUp(self):
        self.marks = [flag("f1", 10.0, 11.0), flag("f2", 30.0, 31.0),
                      leave("l1", 50.0, 51.0), leave("l2", 70.0, 71.0),
                      edges("e1", 100.0, 110.0)]
        self.items = lucky.lucky_items(self.marks)
        self.assertEqual([i["kind"] for i in self.items],
                         ["flag", "flag", "leave_cut", "leave_cut", "edges"])
        self.frames = gallery.ask_frames(self.items, 200.0)

    def ts(self, mid):
        return [f["t"] for f in self.frames if f["mark_id"] == mid]

    def test_ask_frames_cover_each_item(self):
        self.assertEqual(self.ts("f1"), steps(9.5, 11.5))
        self.assertEqual(self.ts("e1"), steps(99.5, 110.5))
        self.assertTrue(all(f["side"] == "spot" for f in self.frames))
        self.assertEqual({f["edge"] for f in self.frames if f["mark_id"] == "e1"}, {100.0})

    def test_apply_ask_maps_each_kind(self):
        pairs = [(t, "keep") for t in self.ts("f1")]                     # all keep -> ok
        pairs += [(t, "skip" if t == 30.5 else "keep") for t in self.ts("f2")]  # any skip -> cut
        pairs += [(t, "skip" if t == 50.0 else "keep") for t in self.ts("l1")]  # any keep -> keep
        pairs += [(t, "skip") for t in self.ts("l2")]                     # all skip -> remove
        pairs += [(t, "skip" if 102.0 <= t <= 104.0 else "keep") for t in self.ts("e1")]
        marks, lines, answers = gallery.apply_ask(self.marks, self.items, self.frames,
                                                  ans(*pairs), 200.0)
        by = {a["id"]: a for a in answers}
        self.assertEqual(by["f1"], {"id": "f1", "decision": "ok"})
        self.assertEqual(by["f2"], {"id": "f2", "decision": "cut"})
        self.assertEqual(by["l1"], {"id": "l1", "decision": "keep"})
        self.assertEqual(by["l2"], {"id": "l2", "decision": "remove"})
        self.assertEqual(by["e1"], {"id": "e1", "decision": "spans", "spans": [[101.75, 104.25]]})
        ids = {m["id"]: m for m in marks}
        self.assertEqual(ids["f1"]["status"], "ok")
        self.assertEqual(ids["f2"]["status"], "done")
        self.assertIn("l1", ids)
        self.assertNotIn("l2", ids)
        self.assertEqual((ids["e1"]["start"], ids["e1"]["end"]), (101.25, 104.75))  # lucky pads 0.5
        self.assertTrue(any(x.startswith("Lucky: removed cut") for x in lines))

    def test_unanswered_ask_item_stays_unsure(self):
        pairs = [(t, "keep") for t in self.ts("f1")[:-1]]                # one frame unticked
        pairs += [(t, "skip") for t in self.ts("l2")[1:]]                 # one frame unticked
        marks, lines, answers = gallery.apply_ask(self.marks, self.items, self.frames,
                                                  ans(*pairs), 200.0)
        by = {a["id"]: a for a in answers}
        self.assertEqual(by["f1"], {"id": "f1", "decision": "cut", "unsure": True})
        self.assertEqual(by["f2"], {"id": "f2", "decision": "cut", "unsure": True})
        self.assertEqual(by["l2"], {"id": "l2", "decision": "keep", "unsure": True})
        self.assertEqual(by["e1"], {"id": "e1", "decision": "keep", "unsure": True})
        ids = {m["id"]: m for m in marks}
        self.assertIn("l2", ids)                                          # unsure = cut stays
        self.assertEqual(ids["f1"]["status"], "done")                     # unsure flag = cut
        self.assertEqual(len([m for m in marks if m.get("unsure")]), 2)


if __name__ == "__main__":
    unittest.main()
