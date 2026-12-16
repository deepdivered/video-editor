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
from jobrun import reasons as R  # noqa: E402
from jobrun import steps_draft as sd  # noqa: E402
from jobrun import steps_scene as ss  # noqa: E402
from jobrun import verify as V  # noqa: E402

ANS = {"id": "c001", "action": "cut", "category": "sex_seen", "start": 10.0, "end": 20.0,
       "conf": 0.9}


class ReasonsTest(unittest.TestCase):
    def test_reason_format(self):
        self.assertEqual(R.reason("sex_seen", "Claude unsure"), "Sex scene: Claude unsure")
        for key in R.CATEGORY:
            for note in R.REASON_NOTES:
                self.assertEqual(R.reason(key, note), "%s: %s" % (R.CATEGORY[key], note))

    def test_reason_refuses_free_text(self):
        for key, note in (("sex_seen", "a long free sentence"), ("sex_seen", ""),
                          ("kissing", "short"), (None, "short"), ("Nudity", "short")):
            with self.assertRaises(ValueError, msg=(key, note)):
                R.reason(key, note)

    def test_clean_story_refuses_describe_words(self):
        self.assertIsNone(R.clean_story("she undresses"))
        self.assertIsNone(R.clean_story("then SHE is Nude"))
        self.assertIsNone(R.clean_story("x" * 121))
        self.assertIsNone(R.clean_story("   "))
        self.assertIsNone(R.clean_story(None))
        self.assertEqual(R.clean_story("loses the line where he quits"),
                         "loses the line where he quits")
        self.assertEqual(R.clean_story(" a bedside lamp. "), "a bedside lamp.")  # whole words only
        self.assertEqual(R.clean_story("y" * 120), "y" * 120)

    def test_clean_story_endings(self):
        for ok in ("loses Brad's phone call", "Brad quits", "a bedside lamp", "barely there",
                   "a sexist remark", "breastfeeding talk", "Abraham leaves"):
            self.assertEqual(R.clean_story(ok), ok, ok)
        for bad in ("he stripped", "she bared it", "a stripper", "two strippers", "moaned",
                    "bras", "beds", "showers", "undressed", "thrusting"):
            self.assertIsNone(R.clean_story(bad), bad)

    def test_guide_need_times_only(self):
        self.assertEqual(R.guide_need("nudity", 3730),
                         "Guide lists Nudity near 1:02:10: not found, check")
        self.assertEqual(R.guide_need("sex_seen", None),
                         "Guide lists Sex scene (time unknown): not found, check")
        self.assertEqual(R.guide_need("sex_heard", 2400.7),
                         "Guide lists Sex heard near 40:00: not found, check")
        with self.assertRaises(ValueError):
            R.guide_need("kissing", 5)


class MarkReasonTest(unittest.TestCase):
    def test_review_marks_use_reason(self):
        a = dict(ANS, note="check the edges", story_note="loses the job offer line")
        marks, _ = sd.review_marks([a], {"sex_seen": "cut"})
        self.assertEqual(marks[0]["reason"], "Sex scene: check the edges")
        self.assertEqual(marks[0]["note"], "loses the job offer line")

    def test_story_note_with_describe_word_is_left_out(self):
        a = dict(ANS, note="short", story_note="they undress")
        marks, _ = sd.review_marks([a], {"sex_seen": "cut"})
        self.assertEqual(marks[0]["note"], "story note left out")

    def test_old_answer_without_note_uses_fixed_note(self):
        a = dict(ANS, reason="a free text from an older run")
        marks, _ = sd.review_marks([a], {"sex_seen": "cut"})
        self.assertEqual(marks[0]["reason"], "Sex scene: Claude unsure")

    def test_r36_overruled_leave_reason_and_need(self):
        a = dict(ANS, action="leave", category="hot_heavy", conf=0.6, note="short")
        marks, _ = sd.review_marks([a], {"hot_heavy": "cut"})
        self.assertEqual(marks[0]["reason"], "Heavy petting: Claude would leave")
        need = sd.leave_needs([a], {"hot_heavy": "cut"})
        self.assertEqual(need, ["Claude would leave Heavy petting 0:10–0:20; "
                                "your setting cuts it: check"])

    def test_rescan_and_mute_marks_use_reason(self):
        self.assertEqual(V.left_mark({"start": 1.0, "end": 2.0})["reason"],
                         "Nudity: possible nudity left in")
        self.assertEqual(V.still_heard_mark({"start": 1.0, "end": 2.0})["reason"],
                         "Swear word: still heard in draft")
        rows = [{"t": 1.0, "end": 1.5, "word": "x", "form": "x", "source": "whisper"}]
        self.assertEqual(sd.word_marks(rows)[0]["reason"], "Swear word: detector hit")
        fix = V.fix_mark({"id": "m1", "shape": "rect"}, 1.0, 2.0,
                         [{"t": 1.0, "id": 1, "x": 0, "y": 0, "w": 0.1, "h": 0.1, "a": 0}], 100.0)
        self.assertEqual(fix["reason"], "Blur: check the edges")

    def test_every_job_reason_is_category_and_fixed_note(self):
        marks = [sd.review_marks([dict(ANS, note="short")], {"sex_seen": "cut"})[0][0],
                 V.left_mark({"start": 1.0, "end": 2.0}),
                 V.still_heard_mark({"start": 1.0, "end": 2.0}),
                 sd.word_marks([{"t": 1.0, "end": 1.5, "word": "x", "source": "whisper"}])[0]]
        for m in marks:
            cat, _, note = m["reason"].partition(": ")
            self.assertIn(cat, R.CATEGORY.values())
            self.assertIn(note, R.REASON_NOTES)

    def test_legacy_swear_reason_still_a_swear_mute(self):
        for r in ("swear word", ss.SWEAR_REASON):
            self.assertTrue(ss.is_swear_mute({"mode": "M", "by": "claude", "reason": r}))
        self.assertFalse(ss.is_swear_mute({"mode": "M", "by": "claude", "reason": "crowd"}))


class ReviewCheckTest(unittest.TestCase):
    def test_review_check_requires_note_enum(self):
        self.assertEqual(cs._check_review(dict(ANS, note="short")), [])
        for bad in ({}, {"note": ""}, {"note": "sex scene"}, {"note": None},
                    {"reason": "sex scene"}, {"reason": "x", "note": "free text"}):
            self.assertTrue(cs._check_review(dict(ANS, **bad)), msg=str(bad))

    def test_old_recorded_review_still_valid(self):
        old = dict(ANS, reason="sex scene")
        self.assertEqual(cs._check_review(old, legacy=True), [])
        self.assertEqual(cs.answer_errors([old], ["c001"], "review", legacy=True), [])
        self.assertTrue(cs.answer_errors([old], ["c001"], "review"))
        # a legacy answer with no reason at all, or a bad note, is still refused
        self.assertTrue(cs._check_review(dict(ANS), legacy=True))
        self.assertTrue(cs._check_review(dict(old, note="free"), legacy=True))

    def test_resume_validator_accepts_old_review_file(self):
        saved = cl.snapshot()
        self.addCleanup(cl.restore, saved)
        cs.register_validators()
        step = next(s for s in cl.CLEAN_STEPS if s.id == "review")
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "scratch"))
            with open(cs.ids_path(d, "review"), "w") as f:
                json.dump(["c001"], f)
            data = {"ok": True, "answers": [dict(ANS, reason="sex scene")]}
            self.assertTrue(step.validate(data, d))            # a new run must give a note
            self.assertEqual(step.validate_recorded(data, d), [])
            new = {"ok": True, "answers": [dict(ANS, note="short")]}
            self.assertEqual(step.validate(new, d), [])


class GuideItemTest(unittest.TestCase):
    def test_guide_category_validated_when_present(self):
        base = {"ok": True, "sites_tried": ["a"], "items": [
            {"text": "t", "sources": ["a"], "category": "nudity"}]}
        self.assertEqual(ss.validate_guides(base, "."), [])
        base["items"][0]["category"] = "kissing"
        self.assertTrue(ss.validate_guides(base, "."))
        del base["items"][0]["category"]       # live: category is required
        self.assertTrue(ss.validate_guides(base, "."))
        self.assertEqual(ss.validate_guides(base, ".", legacy=True), [])   # older output (resume)

    def test_guides_step_resume_validator_accepts_old_output(self):
        saved = cl.snapshot()
        self.addCleanup(cl.restore, saved)
        ss.register(lambda *a: None)
        step = next(s for s in cl.CLEAN_STEPS if s.id == "guides")
        old = {"ok": True, "sites_tried": ["a"], "items": [{"text": "t", "sources": ["a"]}]}
        self.assertTrue(step.validate(old, "."))
        self.assertEqual(step.validate_recorded(old, "."), [])


if __name__ == "__main__":
    unittest.main()
