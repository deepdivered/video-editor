import json, os, shutil, sys, tempfile, threading, unittest, urllib.request, urllib.error
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import serve


def post(port, path, body):
    data = body if isinstance(body, bytes) else json.dumps(body).encode()
    req = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path), data=data, method='POST',
                                 headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status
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

    def test_get_works_on_both(self):
        open(os.path.join(self.root, 'g1', 'index.html'), 'w').write('hi')
        for port in (self.lp, self.xp):
            with urllib.request.urlopen('http://127.0.0.1:%d/g1/index.html' % port) as r:
                self.assertEqual(r.read(), b'hi')


if __name__ == '__main__':
    unittest.main()
