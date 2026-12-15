import os, json, tempfile, unittest
from unittest import mock
import helpers  # sets sys.path
import projects as P

class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
    def tearDown(self): self.tmp.cleanup()

    def test_atomic_write_failure_keeps_old_file_and_no_temp(self):
        f = os.path.join(self.root, 'x.json')
        P._atomic_write(f, {'a': 1})
        with mock.patch('json.dump', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                P._atomic_write(f, {'a': 2})
        with open(f) as fh: self.assertEqual(json.load(fh), {'a': 1})
        self.assertEqual(os.listdir(self.root), ['x.json'])

    def test_new_project_removes_folder_if_first_write_fails(self):
        with mock.patch.object(P, '_write', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                P.new_project(self.root, 'Movie.mp4', {})
        self.assertFalse(os.path.exists(os.path.join(self.root, 'movie')))

    def test_slugify_brackets(self):
        self.assertEqual(P.slugify('Halloween (2007) [Bluray-1080p]'), 'halloween-2007-bluray-1080p')
        self.assertEqual(P.slugify('../x'), 'x')
        self.assertEqual(P.slugify('***'), 'project')
        self.assertLessEqual(len(P.slugify('a' * 200)), 60)

    def test_title_from_file(self):
        self.assertEqual(P.title_from_file('Halloween (2007) [Bluray-1080p].mkv'), 'Halloween (2007)')
        self.assertEqual(P.title_from_file("Rob Zombie's Halloween - (The 1978 Cut).m4v"), "Rob Zombie's Halloween -")
        self.assertEqual(P.title_from_file('Jerry Maguire 1996.mkv'), 'Jerry Maguire 1996')

    def test_new_project_unique_slug(self):
        a = P.new_project(self.root, 'Halloween (2007) [Bluray-1080p].mkv', {'x': 1})
        b = P.new_project(self.root, 'Halloween (2007) [Bluray-1080p].mkv', {'x': 1})
        self.assertEqual(a['slug'], 'halloween-2007'); self.assertEqual(b['slug'], 'halloween-2007-2')
        self.assertEqual(a['source'], {'file': '/videos/in/Halloween (2007) [Bluray-1080p].mkv'})
        self.assertEqual(a['job']['state'], 'queued'); self.assertEqual(a['rev'], 0)
        self.assertFalse(a['music_tools'])
        self.assertEqual(P.load(self.root, 'halloween-2007')['title'], 'Halloween (2007)')

    def test_save_marks_bumps_rev(self):
        p = P.new_project(self.root, 'A.mp4', {})
        r = P.save_marks(self.root, p['slug'], [{'mode': 'C', 'start': 1, 'end': 2}], 0)
        self.assertEqual(r, 1)
        self.assertEqual(P.load(self.root, p['slug'])['marks'][0]['mode'], 'C')
        self.assertEqual(P.save_marks(self.root, p['slug'], [], None), 2)

    def test_save_marks_stale_rev_raises(self):
        p = P.new_project(self.root, 'A.mp4', {})
        P.save_marks(self.root, p['slug'], [], 0)
        with self.assertRaises(P.StaleRev) as c:
            P.save_marks(self.root, p['slug'], [], 0)
        self.assertEqual(c.exception.rev, 1)

    def test_save_is_atomic(self):
        p = P.new_project(self.root, 'A.mp4', {})
        P.update(self.root, p['slug'], job={'state': 'running', 'step': 'x', 'log': []})
        d = os.path.join(self.root, p['slug'])
        self.assertEqual([f for f in os.listdir(d) if f.endswith('.tmp')], [])
        with open(os.path.join(d, 'project.json')) as f: j = json.load(f)
        self.assertEqual(j['job']['state'], 'running'); self.assertEqual(j['rev'], 1)

    def test_list_projects(self):
        P.new_project(self.root, 'Zed.mp4', {}); P.new_project(self.root, 'Alpha.mp4', {})
        os.makedirs(os.path.join(self.root, 'queue'), exist_ok=True)
        L = P.list_projects(self.root)
        self.assertEqual([x['title'] for x in L], ['Alpha', 'Zed'])
        self.assertEqual(set(L[0]), {'slug', 'title', 'state', 'rev'})

    def test_new_project_long_title_unique(self):
        name = ('Very Long Movie Title ' * 4)[:70] + '.mkv'
        a = P.new_project(self.root, name, {})
        b = P.new_project(self.root, name, {})
        self.assertLessEqual(len(a['slug']), 60)
        self.assertTrue(b['slug'].endswith('-2')); self.assertLessEqual(len(b['slug']), 60)
        self.assertNotEqual(a['slug'], b['slug'])
        for p in (a, b): self.assertEqual(P.load(self.root, p['slug'])['slug'], p['slug'])
        self.assertEqual(sorted(os.listdir(self.root)), sorted([a['slug'], b['slug']]))

    def test_save_marks_concurrent_one_wins(self):
        import threading
        for _ in range(15):
            p = P.new_project(self.root, 'Race%d.mp4' % _, {})
            n = 8; bar = threading.Barrier(n); res = []
            def go(i):
                bar.wait()
                try: res.append(('ok', P.save_marks(self.root, p['slug'], [{'mode': 'C', 'start': i, 'end': i + 1}], 0)))
                except P.StaleRev as e: res.append(('stale', e.rev))
            ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
            [t.start() for t in ts]; [t.join() for t in ts]
            self.assertEqual([r for r in res if r[0] == 'ok'], [('ok', 1)], res)
            self.assertEqual(P.load(self.root, p['slug'])['rev'], 1)

if __name__ == '__main__':
    unittest.main()
