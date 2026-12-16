import os, json, copy, errno, tempfile, unittest
from helpers import start, req

TS = {'Tailscale-User-Login': 'ed@example.com', 'Host': 'testhost'}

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
        return req(self.base + path, body, dict({'Content-Type': 'application/json'}, **hdr), 'POST')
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
                           ('/api/notes-job?slug=x', {}), ('/api/job-retry?slug=x', {})):
            for hdr in ({'Host': 'testhost'}, {'Tailscale-User-Login': '', 'Host': 'testhost'}):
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
        self.assertEqual(P['job']['state'], 'notes queued'); self.assertEqual(P['rev'], 0)
        for bad in ('nope', '../x', '', 'A%20B'):
            self.assertIn(self.post('/api/notes-job?slug=' + bad, {})[0], (400, 404))
        self.assertEqual(len([x for x in self.queue() if x.endswith('-notes.json')]), 1)

    def test_notes_job_request_holds_snapshot(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        marks = [{'id': 'm1', 'mode': 'C', 'start': 1.0, 'end': 2.0, 'by': 'ed', 'status': 'open',
                  'note': 'earlier', 'pins': [{'n': 1, 't': 1.5, 'x': 0.5, 'y': 0.5}]},
                 {'mode': 'N', 'start': 5.0, 'end': 5.0, 'pts': [], 'by': 'ed', 'status': 'open'},
                 {'id': 'm3', 'mode': 'M', 'start': 7.0, 'end': 8.0, 'by': 'claude', 'status': 'done',
                  'reply': 'ok'},
                 {'mode': 'C', 'start': 9.0, 'end': 10.0, 'by': 'claude'}]
        self.projects.save_marks(self.PROJ, slug, marks, 0)          # rev 1
        s, _, b = self.post('/api/notes-job?slug=' + slug, {}); self.assertEqual(s, 200, b)
        q = [x for x in self.queue() if x.endswith('-notes.json')]
        snap = self.rj(os.path.join(self.PROJ, 'queue', q[0]))['snapshot']
        P = self.projects.load(self.PROJ, slug)
        self.assertEqual(P['rev'], 2)                                # ids given: one bump
        ids = [m['id'] for m in P['marks']]
        self.assertTrue(all(ids)); self.assertEqual(ids[0], 'm1')
        self.assertEqual(json.loads(b), {'ok': True, 'slug': slug, 'rev': 2, 'ids': ids,
                                         'marks': P['marks']})
        self.assertEqual(snap, [{'id': 'm1', 'mode': 'C', 'start': 1.0, 'end': 2.0, 'status': 'open',
                                 'note': 'earlier', 'gain_db': None, 'pts': None},
                                {'id': ids[1], 'mode': 'N', 'start': 5.0, 'end': 5.0, 'status': 'open',
                                 'note': None, 'gain_db': None, 'pts': []}])
        # the mark tool took ids and rev: its next save is accepted
        mine = [dict(m, id=i) for m, i in zip(marks, ids)]; mine[1]['note'] = 'cut here'
        self.assertEqual(self.projects.save_marks(self.PROJ, slug, mine, 2), 3)
        s, _, b = self.post('/api/notes-job?slug=' + slug, {}); self.assertEqual(s, 200, b)
        self.assertEqual(self.projects.load(self.PROJ, slug)['rev'], 3)   # all have ids: no write
        self.assertEqual(json.loads(b)['rev'], 3)

    def test_notes_job_refused_while_running(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='running')
        s, _, b = self.post('/api/notes-job?slug=' + slug, {})
        self.assertEqual(s, 409); self.assertEqual(json.loads(b), {'error': 'a job is running'})
        self.assertEqual([x for x in self.queue() if x.endswith('-notes.json')], [])
        self.assertEqual(self.projects.load(self.PROJ, slug)['job']['state'], 'running')

    # ---- I5: Retry a job that needs you ----
    def failed_req(self, slug, kind='clean', stamp='20261215T100000'):
        fd = os.path.join(self.PROJ, 'queue', 'failed'); os.makedirs(fd, exist_ok=True)
        name = '%s-%s-%s.json' % (stamp, slug, kind)
        with open(os.path.join(fd, name), 'w') as f: json.dump({'kind': kind, 'slug': slug}, f)
        return name

    def test_retry_moves_newest_failed_request_back(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        other = self.projects.new_project(self.PROJ, 'c.m4v', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='needs you', needs=['marks: failed'])
        old = self.failed_req(slug, stamp='20261214T100000')
        new = self.failed_req(slug, stamp='20261215T100000')
        self.failed_req(other, stamp='20261216T100000')      # another film's, newer
        s, _, b = self.post('/api/job-retry?slug=' + slug, {}); self.assertEqual(s, 200, b)
        self.assertEqual(json.loads(b), {'ok': True, 'slug': slug, 'request': new})
        self.assertEqual([x for x in self.queue() if x.endswith('.json')], [new])  # same name: resumes
        self.assertIn(old, os.listdir(os.path.join(self.PROJ, 'queue', 'failed')))
        P = self.projects.load(self.PROJ, slug)
        self.assertEqual(P['job']['state'], 'queued'); self.assertEqual(P['rev'], 0)

    def test_retry_refused_when_queued_running_or_nothing_failed(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='needs you')
        s, _, b = self.post('/api/job-retry?slug=' + slug, {})
        self.assertEqual(s, 404); self.assertIn('no failed job', json.loads(b)['error'])
        name = self.failed_req(slug)
        self.projects.queue_request(self.PROJ, 'notes', slug, {})   # already queued (or running)
        s, _, b = self.post('/api/job-retry?slug=' + slug, {})
        self.assertEqual(s, 409); self.assertIn('already queued', json.loads(b)['error'])
        for x in self.queue():
            if x.endswith('.json'): os.unlink(os.path.join(self.PROJ, 'queue', x))
        self.projects.job_update(self.PROJ, slug, state='running')
        s, _, b = self.post('/api/job-retry?slug=' + slug, {})
        self.assertEqual(s, 409)
        self.assertIn(name, os.listdir(os.path.join(self.PROJ, 'queue', 'failed')))
        for bad in ('nope', '../x', ''):
            self.assertIn(self.post('/api/job-retry?slug=' + bad, {})[0], (400, 404))

    def test_retry_only_when_the_job_needs_you(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        name = self.failed_req(slug)
        for st in ('ready', 'queued', 'notes queued', 'done', ''):
            self.projects.job_update(self.PROJ, slug, state=st)
            s, _, b = self.post('/api/job-retry?slug=' + slug, {})
            self.assertEqual(s, 409, st)
        self.assertIn(name, os.listdir(os.path.join(self.PROJ, 'queue', 'failed')))
        self.projects.job_update(self.PROJ, slug, state='needs you')
        self.assertEqual(self.post('/api/job-retry?slug=' + slug, {})[0], 200)

    def test_retry_has_the_trusted_post_checks(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='needs you')
        self.failed_req(slug)
        h = dict(TS, Origin='https://evil.example', **{'Content-Type': 'application/json'})
        s, _, _ = req(self.base + '/api/job-retry?slug=' + slug, b'{}', h, 'POST')
        self.assertEqual(s, 403)
        self.assertEqual([x for x in self.queue() if x.endswith('.json')], [])

    def csrf(self, hdr, ctype='application/json'):
        h = dict(TS, **hdr)
        if ctype: h['Content-Type'] = ctype
        return req(self.base + '/api/job', json.dumps({'movie': 'b.MP4', 'filters': self.defaults}).encode(), h, 'POST')
    def nothing_happened(self):
        self.assertEqual(self.queue(), []); self.assertEqual(self.projects.list_projects(self.PROJ), [])

    def test_job_rejects_text_plain_415(self):
        for ct in ('text/plain', 'application/x-www-form-urlencoded', 'multipart/form-data; boundary=x', 'application/jsonx', ''):
            s, _, b = self.csrf({}, ct)
            self.assertEqual(s, 415, ct); self.assertEqual(json.loads(b), {'error': 'json only'})
        self.assertEqual(self.csrf({}, 'application/json; charset=utf-8')[0], 200)
        self.assertEqual(self.csrf({}, 'Application/JSON')[0], 200)
    def test_job_rejects_foreign_origin_403(self):
        for o in ('https://evil.example', 'http://testhost', 'null', 'https://testhost.evil.example'):
            self.assertEqual(self.csrf({'Origin': o})[0], 403, o)
        self.nothing_happened()
        self.assertEqual(self.csrf({'Origin': 'https://testhost'})[0], 200)
    def test_job_rejects_cross_site_fetch_403(self):
        for v in ('cross-site', 'same-site', 'none', ''):
            self.assertEqual(self.csrf({'Sec-Fetch-Site': v})[0], 403, v)
        self.nothing_happened()
        self.assertEqual(self.csrf({'Sec-Fetch-Site': 'same-origin'})[0], 200)
    def test_job_rejects_unknown_host_403(self):
        for h in ('127.0.0.1:8797', 'evil.example', 'testhost.evil.example'):
            self.assertEqual(self.csrf({'Host': h})[0], 403, h)
        self.nothing_happened()
    def test_other_trusted_posts_have_same_checks(self):
        for path in ('/api/filters', '/api/notes-job?slug=x'):
            h = dict(TS, Host='evil.example'); h['Content-Type'] = 'application/json'
            self.assertEqual(req(self.base + path, b'{}', h, 'POST')[0], 403)
            h = dict(TS); h['Content-Type'] = 'text/plain'
            self.assertEqual(req(self.base + path, b'{}', h, 'POST')[0], 415)
            h = dict(TS, Origin='https://evil.example'); h['Content-Type'] = 'application/json'
            self.assertEqual(req(self.base + path, b'{}', h, 'POST')[0], 403)

    def test_job_queue_failure_removes_project(self):
        def boom(*a, **k): raise OSError(errno.EIO, 'boom')
        orig = self.projects.queue_request; self.projects.queue_request = boom
        try: s, _, b = self.post('/api/job', {'movie': 'b.MP4', 'filters': self.defaults})
        finally: self.projects.queue_request = orig
        self.assertEqual(s, 500); self.assertEqual(json.loads(b), {'error': 'could not queue job'})
        self.nothing_happened()
        self.assertEqual([d for d in os.listdir(self.PROJ) if d != 'queue' and not d.endswith('.json')], [])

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
    def test_queue_request_link_fallback(self):
        def nolink(*a, **k): raise OSError(errno.EXDEV, 'no hard links')
        orig = os.link; os.link = nolink
        try: path = self.projects.queue_request(self.root, 'clean', 'abc', {'movie': 'm.mkv'})
        finally: os.link = orig
        with open(path) as f: j = json.load(f)
        self.assertEqual((j['kind'], j['slug'], j['movie']), ('clean', 'abc', 'm.mkv'))
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o664)
        self.assertEqual(os.listdir(os.path.join(self.root, 'queue')), [os.path.basename(path)])
    def test_load_profile_falls_back_on_corrupt_file(self):
        with open(os.path.join(self.root, 'filter_profile.json'), 'w') as f: f.write('{bad')
        self.assertEqual(self.projects.load_profile(self.root)['scenes']['sex_heard']['value'], 'mute')

if __name__ == '__main__': unittest.main()
