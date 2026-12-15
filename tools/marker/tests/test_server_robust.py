import os, json, shutil, socket, tempfile, unittest
from helpers import start, req


class Robust(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        self.base, self.srv = start(self.root)
        self.W = os.path.join(self.root, 'work')

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()

    # M4: /api/style keeps only known keys with sane values
    def test_style_post_cleans_values(self):
        s = req(self.base + '/api/style', {'effect': 'k', 'cell': 'big', 'darken': 5, 'sigma': 9, 'evil': 1})[0]
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(req(self.base + '/api/style')[2]), {'effect': 'k', 'sigma': 9.0})

    def test_style_post_non_object_400(self):
        self.assertEqual(req(self.base + '/api/style', ['x'])[0], 400)
        self.assertEqual(req(self.base + '/api/style', b'not json')[0], 400)

    # M5: writes go through a temp file and replace
    def test_marks_write_is_atomic_replace(self):
        f = os.path.join(self.W, 'marks', 'prev_a.mp4.json')
        req(self.base + '/api/marks?file=prev_a.mp4', {'marks': [1]})
        ino = os.stat(f).st_ino
        req(self.base + '/api/marks?file=prev_a.mp4', {'marks': [2]})
        self.assertNotEqual(os.stat(f).st_ino, ino)
        self.assertEqual(json.load(open(f)), {'marks': [2]})
        self.assertEqual([n for n in os.listdir(os.path.dirname(f)) if n.endswith('.tmp')], [])

    def test_marks_bad_json_400_and_file_kept(self):
        req(self.base + '/api/marks?file=prev_a.mp4', {'marks': [1]})
        self.assertEqual(req(self.base + '/api/marks?file=prev_a.mp4', b'{broken')[0], 400)
        self.assertEqual(json.loads(req(self.base + '/api/marks?file=prev_a.mp4')[2]), {'marks': [1]})

    # M11: one bad project or a missing folder does not break the list
    def test_list_survives_bad_project_and_missing_root(self):
        d = os.path.join(self.W, 'projects', 'bad'); os.makedirs(d)
        json.dump({'title': 5, 'job': None}, open(os.path.join(d, 'project.json'), 'w'))
        shutil.rmtree(os.path.join(self.W, 'zz_music', 'previews'))
        open(os.path.join(self.root, 'videos', 'out', 'a.mp4'), 'wb').write(b'x')
        s, _, b = req(self.base + '/api/list')
        self.assertEqual(s, 200)
        ids = [x['id'] for x in json.loads(b)]
        self.assertIn('out/a.mp4', ids); self.assertIn('proj/bad', ids)

    # M12
    def test_hit_bad_t_400(self):
        for t in ('abc', 'nan', 'inf', '1e999'):
            self.assertEqual(req(self.base + '/api/hit?t=' + t)[0], 400, t)

    # M13: body size bounded, negative length refused (no hang)
    def raw_post(self, path, length, body=b''):
        host, port = self.base.split('//')[1].split(':')
        s = socket.create_connection((host, int(port)), timeout=5)
        s.sendall(('POST %s HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: %s\r\n\r\n' % (path, length)).encode() + body)
        r = s.recv(200); s.close(); return int(r.split()[1])

    def test_negative_length_400(self):
        for p in ('/api/marks?file=prev_a.mp4', '/api/style'):
            self.assertEqual(self.raw_post(p, -1), 400, p)

    def test_huge_length_413(self):
        for p in ('/api/marks?file=prev_a.mp4', '/api/style'):
            self.assertEqual(self.raw_post(p, 10**9), 413, p)


if __name__ == '__main__':
    unittest.main()
