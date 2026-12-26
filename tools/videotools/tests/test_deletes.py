"""Delete guard, pending requests, confirm flow."""
import json
import os
import unittest
from unittest import mock

import helpers
from videotools import deletes


class Guard(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        self.cfg = self.s.cfg

    def f(self, *parts):
        p = os.path.join(*parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'wb').write(b'x')
        return p

    def test_allowed_files(self):
        for p in (self.f(self.s.drop, 'a.mp4'), self.f(self.s.lib, 'broll', 'x', 'b.mp4'),
                  self.f(self.s.lib, 'music', 'm.mp3'), self.f(self.s.lib, 'sounds', 's.wav')):
            self.assertEqual(deletes.check_file(self.cfg, p), os.path.realpath(p))

    def test_container_paths_map(self):
        p = self.f(self.s.lib, 'broll', 'b.mp4')
        self.assertEqual(deletes.check_file(self.cfg, '/videos/library/broll/b.mp4'), os.path.realpath(p))
        q = self.f(self.s.drop, 'r.mp4')
        self.assertEqual(deletes.check_file(self.cfg, '/videos/in/youtube/r.mp4'), os.path.realpath(q))

    def test_refuses_outside_and_other_library_dirs(self):
        other = self.f(self.s.td.name, 'in', 'movie.mkv')            # an original under videos/in
        intro = self.f(self.s.lib, 'intro', 'i.mp4')
        outside = self.f(self.s.td.name, 'elsewhere', 'z.txt')
        for p in (other, intro, outside, '/etc/passwd', 'relative/x.mp4', '', None):
            with self.assertRaises(deletes.DeleteRefused, msg=repr(p)):
                deletes.check_file(self.cfg, p)

    def test_dotdot_escape(self):
        self.f(self.s.td.name, 'in', 'movie.mkv')
        p = os.path.join(self.s.drop, '..', 'movie.mkv')
        with self.assertRaises(deletes.DeleteRefused):
            deletes.check_file(self.cfg, p)
        p2 = os.path.join(self.s.lib, 'broll', '..', 'intro', 'i.mp4')
        self.f(self.s.lib, 'intro', 'i.mp4')
        with self.assertRaises(deletes.DeleteRefused):
            deletes.check_file(self.cfg, p2)

    def test_symlink_escape(self):
        secret = self.f(self.s.td.name, 'private', 'k.txt')
        os.symlink(secret, os.path.join(self.s.drop, 'link.txt'))                 # file symlink
        os.symlink(os.path.dirname(secret), os.path.join(self.s.lib, 'broll', 'dirlink'))   # dir symlink
        for p in (os.path.join(self.s.drop, 'link.txt'), os.path.join(self.s.lib, 'broll', 'dirlink', 'k.txt')):
            with self.assertRaises(deletes.DeleteRefused):
                deletes.check_file(self.cfg, p)
        self.assertTrue(os.path.exists(secret))

    def test_roots_and_dirs_refused(self):
        os.makedirs(os.path.join(self.s.lib, 'broll', 'sub'))
        for p in (self.s.drop, self.s.lib, os.path.join(self.s.lib, 'broll'), os.path.join(self.s.lib, 'broll', 'sub'),
                  self.s.drop + '/', os.path.join(self.s.lib, 'music') + '/.'):
            with self.assertRaises(deletes.DeleteRefused, msg=p):
                deletes.check_file(self.cfg, p)

    def test_missing_file(self):
        with self.assertRaises(deletes.DeleteRefused):
            deletes.check_file(self.cfg, os.path.join(self.s.drop, 'nope.mp4'))

    def test_project_guard(self):
        slug = self.s.project()
        self.assertEqual(deletes.check_project(self.cfg, slug), os.path.realpath(os.path.join(self.s.root, slug)))
        for bad in ('', '..', '../x', 'a/b', 'queue', 'nope', None, '.', 'A B'):
            with self.assertRaises(deletes.DeleteRefused, msg=repr(bad)):
                deletes.check_project(self.cfg, bad)

    def test_project_symlink_refused(self):
        os.makedirs(os.path.join(self.s.td.name, 'real'))
        os.symlink(os.path.join(self.s.td.name, 'real'), os.path.join(self.s.root, 'lnk'))
        with self.assertRaises(deletes.DeleteRefused):
            deletes.check_project(self.cfg, 'lnk')


import http.server
import threading
import time


class FakeApprover:
    """A local stand-in for the approval app: records POSTs, answers GET with a settable status."""

    def __init__(self, token='tok-123'):
        self.token, self.status, self.posts, self.mode = token, 'pending', [], 'ok'
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                b = json.dumps(body).encode()
                self.send_response(code)
                self.send_header('Content-Length', str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _auth(self):
                if self.headers.get('Authorization') != 'Bearer ' + outer.token:
                    self._send(401, {'error': 'no'})
                    return False
                return True

            def do_POST(self):
                if not self._auth():
                    return
                n = int(self.headers.get('Content-Length') or 0)
                outer.posts.append(json.loads(self.rfile.read(n)))
                self._send(200, {'id': 'r%d' % len(outer.posts), 'status': 'pending'})

            def do_GET(self):
                if not self._auth():
                    return
                if outer.mode == 'broken':
                    return self._send(500, {})
                self._send(200, {'status': outer.status})
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


class Flow(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        self.t = self.s.tools
        self.now = [1000.0]
        deletes.NOW = lambda: self.now[0]
        self.addCleanup(setattr, deletes, 'NOW', time.time)
        self.ap = FakeApprover()
        self.addCleanup(self.ap.stop)
        tokfile = os.path.join(self.s.td.name, 'approver.token')
        with open(tokfile, 'w') as f:
            f.write('tok-123\n')
        self.tokfile = tokfile
        env = mock.patch.dict(os.environ, {'VT_APPROVER_URL': self.ap.url, 'VT_APPROVER_TOKEN_FILE': tokfile})
        env.start()
        self.addCleanup(env.stop)
        self.path = os.path.join(self.s.drop, 'a.mp4')
        with open(self.path, 'wb') as f:
            f.write(b'x')

    def rid(self, text):
        import re
        m = re.search(r'request id ([a-f0-9]{12})', text)
        self.assertTrue(m, text)
        return m.group(1)

    def test_pending_approved_deleted_to_trash(self):
        out = self.t.delete_file(self.path)
        self.assertIn("waiting for Ed's tap", out)
        rid = self.rid(out)
        post = self.ap.posts[0]
        self.assertEqual(post['command'], 'videotools delete file in/youtube/a.mp4')
        self.assertIn('a.mp4', post['reason'])
        self.assertIn('videotools-trash', post['undo'])
        self.assertTrue(os.path.exists(self.path))
        self.assertIn('still waiting', self.t.delete_file(self.path, request_id=rid))
        self.assertTrue(os.path.exists(self.path))
        self.ap.status = 'approved'
        out = self.t.delete_file(self.path, request_id=rid)
        self.assertIn('deleted', out)
        self.assertFalse(os.path.exists(self.path))
        trash = os.path.join(os.path.dirname(self.s.root), 'videotools-trash')
        self.assertEqual(len(os.listdir(trash)), 1)
        self.assertIn('error', self.t.delete_file(self.path, request_id=rid))        # one use only

    def test_undo_is_shell_safe(self):
        import shlex
        evil = os.path.join(self.s.drop, 'x"$(touch pwned)`id`.mp4')
        with open(evil, 'wb') as f:
            f.write(b'x')
        self.t.delete_file(evil)
        argv = shlex.split(self.ap.posts[-1]['undo'])
        self.assertEqual(argv[0], 'mv')
        self.assertEqual(argv[2], evil)
        self.assertNotIn('$(', self.ap.posts[-1]['undo'].replace(shlex.quote(evil), '').replace(shlex.quote(argv[1]), ''))

    def test_approver_url_found_by_docker_when_unset(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('VT_APPROVER_URL', None)
            with mock.patch.object(deletes, '_docker_ip', return_value='10.9.8.7'):
                self.assertEqual(deletes._base_url(), 'http://10.9.8.7:8080')
            with mock.patch.object(deletes, '_docker_ip', return_value=''):
                self.assertEqual(deletes._base_url(), deletes.APPROVER_URL)

    def test_executed_status_also_counts(self):
        rid = self.rid(self.t.delete_file(self.path))
        self.ap.status = 'executed'
        self.assertIn('deleted', self.t.delete_file(self.path, request_id=rid))

    def test_denied_and_expired_refuse(self):
        for st in ('denied', 'expired'):
            p = os.path.join(self.s.drop, st + '.mp4')
            open(p, 'wb').close()
            rid = self.rid(self.t.delete_file(p))
            self.ap.status = st
            out = self.t.delete_file(p, request_id=rid)
            self.assertTrue(out.startswith('error'), out)
            self.assertTrue(os.path.exists(p))
            self.assertIn('error', self.t.delete_file(p, request_id=rid))           # id is spent
            self.ap.status = 'pending'

    def test_own_expiry(self):
        rid = self.rid(self.t.delete_file(self.path))
        self.ap.status = 'approved'
        self.now[0] += 15 * 60 + 1
        self.assertIn('expired', self.t.delete_file(self.path, request_id=rid))
        self.assertTrue(os.path.exists(self.path))

    def test_wrong_and_malformed_ids(self):
        self.rid(self.t.delete_file(self.path))
        self.ap.status = 'approved'
        for bad in ('deadbeef0000', '../x', 'a/b', 'r1'):
            self.assertIn('error', self.t.delete_file(self.path, request_id=bad))
        self.assertTrue(os.path.exists(self.path))

    def test_id_for_other_target_refused(self):
        other = os.path.join(self.s.drop, 'b.mp4')
        open(other, 'wb').close()
        rid = self.rid(self.t.delete_file(self.path))
        self.ap.status = 'approved'
        self.assertIn('error', self.t.delete_file(other, request_id=rid))
        self.assertTrue(os.path.exists(other) and os.path.exists(self.path))

    def test_symlink_swapped_in_after_approval(self):
        rid = self.rid(self.t.delete_file(self.path))
        self.ap.status = 'approved'
        victim = os.path.join(self.s.td.name, 'victim.txt')
        open(victim, 'wb').close()
        os.unlink(self.path)
        os.symlink(victim, self.path)
        self.assertIn('error', self.t.delete_file(self.path, request_id=rid))
        self.assertTrue(os.path.exists(victim))

    def test_refused_path_files_no_request(self):
        self.assertIn('error', self.t.delete_file('/etc/passwd'))
        self.assertEqual(self.ap.posts, [])

    def test_wrong_token_is_readable_text(self):
        with open(self.tokfile, 'w') as f:
            f.write('bad-token')
        out = self.t.delete_file(self.path)
        self.assertTrue(out.startswith('error'), out)
        self.assertIn('token', out)
        self.assertNotIn('bad-token', out)
        self.assertTrue(os.path.exists(self.path))

    def test_missing_token_file(self):
        os.unlink(self.tokfile)
        out = self.t.delete_file(self.path)
        self.assertTrue(out.startswith('error') and 'token' in out, out)

    def test_approver_down(self):
        self.ap.stop()
        out = self.t.delete_file(self.path)
        self.assertIn('not reachable', out)
        self.assertTrue(os.path.exists(self.path))

    def test_approver_down_while_polling(self):
        rid = self.rid(self.t.delete_file(self.path))
        self.ap.mode = 'broken'
        out = self.t.delete_file(self.path, request_id=rid)
        self.assertTrue(out.startswith('error'), out)
        self.assertTrue(os.path.exists(self.path))

    def test_project_delete_flow(self):
        slug = self.s.project()
        out = self.t.yt_delete_project(slug)
        rid = self.rid(out)
        self.assertEqual(self.ap.posts[0]['command'], 'videotools delete project ' + slug)
        self.assertTrue(os.path.isdir(os.path.join(self.s.root, slug)))
        self.ap.status = 'approved'
        self.assertIn('deleted', self.t.yt_delete_project(slug, request_id=rid))
        self.assertFalse(os.path.exists(os.path.join(self.s.root, slug)))
        self.assertTrue(os.path.isdir(self.s.root))
        self.assertTrue(os.path.isdir(os.path.join(os.path.dirname(self.s.root), 'videotools-trash')))

    def test_project_delete_refused_while_job_active(self):
        slug = self.s.project()
        rid = self.rid(self.t.yt_delete_project(slug))
        self.ap.status = 'approved'
        os.makedirs(os.path.join(self.s.root, 'queue'), exist_ok=True)
        with open(os.path.join(self.s.root, 'queue', '20261218T000000-%s-yt_render.json' % slug), 'w') as f:
            json.dump({'kind': 'yt_render', 'slug': slug}, f)
        self.assertIn('error', self.t.yt_delete_project(slug, request_id=rid))
        self.assertTrue(os.path.isdir(os.path.join(self.s.root, slug)))

    def test_request_id_not_valid_for_other_kind(self):
        slug = self.s.project()
        rid = self.rid(self.t.yt_delete_project(slug))
        self.ap.status = 'approved'
        self.assertIn('error', self.t.delete_file(self.path, request_id=rid))
        self.assertTrue(os.path.exists(self.path))


if __name__ == '__main__':
    unittest.main()
