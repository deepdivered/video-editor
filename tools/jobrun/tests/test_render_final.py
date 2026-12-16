"""tools/render_final.py: the parts that run without cv2 or ffmpeg (names, cut expression,
command lines, frame dropping, never-overwrite publishing). Nothing here renders for real."""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, TOOLS)
import draft  # noqa: E402
import render_final as rf  # noqa: E402
from jobrun import approval  # noqa: E402


def plan(**kw):
    p = {"movie": "/videos/in/Film.mkv", "title": "Film (2001)", "out_dir": "/videos/out",
         "tag": "req1", "result": "/tmp/r.json", "hash": "h1", "width": 1920, "height": 1080,
         "src_width": 1920, "fps": "24000/1001", "t0": 0.0, "af": "", "blurs": {}, "pans": {},
         "area": {"x": 0, "y": 0, "w": 1, "h": 1}, "cuts": [], "full": True}
    p.update(kw)
    return p


class NamingTest(unittest.TestCase):
    def test_render_name_sequence(self):
        self.assertEqual(rf.render_name("Film (2001)", 1), "Film (2001) - Clean.mp4")
        self.assertEqual(rf.render_name("Film (2001)", 2), "Film (2001) - Clean 2.mp4")
        self.assertEqual(rf.render_name("Film (2001)", 3), "Film (2001) - Clean 3.mp4")
        self.assertEqual(rf.render_name('A/B?', 1), "A-B- - Clean.mp4")

    def test_next_render_number_ignores_drafts(self):
        names = ["Film - draft 1 (low-res).mp4", "Film - draft 7 (low-res).mp4",
                 "Other - Clean 9.mp4", "Film - Clean.mp4.part", ".render-req1.tmp.mp4",
                 "Film - Clean 2x.mp4", "Film - Cleaner.mp4"]
        self.assertEqual(rf.next_render_number(names, "Film"), 1)
        names += ["Film - Clean.mp4"]
        self.assertEqual(rf.next_render_number(names, "Film"), 2)
        names += ["Film - Clean 4.mp4"]
        self.assertEqual(rf.next_render_number(names, "Film"), 5)
        self.assertEqual(rf.next_render_number(names, "Other"), 10)

    def test_draft_naming_unchanged(self):
        self.assertEqual(draft.draft_name("Film", 2), "Film - draft 2 (low-res).mp4")
        self.assertEqual(draft.next_draft_number(["Film - draft 2 (low-res).mp4",
                                                  "Film - Clean 5.mp4"], "Film"), 3)
        self.assertEqual(draft.DRAFT_NAMING.name("Film", 1), "Film - draft 1 (low-res).mp4")


class KeepExprTest(unittest.TestCase):
    def test_keep_expr_merged(self):
        self.assertEqual(rf.keep_expr([]), "")
        self.assertEqual(rf.keep_expr([[10, 12.5]]), "not(between(t,10,12.5))")
        self.assertEqual(rf.keep_expr([[0, 3], [10.25, 12]]),
                         "not(between(t,0,3)+between(t,10.25,12))")

    def test_cuts_use_the_approval_merge(self):
        cuts = approval.merged_cuts([{"mode": "C", "start": -2, "end": 3},
                                     {"mode": "C", "start": 3.01, "end": 5}], fps=24)
        self.assertEqual(rf.keep_expr(cuts), "not(between(t,0,5))")


class OffsetTest(unittest.TestCase):
    def test_video_offset(self):
        self.assertEqual(rf.video_offset(0.0, 25, []), 0.0)
        self.assertAlmostEqual(rf.video_offset(0.5, 25, []), 0.5)
        # a cut covering the start: the first kept frame lands at output 0
        self.assertAlmostEqual(rf.video_offset(0.0, 25, [[0, 3]]), 0.0, places=1)
        # a cut after the start does not move it
        self.assertAlmostEqual(rf.video_offset(0.5, 25, [[10, 12]]), 0.5)
        # a cut covering the video's late start
        self.assertAlmostEqual(rf.video_offset(0.5, 25, [[0, 3]]), 0.0, places=1)


class PlainCommandTest(unittest.TestCase):
    def test_plain_when_no_blurs_or_pans(self):
        self.assertFalse(rf.needs_frames(plan()))
        self.assertTrue(rf.needs_frames(plan(blurs={"3": [[0.5, 0.5, 0.1, 0.1, 0, "rect", {}]]})))
        self.assertTrue(rf.needs_frames(plan(pans={"3": [0, 0, 0.5, 0.5]})))

    def test_select_command(self):
        cmd = rf.plain_cmd(plan(cuts=[[10, 12]], af="volume=enable='between(t,1,2)':volume=0"),
                           "/o/.render-req1.tmp.mp4")
        j = " ".join(cmd)
        self.assertIn("select='not(between(t,10,12))',setpts=N/FRAME_RATE/TB", j)
        self.assertEqual(cmd[cmd.index("-af") + 1],
                         "volume=enable='between(t,1,2)':volume=0,"
                         "aselect='not(between(t,10,12))',asetpts=N/SR/TB")
        for a, b in (("-c:v", "libx264"), ("-preset", "medium"), ("-crf", "18"),
                     ("-profile:v", "high"), ("-level", "4.1"), ("-pix_fmt", "yuv420p"),
                     ("-c:a", "aac"), ("-b:a", "192k"), ("-ac", "2"), ("-ar", "48000"),
                     ("-movflags", "+faststart"), ("-f", "mp4"), ("-r", "24000/1001")):
            self.assertEqual(cmd[cmd.index(a) + 1], b, a)
        self.assertEqual(cmd[-1], "/o/.render-req1.tmp.mp4")
        self.assertIn("-sn", cmd)  # no subtitles
        self.assertNotIn("0:s", j)
        self.assertNotIn("scale", j)

    def test_no_cuts_no_select(self):
        cmd = rf.plain_cmd(plan(af="anull"), "/o/t.mp4")
        self.assertNotIn("-vf", cmd)
        self.assertEqual(cmd[cmd.index("-af") + 1], "anull")

    def test_no_cuts_no_mutes_no_af(self):
        self.assertNotIn("-af", rf.plain_cmd(plan(), "/o/t.mp4"))

    def test_cut_only_audio_filter(self):
        cmd = rf.plain_cmd(plan(cuts=[[1, 2]]), "/o/t.mp4")
        self.assertEqual(cmd[cmd.index("-af") + 1], "aselect='not(between(t,1,2))',asetpts=N/SR/TB")

    def test_late_video_start_is_kept(self):
        cmd = rf.plain_cmd(plan(cuts=[[10, 12]], t0=0.5), "/o/t.mp4")
        vf = cmd[cmd.index("-vf") + 1]
        self.assertTrue(vf.endswith("setpts=N/FRAME_RATE/TB+0.500000/TB"), vf)


class FrameLoopTest(unittest.TestCase):
    def test_frame_commands(self):
        dec, enc = rf.loop_cmds(plan(blurs={"1": []}, cuts=[[1, 2]], af="anull", t0=0.0),
                                "/o/t.mp4")
        j = " ".join(dec)
        self.assertIn("scale=1920:1080,fps=24000/1001", j)
        self.assertIn("rawvideo", j)
        self.assertEqual(enc[enc.index("-af") + 1],
                         "anull,aselect='not(between(t,1,2))',asetpts=N/SR/TB")
        self.assertEqual(enc[enc.index("-preset") + 1], "medium")
        self.assertEqual(enc[enc.index("-crf") + 1], "18")
        self.assertEqual(enc[enc.index("-ar") + 1], "48000")
        self.assertNotIn("-itsoffset", enc)

    def test_offset_with_late_video(self):
        _, enc = rf.loop_cmds(plan(blurs={"1": []}, t0=0.5), "/o/t.mp4")
        self.assertEqual(enc[enc.index("-itsoffset") + 1], "0.500000")

    def test_frames_in_cuts_are_not_written(self):
        W = H = 2
        frame = b"\x00" * (W * H * 3)
        dec = mock.Mock()
        dec.stdout = io.BytesIO(frame * 10)
        dec.wait.return_value = 0
        written = []
        enc = mock.Mock()
        enc.stdin = mock.Mock(write=written.append, close=lambda: None)
        enc.wait.return_value = 0
        p = plan(width=W, height=H, src_width=W, fps="10", cuts=[[0.2, 0.5]],
                 blurs={"99": []}, t0=0.0)
        with mock.patch.object(rf.draft, "_cv", return_value=(None, None)), \
                mock.patch.object(rf.subprocess, "Popen", side_effect=[dec, enc]):
            rf.render_frames(p, "/o/t.mp4")
        # frames at 0.0 .. 0.9; 0.2 .. 0.5 inclusive are dropped (as between() does)
        self.assertEqual(len(written), 10 - 4)

    def test_ffmpeg_failure_raises(self):
        dec = mock.Mock(stdout=io.BytesIO(b"\x00" * 12 * 3))
        dec.wait.return_value = 1
        enc = mock.Mock()
        enc.wait.return_value = 0
        p = plan(width=2, height=2, src_width=2, fps="10", blurs={"99": []})
        with mock.patch.object(rf.draft, "_cv", return_value=(None, None)), \
                mock.patch.object(rf.subprocess, "Popen", side_effect=[dec, enc]):
            with self.assertRaises(RuntimeError):
                rf.render_frames(p, "/o/t.mp4")


class PublishTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.out = os.path.join(self._tmp.name, "out")
        os.makedirs(self.out)
        self.result = os.path.join(self._tmp.name, "result.json")
        self.tmp = os.path.join(self.out, ".render-req1.tmp.mp4")

    def write(self, path, data=b"video"):
        with open(path, "wb") as f:
            f.write(data)

    def read(self):
        with open(self.result) as f:
            return json.load(f)

    def test_publish_never_overwrites(self):
        self.write(self.tmp, b"new")
        first = os.path.join(self.out, "Film - Clean.mp4")
        self.write(first, b"earlier")
        res = draft.publish(self.tmp, self.out, "Film", self.result, "h1", rf.RENDER_NAMING)
        self.assertEqual((res["n"], res["name"]), (2, "Film - Clean 2.mp4"))
        with open(first, "rb") as f:
            self.assertEqual(f.read(), b"earlier")
        with open(os.path.join(self.out, "Film - Clean 2.mp4"), "rb") as f:
            self.assertEqual(f.read(), b"new")
        self.assertEqual(self.read(), res)

    def test_publish_skips_a_name_taken_after_numbering(self):
        self.write(self.tmp, b"new")

        def stale(names, title):
            return 1  # numbering raced: Clean 1 exists already
        self.write(os.path.join(self.out, "Film - Clean.mp4"), b"earlier")
        naming = draft.Naming(rf.render_name, stale)
        res = draft.publish(self.tmp, self.out, "Film", self.result, "h1", naming)
        self.assertEqual(res["n"], 2)

    def test_pending_result_finished_first(self):
        self.write(self.tmp, b"video")
        final = os.path.join(self.out, "Film - Clean.mp4")
        self.write(final, b"")  # reserved, not yet replaced
        draft.write_json(self.result, {"name": "Film - Clean.mp4", "n": 1, "path": final,
                                       "hash": "h1", "pending": True, "tmp": self.tmp})
        res = draft.finish_pending(self.result, "Film", rf.RENDER_NAMING)
        self.assertEqual((res["n"], self.read().get("pending")), (1, None))
        with open(final, "rb") as f:
            self.assertEqual(f.read(), b"video")

    def test_pending_taken_name_gets_next_clean_number(self):
        self.write(self.tmp, b"video")
        final = os.path.join(self.out, "Film - Clean.mp4")
        self.write(final, b"someone else")
        draft.write_json(self.result, {"name": "Film - Clean.mp4", "n": 1, "path": final,
                                       "hash": "h1", "pending": True, "tmp": self.tmp})
        res = rf.finish_pending(self.result, "Film")
        self.assertEqual(res["name"], "Film - Clean 2.mp4")
        with open(final, "rb") as f:
            self.assertEqual(f.read(), b"someone else")

    def test_main_finishes_pending_without_rendering(self):
        self.write(self.tmp)
        final = os.path.join(self.out, "Film - Clean.mp4")
        draft.write_json(self.result, {"name": "Film - Clean.mp4", "n": 1, "path": final,
                                       "hash": "h1", "pending": True, "tmp": self.tmp})
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film"), f)
        with mock.patch.object(rf, "render") as r:
            self.assertEqual(rf.main(["render_final.py", pf]), 0)
        r.assert_not_called()
        self.assertTrue(os.path.isfile(final))

    def test_main_renders_and_publishes_and_cleans_tmp(self):
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film"), f)

        def fake_render(p, tmp):
            self.write(tmp)
        with mock.patch.object(rf, "render", side_effect=fake_render):
            self.assertEqual(rf.main(["render_final.py", pf]), 0)
        self.assertEqual(sorted(os.listdir(self.out)), ["Film - Clean.mp4"])
        self.assertEqual(self.read()["name"], "Film - Clean.mp4")

    def test_main_failure_leaves_no_named_file(self):
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film"), f)

        def bad(p, tmp):
            self.write(tmp, b"half")
            raise RuntimeError("ffmpeg failed")
        with mock.patch.object(rf, "render", side_effect=bad):
            with self.assertRaises(RuntimeError):
                rf.main(["render_final.py", pf])
        self.assertEqual(os.listdir(self.out), [])

    def test_render_dispatch(self):
        with mock.patch.object(rf, "render_frames") as f, mock.patch.object(rf, "render_plain") as g:
            rf.render(plan(), "/o/t.mp4")
            g.assert_called_once()
            rf.render(plan(pans={"1": [0, 0, 1, 1]}), "/o/t.mp4")
            f.assert_called_once()


if __name__ == "__main__":
    unittest.main()
