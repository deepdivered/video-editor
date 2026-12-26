import os, json, copy, errno, tempfile, unittest
from unittest import mock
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
            with open(os.path.join(self.root, 'videos', 'in', 'movies', n), 'wb') as f: f.write(b'x')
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
        self.assertEqual(P['source']['file'], '/videos/in/movies/Movie One [1080p].mkv')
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

    def _job_flags(self, extra):
        body = {'movie': 'Movie One [1080p].mkv', 'filters': self.defaults}
        body.update(extra)
        before = set(self.queue())
        s, _, b = self.post('/api/job', body)
        self.assertEqual(s, 200, b)
        new = [n for n in self.queue() if n not in before]
        self.assertEqual(len(new), 1)
        return self.rj(os.path.join(self.PROJ, 'queue', new[0]))

    def test_job_mode_values(self):
        for m in ('normal', 'quick', 'lucky'):
            j = self._job_flags({'mode': m})
            self.assertEqual(j['mode'], m)
        before = len(self.queue())
        for bad in ('turbo', '', 'Lucky', 1, True, None, ['lucky']):
            body = {'movie': 'Movie One [1080p].mkv', 'filters': self.defaults, 'mode': bad}
            self.assertEqual(self.post('/api/job', body)[0], 400, bad)
        self.assertEqual(len(self.queue()), before)

    def test_job_mode_default_normal(self):
        self.assertEqual(self._job_flags({})['mode'], 'normal')

    def test_old_fields_map_to_mode(self):
        self.assertEqual(self._job_flags({'lucky': True, 'auto_render': True})['mode'], 'lucky')
        self.assertEqual(self._job_flags({'lucky': True})['mode'], 'quick')
        self.assertEqual(self._job_flags({'lucky': False, 'auto_render': True})['mode'], 'normal')
        self.assertEqual(self._job_flags({'lucky': False})['mode'], 'normal')

    def test_job_mode_with_old_fields_refused(self):
        for extra in ({'mode': 'quick', 'lucky': True}, {'mode': 'normal', 'auto_render': False},
                      {'mode': 'lucky', 'lucky': True, 'auto_render': True}):
            body = {'movie': 'Movie One [1080p].mkv', 'filters': self.defaults}
            body.update(extra)
            s, _, b = self.post('/api/job', body)
            self.assertEqual(s, 400)
            self.assertIn('send mode only', json.loads(b)['error'])
        self.assertEqual(self.queue(), [])

    def test_job_old_flags_must_be_bool(self):
        for extra in ({'lucky': 'yes'}, {'lucky': True, 'auto_render': 1}):
            body = {'movie': 'Movie One [1080p].mkv', 'filters': self.defaults}
            body.update(extra)
            self.assertEqual(self.post('/api/job', body)[0], 400)
        self.assertEqual(self.queue(), [])

    def test_job_keeps_old_lucky_fields_for_old_runner(self):
        j = self._job_flags({'mode': 'lucky'})
        self.assertIs(j['lucky'], True); self.assertIs(j['auto_render'], True)
        j = self._job_flags({'mode': 'quick'})
        self.assertIs(j['lucky'], True); self.assertIs(j['auto_render'], False)
        j = self._job_flags({'mode': 'normal'})
        self.assertIs(j['lucky'], False); self.assertIs(j['auto_render'], False)

    def test_queue_request_allows_gallery_and_apply(self):
        slug = self.projects.new_project(self.PROJ, 'Movie One [1080p].mkv', self.defaults)['slug']
        for k in ('gallery', 'apply'):
            self.assertTrue(self.projects.queue_request(self.PROJ, k, slug, {}))
        with self.assertRaises(ValueError): self.projects.queue_request(self.PROJ, 'bogus', slug, {})

    def test_queue_dir_created_when_missing(self):
        import shutil; shutil.rmtree(os.path.join(self.PROJ, 'queue'))
        self.assertEqual(self.post('/api/job', {'movie': 'b.MP4', 'filters': self.defaults})[0], 200)
        self.assertEqual(len(self.queue()), 1)

    def test_job_refused_from_lan_even_with_header(self):
        self.assertFalse(self.server.trusted(Fake('192.168.1.50', TS)))
        self.assertFalse(self.server.trusted(Fake('100.64.0.5', {'Tailscale-User-Login': 'x', 'X-Forwarded-For': '127.0.0.1'})))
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
        os.makedirs(os.path.join(self.root, 'videos', 'in', 'movies', 'dir.mkv'))
        self.assertEqual(self.post('/api/job', {'movie': 'dir.mkv', 'filters': self.defaults})[0], 400)
        self.assertEqual(self.post('/api/job', {'movie': 'b.MP4', 'filters': 'x'})[0], 400)
        self.assertEqual(self.post('/api/job', b'not json')[0], 400)
        self.assertEqual(self.post('/api/job', [1])[0], 400)
        self.assertEqual(self.queue(), []); self.assertEqual(self.projects.list_projects(self.PROJ), [])

    def test_notes_job_queues(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='ready')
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
        self.projects.job_update(self.PROJ, slug, state='ready')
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
        os.replace(os.path.join(self.PROJ, 'queue', q[0]), os.path.join(self.root, 'ran.json'))  # the runner took it
        self.projects.job_update(self.PROJ, slug, state='ready')
        s, _, b = self.post('/api/notes-job?slug=' + slug, {}); self.assertEqual(s, 200, b)
        self.assertEqual(self.projects.load(self.PROJ, slug)['rev'], 3)   # all have ids: no write
        self.assertEqual(json.loads(b)['rev'], 3)

    def test_notes_job_refused_while_running(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        held = self.projects.queue_request(self.PROJ, 'clean', slug, {})   # the runner holds it
        self.projects.job_update(self.PROJ, slug, state='running')
        s, _, b = self.post('/api/notes-job?slug=' + slug, {})
        self.assertEqual(s, 409); self.assertEqual(json.loads(b), {'error': 'a job is running'})
        self.assertEqual([x for x in self.queue() if x.endswith('-notes.json')], [])
        self.assertEqual(self.projects.load(self.PROJ, slug)['job']['state'], 'running')
        for st in ('queued', 'notes queued', 'render queued'):  # fix round: every busy state
            self.projects.job_update(self.PROJ, slug, state=st)
            s, _, b = self.post('/api/notes-job?slug=' + slug, {})
            self.assertEqual(s, 409, st); self.assertIn('queued or running', json.loads(b)['error'])
        self.assertEqual([x for x in self.queue() if x.endswith('-notes.json')], [])
        # M3: a busy state with no request in the queue is left over (a crash): not a lock-out
        os.unlink(held)
        self.projects.job_update(self.PROJ, slug, state='running')
        self.assertEqual(self.post('/api/notes-job?slug=' + slug, {})[0], 200)
        self.assertEqual(self.projects.load(self.PROJ, slug)['job']['state'], 'notes queued')

    def test_queue_notes_is_one_locked_step(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        got = self.projects.queue_notes(self.PROJ, slug)
        self.assertTrue(got['request'].endswith('-notes.json'))
        self.assertEqual(self.projects.load(self.PROJ, slug)['job']['state'], 'notes queued')
        with self.assertRaises(self.projects.RenderRefused) as e:   # a second tap
            self.projects.queue_notes(self.PROJ, slug)
        self.assertEqual(e.exception.code, 409)
        self.assertEqual(len([x for x in self.queue() if x.endswith('-notes.json')]), 1)

    def test_queue_render_extra_fields_merged(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='ready')
        rev = self.projects.load(self.PROJ, slug)['rev']
        name = self.projects.queue_render(self.PROJ, slug, rev, lambda p: [], extra={'lucky': True})
        body = self.rj(os.path.join(self.PROJ, 'queue', name))
        self.assertIs(body['lucky'], True)
        self.assertEqual((body['kind'], body['approved_rev']), ('render', rev))
        # extra never overrides the snapshot fields; no extra = no lucky key
        os.unlink(os.path.join(self.PROJ, 'queue', name))
        self.projects.job_update(self.PROJ, slug, state='ready')
        name = self.projects.queue_render(self.PROJ, slug, rev, lambda p: [], extra={'approved_rev': 99, 'marks': 1})
        body = self.rj(os.path.join(self.PROJ, 'queue', name))
        self.assertEqual((body['approved_rev'], body['marks']), (rev, []))
        os.unlink(os.path.join(self.PROJ, 'queue', name))
        self.projects.job_update(self.PROJ, slug, state='ready')
        name = self.projects.queue_render(self.PROJ, slug, rev, lambda p: [])
        self.assertNotIn('lucky', self.rj(os.path.join(self.PROJ, 'queue', name)))

    def test_marks_get_says_a_busy_state_is_stale(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.projects.job_update(self.PROJ, slug, state='running')
        j = json.loads(req(self.base + '/api/marks?file=proj_' + slug)[2])['job']
        self.assertTrue(j['stale'])
        self.projects.queue_request(self.PROJ, 'clean', slug, {})
        j = json.loads(req(self.base + '/api/marks?file=proj_' + slug)[2])['job']
        self.assertNotIn('stale', j)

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

    def test_retry_takes_the_request_the_job_names(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        mine = self.failed_req(slug, stamp='20261214T100000')
        self.failed_req(slug, stamp='20261215T100000')      # newer, but not this job's
        self.projects.job_update(self.PROJ, slug, state='needs you', request=mine)
        s, _, b = self.post('/api/job-retry?slug=' + slug, {}); self.assertEqual(s, 200, b)
        self.assertEqual(json.loads(b)['request'], mine)

    def test_retry_of_a_finished_render_says_approve_again(self):
        slug = self.projects.new_project(self.PROJ, 'b.MP4', {})['slug']
        self.failed_req(slug)                                  # an old failure of another job
        self.projects.job_update(self.PROJ, slug, state='needs you', step='render_report',
                                 request='20261216T100000-%s-render.json' % slug)
        s, _, b = self.post('/api/job-retry?slug=' + slug, {})
        self.assertEqual(s, 404)
        self.assertIn('Approve', json.loads(b)['error'])
        self.assertEqual([x for x in self.queue() if x.endswith('.json')], [])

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


SRC = {'fps': '24/1', 'vstart': 0.0, 'start': 0.0, 'duration': 600.0}
BAD = ('thrust', 'topless', 'moan', 'bare', 'kissing', 'woman')  # a Claude story note may describe (Ed 2026-12-16)


class Render(unittest.TestCase):
    """Approve & render: GET /api/approval and POST /api/render (Plan 3, Task 7)."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        self.base, self.srv = start(self.root)
        import projects, server
        self.projects, self.server = projects, server
        self.real_probe = server.probe_movie
        self.PROJ = os.path.join(self.root, 'work', 'projects')
        with open(os.path.join(self.root, 'videos', 'in', 'movies', 'b.MP4'), 'wb') as f: f.write(b'x')
        self.probes = []
        p = mock.patch.object(server, 'probe_movie', lambda path: (self.probes.append(path), dict(SRC))[1])
        p.start(); self.addCleanup(p.stop)
        self.slug = projects.new_project(self.PROJ, 'b.MP4', {'words': {'w': {'words': {'shit': True}}}})['slug']
        self.marks = [
            {'id': 'a', 'mode': 'C', 'start': 10.0, 'end': 20.0, 'by': 'claude', 'status': 'ok',
             'reason': 'Nudity: detector hit', 'note': 'she is naked in the shower', 'unsure': True},
            {'id': 'b', 'mode': 'C', 'start': 30.0, 'end': 40.0, 'by': 'claude', 'status': 'ok',
             'reason': 'Sex scene: thrusting on a topless woman'},
            {'id': 'c', 'mode': 'M', 'start': 50.0, 'end': 51.0, 'by': 'ed', 'status': 'done',
             'note': 'mute the moaning'},
            {'id': 'd', 'mode': 'C', 'start': 70.0, 'end': 75.0, 'by': 'claude', 'status': 'ok',
             'reason': 'kissing bare woman', 'note': 'He tells her the plan'},
        ]
        projects.save_marks(self.PROJ, self.slug, self.marks, 0)
        projects.set_words(self.PROJ, self.slug, [{'word': 'shit', 't': 50.5}])
        projects.job_update(self.PROJ, self.slug, state='ready',
                            needs=['Possible nudity left in at 1:02: a bare woman', 'Swear still heard at 0:50'])
        projects.set_guide_items(self.PROJ, self.slug, [
            {'text': 'A topless woman in the shower', 'category': 'nudity', 't0': 62.0, 'found_mark_id': None},
            {'text': 'kissing in bed', 'found_mark_id': None},
            {'text': 'naked man', 'category': 'nudity', 'found_mark_id': 'a'}])
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()
    def post(self, path, body, hdr=TS):
        return req(self.base + path, body, dict({'Content-Type': 'application/json'}, **hdr), 'POST')
    def rev(self):
        return self.projects.load(self.PROJ, self.slug)['rev']
    def renders(self):
        d = os.path.join(self.PROJ, 'queue')
        return sorted(n for n in os.listdir(d) if n.endswith('-render.json')) if os.path.isdir(d) else []
    def render(self, rev=None, hdr=TS):
        return self.post('/api/render?slug=' + self.slug, {'rev': self.rev() if rev is None else rev}, hdr)

    def test_render_requires_tailscale(self):
        for hdr in ({'Host': 'testhost'}, {'Tailscale-User-Login': '', 'Host': 'testhost'}):
            s, _, b = self.render(hdr=hdr)
            self.assertEqual(s, 403); self.assertEqual(json.loads(b), {'error': 'Use the Tailscale address to start jobs'})
        for extra in ({'Origin': 'https://evil.example'}, {'Sec-Fetch-Site': 'cross-site'}, {'Host': 'evil'}):
            self.assertEqual(self.render(hdr=dict(TS, **extra))[0], 403, extra)
        self.assertEqual(self.post('/api/render?slug=' + self.slug, b'{}', dict(TS, **{'Content-Type': 'text/plain'}))[0], 415)
        self.assertEqual(self.renders(), [])
        self.assertEqual(self.projects.load(self.PROJ, self.slug)['job']['state'], 'ready')

    def test_render_refused_with_blockers(self):
        m = self.marks + [{'id': 'e', 'mode': 'N', 'start': 90.0, 'end': 90.0, 'by': 'ed', 'status': 'open', 'note': 'x'},
                          {'id': 'f', 'mode': 'B', 'start': 95.0, 'end': 99.0, 'by': 'ed', 'pts': []}]
        self.projects.save_marks(self.PROJ, self.slug, m, self.rev())
        s, _, b = self.render()
        self.assertEqual(s, 409, b)
        self.assertEqual(json.loads(b)['blockers'], [{'t': 90.0, 'why': 'Open note'}, {'t': 95.0, 'why': 'Blur has no shape'}])
        self.assertEqual(self.renders(), [])
        a = json.loads(req(self.base + '/api/approval?slug=' + self.slug)[2])
        self.assertEqual(a['blockers'], json.loads(b)['blockers'])

    def test_render_refused_on_stale_rev(self):
        old = self.rev()
        self.projects.save_marks(self.PROJ, self.slug, self.marks[:2], old)
        s, _, b = self.render(rev=old)
        self.assertEqual(s, 409, b)
        self.assertEqual(json.loads(b)['error'], 'marks changed, look again')
        for bad in ({'rev': 'x'}, {}, {'rev': True}, [1]):
            self.assertEqual(self.post('/api/render?slug=' + self.slug, bad)[0], 400, bad)
        self.assertEqual(self.post('/api/render?slug=nope', {'rev': 1})[0], 404)
        self.assertEqual(self.renders(), [])

    def galleries(self):
        d = os.path.join(self.PROJ, 'queue')
        return sorted(n for n in os.listdir(d) if n.endswith('-gallery.json')) if os.path.isdir(d) else []

    def test_api_gallery_queues_and_refuses_when_busy(self):
        url = '/api/gallery?slug=' + self.slug
        # Tailscale only, with the same checks as /api/render
        for hdr in ({'Host': 'testhost'}, dict(TS, Origin='https://evil.example'), dict(TS, Host='evil')):
            self.assertEqual(self.post(url, {}, hdr)[0], 403, hdr)
        self.assertEqual(self.galleries(), [])
        self.assertEqual(self.post('/api/gallery?slug=nope', {})[0], 404)
        self.assertEqual(self.post(url + '&mark=zz', {})[0], 404)       # unknown mark
        self.assertEqual(self.post(url + '&mark=c', {})[0], 404)        # not a cut
        self.assertEqual(self.galleries(), [])
        s, _, b = self.post(url, {})
        self.assertEqual(s, 200, b)
        g = self.galleries()
        self.assertEqual(len(g), 1)
        body = self.rj(os.path.join(self.PROJ, 'queue', g[0]))
        self.assertEqual((body['kind'], body['slug'], body['scope'], body['render_button'], body['prev_state']),
                         ('gallery', self.slug, 'edges', False, 'ready'))
        self.assertNotIn('mark', body)
        self.assertEqual(json.loads(b)['request'], g[0])
        self.assertEqual(self.projects.load(self.PROJ, self.slug)['job']['state'], 'ready')   # R3: unchanged
        # busy: a request for the film is queued (or running)
        s, _, b = self.post(url + '&mark=a', {})
        self.assertEqual(s, 409, b)
        self.assertIn('queued or running', json.loads(b)['error'])
        os.unlink(os.path.join(self.PROJ, 'queue', g[0]))
        # a job parked waiting for Ed's answer counts as busy too
        w = os.path.join(self.PROJ, 'queue', 'waiting'); os.makedirs(w)
        with open(os.path.join(w, 'x-%s-lucky.json' % self.slug), 'w') as f: json.dump({'slug': self.slug}, f)
        self.assertEqual(self.post(url, {})[0], 409)
        os.unlink(os.path.join(w, 'x-%s-lucky.json' % self.slug))
        self.projects.job_update(self.PROJ, self.slug, state='needs you')
        s, _, b = self.post(url + '&mark=a', {})
        self.assertEqual(s, 200, b)
        body = self.rj(os.path.join(self.PROJ, 'queue', self.galleries()[0]))
        self.assertEqual((body['scope'], body['mark'], body['render_button'], body['prev_state']),
                         ('mark', 'a', False, 'needs you'))

    def test_api_gallery_busy_state_left_over_stores_ready(self):
        self.projects.job_update(self.PROJ, self.slug, state='running')
        s, _, b = self.post('/api/gallery?slug=' + self.slug, {})
        self.assertEqual(s, 200, b)
        body = self.rj(os.path.join(self.PROJ, 'queue', self.galleries()[0]))
        self.assertEqual(body['prev_state'], 'ready')

    def test_render_refused_while_job_running(self):
        held = self.projects.queue_request(self.PROJ, 'clean', self.slug, {})
        for st in ('running', 'queued', 'notes queued', 'render queued'):
            self.projects.job_update(self.PROJ, self.slug, state=st)
            s, _, b = self.render()
            self.assertEqual(s, 409, st); self.assertIn('queued or running', json.loads(b)['error'])
        os.unlink(held)
        # M3: the same busy state with nothing in the queue is a leftover: Ed can approve
        self.projects.job_update(self.PROJ, self.slug, state='running')
        self.assertEqual(self.render()[0], 200)
        for x in self.renders(): os.unlink(os.path.join(self.PROJ, 'queue', x))
        self.projects.job_update(self.PROJ, self.slug, state='ready')
        self.projects.queue_request(self.PROJ, 'notes', self.slug, {'snapshot': []})
        self.assertEqual(self.render()[0], 409)  # a request waiting in the queue counts too
        self.assertEqual(self.renders(), [])

    def test_render_queues_snapshot(self):
        rev = self.rev(); P = self.projects.load(self.PROJ, self.slug)
        s, _, b = self.render(rev=rev)
        self.assertEqual(s, 200, b); self.assertTrue(json.loads(b)['ok'])
        q = self.renders(); self.assertEqual(len(q), 1)
        j = self.rj(os.path.join(self.PROJ, 'queue', q[0]))
        self.assertEqual((j['kind'], j['slug'], j['approved_rev']), ('render', self.slug, rev))
        self.assertEqual(j['marks'], P['marks']); self.assertEqual(j['words'], P['words'])
        self.assertEqual(j['filters'], P['filters']); self.assertEqual(j['title'], P['title'])
        self.assertEqual(j['movie'], '/videos/in/movies/b.MP4')
        after = self.projects.load(self.PROJ, self.slug)
        self.assertEqual(after['rev'], rev)  # queueing never bumps rev
        self.assertEqual(after['job']['state'], 'render queued')
        # Ed edits after approving: the request keeps what he approved
        self.projects.save_marks(self.PROJ, self.slug, [], rev)
        self.assertEqual(self.rj(os.path.join(self.PROJ, 'queue', q[0]))['marks'], P['marks'])
        # a second tap while it waits is refused
        self.assertEqual(self.render()[0], 409)
        self.assertEqual(len(self.renders()), 1)

    def test_approval_get_has_no_free_text(self):
        s, _, b = req(self.base + '/api/approval?slug=' + self.slug)  # any address may look
        self.assertEqual(s, 200, b)
        low = b.decode().lower()
        for w in BAD: self.assertNotIn(w, low)
        a = json.loads(b)
        self.assertEqual(a['rev'], self.rev())
        self.assertEqual(a['out_name_hint'], 'b - Clean.mp4 (or the next free number)')
        self.assertEqual(a['length'], 600.0 - 25.0)
        self.assertEqual([(i['t0'], i['action'], i['category'], i['note']) for i in a['items']],
                         [(10.0, 'CUT', 'Nudity', 'detector hit'), (30.0, 'CUT', 'Sex scene', None),
                          (50.0, 'MUTE ONLY', None, None), (70.0, 'CUT', None, None)])
        self.assertEqual(a['items'][3]['story'], 'He tells her the plan')
        self.assertEqual(a['unchecked'], ['Swear still heard at 0:50'])
        self.assertEqual(self.probes, [os.path.join(self.root, 'videos', 'in', 'movies', 'b.MP4')])
        self.assertEqual(req(self.base + '/api/approval?slug=nope')[0], 404)

    def stored_probe(self, **over):
        st = os.stat(os.path.join(self.root, 'videos', 'in', 'movies', 'b.MP4'))
        pr = dict({'fps': '24000/1001', 'vstart': 0.5, 'start': 0.0, 'duration': 600.0,
                   'size': st.st_size, 'mtime': st.st_mtime}, **over)
        with self.projects._lock(self.PROJ, self.slug):
            P = self.projects.load(self.PROJ, self.slug); P['source']['probe'] = pr
            self.projects._write(self.PROJ, self.slug, P)
        return pr

    def test_approval_uses_the_draft_probe_when_the_movie_is_unchanged(self):
        # ruling P24: exact fps and t0 from the draft step's probe -> the cuts snapped as the render snaps them
        self.stored_probe()
        a = json.loads(req(self.base + '/api/approval?slug=' + self.slug)[2])
        self.assertEqual(self.probes, [])  # no vinfo call
        cuts = self.server.approval.merged_cuts(self.marks, '24000/1001', 0.5)
        self.assertEqual(a['length'], self.server.approval.expected_length(600.0, cuts))
        self.assertNotEqual(a['length'], 600.0 - 25.0)  # snapped to the exact grid, not the raw marks

    def test_approval_falls_back_to_vinfo_when_the_movie_changed(self):
        self.stored_probe(size=999999, duration=1.0)
        a = json.loads(req(self.base + '/api/approval?slug=' + self.slug)[2])
        self.assertEqual(len(self.probes), 1)
        self.assertEqual(a['length'], 600.0 - 25.0)

    def test_approval_length_unknown_when_vinfo_down(self):
        self.stored_probe(mtime=1.0)
        p = mock.patch.object(self.server, 'probe_movie', self.real_probe); p.start(); self.addCleanup(p.stop)
        def down(name): raise OSError('refused')
        p = mock.patch.object(self.server, '_vinfo', down); p.start(); self.addCleanup(p.stop)
        a = json.loads(req(self.base + '/api/approval?slug=' + self.slug)[2])
        self.assertIsNone(a['length'])

    def test_vinfo_timeout_is_short(self):
        seen = {}
        class R:
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def read(s): return b'{}'
        def fake(url, timeout=None): seen['t'] = timeout; return R()
        with mock.patch('urllib.request.urlopen', fake): self.server._vinfo('b.MP4')
        self.assertEqual(seen['t'], 4)

    def test_render_after_a_render_with_failed_checks(self):
        self.projects.job_update(self.PROJ, self.slug, state='needs you', step='render_report')
        self.assertEqual(self.render()[0], 200)

    def test_render_refused_unless_ready_or_rendered(self):
        for st in ('needs you', 'failed', ''):
            self.projects.job_update(self.PROJ, self.slug, state=st)
            s, _, b = self.render()
            self.assertEqual(s, 409, st)
        self.projects.job_update(self.PROJ, self.slug, state='rendered')
        self.assertEqual(self.render()[0], 200)

    def test_project_get_has_no_guide_text(self):
        s, _, b = req(self.base + '/api/project?slug=' + self.slug)
        self.assertEqual(s, 200)
        low = b.decode().lower()
        for w in ('a topless woman in the shower', 'kissing in bed', 'naked man'): self.assertNotIn(w, low)  # the guide's own texts
        self.assertEqual(json.loads(b)['guide_items'][0]['need'], 'Guide lists Nudity near 1:02: not found, check')

    def test_approval_length_unknown_when_probe_fails(self):
        with mock.patch.object(self.server, 'probe_movie', lambda path: None):
            a = json.loads(req(self.base + '/api/approval?slug=' + self.slug)[2])
        self.assertIsNone(a['length']); self.assertEqual(len(a['items']), 4)

    def test_probe_movie_cached_by_size_and_mtime(self):
        p = mock.patch.object(self.server, '_PROBES', {}); p.start(); self.addCleanup(p.stop)
        calls = []
        def vinfo(name):
            calls.append(name)
            if name == 'gone.mkv': raise OSError('no')
            return {'dur': 120.5, 'w': 1920, 'h': 1080, 'fps': 23.976, 'audio': True}
        p = mock.patch.object(self.server, '_vinfo', vinfo); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(self.server, 'probe_movie', self.real_probe); p.start(); self.addCleanup(p.stop)
        f = os.path.join(self.root, 'videos', 'in', 'movies', 'b.MP4')
        want = {'fps': 23.976, 'vstart': None, 'start': None, 'duration': 120.5}
        self.assertEqual(self.server.probe_movie(f), want)
        self.assertEqual(self.server.probe_movie(f), want)
        self.assertEqual(calls, ['b.MP4'])
        with open(f, 'wb') as fh: fh.write(b'longer')
        self.server.probe_movie(f); self.assertEqual(calls, ['b.MP4', 'b.MP4'])
        g = os.path.join(self.root, 'videos', 'in', 'movies', 'gone.mkv')
        with open(g, 'wb') as fh: fh.write(b'x')
        self.assertIsNone(self.server.probe_movie(g)); self.assertIsNone(self.server.probe_movie(g))
        self.assertEqual(calls.count('gone.mkv'), 2)  # a failure is not cached
        self.assertIsNone(self.server.probe_movie(os.path.join(self.root, 'nope.mkv')))

    def test_marks_guide_items_are_need_lines(self):
        d = json.loads(req(self.base + '/api/marks?file=proj_' + self.slug)[2])
        self.assertEqual(d['guide_items'], [
            {'found_mark_id': None, 'need': 'Guide lists Nudity near 1:02: not found, check'},
            {'found_mark_id': None, 'need': 'Guide lists a scene (time unknown)'},
            {'found_mark_id': 'a', 'need': 'Guide lists Nudity (time unknown): not found, check'}])

    def test_marks_has_last_render(self):
        self.assertIsNone(json.loads(req(self.base + '/api/marks?file=proj_' + self.slug)[2])['last_render'])
        self.projects.add_render(self.PROJ, self.slug, {'n': 1, 'file': '/videos/out/b - Clean.mp4', 'made_at': 'x'})
        self.projects.add_render(self.PROJ, self.slug, {'n': 2, 'file': '/videos/out/b - Clean 2.mp4', 'made_at': 'y'})
        self.assertEqual(json.loads(req(self.base + '/api/marks?file=proj_' + self.slug)[2])['last_render'], 'b - Clean 2.mp4')

    def rj(self, p):
        with open(p) as f: return json.load(f)
