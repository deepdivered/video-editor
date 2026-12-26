import json, os, shutil, sys, tempfile, threading, time, unittest, urllib.request, urllib.error
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import serve


LOGIN = 'ed@example.com'   # Tailscale serve adds Tailscale-User-Login for tailnet users


def post(port, path, body, ctype='application/json', raw=False, login=LOGIN):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {'Content-Type': ctype}
    if login is not None:
        headers['Tailscale-User-Login'] = login
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), data=data, method='POST',
                                 headers=headers)
    try:
        with urllib.request.urlopen(req) as r:
            return (r.status, json.load(r)) if raw else r.status
    except urllib.error.HTTPError as e:
        return e.code


class ServeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.mkdir(os.path.join(self.root, 'g1'))
        self.lan, self.local = serve.make_servers(self.root, lan=('127.0.0.1', 0), local=('127.0.0.1', 0))
        for s in (self.lan, self.local):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        self.lp, self.xp = self.lan.server_address[1], self.local.server_address[1]

    def tearDown(self):
        for s in (self.lan, self.local):
            s.shutdown(); s.server_close()
        shutil.rmtree(self.root)

    def files(self):
        return sorted(os.listdir(os.path.join(self.root, 'g1')))

    def test_lan_port_refuses_post(self):
        self.assertEqual(post(self.lp, '/g1/answer', {'a': 1}), 405)
        self.assertEqual(self.files(), [])

    def test_local_post_without_tailscale_login_403(self):
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}, login=None), 403)
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}, login=''), 403)
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}, login='   '), 403)
        self.assertEqual(self.files(), [])

    def test_local_post_writes_answer(self):
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}), 200)
        self.assertEqual(self.files(), ['answer.json'])
        d = json.load(open(os.path.join(self.root, 'g1', 'answer.json')))
        self.assertEqual(d['a'], 1)
        self.assertIn('received', d)

    def test_second_post_is_late(self):
        post(self.xp, '/g1/answer', {'a': 1})
        p = os.path.join(self.root, 'g1', 'answer.json')
        before = open(p).read()
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 2}), 200)
        self.assertEqual(open(p).read(), before)
        late = [f for f in self.files() if f.startswith('answer-late-') and f.endswith('.json')]
        self.assertEqual(len(late), 1)
        self.assertEqual(json.load(open(os.path.join(self.root, 'g1', late[0])))['a'], 2)
        self.assertNotIn('.answer.tmp', self.files())

    def test_post_outside_gallery_404(self):
        self.assertEqual(post(self.xp, '/../x/answer', {'a': 1}), 404)
        self.assertEqual(post(self.xp, '/nofolder/answer', {'a': 1}), 404)
        self.assertEqual(post(self.xp, '/g1/other', {'a': 1}), 404)
        self.assertEqual(post(self.xp, '/g1/answer', b'x' * (serve.MAX_BODY + 1)), 413)
        self.assertEqual(post(self.xp, '/g1/answer', b'not json'), 400)
        self.assertEqual(self.files(), [])

    def test_concurrent_posts_one_wins(self):
        codes = []
        def go(n):
            codes.append(post(self.xp, '/g1/answer', {'who': n, 'pad': 'x' * 5000}))
        ts = [threading.Thread(target=go, args=(n,)) for n in (1, 2)]
        [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(codes, [200, 200])
        fs = self.files()
        late = [f for f in fs if f.startswith('answer-late-')]
        self.assertEqual(len(late), 1)
        self.assertEqual(len(fs), 2)
        a = json.load(open(os.path.join(self.root, 'g1', 'answer.json')))
        b = json.load(open(os.path.join(self.root, 'g1', late[0])))
        self.assertEqual({a['who'], b['who']}, {1, 2})

    def test_bad_content_length_400(self):
        import socket
        s = socket.create_connection(('127.0.0.1', self.xp))
        s.sendall(b'POST /g1/answer HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nTailscale-User-Login: ed@example.com\r\nContent-Length: abc\r\n\r\n')
        self.assertIn(b' 400 ', s.recv(200)); s.close()
        self.assertEqual(self.files(), [])

    def test_timeout_set(self):
        self.assertEqual(self.local.RequestHandlerClass.timeout, 30)

    def test_non_json_content_type_415(self):
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}, ctype='text/plain'), 415)
        self.assertEqual(self.files(), [])

    def test_late_reply_flag(self):
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}, raw=True), (200, {'ok': True}))
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 2}, raw=True), (200, {'ok': True, 'late': True}))

    def test_get_works_on_both(self):
        open(os.path.join(self.root, 'g1', 'index.html'), 'w').write('hi')
        for port in (self.lp, self.xp):
            with urllib.request.urlopen('http://127.0.0.1:%d/g1/index.html' % port) as r:
                self.assertEqual(r.read(), b'hi')


class SceneTest(ServeTest):
    """A scene page posts one scene at a time; the last missing scene writes answer.json."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.root, 'g1', 'gallery.json'), 'w') as f:
            json.dump({'id': 'g1', 'scenes': 3, 'frames': []}, f)

    def files(self):
        return sorted(n for n in os.listdir(os.path.join(self.root, 'g1')) if n != 'gallery.json')

    def scene(self, n, render=False, t=None, **kw):
        body = {'question': 'Q', 'scene': n, 'render': render,
                'frames': [{'t': t if t is not None else 10.0 * n, 'choice': 'skip', 'note': '',
                            'dots': []}]}
        return post(self.xp, '/g1/answer', body, **kw)

    def load(self, name):
        with open(os.path.join(self.root, 'g1', name)) as f:
            return json.load(f)

    def test_scenes_combine_on_last_with_its_render_flag(self):
        self.assertEqual(self.scene(2, raw=True), (200, {'ok': True}))
        self.assertEqual(self.scene(1), 200)
        self.assertEqual(self.files(), ['answer-scene-1.json', 'answer-scene-2.json'])  # never early
        self.assertEqual(self.scene(3, render=True), 200)
        a = self.load('answer.json')
        self.assertEqual(a['question'], 'Q')
        self.assertIs(a['render'], True)
        self.assertEqual([f['t'] for f in a['frames']], [10.0, 20.0, 30.0])   # scene order
        self.assertNotIn('scene', a)

    def test_combined_render_false_when_last_post_has_none(self):
        self.scene(3, render=True)            # a render tap on a scene that was not the last
        self.scene(1)
        self.scene(2)
        self.assertIs(self.load('answer.json')['render'], False)

    def test_out_of_range_scene_400(self):
        for n in (0, 4, -1, 'x', True, 1.5, None):
            self.assertEqual(self.scene(n, t=1.0), 400, n)
        self.assertEqual(self.files(), [])
        os.unlink(os.path.join(self.root, 'g1', 'gallery.json'))
        self.assertEqual(self.scene(1), 400)    # no gallery.json: no scene count
        self.assertEqual(self.files(), [])

    def test_repeated_scene_goes_to_late_file(self):
        self.scene(1)
        before = self.load('answer-scene-1.json')
        self.assertEqual(self.scene(1, t=99.0, raw=True), (200, {'ok': True, 'late': True}))
        self.assertEqual(self.load('answer-scene-1.json'), before)
        late = [n for n in self.files() if n.startswith('answer-late-')]
        self.assertEqual(len(late), 1)
        self.assertEqual(self.load(late[0])['frames'][0]['t'], 99.0)
        self.assertNotIn('answer.json', self.files())

    def test_concurrent_last_scenes_one_combined_answer(self):
        # two last-scene posts at once (a double tap): both reach the combine step while
        # answer.json is missing (reading the parts is slowed down to make the race certain)
        with open(os.path.join(self.root, 'g1', 'gallery.json'), 'w') as f:
            json.dump({'id': 'g1', 'scenes': 2, 'frames': []}, f)
        self.scene(1)
        real = serve._read

        def slow(path):
            if 'answer-scene-' in path:
                time.sleep(0.2)
            return real(path)
        codes = []
        with mock.patch.object(serve, '_read', slow):
            ts = [threading.Thread(target=lambda: codes.append(self.scene(2))) for _ in range(2)]
            [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(codes, [200, 200])
        fs = self.files()
        self.assertIn('answer.json', fs)
        late = [n for n in fs if n.startswith('answer-late-')]
        self.assertEqual(len(late), 1)                       # only Ed's repeated scene 2
        self.assertEqual(self.load(late[0]).get('scene'), 2)
        self.assertFalse([n for n in os.listdir(os.path.join(self.root, 'g1'))
                          if n.startswith('.answer-')])      # no temp file left

    def test_post_without_scene_as_before(self):
        self.assertEqual(post(self.xp, '/g1/answer', {'a': 1}), 200)
        self.assertEqual(self.files(), ['answer.json'])


if __name__ == '__main__':
    unittest.main()


def get(port, path, headers=None):
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), b''


class VideoTest(unittest.TestCase):
    """Finished videos in videos/out: /watch/<file> is a player page, /video/<file> streams with Range."""

    def setUp(self):
        self.root, self.vids = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.mkdir(os.path.join(self.vids, 'drafts'))
        with open(os.path.join(self.vids, 'My show - YT.mp4'), 'wb') as f:
            f.write(bytes(range(256)) * 4)
        with open(os.path.join(self.vids, 'drafts', 'p (low-res).mp4'), 'wb') as f:
            f.write(b'abc')
        with open(os.path.join(self.vids, 'notes.txt'), 'w') as f:
            f.write('x')
        outside = os.path.join(self.root, 'secret.mp4')
        open(outside, 'w').close()
        os.symlink(outside, os.path.join(self.vids, 'link.mp4'))
        self.work = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.work, 'projects', 'p1'))
        with open(os.path.join(self.work, 'projects', 'p1', 'try.mp4'), 'wb') as f:
            f.write(b'work')
        self.lan, self.local = serve.make_servers(self.root, lan=('127.0.0.1', 0), local=('127.0.0.1', 0),
                                                  videos={'': self.vids, 'work': self.work})
        for s in (self.lan, self.local):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        self.lp, self.xp = self.lan.server_address[1], self.local.server_address[1]

    def tearDown(self):
        for s in (self.lan, self.local):
            s.shutdown(); s.server_close()
        shutil.rmtree(self.root); shutil.rmtree(self.vids); shutil.rmtree(self.work)

    def test_watch_page_plays_the_file(self):
        code, h, body = get(self.xp, '/watch/My%20show%20-%20YT.mp4')
        self.assertEqual(code, 200)
        self.assertIn('text/html', h['Content-Type'])
        self.assertIn(b'<video', body)
        self.assertIn(b'src="/video/My%20show%20-%20YT.mp4"', body)

    def test_video_streams_whole_and_ranges(self):
        code, h, body = get(self.xp, '/video/My%20show%20-%20YT.mp4')
        self.assertEqual((code, h['Content-Type'], len(body), h['Accept-Ranges']), (200, 'video/mp4', 1024, 'bytes'))
        code, h, body = get(self.xp, '/video/My%20show%20-%20YT.mp4', {'Range': 'bytes=10-19'})
        self.assertEqual((code, body, h['Content-Range']), (206, bytes(range(10, 20)), 'bytes 10-19/1024'))
        code, h, body = get(self.xp, '/video/My%20show%20-%20YT.mp4', {'Range': 'bytes=1000-'})
        self.assertEqual((code, len(body), h['Content-Range']), (206, 24, 'bytes 1000-1023/1024'))
        code, _, _ = get(self.xp, '/video/My%20show%20-%20YT.mp4', {'Range': 'bytes=5000-'})
        self.assertEqual(code, 416)

    def test_drafts_subfolder_and_lan_port(self):
        self.assertEqual(get(self.xp, '/video/drafts/p%20(low-res).mp4')[2], b'abc')
        self.assertEqual(get(self.lp, '/watch/drafts/p%20(low-res).mp4')[0], 200)

    def test_refuses_outside_and_non_video(self):
        for p in ('/video/notes.txt', '/video/link.mp4', '/video/../x.mp4', '/video/%2e%2e/secret.mp4',
                  '/watch/missing.mp4', '/video/'):
            self.assertEqual(get(self.xp, p)[0], 404, p)

    def test_working_folder_under_its_name(self):
        self.assertEqual(get(self.xp, '/video/work/projects/p1/try.mp4')[2], b'work')
        self.assertEqual(get(self.xp, '/watch/work/projects/p1/try.mp4')[0], 200)
        self.assertEqual(get(self.xp, '/video/work/../My%20show%20-%20YT.mp4')[0], 404)

    def test_galleries_still_served(self):
        os.mkdir(os.path.join(self.root, 'g1'))
        with open(os.path.join(self.root, 'g1', 'index.html'), 'w') as f:
            f.write('hi')
        self.assertEqual(get(self.xp, '/g1/index.html')[2], b'hi')
