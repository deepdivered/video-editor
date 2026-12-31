"""Secret-path gate, secret loading, MCP calls over HTTP."""
import io
import json
import os
import tempfile
import unittest

import helpers
from starlette.testclient import TestClient
from videotools import server

H = {'Accept': 'application/json, text/event-stream', 'Content-Type': 'application/json'}


def rpc(client, path, method, params=None, id=1):
    return client.post(path, headers=H, content=json.dumps({'jsonrpc': '2.0', 'id': id, 'method': method,
                                                              'params': params or {}}))


class Gate(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        self.app = server.make_app(helpers.SECRET, self.s.tools)
        self.c = TestClient(self.app, base_url='http://127.0.0.1:8795')
        self.c.__enter__()
        self.addCleanup(self.c.__exit__, None, None, None)
        self.path = '/%s/mcp' % helpers.SECRET

    def test_404_everywhere_else_without_body(self):
        for method, p in (('GET', '/'), ('POST', '/'), ('GET', '/mcp'), ('POST', '/mcp'), ('GET', '/mcp/'),
                          ('POST', '/wrong%s/mcp' % helpers.SECRET[:10]), ('POST', '/%sx/mcp' % helpers.SECRET),
                          ('POST', '/%s/mcp/' % helpers.SECRET), ('POST', '/%s' % helpers.SECRET),
                          ('POST', '//mcp'), ('POST', '/' + helpers.SECRET[:-1] + 'X/mcp'), ('GET', '/sse'),
                          ('DELETE', '/'), ('OPTIONS', '/'), ('GET', '/%s/' % helpers.SECRET),
                          ('GET', '/.well-known/oauth-authorization-server')):
            r = self.c.request(method, p, headers=H, content=b'{}')
            self.assertEqual(r.status_code, 404, (method, p))
            self.assertEqual(r.content, b'', (method, p))

    def test_right_path_answers(self):
        r = rpc(self.c, self.path, 'initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                                  'clientInfo': {'name': 't', 'version': '1'}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['result']['serverInfo']['name'], 'videotools')

    def test_tools_list_and_call(self):
        r = rpc(self.c, self.path, 'tools/list')
        names = {t['name'] for t in r.json()['result']['tools']}
        self.assertEqual(names, {'yt_list', 'yt_show', 'yt_start', 'yt_add', 'yt_notes', 'yt_set', 'yt_drop', 'yt_cover',
                                 'yt_continue', 'yt_process_notes', 'yt_preview', 'yt_retry', 'yt_render', 'job_status',
                                 'yt_delete_project', 'delete_file', 'movie_files', 'movie_list', 'movie_show',
                         'movie_start', 'movie_notes', 'movie_add_marks', 'movie_gallery', 'movie_render',
                         'movie_retry', 'video_link', 'files', 'free_find', 'free_get', 'upload_link',
                                 'yt_embed_cover', 'quick_edit', 'quick_join', 'quick_sound', 'quick_clean', 'quick_status', 'yt_recordings', 'yt_presets', 'yt_undo', 'yt_look', 'movie_change_mark', 'movie_delete_mark',
                                 'movie_undo', 'sound_split'})
        slug = self.s.project()
        r = rpc(self.c, self.path, 'tools/call', {'name': 'yt_list', 'arguments': {}})
        self.assertIn(slug, r.json()['result']['content'][0]['text'])
        r = rpc(self.c, self.path, 'tools/call', {'name': 'yt_add', 'arguments': {
            'slug': slug, 'kind': 'text', 'start_word': 0, 'end_word': 1, 'params': {'text': 'Hi'}}})
        self.assertIn('added', r.json()['result']['content'][0]['text'])
        r = rpc(self.c, self.path, 'tools/call', {'name': 'yt_render', 'arguments': {'slug': 'nope'}})
        self.assertTrue(r.json()['result']['content'][0]['text'].startswith('error'))

    def test_foreign_host_rejected(self):
        r = self.c.post(self.path, headers=dict(H, Host='evil.example'), content=b'{}')
        self.assertNotEqual(r.status_code, 200)


class Secret(unittest.TestCase):
    def write(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = os.path.join(d.name, 'videotools.path')
        with open(p, "w") as f:
            f.write(text)
        return p

    def test_good(self):
        self.assertEqual(server.load_secret(self.write(helpers.SECRET + '\n')), helpers.SECRET)

    def test_bad_secrets_refuse_to_start(self):
        for text in ('', '\n', 'short', 'x' * 31, ('a/b' * 20), ('a b' * 20), 'a' * 32 + '\nb', 'é' * 40):
            with self.assertRaises(SystemExit, msg=repr(text)) as cm:
                server.load_secret(self.write(text))
            self.assertNotIn(text.strip() or 'zzz', str(cm.exception) if text.strip() else 'x')

    def test_missing_env_or_file(self):
        with self.assertRaises(SystemExit):
            server.load_secret(None)
        with self.assertRaises(SystemExit):
            server.load_secret('/nonexistent/videotools.path')

    def test_empty_secret_app_never_built(self):
        with self.assertRaises(ValueError):
            server.make_app('', None)
        with self.assertRaises(ValueError):
            server.make_app('short', None)

    def test_secret_not_in_exit_message(self):
        try:
            server.load_secret(self.write('bad/secret' * 5))
        except SystemExit as e:
            self.assertNotIn('bad/secret', str(e))


if __name__ == '__main__':
    unittest.main()
