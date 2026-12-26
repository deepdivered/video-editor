import contextlib
import io
import json
import os
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "marker"))

from jobrun import checklist as cl  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_draft as sd  # noqa: E402
from jobrun import voice  # noqa: E402
import draft  # noqa: E402  (tools/draft.py: its pure parts import on the host)
import projects  # noqa: E402

STEP = {s.id: s for s in cl.CLEAN_STEPS}
NSTEP = {s.id: s for s in cl.NOTES_STEPS}
MOVIE = "Film (2001).mkv"


def filters(**values):
    prof = projects.defaults()
    for k, v in values.items():
        prof["scenes"][k]["value"] = v
    return prof


CATS = {"nudity": "nudity", "sex sounds": "sex_heard", "sex scene": "sex_seen",
        "kissing only": "hot_heavy", "nothing found": "nudity"}


def answer(i, action, start, end, kind, **kw):
    """A review answer (kind picks the category; its fixed note is "detector hit")."""
    a = {"id": "c%03d" % i, "action": action, "start": start, "end": end, "note": "detector hit",
         "category": CATS[kind], "conf": 0.8, "unsure": action in ("blur", "pan")}
    a.update(kw)
    return a


def mute_row(t, end, word="fuck", source="whisper", hit=0):
    return {"word": word, "form": word, "t": t, "end": end, "wt": t + 0.08, "wend": end - 0.12,
            "line": "x", "line_i": 0, "hit": hit, "source": source,
            "unchecked": source != "whisper"}


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.videos = os.path.join(self._tmp.name, "videos")
        os.makedirs(os.path.join(self.videos, "in"))
        open(os.path.join(self.videos, "in", MOVIE), "wb").close()
        self.root = os.path.join(self.work, "projects")
        self.slug = "film-2001"
        os.makedirs(os.path.join(self.root, self.slug))
        self.write_project(marks=[], guide_items=[])
        self.projdir = os.path.join(self.root, self.slug, "runs", "req1")
        os.makedirs(self.projdir)
        for k, v in {"JOB_WORK": self.work, "JOB_VIDEOS": self.videos}.items():
            p = mock.patch.dict(os.environ, {k: v})
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(voice, "make_bed", lambda *a: {"bed": None, "ranges": [], "note": None})
        p.start()             # never the real splitter; test_voice.py covers it
        self.addCleanup(p.stop)
        p = mock.patch.object(sd, "VIDEOS_HOST", self.videos)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved_impls = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved_impls)))
        runner._load_impls()
        sd._PROBES.clear()
        self.req = {"kind": "clean", "slug": self.slug, "movie": MOVIE, "filters": filters(),
                    "root": self.root, "projdir": self.projdir, "request_id": "req1"}
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "clean", "slug": self.slug, "movie": MOVIE,
                       "filters": filters()}, f)
        self.record("candidates", {"ok": True, "candidates": []})  # no evidence flags

    def write_project(self, **fields):
        proj = {"title": "Film (2001)", "slug": self.slug, "rev": 4, "marks": [],
                "source": {"file": "/videos/in/" + MOVIE}, "filters": filters(),
                "guide_items": [], "job": {"state": "running", "step": "", "log": []}}
        proj.update(fields)
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump(proj, f)

    def project(self):
        return projects.load(self.root, self.slug)

    def record(self, sid, data, steps=STEP):
        if sid == "review":  # the batch validator checks the answers against the asked ids
            os.makedirs(os.path.join(self.projdir, "scratch"), exist_ok=True)
            with open(os.path.join(self.projdir, "scratch", "review-ids.json"), "w") as f:
                json.dump([a["id"] for a in data["answers"]], f)
        cl.record(self.projdir, steps[sid], data)


# ---- the brief's tests ----

class BriefTests(Base):
    def test_next_draft_number(self):
        names = ["Film (2001) - draft 1 (low-res).mp4", "Film (2001) - draft 3 (low-res).mp4",
                 "Film (2001) - draft 12 (low-res).mp4.part", "Other - draft 9 (low-res).mp4",
                 ".draft-req1.tmp.mp4", "Film (2001) - final.mp4"]
        self.assertEqual(draft.next_draft_number(names, "Film (2001)"), 4)
        self.assertEqual(draft.next_draft_number([], "Film (2001)"), 1)
        self.assertEqual(draft.next_draft_number(names, "Other"), 10)
        self.assertEqual(draft.draft_name("Film (2001)", 4), "Film (2001) - draft 4 (low-res).mp4")
        self.assertEqual(draft.safe_title('A/B: "C"?'), "A-B- -C--")

    def test_mute_filter_has_each_range(self):
        marks = [{"mode": "M", "start": 10.0, "end": 10.5},
                 {"mode": "M", "start": 10.52, "end": 11.0},   # touches the first: one range
                 {"mode": "C", "start": 100.0, "end": 130.0},  # cuts are silent too
                 {"mode": "M", "start": 200.0, "end": 200.4},
                 {"mode": "B", "start": 300.0, "end": 310.0},  # blur: sound stays
                 {"mode": "S", "start": 400.0, "end": 410.0}]
        ranges = sd.silent_ranges(marks)
        self.assertEqual(ranges, [[10.0, 11.0], [100.0, 130.0], [200.0, 200.4]])
        af = sd.mute_filter(ranges)
        for a, b in ranges:
            self.assertIn("(%.3f-t)/0.025" % a, af)
            self.assertIn("(t-%.3f)/0.025" % b, af)
            self.assertIn("between(t,%.3f,%.3f)" % (a - 0.025, b + 0.025), af)
        self.assertEqual(af.count("volume="), 2 * len(ranges))  # volume=volume='...'
        self.assertTrue(af.startswith("asetnsamples=n=64"))
        self.assertEqual(sd.mute_filter([]), "")

    def test_gain_db_mute_lowers_instead_of_silencing(self):
        q = {"mode": "M", "by": "ed", "reason": "crowd"}
        marks = [dict(q, start=10.0, end=11.0, gain_db=-6),
                 dict(q, start=20.0, end=21.0, gain_db=-90),    # clamped to -60
                 dict(q, start=25.0, end=26.0, gain_db=-0.5),   # clamped to -1
                 dict(q, start=30.0, end=31.0, gain_db=5),      # not negative: silent
                 dict(q, start=35.0, end=36.0, gain_db=0),      # not negative: silent
                 {"mode": "M", "start": 40.0, "end": 41.0},     # silence as now
                 {"mode": "M", "start": 45.0, "end": 46.0, "by": "claude",   # swear mute
                  "reason": "swear word", "gain_db": -6},
                 dict(q, start=47.0, end=48.0, gain_db=-6),     # covers a found word
                 {"mode": "C", "start": 50.0, "end": 60.0, "gain_db": -6}]   # cuts stay silent
        words = [{"word": "shit", "t": 47.2, "end": 47.6}]
        self.assertEqual(sd.silent_ranges(marks, words=words),
                         [[30.0, 31.0], [35.0, 36.0], [40.0, 41.0], [45.0, 46.0], [47.0, 48.0],
                          [50.0, 60.0]])
        gains = sd.gain_ranges(marks, words)
        self.assertEqual(gains, [[10.0, 11.0, -6.0], [20.0, 21.0, -60.0], [25.0, 26.0, -1.0]])
        af = sd.mute_filter(sd.silent_ranges(marks, words=words), gains=gains)
        self.assertIn("volume='0.501187+0.498813*clip(max((10.000-t)/0.025,(t-11.000)/0.025),0,1)'"
                      ":eval=frame:enable='between(t,9.975,11.025)'", af)
        self.assertIn("volume='0.001000+0.999000*clip(max((20.000-t)/0.025", af)
        self.assertIn("volume='0.891251+0.108749*clip(max((25.000-t)/0.025", af)
        self.assertIn("volume='clip(max((40.000-t)/0.025,(t-41.000)/0.025),0,1)'", af)
        self.assertEqual(af.count("volume="), 2 * 9)   # 6 silent + 3 lowered
        self.assertTrue(sd.mute_filter([], gains=gains).startswith("asetnsamples=n=64"))

    def test_gain_ranges_merge_at_lower_db(self):
        q = {"mode": "M", "by": "ed"}
        marks = [dict(q, start=10.0, end=12.0, gain_db=-6), dict(q, start=11.0, end=13.0, gain_db=-20),
                 dict(q, start=13.04, end=14.0, gain_db=-3),   # within 2 fades: merged
                 dict(q, start=20.0, end=21.0, gain_db=-3)]
        self.assertEqual(sd.gain_ranges(marks), [[10.0, 14.0, -20.0], [20.0, 21.0, -3.0]])

    def test_cut_overlay_ranges(self):
        marks = [{"mode": "C", "start": 60.0, "end": 95.0},
                 {"mode": "C", "start": 90.0, "end": 100.0},   # overlaps: label of the longer-reaching cut
                 {"mode": "C", "start": 500.0, "end": 500.5},
                 {"mode": "M", "start": 1.0, "end": 2.0},
                 {"mode": "P", "start": 700.0, "end": 710.0,   # a set pan: no cover
                  "pts": [{"t": 700.0, "x": 0.3, "y": 0.5, "dir": "r"}]},
                 {"mode": "P", "start": 720.0, "end": 730.0, "pts": []},   # unset: covered
                 {"mode": "B", "start": 95.0, "end": 120.0, "pts": []},    # no shape: covered
                 {"mode": "B", "start": 800.0, "end": 810.0,
                  "pts": [{"t": 800.0, "id": 0, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1}]}]
        self.assertEqual(sd.cut_overlays(marks),
                         [{"t0": 60.0, "t1": 90.0, "label": "CUT 0:35"},
                          {"t0": 90.0, "t1": 100.0, "label": "CUT 0:10"},
                          {"t0": 100.0, "t1": 120.0, "label": "BLUR: no shape"},
                          {"t0": 500.0, "t1": 500.5, "label": "CUT 0:00.5"},
                          {"t0": 720.0, "t1": 730.0, "label": "PAN: not set"}])
        self.assertEqual(sd.cut_label([{"mode": "C", "start": 0, "end": 125.4}], 3), "CUT 2:05")

    def test_marks_step_uses_scene_actions(self):
        self.req["filters"] = filters(nudity="blur", sex_heard="mute", hot_heavy="leave")
        self.record("review", {"ok": True, "answers": [
            answer(1, "blur", 100.0, 110.0, "nudity"),
            answer(2, "mute", 200.0, 220.0, "sex sounds"),
            answer(3, "cut", 300.0, 330.0, "nudity"),          # disagrees with nudity=blur
            answer(4, "leave", 400.0, 401.0, "kissing only"),
            answer(5, "cut", 500.0, 530.0, "nudity", category="hot_heavy")]})  # Ed: Leave
        self.record("words", {"ok": True, "mutes": []}, steps={"words": _loose("words", 7)})
        data = sd.marks_impl(self.projdir, self.req)
        marks = {m["id"]: m for m in self.project()["marks"]}
        got = [marks[i] for i in data["ids"]]
        self.assertEqual([m["mode"] for m in got], ["B", "M", "C"])  # hot_heavy Leave: no mark
        self.assertEqual([m["unsure"] for m in got], [True, False, True])
        for m in got:
            self.assertEqual(m["by"], "claude")
            self.assertTrue(m["reason"])
            self.assertIn("conf", m)
            self.assertNotIn("status", m)  # status open would make it a note for Claude


class LeaveOverruledTest(Base):
    """Ruling R36: a Claude "leave" on a category Ed cuts/blurs/mutes still gets Ed's mark."""

    def test_ed_leave_makes_no_mark(self):
        actions = {"hot_heavy": "leave", "nudity": "cut"}
        a = answer(1, "leave", 21.0, 158.0, "kissing only", conf=0.75)
        self.assertEqual(sd.review_marks([a], actions), ([], []))
        self.assertEqual(sd.leave_needs([a], actions), [])
        self.assertFalse(sd.makes_mark(a, actions))

    def test_ed_cut_claude_leave_makes_unsure_cut_and_need(self):
        actions = {"hot_heavy": "cut"}
        a = answer(1, "leave", 21.0, 158.0, "kissing only", conf=0.75, story_note="loses the line where he quits")
        marks, guide = sd.review_marks([a], actions)
        self.assertEqual(marks, [{"mode": "C", "start": 21.0, "end": 158.0, "by": "claude",
                                  "reason": "Heavy petting: Claude would leave",
                                  "conf": 0.5, "unsure": True, "note": "loses the line where he quits"}])
        self.assertEqual(guide, [None])
        self.assertEqual(sd.leave_needs([a], actions),
                         ["Claude would leave Heavy petting 0:21–2:38; "
                          "your setting cuts it: check"])

    def test_low_conf_kept_and_blur_or_mute_follow_ed(self):
        actions = {"nudity": "blur", "sex_heard": "mute"}
        b = answer(1, "leave", 10.0, 20.0, "nothing found", conf=0.3)
        m = answer(2, "leave", 30.0, 40.0, "sex sounds", conf=0.9)
        marks, _ = sd.review_marks([b, m], actions)
        self.assertEqual([(x["mode"], x["conf"], x["unsure"]) for x in marks],
                         [("B", 0.3, True), ("M", 0.5, True)])
        self.assertEqual(marks[0]["pts"], [])  # the blur step tracks it like any blur
        self.assertIn("your setting blurs it", sd.leave_needs([b], actions)[0])
        self.assertIn("your setting mutes it", sd.leave_needs([m], actions)[0])

    def test_ed_pan_claude_leave_makes_unsure_pan(self):
        a = answer(1, "leave", 10.0, 20.0, "nothing found", conf=0.7)
        marks, _ = sd.review_marks([a], {"nudity": "pan"})
        self.assertEqual([(m["mode"], m["unsure"], m["pts"], m["conf"]) for m in marks],
                         [("P", True, [], 0.5)])
        self.assertIn(sd.PAN_NOTE, marks[0]["note"])
        self.assertIn("your setting pans it", sd.leave_needs([a], {"nudity": "pan"})[0])

    def test_leave_on_unknown_category_makes_no_mark(self):
        a = answer(1, "leave", 10.0, 20.0, "nothing found", category="other")
        self.assertEqual(sd.review_marks([a], {"nudity": "cut"}), ([], []))

    def test_cut_vs_blur_keeps_r24(self):
        a = answer(1, "cut", 10.0, 20.0, "nudity")
        marks, _ = sd.review_marks([a], {"nudity": "blur"})
        self.assertEqual((marks[0]["mode"], marks[0]["reason"], marks[0]["conf"],
                          marks[0]["unsure"]), ("C", "Nudity: detector hit", 0.8, True))

    def test_r37_strong_candidate_confident_leave_still_marked(self):
        a = answer(1, "leave", 21.0, 158.0, "kissing only", conf=0.95)
        marks, _ = sd.review_marks([a], {"hot_heavy": "cut"}, {"c001": True})
        self.assertEqual([(m["mode"], m["unsure"], m["conf"]) for m in marks],
                         [("C", True, 0.5)])

    def test_r37_weak_candidate_confident_leave_makes_no_mark(self):
        a = answer(3, "leave", 561.0, 562.0, "nothing found", conf=0.95)
        actions, ev = {"nudity": "cut"}, {"c003": False}
        self.assertEqual(sd.review_marks([a], actions, ev), ([], []))
        self.assertEqual(sd.leave_needs([a], actions, ev), [])
        self.assertEqual(sd.review_marks([dict(a, conf=0.8)], actions, ev), ([], []))

    def test_r37_weak_candidate_unsure_leave_still_marked(self):
        a = answer(3, "leave", 561.0, 562.0, "nothing found", conf=0.6)
        marks, _ = sd.review_marks([a], {"nudity": "cut"}, {"c003": False})
        self.assertEqual([(m["mode"], m["unsure"], m["conf"]) for m in marks],
                         [("C", True, 0.5)])
        self.assertEqual(len(sd.leave_needs([a], {"nudity": "cut"}, {"c003": False})), 1)

    def test_r37_marks_step_reads_candidate_evidence(self):
        self.record("candidates", {"ok": True, "candidates": [
            {"id": "c001", "t0": 21.0, "t1": 158.0, "why": ["picture"], "evidence": True},
            {"id": "c003", "t0": 561.0, "t1": 562.0, "why": ["guide"], "evidence": False}]})
        self.record("review", {"ok": True, "answers": [
            answer(1, "leave", 21.0, 158.0, "kissing only", conf=0.95),
            answer(3, "leave", 561.0, 562.0, "nothing found", conf=0.95)]})
        self.record("words", {"ok": True, "mutes": []}, steps={"words": _loose("words", 7)})
        data = sd.marks_impl(self.projdir, self.req)
        self.record("marks", data)
        got = [m for m in self.project()["marks"] if m["id"] in data["ids"]]
        self.assertEqual([(m["mode"], m["start"]) for m in got], [("C", 21.0)])
        self.assertEqual(len(data["needs"]), 1)
        self.assertEqual(STEP["marks"].validate(data, self.projdir), [])

    def test_marks_step_writes_mark_need_and_validates(self):
        self.req["filters"] = filters(hot_heavy="cut", sex_heard="leave")
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "clean", "slug": self.slug, "movie": MOVIE,
                       "filters": self.req["filters"]}, f)
        self.record("review", {"ok": True, "answers": [
            answer(1, "leave", 21.0, 158.0, "kissing only", conf=0.75),
            answer(2, "leave", 200.0, 210.0, "sex sounds")]})   # Ed: Leave -> no mark
        self.record("words", {"ok": True, "mutes": []}, steps={"words": _loose("words", 7)})
        data = sd.marks_impl(self.projdir, self.req)
        self.record("marks", data)
        self.assertEqual(len(data["ids"]), 1)
        m = {x["id"]: x for x in self.project()["marks"]}[data["ids"][0]]
        self.assertEqual((m["mode"], m["by"], m["unsure"], m["conf"]), ("C", "claude", True, 0.5))
        need = ("Claude would leave Heavy petting 0:21–2:38; your setting cuts it: check")
        self.assertEqual(data["needs"], [need])
        self.assertIn(need, self.project()["job"]["needs"])
        self.assertEqual(STEP["marks"].validate(data, self.projdir), [])
        self.assertTrue(STEP["marks"].validate(dict(data, ids=[]), self.projdir))


def _loose(sid, n):
    """A step with no validator of its own, to plant a partial output in tests."""
    return cl.Step(id=sid, n=n, kind="script", validate=lambda d, p: [])


class DraftValidatorTest(Base):
    def setUp(self):
        super().setUp()
        self.out = os.path.join(self.videos, "out", "drafts")
        os.makedirs(self.out)
        self.name = "Film (2001) - draft 1 (low-res).mp4"
        with open(os.path.join(self.out, self.name), "wb") as f:
            f.write(b"x")
        self.data = {"ok": True, "draft": os.path.join(self.out, self.name), "name": self.name,
                     "n": 1, "movie": "/videos/in/" + MOVIE}

    def durs(self, src, out):
        return mock.patch.object(sd, "probe", side_effect=lambda p: {
            "dur": src if p.startswith("/videos/in/") else out})

    def test_draft_invalid_if_short(self):
        with self.durs(5400.0, 5300.0):
            errors = sd.validate_draft(self.data, self.projdir)
        self.assertTrue(errors)
        self.assertIn("duration", " ".join(errors))

    def test_draft_valid_within_one_second(self):
        with self.durs(5400.0, 5400.8):
            self.assertEqual(sd.validate_draft(self.data, self.projdir), [])

    def test_draft_invalid_if_missing(self):
        os.unlink(self.data["draft"])
        with self.durs(5400.0, 5400.0):
            self.assertTrue(sd.validate_draft(self.data, self.projdir))


# ---- marks step ----

class MarksStepTest(Base):
    def setUp(self):
        super().setUp()
        self.write_project(marks=[
            {"id": "e1", "by": "ed", "mode": "C", "start": 5.0, "end": 6.0},
            {"id": "old", "by": "claude", "mode": "C", "start": 300.0, "end": 330.0,
             "reason": "nudity", "conf": 0.5}],
            guide_items=[{"text": "Sex scene, about 40 min in", "sources": ["IMDb"],
                          "found_mark_id": None},
                         {"text": "nudity in the lake", "sources": ["CSM"],
                          "found_mark_id": None}])
        self.answers = [
            answer(1, "cut", 300.0, 330.0, "nudity", guide_item="nudity in the lake"),
            answer(2, "pan", 500.0, 520.0, "nudity", story_note="the map is shown here"),
            answer(3, "cut", 2400.0, 2460.0, "sex scene",
                   guide_item="sex scene, about 40 min in"),
            answer(4, "leave", 900.0, 901.0, "nothing found")]
        self.mutes = [mute_row(12.0, 12.4), mute_row(12.5, 12.9, hit=1),
                      mute_row(50.0, 50.3, word="shit", source="subtitle-estimate", hit=2)]
        self.record("review", {"ok": True, "answers": self.answers})
        self.record("words", {"ok": True, "mutes": self.mutes}, steps={"words": _loose("words", 7)})

    def run_marks(self):
        data = sd.marks_impl(self.projdir, self.req)
        self.record("marks", data)
        return data

    def test_marks_merge_keeps_ed_and_records_ids(self):
        rev0 = self.project()["rev"]
        data = self.run_marks()
        proj = self.project()
        self.assertEqual(proj["rev"], rev0 + 1)
        ids = [m["id"] for m in proj["marks"]]
        self.assertIn("e1", ids)
        self.assertEqual(len(data["ids"]), 4 + 3)  # 4 answers (leave on Ed's cut: R36) + 3 mutes
        self.assertEqual(data["ids"][0], "old")    # same C span keeps its id
        self.assertTrue(set(data["ids"]) <= set(ids))

    def test_word_mutes_become_M_marks(self):
        data = self.run_marks()
        marks = {m["id"]: m for m in self.project()["marks"]}
        words = [marks[i] for i in data["ids"][4:]]
        self.assertEqual([(m["mode"], m["start"], m["end"]) for m in words],
                         [("M", 12.0, 12.4), ("M", 12.5, 12.9), ("M", 50.0, 50.3)])
        self.assertEqual([m["unsure"] for m in words], [False, False, True])
        self.assertTrue(all(m["by"] == "claude" and m["reason"] and "conf" in m for m in words))

    def test_pan_answer_needs_edge(self):
        data = self.run_marks()
        pan = {m["id"]: m for m in self.project()["marks"]}[data["ids"][1]]
        self.assertEqual((pan["mode"], pan["unsure"], pan["pts"]), ("P", True, []))
        self.assertIn("Pan: set the edge and centre", pan["note"])
        self.assertTrue(any("8:20" in n for n in data["needs"]))
        self.assertTrue(any("8:20" in n for n in self.project()["job"]["needs"]))

    def test_guide_items_get_found_mark_id_without_rev(self):
        data = self.run_marks()
        proj = self.project()
        self.assertEqual([g["found_mark_id"] for g in proj["guide_items"]],
                         [data["ids"][2], data["ids"][0]])
        self.assertEqual(proj["rev"], 5)

    def test_rerun_makes_no_duplicates(self):
        first = self.run_marks()
        second = sd.marks_impl(self.projdir, self.req)
        self.assertEqual(first["ids"], second["ids"])
        self.assertEqual(len(self.project()["marks"]), 1 + 7)

    def test_rerun_with_same_marks_keeps_rev(self):
        self.run_marks()
        rev = self.project()["rev"]
        sd.marks_impl(self.projdir, self.req)
        self.assertEqual(self.project()["rev"], rev)

    def test_touched_claude_mark_not_repeated(self):
        projects.update_marks(self.root, self.slug, lambda ms: [
            dict(m, touched=True, note="Ed: keep", status="open") if m["id"] == "old" else m
            for m in ms])
        data = self.run_marks()
        same = [m for m in self.project()["marks"]
                if (m["mode"], m["start"], m["end"]) == ("C", 300.0, 330.0)]
        self.assertEqual([m["id"] for m in same], ["old"])
        self.assertEqual(data["ids"][0], "old")

    def test_validator_counts_every_answer_and_mute(self):
        data = self.run_marks()
        v = STEP["marks"].validate
        self.assertEqual(v(data, self.projdir), [])
        self.assertTrue(v(dict(data, ids=data["ids"][:-1]), self.projdir))
        self.assertTrue(v(dict(data, ids=data["ids"][:-1] + [data["ids"][0]]), self.projdir))

    def test_notes_job_marks_is_pass_through(self):
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "notes", "slug": self.slug}, f)
        data = sd.marks_impl(self.projdir, dict(self.req, kind="notes"))
        self.assertEqual(data["ids"], [])   # no cache, nothing uncovered
        self.assertEqual(NSTEP["marks"].validate(data, self.projdir), [])

    def test_marks_impl_notes_adds_uncovered_mutes(self):
        from jobrun import steps_words as sw
        from jobrun import verify as V
        mine = {"id": "mine", "by": "claude", "mode": "C", "start": 10.0, "end": 12.0}
        self.write_project(marks=[
            {"id": "e1", "by": "ed", "mode": "C", "start": 452.5, "end": 499.4},
            {"id": "e2", "by": "ed", "mode": "C", "start": 505.2, "end": 517.0}, mine])
        req = dict(self.req, kind="notes")
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "notes", "slug": self.slug}, f)
        patcher = mock.patch.object(sd.ss, "IN_DIR", os.path.join(self.videos, "in"))
        patcher.start()
        self.addCleanup(patcher.stop)
        stamp = V._cache_stamp(req, self.project())
        self.assertTrue(stamp)
        with open(os.path.join(self.root, self.slug, V.CACHE), "w") as f:
            json.dump(dict(stamp, hits=[], marks=[
                {"id": "e1", "by": "ed", "mode": "C", "start": 452.5, "end": 517.0}, mine]), f)
        words = [{"w": " fuck?", "t0": 499.92, "t1": 500.5, "p": 0.64},
                 {"w": " fine", "t0": 501.0, "t1": 501.3, "p": 0.9}]
        with mock.patch.object(sw, "_whisper_words", return_value=words) as ww, \
                mock.patch.object(sd, "_wait_guard"), \
                mock.patch.object(sd, "probe", return_value={"dur": 3000.0}):
            data = sd.marks_impl(self.projdir, req)
            again = sd.marks_impl(self.projdir, req)
        self.assertEqual(ww.call_args[0][3], "uncovered-words")
        self.assertEqual(ww.call_args[0][2], [[498.9, 505.7]])
        ms = [m for m in self.project()["marks"] if m["mode"] == "M"]
        self.assertEqual(len(ms), 1)
        self.assertEqual((ms[0]["start"], ms[0]["end"], ms[0]["by"], ms[0]["note"]),
                         (499.92, 500.5, "claude", "fuck"))
        self.assertEqual(data["ids"], [ms[0]["id"]])
        self.assertEqual(data["needs"], ["Swear muted at 8:19 (part no longer cut)"])
        self.assertIn("mine", [m["id"] for m in self.project()["marks"]])  # others kept
        self.assertEqual(again["ids"], [])   # a re-run adds no duplicate
        self.assertEqual(NSTEP["marks"].validate(data, self.projdir), [])

    def _notes_setup(self, ed_marks):
        from jobrun import verify as V
        mine = {"id": "mine", "by": "claude", "mode": "C", "start": 10.0, "end": 12.0}
        self.write_project(marks=ed_marks + [mine])
        req = dict(self.req, kind="notes")
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "notes", "slug": self.slug}, f)
        patcher = mock.patch.object(sd.ss, "IN_DIR", os.path.join(self.videos, "in"))
        patcher.start()
        self.addCleanup(patcher.stop)
        stamp = V._cache_stamp(req, self.project())
        with open(os.path.join(self.root, self.slug, V.CACHE), "w") as f:
            json.dump(dict(stamp, hits=[], marks=[
                {"id": "e1", "by": "ed", "mode": "C", "start": 452.5, "end": 517.0}, mine]), f)
        return req

    def test_notes_marks_waits_for_guard_before_whisper(self):
        from jobrun import steps_words as sw
        req = self._notes_setup([
            {"id": "e1", "by": "ed", "mode": "C", "start": 452.5, "end": 499.4},
            {"id": "e2", "by": "ed", "mode": "C", "start": 505.2, "end": 517.0}])
        order = mock.Mock()
        with mock.patch.object(sd, "_wait_guard", order.guard), \
                mock.patch.object(sw, "_whisper_words", order.whisper, create=True), \
                mock.patch.object(sd, "probe", return_value={"dur": 3000.0}):
            order.whisper.return_value = []
            sd.marks_impl(self.projdir, req)
        self.assertEqual([c[0] for c in order.mock_calls], ["guard", "whisper"])

    def test_notes_marks_no_uncovered_span_never_waits(self):
        from jobrun import steps_words as sw
        req = self._notes_setup([
            {"id": "e1", "by": "ed", "mode": "C", "start": 452.5, "end": 517.0}])
        with mock.patch.object(sd, "_wait_guard") as g, \
                mock.patch.object(sw, "_whisper_words") as ww:
            sd.marks_impl(self.projdir, req)
        g.assert_not_called()
        ww.assert_not_called()

    def test_all_leave_job_still_writes_word_mutes(self):
        self.record("review", {"ok": True, "skipped": "all scene types on Leave", "answers": []})
        data = self.run_marks()
        self.assertEqual(len(data["ids"]), 3)


# ---- uncovered swears (notes and lucky jobs) ----

class UncoveredTest(unittest.TestCase):
    TICKED = {"fuck": "profanity", "shit": "profanity"}
    WORDS = [{"w": " fuck?", "t0": 499.92, "t1": 500.5, "p": 0.64}]
    C_SPLIT = [{"mode": "C", "start": 452.5, "end": 499.4}, {"mode": "C", "start": 505.2, "end": 517.0}]

    def test_uncovered_spans_split_cut(self):
        old = [{"mode": "C", "start": 452.5, "end": 517.0}, {"mode": "M", "start": 1.0, "end": 2.0}]
        self.assertEqual(sd.uncovered_spans(old, self.C_SPLIT), [[499.4, 505.2]])
        self.assertEqual(sd.uncovered_spans(old, old), [])
        self.assertEqual(sd.uncovered_spans(old, []), [[452.5, 517.0]])
        self.assertEqual(sd.uncovered_spans([], old), [])

    def test_uncovered_swear_gets_mute(self):
        got = sd.uncovered_mutes(self.C_SPLIT, self.WORDS, self.TICKED, [[499.4, 505.2]])
        self.assertEqual(got, [{"mode": "M", "start": 499.92, "end": 500.5, "by": "claude",
                                "reason": sd.ss.SWEAR_REASON, "conf": 0.9, "unsure": False,
                                "note": "fuck"}])

    def test_swear_inside_cut_no_mute(self):
        cut = [{"mode": "C", "start": 452.5, "end": 517.0}]
        self.assertEqual(sd.uncovered_mutes(cut, self.WORDS, self.TICKED, [[499.4, 505.2]]), [])

    def test_swear_outside_spans_or_unticked_no_mute(self):
        self.assertEqual(sd.uncovered_mutes(self.C_SPLIT, self.WORDS, self.TICKED, [[10.0, 20.0]]), [])
        self.assertEqual(sd.uncovered_mutes(self.C_SPLIT, self.WORDS, {"shit": "x"}, [[499.4, 505.2]]), [])

    def test_word_at_cut_edge_mutes_kept_part(self):
        cut = [{"mode": "C", "start": 452.5, "end": 499.4}]
        w = [{"w": " fuck", "t0": 499.2, "t1": 499.7, "p": 0.8}]
        got = sd.uncovered_mutes(cut, w, self.TICKED, [[499.0, 505.0]])
        self.assertEqual([(m["start"], m["end"]) for m in got], [(499.4, 499.7)])
        mid = [{"mode": "C", "start": 499.3, "end": 499.5}]   # two pieces
        got = sd.uncovered_mutes(mid, w, self.TICKED, [[499.0, 505.0]])
        self.assertEqual([(m["start"], m["end"]) for m in got], [(499.2, 499.3), (499.5, 499.7)])
        tiny = [{"mode": "C", "start": 452.5, "end": 499.68}]  # 0.02 s left: skipped
        self.assertEqual(sd.uncovered_mutes(tiny, w, self.TICKED, [[499.0, 505.0]]), [])

    def test_film_word_dropped_when_fresh_word_overlaps(self):
        film = [{"w": " fuck?", "t0": 499.9, "t1": 500.45, "p": 0.7}]
        fresh = [{"w": " fuck?", "t0": 499.92, "t1": 500.5, "p": 0.64}]
        merged = sd._merge_words(fresh, film)
        self.assertEqual(merged, fresh)
        self.assertEqual(len(sd.uncovered_mutes(self.C_SPLIT, merged, self.TICKED,
                                                [[499.4, 505.2]])), 1)
        self.assertEqual(sd._merge_words(fresh, [dict(film[0], t0=510.0, t1=510.4)]),
                         fresh + [dict(film[0], t0=510.0, t1=510.4)])

    def test_already_muted_no_duplicate(self):
        marks = self.C_SPLIT + [{"mode": "M", "by": "ed", "start": 499.8, "end": 500.6}]
        self.assertEqual(sd.uncovered_mutes(marks, self.WORDS, self.TICKED, [[499.4, 505.2]]), [])


# ---- blur step ----

FAKE_SCAN = textwrap.dedent("""\
    import json, os, sys
    out = sys.argv[2]
    json.dump({"video": sys.argv[1], "fps": 25.0, "hits": json.loads(os.environ["FAKE_HITS"])},
              open(out, "w"))
    with open(os.environ["FAKE_LOG"], "a") as f: f.write("scan\\n")
    """)
FAKE_TRACK = textwrap.dedent("""\
    import json, os, sys
    start = float(sys.argv[3])
    json.dump({"marks": [{"mode": "B", "start": start, "end": start + 1, "shape": "rect",
               "auto": True, "pts": [{"t": start, "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.3},
                                     {"t": start + 1, "x": 0.6, "y": 0.5, "w": 0.2, "h": 0.3}]}]},
              open(os.environ["EXPORT_MARKS"], "w"))
    with open(os.environ["FAKE_LOG"], "a") as f: f.write("track\\n")
    """)


class BlurStepTest(Base):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self._tmp.name, "calls.log")
        scan = os.path.join(self._tmp.name, "fake_scan.py")
        track = os.path.join(self._tmp.name, "fake_track.py")
        for path, text in ((scan, FAKE_SCAN), (track, FAKE_TRACK)):
            with open(path, "w") as f:
                f.write(text)
        hits = [{"t": 101.0, "d": [{"c": "X", "s": 0.9, "b": [1, 2, 3, 4]}]}]
        env = {"FAKE_HITS": json.dumps(hits), "FAKE_LOG": self.log}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(sd, "nude_scan_argv",
                              lambda movie, ranges, out: [sys.executable, scan, movie, out])
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(sd, "auto_blur_argv",
                              lambda movie, hits, m, out, export: [
                                  "env", "EXPORT_MARKS=" + export, sys.executable, track,
                                  movie, hits, str(m["start"])])
        p.start()
        self.addCleanup(p.stop)
        self.write_project(marks=[
            {"id": "b1", "by": "claude", "mode": "B", "start": 100.0, "end": 105.0, "pts": [],
             "reason": "nudity", "conf": 0.7, "unsure": True},
            {"id": "b2", "by": "claude", "mode": "B", "start": 800.0, "end": 805.0, "pts": [],
             "reason": "nudity", "conf": 0.7, "unsure": True},
            {"id": "e1", "by": "ed", "mode": "B", "start": 100.0, "end": 102.0,
             "pts": [{"t": 100.0, "id": 0, "x": 0.1, "y": 0.1, "w": 0.1, "h": 0.1, "a": 0}]}])

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().split()

    def test_blur_tracks_marks_with_hits_and_flags_the_rest(self):
        data = sd.blur_impl(self.projdir, self.req)
        cl.record(self.projdir, STEP["blur"], data)
        marks = {m["id"]: m for m in self.project()["marks"]}
        self.assertEqual(len(marks["b1"]["pts"]), 2)
        self.assertTrue(all(p["w"] and p["id"] == 0 and p["a"] == 0 for p in marks["b1"]["pts"]))
        self.assertEqual(marks["b2"]["pts"], [])
        self.assertTrue(marks["b2"]["unsure"])
        self.assertEqual(marks["e1"]["pts"][0]["x"], 0.1)   # Ed's own blur untouched
        self.assertEqual(data["no_hits"], ["b2"])
        self.assertTrue(any("13:20" in n for n in data["needs"]))
        self.assertEqual(self.calls(), ["scan", "track"])

    def test_blur_patch_skipped_when_ed_moves_the_mark(self):
        real = sd.auto_blur_argv

        def argv_and_ed_edit(movie, hits, m, out, export):
            projects.update_marks(self.root, self.slug, lambda ms: [
                dict(x, end=106.0) if x["id"] == "b1" else x for x in ms])
            return real(movie, hits, m, out, export)
        with mock.patch.object(sd, "auto_blur_argv", argv_and_ed_edit):
            sd.blur_impl(self.projdir, self.req)
        b1 = {m["id"]: m for m in self.project()["marks"]}["b1"]
        self.assertEqual((b1["end"], b1["pts"]), (106.0, []))

    def test_blur_resume_reuses_scratch(self):
        sd.blur_impl(self.projdir, self.req)
        sd.blur_impl(self.projdir, self.req)
        self.assertEqual(self.calls(), ["scan", "track"])

    def test_no_blur_marks_runs_nothing(self):
        self.write_project(marks=[{"id": "c", "by": "claude", "mode": "C", "start": 1, "end": 2}])
        data = sd.blur_impl(self.projdir, self.req)
        self.assertEqual(data["blurs"], [])
        self.assertEqual(self.calls(), [])
        self.assertEqual(STEP["blur"].validate(data, self.projdir), [])


# ---- draft plan / step ----

class PlanTest(Base):
    def test_blur_frames_glide_between_keyframes(self):
        m = {"mode": "B", "start": 1.0, "end": 2.0, "shape": "rect", "style": {"cell": 10},
             "pts": [{"t": 1.0, "id": 0, "x": 0.2, "y": 0.2, "w": 0.1, "h": 0.1, "a": 0},
                     {"t": 2.0, "id": 0, "x": 0.4, "y": 0.2, "w": 0.1, "h": 0.1, "a": 0}]}
        fr = sd.blur_frames([m, {"mode": "B", "start": 3, "end": 4, "pts": []}], 10.0)
        self.assertEqual(sorted(fr), list(range(10, 21)))
        x, y, w, h, a, shape, style = fr[15][0]
        self.assertAlmostEqual(x, 0.3)
        self.assertEqual((shape, style), ("rect", {"cell": 10}))

    def test_pan_frames_crop_like_the_mark_tool(self):
        from jobrun import pan
        area = {"x": 0, "y": 0.125, "w": 1, "h": 0.75}
        m = {"mode": "P", "start": 1.0, "end": 1.5,
             "pts": [{"t": 1.0, "x": 0.3, "y": 0.5, "dir": "r", "fx": 0.7, "fy": 0.5}]}
        dotless = {"mode": "P", "start": 0.0, "end": 9.0, "pts": [], "unsure": True}
        fr = sd.pan_frames([dotless, m], 10.0, area)
        self.assertEqual(sorted(fr), [10, 11, 12, 13, 14, 15])
        want = pan.pan_crop(pan.pan_edge(m, 1.2), pan.pan_size(m, area), area)
        self.assertEqual(fr[12], [want["x"], want["y"], want["w"], want["h"]])

    def test_area_from_frames(self):
        W, H = 4, 4
        frame = bytearray(W * H * 3)
        for y in (1, 2):
            for x in range(W):
                frame[(y * W + x) * 3] = 200
        rows, cols = sd.accumulate([bytes(frame)], W, H)
        self.assertEqual((rows, cols), ([0, 200, 200, 0], [200, 200, 200, 200]))


FAKE_DRAFT = textwrap.dedent("""\
    import json, os, sys
    plan = json.load(open(sys.argv[1]))
    out = os.environ["FAKE_OUT"]
    os.makedirs(out, exist_ok=True)
    names = os.listdir(out)
    sys.path.insert(0, os.environ["TOOLS"])
    import draft
    n = draft.next_draft_number(names, plan["title"])
    name = draft.draft_name(plan["title"], n)
    open(os.path.join(out, name), "wb").write(b"v")
    json.dump({"name": name, "n": n, "path": plan["out_dir"] + "/" + name, "hash": plan["hash"]},
              open(os.environ["FAKE_RESULT"], "w"))
    with open(os.environ["FAKE_LOG"], "a") as f: f.write("draft\\n")
    """)


class DraftStepTest(Base):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self._tmp.name, "calls.log")
        fake = os.path.join(self._tmp.name, "fake_draft.py")
        with open(fake, "w") as f:
            f.write(FAKE_DRAFT)
        self.out = os.path.join(self.videos, "out", "drafts")
        env = {"FAKE_OUT": self.out, "FAKE_LOG": self.log, "TOOLS": TOOLS,
               "FAKE_RESULT": os.path.join(self.projdir, "scratch", "draft-result.json")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(sd, "draft_argv", lambda plan: [sys.executable, fake, plan])
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(sd, "probe", lambda path: {
            "dur": 5400.0, "w": 1920, "h": 1080, "fps": "24000/1001", "sar": "1:1"})
        p.start()
        self.addCleanup(p.stop)
        self.write_project(marks=[
            {"id": "c1", "by": "claude", "mode": "C", "start": 60.0, "end": 95.0},
            {"id": "m1", "by": "claude", "mode": "M", "start": 12.0, "end": 12.4},
            {"id": "p1", "by": "claude", "mode": "P", "start": 500.0, "end": 520.0, "pts": [],
             "unsure": True}])

    def calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().split()

    def test_draft_step_writes_plan_and_records(self):
        data = sd.draft_impl(self.projdir, self.req)
        cl.record(self.projdir, STEP["draft"], data)
        self.assertEqual((data["n"], data["name"]), (1, "Film (2001) - draft 1 (low-res).mp4"))
        self.assertTrue(os.path.isfile(data["draft"]))
        with open(os.path.join(self.projdir, "scratch", "draft-plan.json")) as f:
            plan = json.load(f)
        self.assertEqual((plan["width"], plan["height"]), (640, 360))
        self.assertEqual(plan["movie"], "/videos/in/" + MOVIE)
        self.assertEqual(plan["out_dir"], "/videos/out/drafts")
        self.assertIn("(12.000-t)", plan["af"])
        self.assertEqual(plan["overlays"], [{"t0": 60.0, "t1": 95.0, "label": "CUT 0:35"},
                                            {"t0": 500.0, "t1": 520.0, "label": "PAN: not set"}])
        self.assertEqual(plan["pans"], {})  # a pan without dots stays unpanned, but covered
        self.assertEqual(plan["src_width"], 1920)
        self.assertNotIn("drafts", {k for k, v in self.project().items() if v})

    def test_draft_step_keeps_its_probe_in_the_project(self):
        # ruling P24: the mark tool server cannot probe; it reads this when size+mtime still match
        before = self.project()
        sd.draft_impl(self.projdir, self.req)
        st = os.stat(os.path.join(self.videos, "in", MOVIE))
        P = self.project()
        self.assertEqual(P["source"]["probe"], {"fps": "24000/1001", "vstart": None, "start": None,
                                                "duration": 5400.0, "size": st.st_size,
                                                "mtime": st.st_mtime})
        self.assertEqual(P["source"]["file"], "/videos/in/" + MOVIE)
        self.assertEqual(P["rev"], before["rev"])  # never a rev bump

    def test_draft_resume_reuses_the_file(self):
        first = sd.draft_impl(self.projdir, self.req)
        again = sd.draft_impl(self.projdir, self.req)
        self.assertEqual((again["n"], again["name"]), (first["n"], first["name"]))
        self.assertEqual(self.calls(), ["draft"])

    def test_changed_marks_render_a_new_draft(self):
        first = sd.draft_impl(self.projdir, self.req)
        cl.record(self.projdir, STEP["draft"], first)
        projects.update_marks(self.root, self.slug, lambda ms: [   # e.g. a widened mute
            dict(m, end=12.6) if m["id"] == "m1" else m for m in ms])
        again = sd.draft_impl(self.projdir, self.req)
        self.assertEqual((first["n"], again["n"]), (1, 2))
        self.assertEqual(self.calls(), ["draft", "draft"])

    def test_note_only_change_reuses_the_draft(self):
        sd.draft_impl(self.projdir, self.req)
        projects.update_marks(self.root, self.slug, lambda ms: ms + [
            {"mode": "N", "start": 3.0, "end": 3.0, "note": "hi", "by": "ed", "status": "open"}])
        self.assertEqual(sd.draft_impl(self.projdir, self.req)["n"], 1)
        self.assertEqual(self.calls(), ["draft"])

    def test_next_draft_gets_next_number(self):
        os.makedirs(self.out)
        open(os.path.join(self.out, "Film (2001) - draft 2 (low-res).mp4"), "wb").close()
        self.assertEqual(sd.draft_impl(self.projdir, self.req)["n"], 3)

    def test_notes_job_draft_uses_project_movie(self):
        req = {"kind": "notes", "slug": self.slug, "root": self.root, "projdir": self.projdir,
               "request_id": "req1"}
        self.assertEqual(sd.draft_impl(self.projdir, req)["movie"], "/videos/in/" + MOVIE)


class DraftScriptTest(unittest.TestCase):
    """tools/draft.py parts that run without cv2/ffmpeg."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = os.path.join(self._tmp.name, "drafts")
        os.makedirs(self.out)
        self.result = os.path.join(self._tmp.name, "draft-result.json")
        self.tmp = os.path.join(self.out, ".draft-req1.tmp.mp4")

    def write(self, path, data=b"video"):
        with open(path, "wb") as f:
            f.write(data)

    def read(self):
        with open(self.result) as f:
            return json.load(f)

    def test_publish_records_name(self):
        self.write(self.tmp)
        self.write(os.path.join(self.out, "Film - draft 1 (low-res).mp4"))
        res = draft.publish(self.tmp, self.out, "Film", self.result, "h1")
        self.assertEqual((res["n"], res["hash"]), (2, "h1"))
        self.assertEqual(self.read(), res)
        self.assertFalse(os.path.exists(self.tmp))

    def test_pending_with_tmp_is_finished(self):
        self.write(self.tmp)
        final = os.path.join(self.out, "Film - draft 3 (low-res).mp4")
        self.write(final, b"")  # reserved, not yet replaced
        draft.write_json(self.result, {"name": os.path.basename(final), "n": 3, "path": final,
                                       "hash": "h1", "pending": True, "tmp": self.tmp})
        res = draft.finish_pending(self.result, "Film")
        self.assertEqual((res["n"], self.read().get("pending")), (3, None))
        with open(final, "rb") as f:
            self.assertEqual(f.read(), b"video")

    def test_pending_already_moved_is_recorded(self):
        final = os.path.join(self.out, "Film - draft 3 (low-res).mp4")
        self.write(final)
        draft.write_json(self.result, {"name": os.path.basename(final), "n": 3, "path": final,
                                       "hash": "h1", "pending": True, "tmp": self.tmp})
        self.assertEqual(draft.finish_pending(self.result, "Film")["n"], 3)

    def test_main_finishes_pending_without_rendering(self):
        self.write(self.tmp)
        final = os.path.join(self.out, "Film - draft 1 (low-res).mp4")
        draft.write_json(self.result, {"name": os.path.basename(final), "n": 1, "path": final,
                                       "hash": "h1", "pending": True, "tmp": self.tmp})
        plan = os.path.join(self._tmp.name, "plan.json")
        with open(plan, "w") as f:
            json.dump({"out_dir": self.out, "result": self.result, "hash": "h1",
                       "title": "Film", "tag": "req1"}, f)
        with mock.patch.object(draft, "render", side_effect=AssertionError("rendered")), \
                mock.patch.object(draft.signal, "signal"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(draft.main(["draft.py", plan]), 0)
        self.assertEqual(self.read()["n"], 1)
        self.assertTrue(os.path.isfile(final))

    def test_cut_mid_frame_overlay_and_mute_line_up(self):
        # cut 10.02-12.0 at 25 fps: frame 250 (10.00 s) is clear, 251 (10.04 s) covered,
        # and the sound goes silent from 10.020 s (faded over the 25 ms before)
        marks = [{"mode": "C", "start": 10.02, "end": 12.0}]
        cover = draft.Cover(sd.cut_overlays(marks))
        rate = draft.frame_rate("25/1")
        seen = {fi: cover.at(sd.frame_time(fi, rate)) is not None for fi in range(248, 303)}
        self.assertEqual([fi for fi, on in seen.items() if on], list(range(251, 301)))
        self.assertIn("(10.020-t)/0.025", sd.mute_filter(sd.silent_ranges(marks)))

    def test_video_start_offset_shifts_frames_not_marks(self):
        src = {"dur": 100.0, "w": 1920, "h": 1080, "fps": "25/1", "sar": "1:1",
               "start": 1.0, "vstart": 1.08}   # video stream starts 0.08 s after the file
        proj = {"title": "Film", "rev": 1, "marks": [
            {"mode": "B", "start": 2.0, "end": 2.0, "shape": "rect",
             "pts": [{"t": 2.0, "id": 0, "x": 0.5, "y": 0.5, "w": 0.1, "h": 0.1}]},
            {"mode": "M", "start": 5.0, "end": 5.5}]}
        plan = sd.build_plan(proj, "/videos/in/f.mkv", src, dict(sd.pan.FULL), "/x/r.json", "t")
        self.assertAlmostEqual(plan["t0"], 0.08)
        self.assertEqual(plan["start_time"], 1.0)
        self.assertEqual(list(plan["blurs"]), ["48"])        # (2.0 - 0.08) * 25
        self.assertIn("(5.000-t)", plan["af"])               # audio t is movie time already
        self.assertAlmostEqual(sd.frame_time(48, 25.0, plan["t0"]), 2.0)

    def test_probe_uses_avg_frame_rate_and_start(self):
        out = json.dumps({"streams": [{"width": 1920, "height": 800, "avg_frame_rate": "24000/1001",
                                       "r_frame_rate": "48/1", "start_time": "0.042"}],
                          "format": {"duration": "5400.5", "start_time": "0.000"}})
        with mock.patch.object(sd.subprocess, "run",
                               return_value=mock.Mock(returncode=0, stdout=out, stderr="")):
            p = sd.probe("/videos/in/none.mkv")
        self.assertEqual((p["fps"], p["vstart"], p["start"], p["dur"]),
                         ("24000/1001", 0.042, 0.0, 5400.5))
        self.assertIsNone(p["matrix"])                      # untagged

    def test_probe_reads_the_colour_matrix(self):
        for cs, want in (("bt709", "bt709"), ("smpte170m", "bt601"), ("bt470bg", "bt601"),
                         ("bt2020nc", None)):
            out = json.dumps({"streams": [{"width": 1920, "height": 1080, "avg_frame_rate": "25/1",
                                           "color_space": cs}], "format": {"duration": "10"}})
            sd._PROBES.clear()
            with mock.patch.object(sd.subprocess, "run",
                                   return_value=mock.Mock(returncode=0, stdout=out, stderr="")):
                self.assertEqual(sd.probe("/videos/in/none-%s.mkv" % cs)["matrix"], want)


if __name__ == "__main__":
    unittest.main()
