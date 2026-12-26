import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from jobrun import checklist as cl  # noqa: E402

CLEAN_IDS = ["guides", "subs", "scan", "scan2", "candidates", "review", "words",
             "marks", "blur", "draft", "verify_mutes", "verify_picture", "report"]
NOTES_IDS = ["notes", "marks", "blur", "draft", "verify_mutes", "verify_picture", "report"]
RENDER_SPEC = [("render_check", "script", False), ("render", "script", True),
               ("check_file", "script", True), ("check_mutes", "script", True),
               ("check_joins", "batch", True), ("check_picture", "batch", True),
               ("render_report", "script", False)]


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(cl.restore, cl.snapshot())
        self.addCleanup(self._tmp.cleanup)

    def _write(self, step, data):
        p = cl.out_path(self.dir, step)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(data, f)

    def test_order_fixed(self):
        self.assertEqual([s.id for s in cl.CLEAN_STEPS], CLEAN_IDS)
        self.assertEqual([s.id for s in cl.NOTES_STEPS], NOTES_IDS)
        self.assertEqual([s.n for s in cl.CLEAN_STEPS], list(range(1, 14)))
        self.assertEqual([s.n for s in cl.NOTES_STEPS], list(range(1, 8)))

    def test_render_steps_order(self):
        self.assertEqual([(s.id, s.kind, s.heavy) for s in cl.RENDER_STEPS], RENDER_SPEC)
        self.assertEqual([s.n for s in cl.RENDER_STEPS], list(range(1, 8)))

    def test_out_path(self):
        s = cl.CLEAN_STEPS[2]
        self.assertEqual(cl.out_path("/p", s), os.path.join("/p", "steps", "03-scan.json"))

    def test_next_step_is_first_missing(self):
        self._write(cl.CLEAN_STEPS[0], {"ok": True})
        self._write(cl.CLEAN_STEPS[1], {"ok": True})
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "scan")

    def test_next_step_no_skipping_over_a_gap(self):
        self._write(cl.CLEAN_STEPS[0], {"ok": True})
        self._write(cl.CLEAN_STEPS[2], {"ok": True})
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "subs")

    def test_invalid_output_not_counted(self):
        self._write(cl.CLEAN_STEPS[0], {"ok": False})
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "guides")
        # unparseable file also not counted
        p = cl.out_path(self.dir, cl.CLEAN_STEPS[0])
        with open(p, "w") as f:
            f.write("{half")
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "guides")

    def test_record_refuses_invalid_and_writes_nothing(self):
        step = cl.CLEAN_STEPS[0]
        with self.assertRaises(cl.Invalid) as cm:
            cl.record(self.dir, step, {"ok": False})
        self.assertTrue(cm.exception.errors)
        self.assertFalse(os.path.exists(cl.out_path(self.dir, step)))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "steps")))

    def test_record_writes_valid_atomically(self):
        step = cl.CLEAN_STEPS[0]
        cl.record(self.dir, step, {"ok": True, "x": "é"})
        with open(cl.out_path(self.dir, step), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"ok": True, "x": "é"})
        self.assertEqual(os.listdir(os.path.join(self.dir, "steps")), ["01-guides.json"])

    def test_all_done_returns_none(self):
        for s in cl.NOTES_STEPS:
            self._write(s, {"ok": True})
        self.assertIsNone(cl.next_step(self.dir, cl.NOTES_STEPS))

    def test_registered_validator_used(self):
        cl.register("guides", lambda data, projdir: [] if data.get("n") == 1 else ["need n=1"])
        step = cl.CLEAN_STEPS[0]
        with self.assertRaises(cl.Invalid) as cm:
            cl.record(self.dir, step, {"ok": True})
        self.assertEqual(cm.exception.errors, ["need n=1"])
        cl.record(self.dir, step, {"n": 1})
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "subs")

    def test_recorded_output_rechecked_with_resume_validator(self):
        # I1: live state Ed changes after a step was recorded must not make it run again
        live = {"ok": True}
        cl.register("guides", lambda data, projdir: [] if live["ok"] else ["Ed changed it"],
                    resume=lambda data, projdir: [] if data.get("ok") is True else ["shape"])
        steps = cl.CLEAN_STEPS
        cl.record(self.dir, steps[0], {"ok": True})
        live["ok"] = False
        self.assertEqual(cl.next_step(self.dir, steps).id, "subs")
        with self.assertRaises(cl.Invalid):  # the full check still runs at record time
            cl.record(self.dir, steps[0], {"ok": True})
        self._write(steps[0], {"ok": False})  # a bad shape is still not done
        self.assertEqual(cl.next_step(self.dir, steps).id, "guides")

    def test_register_without_resume_uses_full_check(self):
        cl.register("guides", lambda d, p: [], resume=lambda d, p: ["no"])
        cl.register("guides", lambda d, p: [])
        self._write(cl.CLEAN_STEPS[0], {"ok": True})
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "subs")

    def test_default_validator_rejects_non_dict(self):
        with self.assertRaises(cl.Invalid):
            cl.record(self.dir, cl.CLEAN_STEPS[0], [1, 2])

    def test_record_file_mode_follows_umask(self):
        old = os.umask(0o002)
        try:
            cl.record(self.dir, cl.CLEAN_STEPS[0], {"ok": True})
        finally:
            os.umask(old)
        mode = os.stat(cl.out_path(self.dir, cl.CLEAN_STEPS[0])).st_mode & 0o777
        self.assertEqual(mode, 0o664)

    def test_raising_validator_means_not_done(self):
        self._write(cl.CLEAN_STEPS[0], {"ok": True})
        cl.register("guides", lambda data, projdir: data["missing"])
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "guides")

    def test_raising_validator_in_record_is_invalid(self):
        cl.register("guides", lambda data, projdir: data["missing"])
        with self.assertRaises(cl.Invalid) as cm:
            cl.record(self.dir, cl.CLEAN_STEPS[0], {"ok": True})
        self.assertTrue(cm.exception.errors[0].startswith("validator error: KeyError"))
        self.assertFalse(os.path.exists(cl.out_path(self.dir, cl.CLEAN_STEPS[0])))

    def test_reset_from_keeps_earlier(self):
        for s in cl.CLEAN_STEPS[:5]:
            self._write(s, {"ok": True})
        self._write(cl.CLEAN_STEPS[3], {"ok": True, "v": 1})
        # pre-existing .old gets overwritten
        old = cl.out_path(self.dir, cl.CLEAN_STEPS[3]) + ".old"
        with open(old, "w") as f:
            f.write("stale")
        cl.reset_from(self.dir, cl.CLEAN_STEPS, "scan2")
        for s in cl.CLEAN_STEPS[:3]:
            self.assertTrue(os.path.exists(cl.out_path(self.dir, s)))
        for s in cl.CLEAN_STEPS[3:5]:
            p = cl.out_path(self.dir, s)
            self.assertFalse(os.path.exists(p))
            self.assertTrue(os.path.exists(p + ".old"))
        with open(old) as f:
            self.assertEqual(json.load(f), {"ok": True, "v": 1})
        self.assertEqual(cl.next_step(self.dir, cl.CLEAN_STEPS).id, "scan2")

    def test_reset_from_unknown_step(self):
        with self.assertRaises(KeyError):
            cl.reset_from(self.dir, cl.CLEAN_STEPS, "nope")

    def test_rerun_carries_fields(self):
        e = cl.Rerun("scan", "bad mute")
        self.assertEqual((e.from_step, e.reason), ("scan", "bad mute"))
        self.assertIsInstance(e, Exception)


if __name__ == "__main__":
    unittest.main()


class ModeOfTest(unittest.TestCase):
    def test_explicit_mode_wins(self):
        for m in ("normal", "quick", "lucky"):
            self.assertEqual(cl.mode_of({"mode": m, "lucky": False}), m)

    def test_old_fields_map_to_mode(self):
        self.assertEqual(cl.mode_of({"lucky": True, "auto_render": True}), "lucky")
        self.assertEqual(cl.mode_of({"lucky": True, "auto_render": False}), "quick")
        self.assertEqual(cl.mode_of({"lucky": True}), "quick")
        self.assertEqual(cl.mode_of({}), "normal")
        self.assertEqual(cl.mode_of({"lucky": False, "auto_render": True}), "normal")

    def test_old_lucky_request_has_no_lucky_field(self):
        self.assertEqual(cl.mode_of({"kind": "lucky", "auto_render": True}), "lucky")
        self.assertEqual(cl.mode_of({"kind": "lucky", "auto_render": False}), "quick")

    def test_bad_mode_falls_back_to_old_fields(self):
        self.assertEqual(cl.mode_of({"mode": "turbo"}), "normal")
        self.assertEqual(cl.mode_of({"mode": 3, "lucky": True, "auto_render": True}), "lucky")
