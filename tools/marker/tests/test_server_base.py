import os, json, tempfile, unittest, urllib.parse
from helpers import start, req

class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.base, self.srv = start(self.root)
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()
    def put(self, rel, data=b'0123456789'):
        p = os.path.join(self.root, rel)
        with open(p, 'wb') as f: f.write(data)
        return p

    def test_list_includes_out_and_prev(self):
        self.put('videos/out/a.mp4'); self.put('work/zz_music/previews/b.mp4')
        L = json.loads(req(self.base + '/api/list')[2])
        ids = [x['id'] for x in L]
        self.assertIn('out/a.mp4', ids); self.assertIn('prev/b.mp4', ids)

    def test_api_list_skips_non_mp4(self):
        self.put('videos/out/a.txt')
        L = json.loads(req(self.base + '/api/list')[2])
        self.assertEqual([x for x in L if x['name'] == 'a.txt'], [])

    def test_list_excludes_in_folder(self):
        self.put('videos/in/raw.mp4')
        L = json.loads(req(self.base + '/api/list')[2])
        self.assertEqual([x for x in L if x['name'] == 'raw.mp4'], [])

    def test_marks_roundtrip_prev_id(self):
        fid = urllib.parse.quote('prev_K4 NO BOXES with v10 clock.mp4')
        body = {'file': 'prev/K4 NO BOXES with v10 clock.mp4', 'marks': [{'mode': 'C', 'start': 1, 'end': 2}]}
        self.assertEqual(req(self.base + '/api/marks?file=' + fid, body, {'Content-Type': 'application/json'})[0], 200)
        got = json.loads(req(self.base + '/api/marks?file=' + fid)[2])
        self.assertEqual(got, body)

    def post_raw(self, path, body, hdr):
        return req(self.base + path, json.dumps(body).encode(), hdr, 'POST')

    def test_marks_post_refuses_non_json_and_writes_nothing(self):
        fid = urllib.parse.quote('prev_x.mp4')
        s = self.post_raw('/api/marks?file=' + fid, {'marks': [{'mode': 'C'}]}, {'Content-Type': 'text/plain'})[0]
        self.assertEqual(s, 415)
        self.assertEqual(json.loads(req(self.base + '/api/marks?file=' + fid)[2]), {'marks': []})

    def test_marks_and_style_post_refuse_cross_site(self):
        J = {'Content-Type': 'application/json'}
        for h in ({'Sec-Fetch-Site': 'cross-site'}, {'Sec-Fetch-Site': 'same-site'}, {'Origin': 'http://evil.example'}):
            self.assertEqual(self.post_raw('/api/marks?file=prev_x.mp4', {'marks': []}, dict(J, **h))[0], 403, h)
            self.assertEqual(self.post_raw('/api/style', {'cell': 9}, dict(J, **h))[0], 403, h)

    def test_marks_post_same_origin_lan_ok(self):
        host = urllib.parse.urlparse(self.base).netloc
        h = {'Content-Type': 'application/json', 'Origin': 'http://' + host, 'Sec-Fetch-Site': 'same-origin'}
        self.assertEqual(self.post_raw('/api/marks?file=prev_x.mp4', {'marks': []}, h)[0], 200)

    def test_style_roundtrip(self):
        st = {'effect': 'mb', 'cell': 69}
        req(self.base + '/api/style', st, {'Content-Type': 'application/json'})
        self.assertEqual(json.loads(req(self.base + '/api/style')[2]), st)

    def test_video_range_206(self):
        self.put('videos/out/a.mp4')
        code, h, body = req(self.base + '/v/out/a.mp4', headers={'Range': 'bytes=2-5'})
        self.assertEqual(code, 206); self.assertEqual(body, b'2345')
        self.assertEqual(h['Content-Range'], 'bytes 2-5/10')

if __name__ == '__main__':
    unittest.main()
