"""Gallery job (Task 4): frames, Claude blur and re-check, publish.

No docker, ffmpeg or real show folder: the grab, size probe and pixelate calls are stubbed,
claude_step.ask is a fake that writes answers, and SHOW_ROOT is a temp folder."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, TOOLS)
sys.path.insert(0, os.path.join(TOOLS, "marker"))

from jobrun import checklist as cl  # noqa: E402
from jobrun import claude_step as cs  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_gallery as G  # noqa: E402
import projects  # noqa: E402

STEP = {s.id: s for s in cl.GALLERY_STEPS}
SRC = "/videos/in/Film (2001).mkv"
LIVE_SHOW = "/portainer/Files/AppData/Config/hal9000-ops/tmp/show"


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.root = os.path.join(self.work, "projects")
        self.show = os.path.join(self._tmp.name, "show")
        os.makedirs(self.show)
        self.slug = "film-2001"
        os.makedirs(os.path.join(self.root, self.slug))
        self.projdir = os.path.join(self.root, self.slug, "runs", "req1")
        os.makedirs(self.projdir)
        for target, value in ((os.environ, {"JOB_WORK": self.work}),):
            p = mock.patch.dict(target, value)
            p.start()
            self.addCleanup(p.stop)
        self.grabs, self.pixelated, self.looks = [], [], []
        for name, fn in (("SHOW_ROOT", self.show), ("_grab_one", self.fake_grab),
                         ("_frame_size", lambda path: (1280, 720)),
                         ("_pixelate", self.fake_pixelate),
                         ("film_length", lambda movie: 600.0)):
            p = mock.patch.object(G, name, fn)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(cs, "ask", self.fake_ask)
        p.start()
        self.addCleanup(p.stop)
        os.makedirs(os.path.join(self._tmp.name, "yt_in"))
        p = mock.patch.object(runner, "YT_DROP", os.path.join(self._tmp.name, "yt_in"))   # never the real drop
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved)))
        runner._load_impls()
        # default judge: every frame is safe as it is
        self.judge = lambda look, fid, content: {"boxes": [], "safe": True}
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 104.0}])

    # ---- fakes ----

    def fake_grab(self, movie, t, path):
        self.grabs.append((movie, t))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("raw %.2f" % t)
        return True

    def fake_pixelate(self, src, dst, boxes):
        self.pixelated.append((os.path.basename(dst), boxes))
        with open(src) as f:
            text = f.read()
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w") as f:
            f.write(text + " +blur%d" % len(boxes))
        return True

    def fake_ask(self, prompt_name, inputs, out_file, timeout=1800, projdir=None):
        self.assertEqual(prompt_name, "blur_check")
        with open(inputs["batch_file"]) as f:
            items = json.load(f)["items"]
        answers = []
        for it in items:
            with open(it["file"]) as f:
                content = f.read()
            self.looks.append((inputs["look"], it["id"], content))
            answers.append(dict(self.judge(inputs["look"], it["id"], content), id=it["id"]))
        with open(out_file, "w") as f:
            json.dump({"answers": answers}, f)
        return {"answers": answers}

    # ---- helpers ----

    def put_project(self, marks, state="ready", needs=()):
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump({"title": "Film (2001)", "slug": self.slug, "rev": 7, "marks": marks,
                       "source": {"file": SRC},
                       "job": {"state": state, "step": "", "log": [], "needs": list(needs)}}, f)

    def req(self, **kw):
        r = {"kind": "gallery", "slug": self.slug, "scope": "edges", "render_button": False,
             "prev_state": "ready", "root": self.root, "projdir": self.projdir,
             "request_id": "req1"}
        r.update(kw)
        return r

    def run_steps(self, req=None):
        req = req or self.req()
        out = {}
        for step in cl.GALLERY_STEPS:
            data = runner.IMPLS[step.id](self.projdir, req)
            cl.record(self.projdir, step, data)
            out[step.id] = data
        return out

    def job(self):
        return projects.load(self.root, self.slug)["job"]

    def read(self, path):
        with open(path) as f:
            return f.read()


class PromptAndBoxes(Base):
    def test_heading_says_what_kind_of_check(self):
        t, h = G.heading(G.KIND)
        self.assertEqual(t, "EDGE CHECK")
        self.assertIn("Clean", h)
        t, h = G.heading("ask")
        self.assertEqual(t, "NUDITY CHECK")
        self.assertIn("Skip", h)
        self.assertEqual(G.heading("other"), ("", ""))

    def test_blur_prompt_names_only_private_parts(self):
        text = cs.fill("blur_check", {"look": "first", "batch_file": "b.json",
                                      "batch_ids": "[]", "out_file": "o.json"})
        low = text.lower()
        for word in ("breasts", "butts", "penises", "vaginas", "seen from the side",
                     "unsure", "generous", "never box a whole person", "whole frame",
                     "backs", "swimwear", "dark shots", "wide shots", "plainly"):
            self.assertIn(word, low, word)
        self.assertIn("ONLY these four parts", text)
        self.assertIn("unless sheer, wet or see-through: then blur", low)
        # the re-check look: safe only when nothing is recognizable
        self.assertIn('"safe": true only when nothing', low)

    def test_boxes_validated(self):
        ok = {"id": "f.jpg", "boxes": [[0.1, 0.2, 0.3, 0.4], [0, 0, 1, 1]], "safe": False}
        self.assertEqual(G.check_answer(ok), [])
        self.assertEqual(G.check_answer({"id": "f", "boxes": [], "safe": True, "note": "x"}), [])
        bad = [
            {"boxes": [[0.1, 0.2, 0.3]], "safe": False},          # 3 numbers
            {"boxes": [[0.1, 0.2, 1.3, 0.4]], "safe": False},     # over 1
            {"boxes": [[-0.1, 0.2, 0.3, 0.4]], "safe": False},    # under 0
            {"boxes": [[0.3, 0.2, 0.3, 0.4]], "safe": False},     # x0 == x1
            {"boxes": [[0.1, 0.5, 0.3, 0.4]], "safe": False},     # y0 > y1
            {"boxes": [[0.1, 0.2, float("nan"), 0.4]], "safe": False},
            {"boxes": [[True, 0.2, 0.3, 0.4]], "safe": False},
            {"boxes": [["0.1", 0.2, 0.3, 0.4]], "safe": False},
            {"boxes": "none", "safe": True},
            {"boxes": [], "safe": "yes"},
            {"boxes": []},
            {"boxes": [], "safe": True, "note": 5},
            {"boxes": [[0.1, 0.2, 10 ** 400, 0.4]], "safe": False},   # overflows float()
        ]
        for a in bad:
            self.assertTrue(G.check_answer(dict(a, id="f")), a)
        # through the batch: a bad box or a missing / doubled id is Invalid (runner retries)
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}])
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        cl.record(self.projdir, STEP["gallery_frames"], frames)
        for judge in (lambda look, fid, c: {"boxes": [[0.5, 0.5, 0.4, 0.6]], "safe": False},
                      lambda look, fid, c: {"boxes": [[0.1, 0.1, 0.2, 2]], "safe": False}):
            self.judge = judge
            with self.assertRaises(cl.Invalid):
                runner.IMPLS["gallery_blur"](self.projdir, self.req())
        real = self.fake_ask

        def drop_one(prompt_name, inputs, out_file, timeout=1800, projdir=None):
            real(prompt_name, inputs, out_file, timeout, projdir)
            with open(out_file) as f:
                d = json.load(f)
            d["answers"] = d["answers"][1:] + d["answers"][:1] * 2
            with open(out_file, "w") as f:
                json.dump(d, f)
        self.judge = lambda look, fid, c: {"boxes": [], "safe": True}
        with mock.patch.object(cs, "ask", drop_one):
            with self.assertRaises(cl.Invalid):
                runner.IMPLS["gallery_blur"](self.projdir, self.req())

    def test_pad_box_generous_and_clamped(self):
        # 15% of the box size on every side, in pixels, even, inside the frame
        x, y, w, h = G.pad_box([0.4, 0.4, 0.6, 0.6], 1000, 500)
        self.assertEqual((x, y, w, h), (370, 184, 260, 132))
        x, y, w, h = G.pad_box([0.0, 0.9, 0.1, 1.0], 1280, 720)
        self.assertEqual((x, y), (0, 636))
        self.assertLessEqual(x + w, 1280)
        self.assertLessEqual(y + h, 720)
        self.assertTrue(all(v % 2 == 0 for v in (x, y, w, h)))

    def test_pixelate_filter_is_strong(self):
        f = G.pixelate_filter([(100, 50, 300, 200), (0, 0, 64, 64)])
        self.assertIn("crop=300:200:100:50", f)
        self.assertIn("flags=neighbor", f)
        self.assertIn("overlay=100:50", f)
        self.assertEqual(f.count("crop="), 2)
        # at most 6 blocks across the box's longer side
        self.assertIn("scale=6:4", f)


class Blur(Base):
    def setUp(self):
        super().setUp()
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}])

    def test_unsafe_after_every_look_gets_whole_frame_blur(self):
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        cl.record(self.projdir, STEP["gallery_frames"], frames)
        ids = [f["id"] for f in frames["frames"]]
        stubborn, fixed = ids[0], ids[1]

        def judge(look, fid, content):
            if fid == stubborn:   # never safe, even blurred twice
                return {"boxes": [[0.4, 0.4, 0.5, 0.5]], "safe": False, "note": "bare butt"}
            if fid == fixed:      # one blur round fixes it
                if "+blur" in content:
                    return {"boxes": [], "safe": True}
                return {"boxes": [[0.2, 0.2, 0.3, 0.3]], "safe": False}
            return {"boxes": [], "safe": True}
        self.judge = judge
        data = runner.IMPLS["gallery_blur"](self.projdir, self.req())
        cl.record(self.projdir, STEP["gallery_blur"], data)
        by = {f["id"]: f for f in data["frames"]}
        # Ed: never a grey "could not blur safely" box: the whole frame is blurred instead
        self.assertIn("blurall", by[stubborn]["file"])
        self.assertEqual(self.read(by[stubborn]["file"]), "raw %.2f +blur1" % by[stubborn]["t"])
        self.assertEqual([p[1] for p in self.pixelated if p[0] == stubborn][-1],
                         [(0, 0, 1280, 720)])
        self.assertTrue(by[fixed]["file"])
        self.assertIn("+blur", self.read(by[fixed]["file"]))
        self.assertEqual(by[ids[2]]["file"], frames["frames"][2]["file"])   # untouched raw
        self.assertEqual(G.BLUR_ROUNDS, 2)
        # stubborn: first look + one re-check per blur round, then the one-big-blur look;
        # blurred BLUR_ROUNDS times plus the big blur, still unsafe: whole frame blurred
        self.assertEqual([l[0] for l in self.looks if l[1] == stubborn],
                         ["first", "recheck", "recheck", "recheck"])
        self.assertEqual(sum(1 for p in self.pixelated if p[0] == stubborn), 4)
        # every blurred frame gets a second look
        self.assertEqual([l[0] for l in self.looks if l[1] == fixed], ["first", "recheck"])
        self.assertEqual(data["hidden"], 0)
        # the boxes were padded pixels (15% each side), not Claude's raw fractions
        box = [p[1] for p in self.pixelated if p[0] == fixed][0][0]
        self.assertEqual(box, G.pad_box([0.2, 0.2, 0.3, 0.3], 1280, 720))

    def test_still_unsure_after_last_look_gets_one_big_blur(self):
        # Ed: when still unsure after the last look, join every box into one big blurred
        # area with extra room, made from the raw frame; hidden only if even that isn't safe
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        cl.record(self.projdir, STEP["gallery_frames"], frames)
        sid = frames["frames"][0]["id"]
        boxes = [[0.28, 0.76, 0.62, 1.0], [0.14, 0.66, 0.25, 1.0], [0.43, 0.58, 0.56, 0.76]]

        def judge(look, fid, content):
            if fid != sid:
                return {"boxes": [], "safe": True}
            n = sum(1 for l in self.looks if l[1] == sid)
            if n <= 3:
                return {"boxes": [boxes[n - 1]], "safe": False, "note": "maybe breast"}
            return {"boxes": [], "safe": True}       # the big blur is safe
        self.judge = judge
        data = runner.IMPLS["gallery_blur"](self.projdir, self.req())
        f = {x["id"]: x for x in data["frames"]}[sid]
        self.assertTrue(f["file"])
        self.assertIn("blurbig", f["file"])
        self.assertEqual(self.read(f["file"]), "raw %.2f +blur1" % f["t"])   # from the raw
        big = [p[1] for p in self.pixelated if p[0] == sid][-1]
        self.assertEqual(len(big), 1)
        x, y, w, h = big[0]
        W, H = 1280, 720
        for b in boxes:                      # covers every box with room to spare
            px, py, pw, ph = G.pad_box(b, W, H)
            self.assertLessEqual(x, px - int(G.BIG_PAD * W) + 2)
            self.assertLessEqual(y, max(0, py - int(G.BIG_PAD * H)) + 2)
            self.assertGreaterEqual(x + w, min(W, px + pw + int(G.BIG_PAD * W)) - 2)
            self.assertGreaterEqual(y + h, min(H, py + ph) - 2)
        self.assertEqual(data["hidden"], 0)

    def test_unsafe_without_boxes_gets_whole_frame_blur(self):
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        cl.record(self.projdir, STEP["gallery_frames"], frames)
        self.judge = lambda look, fid, c: {"boxes": [], "safe": False}
        data = runner.IMPLS["gallery_blur"](self.projdir, self.req())
        self.assertTrue(all("blurall" in f["file"] for f in data["frames"]))
        self.assertTrue(all(p[1] == [(0, 0, 1280, 720)] for p in self.pixelated))
        self.assertEqual(len(self.pixelated), len(data["frames"]))
        self.assertEqual(data["hidden"], 0)

    def test_safe_with_boxes_still_blurred(self):
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        cl.record(self.projdir, STEP["gallery_frames"], frames)
        self.judge = lambda look, fid, c: ({"boxes": [[0.1, 0.1, 0.2, 0.2]], "safe": True}
                                           if "+blur" not in c else {"boxes": [], "safe": True})
        data = runner.IMPLS["gallery_blur"](self.projdir, self.req())
        self.assertTrue(all("+blur" in self.read(f["file"]) for f in data["frames"]))
        self.assertEqual(len(self.pixelated), len(data["frames"]))


class Publish(Base):
    def test_publish_writes_gallery_json_and_needs_url(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 104.0}],
                         state="running", needs=["Older line"])
        out = self.run_steps(self.req(prev_state="ready"))
        pub = out["gallery_publish"]
        gid = pub["id"]
        self.assertRegex(gid, r"^film-2001-review-\d{8}T\d{6}Z$")
        url = "%s/%s/index.html" % (G.URL_BASE, gid)
        self.assertEqual(pub["url"], url)
        d = os.path.join(self.show, gid)
        self.assertEqual(pub["dir"], d)
        with open(os.path.join(d, "gallery.json")) as f:
            g = json.load(f)
        self.assertEqual((g["id"], g["kind"], g["slug"], g["rev"]), (gid, "review", self.slug, 7))
        self.assertIs(g["render_button"], False)
        self.assertTrue(g["made_at"])
        # -3..+3 s around 100 and 104, 0.5 s apart; the windows overlap at 101..103
        ts = [f["t"] for f in g["frames"]]
        self.assertEqual(ts[0], 97.0)
        self.assertEqual(ts[-1], 107.0)
        self.assertEqual(len(ts), len(set(ts)))
        for f in g["frames"]:
            self.assertEqual(set(f) >= {"mark_id", "side", "edge", "t", "file"}, True)
            self.assertTrue(os.path.isfile(os.path.join(d, f["file"])))
        self.assertEqual(pub["shown"], len(g["frames"]))
        self.assertEqual(pub["hidden"], 0)
        with open(os.path.join(d, "index.html")) as f:
            html = f.read()
        self.assertNotIn("send(true)", html)   # no Render button on a review gallery
        self.assertIn(">Not clean<", html)     # Ed: edge galleries ask Clean / Not clean
        self.assertIn("<div id=tt>EDGE CHECK</div>", html)   # Ed: say on top what kind of check
        self.assertIn("starts and stops", html)
        self.assertIn("1:37.0", html)          # frame labels
        job = self.job()
        self.assertEqual(job["gallery"], {"id": gid, "url": url, "kind": "review",
                                          "made_at": g["made_at"], "applied": False})
        self.assertIn("Gallery ready: " + url, job["needs"])
        self.assertIn("Older line", job["needs"])
        self.assertEqual(job["state"], "ready")   # R3: back to the state before the job
        # the grabs were film times from the source file, with the yellow timestamp
        self.assertTrue(all(m == SRC for m, _ in self.grabs))

    def test_publish_render_button_and_prev_state(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 104.0},
                          {"id": "c2", "mode": "C", "start": 300.0, "end": 310.0}],
                         state="running")
        out = self.run_steps(self.req(scope="mark", mark="c2", render_button=True,
                                      prev_state="needs you"))
        d = out["gallery_publish"]["dir"]
        with open(os.path.join(d, "index.html")) as f:
            self.assertIn("send(true)", f.read())
        with open(os.path.join(d, "gallery.json")) as f:
            g = json.load(f)
        self.assertEqual({f["mark_id"] for f in g["frames"]}, {"c2"})
        self.assertEqual(self.job()["state"], "needs you")

    def test_all_unsafe_all_shown_whole_frame_blurred(self):
        self.judge = lambda look, fid, c: {"boxes": [[0.1, 0.1, 0.9, 0.9]], "safe": False}
        out = self.run_steps()
        pub = out["gallery_publish"]
        self.assertEqual(pub["hidden"], 0)
        self.assertGreater(pub["shown"], 0)
        d = pub["dir"]
        with open(os.path.join(d, "gallery.json")) as f:
            g = json.load(f)
        self.assertTrue(g["frames"] and all(f["file"] and f["raw"] for f in g["frames"]))
        with open(os.path.join(d, "index.html")) as f:
            html = f.read()
        self.assertNotIn('"file": null', html)
        self.assertIn("Clean", html)
        self.assertIn("Gallery ready: " + pub["url"], self.job()["needs"])

    def test_no_cuts_no_gallery(self):
        self.put_project([], state="running")
        out = self.run_steps(self.req(prev_state="rendered"))
        self.assertIsNone(out["gallery_publish"]["id"])
        self.assertEqual(os.listdir(self.show), [])
        job = self.job()
        self.assertNotIn("gallery", job)
        self.assertEqual(job["state"], "rendered")
        self.assertTrue(any(n.startswith("Gallery not made") for n in job["needs"]))

    def test_busy_prev_state_becomes_ready(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}],
                         state="running")
        self.run_steps(self.req(prev_state="running"))
        self.assertEqual(self.job()["state"], "ready")

    def test_show_root_default_is_live_folder_and_tests_use_temp(self):
        self.assertEqual(G.SHOW_ROOT, self.show)
        self.assertNotEqual(self.show, LIVE_SHOW)

    def test_runner_runs_gallery_job_and_keeps_needs(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}],
                         state="ready", needs=["Kept line"])
        path = projects.queue_request(self.root, "gallery", self.slug,
                                      {"scope": "edges", "render_button": False,
                                       "prev_state": "ready"})
        self.assertEqual(runner.run_once(self.root, busy=lambda: None, ram_ok=lambda: True,
                                         sleep=lambda s: None), "done")
        self.assertFalse(os.path.exists(path))
        job = self.job()
        self.assertEqual(job["state"], "ready")
        self.assertIn("Kept line", job["needs"])
        self.assertTrue(any(n.startswith("Gallery ready: ") for n in job["needs"]))

class Fixes(Base):
    def test_failed_grab_has_own_hidden_reason(self):
        real = self.fake_grab
        self.fake_grab_calls = 0

        def grab(movie, t, path):
            self.fake_grab_calls += 1
            return False if self.fake_grab_calls == 1 else real(movie, t, path)
        with mock.patch.object(G, "_grab_one", grab):
            out = self.run_steps()
        with open(os.path.join(out["gallery_publish"]["dir"], "gallery.json")) as f:
            g = json.load(f)
        self.assertIsNone(g["frames"][0]["file"])
        self.assertEqual(g["frames"][0]["hidden"], "hidden: frame could not be read")
        self.assertTrue(all(f.get("hidden") is None for f in g["frames"][1:]))

    def test_publish_keeps_raw_copy_of_blurred_and_hidden_frames(self):
        # frame 0 blurred, frame 1 whole-frame blurred, the rest clean: only 0 and 1 get a raw copy
        def judge(look, fid, c):
            if "+blur" in c:
                return {"boxes": [], "safe": True}
            if fid == self.ids[0]:
                return {"boxes": [[0.1, 0.1, 0.2, 0.2]], "safe": False}
            if fid == self.ids[1]:
                return {"boxes": [], "safe": False}
            return {"boxes": [], "safe": True}
        self.judge = judge
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 104.0}])
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        self.ids = [f["id"] for f in frames["frames"]]
        cl.record(self.projdir, STEP["gallery_frames"], frames)
        cl.record(self.projdir, STEP["gallery_blur"],
                  runner.IMPLS["gallery_blur"](self.projdir, self.req()))
        pub = runner.IMPLS["gallery_publish"](self.projdir, self.req())
        with open(os.path.join(pub["dir"], "gallery.json")) as f:
            g = json.load(f)
        fr = g["frames"]
        self.assertEqual(fr[0]["raw"], "raw-" + self.ids[0])
        self.assertNotEqual(fr[0]["file"], fr[0]["raw"])
        self.assertNotIn("+blur", self.read(os.path.join(pub["dir"], fr[0]["raw"])))
        self.assertTrue(fr[1]["file"])
        self.assertEqual(fr[1]["raw"], "raw-" + self.ids[1])
        self.assertTrue(os.path.isfile(os.path.join(pub["dir"], fr[1]["raw"])))
        self.assertTrue(all(f["raw"] is None for f in fr[2:]))
        with open(os.path.join(pub["dir"], "index.html")) as f:
            self.assertIn("raw-" + self.ids[0], f.read())

    def test_frames_ed_answered_are_not_asked_again(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 104.0}])
        path = os.path.join(self.root, self.slug, "project.json")
        with open(path) as f:
            proj = json.load(f)
        proj["ed_verdicts"] = [{"t": 97.1, "choice": "keep"}, {"t": 98.0, "choice": "keep"},
                               {"t": 104.5, "choice": "skip"}]
        with open(path, "w") as f:
            json.dump(proj, f)
        frames = runner.IMPLS["gallery_frames"](self.projdir, self.req())
        ts = [f["t"] for f in frames["frames"]]
        for t in (97.0, 98.0, 104.5):
            self.assertNotIn(t, ts)
        self.assertIn(99.0, ts)

    def test_publish_keeps_thinned_flag(self):
        # 40 cuts: more than MAX_GALLERY_FRAMES edge frames, so cap thins them; the apply
        # reads gallery.json, so the flag must be there for the cells to close the gaps
        # (the safety limit lowered to 400 here, to keep the test small)
        from jobrun import gallery
        self.put_project([{"id": "c%d" % i, "mode": "C", "start": 10.0 + 14 * i,
                           "end": 18.0 + 14 * i} for i in range(40)])
        with mock.patch.object(gallery, "MAX_GALLERY_FRAMES", 400):
            out = self.run_steps()
        with open(os.path.join(out["gallery_publish"]["dir"], "gallery.json")) as f:
            g = json.load(f)
        self.assertLessEqual(len(g["frames"]), 400)
        self.assertTrue(all(f.get("thinned") is True for f in g["frames"]))
        self.assertEqual(self.job()["needs"].count(gallery.TOO_MANY), 1)

    def test_publish_scenes_and_every_frame(self):
        # two cuts 5 s apart (one scene), one 60 s later (a second scene); no thinning
        from jobrun import gallery
        self.put_project([{"id": "a", "mode": "C", "start": 100.0, "end": 104.0},
                          {"id": "b", "mode": "C", "start": 109.0, "end": 110.0},
                          {"id": "c", "mode": "C", "start": 170.0, "end": 172.0}])
        out = self.run_steps()
        with open(os.path.join(out["gallery_publish"]["dir"], "gallery.json")) as f:
            g = json.load(f)
        self.assertEqual(g["scenes"], 2)
        self.assertEqual({f["mark_id"]: f["scene"] for f in g["frames"]},
                         {"a": 1, "b": 1, "c": 2})
        self.assertFalse(any("thinned" in f for f in g["frames"]))
        self.assertNotIn(gallery.TOO_MANY, self.job()["needs"])

    def test_movie_falls_back_to_request_movie(self):
        # as steps_lucky._movie: source.file, else /videos/in/<req movie>
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}])
        path = os.path.join(self.root, self.slug, "project.json")
        with open(path) as f:
            proj = json.load(f)
        del proj["source"]
        with open(path, "w") as f:
            json.dump(proj, f)
        out = self.run_steps(self.req(movie="Film (2001).mkv"))
        self.assertTrue(out["gallery_publish"]["id"])
        self.assertEqual({m for m, _ in self.grabs}, {"/videos/in/movies/Film (2001).mkv"})
        self.assertEqual(G._movie({"movie": "x.mkv"}, {"source": {"file": SRC}}), SRC)
        with self.assertRaises(cl.Stop):
            G._movie({}, {})

    def test_new_gallery_replaces_old_gallery_ready_line(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}],
                         needs=["Gallery ready: https://old/x/index.html", "Other"])
        out = self.run_steps()
        needs = self.job()["needs"]
        self.assertEqual([n for n in needs if n.startswith("Gallery ready: ")],
                         ["Gallery ready: " + out["gallery_publish"]["url"]])
        self.assertIn("Other", needs)

    def test_two_builds_in_one_run_folder_both_rechecked(self):
        self.judge = lambda look, fid, c: ({"boxes": [[0.1, 0.1, 0.2, 0.2]], "safe": False}
                                           if "+blur" not in c else {"boxes": [], "safe": True})
        frames = [{"t": 10.0, "group": "g", "mark_id": "a", "side": "spot", "edge": 10.0},
                  {"t": 10.5, "group": "g", "mark_id": "a", "side": "spot", "edge": 10.0}]
        req = self.req()
        r1 = G.build_gallery(self.projdir, req, frames, "Q", False)
        r2 = G.build_gallery(self.projdir, req, frames, "Q", False)   # same frames, same second
        r3 = G.build_gallery(self.projdir, req, frames[:1], "Q", False)
        self.assertEqual(len({r1["id"], r2["id"], r3["id"]}), 3)
        for r in (r1, r2, r3):
            self.assertRegex(r["id"], r"^film-2001-review-\d{8}T\d{6}Z$")
            self.assertTrue(os.path.isdir(os.path.join(self.projdir, "scratch", "gallery", r["id"],
                                                       "blur1")))
        self.assertEqual(sum(1 for l in self.looks if l[0] == "recheck"), 5)
        self.assertEqual(sum(1 for l in self.looks if l[0] == "first"), 5)
        self.assertEqual((r1["shown"], r2["shown"], r3["shown"]), (2, 2, 1))


class RunnerGallery(Base):
    """R3: a gallery job leaves job.step, job.request and the state as they were."""

    def opts(self):
        return {"busy": lambda: None, "ram_ok": lambda: True, "sleep": lambda s: None}

    def failed_render(self):
        qd = os.path.join(self.root, "queue")
        os.makedirs(os.path.join(qd, "failed"))
        name = "20260101T000000-%s-render.json" % self.slug
        with open(os.path.join(qd, "failed", name), "w") as f:
            json.dump({"kind": "render", "slug": self.slug}, f)
        projects.job_update(self.root, self.slug, state="needs you", step="render_report",
                            request=name, needs=["Render check failed"])
        return name

    def test_gallery_keeps_step_and_request(self):
        name = self.failed_render()
        projects.queue_gallery(self.root, self.slug)
        self.assertEqual(runner.run_once(self.root, **self.opts()), "done")
        job = self.job()
        self.assertEqual((job["state"], job["step"], job["request"]),
                         ("needs you", "render_report", name))
        p = projects.load(self.root, self.slug)
        self.assertTrue(projects.can_approve(self.root, self.slug, p["job"]))
        self.assertEqual(projects.retry_request(self.root, self.slug), name)

    def test_failed_gallery_appends_needs_and_restores(self):
        name = self.failed_render()
        projects.queue_gallery(self.root, self.slug)
        with mock.patch.object(G, "film_length", lambda movie: None):
            self.assertEqual(runner.run_once(self.root, **self.opts()), "needs you")
        job = self.job()
        self.assertEqual((job["state"], job["step"], job["request"]),
                         ("needs you", "render_report", name))
        self.assertEqual(job["needs"][0], "Render check failed")
        self.assertEqual(len(job["needs"]), 2)
        self.assertTrue(job["needs"][1].startswith("Gallery not made: "), job["needs"])
        self.assertIn("length", job["needs"][1])
        self.assertTrue(projects.can_approve(self.root, self.slug, job))

    def test_failed_gallery_from_ready_goes_back_to_ready(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}],
                         state="ready", needs=["Kept"])
        projects.queue_gallery(self.root, self.slug)
        with mock.patch.object(G, "film_length", lambda movie: None):
            runner.run_once(self.root, **self.opts())
        job = self.job()
        self.assertEqual(job["state"], "ready")
        self.assertEqual(job["needs"][0], "Kept")
        self.assertTrue(job["needs"][1].startswith("Gallery not made: "))

    def test_gallery_runner_error_appends_and_restores(self):
        self.put_project([{"id": "c1", "mode": "C", "start": 100.0, "end": 101.0}],
                         state="rendered", needs=["Kept"])
        projects.queue_gallery(self.root, self.slug)
        with mock.patch.object(runner, "run_job", mock.Mock(side_effect=RuntimeError("boom"))):
            self.assertEqual(runner.run_once(self.root, **self.opts()), "failed")
        job = self.job()
        self.assertEqual(job["state"], "rendered")
        self.assertEqual(job["needs"], ["Kept", "Gallery not made: runner error: RuntimeError: boom"])


class Grab(unittest.TestCase):
    def test_grab_command_has_timestamp_and_nice(self):
        seen = []

        class R:
            returncode = 0

        def run(cmd, **kw):
            seen.append(cmd)
            open(path, "w").close()
            return R()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.jpg")
            with mock.patch.object(G.subprocess, "run", run):
                self.assertTrue(G._grab_one(SRC, 487.7, path))
        cmd = seen[0]
        self.assertEqual(cmd[:6], ["docker", "exec", "video-editor", "nice", "-n", "19"])
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("scale=1280:-2", vf)
        self.assertIn("fontsize=64", vf)
        self.assertIn("fontcolor=yellow", vf)
        self.assertIn("box=1", vf)
        self.assertIn("8\\:07.7", vf)
        self.assertIn(SRC, cmd)


if __name__ == "__main__":
    unittest.main()
