import os, json, tempfile, unittest
from helpers import start, req, rj, wj, wb

class ProjectRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.base, self.srv = start(self.root)
        import projects
        self.projects = projects
        self.PROJ = os.path.join(self.root, 'work', 'projects')
        self.put('videos/in/movies/Movie.mp4', b'SOURCEBYTES')
        self.put('videos/out/clip.mp4', b'clipdata')
        self.p = projects.new_project(self.PROJ, 'Movie.mp4', {'x': 1})
        self.slug = self.p['slug']
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()
    def put(self, rel, data=b'0123456789'):
        p = os.path.join(self.root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'wb') as f: f.write(data)
        return p
    def marks_url(self, slug=None):
        return self.base + '/api/marks?file=proj_' + (slug or self.slug)

    def test_list_has_projects_first(self):
        L = json.loads(req(self.base + '/api/list')[2])
        self.assertEqual(L[0]['id'], 'proj/' + self.slug)
        self.assertEqual(L[0]['name'], '★ Movie')
        self.assertEqual(L[0]['root'], 'proj'); self.assertEqual(L[0]['mb'], 0)
        self.assertEqual(L[0]['state'], 'queued')
        self.assertIn('out/clip.mp4', [x['id'] for x in L])
        self.assertEqual([x for x in L if 'queue' in x['id']], [])

    def test_marks_get_project(self):
        s, _, b = req(self.marks_url()); d = json.loads(b)
        self.assertEqual(s, 200)
        self.assertEqual(d['file'], 'proj/' + self.slug)
        for k in ('marks', 'rev', 'words', 'guide_items', 'job', 'music_tools'): self.assertIn(k, d)
        self.assertEqual(d['rev'], 0)

    def test_project_without_rev_reads_0_and_saves(self):
        f = os.path.join(self.PROJ, self.slug, 'project.json')
        d = rj(f); del d['rev']; wj(f, d)
        self.assertEqual(json.loads(req(self.marks_url())[2])['rev'], 0)
        self.assertEqual(req(self.marks_url(), {'marks': [], 'rev': 0})[0], 200)

    def test_marks_post_project_bumps_rev(self):
        m = [{'mode': 'C', 'start': 1, 'end': 2, 'pts': []}]
        s, _, b = req(self.marks_url(), {'marks': m, 'rev': 0})
        self.assertEqual(s, 200); self.assertEqual(json.loads(b), {'ok': True, 'rev': 1})
        d = json.loads(req(self.marks_url())[2])
        self.assertEqual(d['marks'], m); self.assertEqual(d['rev'], 1)

    def test_marks_post_project_without_rev_400(self):
        for body in ({'marks': [{'mode': 'C'}]}, {'marks': [], 'rev': None}):
            s, _, b = req(self.marks_url(), body)
            self.assertEqual(s, 400); self.assertEqual(json.loads(b), {'error': 'rev required'})
        d = json.loads(req(self.marks_url())[2])
        self.assertEqual((d['marks'], d['rev']), ([], 0))

    def test_marks_post_project_bad_rev_400(self):
        for rev in ('1', True, 1.5):
            s, _, b = req(self.marks_url(), {'marks': [], 'rev': rev})
            self.assertEqual(s, 400, rev)
        self.assertEqual(json.loads(req(self.marks_url())[2])['rev'], 0)

    def test_marks_post_stale_rev_conflict(self):
        self.projects.update(self.PROJ, self.slug, words=['a'])
        s, _, b = req(self.marks_url(), {'marks': [], 'rev': 0})
        self.assertEqual(s, 409); self.assertEqual(json.loads(b), {'error': 'stale', 'rev': 1})

    def test_video_proj_falls_back_to_source(self):
        s, h, b = req(self.base + '/v/proj/' + self.slug)
        self.assertEqual((s, b), (200, b'SOURCEBYTES'))

    def test_video_proj_range(self):
        s, h, b = req(self.base + '/v/proj/' + self.slug, headers={'Range': 'bytes=2-4'})
        self.assertEqual((s, b), (206, b'URC'))

    def test_video_proj_prefers_draft(self):
        self.put('videos/out/drafts/d1.mp4', b'DRAFT')
        self.projects.update(self.PROJ, self.slug, drafts=[{'file': '/videos/out/drafts/d1.mp4'}])
        self.assertEqual(req(self.base + '/v/proj/' + self.slug)[2], b'DRAFT')

    def test_video_proj_missing_draft_falls_back(self):
        self.projects.update(self.PROJ, self.slug, drafts=[{'file': '/videos/out/drafts/none.mp4'}])
        self.assertEqual(req(self.base + '/v/proj/' + self.slug)[2], b'SOURCEBYTES')

    def test_video_proj_traversal_refused(self):
        self.put('secret.txt', b'S')
        self.projects.update(self.PROJ, self.slug, drafts=[{'file': '/videos/../secret.txt'}],
                             source={'file': '/videos/in/../../secret.txt'})
        self.assertEqual(req(self.base + '/v/proj/' + self.slug)[0], 404)

    def test_project_route(self):
        s, _, b = req(self.base + '/api/project?slug=' + self.slug)
        self.assertEqual(s, 200); self.assertEqual(json.loads(b)['slug'], self.slug)

    def test_unknown_slug_404(self):
        for bad in ('nope', '../x', 'A_B', '-x'):
            self.assertEqual(req(self.base + '/api/marks?file=proj_' + bad)[0], 404, bad)
            self.assertEqual(req(self.base + '/api/project?slug=' + bad)[0], 404, bad)
            self.assertEqual(req(self.base + '/v/proj/' + bad)[0], 404, bad)
        self.assertEqual(req(self.marks_url('nope'), {'marks': [], 'rev': 0})[0], 404)

    def test_other_ids_unchanged(self):
        s, _, b = req(self.base + '/api/marks?file=prev_x', {'marks': [1]})
        self.assertEqual(s, 200)
        self.assertEqual(json.loads(req(self.base + '/api/marks?file=prev_x')[2]), {'marks': [1]})

if __name__ == '__main__': unittest.main()
