"""The bad samples are put together at run time, so this file passes the check itself."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "install"))
import check_private as C  # noqa: E402

BAD = {
    "Tailscale name": ["https://nas.tail12ab.ts" + ".net:8797/x", "HOST=box.my-net.ts" + ".net"],
    "private address": ["http://192.168." + "7.7:80", "100.101." + "102.103", "10.1." + "2.3", "172.20." + "0.1"],
    "email address": ["me@" + "somewhere.org"],
    "Claude chat link": ["https://claude.ai/" + "code/session_" + "0" * 12],
    "private key": ["-----BEGIN OPENSSH " + "PRIVATE KEY-----"],
    "Tailscale key": ["tskey-" + "auth-" + "k" * 12],
    "Anthropic or OpenAI key": ["sk-" + "ant-" + "a1" * 15],
    "GitHub token": ["ghp_" + "A" * 36],
    "AWS key": ["AKIA" + "A" * 16],
    "Google key": ["AIza" + "b" * 35],
    "Slack token": ["xoxb-" + "1" * 12],
    "Hugging Face token": ["hf_" + "a" * 34],
    "Pixabay key": ["1234567-" + "a" * 25],
    "JSON web token": ["eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + ".x"],
}
GOOD = ["https://editor.example.ts.net:8798/a", "youtube.<tailnet>.ts.net", "*.ts.net", "youtube.test.ts.net", "8.8.8.8",
        "127.0.0.1", "192.168.1.50", "version 10.2.3", "opencv 5.1.0.95", "Kill 1.2.3.4.5", "ed@example.com",
        "https://user:pw@upload.wikimedia.org/a.mp4", "ask-a-question-about-this-long-name", "@types/node"]


class CheckPrivate(unittest.TestCase):
    def test_bad_lines(self):
        for rule, lines in BAD.items():
            for line in lines:
                with self.subTest(rule):
                    self.assertIn(rule, C.scan_line("x = '%s'" % line))

    def test_good_lines(self):
        for line in GOOD:
            with self.subTest(line):
                self.assertEqual(C.scan_line(line), [])

    def test_reports_file_and_line_never_the_text(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            for name, text in (("a.txt", "ok\n%s\n" % BAD["GitHub token"][0]), ("loose.txt", BAD["AWS key"][0])):
                with open(os.path.join(d, name), "w") as f:
                    f.write(text)
            subprocess.run(["git", "-C", d, "add", "a.txt"], check=True)      # loose.txt stays untracked
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(C.main([d]), 1)
            self.assertIn("a.txt:2: GitHub token", out.getvalue())
            self.assertNotIn("ghp_", out.getvalue())
            self.assertNotIn("loose", out.getvalue())

    @unittest.skipUnless(os.path.exists(os.path.join(ROOT, ".git")), "not a git checkout")
    def test_this_repo_is_clean(self):
        self.assertEqual(C.scan(ROOT), [])


if __name__ == "__main__":
    unittest.main()
