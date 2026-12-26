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

    def test_scenes_split_by_gap(self):
        # gaps: 5 s (same scene), 15 s (new), 10 s exactly (same), 10.5 s (new)
        marks = [cut("a", 30.0, 40.0), cut("b", 45.0, 50.0), cut("c", 65.0, 70.0),
                 cut("d", 80.0, 82.0), cut("e", 92.5, 95.0)]
        fr = gallery.edge_frames(marks, 200.0)
        by_mark = {}
        for f in fr:
            by_mark.setdefault(f["mark_id"], set()).add(f["scene"])
        self.assertEqual(by_mark, {"a": {1}, "b": {1}, "c": {2}, "d": {2}, "e": {3}})
        self.assertEqual(gallery.SCENE_GAP, 10.0)
        # a long cut covering a later short one: the gap is from the latest end
        self.assertEqual(gallery.scene_numbers([(0, 100), (20, 30), (105, 110), (125, 130)]),
                         [1, 1, 1, 2])
        # one mark only: scene 1
        self.assertEqual({f["scene"] for f in gallery.edge_frames(marks, 200.0, only_id="e")}, {1})
        # ask items the same way
        items = [{"id": "n1", "start": 10.0, "end": 12.0}, {"id": "n2", "start": 30.0, "end": 31.0},
                 {"id": "n3", "start": 15.0, "end": 16.0}]
        got = {f["mark_id"]: f["scene"] for f in gallery.ask_frames(items, 100.0)}
        self.assertEqual(got, {"n1": 1, "n3": 1, "n2": 2})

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
        for g, n in (("A", 3 * gallery.MAX_GALLERY_FRAMES // 2),
                     ("B", gallery.MAX_GALLERY_FRAMES // 2)):
            fr += [{"t": len(fr) + k * 0.5, "group": g, "mark_id": g, "side": "spot",
                    "edge": 0.0} for k in range(n)]
        out = gallery.cap(fr)
        self.assertEqual(len(out), gallery.MAX_GALLERY_FRAMES)
        a = [f for f in out if f["group"] == "A"]
        b = [f for f in out if f["group"] == "B"]
        M = gallery.MAX_GALLERY_FRAMES
        self.assertEqual((len(a), len(b)), (3 * M // 4, M // 4))
        self.assertEqual(a[0]["t"], fr[0]["t"])           # ends kept
        self.assertEqual(a[-1]["t"], fr[3 * M // 2 - 1]["t"])
        gaps = {round(y["t"] - x["t"], 3) for x, y in zip(a, a[1:])}
        self.assertLessEqual(max(gaps) - min(gaps), 0.5)  # even spacing
        small = fr[:10]
        self.assertEqual(gallery.cap(small), small)

    def test_cap_keeps_frames_near_edge(self):
        # 100 cuts: 200 edge groups of 13 frames (2600) thinned to 10 each, nearest the edge
        marks = [cut("c%d" % i, 10.0 + 30 * i, 30.0 + 30 * i) for i in range(100)]
        fr = gallery.edge_frames(marks, 4000.0)
        self.assertGreater(len(fr), gallery.MAX_GALLERY_FRAMES)
        out = gallery.cap(fr)
        self.assertLessEqual(len(out), gallery.MAX_GALLERY_FRAMES)
        groups = {}
        for f in out:
            groups.setdefault(f["group"], []).append(f)
        self.assertEqual(len(groups), 200)
        for g, fs in groups.items():
            edge = fs[0]["edge"]
            ts = sorted(f["t"] for f in fs)
            self.assertIn(edge, ts, g)                     # the edge frame itself stays
            self.assertEqual(ts, steps(ts[0], ts[-1]), g)  # 0.5 s apart, no holes
            far = max(abs(t - edge) for t in ts)
            self.assertLessEqual(far, 2.5 + 1e-9, g)
            dropped = [f["t"] for f in fr if f["group"] == g and f["t"] not in ts]
            self.assertTrue(dropped and all(abs(t - edge) >= far - 1e-9 for t in dropped), g)
            self.assertTrue(all(f.get("thinned") is True for f in fs), g)
        self.assertFalse(any("thinned" in f for f in fr))  # input left alone
        self.assertFalse(any("thinned" in f for f in gallery.cap(fr[:10])))


def big_spot():
    """One long unsure spot 100-1200 s: 2203 frames, thinned by cap to the 2000 safety limit
    (0.5 and 1.0 s gaps)."""
    items = [{"id": "n1", "kind": "flag", "start": 100.0, "end": 1200.0}]
    fr = gallery.cap(gallery.ask_frames(items, 2000.0))
    gaps = {round(y["t"] - x["t"], 1) for x, y in zip(fr, fr[1:])}
    assert len(fr) == gallery.MAX_GALLERY_FRAMES and 1.0 in gaps, (len(fr), gaps)
    return fr


class Thinned(unittest.TestCase):
    def test_thinned_skip_cuts_whole_gap(self):
        fr = big_spot()
        new, lines = gallery.apply_answer([], fr, ans(*[(f["t"], "skip") for f in fr]), 2000.0)
        self.assertEqual([(m["mode"], m["start"], m["end"]) for m in new], [("C", 99.25, 1200.75)])
        self.assertEqual([l for l in lines if l.startswith("Gallery")],
                         ["Gallery: new cut 1:39.25–20:00.75"])

    def test_thinned_keep_leaves_no_slivers(self):
        fr = big_spot()
        marks = [cut("c1", 99.0, 1201.0)]
        new, lines = gallery.apply_answer(marks, fr, ans(*[(f["t"], "keep") for f in fr]), 2000.0)
        # Keep cells cover 99.25-1200.75; the 0.25 s ends left over are slivers and go too
        self.assertEqual([(m["start"], m["end"]) for m in new if m.get("mode") == "C"], [])
        self.assertEqual([l for l in lines if l.startswith("Gallery")],
                         ["Gallery: kept 1:39.0–20:01.0 back in"])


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
        marks = [cut("a", 10.0, 20.0, note="a"), cut("b", 21.0, 30.0, note="b")]
        fr = gallery.edge_frames(marks, 100.0)
        new, lines = gallery.apply_answer(marks, fr, ans((20.5, "skip")), 100.0)
        self.assertEqual([(m["id"], m["start"], m["end"]) for m in new], [("a", 10.0, 30.0)])
        self.assertEqual(new[0]["note"], "a · b")       # dropped mark's note kept
        self.assertIn("Gallery: cuts joined at 0:21.0", lines)

    def test_cells_follow_real_spacing(self):
        # frames 0.3 s apart near 23.0/23.3: Keep 23.0 must not eat 23.3's Skip
        marks = [cut("a", 10.0, 20.0), cut("b", 26.33, 30.0)]
        fr = gallery.edge_frames(marks, 100.0)
        ts = [f["t"] for f in fr]
        self.assertIn(23.0, ts)
        self.assertIn(23.3, ts)
        new, lines = gallery.apply_answer(marks, fr, ans((23.0, "keep"), (23.3, "skip")), 100.0)
        self.assertEqual(new[:2], marks)
        self.assertEqual(len(new), 3)
        self.assertEqual((new[2]["by"], new[2]["start"], new[2]["end"]), ("ed", 23.15, 23.55))
        self.assertEqual(lines, ["Gallery: new cut 0:23.15–0:23.55"])

    def test_lone_skip_at_zero(self):
        marks = [cut("c1", 1.0, 5.0)]
        fr = gallery.edge_frames(marks, 100.0)
        self.assertEqual(fr[0]["t"], 0.0)
        new, lines = gallery.apply_answer(marks, fr, ans((0.0, "skip")), 100.0)
        self.assertEqual(new[0], marks[0])
        self.assertEqual((new[1]["by"], new[1]["start"], new[1]["end"]), ("ed", 0.0, 0.25))
        self.assertEqual(lines, ["Gallery: new cut 0:00.0–0:00.25"])

    def test_only_touched_marks_rebuilt(self):
        marks = [cut("a", 10.0, 20.0, note="a"), cut("b", 15.0, 25.0, note="b")]
        fr = gallery.edge_frames(marks, 100.0)
        new, lines = gallery.apply_answer(marks, fr, ans((27.5, "skip")), 100.0)
        self.assertEqual(new[:2], marks)                # overlapping A and B left alone
        self.assertEqual((new[2]["start"], new[2]["end"]), (27.25, 27.75))
        self.assertEqual(lines, ["Gallery: new cut 0:27.25–0:27.75"])

    def test_bad_numbers_skipped(self):
        marks = [cut("c1", 10.0, 20.0)]
        fr = gallery.edge_frames(marks, 100.0)
        answer = ans((10 ** 400, "skip"), (float("inf"), "skip"), (float("nan"), "keep"))
        answer["frames"].append({"t": 17.0, "choice": None, "note": "",
                                 "dots": [{"x": 10 ** 400, "y": 0.5, "text": "big"},
                                          {"x": 0.5, "y": float("nan"), "text": "nan"}]})
        new, lines = gallery.apply_answer(marks, fr, answer, 100.0)
        self.assertEqual((new, lines), (marks, []))
        bad = [cut("x", 10 ** 400, 20.0), cut("y", float("-inf"), 5.0)]
        self.assertEqual(gallery.edge_frames(bad, 100.0), [])

    def test_note_and_dot_caps(self):
        marks = [cut("c1", 10.0, 20.0)]
        fr = gallery.edge_frames(marks, 100.0)
        dots = [{"x": 0.1, "y": 0.1, "text": "d"}] * 60
        new, _ = gallery.apply_answer(marks, fr, ans(notes=[{"t": 17.0, "note": "x" * 3000,
                                                             "dots": dots}]), 100.0)
        note = new[0]["note"]
        self.assertEqual(note.count("x"), 2000)
        self.assertEqual(note.count("dot ("), 50)

    def test_notes_only_mark_clamped_to_length(self):
        marks = [{"id": "m1", "mode": "M", "start": 1.0, "end": 2.0}]
        fr = frames_at([99.9], side="spot", edge=99.9)
        new, _ = gallery.apply_answer(marks, fr, ans(notes=[{"t": 99.9, "note": "hi"}]), 100.0)
        self.assertEqual((new[1]["mode"], new[1]["start"], new[1]["end"]), ("N", 99.9, 100.0))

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

    def run_ask(self, pairs, marks=None):
        return gallery.apply_ask(marks or self.marks, self.items, self.frames, ans(*pairs), 200.0)

    def spans(self, marks):
        return sorted((m["start"], m["end"], m.get("by"), m["id"]) for m in marks
                      if m["mode"] == "C")

    def test_ask_frames_cover_each_item(self):
        self.assertEqual(self.ts("f1"), steps(9.5, 11.5))
        self.assertEqual(self.ts("e1"), steps(99.5, 110.5))
        self.assertTrue(all(f["side"] == "spot" for f in self.frames))
        self.assertEqual({f["edge"] for f in self.frames if f["mark_id"] == "e1"}, {100.0})

    def test_apply_ask_maps_each_kind(self):
        pairs = [(t, "keep") for t in self.ts("f1")]                            # no cut
        pairs += [(t, "skip" if t == 30.5 else "keep") for t in self.ts("f2")]  # skip cell cut
        pairs += [(t, "skip" if t == 50.0 else "keep") for t in self.ts("l1")]  # trimmed
        pairs += [(t, "skip") for t in self.ts("l2")]                           # stays
        pairs += [(t, "skip" if 102.0 <= t <= 104.0 else "keep") for t in self.ts("e1")]
        marks, lines, answers = self.run_ask(pairs)
        self.assertEqual(answers, [])
        ids = {m["id"]: m for m in marks}
        self.assertEqual((ids["f1"]["status"], ids["f2"]["status"]), ("ok", "ok"))
        cuts = self.spans(marks)
        self.assertEqual([c[:3] for c in cuts],
                         [(30.25, 30.75, "ed"), (49.75, 50.25, "claude"),
                          (69.25, 71.75, "claude"), (101.75, 104.25, "claude")])
        self.assertEqual([c[3] for c in cuts][1:], ["l1", "l2", "e1"])

    def test_ask_leave_cut_all_skip_keeps_cut(self):
        marks, _, answers = self.run_ask([(t, "skip") for t in self.ts("l2")])
        ids = {m["id"]: m for m in marks}
        self.assertLessEqual(ids["l2"]["start"], 70.0)
        self.assertGreaterEqual(ids["l2"]["end"], 71.0)

    def test_ask_edges_all_keep_removes_cut(self):
        marks, lines, _ = self.run_ask([(t, "keep") for t in self.ts("e1")])
        self.assertNotIn("e1", {m["id"] for m in marks})
        self.assertIn("Gallery: kept 1:40.0–1:50.0 back in", lines)

    def test_ask_edges_mixed_exact_no_pad(self):
        pairs = [(t, "skip" if 105.0 <= t <= 106.0 else "keep") for t in self.ts("e1")]
        marks, _, _ = self.run_ask(pairs)
        e1 = [m for m in marks if m["id"] == "e1"][0]
        self.assertEqual((e1["start"], e1["end"]), (104.75, 106.25))

    def test_ask_flag_skip_cuts_only_skip_cells(self):
        pairs = [(t, "skip" if t in (10.0, 10.5) else "keep") for t in self.ts("f1")]
        marks, lines, answers = self.run_ask(pairs)
        new = [m for m in marks if m["mode"] == "C" and m["by"] == "ed"]
        self.assertEqual([(m["start"], m["end"], m["reason"]) for m in new],
                         [(9.75, 10.75, "Ed: gallery")])
        self.assertEqual({m["id"]: m for m in marks}["f1"]["status"], "ok")
        self.assertNotIn("f1", {a["id"] for a in answers})       # the others were not answered

    def test_unanswered_ask_item_stays_unsure(self):
        pairs = [(t, "keep") for t in self.ts("f1")[:-1]]                # one frame unticked
        pairs += [(t, "skip") for t in self.ts("l2")[1:]]                 # one frame unticked
        marks, lines, answers = self.run_ask(pairs)
        self.assertEqual(answers, [{"id": "f1", "decision": "cut", "unsure": True},
                                   {"id": "f2", "decision": "cut", "unsure": True},
                                   {"id": "l1", "decision": "keep", "unsure": True},
                                   {"id": "l2", "decision": "keep", "unsure": True},
                                   {"id": "e1", "decision": "keep", "unsure": True}])
        # only the explicit Skip cells are applied (safer); the rest waits for the unsure rule
        ids0 = {m["id"]: m for m in marks}
        self.assertEqual((ids0["l2"]["start"], ids0["l2"]["end"]), (69.75, 71.75))
        self.assertEqual([m for m in marks if m["id"] != "l2"],
                         [m for m in self.marks if m["id"] != "l2"])
        self.assertIn("Gallery: cut 1:10.0–1:11.0 now 1:09.75–1:11.75", lines)
        self.assertIn("Gallery: 0:10.0 not fully answered; Claude's unsure rule cut it", lines)
        self.assertIn("Gallery: 1:10.0 not fully answered; the cut stays (Claude unsure)", lines)
        # the caller's lucky step then cuts them the unsure way
        after, _ = lucky.apply_lucky(marks, self.items, answers, dur=200.0)
        ids = {m["id"]: m for m in after}
        self.assertIn("l2", ids)
        self.assertEqual(ids["f1"]["status"], "done")

    def test_ask_mark_changed_not_applied(self):
        live = [dict(m) for m in self.marks]
        live[0]["status"] = "open"                                        # Ed noted f1
        live[4]["start"] = 101.0                                          # Ed moved e1
        pairs = [(t, "skip") for t in self.ts("f1")] + [(t, "keep") for t in self.ts("e1")]
        marks, lines, answers = self.run_ask(pairs, marks=live)
        self.assertIn("Gallery answer for 0:10.0 not applied: you changed this mark", lines)
        self.assertIn("Gallery answer for 1:40.0 not applied: you changed this mark", lines)
        self.assertIn("e1", {m["id"] for m in marks})
        self.assertFalse([m for m in marks if m.get("by") == "ed"])
        self.assertNotIn("f1", {a["id"] for a in answers})
        self.assertNotIn("e1", {a["id"] for a in answers})


if __name__ == "__main__":
    unittest.main()
