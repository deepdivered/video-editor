import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "marker"))

from jobrun import approval as A  # noqa: E402
from jobrun import reasons as R  # noqa: E402


def mk(mode, a, b, **kw):
    return dict({"mode": mode, "start": a, "end": b, "by": "ed", "status": "ok"}, **kw)


def blur(a, b, **kw):
    return mk("B", a, b, pts=[{"t": a, "id": 1, "x": .5, "y": .5, "w": .1, "h": .1, "a": 0}], **kw)


def pan(a, b, **kw):
    return mk("P", a, b, pts=[{"t": a, "x": .5, "y": .5, "dir": "l"}], **kw)


class NameHintTest(unittest.TestCase):
    def test_out_name_hint_uses_the_render_name(self):
        import draft
        for title in ("A/B: C?", "  x  ", "", "Heat (1995)"):
            out = A.approval_list({"title": title, "marks": []})
            self.assertEqual(out["out_name_hint"], "%s - Clean.mp4 (or the next free number)"
                             % draft.safe_title(title))


class TimeMapTest(unittest.TestCase):
    def test_merged_cuts_touching_and_overlapping(self):
        marks = [mk("C", 30, 40), mk("C", 10, 20), mk("C", 20, 25), mk("C", 35, 50),
                 mk("M", 1, 2), mk("C", 60, 61, status="open")]
        self.assertEqual(A.merged_cuts(marks), [[10, 25], [30, 50], [60, 61]])
        self.assertEqual(A.merged_cuts([]), [])
        self.assertEqual(A.merged_cuts([mk("C", 5, 5), mk("C", 9, 3)]), [])

    def test_out_time_before_inside_after(self):
        cuts = [[10, 20], [30, 35]]
        self.assertEqual(A.out_time(5, cuts), 5)
        self.assertIsNone(A.out_time(10, cuts))  # [a, b): a is in the cut
        self.assertIsNone(A.out_time(15, cuts))
        self.assertEqual(A.out_time(20, cuts), 10)  # b is kept
        self.assertEqual(A.out_time(25, cuts), 15)
        self.assertEqual(A.out_time(40, cuts), 25)

    def test_joins_cut_at_start_and_end(self):
        self.assertEqual(A.joins([[0, 5]], 100), [{"src": 5, "out": 0}])
        self.assertEqual(A.joins([[90, 100]], 100), [])
        self.assertEqual(A.joins([[90, 99.8]], 100, slack=0.25), [])   # M2: near the end
        self.assertEqual(A.joins([[90, 99.7]], 100, slack=0.25), [{"src": 99.7, "out": 90.0}])
        self.assertEqual(A.joins([[10, 20], [30, 35]], 100),
                         [{"src": 20, "out": 10}, {"src": 35, "out": 20}])

    def test_expected_length(self):
        self.assertEqual(A.expected_length(100, [[10, 20], [30, 35]]), 85)
        self.assertEqual(A.expected_length(100, [[90, 120]]), 90)
        self.assertEqual(A.expected_length(100, []), 100)


class FixRound1Test(unittest.TestCase):
    def test_any_open_mark_blocks(self):
        marks = [mk("C", 11, 12, status="open", note="", by="ed"),
                 mk("C", 13, 14, status="open", note="x", by="claude"),
                 blur(20, 21, status="open", by="claude")]
        self.assertEqual([b["t"] for b in A.blockers({"marks": marks})], [11, 13, 20])

    def test_unchecked_from_claude_flag_marks_without_needs(self):
        marks = [mk("S", 61, 62, by="claude", status=None, unsure=True),
                 mk("N", 123, 123.5, by="claude", status=None),
                 mk("N", 31, 35, by="claude"),
                 mk("S", 70, 71, by="claude", status="ok"),
                 mk("N", 80, 81, by="claude", status="done"),
                 mk("S", 90, 91, by="ed", status="ok")]
        for m in marks[:3]:
            m.pop("status", None)
        out = A.approval_list({"title": "T", "marks": marks,
                               "job": {"needs": ["Swear still heard at 1:01"]}})
        self.assertEqual(out["unchecked"], ["Swear still heard at 1:01",
                                            "Possible nudity left in at 2:03",
                                            "Possible nudity left in 0:31\u20130:35"])

    def test_merged_cuts_clamp_and_frame_gap(self):
        self.assertEqual(A.merged_cuts([mk("C", -3, 5)]), [[0, 5]])
        self.assertEqual(A.merged_cuts([mk("C", -3, -1)]), [])
        self.assertEqual(A.merged_cuts([mk("C", 10, 20), mk("C", 20.03, 30)]), [[10, 30]])
        self.assertEqual(A.merged_cuts([mk("C", 10, 20), mk("C", 20.05, 30)]),
                         [[10, 20], [20.05, 30]])
        self.assertEqual(A.merged_cuts([mk("C", 10, 20), mk("C", 20.05, 30)], fps=10),
                         [[10, 30]])
        self.assertEqual(A.merged_cuts([mk("C", 10, 20), mk("C", 20.03, 30)], fps=100),
                         [[10, 20], [20.03, 30]])

    def test_snap_cuts_is_the_single_source(self):
        rate = 24000 / 1001.0
        got = A.snap_cuts([[1.0004, 2.5], [2.5, 3.0], [5.0, 5.0001]], 24000 / 1001.0, 0.0417)
        self.assertEqual(got, A.snap_cuts(got, rate, 0.0417))
        self.assertEqual(len(got), 1)
        self.assertEqual(A.snap_cuts([[1.0004, 2.5]], "24000/1001", 0.0417),
                         A.snap_cuts([[1.0004, 2.5]], rate, 0.0417))
        self.assertEqual(A.snap_cuts([[-1, 0.01]], 25, 0.0), [])
        self.assertTrue(all(a >= 0 for a, b in A.snap_cuts([[0, 3]], 25, 0.02)))

    def test_merged_cuts_snaps_when_fps_given(self):
        rate = 24000 / 1001.0
        marks = [mk("C", 10.0004, 12.3333)]
        raw = A.merged_cuts(marks)
        self.assertEqual(raw, [[10.0004, 12.3333]])
        snapped = A.merged_cuts(marks, fps=rate, t0=0.5)
        self.assertEqual(snapped, A.snap_cuts(raw, rate, 0.5))
        self.assertNotEqual(snapped, raw)

    def test_approval_list_uses_source_fps_and_video_start(self):
        rate = 24000 / 1001.0
        proj = {"title": "T", "marks": [mk("C", 10.0004, 12.3333)],
                "source": {"fps": rate, "duration": 100.0, "vstart": 0.6, "start": 0.1}}
        cuts = A.snap_cuts([[10.0004, 12.3333]], rate, 0.5)
        out = A.approval_list(proj)
        self.assertAlmostEqual(out["length"], A.expected_length(100.0, cuts), places=9)

    def test_joins_without_duration(self):
        self.assertEqual(A.joins([[0, 5], [10, 12]], None),
                         [{"src": 5, "out": 0}, {"src": 12, "out": 5}])


class DriftTest(unittest.TestCase):
    """approval.py cannot import the runner modules (server imports it by path), so its
    copies of the runner's strings are pinned here."""

    def test_runner_strings_match(self):
        from jobrun import steps_draft as sd
        from jobrun import verify as V
        for text in (sd.PAN_NOTE, R.STORY_LEFT_OUT, V.S_NOTE, V.LEFT_NOTE):
            self.assertIn(text, A.SYSTEM_NOTES)
        self.assertTrue(V.FIX_NOTE.startswith(A.SYSTEM_NOTE_PREFIX))
        for line in (V.LEFT_NEED % "0:05", V.LEFT_NEED_RANGE % ("0:31", "0:35"),
                     "Swear still heard at 1:01"):
            self.assertEqual(len(A._unchecked({"job": {"needs": [line]}})), 1, line)
        a = A._flag_line({"mode": "N", "start": 31, "end": 35})
        self.assertEqual(a + ": check", V.LEFT_NEED_RANGE % ("0:31", "0:35"))
        a = A._flag_line({"mode": "N", "start": 5, "end": 5.5})
        self.assertEqual(a + ": check", V.LEFT_NEED % "0:05")


class BlockersTest(unittest.TestCase):
    def why(self, marks):
        return [(b["t"], b["why"]) for b in A.blockers({"marks": marks})]

    def test_blockers_open_note_shapeless_blur_unset_pan_bad_span(self):
        marks = [
            mk("S", 5, 6, status="open", by="claude"),
            mk("N", 7, 8, status="open", by="claude"),
            mk("C", 9, 10, status="open", note="please check", by="ed"),
            mk("B", 20, 21, pts=[]),
            mk("P", 30, 31, pts=[{"t": 30, "x": .5, "y": .5}]),   # a dot with no direction
            mk("C", 40, 40),
            pan(50, 49),
        ]
        self.assertEqual(self.why(marks), [
            (5, "Open note"), (7, "Open note"), (9, "Open note"),
            (20, "Blur has no shape"), (30, "Pan not set"),
            (40, "Mark ends before it starts"), (50, "Mark ends before it starts")])

    def test_ok_note_does_not_block(self):
        marks = [mk("S", 5, 6, status="ok", by="claude", note="x"),
                 mk("C", 9, 10, status="done", note="fixed"),
                 mk("C", 11, 12, status="ok", note="", by="ed"),
                 blur(20, 21), pan(30, 31)]
        self.assertEqual(A.blockers({"marks": marks}), [])

    def test_bad_marks_do_not_crash(self):
        self.assertEqual(A.blockers({"marks": ["x", None, {"mode": "C"}]}),
                         [{"t": 0, "why": "Mark ends before it starts"}])
        self.assertEqual(A.blockers({}), [])


class ListTest(unittest.TestCase):
    def proj(self, marks, **kw):
        return dict({"title": "Big Movie", "marks": marks, "source": {"duration": 200.0},
                     "job": {"needs": []}}, **kw)

    def test_approval_list_order_and_actions(self):
        marks = [
            mk("M", 120, 121, by="claude", reason=R.reason("word", "detector hit"), note="darn",
               unsure=True),
            mk("C", 10, 20, by="claude", reason=R.reason("sex_seen", "guide lists it"),
               note="the letter scene"),
            blur(50, 55, by="claude", reason=R.reason("blur", "check the edges")),
            pan(70, 75),
            mk("N", 90, 92, by="claude", status="ok", reason=R.reason("nudity", "Claude would leave")),
            mk("S", 95, 96, by="claude", status="done", reason=R.reason("word", "still heard in draft")),
        ]
        out = A.approval_list(self.proj(marks))
        self.assertEqual(out["title"], "Big Movie")
        self.assertEqual(out["out_name_hint"], "Big Movie - Clean.mp4 (or the next free number)")
        self.assertEqual(out["length"], 190)
        self.assertEqual([(i["t0"], i["action"]) for i in out["items"]],
                         [(10, "CUT"), (50, "BLUR"), (70, "PAN"), (90, "KEEP"), (120, "MUTE ONLY")])
        cut, mute = out["items"][0], out["items"][4]
        self.assertEqual((cut["category"], cut["note"], cut["by"], cut["unsure"]),
                         ("Sex scene", "guide lists it", "claude", False))
        self.assertTrue(mute["unsure"])
        self.assertEqual(mute["category"], "Swear word")
        self.assertEqual(out["counts"], {"cut": 1, "mute": 1, "blur": 1, "pan": 1})
        self.assertEqual(out["blockers"], [])

    def test_approval_list_has_no_free_text(self):
        marks = [
            mk("C", 10, 20, by="claude", reason=R.reason("sex_seen", "story matters"),
               note="Reply scene is lost · Pan: set the edge and centre"),
            mk("C", 30, 40, by="claude", reason=R.reason("nudity", "detector hit"),
               note="she is naked in the shower"),
            mk("M", 60, 61, by="claude", reason=R.reason("word", "detector hit"), note="shit"),
            mk("M", 70, 71, by="ed", note="my own private words", reason="whatever Ed typed"),
            mk("B", 80, 85, by="claude", reason="She removes her top: breast",
               pts=[{"t": 80, "id": 1, "x": .5, "y": .5, "w": .1, "h": .1, "a": 0}]),
        ]
        out = A.approval_list(self.proj(marks, job={"needs": [
            "Swear still heard at 1:01", "Possible nudity left in 0:31–0:35: check",
            "Possible nudity left in at 2:03: check", "Blur at 0:20: she is naked", "Guide lists Nudity near 0:10: not found, check"]}))
        okay = set(R.CATEGORY.values()) | set(R.REASON_NOTES) | {None, "Reply scene is lost",
                                                           "she is naked in the shower"}
        for it in out["items"]:
            self.assertIn(it["category"], okay)
            self.assertIn(it["note"], okay)
            self.assertIn(it["story"], okay)
        self.assertEqual([i["story"] for i in out["items"]][:2], ["Reply scene is lost", "she is naked in the shower"])
        self.assertEqual(out["unchecked"], [
            "Swear still heard at 1:01", "Possible nudity left in 0:31–0:35",
            "Possible nudity left in at 2:03"])
        self.assertNotIn("breast", repr(out))

    def test_mute_inside_cut_not_listed_twice(self):
        marks = [mk("C", 10, 30), mk("M", 12, 13), mk("M", 29, 31), mk("B", 15, 16, pts=[]),
                 mk("M", 40, 41)]
        out = A.approval_list(self.proj(marks))
        self.assertEqual([(i["action"], i["t0"]) for i in out["items"]],
                         [("CUT", 10), ("MUTE ONLY", 29), ("MUTE ONLY", 40)])
        self.assertEqual(out["counts"]["mute"], 2)
        self.assertEqual(out["length"], 180)

    def test_unknown_duration(self):
        out = A.approval_list({"title": "T", "marks": [mk("C", 1, 2)]})
        self.assertIsNone(out["length"])


if __name__ == "__main__":
    unittest.main()
