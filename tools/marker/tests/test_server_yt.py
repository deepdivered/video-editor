"""YouTube pre-run page routes (Task 7): GET /yt, the script template, POST /api/yt/*."""
import json, os, sys, tempfile, unittest
from helpers import start, req

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # tools/
from youtube import edit, presets  # noqa: E402

TS = {'Tailscale-User-Login': 'ed@example.com', 'Host': 'testhost'}


class YT(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        self.base, self.srv = start(self.root)
        import projects
        self.projects = projects
        self.PROJ = os.path.join(self.root, 'work', 'projects')
        os.makedirs(os.path.join(self.root, 'library', 'intro'))
        open(os.path.join(self.root, 'library', 'intro', 'open.mp4'), 'wb').close()
        self.slug = edit.new_project(self.PROJ, 'My Talk', 'My Talk.mp4', {})

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()

    def post(self, path, body, hdr=TS):
        return req(self.base + path, body, dict({'Content-Type': 'application/json'}, **hdr), 'POST')

    def queue(self):
        d = os.path.join(self.PROJ, 'queue')
        return sorted(n for n in os.listdir(d) if n.endswith('.json')) if os.path.isdir(d) else []

    def go(self, **kw):
        b = {'slug': self.slug, 'title': 'My Talk', 'script': 'Hello [image a, right] there',
             'options': {'lucky': True, 'intro': 'intro/open.mp4', 'music': 'free'}, 'preset': None}
        b.update(kw)
        return b

    def test_page_and_template(self):
        s, h, b = req(self.base + '/yt')
        self.assertEqual(s, 200)
        self.assertTrue(h['Content-Type'].startswith('text/html'))
        page = b.decode()
        self.assertIn('START A YOUTUBE EDIT', page)
        self.assertIn('data-slug="%s"' % self.slug, page)
        self.assertIn('intro/open.mp4', page)
        s, h, b = req(self.base + '/yt/script-template.txt')
        self.assertEqual(s, 200)
        self.assertTrue(h['Content-Type'].startswith('text/plain'))
        self.assertIn('attachment', h['Content-Disposition'])
        self.assertIn('[image', b.decode())

    def test_start_queues_with_options(self):
        s, _, b = self.post('/api/yt/start', self.go())
        self.assertEqual(s, 200, b)
        self.assertEqual(json.loads(b), {'ok': True, 'slug': self.slug})
        q = self.queue()
        self.assertEqual(len(q), 1)
        self.assertTrue(q[0].endswith('-%s-yt_start.json' % self.slug))
        o = edit.load(self.PROJ, self.slug)['options']
        self.assertEqual((o['lucky'], o['intro'], o['music'], o['cut_silence']), (True, 'intro/open.mp4', 'free', True))
        self.assertEqual(self.projects.load(self.PROJ, self.slug)['job']['state'], 'queued')
        s, _, b = self.post('/api/yt/start', self.go())          # Go again: refused, nothing more queued
        self.assertEqual(s, 409, b)
        self.assertEqual(len(self.queue()), 1)

    def test_start_refuses_folder_of_clips(self):
        ed = edit.load(self.PROJ, self.slug)
        ed['clips'] = ['a.mp4', 'b.mp4']
        edit.save(self.PROJ, self.slug, ed, ed['rev'])
        s, _, b = self.post('/api/yt/start', self.go())
        self.assertEqual(s, 409, b)
        self.assertIn('join them into one file for now', json.loads(b)['error'])
        self.assertEqual(self.queue(), [])

    def test_start_bad_body(self):
        for body in (self.go(options={'broll': 'all'}), self.go(slug='nope'), self.go(title=''), [1]):
            s, _, b = self.post('/api/yt/start', body)
            self.assertIn(s, (400, 404), (body, b))
        self.assertEqual(self.queue(), [])

    def test_start_untrusted_refused(self):
        s, _, b = self.post('/api/yt/start', self.go(), {'Host': 'testhost'})     # LAN: no Tailscale login
        self.assertEqual(s, 403)
        self.assertIn('Tailscale', json.loads(b)['error'])
        s, _, _ = self.post('/api/yt/start', self.go(), dict(TS, Origin='https://evil.example'))
        self.assertEqual(s, 403)
        s, _, _ = self.post('/api/yt/start', self.go(), dict(TS, **{'Sec-Fetch-Site': 'cross-site'}))
        self.assertEqual(s, 403)
        s, _, _ = req(self.base + '/api/yt/start', json.dumps(self.go()).encode(),
                      dict(TS, **{'Content-Type': 'text/plain'}), 'POST')
        self.assertEqual(s, 415)
        for p in ('/api/yt/continue', '/api/yt/preset'):
            self.assertEqual(self.post(p, {'slug': self.slug}, {'Host': 'testhost'})[0], 403)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.projects.load(self.PROJ, self.slug)['job']['state'], 'new')

    def test_continue_button_queues_continue(self):
        s, _, _ = self.post('/api/yt/continue', {'slug': self.slug})
        self.assertEqual(s, 409)                                   # not waiting yet
        self.projects.job_update(self.PROJ, self.slug, state='waiting')
        s, _, b = self.post('/api/yt/continue', {'slug': self.slug})
        self.assertEqual(s, 200, b)
        self.assertTrue(self.queue()[0].endswith('-%s-yt_continue.json' % self.slug))
        self.assertEqual(self.projects.load(self.PROJ, self.slug)['job']['state'], 'queued')
        self.assertEqual(self.post('/api/yt/continue', {'slug': '../x'})[0], 404)

    def test_retry_button_requeues_failed_job(self):
        fd = os.path.join(self.PROJ, 'queue', 'failed')
        os.makedirs(fd)
        name = '20261218T000000-%s-yt_continue.json' % self.slug
        with open(os.path.join(fd, name), 'w') as f:
            json.dump({'kind': 'yt_continue', 'slug': self.slug}, f)
        self.projects.job_update(self.PROJ, self.slug, state='needs you', request=name)
        s, _, b = req(self.base + '/yt')
        self.assertIn('class=retry data-slug="%s"' % self.slug, b.decode())
        self.assertEqual(self.post('/api/yt/retry', {'slug': self.slug}, {'Host': 'testhost'})[0], 403)  # LAN
        self.assertEqual(self.post('/api/yt/retry', {'slug': self.slug}, dict(TS, Origin='https://evil.example'))[0], 403)
        self.assertEqual(self.queue(), [])
        s, _, b = self.post('/api/yt/retry', {'slug': self.slug})
        self.assertEqual(s, 200, b)
        self.assertEqual(self.queue(), [name])
        self.assertEqual(self.projects.load(self.PROJ, self.slug)['job']['state'], 'queued')
        self.assertEqual(self.post('/api/yt/retry', {'slug': self.slug})[0], 409)          # already queued
        self.assertEqual(self.post('/api/yt/retry', {'slug': '../x'})[0], 404)

    def test_movie_jobs_refuse_youtube_projects(self):
        """Final review Minor 1: the movie render / notes / gallery queues never take a YouTube project."""
        P = self.projects
        P.job_update(self.PROJ, self.slug, state='ready')
        rev = P.load(self.PROJ, self.slug).get('rev', 0)
        with self.assertRaises(P.RenderRefused) as e:
            P.queue_render(self.PROJ, self.slug, rev, lambda proj: [])
        self.assertIn('YouTube', e.exception.body['error'])
        with self.assertRaises(P.RenderRefused):
            P.queue_gallery(self.PROJ, self.slug)
        with self.assertRaises(P.JobRefused):
            P.queue_notes(self.PROJ, self.slug)
        self.assertEqual(self.queue(), [])

    def test_preset_buttons(self):
        p = {'options': {'lucky': False, 'trim_ends': True}, 'start_words': 'welcome', 'end_words': 'bye'}
        s, _, b = self.post('/api/yt/preset', {'name': 'Fireside', 'preset': p})
        self.assertEqual(s, 200, b)
        got = presets.load(self.PROJ)['Fireside']
        self.assertTrue(got['options']['trim_ends'])
        self.assertEqual(got['start_words'], 'welcome')
        self.assertEqual(self.post('/api/yt/preset', {'name': 'X', 'preset': {'options': {'broll': 'all'}}})[0], 400)
        self.assertEqual(self.post('/api/yt/preset', {'name': '', 'preset': p})[0], 400)
        s, _, _ = self.post('/api/yt/preset', {'name': 'Fireside', 'delete': True})
        self.assertEqual(s, 200)
        self.assertEqual(presets.load(self.PROJ), {})

    def test_youtube_host_is_its_own_app(self):
        H = {'Host': 'youtube.example.ts.net'}
        s, h, b = req(self.base + '/', headers=H)
        self.assertEqual(s, 200)
        page = b.decode()
        self.assertIn('START A YOUTUBE EDIT', page)
        self.assertIn('<link rel="manifest" href="/manifest.json">', page)
        s, h, b = req(self.base + '/manifest.json', headers=H)
        self.assertEqual(s, 200)
        m = json.loads(b)
        self.assertEqual((m['name'], m['short_name'], m['start_url'], m['scope']), ('YouTube editor', 'YouTube', '/', '/'))
        for icon in m['icons']:
            s, h, b = req(self.base + icon['src'], headers=H)
            self.assertEqual(s, 200, icon)
            self.assertEqual(h['Content-Type'], 'image/png')
            self.assertTrue(b.startswith(b'\x89PNG'))
            w = int.from_bytes(b[16:20], 'big')
            self.assertEqual('%dx%d' % (w, w), icon['sizes'])
        mark = json.loads(req(self.base + '/manifest.json', headers={'Host': 'marker.example.ts.net'})[2])
        self.assertNotEqual({i['src'] for i in m['icons']}, {i['src'] for i in mark['icons']})
        s, _, b = req(self.base + '/yt', headers=H)                  # /yt still works there
        self.assertEqual(s, 200)

    def test_other_hosts_keep_the_mark_tool(self):
        for host in ('marker.example.ts.net', 'testhost', '192.168.1.50:8797'):
            H = {'Host': host}
            s, _, b = req(self.base + '/', headers=H)
            self.assertEqual(s, 200)
            self.assertIn('<title>Mark tool</title>', b.decode())
            self.assertEqual(json.loads(req(self.base + '/manifest.json', headers=H)[2])['name'], 'Mark tool')
            page = req(self.base + '/yt', headers=H)[2].decode()
            self.assertIn('START A YOUTUBE EDIT', page)
            self.assertNotIn('rel="manifest"', page)                  # never installs the mark tool's app as YouTube

    def test_service_worker_caches_no_app_shell(self):
        for host in ('youtube.example.ts.net', 'marker.example.ts.net'):
            s, _, b = req(self.base + '/sw.js', headers={'Host': host})
            self.assertEqual(s, 200)
            self.assertNotIn(b'caches', b)                            # pass-through: nothing cached per host
        page = req(self.base + '/', headers={'Host': 'youtube.example.ts.net'})[2].decode()
        self.assertIn("serviceWorker.register('/sw.js')", page)

    def test_youtube_host_posts(self):
        H = dict(TS, Host='youtube.example.ts.net')
        import server
        server.HOSTS[:] = ['testhost', 'youtube.example.ts.net']   # deploy: MARK_HOSTS lists both names
        s, _, b = self.post('/api/yt/start', self.go(), dict(H, Origin='https://youtube.example.ts.net'))
        self.assertEqual(s, 200, b)

    def test_movie_list_unaffected(self):
        s, _, b = req(self.base + '/api/list')
        self.assertEqual(s, 200)
        self.assertFalse(any(x['id'] == 'proj/' + self.slug for x in json.loads(b)))


if __name__ == '__main__':
    unittest.main()
