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

    def test_verdict_is_the_nearest_answer(self):
        p = {'ed_verdicts': [{'t': 10.0, 'choice': 'keep'}, {'t': 10.5, 'choice': 'skip'}]}
        self.assertEqual(P.verdict(p, 10.1), 'keep')
        self.assertEqual(P.verdict(p, 10.4), 'skip')
        self.assertIsNone(P.verdict(p, 11.0))

    def test_ed_verdicts_newest_wins_and_clean_spans(self):
        # Ed 2026-12-17: his Clean / Not clean is final; kept per film time, newest wins
        slug = P.new_project(self.root, 'A.mp4', {})['slug']
        P.add_verdicts(self.root, slug, [{'t': 10.0, 'choice': 'keep'}, {'t': 10.5, 'choice': 'keep'},
                                         {'t': 20.0, 'choice': 'skip'}, {'t': 30.0, 'choice': None}])
        P.add_verdicts(self.root, slug, [{'t': 20.02, 'choice': 'keep'}])
        proj = P.load(self.root, slug)
        self.assertEqual([(v['t'], v['choice']) for v in proj['ed_verdicts']],
                         [(10.0, 'keep'), (10.5, 'keep'), (20.02, 'keep')])
        self.assertEqual(P.clean_spans(proj), [(9.75, 10.75), (19.77, 20.27)])
        self.assertTrue(P.answered(proj, 10.3))
        self.assertFalse(P.answered(proj, 15.0))
        self.assertEqual(P.clean_spans({}), [])

    def test_new_project_removes_folder_if_first_write_fails(self):
        with mock.patch.object(P, '_write', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                P.new_project(self.root, 'Movie.mp4', {})
        self.assertFalse(os.path.exists(os.path.join(self.root, 'movie')))

    def test_queue_kind_render_accepted(self):
        p = P.new_project(self.root, 'A.mp4', {})
        snap = {'approved_rev': 3, 'marks': [{'id': 'c1', 'mode': 'C', 'start': 1, 'end': 2}],
                'words': [], 'title': 'A', 'movie': 'A.mp4'}
        path = P.queue_request(self.root, 'render', p['slug'], snap)
        self.assertTrue(os.path.basename(path).endswith('-%s-render.json' % p['slug']))
        with open(path) as f:
            body = json.load(f)
        self.assertEqual((body['kind'], body['marks'], body['approved_rev']),
                         ('render', snap['marks'], 3))
        with self.assertRaises(ValueError):
            P.queue_request(self.root, 'nope', p['slug'], {})

    def test_queue_accepts_yt_kinds(self):
        p = P.new_project(self.root, 'A.mp4', {})
        for kind in ('yt_start', 'yt_continue', 'yt_render', 'yt_notes'):
            path = P.queue_request(self.root, kind, p['slug'], {})
            self.assertTrue(os.path.basename(path).endswith('-%s-%s.json' % (p['slug'], kind)))

    def test_list_skips_youtube(self):
        P.new_project(self.root, 'Movie.mp4', {})
        os.makedirs(os.path.join(self.root, 'yt'))
        with open(os.path.join(self.root, 'yt', 'project.json'), 'w') as f:
            json.dump({'kind': 'youtube', 'title': 'Vid', 'slug': 'yt', 'rev': 1, 'job': {'state': 'new'}}, f)
        self.assertEqual([x['title'] for x in P.list_projects(self.root)], ['Movie'])

    def test_queue_request_lucky_kind(self):
        p = P.new_project(self.root, 'A.mp4', {})
        path = P.queue_request(self.root, 'lucky', p['slug'], {})
        self.assertTrue(os.path.basename(path).endswith('-%s-lucky.json' % p['slug']))

    def test_failed_render_request_is_retried_like_the_others(self):
        p = P.new_project(self.root, 'A.mp4', {})
        path = P.queue_request(self.root, 'render', p['slug'], {'marks': []})
        failed = os.path.join(self.root, 'queue', 'failed')
        os.makedirs(failed)
        os.replace(path, os.path.join(failed, os.path.basename(path)))
        P.job_update(self.root, p['slug'], state='needs you')
        self.assertEqual(P.retry_request(self.root, p['slug']), os.path.basename(path))
        self.assertTrue(os.path.exists(path))

    def test_add_render_appends_once_without_rev_bump(self):
        p = P.new_project(self.root, 'A.mp4', {})
        slug = p['slug']
        rev = P.load(self.root, slug)['rev']
        e = {'n': 1, 'file': '/videos/out/A - Clean.mp4', 'made_at': '2026-12-16T10:00:00Z',
             'approved_rev': 3, 'length': 90.0, 'checks': {'file': []}}
        self.assertTrue(P.add_render(self.root, slug, e))
        self.assertFalse(P.add_render(self.root, slug, dict(e)))
        self.assertTrue(P.add_render(self.root, slug, dict(e, n=2, file='/videos/out/A - Clean 2.mp4')))
        proj = P.load(self.root, slug)
        self.assertEqual([r['n'] for r in proj['renders']], [1, 2])
        self.assertEqual(proj['rev'], rev)
        # the same file recorded early (checks not run yet) is completed, not repeated
        early = dict(e, n=3, file='/videos/out/A - Clean 3.mp4', checks=None)
        self.assertTrue(P.add_render(self.root, slug, early))
        self.assertTrue(P.add_render(self.root, slug, dict(early, checks={'file': []})))
        proj = P.load(self.root, slug)
        self.assertEqual([(r['n'], r['checks']) for r in proj['renders']][-1], (3, {'file': []}))
        self.assertEqual(len(proj['renders']), 3)

    def test_job_update_records_the_request(self):
        p = P.new_project(self.root, 'A.mp4', {})
        P.job_update(self.root, p['slug'], state='running', request='x-a-clean.json')
        self.assertEqual(P.load(self.root, p['slug'])['job']['request'], 'x-a-clean.json')

    def test_slugify_brackets(self):
        self.assertEqual(P.slugify('Halloween (2007) [Bluray-1080p]'), 'halloween-2007-bluray-1080p')
        self.assertEqual(P.slugify('../x'), 'x')
        self.assertEqual(P.slugify('***'), 'project')
        self.assertLessEqual(len(P.slugify('a' * 200)), 60)

    def test_mark_drafts_deleted_no_rev_bump(self):
        p = P.new_project(self.root, 'A.mp4', {})
        slug = p['slug']
        P.add_draft(self.root, slug, {'name': 'A - draft 1 (low-res).mp4', 'n': 1})
        P.add_draft(self.root, slug, {'name': 'A - draft 2 (low-res).mp4', 'n': 2})
        rev = P.load(self.root, slug)['rev']
        got = P.mark_drafts_deleted(self.root, slug, ['A - draft 1 (low-res).mp4', 'nope.mp4'])
        drafts = P.load(self.root, slug)['drafts']
        self.assertEqual([(d['n'], d.get('deleted', False)) for d in drafts], [(1, True), (2, False)])
        self.assertEqual(P.load(self.root, slug)['rev'], rev)
        self.assertEqual(got['rev'], rev)

    def test_new_draft_replaces_a_deleted_record_of_the_same_name(self):
        slug = P.new_project(self.root, 'A.mp4', {})['slug']
        name = 'A - draft 1 (low-res).mp4'
        P.add_draft(self.root, slug, {'name': name, 'n': 1, 'made_at': 'old'})
        P.mark_drafts_deleted(self.root, slug, [name])
        self.assertTrue(P.add_draft(self.root, slug, {'name': name, 'n': 1, 'made_at': 'new'}))
        d = P.load(self.root, slug)['drafts']
        self.assertEqual([(x['made_at'], x.get('deleted', False)) for x in d], [('new', False)])
        self.assertFalse(P.add_draft(self.root, slug, {'name': name, 'n': 1, 'made_at': 'new'}))

    def test_reused_number_replaces_a_stale_live_record(self):
        slug = P.new_project(self.root, 'A.mp4', {})['slug']
        name = 'A - draft 2 (low-res).mp4'
        P.add_draft(self.root, slug, {'name': name, 'n': 2, 'made_at': 'old', 'from_rev': 1})
        self.assertTrue(P.add_draft(self.root, slug, {'name': name, 'n': 2, 'made_at': 'new', 'from_rev': 5}))
        d = P.load(self.root, slug)['drafts']
        self.assertEqual([(x['made_at'], x['from_rev']) for x in d], [('new', 5)])

    def test_title_from_file(self):
        self.assertEqual(P.title_from_file('Halloween (2007) [Bluray-1080p].mkv'), 'Halloween (2007)')
        self.assertEqual(P.title_from_file("Rob Zombie's Halloween - (The 1978 Cut).m4v"), "Rob Zombie's Halloween -")
        self.assertEqual(P.title_from_file('Jerry Maguire 1996.mkv'), 'Jerry Maguire 1996')

    def test_new_project_unique_slug(self):
        a = P.new_project(self.root, 'Halloween (2007) [Bluray-1080p].mkv', {'x': 1})
        b = P.new_project(self.root, 'Halloween (2007) [Bluray-1080p].mkv', {'x': 1})
        self.assertEqual(a['slug'], 'halloween-2007'); self.assertEqual(b['slug'], 'halloween-2007-2')
        self.assertEqual(a['source'], {'file': '/videos/in/movies/Halloween (2007) [Bluray-1080p].mkv'})
        self.assertEqual(a['job']['state'], 'queued'); self.assertEqual(a['rev'], 0)
        self.assertFalse(a['music_tools'])
        self.assertEqual(P.load(self.root, 'halloween-2007')['title'], 'Halloween (2007)')

    def test_save_marks_bumps_rev(self):
        p = P.new_project(self.root, 'A.mp4', {})
        r = P.save_marks(self.root, p['slug'], [{'mode': 'C', 'start': 1, 'end': 2}], 0)
        self.assertEqual(r, 1)
        self.assertEqual(P.load(self.root, p['slug'])['marks'][0]['mode'], 'C')
        self.assertEqual(P.save_marks(self.root, p['slug'], [], None), 2)

    def test_save_marks_with_lock_file_not_writable(self):
        # the runner (another user) makes .lock first; the mark tool can only read it
        p = P.new_project(self.root, 'A.mp4', {})
        lk = os.path.join(self.root, p['slug'], '.lock')
        open(lk, 'a').close(); os.chmod(lk, 0o444)
        self.assertEqual(P.save_marks(self.root, p['slug'], [], 0), 1)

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


class JobState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        self.slug = P.new_project(self.root, 'Movie.mp4', {})['slug']
    def tearDown(self): self.tmp.cleanup()
    def marks(self): return P.load(self.root, self.slug)['marks']

    def test_job_update_keeps_rev(self):
        P.save_marks(self.root, self.slug, [], 0)
        p = P.job_update(self.root, self.slug, state='running', step='words', log='hi', needs=['a'])
        self.assertEqual(p['rev'], 1)
        j = P.load(self.root, self.slug)
        self.assertEqual(j['rev'], 1)
        self.assertEqual((j['job']['state'], j['job']['step'], j['job']['log'], j['job']['needs']), ('running', 'words', ['hi'], ['a']))
        self.assertRegex(j['job']['updated'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        P.job_update(self.root, self.slug, log=['x', 'y'])
        j = P.load(self.root, self.slug)['job']
        self.assertEqual((j['state'], j['log'], j['needs']), ('running', ['hi', 'x', 'y'], ['a']))
        P.set_job_state(self.root, self.slug, 'done')
        self.assertEqual(P.load(self.root, self.slug)['rev'], 1)

    def test_add_needs_appends_dedups_keeps_rev(self):
        P.save_marks(self.root, self.slug, [], 0)
        P.job_update(self.root, self.slug, needs=['a'])
        P.add_needs(self.root, self.slug, ['b', 'a'])
        P.add_needs(self.root, self.slug, ['b', 'c'])
        j = P.load(self.root, self.slug)
        self.assertEqual((j['job']['needs'], j['rev']), (['a', 'b', 'c'], 1))

    def test_remove_needs_drops_lines_keeps_rev(self):
        P.save_marks(self.root, self.slug, [], 0)
        P.job_update(self.root, self.slug, needs=['a', 'b', 'c'])
        self.assertEqual(P.remove_needs(self.root, self.slug, ['b', 'x']), ['b'])
        self.assertEqual(P.remove_needs(self.root, self.slug, ['b']), [])
        j = P.load(self.root, self.slug)
        self.assertEqual((j['job']['needs'], j['rev']), (['a', 'c'], 1))

    def test_set_guide_items_keeps_rev(self):
        P.save_marks(self.root, self.slug, [], 0)
        g = [{'text': 'nudity', 'sources': ['x'], 'found_mark_id': None}]
        P.set_guide_items(self.root, self.slug, g)
        j = P.load(self.root, self.slug)
        self.assertEqual((j['guide_items'], j['rev']), (g, 1))

    def test_merge_reports_ids_in_order(self):
        P.save_marks(self.root, self.slug, [{'id': 'old1', 'by': 'claude', 'mode': 'C', 'start': 1, 'end': 2}], 0)
        ids = ['stale']
        P.merge_claude_marks(self.root, self.slug, [{'mode': 'M', 'start': 5, 'end': 6},
                                                    {'mode': 'C', 'start': 1, 'end': 2}], ids)
        self.assertEqual(ids[1], 'old1')
        self.assertEqual(ids, [m['id'] for m in self.marks()])

    def test_merge_same_marks_again_keeps_rev(self):
        P.save_marks(self.root, self.slug, [], 0)
        new = [{'mode': 'C', 'start': 1, 'end': 2, 'reason': 'nudity'}]
        r1 = P.merge_claude_marks(self.root, self.slug, new)
        self.assertEqual(P.merge_claude_marks(self.root, self.slug, new), r1)
        self.assertEqual(len(self.marks()), 1)

    def test_merge_does_not_repeat_a_touched_claude_mark(self):
        P.save_marks(self.root, self.slug, [{'id': 't1', 'by': 'claude', 'touched': True, 'mode': 'C',
                                             'start': 1, 'end': 2, 'note': 'Ed: widen', 'status': 'open'}], 0)
        ids = []
        P.merge_claude_marks(self.root, self.slug, [{'mode': 'C', 'start': 1, 'end': 2},
                                                    {'mode': 'C', 'start': 1, 'end': 2},
                                                    {'mode': 'M', 'start': 3, 'end': 4}], ids)
        m = self.marks()
        self.assertEqual([x['mode'] for x in m], ['C', 'C', 'M'])
        self.assertEqual(ids[0], 't1')
        self.assertEqual(len(set(ids)), 3)

    def test_set_guide_found_keeps_rev_and_matches_text(self):
        P.save_marks(self.root, self.slug, [], 0)
        P.set_guide_items(self.root, self.slug, [{'text': 'Nudity, 40 min', 'found_mark_id': None},
                                                 {'text': 'sex scene', 'found_mark_id': None}])
        self.assertEqual(P.set_guide_found(self.root, self.slug, {' nudity, 40 MIN ': 'm1', 'other': 'm2'}), 1)
        j = P.load(self.root, self.slug)
        self.assertEqual([g['found_mark_id'] for g in j['guide_items']], ['m1', None])
        self.assertEqual(j['rev'], 1)

    def test_set_words_keeps_rev(self):
        P.save_marks(self.root, self.slug, [], 0)
        w = [{'word': 'fuck', 'cat': 'profanity', 't': 1.0, 'end': 1.3, 'muted': True}]
        P.set_words(self.root, self.slug, w)
        j = P.load(self.root, self.slug)
        self.assertEqual((j['words'], j['rev']), (w, 1))

    def test_job_log_capped_200(self):
        P.job_update(self.root, self.slug, log=['l%d' % i for i in range(150)])
        P.job_update(self.root, self.slug, log=['m%d' % i for i in range(150)])
        log = P.load(self.root, self.slug)['job']['log']
        self.assertEqual(len(log), 200); self.assertEqual((log[0], log[-1]), ('l100', 'm149'))

    def test_merge_keeps_ed_marks_and_touched_claude_marks(self):
        old = [{'id': 'e1', 'by': 'ed', 'mode': 'cut', 'start': 1, 'end': 2, 'status': 'open'},
               {'id': 'c1', 'by': 'claude', 'mode': 'cut', 'start': 3, 'end': 4, 'status': 'open'},
               {'id': 'c2', 'by': 'claude', 'mode': 'cut', 'start': 5, 'end': 6, 'status': 'open', 'touched': True},
               {'id': 'c3', 'by': 'claude', 'mode': 'cut', 'start': 7, 'end': 8, 'status': 'ok'},
               {'id': 'c4', 'by': 'claude', 'mode': 'cut', 'start': 9, 'end': 10, 'status': 'done'},
               {'id': 'c5', 'by': 'claude', 'mode': 'cut', 'start': 11, 'end': 12, 'status': 'missing'}]
        P.save_marks(self.root, self.slug, old, 0)
        P.merge_claude_marks(self.root, self.slug, [{'mode': 'mute', 'start': 20, 'end': 21, 'by': 'ed'}])
        m = self.marks()
        self.assertEqual([x['id'] for x in m[:4]], ['e1', 'c2', 'c3', 'c4'])
        self.assertEqual(len(m), 5)
        self.assertEqual((m[4]['by'], m[4]['start']), ('claude', 20))

    def test_merge_bumps_rev_once(self):
        P.save_marks(self.root, self.slug, [{'by': 'claude', 'status': 'open'}], 0)
        self.assertEqual(P.merge_claude_marks(self.root, self.slug, [{'mode': 'cut', 'start': 1, 'end': 2}] * 3), 2)
        self.assertEqual(P.load(self.root, self.slug)['rev'], 2)

    def test_ed_save_with_old_rev_after_job_update_succeeds(self):
        P.job_update(self.root, self.slug, state='running', log='a')
        P.job_update(self.root, self.slug, step='words')
        self.assertEqual(P.save_marks(self.root, self.slug, [{'by': 'ed'}], 0), 1)
        with self.assertRaises(P.StaleRev): P.save_marks(self.root, self.slug, [], 0)

    def test_update_marks_assigns_ids_and_persists(self):
        P.save_marks(self.root, self.slug, [{'by': 'ed'}, {'id': 'keep', 'by': 'ed'}], 0)
        seen = []
        rev = P.update_marks(self.root, self.slug, lambda ms: (seen.append([dict(m) for m in ms]), ms)[1])
        self.assertEqual(rev, 2)
        self.assertRegex(seen[0][0]['id'], r'^m[0-9a-f]{8}$'); self.assertEqual(seen[0][1]['id'], 'keep')
        self.assertEqual(self.marks()[0]['id'], seen[0][0]['id'])

    def test_merge_keeps_id_of_matching_replaced_mark(self):
        P.save_marks(self.root, self.slug, [{'id': 'old1', 'by': 'claude', 'mode': 'cut', 'start': 1, 'end': 2, 'status': 'open'},
                                            {'id': 'old2', 'by': 'claude', 'mode': 'cut', 'start': 5, 'end': 6, 'status': 'open'}], 0)
        P.merge_claude_marks(self.root, self.slug, [{'mode': 'cut', 'start': 1, 'end': 2}, {'mode': 'cut', 'start': 1, 'end': 3}])
        m = self.marks()
        self.assertEqual(m[0]['id'], 'old1')
        self.assertRegex(m[1]['id'], r'^m[0-9a-f]{8}$'); self.assertNotIn(m[1]['id'], ('old1', 'old2'))
