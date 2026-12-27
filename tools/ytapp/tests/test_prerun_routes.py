import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))      # tools/
import prerun_routes
from youtube import edit, prerun, ytjobs


class PreRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = os.path.join(self.tmp.name, "projects")
        self.lib = os.path.join(self.tmp.name, "library")
        os.makedirs(os.path.join(self.lib, "intro"))
        open(os.path.join(self.lib, "intro", "open.mp4"), "wb").close()
        self.slug = edit.new_project(self.proj, "My Talk", "My Talk.mp4", {})
        self.GET, self.POST = prerun_routes.make(self.proj, self.lib)

    def tearDown(self):
        self.tmp.cleanup()

    def go(self, **kw):
        b = {"slug": self.slug, "title": "My Talk", "script": "Hello [image a, right] there",
             "options": {"lucky": True, "intro": "intro/open.mp4", "music": "free"}, "preset": None}
        b.update(kw)
        return b

    def test_page_is_served_at_root_and_yt(self):
        for p in ("/", "/yt"):
            code, (body, ctype) = self.GET[p]({})
            self.assertEqual(code, 200)
            self.assertIn("text/html", ctype)
            self.assertIn(b"My Talk", body)

    def test_template_manifest_and_icons(self):
        code, (body, ctype) = self.GET["/yt/script-template.txt"]({})
        self.assertEqual((code, ctype.split(";")[0]), (200, "text/plain"))
        self.assertEqual(self.GET["/manifest.json"]({})[1][1], "application/manifest+json")
        for p in ("/yt-icon-192.png", "/yt-icon-512.png"):
            self.assertEqual(self.GET[p]({})[1][1], "image/png")

    def test_start_unknown_recording_is_404(self):
        self.assertEqual(self.POST["/api/yt/start"](self.go(slug="nope"))[0], 404)

    def test_start_queues_the_job(self):
        code, out = self.POST["/api/yt/start"](self.go())
        self.assertEqual((code, out["ok"], out["slug"]), (200, True, self.slug))
        q = os.path.join(self.proj, "queue")
        self.assertTrue([n for n in os.listdir(q) if n.endswith(".json")])

    def test_quick_edit_route(self):
        drop = os.path.join(self.tmp.name, "drop")
        os.makedirs(drop)
        open(os.path.join(drop, "My Talk.mp4"), "wb").close()
        get, post = prerun_routes.make(self.proj, self.lib, drop)
        self.assertIn(b"id=q_go", get["/"]({})[1][0])
        self.assertEqual(post["/api/yt/quick"]({"name": "x.mp4"})[0], 400)
        with mock.patch.object(prerun.steps, "probe", return_value={"dur": 9.0, "w": 1280, "h": 720, "fps": 25.0, "audio": True}):
            self.assertEqual(post["/api/yt/quick"]({"name": "My Talk.mp4"}), (200, {"slug": self.slug, "ok": True}))
        self.assertEqual(post["/api/yt/quick"]({})[0], 400)

    def test_continue_and_retry_unknown_are_404(self):
        self.assertEqual(self.POST["/api/yt/continue"]({"slug": "nope"})[0], 404)
        self.assertEqual(self.POST["/api/yt/retry"]({"slug": "nope"})[0], 404)

    def test_refusals_and_bad_input_map_to_codes(self):
        with mock.patch.object(ytjobs, "queue_continue", side_effect=ytjobs.JobRefused(409, "busy")):
            self.POST["/api/yt/start"](self.go())             # makes the project known to _yt
            code, out = self.POST["/api/yt/continue"]({"slug": self.slug})
        self.assertEqual((code, out), (409, {"error": "busy"}))
        with mock.patch.object(prerun, "go", side_effect=ValueError("no title")):
            self.assertEqual(self.POST["/api/yt/start"](self.go()), (400, {"error": "no title"}))

    def test_preset_save_returns_the_name(self):
        with mock.patch.object(prerun, "save_preset", return_value="talk"):
            self.assertEqual(self.POST["/api/yt/preset"]({"name": "talk", "preset": {}}), (200, {"ok": True, "name": "talk"}))


if __name__ == "__main__":
    unittest.main()
