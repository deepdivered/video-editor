import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))      # tools/
import edit_routes
from youtube import edit, ytjobs

CACHE = {"Cache-Control": "private, max-age=86400"}


def put(path, data, mode="wb"):
    with open(path, mode) as f:
        f.write(data)


class Routes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "projects")
        self.drop = os.path.join(self.tmp.name, "drop")
        self.work = os.path.join(self.tmp.name, "work")
        os.makedirs(self.drop)
        os.makedirs(self.work)
        env = {"YTAPP_YT_IN": self.drop, "YTAPP_WORK": self.work}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.slug = edit.new_project(self.root, "My Talk", "talk.mp4", {})
        ed = edit.load(self.root, self.slug)
        ed["words"] = [{"w": "w%d" % i, "t0": float(i), "t1": i + 0.9, "p": 0.99} for i in range(6)]
        ed["lines"] = [{"n": 1, "start": 0.0, "end": 5.9, "w0": 0, "w1": 5}]
        ed["src"] = {"duration": 10.0}
        with open(os.path.join(self.root, self.slug, "edit.json"), "w") as f:
            json.dump(ed, f)
        self.GET, self.POST = edit_routes.make(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def q(self, slug=None):
        return {"slug": [self.slug if slug is None else slug]}

    def add_cut(self, rev, a=1, b=2):
        return self.POST["/api/edit/ops"]({"slug": self.slug, "rev": rev,
                                           "ops": [{"op": "add", "kind": "cut", "start_word": a, "end_word": b}]})

    def test_state_ok_and_unknown_slug_404(self):
        code, s = self.GET["/api/edit/state"](self.q())
        self.assertEqual(code, 200)
        self.assertEqual(s["rev"], 1)
        self.assertEqual(s["video"], "/api/edit/video?slug=" + self.slug)
        self.assertEqual(len(s["words"]), 6)
        for bad in ("nope", "Bad Slug", ""):
            self.assertEqual(self.GET["/api/edit/state"](self.q(bad)), (404, {"error": "no such video"}))
        self.assertEqual(self.GET["/api/edit/state"]({})[0], 404)

    def test_non_youtube_project_is_404(self):
        d = os.path.join(self.root, "movie")
        os.makedirs(d)
        put(os.path.join(d, "project.json"), json.dumps({"kind": "movie"}), "w")
        self.assertEqual(self.GET["/api/edit/state"](self.q("movie"))[0], 404)

    def test_ops_saves_and_bumps_rev(self):
        code, out = self.add_cut(1)
        self.assertEqual(code, 200)
        self.assertEqual(out["rev"], 2)
        self.assertEqual(len(out["results"]), 1)
        ed = edit.load(self.root, self.slug)
        self.assertEqual((ed["rev"], len(ed["items"])), (2, 1))
        self.assertEqual(ed["items"][0]["by"], "ed")

    def test_cover_set_serve_undo_and_missing(self):
        lib = os.path.join(self.tmp.name, "videos", "library", "photos")
        os.makedirs(lib)
        os.makedirs(os.path.join(self.work, "cache", "thumbs"))
        pic = os.path.join(lib, "a.png")
        put(pic, b"png")
        put(os.path.join(self.drop, "talk.mp4"), b"v")
        env = {"YTAPP_VIDEOS": os.path.join(self.tmp.name, "videos"), "YTAPP_LIBRARY": os.path.join(self.tmp.name, "videos", "library")}
        ops = lambda rev, c: self.POST["/api/edit/ops"]({"slug": self.slug, "rev": rev, "ops": [{"op": "cover_set", "cover": c}]})
        f = {"file": "/videos/library/photos/a.png"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(self.GET["/api/edit/cover"](self.q())[0], 404)
            self.assertEqual(ops(1, f)[1]["results"], [{"prev": None}])
            self.assertEqual(self.GET["/api/edit/cover"](self.q())[1][1:3], (pic, "image/png"))
            self.assertEqual(self.GET["/api/edit/state"](self.q())[1]["cover"]["file"], f["file"])
            got = mock.Mock(returncode=0, stdout=b"jpg")
            with mock.patch.object(edit_routes.mediafs, "docker_run", return_value=got) as run:
                self.assertEqual(ops(2, {"t": 2.5})[1]["results"], [{"prev": f}])
                for _ in range(2):
                    code, r = self.GET["/api/edit/cover"](self.q())
                    self.assertEqual((code, r[2]), (200, "image/jpeg"))
                self.assertEqual(run.call_count, 1)
                self.assertIn("/videos/in/youtube/talk.mp4", run.call_args[0][0])
            for bad in ({"t": 99}, {"file": "/videos/library/photos/no.png"}, {"file": "/etc/passwd"}, {}):
                self.assertEqual(ops(3, bad)[0], 400)
            self.assertEqual(ops(3, f)[0], 200)
            os.unlink(pic)
            self.assertTrue(self.GET["/api/edit/state"](self.q())[1]["cover"]["missing"])
            code, r = self.POST["/api/edit/render"]({"slug": self.slug})
            self.assertEqual(code, 409)
            self.assertIn("choose another cover image", r["error"])
            self.assertEqual(ops(4, None)[0], 200)
            self.assertIsNone(self.GET["/api/edit/state"](self.q())[1]["cover"])

    def test_bad_ops_are_400_and_change_nothing(self):
        code, out = self.POST["/api/edit/ops"]({"slug": self.slug, "rev": 1, "ops": [{"op": "delete", "id": "zzz"}]})
        self.assertEqual(code, 400)
        self.assertIn("error", out)
        self.assertEqual(edit.load(self.root, self.slug)["rev"], 1)
        for body in ({"slug": self.slug, "rev": "1", "ops": []}, {"slug": self.slug, "rev": 1, "ops": "x"}):
            self.assertEqual(self.POST["/api/edit/ops"](body)[0], 400)

    def test_stale_rev_409_returns_stored_rev(self):
        self.assertEqual(self.add_cut(1)[0], 200)
        code, out = self.add_cut(1, 3, 4)
        self.assertEqual((code, out), (409, {"error": "changed meanwhile", "rev": 2}))
        self.assertEqual(len(edit.load(self.root, self.slug)["items"]), 1)

    def test_ops_refused_while_busy(self):
        with mock.patch.object(ytjobs, "_busy", side_effect=ytjobs.JobRefused(409, "queued")):
            code, out = self.add_cut(1)
        self.assertEqual(code, 409)
        self.assertEqual(out["error"], "a job is running for this video; wait for it to finish")
        self.assertEqual(edit.load(self.root, self.slug)["rev"], 1)

    def test_ops_unknown_slug_404(self):
        self.assertEqual(self.POST["/api/edit/ops"]({"slug": "nope", "rev": 1, "ops": []})[0], 404)

    def test_video_falls_back_to_the_drop_file(self):
        f = os.path.join(self.drop, "talk.mp4")
        put(f, b"x")
        self.assertEqual(self.GET["/api/edit/video"](self.q()), (200, ("file", f, "video/mp4")))

    def test_video_prefers_joined_when_present(self):
        put(os.path.join(self.drop, "talk.mp4"), b"x")
        os.makedirs(os.path.join(self.work, "projects", self.slug))
        j = os.path.join(self.work, "projects", self.slug, "joined.mp4")
        put(j, b"j")
        p = os.path.join(self.root, self.slug, "edit.json")
        ed = edit.load(self.root, self.slug)
        ed["joined"] = "/work/projects/%s/joined.mp4" % self.slug
        put(p, json.dumps(ed), "w")
        self.assertEqual(self.GET["/api/edit/video"](self.q()), (200, ("file", j, "video/mp4")))

    def test_video_joined_set_but_missing_is_404(self):
        put(os.path.join(self.drop, "talk.mp4"), b"x")
        p = os.path.join(self.root, self.slug, "edit.json")
        ed = edit.load(self.root, self.slug)
        ed["joined"] = "/work/projects/%s/joined.mp4" % self.slug
        put(p, json.dumps(ed), "w")
        self.assertEqual(self.GET["/api/edit/video"](self.q()), (404, {"error": "joined video missing"}))

    def test_state_busy_follows_ops_busy_check(self):
        self.assertFalse(self.GET["/api/edit/state"](self.q())[1]["busy"])
        with mock.patch.object(ytjobs, "_busy", side_effect=ytjobs.JobRefused(409, "queued")):
            self.assertTrue(self.GET["/api/edit/state"](self.q())[1]["busy"])

    def test_video_missing_is_404_and_bad_names_are_refused(self):
        self.assertEqual(self.GET["/api/edit/video"](self.q())[0], 404)
        p = os.path.join(self.root, self.slug, "edit.json")
        ed = edit.load(self.root, self.slug)
        ed["source"] = "../../etc/passwd"
        ed["joined"] = "/work/../etc/passwd"
        put(p, json.dumps(ed), "w")
        self.assertEqual(self.GET["/api/edit/video"](self.q())[0], 404)

    def test_render_refusal_passes_code_through(self):
        code, out = self.POST["/api/edit/render"]({"slug": self.slug})
        self.assertEqual(code, 409)
        self.assertIn("preview", out["error"])
        with mock.patch.object(ytjobs, "queue_preview", side_effect=ytjobs.JobRefused(409, "nope")):
            self.assertEqual(self.POST["/api/edit/preview"]({"slug": self.slug}), (409, {"error": "nope"}))

    def test_preview_and_render_queue_when_allowed(self):
        with mock.patch.object(ytjobs, "queue_preview", return_value="r1.json") as qp, \
                mock.patch.object(ytjobs, "queue_render", return_value="r2.json") as qr:
            self.assertEqual(self.POST["/api/edit/preview"]({"slug": self.slug}), (200, {"ok": True, "request": "r1.json"}))
            self.assertEqual(self.POST["/api/edit/render"]({"slug": self.slug}), (200, {"ok": True, "request": "r2.json"}))
        qp.assert_called_once_with(self.root, self.slug)
        qr.assert_called_once_with(self.root, self.slug)
        self.assertEqual(self.POST["/api/edit/preview"]({"slug": "nope"})[0], 404)

    def media_setup(self, file):
        lib = os.path.join(self.tmp.name, "lib")
        os.makedirs(os.path.join(lib, "photos"), exist_ok=True)
        put(os.path.join(lib, "photos", "pic.png"), b"PNGDATA")
        p = mock.patch.dict(os.environ, {"YTAPP_LIBRARY": lib})
        p.start()
        self.addCleanup(p.stop)
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"file": file},
                        "status": "ok", "question": "", "by": "claude", "source": "claude"}]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        return lib

    def test_media_serves_item_file(self):
        lib = self.media_setup("/videos/library/photos/pic.png")
        code, out = self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})
        self.assertEqual((code, out), (200, ("file", os.path.join(lib, "photos", "pic.png"), "image/png", CACHE)))

    def test_media_404_for_path_outside_library(self):
        self.media_setup("/videos/library/../in/x.png")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)
        self.media_setup("/videos/library/photos/missing.png")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)

    def test_media_404_unknown_item(self):
        self.media_setup("/videos/library/photos/pic.png")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["nope"]})[0], 404)
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug]})[0], 404)
        self.assertEqual(self.GET["/api/edit/media"]({"slug": ["nope"], "item": ["i1"]})[0], 404)

    def test_media_serves_relative_file(self):
        lib = self.media_setup("broll/x.png")
        os.makedirs(os.path.join(lib, "broll"))
        put(os.path.join(lib, "broll", "x.png"), b"x")
        code, out = self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})
        self.assertEqual((code, out[1]), (200, os.path.join(lib, "broll", "x.png")))

    def test_media_404_for_symlink_leaving_the_library(self):
        lib = self.media_setup("/videos/library/photos/pic.png")
        outside = os.path.join(self.tmp.name, "secret.png")
        put(outside, b"s")
        os.unlink(os.path.join(lib, "photos", "pic.png"))
        os.symlink(outside, os.path.join(lib, "photos", "pic.png"))
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)

    def videos_setup(self, file, rel="in/pics/pic.png"):
        v = os.path.join(self.tmp.name, "videos")
        os.makedirs(os.path.join(v, os.path.dirname(rel)), exist_ok=True)
        put(os.path.join(v, rel), b"PNGDATA")
        p = mock.patch.dict(os.environ, {"YTAPP_VIDEOS": v, "YTAPP_LIBRARY": os.path.join(v, "library")})
        p.start()
        self.addCleanup(p.stop)
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"file": file},
                        "status": "ok", "question": "", "by": "ed", "source": "ed"}]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        return v

    def test_media_serves_a_file_under_videos_outside_library(self):
        v = self.videos_setup("/videos/in/pics/pic.png")
        code, out = self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})
        self.assertEqual((code, out), (200, ("file", os.path.join(v, "in", "pics", "pic.png"), "image/png", CACHE)))

    def test_media_serves_odd_names(self):
        name = "a\uff1ab #1 %20 'q' \U0001f600.png"
        v = self.videos_setup("/videos/in/pics/" + name, "in/pics/" + name)
        code, out = self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})
        self.assertEqual((code, out[1]), (200, os.path.join(v, "in", "pics", name)))

    def test_media_404_for_editor_work_dotdot_and_symlink_out(self):
        v = self.videos_setup("/videos/library/editor/work/pic.png", "library/editor/work/pic.png")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)
        self.videos_setup("/videos/in/../../etc/passwd")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)
        v = self.videos_setup("/videos/in/pics/link.png")
        outside = os.path.join(self.tmp.name, "secret.png")
        put(outside, b"s")
        os.symlink(outside, os.path.join(v, "in", "pics", "link.png"))
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)
        os.makedirs(os.path.join(v, "library", "editor"), exist_ok=True)
        put(os.path.join(v, "library", "editor", "w.png"), b"w")
        os.symlink(os.path.join(v, "library", "editor", "w.png"), os.path.join(v, "in", "pics", "toeditor.png"))
        self.videos_setup("/videos/in/pics/toeditor.png")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)

    def add_note(self, **extra):
        ed = edit.load(self.root, self.slug)
        ed["notes"] = [dict({"id": "n1", "t": 1.0, "status": "open", "thread": [{"at": "x", "text": "Cut this"}]}, **extra)]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")

    def test_process_200_409_404(self):
        post = self.POST["/api/edit/process"]
        from marker import projects
        projects.job_update(self.root, self.slug, state="ready")
        self.assertEqual(post({"slug": "nope"}), (404, {"error": "no such video"}))
        code, out = post({"slug": self.slug})                       # no note yet
        self.assertEqual((code, out["error"]), (409, "no new notes to process"))
        self.add_note()
        code, out = post({"slug": self.slug})
        self.assertEqual((code, out["ok"]), (200, True))
        self.assertTrue(out["request"].endswith("-yt_notes.json"))
        self.assertEqual(post({"slug": self.slug})[0], 409)         # a job is queued now
        self.assertEqual(projects.load(self.root, self.slug)["job"]["state"], "queued")

    def test_state_pending_count_and_item_note(self):
        s = self.GET["/api/edit/state"](self.q())[1]
        self.assertEqual((s["pending_notes"], s["notes_run"], s["job"]["notes_failed"]), (0, None, False))
        self.add_note()
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "cut", "start_word": 1, "end_word": 2, "params": {}, "status": "ok", "by": "claude", "note": "n1"},
                       {"id": "i2", "kind": "cut", "start_word": 3, "end_word": 3, "params": {}, "status": "ok", "by": "claude"}]
        ed["notes"].append({"id": "n2", "t": 2.0, "status": "open", "seen": 1, "reply": "Which?", "thread": [{"at": "x", "text": "?"}]})
        ed["notes"].append({"id": "n3", "t": 3.0, "status": "done", "thread": [{"at": "x", "text": "?"}]})
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        s = self.GET["/api/edit/state"](self.q())[1]
        self.assertEqual(s["pending_notes"], 1)
        self.assertEqual([i["note"] for i in s["items"]], ["n1", None])

    def test_state_says_a_notes_pass_is_running_since_when(self):
        from marker import projects
        projects.job_update(self.root, self.slug, state="ready")
        self.add_note()
        name = os.path.basename(projects.queue_request(self.root, "yt_notes", self.slug, {"prev_state": "ready"}))
        s = self.GET["/api/edit/state"](self.q())[1]
        stamp = name.split("-")[0]
        self.assertEqual(s["notes_run"], {"since": "%s-%s-%sT%s:%s:%s" % (stamp[:4], stamp[4:6], stamp[6:8], stamp[9:11], stamp[11:13], stamp[13:15]), "running": False})
        self.assertTrue(s["busy"])
        os.makedirs(os.path.join(self.root, "queue", "failed"))
        os.replace(os.path.join(self.root, "queue", name), os.path.join(self.root, "queue", "failed", name))
        projects.job_update(self.root, self.slug, state="needs you", request=name)
        s = self.GET["/api/edit/state"](self.q())[1]
        self.assertEqual((s["notes_run"], s["job"]["notes_failed"], s["job"]["request"], s["busy"]), (None, True, name, False))

    def test_poll_with_the_same_rev_gets_only_the_small_answer(self):
        full = self.GET["/api/edit/state"](self.q())[1]
        code, small = self.GET["/api/edit/state"](dict(self.q(), rev=[str(full["rev"])]))
        self.assertEqual(code, 200)
        self.assertEqual(sorted(small), ["busy", "job", "missing_ids", "notes_run", "pending_notes", "rev", "unchanged"])
        code, again = self.GET["/api/edit/state"](dict(self.q(), rev=[str(full["rev"] - 1)]))
        self.assertNotIn("unchanged", again)
        self.assertIn("words", again)

    def test_media_refuses_hidden_non_media_and_unlicensed_free(self):
        for rel in ("in/.hid.png", "in/a.png.part", "in/a.tmp", "in/a.png.license.json", "in/notes.txt", "in/.d/a.png"):
            self.videos_setup("/videos/" + rel, rel)
            self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404, rel)
        v = self.videos_setup("/videos/library/music/Free/a.mp3", "library/music/Free/a.mp3")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)
        put(os.path.join(v, "library", "music", "Free", "a.mp3.license.json"), b"{}")
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 200)
        # a symlink to a hidden file is refused through its real name too
        self.videos_setup("/videos/in/ok.png", "in/.real.png")
        os.symlink(os.path.join(v, "in", ".real.png"), os.path.join(v, "in", "ok.png"))
        self.assertEqual(self.GET["/api/edit/media"]({"slug": [self.slug], "item": ["i1"]})[0], 404)

    def pick_setup(self, kind="text", params=None):
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": kind, "start_word": 1, "end_word": 2, "params": params or {}, "status": "ask",
                        "question": "What?", "by": "claude", "source": "claude", "pick": {"gallery": "g1"}}]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        job = {"state": "needs you", "needs": ["Pick: g1 look at it", "Pick: g2 other", "other need"]}
        from marker import projects
        proj = projects.load(self.root, self.slug)
        proj["job"] = job
        projects._write(self.root, self.slug, proj)

    def needs(self):
        return self.GET["/api/edit/state"](self.q())[1]["job"]["needs"]

    def test_answering_an_ask_removes_its_pick_line(self):
        self.pick_setup("text", {"text": "Hi"})
        code, _ = self.POST["/api/edit/ops"]({"slug": self.slug, "rev": 1, "ops": [{"op": "ok", "id": "i1"}]})
        self.assertEqual(code, 200)
        self.assertEqual(self.needs(), ["Pick: g2 other", "other need"])

    def test_set_params_that_clears_the_ask_removes_the_pick_line(self):
        self.pick_setup("text", {})
        ops = [{"op": "set_params", "id": "i1", "params": {"text": "Hello"}}]
        self.assertEqual(self.POST["/api/edit/ops"]({"slug": self.slug, "rev": 1, "ops": ops})[0], 200)
        self.assertEqual(self.needs(), ["Pick: g2 other", "other need"])

    def test_pick_line_stays_when_the_ask_is_not_cleared_or_the_op_fails(self):
        self.pick_setup("text", {})
        full = ["Pick: g1 look at it", "Pick: g2 other", "other need"]
        ops = [{"op": "set_params", "id": "i1", "params": {"box": {"x": 0.1, "y": 0.1, "w": 0.5, "h": 0.5}}}]
        self.assertEqual(self.POST["/api/edit/ops"]({"slug": self.slug, "rev": 1, "ops": ops})[0], 200)
        self.assertEqual(self.needs(), full)
        bad = [{"op": "ok", "id": "i1"}]
        self.assertEqual(self.POST["/api/edit/ops"]({"slug": self.slug, "rev": 2, "ops": bad})[0], 400)
        self.assertEqual(self.needs(), full)


class NotesQueue(unittest.TestCase):
    """ytjobs.queue_notes / effective_state: what a notes pass and a failed one allow."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "projects")
        self.slug = edit.new_project(self.root, "My Talk", "talk.mp4", {})

    def project(self, state, note=True):
        ed = edit.load(self.root, self.slug)
        if note:
            ed["notes"] = [{"id": "n1", "t": 1.0, "status": "open", "thread": [{"by": "ed", "text": "Cut this"}]}]
        edit.save(self.root, self.slug, ed, ed["rev"])
        ytjobs.projects.job_update(self.root, self.slug, state=state)

    def fail(self):
        """The queued request fails, as the runner leaves it."""
        qd = os.path.join(self.root, "queue")
        name = [n for n in os.listdir(qd) if n.endswith(".json")][0]
        os.makedirs(os.path.join(qd, "failed"), exist_ok=True)
        os.replace(os.path.join(qd, name), os.path.join(qd, "failed", name))
        ytjobs.projects.job_update(self.root, self.slug, state="needs you", request=name)
        return name

    def refused(self, fn, text):
        with self.assertRaises(ytjobs.JobRefused) as c:
            fn(self.root, self.slug)
        self.assertEqual(c.exception.code, 409)
        self.assertIn(text, str(c.exception))

    def test_queue_notes_refused_without_new_notes(self):
        self.project("ready", note=False)
        self.refused(ytjobs.queue_notes, "no new notes to process")
        self.project("ready")
        ed = edit.load(self.root, self.slug)
        ed["notes"][0]["seen"] = 1
        edit.save(self.root, self.slug, ed, ed["rev"])
        self.refused(ytjobs.queue_notes, "no new notes to process")
        self.assertEqual(ytjobs.projects.load(self.root, self.slug)["job"]["state"], "ready")

    def test_queue_notes_refused_while_busy(self):
        self.project("ready")
        ytjobs.queue_notes(self.root, self.slug)
        self.refused(ytjobs.queue_notes, "already queued or running")
        self.refused(ytjobs.queue_render, "already queued or running")

    def test_queue_notes_refused_before_the_first_pass_or_after_another_failed_job(self):
        self.project("new")
        self.refused(ytjobs.queue_notes, "it is new")
        self.project("ready")
        ytjobs.queue_render(self.root, self.slug)
        self.fail()
        self.refused(ytjobs.queue_notes, "it is needs you")

    def test_failed_notes_pass_does_not_block_render_or_continue(self):
        for state, fn, other in (("ready", ytjobs.queue_render, ytjobs.queue_continue),
                                 ("rendered", ytjobs.queue_render, ytjobs.queue_continue),
                                 ("rendered", ytjobs.queue_preview, ytjobs.queue_continue),
                                 ("waiting", ytjobs.queue_continue, ytjobs.queue_render),
                                 ("waiting", ytjobs.queue_continue, ytjobs.queue_preview)):
            with self.subTest(state=state, fn=fn.__name__):
                self.project(state)
                ytjobs.queue_notes(self.root, self.slug)
                self.fail()
                job = ytjobs.projects.load(self.root, self.slug)["job"]
                self.assertEqual(ytjobs.effective_state(self.root, self.slug, job), state)
                self.refused(other, "it is %s" % state)
                name = fn(self.root, self.slug)
                os.unlink(os.path.join(self.root, "queue", name))

    def test_effective_state_without_the_request_file(self):
        self.project("ready")
        job = {"state": "needs you", "request": "20261218T000000-%s-yt_notes.json" % self.slug}
        self.assertEqual(ytjobs.effective_state(self.root, self.slug, job), "needs you")
        self.assertEqual(ytjobs.effective_state(self.root, self.slug, {"state": "rendered"}), "rendered")


class Insert(unittest.TestCase):
    """Insert from the editor: files Ed picked, checked on the disk."""
    setUp, tearDown, q = Routes.setUp, Routes.tearDown, Routes.q

    def vids(self):
        v = os.path.join(self.tmp.name, "videos")
        for d in ("library/photos", "library/music", "library/sounds", "library/broll", "in/pics"):
            os.makedirs(os.path.join(v, d), exist_ok=True)
        p = mock.patch.dict(os.environ, {"YTAPP_VIDEOS": v, "YTAPP_LIBRARY": os.path.join(v, "library")})
        p.start()
        self.addCleanup(p.stop)
        return v

    def add_op(self, kind, f, rev=1, **params):
        return self.POST["/api/edit/ops"]({"slug": self.slug, "rev": rev, "ops": [
            {"op": "add", "kind": kind, "start_word": 1, "end_word": 3, "params": dict(params, file=f)}]})

    def test_add_picture_checks_the_file_on_disk_and_its_type(self):
        v = self.vids()
        put(os.path.join(v, "library/photos/a #1.png"), b"P")
        put(os.path.join(v, "library/music/Hello：World.mp3"), b"M")
        put(os.path.join(v, "library/broll/c.mp4"), b"V")
        code, out = self.add_op("picture", "/videos/library/photos/a #1.png")
        self.assertEqual(code, 200, out)
        self.assertEqual(edit.load(self.root, self.slug)["items"][-1]["params"]["file"], "/videos/library/photos/a #1.png")
        code, out = self.add_op("picture", "/videos/library/music/Hello：World.mp3", out["rev"])
        self.assertEqual(code, 400)                                          # an mp3 as a picture
        self.assertEqual(self.add_op("picture", "/videos/library/photos/nope.png", out.get("rev", 2))[0], 400)
        rev = edit.load(self.root, self.slug)["rev"]
        for kind, f in (("music", "/videos/library/music/Hello：World.mp3"), ("sound", "/videos/library/music/Hello：World.mp3"),
                        ("broll", "/videos/library/broll/c.mp4")):
            code, out = self.add_op(kind, f, rev)
            self.assertEqual(code, 200, (kind, out))
            rev = out["rev"]
        for kind, f in (("broll", "/videos/library/photos/a #1.png"), ("music", "/videos/library/broll/c.mp4")):
            self.assertEqual(self.add_op(kind, f, rev)[0], 400, kind)

    def test_file_outside_videos_or_in_editor_is_refused(self):
        v = self.vids()
        os.makedirs(os.path.join(v, "library/editor"))
        put(os.path.join(v, "library/editor/x.png"), b"P")
        for f in ("/videos/library/editor/x.png", "/etc/passwd", "../x.png", "/videos/../etc/a.png"):
            self.assertEqual(self.add_op("picture", f)[0], 400, f)

    def test_state_marks_a_missing_file_and_shows_the_licence(self):
        v = self.vids()
        put(os.path.join(v, "library/photos/a.png"), b"P")
        os.makedirs(os.path.join(v, "library/music/free"))
        put(os.path.join(v, "library/music/free/m.mp3"), b"M")
        put(os.path.join(v, "library/music/free/m.mp3.license.json"), json.dumps(
            {"source": "Pixabay", "license": "Pixabay License", "author": "Ann", "url": "u"}), "w")
        rev = 1
        for k, f in (("picture", "/videos/library/photos/a.png"), ("music", "/videos/library/music/free/m.mp3")):
            rev = self.add_op(k, f, rev)[1]["rev"]
        items = self.GET["/api/edit/state"](self.q())[1]["items"]
        self.assertEqual([i["missing"] for i in items], [False, False])
        self.assertEqual(items[1]["license"]["source"], "Pixabay")
        self.assertIsNone(items[0]["license"])
        os.unlink(os.path.join(v, "library/photos/a.png"))
        items = self.GET["/api/edit/state"](self.q())[1]["items"]
        self.assertEqual([i["missing"] for i in items], [True, False])

    def test_preview_and_render_name_the_missing_file(self):
        v = self.vids()
        put(os.path.join(v, "library/photos/gone #1.png"), b"P")
        self.add_op("picture", "/videos/library/photos/gone #1.png")
        os.unlink(os.path.join(v, "library/photos/gone #1.png"))
        with mock.patch.object(ytjobs, "queue_preview", return_value="r1.json") as qp, \
                mock.patch.object(ytjobs, "queue_render", return_value="r2.json") as qr:
            for path in ("/api/edit/preview", "/api/edit/render"):
                code, out = self.POST[path]({"slug": self.slug})
                self.assertEqual(code, 409)
                self.assertIn("gone #1.png", out["error"])
                self.assertIn("Change file", out["error"])
        qp.assert_not_called()
        qr.assert_not_called()

    def test_media_types_for_audio_and_video(self):
        v = self.vids()
        got = {}
        for name, kind, rel in (("a.mp3", "music", "library/music"), ("b.m4a", "sound", "library/sounds"),
                                ("c.wav", "sound", "library/sounds"), ("d.ogg", "music", "library/music"),
                                ("e.flac", "music", "library/music"), ("f.opus", "music", "library/music"),
                                ("g.mp4", "broll", "library/broll"), ("h.webm", "broll", "library/broll"), ("i.mov", "broll", "library/broll")):
            put(os.path.join(v, rel, name), b"x")
            rev = edit.load(self.root, self.slug)["rev"]
            code, out = self.add_op(kind, "/videos/%s/%s" % (rel, name), rev)
            self.assertEqual(code, 200, (name, out))
            iid = out["results"][0]["id"]
            code, r = self.GET["/api/edit/media"]({"slug": [self.slug], "item": [iid]})
            self.assertEqual(code, 200)
            got[name] = r[2]
        self.assertEqual(got, {"a.mp3": "audio/mpeg", "b.m4a": "audio/mp4", "c.wav": "audio/wav", "d.ogg": "audio/ogg",
                               "e.flac": "audio/flac", "f.opus": "audio/ogg", "g.mp4": "video/mp4", "h.webm": "video/webm",
                               "i.mov": "video/quicktime"})

    def test_change_file_clears_the_ask(self):
        v = self.vids()
        put(os.path.join(v, "in/pics/new.png"), b"P")
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"file": "/videos/library/photos/old.png"},
                        "status": "ask", "question": "File not found", "by": "claude", "source": "claude"}]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        code, out = self.POST["/api/edit/ops"]({"slug": self.slug, "rev": 1, "ops": [
            {"op": "set_params", "id": "i1", "params": {"file": "/videos/in/pics/new.png"}}]})
        self.assertEqual(code, 200, out)
        it = edit.load(self.root, self.slug)["items"][0]
        self.assertEqual((it["status"], it["params"]["file"]), ("ok", "/videos/in/pics/new.png"))

    def test_the_poll_reports_files_that_went_missing(self):
        v = self.vids()
        put(os.path.join(v, "library/photos/a.png"), b"P")
        out = self.add_op("picture", "/videos/library/photos/a.png")[1]
        iid = out["results"][0]["id"]
        _, s = self.GET["/api/edit/state"]({"slug": [self.slug], "rev": [str(out["rev"])]})
        self.assertEqual((s["unchanged"], s["missing_ids"]), (True, []))
        os.unlink(os.path.join(v, "library/photos/a.png"))
        _, s = self.GET["/api/edit/state"]({"slug": [self.slug], "rev": [str(out["rev"])]})
        self.assertEqual((s["unchanged"], s["missing_ids"]), (True, [iid]))

    def test_an_open_question_does_not_stop_a_preview(self):
        v = self.vids()
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "picture", "start_word": 1, "end_word": 2, "params": {"file": "/videos/library/photos/gone.png"},
                        "status": "ask", "question": "Which photo?", "by": "claude", "source": "claude"}]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        with mock.patch.object(ytjobs, "queue_preview", return_value="r1.json") as qp:
            self.assertEqual(self.POST["/api/edit/preview"]({"slug": self.slug})[0], 200)
        qp.assert_called_once()

    def test_clip_is_called_clip_and_the_state_has_a_file_version(self):
        v = self.vids()
        put(os.path.join(v, "library/broll/c.mp4"), b"V")
        out = self.add_op("broll", "/videos/library/broll/c.mp4")[1]
        it = self.GET["/api/edit/state"](self.q())[1]["items"][0]
        self.assertEqual(it["label"], "Clip: c")
        self.assertRegex(it["ver"], r"^\d+-1$")
        os.unlink(os.path.join(v, "library/broll/c.mp4"))
        self.assertIn("Clip c.mp4", self.POST["/api/edit/render"]({"slug": self.slug})[1]["error"])

    def test_intro_and_outro_files_are_videos_only(self):
        v = self.vids()
        put(os.path.join(v, "library/broll/c.mp4"), b"V")
        put(os.path.join(v, "library/photos/a.png"), b"P")
        ed = edit.load(self.root, self.slug)
        ed["items"] = [{"id": "i1", "kind": "intro", "start_word": 0, "end_word": 0, "params": {}, "status": "ok", "question": "", "by": "claude"}]
        put(os.path.join(self.root, self.slug, "edit.json"), json.dumps(ed), "w")
        def change(f):
            return self.POST["/api/edit/ops"]({"slug": self.slug, "rev": edit.load(self.root, self.slug)["rev"], "ops": [
                {"op": "set_params", "id": "i1", "params": {"file": f}}]})[0]
        self.assertEqual(change("/videos/library/photos/a.png"), 400)
        self.assertEqual(change("/videos/library/broll/c.mp4"), 200)


if __name__ == "__main__":
    unittest.main()
