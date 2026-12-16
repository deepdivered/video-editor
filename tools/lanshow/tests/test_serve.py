import json, os, shutil, sys, tempfile, threading, unittest, urllib.request, urllib.error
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
        self.assertEqual(post(self.xp, '/g1/answer', b'x' * 65537), 413)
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


if __name__ == '__main__':
    unittest.main()
