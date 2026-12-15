import os, json, copy, tempfile, unittest
from helpers import start, req

TS = {'Tailscale-User-Login': 'ed@example.com'}

class Fake:
    def __init__(self, addr, hdr):
        self.connection = self; self.headers = hdr; self.addr = addr
    def getsockname(self): return (self.addr, 8797)

class Jobs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        self.base, self.srv = start(self.root)
        import projects, server
        self.projects, self.server = projects, server
        self.PROJ = os.path.join(self.root, 'work', 'projects')
        for n in ('Movie One [1080p].mkv', 'b.MP4', 'c.m4v', 'notes.txt'):
            with open(os.path.join(self.root, 'videos', 'in', n), 'wb') as f: f.write(b'x')
        with open(os.path.join(os.path.dirname(projects.__file__), 'filters.json')) as f: self.defaults = json.load(f)
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()
    def post(self, path, body, hdr=TS):
        return req(self.base + path, body, dict(hdr, **{'Content-Type': 'application/json'}) if hdr else None, 'POST')
    def rj(self, p):
        with open(p) as f: return json.load(f)
    def queue(self):
        d = os.path.join(self.PROJ, 'queue'); return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_filters_defaults_match_ed_rule(self):
        s, _, b = req(self.base + '/api/filters'); d = json.loads(b)
        self.assertEqual(s, 200)
        w = {k: v for c in d['defaults']['words'].values() for k, v in c['words'].items()}
        for k in ('fuck', 'shit', 'bitch', 'ass'): self.assertTrue(w[k], k)
        for k in ('dick', 'pussy', 'hell', 'damn', 'goddamn', 'slut', 'queer', 'balls'): self.assertFalse(w[k], k)
        self.assertEqual(d['defaults']['scenes']['sex_heard']['value'], 'mute')
        self.assertEqual([d['defaults']['scenes'][k]['value'] for k in ('nudity', 'sex_seen', 'hot_heavy')], ['cut'] * 3)
        m = d['defaults']['music']; self.assertFalse(m['change_music']); self.assertFalse(m['no_repeats']); self.assertEqual(m['folder'], 'music')
        self.assertEqual(d['profile'], d['defaults'])
        self.assertEqual(sorted(d['movies']), ['Movie One [1080p].mkv', 'b.MP4', 'c.m4v'])
        self.assertEqual(d['music_folders'], ['music'])

    def test_profile_validation_rejects_bad_scene_value(self):
        bad = copy.deepcopy(self.defaults); bad['scenes']['sex_seen']['value'] = 'mute'  # not in its choices
        with self.assertRaises(ValueError): self.projects.save_profile(self.PROJ, bad)
        self.assertFalse(os.path.exists(os.path.join(self.PROJ, 'filter_profile.json')))
        self.assertEqual(self.post('/api/filters', bad)[0], 400)
        for mut in (lambda p: p['words'].pop('mild'), lambda p: p['words']['mild']['words'].update(hell='yes'),
                    lambda p: p['scenes'].pop('nudity'), lambda p: p['music'].update(change_music=1),
                    lambda p: p['words'].update(extra={'label': 'x', 'words': {}}),
                    lambda p: p['music'].update(folder='../etc')):
            b = copy.deepcopy(self.defaults); mut(b)
            self.assertEqual(self.post('/api/filters', b)[0], 400)

    def test_profile_save_roundtrip_and_new_word(self):
        p = copy.deepcopy(self.defaults); p['words']['mild']['words']['hell'] = True
        p['words']['slurs']['words']['newword'] = False; p['scenes']['nudity']['value'] = 'blur'
        s, _, b = self.post('/api/filters', p); self.assertEqual(s, 200, b)
        d = json.loads(req(self.base + '/api/filters')[2])
        self.assertTrue(d['profile']['words']['mild']['words']['hell'])
        self.assertIn('newword', d['profile']['words']['slurs']['words'])
        self.assertEqual(d['profile']['scenes']['nudity']['value'], 'blur')
        self.assertFalse(d['defaults']['words']['mild']['words']['hell'])
        f = os.path.join(self.PROJ, 'filter_profile.json'); self.assertEqual(os.stat(f).st_mode & 0o777, 0o664)

    def test_job_creates_project_and_queue(self):
        import shutil; shutil.rmtree(os.path.join(self.PROJ, 'queue'))  # helper tree made it; let the code create it
        prof = copy.deepcopy(self.defaults); prof['words']['mild']['words']['damn'] = True
        s, _, b = self.post('/api/job', {'movie': 'Movie One [1080p].mkv', 'filters': prof})
        self.assertEqual(s, 200, b); d = json.loads(b); self.assertTrue(d['ok'])
        P = self.projects.load(self.PROJ, d['slug'])
        self.assertEqual(P['source']['file'], '/videos/in/Movie One [1080p].mkv')
        self.assertTrue(P['filters']['words']['mild']['words']['damn'])
        q = self.queue(); self.assertEqual(len(q), 1)
        self.assertTrue(q[0].endswith('-%s-clean.json' % d['slug']))
        j = self.rj(os.path.join(self.PROJ, 'queue', q[0]))
        self.assertEqual((j['kind'], j['slug'], j['movie']), ('clean', d['slug'], 'Movie One [1080p].mkv'))
        self.assertIn('made_at', j)
        self.assertEqual(os.stat(os.path.join(self.PROJ, 'queue', q[0])).st_mode & 0o777, 0o664)
        self.assertEqual(os.stat(os.path.join(self.PROJ, 'queue')).st_mode & 0o7777, 0o2775)
        self.assertEqual(os.stat(os.path.join(self.PROJ, d['slug'])).st_mode & 0o7777, 0o2775)
        self.assertTrue(json.loads(req(self.base + '/api/filters')[2])['profile']['words']['mild']['words']['damn'])

    def test_queue_dir_created_when_missing(self):
        import shutil; shutil.rmtree(os.path.join(self.PROJ, 'queue'))
        self.assertEqual(self.post('/api/job', {'movie': 'b.MP4', 'filters': self.defaults})[0], 200)
        self.assertEqual(len(self.queue()), 1)

    def test_job_refused_from_lan_even_with_header(self):
        self.assertFalse(self.server.trusted(Fake('192.168.1.111', TS)))
        self.assertFalse(self.server.trusted(Fake('100.125.227.15', {'Tailscale-User-Login': 'x', 'X-Forwarded-For': '127.0.0.1'})))
        self.assertTrue(self.server.trusted(Fake('127.0.0.1', TS)))
        self.assertFalse(self.server.trusted(Fake('127.0.0.1', {'Tailscale-User-Login': ''})))
        self.assertFalse(self.server.trusted(Fake('127.0.0.1', {})))

    def test_job_refused_without_header(self):
        for path, body in (('/api/job', {'movie': 'b.MP4', 'filters': self.defaults}), ('/api/filters', self.defaults),
                           ('/api/notes-job?slug=x', {})):
            for hdr in (None, {'Tailscale-User-Login': ''}):
                s, _, b = self.post(path, body, hdr)
                self.assertEqual(s, 403); self.assertEqual(json.loads(b), {'error': 'Use the Tailscale address to start jobs'})
        self.assertEqual(self.queue(), []); self.assertEqual(self.projects.list_projects(self.PROJ), [])

    def test_job_rejects_traversal(self):
        for m in ('../x.mkv', '', None, 5, ['b.MP4'], 'notes.txt', 'nope.mkv', '/etc/passwd', 'sub/../b.MP4', 'b.mp4', 'b.MP4/'):
            s, _, b = self.post('/api/job', {'movie': m, 'filters': self.defaults}); self.assertEqual(s, 400, m)
        os.makedirs(os.path.join(self.root, 'videos', 'in', 'dir.mkv'))
        self.assertEqual(self.post('/api/job', {'movie': 'dir.mkv', 'filters': self.defaults})[0], 400)
        self.assertEqual(self.post('/api/job', {'movie': 'b.MP4', 'filters': 'x'})[0], 400)
        self.assertEqual(self.post('/api/job', b'not json')[0], 400)
        self.assertEqual(self.post('/api/job', [1])[0], 400)
        self.assertEqual(self.queue(), []); self.assertEqual(self.projects.list_projects(self.PROJ), [])

    def test_notes_job_queues(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        s, _, b = self.post('/api/notes-job?slug=' + slug, {}); self.assertEqual(s, 200, b)
        self.assertEqual(json.loads(b)['ok'], True)
        q = [x for x in self.queue() if x.endswith('-notes.json')]; self.assertEqual(len(q), 1)
        j = self.rj(os.path.join(self.PROJ, 'queue', q[0])); self.assertEqual((j['kind'], j['slug']), ('notes', slug))
        P = self.projects.load(self.PROJ, slug)
        self.assertEqual(P['job']['state'], 'notes queued'); self.assertEqual(P['rev'], 1)
        for bad in ('nope', '../x', '', 'A%20B'):
            self.assertIn(self.post('/api/notes-job?slug=' + bad, {})[0], (400, 404))
        self.assertEqual(len([x for x in self.queue() if x.endswith('-notes.json')]), 1)

class Units(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        import projects; self.projects = projects
    def tearDown(self): self.tmp.cleanup()
    def test_music_folders_lists_subfolders(self):
        lib = os.path.join(self.root, 'lib')
        self.assertEqual(self.projects.music_folders(lib), ['music'])
        for d in ('music/b-calm', 'music/a-epic', 'music/.hidden', 'other/x'): os.makedirs(os.path.join(lib, d))
        with open(os.path.join(lib, 'music', 'file.mp3'), 'w'): pass
        self.assertEqual(self.projects.music_folders(lib), ['music', 'music/a-epic', 'music/b-calm'])
    def test_queue_request_rejects_bad_input_and_collisions(self):
        q = self.projects.queue_request
        with self.assertRaises(ValueError): q(self.root, 'other', 'abc', {})
        with self.assertRaises(ValueError): q(self.root, 'notes', '../abc', {})
        a = q(self.root, 'notes', 'abc', {}); b = q(self.root, 'notes', 'abc', {})
        self.assertNotEqual(a, b); self.assertTrue(os.path.isfile(a) and os.path.isfile(b))
        self.assertEqual([x for x in os.listdir(os.path.join(self.root, 'queue')) if x.startswith('.')], [])
    def test_load_profile_falls_back_on_corrupt_file(self):
        with open(os.path.join(self.root, 'filter_profile.json'), 'w') as f: f.write('{bad')
        self.assertEqual(self.projects.load_profile(self.root)['scenes']['sex_heard']['value'], 'mute')

if __name__ == '__main__': unittest.main()
