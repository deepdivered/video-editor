import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "install", "render_units.py")
sys.path.insert(0, os.path.dirname(SCRIPT))
import render_units as R  # noqa: E402

UNITS = ["job-runner.service", "lan-show.service", "marker-tool.service", "videotools-mcp.service", "ytapp.service"]
SITE = {"host": "box.example.ts.net", "videos": "/v", "work": "/w", "config": "/c", "tools_config": "/o"}


class Render(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d, self.out = d.name, os.path.join(d.name, "units")

    def run_it(self, site, user="video"):
        path = os.path.join(self.d, "site.json")
        if site is not None:
            with open(path, "w") as f:
                json.dump(site, f)
        env = {k: v for k, v in os.environ.items() if k != "EDITOR_SITE"}
        return subprocess.run([sys.executable, SCRIPT, "--site", path, "--user", user, "--out", self.out],
                              capture_output=True, text=True, env=env)

    def text(self, name):
        with open(os.path.join(self.out, name)) as f:
            return f.read()

    def test_all_units_filled(self):
        r = self.run_it(SITE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(self.out)), UNITS)
        for n in UNITS:
            t = self.text(n)
            self.assertNotIn("@", t, n)
            self.assertIn("User=video\nGroup=users\nUMask=0002\n", t, n)
        self.assertIn("ExecStart=/usr/bin/python3 /w/tools/lanshow/serve.py /o/tmp/show\n", self.text("lan-show.service"))
        self.assertIn("Environment=JOB_WORK=/w\n", self.text("job-runner.service"))
        self.assertIn("Environment=VT_PATH_FILE=/c/video-editor/secrets/", self.text("videotools-mcp.service"))
        self.assertIn("ExecStart=/o/tools/look-lab/venv/bin/python /w/tools/ytapp/server.py\n", self.text("ytapp.service"))

    def test_refusals_write_nothing(self):
        for site, user in ((None, "video"), (dict(SITE, work="/my videos"), "video"), (dict(SITE, videos="/a%b"), "video"),
                           (dict(SITE, nope=1), "video"), (SITE, "a b"), (SITE, "x\nExecStart=/bin/sh")):
            with self.subTest(site=site, user=user):
                r = self.run_it(site, user)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("render_units: ", r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertFalse(os.path.exists(self.out))

    def test_unknown_placeholder(self):
        with self.assertRaises(R.RenderError) as e:
            R.fill("a @WORK@ b @NOPE@", {"WORK": "/w"})
        self.assertIn("@NOPE@", str(e.exception))


if __name__ == "__main__":
    unittest.main()
