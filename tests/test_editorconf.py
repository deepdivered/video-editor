"""editor-site.json feeds every module: a sample file, then the values each module derives from it."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)
import editorconf  # noqa: E402

SITE = {"_note": "a remark", "host": "box.example.ts.net",
        "extra_hosts": {"marker": "marker.example.ts.net", "youtube": "youtube.example.ts.net",
                        "videotools": "videotools.example.ts.net"},
        "lan_ip": "192.168.1.50", "videos": "/v", "work": "/w", "config": "/c", "tools_config": "/o"}

# module (as its service imports it) -> {expression: value}. Names on sys.path: tools, then marker or ytapp.
WANT = {
    "jobrun.steps_gallery": {"SHOW_ROOT": "/o/tmp/show", "URL_BASE": "https://box.example.ts.net:8798"},
    "jobrun.claude_step": {"DEFAULT_WORK": "/w", "work_root()": "/w", "REPO_SKILLS": "/w/skills"},
    "jobrun.steps_scene": {"API": "http://192.168.1.50:8766", "IN_DIR": "/v/in/movies",
                           "SCENEFIND": "/w/scenefind.py"},
    "jobrun.steps_draft": {"VIDEOS_HOST": "/v"},
    "jobrun.voice": {"VOICE_DIR": "/c/stems/voice"},
    "lanshow.serve": {"VIDEOS": {"": "/v/out", "work": "/w", "tmp": "/o/tmp"},
                      "make_servers.__defaults__[0]": ["192.168.1.50", 8798]},
    "marker/server": {"W": "/w", "VID": "/v", "LIB": "/v/library", "EDITOR_API": "http://192.168.1.50:8766",
                      "HOSTS": ["box.example.ts.net:8797", "marker.example.ts.net", "youtube.example.ts.net"],
                      "b'content=\"box.example.ts.net\"' in index_page()": True},
    "youtube.steps": {"YT_IN": "/v/in/youtube", "LIB_HOST": "/v/library", "HOST_WORK": "/w"},
    "youtube.free": {"SECRETS": "/c/video-editor/secrets"},
    "youtube.grade": {"GRADE_PY": "/o/tools/look-lab/venv/bin/python"},
    "youtube/grade_worker": {"REPO": "/o/tools/look-lab/src/ai-photo-enhancer/"},
    "youtube.prerun": {"YTCLI": "/w/tools/youtube/ytcli.py"},
    "youtube.ytcli": {"default_root()": "/w/projects", "editor_url('a')": "https://box.example.ts.net:8794/edit?slug=a"},
    "videotools.tools": {"WATCH_BASE": "https://box.example.ts.net:8798/watch/",
                         "Config('r','d','l').videos": {"": "/v/out", "work": "/w", "tmp": "/o/tmp"},
                         "Config('r','d','l').movies": "/v/in/movies"},
    "videotools.deletes": {"TOKEN_FILE": "/c/video-editor/secrets/approver.token"},
    "videotools.server": {"DEFAULT_HOSTS[-1]": "videotools.example.ts.net", "len(DEFAULT_HOSTS)": 5},
    "ytapp/server": {"DEFAULT_HOSTS": "box.example.ts.net:8794,youtube.example.ts.net"},
    "ytapp/lab": {"PROJECTS": "/w/projects", "KEEP": "/o/keep/look-curves"},
    "ytapp/edit_routes": {"DEFAULT_YT_IN": "/v/in/youtube", "DEFAULT_WORK": "/w", "DEFAULT_LIBRARY": "/v/library",
                          "DEFAULT_VIDEOS": "/v"},
    "ytapp/media_routes": {"DEFAULT_VIDEOS": "/v", "DEFAULT_WORK": "/w"},
    "../cockpit/scenefind": {"API": "http://192.168.1.50:8766", "IN": "/v/in/movies"},
}
# Runs in its own process. Packages this Python may not have (numpy, cv2, mcp) are stand-ins: only constants are read.
PROBE = """
import importlib, json, os, sys
from unittest import mock
tools, name, exprs = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
for m in ('numpy', 'cv2', 'mcp', 'mcp.server', 'mcp.server.fastmcp', 'mcp.server.transport_security'):
    try: importlib.import_module(m)
    except ImportError: sys.modules[m] = mock.MagicMock()
folder, _, mod = name.rpartition('/')
sys.path[0:1] = [os.path.join(tools, folder)] if folder else [tools, os.path.join(tools, 'marker')]
m = importlib.import_module(mod)
print(json.dumps({e: eval(e, vars(m)) for e in exprs}))
"""
# variables a module reads before the settings file; none may leak in from the shell that runs the tests
KEEP_ENV = ("PATH", "HOME", "LANG", "TMPDIR")


def probe(name, exprs, site, **env):
    e = {k: os.environ[k] for k in KEEP_ENV if k in os.environ}
    e.update(EDITOR_SITE=site, PYTHONDONTWRITEBYTECODE="1", **env)
    if "scenefind" in name:
        e["PYTHONPATH"] = TOOLS      # on a server tools/ is beside scenefind.py; in the repo it is not
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", PROBE, TOOLS, name, json.dumps(list(exprs))],
                       capture_output=True, text=True, env=e, cwd=tempfile.gettempdir())
    if r.returncode:
        raise AssertionError("%s: %s" % (name, r.stderr[-1500:]))
    return json.loads(r.stdout.splitlines()[-1])


class SiteFile(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "editor-site.json")

    def write(self, obj):
        with open(self.path, "w") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))
        return self.path

    def test_every_module(self):
        self.write(SITE)
        for name, want in WANT.items():
            with self.subTest(name):
                self.assertEqual(probe(name, want, self.path), want)

    def test_environment_wins(self):
        self.write(SITE)
        for name, expr, var, value, want in (
                ("marker/server", "HOSTS", "MARK_HOSTS", "a.example.ts.net", ["a.example.ts.net"]),
                ("marker/server", "W", "MARK_WORK", "/x", "/x"),
                ("jobrun.steps_scene", "API", "EDITOR_API", "http://127.0.0.1:1", "http://127.0.0.1:1"),
                ("../cockpit/scenefind", "API", "EDITOR_API", "http://127.0.0.1:1", "http://127.0.0.1:1"),
                ("youtube.ytcli", "default_root()", "JOB_WORK", "/x", "/x/projects"),
                ("ytapp/lab", "PROJECTS", "YTAPP_PROJECTS", "/x", "/x")):
            with self.subTest(var):
                self.assertEqual(probe(name, [expr], self.path, **{var: value})[expr], want)

    def test_missing_file_gives_the_defaults(self):
        c = editorconf.load(self.path)
        self.assertEqual((c["host"], c["lan_ip"]), ("editor.example.ts.net", "127.0.0.1"))
        self.assertEqual(c["work"], c["videos"] + "/library/editor/work")
        self.assertEqual(c["tools_config"], c["config"] + "/hal9000-ops")
        self.assertEqual(c["extra_hosts"], {"marker": None, "youtube": None, "videotools": None})
        self.assertEqual(probe("marker/server", ["HOSTS"], self.path)["HOSTS"], ["editor.example.ts.net:8797"])

    def test_work_follows_videos(self):
        c = editorconf.load(self.write({"videos": "/data/videos/", "config": "/cfg", "work": None}))
        self.assertEqual((c["videos"], c["work"], c["tools_config"]),
                         ("/data/videos", "/data/videos/library/editor/work", "/cfg/hal9000-ops"))

    def test_bad_files_are_a_clear_error(self):
        for bad in ("{", "[]", {"hosts": "x"}, {"host": "https://a.example.ts.net"}, {"host": "a.example.ts.net:8797"},
                    {"host": 5}, {"lan_ip": "nas"}, {"videos": "videos"}, {"work": "/a/../b"},
                    {"extra_hosts": {"gallery": "x"}}, {"extra_hosts": "x"}):
            with self.subTest(bad), self.assertRaises(editorconf.SiteError) as e:
                editorconf.load(self.write(bad))
            self.assertIn(self.path, str(e.exception))

    def test_a_broken_file_stops_a_service(self):
        with self.assertRaises(AssertionError) as e:
            probe("lanshow.serve", ["VIDEOS"], self.write("{"))
        self.assertIn("cannot read the settings file", str(e.exception))


if __name__ == "__main__":
    unittest.main()
