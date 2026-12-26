import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", ".."))
for p in (os.path.join(TOOLS, "marker"), TOOLS):
    if p not in sys.path:
        sys.path.insert(0, p)

from jobrun import claude_step  # noqa: E402
from jobrun import steps_draft as sd  # noqa: E402
from jobrun import steps_render as R  # noqa: E402
from jobrun import steps_scene as ss  # noqa: E402
from jobrun import verify as V  # noqa: E402
from jobrun import voice  # noqa: E402
import draft  # noqa: E402
import render_final as rf  # noqa: E402
import voice_split as vs  # noqa: E402


def swear(i, a, b, **kw):
    return dict({"id": i, "mode": "M", "start": a, "end": b, "by": "claude",
                 "reason": ss.SWEAR_REASON}, **kw)


def other(i, a, b, mode="M", **kw):
    return dict({"id": i, "mode": mode, "start": a, "end": b, "by": "ed", "reason": "x"}, **kw)


class RangesTest(unittest.TestCase):
    def test_only_swear_mutes_keep_the_rest_of_the_sound(self):
        got = voice.voice_ranges([swear("a", 1, 2), other("b", 10, 12), other("c", 20, 30, "C")])
        self.assertEqual(got, [[1.0, 2.0]])

    def test_ed_mute_over_a_found_word_is_a_swear_mute(self):
        self.assertEqual(voice.voice_ranges([other("b", 10, 12)], [{"t": 10.5, "end": 11}]),
                         [[10.0, 12.0]])

    def test_full_mute_touching_cut_silence_and_lowered_stay_silent(self):
        marks = [swear("a", 1, 2, full_mute=True), swear("b", 10, 11), other("c", 10.5, 20, "C"),
                 swear("d", 30, 31), other("e", 31.02, 40), swear("f", 50, 51),
                 other("g", 50.5, 60, gain_db=-12), swear("h", 70, 71)]
        self.assertEqual(voice.voice_ranges(marks), [[70.0, 71.0]])

    def test_joined_swears_become_one_range(self):
        self.assertEqual(voice.voice_ranges([swear("a", 1, 2), swear("b", 2.03, 3)]), [[1.0, 3.0]])


class MakeBedTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.root = os.path.join(d, "work", "projects")
        self.projdir = os.path.join(self.root, "film", "runs", "r1")
        os.makedirs(self.projdir)
        self.model = os.path.join(d, "voice")
        os.makedirs(self.model)
        open(os.path.join(self.model, "mel_kj.ckpt"), "w").close()
        for p in (mock.patch.dict(os.environ, {"JOB_WORK": os.path.join(d, "work")}),
                  mock.patch.object(voice, "VOICE_DIR", self.model),
                  mock.patch.object(voice, "run_split", self.fake)):
            p.start()
            self.addCleanup(p.stop)
        self.req = {"root": self.root, "slug": "film"}
        self.jobs, self.rc, self.err = [], 0, None

    def fake(self, projdir, folder, job_file, timeout):
        with open(job_file) as f:
            job = json.load(f)
        self.jobs.append(job)
        if self.err:
            raise self.err
        if self.rc == 0:
            open(os.path.join(folder, os.path.basename(job["out"])), "w").close()
        return self.rc, "boom"

    def make(self, marks):
        return voice.make_bed(self.projdir, self.req, "/videos/in/a.mkv", marks)

    def test_made_once_and_old_bed_dropped(self):
        a = self.make([swear("a", 1, 2)])
        self.assertTrue(a["bed"].startswith("/work/projects/film/voice/"))
        self.assertEqual((a["ranges"], a["note"]), ([[1.0, 2.0]], None))
        self.assertEqual(self.make([swear("a", 1, 2)]), a)
        self.assertEqual(len(self.jobs), 1)
        b = self.make([swear("a", 1, 2.2)])
        self.assertNotEqual(b["bed"], a["bed"])
        folder = os.path.join(self.root, "film", "voice")
        beds = [n for _, _, ns in os.walk(folder) for n in ns if n.startswith("bed-")]
        self.assertEqual(beds, [os.path.basename(b["bed"])])

    def test_no_swears_no_splitter(self):
        self.assertEqual(self.make([other("a", 1, 2)]), {"bed": None, "ranges": [], "note": None})
        self.assertEqual(self.jobs, [])

    def test_failures_fall_back_to_silence_with_a_line(self):
        for rc, err in ((1, None), (0, claude_step.StepTimeout(["slow"])), (0, OSError("no docker"))):
            self.rc, self.err = rc, err
            got = self.make([swear("a", 1, 2)])
            self.assertEqual((got["bed"], got["ranges"]), (None, []))
            self.assertIn("muted with all sound", got["note"])

    def test_missing_model(self):
        os.unlink(os.path.join(self.model, "mel_kj.ckpt"))
        self.assertIn("not installed", self.make([swear("a", 1, 2)])["note"])
        self.assertEqual(self.jobs, [])

    def test_stopping_the_runner_is_not_swallowed(self):
        self.err = SystemExit(143)
        with self.assertRaises(SystemExit):
            self.make([swear("a", 1, 2)])

    def test_container_has_no_network_and_writes_only_the_cache(self):
        argv = voice.run_argv("stems-voice-1", "/w/voice/k", "/w/voice/k/job.json")
        self.assertIn("none", argv)
        mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
        self.assertEqual([m for m in mounts if not m.endswith(":ro")], ["/w/voice/k:/cache"])


class CheckTest(unittest.TestCase):
    def test_music_left_under_a_voice_mute_is_not_a_failure_but_a_word_is(self):
        m = [swear("a", 1, 2), swear("b", 5, 6)]
        got = V.mute_results(m, [], [-20.0, -20.0], voice_ids={"a"})
        self.assertEqual([r["ok"] for r in got], [True, False])
        got = V.mute_results(m[:1], [{"t0": 1.2, "t1": 1.5, "form": "x"}], [-20.0], voice_ids={"a"})
        self.assertFalse(got[0]["ok"])

    def test_in_voice(self):
        self.assertTrue(V.in_voice(swear("a", 1, 2), [[0.5, 2.0]]))
        self.assertFalse(V.in_voice(swear("a", 1, 2), [[1.5, 3]]))
        self.assertFalse(V.in_voice(swear("a", 1, 2), None))

    def test_a_failed_voice_mute_is_made_again_fully_silent(self):
        out = R.apply_fixes([swear("a", 1, 2)], [{"kind": "widen", "id": "a", "film": 1,
                                                  "full": True}], 100)
        self.assertTrue(out[0]["full_mute"])
        self.assertEqual(voice.voice_ranges(out), [])
        out = R.apply_fixes([swear("a", 1, 2)], [{"kind": "widen", "id": "a", "film": 1}], 100)
        self.assertNotIn("full_mute", out[0])


class CommandTest(unittest.TestCase):
    PLAN = {"movie": "m.mkv", "fps": "25", "t0": 0, "af": "AF", "width": 1920, "height": 1080,
            "cuts": [[10, 20]]}

    def test_without_a_bed_nothing_changes(self):
        cmd = rf.plain_cmd(self.PLAN, "o.mp4")
        self.assertNotIn("-filter_complex", cmd)
        self.assertIn("0:a:0?", cmd)
        self.assertTrue(cmd[cmd.index("-af") + 1].startswith("AF,aselect="))

    def test_bed_goes_in_after_the_mutes_and_before_the_cuts(self):
        plan = dict(self.PLAN, bed="b.flac")
        for cmd, bed in ((rf.plain_cmd(plan, "o.mp4"), "[1:a:0]"),
                         (rf.loop_cmds(plan, "o.mp4")[1], "[2:a:0]")):
            g = cmd[cmd.index("-filter_complex") + 1]
            self.assertLess(g.index("AF"), g.index("amix"))
            self.assertLess(g.index("amix"), g.index("aselect"))
            self.assertIn(bed, g)
            self.assertNotIn("-af", cmd)
            self.assertIn("[a]", cmd)


class PiecesTest(unittest.TestCase):
    def test_grid(self):
        self.assertEqual(vs.pieces([[5, 6]], 0.025), [1])
        self.assertEqual(vs.pieces([[7.5, 8.5]], 0.025), [1, 2])
        self.assertEqual(vs.pieces([[0, 1]], 0.025), [0])
        self.assertEqual(vs.pieces([[7.0, 7.95]], 0.025), [1, 2])   # the seam is needed

    def test_bed_mirrors_the_mute(self):
        f = 0.025
        for t, want in ((0.9, 0), (0.975, 0), (0.9875, .5), (1, 1), (2, 1), (2.0125, .5), (2.1, 0)):
            self.assertAlmostEqual(vs.bed_gain(t, [[1, 2]], f), want, places=6)


HAVE_DOCKER = shutil.which("docker") and os.environ.get("VOICE_DOCKER_TEST") == "1"


@unittest.skipUnless(HAVE_DOCKER, "set VOICE_DOCKER_TEST=1 (needs ffmpeg in the stems image)")
class SoundTest(unittest.TestCase):
    """Fake model (nothing is voice): bed + muted sound must give the original back."""

    def test_round_trip(self):
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work)
        for n in ("voice_split.py", "draft.py", "blur_rules.py"):
            shutil.copy(os.path.join(TOOLS, n), work)
        os.makedirs(work + "/jobrun")
        for n in ("__init__.py", "approval.py", "pan.py", "reasons.py"):
            shutil.copy(os.path.join(TOOLS, "jobrun", n), work + "/jobrun")
        ranges = [[1.5, 2.2], [7.0, 8.6], [15.9, 16.1]]
        af = sd.mute_filter(ranges)
        with open(work + "/t.py", "w") as f:
            f.write("""
import json, subprocess, sys
import numpy as np, soundfile as sf
sys.path.insert(0, "/w")
import voice_split as vs, draft
R, AF = json.loads(%r), %r
vs.load_model = lambda: None
vs.voice_of = lambda net, x: x * 0
for delay, box in (("0", "mov"), ("0.3", "mov"), ("0", "mkv")):
    subprocess.run(["ffmpeg","-v","error","-y","-itsoffset",delay,"-f","lavfi","-i",
      "aevalsrc=0.3*sin(2*PI*(200+20*t)*t)|0.2*sin(2*PI*311*t):s=48000:d=20","-f","lavfi","-i",
      "testsrc=d=20:s=64x64:r=25","-c:a","pcm_f32le","-c:v","mpeg4","/w/m."+box], check=True)
    subprocess.run("rm -f /w/piece-*", shell=True)
    vs.run_job({"movie":"/w/m."+box,"ranges":R,"fade":0.025,"cache":"/w","out":"/w/bed.flac"})
    def ff(*a):
        subprocess.run(["ffmpeg","-v","error","-y",*a], check=True)
    ff("-i","/w/m."+box,"-i","/w/bed.flac","-filter_complex",
       draft.bed_graph({"af":AF},0,1),"-map","[a]","-c:a","pcm_f32le","/w/o.wav")
    ff("-i","/w/m."+box,"-map","0:a","-af","aresample=async=1:min_hard_comp=0.01:first_pts=0","-c:a","pcm_f32le","/w/i.wav")
    a, b = (sf.read(p, dtype="float32")[0] for p in ("/w/i.wav", "/w/o.wav"))
    n = min(len(a), len(b)); d = np.abs(a[:n] - b[:n])
    lags = []
    for s, e in R:   # samples the bed is off by, from the middle of each mute
        i, j = int(s * 48000) + 2400, int(e * 48000) - 2400
        x = b[i:j, 0]
        lags.append(min(range(-28, 29), key=lambda q: float(((a[i + q:j + q, 0] - x) ** 2).mean())))
    print("DELAY", delay, "len", len(a), len(b), "max diff", float(d.max()), "at", d.max(1).argmax() / 48000, box, "lags", lags)
    assert abs(len(a) - len(b)) <= 1024 and max(map(abs, lags)) <= 24   # 0.5 ms
    assert d.max() < 0.02 or box == "mkv"   # mkv times are whole milliseconds
print("ROUND TRIP OK")
""" % (json.dumps(ranges), af))
        r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--memory", "4g",
                            "--user", "%d:%d" % (os.getuid(), os.getgid()), "-e", "HOME=/tmp",
                            "-e", "NUMBA_CACHE_DIR=/tmp", "-v", work + ":/w", "-w", "/w",
                            "--entrypoint", "python", voice.IMAGE, "/w/t.py"],
                           capture_output=True, text=True, timeout=300)
        print(r.stdout, r.stderr[-1500:])
        self.assertIn("ROUND TRIP OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
