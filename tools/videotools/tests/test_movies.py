"""Movie tools against a scratch root: the same marker functions the Mark tool server calls."""
import json
import os
import unittest

import helpers
import projects
from videotools import tools as vt_tools

MOVIE = 'Some Film (2001).mp4'


class MoviesTest(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        self.t = self.s.tools
        open(os.path.join(self.s.movies, MOVIE), 'wb').close()
        open(os.path.join(self.s.movies, 'notes.txt'), 'wb').close()

    def movie_project(self, state='ready', marks=None):
        P = projects.new_project(self.s.root, MOVIE, projects.load_profile(self.s.root))
        slug = P['slug']
        projects.job_update(self.s.root, slug, state=state, step='draft', log=['one', 'two'])
        if marks is not None:
            projects.save_marks(self.s.root, slug, marks, 0)
        self.clear_queue()
        return slug

    def clear_queue(self):
        d = os.path.join(self.s.root, 'queue')
        for n in os.listdir(d) if os.path.isdir(d) else []:
            if n.endswith('.json'):
                os.unlink(os.path.join(d, n))

    def requests(self):
        d = os.path.join(self.s.root, 'queue')
        out = []
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            if n.endswith('.json'):
                with open(os.path.join(d, n)) as f:
                    out.append(json.load(f))
        return out

    def test_files_lists_movies_only(self):
        self.assertEqual(self.t.movie_files().split('\n'), [MOVIE])

    def test_start_queues_clean_with_extra(self):
        out = self.t.movie_start(MOVIE, mode='lucky')
        self.assertIn('started', out)
        (r,) = self.requests()
        self.assertEqual((r['kind'], r['movie'], r['mode'], r['lucky'], r['auto_render']),
                         ('clean', MOVIE, 'lucky', True, True))
        self.assertEqual(r['filters'], projects.load_profile(self.s.root))
        self.assertTrue(os.path.isdir(os.path.join(self.s.root, r['slug'])))
        self.clear_queue()
        self.t.movie_start(MOVIE, mode='quick')
        (r2,) = self.requests()
        self.assertEqual((r2['mode'], r2['lucky'], r2['auto_render']), ('quick', True, False))
        self.clear_queue()
        self.t.movie_start(MOVIE)
        (r3,) = self.requests()
        self.assertEqual((r3['mode'], r3['lucky'], r3['auto_render']), ('normal', False, False))

    def test_start_filters_json_string_and_saved(self):
        prof = projects.load_profile(self.s.root)
        out = self.t.movie_start(MOVIE, filters=json.dumps(prof))
        self.assertIn('started', out)

    def test_start_bad_mode_unknown_movie_bad_filters(self):
        self.assertTrue(self.t.movie_start(MOVIE, mode='fast').startswith('refused:'))
        self.assertTrue(self.t.movie_start('nope.mp4').startswith('refused:'))
        self.assertTrue(self.t.movie_start('notes.txt').startswith('refused:'))
        self.assertTrue(self.t.movie_start(MOVIE, filters='{not json').startswith('error:'))
        self.assertTrue(self.t.movie_start(MOVIE, filters={'bogus': 1}).startswith(('error:', 'refused:')))
        self.assertEqual(self.requests(), [])
        self.assertEqual(projects.list_projects(self.s.root), [])

    def test_start_queue_failure_removes_project(self):
        import server
        orig = projects.queue_request

        def boom(*a, **k):
            raise OSError('disk')
        projects.queue_request = boom
        try:
            out = self.t.movie_start(MOVIE)
        finally:
            projects.queue_request = orig
        self.assertTrue(out.startswith('error:'))
        self.assertEqual(projects.list_projects(self.s.root), [])

    def test_list_skips_youtube(self):
        yt = self.s.project()
        slug = self.movie_project()
        out = self.t.movie_list()
        self.assertEqual([r.split('\t')[0] for r in out.split('\n')], [slug])
        self.assertNotEqual(yt, slug)
        self.assertIn('ready', out)

    def test_list_empty(self):
        self.assertIn('no movie projects', self.t.movie_list())

    def test_show(self):
        slug = self.movie_project(marks=[
            {'id': 'a1', 'mode': 'C', 'start': 65, 'end': 70.5, 'by': 'claude', 'reason': 'Nudity'},
            {'id': 'a2', 'mode': 'M', 'start': 3, 'end': 4, 'by': 'ed', 'note': 'word'}])
        projects.job_update(self.s.root, slug, needs=['Swear still heard at 1:02'],
                            gallery={'id': 'g1', 'url': 'https://x/g/g1', 'kind': 'edges'})
        projects.add_verdicts(self.s.root, slug, [{'t': 5, 'choice': 'keep'}])
        out = self.t.movie_show(slug)
        for want in ('state: ready', 'step: draft', 'Swear still heard at 1:02', 'two', 'a1', '1:05-1:10',
                     'by ed', 'verdicts: 1', 'https://x/g/g1'):
            self.assertIn(want, out)
        self.assertTrue(self.t.movie_show('nope').startswith('error:'))

    def test_notes_queues_and_refuses_when_busy(self):
        slug = self.movie_project(marks=[{'id': 'a', 'mode': 'C', 'start': 1, 'end': 2, 'status': 'open', 'by': 'ed'}])
        self.assertIn('queued', self.t.movie_notes(slug))
        self.assertEqual(self.requests()[-1]['kind'], 'notes')
        self.assertTrue(self.t.movie_notes(slug).startswith('refused:'))

    def test_add_marks_validates_and_keeps_eds(self):
        slug = self.movie_project(marks=[{'id': 'e1', 'mode': 'C', 'start': 10, 'end': 20, 'by': 'ed', 'touched': True}])
        out = self.t.movie_add_marks(slug, [{'mode': 'M', 'start': 3, 'end': 4, 'note': 'damn'},
                                            {'mode': 'C', 'start': 10, 'end': 20}])
        self.assertIn('added', out)
        marks = projects.load(self.s.root, slug)['marks']
        self.assertEqual(marks[0], {'id': 'e1', 'mode': 'C', 'start': 10, 'end': 20, 'by': 'ed', 'touched': True})
        new = [m for m in marks if m['by'] == 'claude']
        self.assertEqual([(m['mode'], m['start']) for m in new], [('M', 3), ('C', 10)])
        self.assertEqual(projects.load(self.s.root, slug)['rev'], 2)

    def test_add_marks_keeps_job_drafted_claude_marks(self):
        slug = self.movie_project(marks=[{'id': 'c1', 'mode': 'M', 'start': 1, 'end': 2, 'by': 'claude'}])
        self.t.movie_add_marks(slug, [{'mode': 'C', 'start': 5, 'end': 6}])
        ids = [m['id'] for m in projects.load(self.s.root, slug)['marks']]
        self.assertEqual(len(ids), 2)
        self.assertIn('c1', ids)

    def test_add_marks_refusals(self):
        slug = self.movie_project()
        for bad in ([], 'x', [{'mode': 'X', 'start': 1, 'end': 2}], [{'mode': 'C', 'start': 5, 'end': 5}],
                    [{'mode': 'C', 'start': 'a', 'end': 5}], [{'mode': 'B', 'start': 1, 'end': 2}],
                    [{'mode': 'C', 'start': True, 'end': 5}], [{'mode': 'C', 'start': -1, 'end': 5}],
                    [{'mode': 'C', 'start': 1, 'end': float('inf')}], ['nope']):
            self.assertTrue(self.t.movie_add_marks(slug, bad).startswith(('refused:', 'error:')), bad)
        self.assertEqual(projects.load(self.s.root, slug)['marks'], [])
        busy = self.movie_project(state='running')
        os.makedirs(os.path.join(self.s.root, 'queue'), exist_ok=True)
        open(os.path.join(self.s.root, 'queue', 'x-%s-clean.json' % busy), 'w').write('{"slug": "%s"}' % busy)
        self.assertTrue(self.t.movie_add_marks(busy, [{'mode': 'C', 'start': 1, 'end': 2}]).startswith('refused:'))

    def test_gallery_queues(self):
        slug = self.movie_project(marks=[{'id': 'a1', 'mode': 'C', 'start': 1, 'end': 2, 'by': 'claude'}])
        self.assertIn('queued', self.t.movie_gallery(slug))
        r = self.requests()[-1]
        self.assertEqual((r['kind'], r['scope'], r['render_button']), ('gallery', 'edges', False))
        self.clear_queue()
        self.assertIn('queued', self.t.movie_gallery(slug, mark='a1'))
        self.assertEqual(self.requests()[-1]['mark'], 'a1')
        self.clear_queue()
        self.assertTrue(self.t.movie_gallery(slug, mark='zz').startswith('refused:'))

    def test_render_defaults_rev_and_queues(self):
        slug = self.movie_project(marks=[{'id': 'a1', 'mode': 'C', 'start': 1, 'end': 2, 'by': 'ed'}])
        self.assertIn('queued', self.t.movie_render(slug))
        r = self.requests()[-1]
        self.assertEqual((r['kind'], r['approved_rev']), ('render', 1))

    def test_render_refused_with_blockers_and_stale_rev(self):
        slug = self.movie_project(marks=[{'id': 'a1', 'mode': 'C', 'start': 1, 'end': 2, 'status': 'open', 'by': 'ed'}])
        out = self.t.movie_render(slug)
        self.assertTrue(out.startswith('refused: fix these first'))
        self.assertIn('Open note', out)
        self.assertIn('0:01', out)
        self.assertEqual(self.requests(), [])
        out = self.t.movie_render(slug, rev=99)
        self.assertTrue(out.startswith('refused: marks changed'))

    def test_retry_refused_and_ok(self):
        slug = self.movie_project()
        self.assertTrue(self.t.movie_retry(slug).startswith('refused:'))
        projects.job_update(self.s.root, slug, state='needs you')
        fd = os.path.join(self.s.root, 'queue', 'failed')
        os.makedirs(fd)
        with open(os.path.join(fd, 'r1-%s-clean.json' % slug), 'w') as f:
            json.dump({'slug': slug, 'kind': 'clean'}, f)
        self.assertIn('queued', self.t.movie_retry(slug))
        self.assertEqual(projects.load(self.s.root, slug)['job']['state'], 'queued')

    def test_bad_slug_never_traceback(self):
        for fn in (self.t.movie_show, self.t.movie_notes, self.t.movie_gallery, self.t.movie_render,
                   self.t.movie_retry):
            out = fn('../etc')
            self.assertTrue(out.startswith(('error:', 'refused:')), out)
            self.assertNotIn('Traceback', out)

    def test_names(self):
        for n in ('movie_files', 'movie_list', 'movie_show', 'movie_start', 'movie_notes', 'movie_add_marks',
                  'movie_gallery', 'movie_render', 'movie_retry'):
            self.assertIn(n, vt_tools.TOOL_NAMES)
            self.assertTrue(callable(getattr(self.t, n)))


if __name__ == '__main__':
    unittest.main()
