"""The tools of videotools/more.py against a scratch root."""
import json
import os
import unittest
from unittest import mock

import helpers
from videotools import more
from youtube import edit, presets
from jobrun import approval, pan
import projects


def touch(*p, data=b'x'):
    f = os.path.join(*p)
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f, 'wb') as h:
        h.write(data)
    return f


class More(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        self.t = self.s.tools

    def ed(self, slug):
        return edit.load(self.s.root, slug)

    def movie(self, marks=()):
        slug = projects.new_project(self.s.root, 'Film (2020).mp4', projects.load_profile(self.s.root))['slug']
        projects.job_update(self.s.root, slug, state='ready')
        projects.save_marks(self.s.root, slug, list(marks), None)
        return slug

    # files
    def test_files(self):
        touch(self.s.lib, 'photos', 'Family day.png')
        touch(self.s.lib, 'music', 'song.mp3')
        touch(self.s.lib, 'editor', 'secret.png')
        touch(self.s.lib, 'photos', '.hidden.png')
        self.assertIn('library/photos/Family day.png\tpicture', self.t.files('picture'))
        self.assertIn('library/music/song.mp3', self.t.files('music'))
        self.assertIn('Family day', self.t.files(search='family'))
        for out in (self.t.files(search='png'), self.t.files(folder='library')):
            self.assertNotIn('secret', out)
            self.assertNotIn('hidden', out)
        for bad in (self.t.files('exe'), self.t.files(folder='../..'), self.t.files(folder='library/editor')):
            self.assertTrue(bad.startswith('error'), bad)

    def test_a_listed_path_works_in_add_set_and_cover(self):
        slug = self.s.project()
        touch(self.s.lib, 'photos', 'a.png')
        self.assertIn('added', self.t.yt_add(slug, 'picture', 0, 1, params={'file': 'library/photos/a.png'}))
        self.assertEqual(self.ed(slug)['items'][0]['params']['file'], '/videos/library/photos/a.png')
        self.assertIn('set', self.t.yt_set(slug, 1, file='library/photos/a.png'))
        self.assertIn('a.png', self.t.yt_cover(slug, file='library/photos/a.png'))

    def test_free(self):
        hit = {'title': 'Sunrise', 'source': 'commons', 'license': 'CC0', 'author': 'A', 'url': 'https://x/y.jpg'}
        self.t._media()
        import importlib
        free = importlib.import_module('youtube.free')
        with mock.patch.object(free, 'search', return_value=[hit]):
            out = self.t.free_find('photos', 'sunrise')
        tok = out.split('\t')[0]
        self.assertNotIn('https://', out)
        with mock.patch.object(free, 'fetch', return_value=touch(self.s.lib, 'photos', 'free', 'sun.jpg')):
            self.assertIn('saved library/photos/free/sun.jpg', self.t.free_get(tok))
        self.assertTrue(self.t.free_get('nope').startswith('error'))
        self.assertTrue(self.t.free_find('films', 'x').startswith('error'))

    def test_upload_link(self):
        self.assertTrue(self.t.upload_link('sound').endswith('/upload?kind=sound'))
        self.assertTrue(self.t.upload_link('photo').endswith('/upload?kind=picture'))
        self.assertTrue(self.t.upload_link('x').startswith('error'))

    def test_recordings_and_presets(self):
        self.assertIn('no recordings', self.t.yt_recordings())
        touch(self.s.drop, 'a.mp4')
        touch(self.s.drop, 'b.mp4')
        slug = self.s.project(state='ready')            # made from a.mp4
        out = self.t.yt_recordings()
        self.assertRegex(out, r'a\.mp4\t.*started: %s' % slug)
        self.assertRegex(out, r'b\.mp4\t.*not started')
        self.assertIn('no presets', self.t.yt_presets())
        presets.save(self.s.root, 'Show', {'options': {'captions': True, 'broll': 'mine', 'look': False}, 'start_words': '', 'end_words': ''})
        self.assertIn('Show\tbroll=mine, captions', self.t.yt_presets())

    def quick(self, *a, **k):
        """quick_edit with everything outside faked -> (answer, spec it would run)."""
        got = {}
        info = {'dur': 100.0, 'transfer': k.pop('transfer', None)}
        with mock.patch.object(self.t, '_quick_probe', return_value=info), mock.patch.object(self.t, '_quick_free', return_value=k.pop('busy', None)), \
                mock.patch.object(self.t, '_labcli', side_effect=lambda c, b, r=None: got.update(look=b)), \
                mock.patch.object(self.t, '_quick_start', side_effect=lambda d, sp: got.update(spec=sp, dir=d) or 'ran'):
            return self.t.quick_edit(*a, **k), got

    def test_quick_edit_specs(self):
        touch(self.s.drop, 'My talk.mp4')
        touch(self.s.lib, 'intro', 'i.mp4')
        touch(self.s.lib, 'photos', 'c.jpg')
        out, g = self.quick('My talk.mp4', cut='0:10-0:20, 1:00 - 1:05.5')
        self.assertEqual((out, g['spec']['cuts'], g['spec']['name']), ('ran', [[10, 20], [60, 65.5]], 'My talk - edited'))
        self.assertFalse(any(g['spec'].get(x) for x in ('mutes', 'volume', 'intro', 'outro', 'cover')))
        self.assertEqual(self.quick('My talk.mp4', keep=['0:30-end'])[1]['spec']['cuts'], [[0.0, 30]])
        self.assertEqual(self.quick('My talk.mp4', mute=[[5, 6.5]])[1]['spec']['mutes'], [[5, 6.5]])
        sp = self.quick('My talk.mp4', volume=True, intro='library/intro/i.mp4', cover='library/photos/c.jpg')[1]['spec']
        self.assertEqual((sp['volume'], sp['intro'], sp['cover']), (True, '/videos/library/intro/i.mp4', '/videos/library/photos/c.jpg'))
        out, g = self.quick('My talk.mp4', look={'brightness': 10, 'sharpness': 5})
        self.assertEqual(g['look']['sides'], [{'bars': {'brightness': 10}, 'detail': {'sharpness': 5}}])
        self.assertTrue(os.path.islink(os.path.join(g['dir'], 'src.mp4')))
        self.assertEqual(self.quick('My talk.mp4', auto_look='autolevels', look_time='0:09')[1]['look']['t'], 9)

    def test_quick_edit_refusals_start_nothing(self):
        touch(self.s.drop, 'a.mp4')
        for k in ({}, {'cut': '1-2', 'keep': '3-4'}, {'cut': '20-10'}, {'cut': 'soon'}, {'cut': '1:30-3:00'}, {'cut': '5'}, {'look': 'x'},
                  {'intro': 'library/intro/none.mp4'}, {'cover': '../../etc/passwd'}, {'cut': '1-2', 'transfer': 'arib-std-b67'}):
            out, g = self.quick('a.mp4', **k)
            self.assertTrue(out.startswith('error'), (k, out))
            self.assertEqual(g, {})
        self.assertTrue(self.quick('a.mp4', cut='1-2', busy='a heavy job is running (x)')[0].startswith('refused'))
        self.assertEqual(self.quick('a.mp4', mute='1-2', transfer='arib-std-b67')[0], 'ran')       # the picture is only copied

    def test_quick_join_and_sound(self):
        touch(self.s.drop, 'a.mp4')
        touch(self.s.drop, 'b.mp4')
        with mock.patch.object(self.t, '_quick_free', return_value=None), mock.patch.object(self.t, '_quick_probe', return_value={'dur': 90.0}), \
                mock.patch.object(self.t, '_quick_start', side_effect=lambda d, sp: json.dumps(sp)):
            j = json.loads(self.t.quick_join(['b.mp4', 'in/youtube/a.mp4']))
            self.assertEqual((j['files'], j['name']), (['/videos/in/youtube/b.mp4', '/videos/in/youtube/a.mp4'], 'b - joined'))
            self.assertTrue(self.t.quick_join(['a.mp4']).startswith('error'))
            self.assertEqual(json.loads(self.t.quick_sound('a.mp4', '1:00-1:10'))['span'], [60, 70])
            self.assertIsNone(json.loads(self.t.quick_sound('a.mp4'))['span'])
            c = json.loads(self.t.quick_clean('a.mp4', 'Dry', '1:00-1:10'))
            self.assertEqual((c['do'], c['strength'], c['span'], c['name']), ('clean', 'dry', [60, 70], 'a - clean test'))
            c = json.loads(self.t.quick_clean('a.mp4'))
            self.assertEqual((c['strength'], c['span'], c['name']), ('strong', None, 'a - clean'))
            for bad in (('a.mp4', 'loud'), ('a.mp4', 'light', '0:01-0:02, 0:03-0:04')):
                self.assertTrue(self.t.quick_clean(*bad).startswith('error'), bad)

    def test_quick_status(self):
        self.assertIn('no quick jobs', self.t.quick_status())
        for n, st in (('1', None), ('2', {'state': 'done', 'text': json.dumps({'file': '/videos/out/x - edited.mp4', 'dur': 65, 'joins': [10.2], 'picture': 'copied'})}),
                      ('3', {'state': 'failed', 'text': 'no sound'})):
            touch(self.t._quick, n, 'spec.json', data=json.dumps({'name': 'job ' + n}).encode())
            if st:
                touch(self.t._quick, n, 'state.json', data=json.dumps(st).encode())
        out = self.t.quick_status()
        self.assertIn('job 1: stopped early', out)
        self.assertIn('job 2: saved /videos/out/x - edited.mp4 (1:05 long); picture copied\ncheck the joins at 0:10', out)
        self.assertIn('job 3: refused: no sound', out)

    def test_embed_cover(self):
        import types
        touch(self.s.drop, 'My talk.mp4')
        touch(self.s.lib, 'thumbnails', 'c.jpg')
        ok = types.SimpleNamespace(returncode=0, stdout='/videos/out/My talk - with cover.mp4\n', stderr='')
        with mock.patch.object(more, '_container_run', return_value=ok) as run:
            for bad in (self.t.yt_embed_cover('no.mp4', 'library/thumbnails/c.jpg'), self.t.yt_embed_cover('My talk.mp4', 'library/thumbnails/x.jpg'),
                        self.t.yt_embed_cover('My talk.mp4', 'in/youtube/My talk.mp4'), self.t.yt_embed_cover('../../etc/passwd', 'library/thumbnails/c.jpg'),
                        self.t.yt_embed_cover('', '')):
                self.assertTrue(bad.startswith('error'), bad)
            self.assertFalse(run.called)
            out = self.t.yt_embed_cover('My talk.mp4', 'library/thumbnails/c.jpg')
            self.assertIn('saved /videos/out/My talk - with cover.mp4', out)
            self.assertIn('My talk - with cover.jpg', out)
            self.assertEqual(run.call_args[0][0][2:], ['/videos/in/youtube/My talk.mp4', '/videos/library/thumbnails/c.jpg', '/videos/out'])
            run.return_value = types.SimpleNamespace(returncode=3, stdout='', stderr='its sound is vorbis')
            self.assertEqual(self.t.yt_embed_cover('in/youtube/My talk.mp4', '/videos/library/thumbnails/c.jpg'), 'refused: its sound is vorbis')
        self.assertEqual(self.s.queue(), [])

    def test_embed_cover_slow_one_is_told_later_and_runs_once(self):
        import threading
        import types
        touch(self.s.drop, 'a.mp4')
        touch(self.s.lib, 'photos', 'c.jpg')
        gate = threading.Event()

        def slow(argv, timeout):
            gate.wait(5)
            return types.SimpleNamespace(returncode=0, stdout='/videos/out/a - with cover.mp4\n', stderr='')
        with mock.patch.object(more, '_container_run', side_effect=slow) as run, mock.patch.object(more, 'EMBED_WAIT', 0.05):
            self.assertIn('still working', self.t.yt_embed_cover('a.mp4', 'library/photos/c.jpg'))
            self.assertIn('still working', self.t.yt_embed_cover('a.mp4', 'library/photos/c.jpg'))
            touch(self.s.drop, 'b.mp4')
            self.assertTrue(self.t.yt_embed_cover('b.mp4', 'library/photos/c.jpg').startswith('refused'))
            gate.set()
            with mock.patch.object(more, 'EMBED_WAIT', 5):
                self.assertIn('saved', self.t.yt_embed_cover('a.mp4', 'library/photos/c.jpg'))
            self.assertEqual(run.call_count, 1)

    # exact times
    def test_exact_times(self):
        slug = self.s.project()                                            # words at 0-0.5, 1-1.5, 2-2.5 ...
        self.assertIn('added', self.t.yt_add(slug, 'text', params={'text': 'Hi'}, start_time='1.2', end_time='0:02.25'))
        it = self.ed(slug)['items'][0]
        self.assertEqual((it['start_word'], it['end_word'], it['params']), (1, 2, {'text': 'Hi', 't0': 1.2, 't1': 2.25}))
        self.assertIn('set', self.t.yt_set(slug, 1, start_time='3.6', end_time='3.9'))         # between two words: the nearest one
        it = self.ed(slug)['items'][0]
        self.assertEqual((it['start_word'], it['params']['t0'], it['params']['text']), (3, 3.6, 'Hi'))
        for bad in (self.t.yt_add(slug, 'cut', start_time='2', end_time='1'), self.t.yt_add(slug, 'cut', start_time='1'),
                    self.t.yt_add(slug, 'cut', start_time='1', end_time='99'), self.t.yt_add(slug, 'cut')):
            self.assertTrue(bad.startswith('error'), bad)

    # undo
    def test_undo_chain_and_refusal(self):
        slug = self.s.project()
        self.assertTrue(self.t.yt_undo(slug).startswith('refused'))
        self.t.yt_add(slug, 'cut', 0, 1)
        self.t.yt_add(slug, 'mute', 2, 3)
        self.t.yt_drop(slug, 1)
        self.t.yt_add(slug, 'cut', 99, 100)                                 # refused: nothing to remember
        self.assertIn('dropped item 1', self.t.yt_undo(slug))
        self.assertEqual([i['kind'] for i in self.ed(slug)['items']], ['cut', 'mute'])
        self.assertEqual(self.ed(slug)['deleted'], [])
        self.assertIn('added mute', self.t.yt_undo(slug))
        ed = self.ed(slug)
        edit.save(self.s.root, slug, ed, ed['rev'])                          # Ed changes it on the page
        self.assertIn('changed since', self.t.yt_undo(slug))
        self.assertEqual(len(self.ed(slug)['items']), 1)

    def test_undo_never_jumps_over_someone_elses_change(self):
        slug = self.s.project()
        self.t.yt_add(slug, 'cut', 0, 1)
        ed = self.ed(slug)
        ed['items'][0]['end_word'] = 2                                       # Ed on the page, between the two chat changes
        edit.save(self.s.root, slug, ed, ed['rev'])
        self.t.yt_add(slug, 'mute', 3, 4)
        self.assertIn('undone', self.t.yt_undo(slug))
        self.assertIn('changed since', self.t.yt_undo(slug))
        self.assertEqual(self.ed(slug)['items'][0]['end_word'], 2)

    # movie marks
    def test_blur_and_pan_marks_are_ready_to_render(self):
        slug = self.movie()
        out = self.t.movie_add_marks(slug, [
            {'mode': 'B', 'start': 10, 'end': 12, 'box': {'x': .2, 'y': .4, 'w': .2, 'h': .2}},
            {'mode': 'B', 'start': 20, 'end': 22, 'shape': 'rect', 'path': [{'t': 22, 'x': .5, 'y': .5, 'w': .1, 'h': .1},
                                                                           {'t': 20, 'x': .1, 'y': .1, 'w': .1, 'h': .1}]},
            {'mode': 'P', 'start': 30, 'end': 33, 'pan': {'keep': 'up', 'line': .6, 'centre': .3}}])
        self.assertIn('added 3', out)
        P = projects.load(self.s.root, slug)
        self.assertEqual(approval.blockers(P), [])
        b, r, p = P['marks']
        self.assertEqual({k: b['pts'][0][k] for k in 'xywh'}, {'x': .3, 'y': .5, 'w': .2, 'h': .2})       # stored as its centre
        self.assertEqual([q['t'] for q in r['pts']], [20.0, 22.0])
        crop = pan.pan_crop(pan.pan_edge(p, 31), pan.pan_size(p))
        self.assertLessEqual(crop['y'] + crop['h'], .6 + 1e-6)                                             # nothing below the line shows

    def test_every_pan_direction_hides_the_other_side(self):
        for keep, line in (('up', .5), ('down', .4), ('left', .7), ('right', .3)):
            q = more.pan_points({'start': 0, 'pan': {'keep': keep, 'line': line}}, 'x')
            m = {'pts': q}
            c = pan.pan_crop(pan.pan_edge(m, 0), pan.pan_size(m))
            lo, hi = (c['y'], c['y'] + c['h']) if keep in ('up', 'down') else (c['x'], c['x'] + c['w'])
            self.assertTrue(hi <= line + 1e-6 if keep in ('up', 'left') else lo >= line - 1e-6, (keep, c))

    def test_bad_shapes_write_nothing(self):
        slug = self.movie()
        for m in ({'mode': 'B', 'start': 1, 'end': 2}, {'mode': 'B', 'start': 1, 'end': 2, 'box': {'x': .9, 'y': 0, 'w': .5, 'h': .1}},
                  {'mode': 'B', 'start': 1, 'end': 2, 'path': [{'t': 9, 'x': 0, 'y': 0, 'w': .1, 'h': .1}]},
                  {'mode': 'P', 'start': 1, 'end': 2, 'pan': {'keep': 'up', 'line': .1}}, {'mode': 'P', 'start': 1, 'end': 2}):
            self.assertTrue(self.t.movie_add_marks(slug, [m]).startswith('error'), m)
        self.assertEqual(projects.load(self.s.root, slug)['marks'], [])

    def test_change_delete_undo_and_eds_marks(self):
        slug = self.movie([{'id': 'c1', 'mode': 'C', 'start': 5, 'end': 9, 'by': 'claude'}, {'id': 'e1', 'mode': 'M', 'start': 1, 'end': 2, 'by': 'ed'}])
        get = lambda: {m['id']: m for m in projects.load(self.s.root, slug)['marks']}
        self.assertIn('changed', self.t.movie_change_mark(slug, 'c1', end=8.5))
        self.assertEqual((get()['c1']['end'], get()['c1']['touched']), (8.5, True))
        self.assertIn('changed', self.t.movie_change_mark(slug, 'c1', mode='B', box={'x': 0, 'y': 0, 'w': .5, 'h': .5}))
        self.assertTrue(self.t.movie_change_mark(slug, 'c1', mode='P').startswith('error'))
        for out in (self.t.movie_delete_mark(slug, 'e1'), self.t.movie_change_mark(slug, 'e1', end=3)):
            self.assertIn("Ed's own mark", out)
        self.assertIn('deleted', self.t.movie_delete_mark(slug, 'e1', eds_own=True))
        self.assertNotIn('e1', get())
        self.assertIn('undone', self.t.movie_undo(slug))
        self.assertIn('e1', get())
        self.t.movie_undo(slug)
        self.t.movie_undo(slug)
        self.assertEqual(get()['c1'], {'id': 'c1', 'mode': 'C', 'start': 5, 'end': 9, 'by': 'claude'})
        self.assertTrue(self.t.movie_undo(slug).startswith('refused'))
        self.assertTrue(self.t.movie_delete_mark(slug, 'zz').startswith('error'))
        projects.job_update(self.s.root, slug, state='running')
        with mock.patch.object(projects, 'stale_busy', return_value=False):
            self.assertTrue(self.t.movie_delete_mark(slug, 'c1').startswith('refused'))

    # look
    def test_look_saves_undoes_and_removes(self):
        slug = self.s.project()
        f = os.path.join(self.s.root, slug, 'look.json')

        def cli(cmd, body):
            if cmd == 'show':
                return {'windows': 2, 'look': None}
            with open(f, 'w') as h:
                json.dump({'mode': 1, 'sides': body['sides']}, h)
            return {'look': {'mode': 1, 'sides': body['sides']}}
        with mock.patch.object(self.t, '_labcli', side_effect=cli):
            self.assertIn('windows: 2', self.t.yt_look(slug))
            self.assertIn('/lab?slug=' + slug, self.t.yt_look(slug))
            self.assertIn('look saved', self.t.yt_look(slug, sides=[{'bars': {'warmth': 5}}]))
        self.assertIn('the look', self.t.yt_undo(slug))
        self.assertFalse(os.path.exists(f))
        self.assertIn('no look', self.t.yt_look(slug, remove=True))

    # sound
    def test_sound_split_checks_then_starts(self):
        touch(self.s.lib, 'music', 'My song.mp3')
        self.assertIn('no sound splits', self.t.sound_split())
        with mock.patch.object(more.guard, 'heavy_busy', return_value='stems-x'):
            self.assertIn('heavy job', self.t.sound_split('library/music/My song.mp3'))
        with mock.patch.object(more.guard, 'heavy_busy', return_value=None), mock.patch.object(more.guard, 'ram_ok', return_value=True), \
                mock.patch.object(more.subprocess, 'Popen') as P:
            for bad in (self.t.sound_split('library/music/My song.mp3', length=9999), self.t.sound_split('../x.mp3'),
                        self.t.sound_split('/etc/passwd'), self.t.sound_split('library/music/nope.mp3')):
                self.assertTrue(bad.startswith('error'), bad)
            self.assertFalse(P.called)
            self.assertIn('started: library/sounds/split/My-song-1m30s-', self.t.sound_split('library/music/My song.mp3', '1:30', 20))
            argv = P.call_args[0][0]
            self.assertEqual(argv[5:8], ['/videos/library/music/My song.mp3', '90.000', '20.000'])
        self.assertIn('starting', self.t.sound_split())

    def test_docs_fit_and_every_tool_exists(self):
        from videotools import tools
        self.assertEqual(len(set(tools.TOOL_NAMES)), len(tools.TOOL_NAMES))
        for n in tools.TOOL_NAMES:
            self.assertTrue(callable(getattr(self.t, n)) and getattr(self.t, n).__doc__, n)


if __name__ == '__main__':
    unittest.main()
