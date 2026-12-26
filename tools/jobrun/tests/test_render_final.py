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
         "src_width": 1920, "src_height": 1080, "fps": "24000/1001", "t0": 0.0, "af": "", "blurs": {}, "pans": {},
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


TB = 1.0 / 90000


def ev(expr, t):
    """Evaluate an ffmpeg expression for a frame at source time t (PTS in a 1/90000 base)."""
    ns = {"gte": lambda x, y: float(x >= y), "lt": lambda x, y: float(x < y),
          "T": t, "t": t, "PTS": t / TB, "TB": TB}
    return eval(expr, {"__builtins__": {}}, ns)


def kept(exprs, t):
    return all(ev(e, t) for e in exprs)


def mapped(exprs, t):
    """Output time after the chained setpts expressions (first in the list runs first)."""
    for e in exprs:
        t = ev(e, t) * TB
    return t


class KeepExprTest(unittest.TestCase):
    def test_keep_expr_merged(self):
        self.assertEqual(rf.keep_expr([]), "")
        self.assertEqual(rf.keep_expr([[10, 12.5]]), "not(gte(t,10)*lt(t,12.5))")
        self.assertEqual(rf.keep_expr([[0, 3], [10.25, 12]]),
                         "not(gte(t,0)*lt(t,3)+gte(t,10.25)*lt(t,12))")

    def test_cuts_use_the_approval_merge(self):
        cuts = approval.merged_cuts([{"mode": "C", "start": -2, "end": 3},
                                     {"mode": "C", "start": 3.01, "end": 5}], fps=24)
        self.assertEqual(rf.keep_expr(cuts), "not(gte(t,0)*lt(t,5))")

    def test_pts_expr_text(self):
        self.assertEqual(rf.pts_expr([[10, 12.5]]), "PTS-(gte(T,12.5)*2.5)/TB")
        self.assertEqual(rf.pts_expr([[1, 2], [4, 7]]),
                         "PTS-(gte(T,2)*1+gte(T,7)*3)/TB")

    def test_thirty_frame_exact_cuts_map_like_approval(self):
        fps, dur = 25, 400.0
        cuts = [[round(10.0 * i + 1.2, 9), round(10.0 * i + 1.2 + 0.04 * (i + 1), 9)]
                for i in range(30)]
        kept = out = 0
        for fi in range(int(dur * fps)):
            t = fi / fps
            keep = ev(rf.keep_expr(cuts), t)
            want = approval.out_time(t, cuts)
            inside = any(a <= t < b for a, b in cuts)
            self.assertEqual(bool(keep), not inside, t)
            if keep:
                kept += 1
                got = ev(rf.pts_expr(cuts), t) * TB
                self.assertAlmostEqual(got, want, delta=1e-6, msg=str(t))
        removed = sum(b - a for a, b in cuts)
        self.assertEqual(kept, round((approval.expected_length(dur, cuts)) * fps))
        self.assertAlmostEqual(dur - removed, kept / fps, delta=1e-6)

    def test_late_audio_start_keeps_its_delay(self):
        cuts = [[10, 12]]
        # audio first frame at 0.5 (astart - start), video from 0: no cut moves it
        self.assertAlmostEqual(ev(rf.pts_expr(cuts), 0.5) * TB, 0.5, delta=1e-9)
        self.assertAlmostEqual(ev(rf.pts_expr(cuts), 13.0) * TB, 11.0, delta=1e-9)
        # a cut over the late start: the first kept audio frame lands at 0
        self.assertAlmostEqual(ev(rf.pts_expr([[0, 3]]), 3.0) * TB, 0.0, delta=1e-9)


class OffsetTest(unittest.TestCase):
    def test_video_offset(self):
        self.assertEqual(rf.video_offset(0.0, 25, []), 0.0)
        self.assertAlmostEqual(rf.video_offset(0.5, 25, []), 0.5, delta=1e-9)
        # a cut covering the start: the first kept frame (3.0, the cut end is kept) is at 0
        self.assertAlmostEqual(rf.video_offset(0.0, 25, [[0, 3]]), 0.0, delta=1e-9)
        self.assertAlmostEqual(rf.video_offset(0.5, 25, [[10, 12]]), 0.5, delta=1e-9)
        # late video start inside a cut: frames at 0.5 + k/25, first kept is 3.02
        self.assertAlmostEqual(rf.video_offset(0.5, 25, [[0, 3]]), 0.02, delta=1e-9)


class PlainCommandTest(unittest.TestCase):
    def test_plain_when_no_blurs_or_pans(self):
        self.assertFalse(rf.needs_frames(plan()))
        self.assertTrue(rf.needs_frames(plan(blurs={"3": [[0.5, 0.5, 0.1, 0.1, 0, "rect", {}]]})))
        self.assertTrue(rf.needs_frames(plan(pans={"3": [0, 0, 0.5, 0.5]})))

    def test_select_command(self):
        cmd = rf.plain_cmd(plan(cuts=[[10, 12]], fps="25",
                                af="volume=enable='between(t,1,2)':volume=0"),
                           "/o/.render-req1.tmp.mp4")
        j = " ".join(cmd)
        self.assertEqual(cmd[cmd.index("-vf") + 1],
                         "select='not(gte(t,9.98)*lt(t,11.98))',setpts='PTS-(gte(T,11.98)*2)/TB'")
        self.assertEqual(cmd[cmd.index("-af") + 1],
                         "volume=enable='between(t,1,2)':volume=0,"
                         "aselect='not(gte(t,10)*lt(t,12))',asetpts='PTS-(gte(T,12)*2)/TB',"
                         "aresample=async=1:min_hard_comp=0.01:first_pts=0")
        for a, b in (("-c:v", "libx264"), ("-preset", "medium"), ("-crf", "18"),
                     ("-profile:v", "high"), ("-level", "4.1"), ("-pix_fmt", "yuv420p"),
                     ("-c:a", "aac"), ("-b:a", "192k"), ("-ac", "2"), ("-ar", "48000"),
                     ("-movflags", "+faststart"), ("-f", "mp4"), ("-r", "25"),
                     ("-map_chapters", "-1"), ("-colorspace", "bt709"),
                     ("-color_primaries", "bt709"), ("-color_trc", "bt709")):
            self.assertEqual(cmd[cmd.index(a) + 1], b, a)
        self.assertEqual(cmd[-1], "/o/.render-req1.tmp.mp4")
        self.assertIn("-sn", cmd)
        self.assertNotIn("0:s", j)
        self.assertNotIn("scale", j)
        self.assertNotIn("N/FRAME_RATE", j)
        self.assertIn("-progress", cmd)

    def test_no_cuts_no_select(self):
        cmd = rf.plain_cmd(plan(af="anull"), "/o/t.mp4")
        self.assertNotIn("-vf", cmd)
        self.assertEqual(cmd[cmd.index("-af") + 1], "anull")

    def test_no_cuts_no_mutes_no_af(self):
        self.assertNotIn("-af", rf.plain_cmd(plan(), "/o/t.mp4"))

    def test_cut_only_audio_filter(self):
        cmd = rf.plain_cmd(plan(cuts=[[1, 2]], fps="25"), "/o/t.mp4")
        self.assertEqual(cmd[cmd.index("-af") + 1],
                         "aselect='not(gte(t,1)*lt(t,2))',asetpts='PTS-(gte(T,2)*1)/TB',"
                         "aresample=async=1:min_hard_comp=0.01:first_pts=0")

    def test_late_video_start_is_not_reset(self):
        cmd = rf.plain_cmd(plan(cuts=[[10, 12]], t0=0.5, fps="25"), "/o/t.mp4")
        self.assertNotIn("STARTPTS", " ".join(cmd))

    def test_matrix_default_and_tags(self):
        sd = rf.plain_cmd(plan(width=720, height=480, src_width=720, src_height=480), "/o/t.mp4")
        self.assertEqual(sd[sd.index("-colorspace") + 1], "smpte170m")
        self.assertEqual(sd[sd.index("-color_primaries") + 1], "smpte170m")
        hd = rf.plain_cmd(plan(matrix="bt601"), "/o/t.mp4")
        self.assertEqual(hd[hd.index("-colorspace") + 1], "smpte170m")
        for w, h, want in ((1280, 536, "bt709"), (1920, 800, "bt709"), (720, 576, "bt601"),
                           (1024, 576, "bt601"), (720, 480, "bt601"), (854, 577, "bt709")):
            self.assertEqual(rf.matrix_of({"width": w, "height": h}), want, (w, h))
        self.assertEqual(rf.matrix_of({"width": 1280, "height": 536, "matrix": "bt601"}), "bt601")


class ProgressTest(unittest.TestCase):
    def test_plain_progress_lines(self):
        lines = ["frame=100\n", "out_time_us=4000000\n", "progress=continue\n",
                 "frame=5001\n", "out_time_us=208000000\n", "progress=continue\n",
                 "frame=9000\n", "out_time_us=375000000\n", "progress=end\n"]
        proc = mock.Mock(stdout=iter(lines))
        proc.wait.return_value = 0
        out = io.StringIO()
        with mock.patch.object(rf.subprocess, "Popen", return_value=proc), \
                mock.patch("sys.stdout", out):
            rf.render_plain(plan(cuts=[[1, 2]]), "/o/t.mp4")
        self.assertEqual(out.getvalue().strip().splitlines(), ["frame 5001 (208 s)"])

    def test_plain_killed_on_interrupt(self):
        def lines():
            yield "frame=1\n"
            raise SystemExit(143)
        proc = mock.Mock(stdout=lines())
        with mock.patch.object(rf.subprocess, "Popen", return_value=proc):
            with self.assertRaises(SystemExit):
                rf.render_plain(plan(), "/o/t.mp4")
        proc.kill.assert_called_once()
        proc.wait.assert_called()

    def test_plain_failure_raises(self):
        proc = mock.Mock(stdout=iter([]))
        proc.wait.return_value = 1
        with mock.patch.object(rf.subprocess, "Popen", return_value=proc):
            with self.assertRaises(RuntimeError):
                rf.render_plain(plan(), "/o/t.mp4")


class SnapAndChunkTest(unittest.TestCase):
    RATE = 24000 / 1001.0

    def random_cuts(self, n, seed=7):
        import random
        rnd = random.Random(seed)
        cuts, t = [], 2.0
        for _ in range(n):
            a = round(t + rnd.uniform(1, 9), 3)
            b = round(a + rnd.uniform(0.05, 4), 3)
            cuts.append([a, b])
            t = b
        return cuts

    def test_snap_cuts_to_the_frame_grid(self):
        rate, t0 = self.RATE, 0.0417
        got = approval.snap_cuts([[1.0004, 2.5], [2.5, 3.0], [5.0, 5.0001]], rate, t0)
        self.assertEqual(len(got), 1)  # touching cuts merge, a zero-length one is dropped
        for t in got[0]:
            self.assertAlmostEqual((t - t0) * rate, round((t - t0) * rate), delta=1e-9)
        self.assertAlmostEqual(got[0][0], t0 + round((1.0004 - t0) * rate) / rate, delta=1e-12)
        self.assertFalse(hasattr(rf, "snap_cuts"))

    def test_sixty_random_ms_cuts_frame_loop_matches_the_mapping(self):
        rate, t0 = self.RATE, 0.0417
        p = plan(fps="24000/1001", cuts=self.random_cuts(60), t0=t0)
        cuts = rf.plan_cuts(p)
        pad = 0.5 / rate
        keep, pts = rf.keep_exprs(cuts, pad), rf.pts_exprs(cuts, pad)
        off = rf.video_offset(t0, rate, cuts)
        j = 0
        for fi in range(int(cuts[-1][1] * rate) + 200):
            t = t0 + fi / rate
            loop_keeps = not rf.in_cut(t, cuts)
            self.assertEqual(bool(kept(keep, t)), loop_keeps, fi)
            if loop_keeps:
                self.assertAlmostEqual(mapped(pts, t), off + j / rate, delta=1e-6, msg=str(fi))
                j += 1

    def test_approval_and_render_agree_on_150_cuts(self):
        rate, t0 = self.RATE, 0.0417
        marks = [{"mode": "C", "start": a, "end": b} for a, b in self.random_cuts(150, seed=11)]
        cuts = approval.merged_cuts(marks, fps=rate, t0=t0)
        self.assertEqual(rf.plan_cuts(plan(fps="24000/1001", cuts=cuts, t0=t0)), cuts)
        n = int(cuts[-1][1] * rate) + 300
        dur = t0 + n / rate
        pad = 0.5 / rate
        keep, pts = rf.keep_exprs(cuts, pad), rf.pts_exprs(cuts, pad)
        last = None
        for fi in range(n):
            t = t0 + fi / rate
            want = approval.out_time(t, cuts)
            self.assertEqual(bool(kept(keep, t)), want is not None, fi)
            if want is not None:
                self.assertAlmostEqual(mapped(pts, t), want, delta=1e-6, msg=str(fi))
                last = want
        self.assertAlmostEqual(last + 1 / rate, approval.expected_length(dur, cuts), delta=1e-6)

    def test_chunked_expressions_equal_one_big_one(self):
        cuts = [[10.0 * i + 1.0, 10.0 * i + 1.0 + 0.04 * (i % 7 + 1)] for i in range(120)]
        cuts = [[round(a, 9), round(b, 9)] for a, b in cuts]
        keep, pts = rf.keep_exprs(cuts), rf.pts_exprs(cuts)
        self.assertEqual((len(keep), len(pts)), (3, 3))
        self.assertTrue(all(e.count("lt(t,") <= 40 for e in keep))
        big_keep, big_pts = rf.keep_expr(cuts), rf.pts_expr(cuts)
        for fi in range(0, 1300 * 25, 37):
            t = fi / 25.0
            self.assertEqual(bool(kept(keep, t)), bool(ev(big_keep, t)), t)
            if ev(big_keep, t):
                self.assertAlmostEqual(mapped(pts, t), ev(big_pts, t) * TB, delta=1e-6)
        cmd = rf.plain_cmd(plan(cuts=cuts, fps="25"), "/o/t.mp4")
        self.assertEqual(cmd[cmd.index("-vf") + 1].count("select="), 3)
        self.assertEqual(cmd[cmd.index("-vf") + 1].count("setpts="), 3)


class FullSizeTest(unittest.TestCase):
    def test_full_plan_must_match_source(self):
        rf.check_full(plan())
        for bad in (dict(width=960), dict(height=540), dict(src_height=None)):
            with self.assertRaises(ValueError):
                rf.check_full(plan(**bad))
        rf.check_full(plan(width=960, height=540, full=False))


class FrameLoopTest(unittest.TestCase):
    def test_frame_commands(self):
        dec, enc = rf.loop_cmds(plan(blurs={"1": []}, cuts=[[1, 2]], af="anull", t0=0.0,
                                     fps="25"), "/o/t.mp4")
        j = " ".join(dec)
        self.assertIn("scale=1920:1080:in_color_matrix=bt709:out_color_matrix=bt709,fps=25", j)
        self.assertIn("rawvideo", j)
        self.assertEqual(enc[enc.index("-af") + 1],
                         "anull,aselect='not(gte(t,1)*lt(t,2))',asetpts='PTS-(gte(T,2)*1)/TB',"
                         "aresample=async=1:min_hard_comp=0.01:first_pts=0")
        self.assertIn("scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
                      enc[enc.index("-vf") + 1])
        self.assertEqual(enc[enc.index("-colorspace") + 1], "bt709")
        self.assertEqual(enc[enc.index("-map_chapters") + 1], "-1")
        self.assertEqual(enc[enc.index("-preset") + 1], "medium")
        self.assertEqual(enc[enc.index("-crf") + 1], "18")
        self.assertEqual(enc[enc.index("-ar") + 1], "48000")
        self.assertNotIn("-itsoffset", enc)

    def test_offset_with_late_video(self):
        _, enc = rf.loop_cmds(plan(blurs={"1": []}, t0=0.5, fps="25"), "/o/t.mp4")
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
        p = plan(width=W, height=H, src_width=W, src_height=H, fps="10", cuts=[[0.2, 0.5]],
                 blurs={"99": []}, t0=0.0)
        with mock.patch("sys.stdout", io.StringIO()), mock.patch.object(rf.draft, "_cv", return_value=(None, None)), \
                mock.patch.object(rf.subprocess, "Popen", side_effect=[dec, enc]):
            rf.render_frames(p, "/o/t.mp4")
        # frames at 0.0 .. 0.9; [0.2, 0.5) is dropped: 0.2, 0.3, 0.4
        self.assertEqual(len(written), 10 - 3)

    def test_ffmpeg_failure_raises(self):
        dec = mock.Mock(stdout=io.BytesIO(b"\x00" * 12 * 3))
        dec.wait.return_value = 1
        enc = mock.Mock()
        enc.wait.return_value = 0
        p = plan(width=2, height=2, src_width=2, src_height=2, fps="10", blurs={"99": []})
        with mock.patch.object(rf.draft, "_cv", return_value=(None, None)), \
                mock.patch.object(rf.subprocess, "Popen", side_effect=[dec, enc]):
            with self.assertRaises(RuntimeError):
                rf.render_frames(p, "/o/t.mp4")


class PublishTest(unittest.TestCase):
    def setUp(self):
        quiet = mock.patch("sys.stdout", io.StringIO())
        quiet.start()
        self.addCleanup(quiet.stop)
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

    def test_result_has_length(self):
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film"), f)
        with mock.patch.object(rf, "render", side_effect=lambda p, t: self.write(t)), \
                mock.patch.object(rf, "probe_length", return_value=5400.04) as pl:
            rf.main(["render_final.py", pf])
        self.assertEqual(self.read()["length"], 5400.04)
        self.assertTrue(pl.call_args[0][0].endswith(".tmp.mp4"))

    def test_failed_probe_publishes_with_length_none(self):
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film"), f)
        with mock.patch.object(rf, "render", side_effect=lambda p, t: self.write(t)), \
                mock.patch.object(rf, "probe_length", side_effect=RuntimeError("no duration")):
            self.assertEqual(rf.main(["render_final.py", pf]), 0)
        self.assertIsNone(self.read()["length"])
        self.assertTrue(os.path.isfile(os.path.join(self.out, "Film - Clean.mp4")))

    def test_pending_is_finished_before_the_size_check(self):
        self.write(self.tmp)
        final = os.path.join(self.out, "Film - Clean.mp4")
        draft.write_json(self.result, {"name": "Film - Clean.mp4", "n": 1, "path": final,
                                       "hash": "h0", "pending": True, "tmp": self.tmp})
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film", width=960), f)
        with self.assertRaises(ValueError):
            rf.main(["render_final.py", pf])
        self.assertTrue(os.path.isfile(final))
        self.assertNotIn("pending", self.read())

    def test_pending_keeps_length(self):
        self.write(self.tmp, b"video")
        final = os.path.join(self.out, "Film - Clean.mp4")
        draft.write_json(self.result, {"name": "Film - Clean.mp4", "n": 1, "path": final,
                                       "hash": "h1", "length": 12.5, "pending": True,
                                       "tmp": self.tmp})
        self.assertEqual(rf.finish_pending(self.result, "Film")["length"], 12.5)

    def test_main_renders_and_publishes_and_cleans_tmp(self):
        pf = os.path.join(self._tmp.name, "plan.json")
        with open(pf, "w") as f:
            json.dump(plan(out_dir=self.out, result=self.result, title="Film"), f)

        def fake_render(p, tmp):
            self.write(tmp)
        with mock.patch.object(rf, "render", side_effect=fake_render), \
                mock.patch.object(rf, "probe_length", return_value=1.0):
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
