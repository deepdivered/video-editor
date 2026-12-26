"""Ask Ed with a frame gallery (Task 8d): pick galleries, answers, lucky picks. Container calls are faked."""
import json
import os
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts tools/ and marker/ on sys.path)
from youtube import ask_gallery, edit, steps, steps_continue
from jobrun import steps_gallery
import projects


def W(words, t0=0.0, step=0.5, dur=0.3):
    out, t = [], t0
    for w in words:
        out.append({'w': w, 't0': round(t, 3), 't1': round(t + dur, 3), 'p': 0.9})
        t += step
    return out


WORDS = W(['w%d' % k for k in range(80)])    # 0..40 s
PROBE = {'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080,
                      'avg_frame_rate': '30/1'}, {'codec_type': 'audio', 'codec_name': 'aac'}],
         'format': {'duration': '40.0'}}


class Box:
    """docker exec stand-in: ffprobe answers (a clip of 8 s, a picture has no length), renders print a file."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout=None):
        self.calls.append(argv)
        r = mock.Mock(returncode=0, stdout='', stderr='')
        if argv[0] == 'ffprobe':
            p = dict(PROBE)
            if argv[-1].startswith('/videos/library/'):
                p = dict(PROBE, format={'duration': '0' if argv[-1].endswith('.png') else '8.0'})
            r.stdout = json.dumps(p)
        elif any(a.endswith('yt_render.py') for a in argv):
            r.stdout = '/videos/out/drafts/Test video - YT preview 1 (low-res).mp4\n'
        return r


def ask_item(iid, pick, q='Where should the cat picture go?', kind='picture', s=3, e=3, **kw):
    it = {'id': iid, 'kind': kind, 'start_word': s, 'end_word': e, 'params': {}, 'status': 'ask',
          'question': q, 'by': 'script', 'source': 'code', 'pick': pick}
    it.update(kw)
    return it


class Base(unittest.TestCase):
    OPTIONS = {}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        t = self._tmp.name
        self.root = os.path.join(t, 'projects')
        self.show = os.path.join(t, 'show')
        self.lib = os.path.join(t, 'library')
        self.drop = os.path.join(t, 'in', 'youtube')
        for d in (self.show, self.drop, self.root):
            os.makedirs(d)
        with open(os.path.join(self.drop, 'test.mp4'), 'wb') as f:
            f.write(b'x')
        self.box = Box()
        self.grabs = []

        def grab(movie, t, path):
            self.grabs.append((movie, t))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as f:
                f.write(b'jpg')
            return True
        self.grab = grab
        for obj, k, v in ((steps, 'YT_IN', self.drop), (steps, 'LIB_HOST', self.lib),
                          (steps, '_exec', self.box), (steps_gallery, 'SHOW_ROOT', self.show),
                          (ask_gallery, '_grab', lambda m, t, p: self.grab(m, t, p))):
            p = mock.patch.object(obj, k, v)
            p.start()
            self.addCleanup(p.stop)

        def exec_logged(projdir, stem, argv, timeout, on_kill=None):
            r = self.box(argv, timeout)
            return r.returncode, (r.stdout or '') + (r.stderr or '')
        p = mock.patch.object(steps, 'exec_logged', exec_logged)
        p.start()
        self.addCleanup(p.stop)
        self.slug = edit.new_project(self.root, 'Test video', 'test.mp4', dict(self.OPTIONS))
        self.projdir = os.path.join(self.root, self.slug, 'runs', 'r1')
        os.makedirs(self.projdir)
        self.req = {'root': self.root, 'slug': self.slug, 'projdir': self.projdir, 'kind': 'yt_continue'}

    def set_ed(self, **fields):
        ed = edit.load(self.root, self.slug)
        ed.update(fields)
        ed.setdefault('src', {'duration': 40.0})
        edit.save(self.root, self.slug, ed, ed['rev'])

    def ed(self):
        return edit.load(self.root, self.slug)

    def item(self, iid):
        return next(i for i in self.ed()['items'] if i['id'] == iid)

    def needs(self):
        return projects.load(self.root, self.slug)['job']['needs']

    def lib_file(self, rel):
        p = os.path.join(self.lib, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w').close()

    def shown(self, gid):
        with open(os.path.join(self.show, gid, 'gallery.json')) as f:
            return json.load(f)

    def pick_step(self):
        """The yt_pick_galleries step, then what follows the job (only the state)."""
        out = ask_gallery.pick_galleries_impl(self.projdir, self.req)
        steps.after_job(self.root, self.slug, 'yt_continue')
        return out

    def page(self, gid):
        with open(os.path.join(self.show, gid, 'index.html')) as f:
            return f.read()

    def answer(self, gid, card, name='answer.json'):
        with open(os.path.join(self.show, gid, name), 'w') as f:
            json.dump({'question': 'q', 'pick': card}, f)


class BuildTest(Base):
    def test_frame_pick_gallery_has_frames_every_half_second(self):
        it = ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 13.0})
        self.set_ed(words=WORDS, items=[it])
        gid = ask_gallery.build(self.root, self.slug, it)
        self.assertTrue(gid.startswith(self.slug + '-pick-'))
        g = self.shown(gid)
        self.assertEqual((g['kind'], g['slug'], g['item'], g['type']), ('pick', self.slug, 'i1', 'frame'))
        self.assertEqual([c['t'] for c in g['cards']], [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0])
        self.assertEqual([t for _, t in self.grabs], [10.0, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0])
        self.assertTrue(all(m == '/videos/in/youtube/test.mp4' for m, _ in self.grabs))
        for c in g['cards']:
            self.assertTrue(os.path.isfile(os.path.join(self.show, gid, c['file'])))
        page = self.page(gid)
        self.assertIn('PICK A FRAME', page)
        self.assertIn('Where should the cat picture go?', page)
        self.assertEqual(page.count('&#9989; Pick this'), 1)   # one button, in the card template
        self.assertNotIn('Hold to remove blur', page)         # no blur: not movie nudity
        # scratch frames are gone once published
        self.assertFalse(os.path.exists(os.path.join(self.root, self.slug, 'scratch', 'gallery', gid)))

    LINES = [{'n': k + 1, 'start': k * 2.0, 'end': k * 2.0 + 1.8, 'text': 'line %d words' % (k + 1),
              'w0': k * 4, 'w1': k * 4 + 3} for k in range(20)]         # WORDS: 4 words per 2 s line

    def test_trim_pick_cards_are_transcript_lines(self):
        """Final review I7: a trim pick offers the lines in its window (labelled with their text), not frames."""
        lines = self.LINES + [{'n': 21, 'start': 40.0, 'end': 41.0, 'text': '[no speech]', 'w0': None, 'w1': None}]
        it = ask_item('i1', {'type': 'frame', 't0': 0.0, 't1': 9.0, 'side': 'start', 'no_lucky': True},
                      kind='cut', q='Where does the show start?')
        self.set_ed(words=WORDS, lines=lines, items=[it])
        g = self.shown(ask_gallery.build(self.root, self.slug, it))
        self.assertEqual([c['t'] for c in g['cards']], [0.0, 2.0, 4.0, 6.0, 8.0])   # each line's first word
        self.assertEqual(g['cards'][1]['label'], '0:02 line 2 words')
        it = ask_item('i2', {'type': 'frame', 't0': 30.0, 't1': 40.0, 'side': 'end', 'no_lucky': True},
                      kind='cut', q='Where does it end?')
        g = self.shown(ask_gallery.build(self.root, self.slug, it))
        self.assertEqual([c['t'] for c in g['cards']][:2], [31.8, 33.8])            # each line's last word end
        self.assertEqual(len(g['cards']), 5)

    def test_trim_pick_over_40_lines_spreads_40(self):
        lines = [{'n': k + 1, 'start': k * 0.5, 'end': k * 0.5 + 0.3, 'text': 'l%d' % k, 'w0': k, 'w1': k}
                 for k in range(80)]
        it = ask_item('i1', {'type': 'frame', 't0': 0.0, 't1': 40.0, 'side': 'start', 'no_lucky': True},
                      kind='cut', q='Where does the show start?')
        self.set_ed(words=WORDS, lines=lines, items=[it])
        g = self.shown(ask_gallery.build(self.root, self.slug, it))
        self.assertEqual(len(g['cards']), ask_gallery.MAX_FRAMES)
        self.assertEqual(g['cards'][0]['label'], '0:00 l0')

    def test_frame_pick_long_span_spreads_40(self):
        it = ask_item('i1', {'type': 'frame', 't0': 0.0, 't1': 39.0})
        self.set_ed(words=WORDS, items=[it])
        g = self.shown(ask_gallery.build(self.root, self.slug, it))
        ts = [c['t'] for c in g['cards']]
        self.assertEqual(len(ts), ask_gallery.MAX_FRAMES)
        self.assertEqual((ts[0], ts[-1]), (0.0, 39.0))
        self.assertEqual(ask_gallery.frame_times(0.0, 20.0, 60.0)[-1], 20.0)
        self.assertLessEqual(len(ask_gallery.frame_times(0.0, 20.0, 60.0)), 40)
        self.assertEqual(ask_gallery.frame_times(5.0, 99.0, 6.0)[-1], 6.0 - ask_gallery.END_PAD)

    def test_file_pick_one_frame_per_file(self):
        self.lib_file('broll/beach.mp4')
        self.lib_file('photos/cat.png')
        it = ask_item('i1', {'type': 'file', 'files': ['broll/beach.mp4', '/videos/library/photos/cat.png',
                                                       'broll/missing.mp4', '/etc/passwd']},
                      q='Which clip?', kind='broll')
        self.set_ed(words=WORDS, items=[it])
        gid = ask_gallery.build(self.root, self.slug, it)
        g = self.shown(gid)
        self.assertEqual(g['type'], 'file')
        self.assertEqual([c['src'] for c in g['cards']],
                         ['/videos/library/broll/beach.mp4', '/videos/library/photos/cat.png'])
        self.assertEqual([c['label'] for c in g['cards']], ['beach.mp4', 'cat.png'])
        self.assertEqual(self.grabs, [('/videos/library/broll/beach.mp4', 4.0),
                                      ('/videos/library/photos/cat.png', 0.0)])   # the middle frame
        page = self.page(gid)
        self.assertIn('PICK A CLIP', page)
        self.assertIn('Which clip?', page)

    def test_no_frame_grabbed_raises(self):
        it = ask_item('i1', {'type': 'frame', 't0': 1.0, 't1': 2.0})
        self.set_ed(words=WORDS, items=[it])
        self.grab = lambda m, t, p: False
        with self.assertRaises(Exception):
            ask_gallery.build(self.root, self.slug, it)


class PickStepTest(Base):
    def test_after_job_alone_grabs_nothing(self):
        self.set_ed(words=WORDS, items=[ask_item('i1', {'type': 'frame', 't0': 1.0, 't1': 2.0})])
        steps.after_job(self.root, self.slug, 'yt_continue')
        self.assertEqual((self.grabs, os.listdir(self.show)), ([], []))
        self.assertEqual(projects.load(self.root, self.slug)['job']['state'], 'ready')

    def test_continue_builds_one_gallery_per_pick_and_needs_line(self):
        self.set_ed(words=WORDS, items=[
            ask_item('i1', {'type': 'frame', 't0': 1.0, 't1': 2.0}),
            ask_item('i2', {'type': 'frame', 't0': 3.0, 't1': 3.5}, q='When does the sound go?', kind='sound'),
            ask_item('i3', None, q='No pick here'),
            dict(ask_item('i4', {'type': 'frame', 't0': 1.0, 't1': 2.0}), status='ok')])
        self.pick_step()
        ed = self.ed()
        g1, g2 = ed['items'][0]['pick']['gallery'], ed['items'][1]['pick']['gallery']
        self.assertNotEqual(g1, g2)
        self.assertNotIn('gallery', ed['items'][3]['pick'])
        self.assertIsNone(ed['items'][2]['pick'])
        needs = self.needs()
        self.assertIn('Pick: Where should the cat picture go? → %s' % steps_gallery.url_of(g1), needs)
        self.assertIn('Pick: When does the sound go? → %s' % steps_gallery.url_of(g2), needs)
        self.assertEqual(projects.load(self.root, self.slug)['job']['state'], 'ready')
        # a second run builds nothing new
        n = len(os.listdir(self.show))
        self.pick_step()
        self.assertEqual(len(os.listdir(self.show)), n)

    def test_gallery_failure_is_one_needs_line(self):
        self.set_ed(words=WORDS, items=[ask_item('i1', {'type': 'frame', 't0': 1.0, 't1': 2.0})])
        self.grab = lambda m, t, p: False
        self.pick_step()
        self.assertTrue(any(n.startswith('Pick gallery not made: Where should the cat picture go?')
                            for n in self.needs()))
        self.assertEqual(projects.load(self.root, self.slug)['job']['state'], 'ready')


class ApplyTest(Base):
    def built(self, pick, **kw):
        self.set_ed(words=WORDS, items=[ask_item('i1', pick, **kw)])
        self.pick_step()
        return self.item('i1')['pick']['gallery']

    def apply(self, gids):
        req = dict(self.req, kind='yt_apply', galleries=gids)
        return ask_gallery.apply_impl(self.projdir, req)

    def test_answer_sets_item_and_clears_ask(self):
        gid = self.built({'type': 'frame', 't0': 10.0, 't1': 12.0})
        projects.add_needs(self.root, self.slug, ['Ask: item 1 (picture) at 0:01: Where?', 'Preview ready: x'])
        card = next(c for c in self.shown(gid)['cards'] if c['t'] == 11.0)
        self.answer(gid, card['id'])
        self.assertEqual(ask_gallery.answered(self.root, self.slug), [gid])
        out = self.apply([gid])
        it = self.item('i1')
        self.assertEqual((it['status'], it['by'], it['question']), ('ok', 'ed', ''))
        self.assertEqual(it['params']['t0'], 11.0)
        self.assertAlmostEqual(it['params']['t1'], 11.3)        # keeps the item's length
        self.assertEqual((it['start_word'], it['end_word']), (22, 22))   # nearest word to 11.0 s
        self.assertTrue(it['pick']['applied'])
        self.assertEqual(it['pick']['answer'], card['id'])
        self.assertFalse(any(n.startswith('Pick: ') for n in self.needs()))
        # the fresh preview that follows replaces these, not the apply step
        self.assertIn('Preview ready: x', self.needs())
        self.assertIn('Ask: item 1 (picture) at 0:01: Where?', self.needs())
        self.assertEqual(out['applied'], 1)
        self.assertEqual(ask_gallery.answered(self.root, self.slug), [])
        self.assertTrue(any(n.startswith('answer-applied-') for n in os.listdir(os.path.join(self.show, gid))))
        # applied once only: a second run changes nothing
        before = self.ed()
        self.apply([gid])
        self.assertEqual(self.ed()['items'], before['items'])

    def test_file_answer_sets_file(self):
        self.lib_file('broll/a.mp4')
        self.lib_file('broll/b.mp4')
        gid = self.built({'type': 'file', 'files': ['broll/a.mp4', 'broll/b.mp4']}, kind='broll', q='Which?')
        card = self.shown(gid)['cards'][1]
        self.answer(gid, card['id'])
        self.apply([gid])
        it = self.item('i1')
        self.assertEqual((it['status'], it['by'], it['params']['file']), ('ok', 'ed', '/videos/library/broll/b.mp4'))
        self.assertEqual((it['start_word'], it['end_word']), (3, 3))   # span unchanged

    def test_trim_picks_set_the_cut(self):
        for side, want in (('start', (0.0, 11.0, 0, 21)), ('end', (11.0, None, 22, 79))):
            gid = self.built({'type': 'frame', 't0': 10.0, 't1': 12.0, 'side': side, 'no_lucky': True},
                             kind='cut', q='Where %s?' % side)
            self.answer(gid, next(c for c in self.shown(gid)['cards'] if c['t'] == 11.0)['id'])
            self.apply([gid])
            it = self.item('i1')
            self.assertEqual((it['params']['t0'], it['params']['t1'], it['start_word'], it['end_word']), want)
            self.assertEqual((it['status'], it['by']), ('ok', 'ed'))

    def test_picked_time_keeps_the_codes_length(self):
        """Final review I3: an unplaced [image a, right, 5s] runs 5 s from the picked time, not one word."""
        gid = self.built({'type': 'frame', 't0': 10.0, 't1': 12.0, 'len': 5.0})
        self.answer(gid, next(c for c in self.shown(gid)['cards'] if c['t'] == 11.0)['id'])
        self.apply([gid])
        p = self.item('i1')['params']
        self.assertEqual((p['t0'], p['t1']), (11.0, 16.0))

    def test_picked_time_runs_to_the_line_end(self):
        lines = [{'n': 1, 'start': 0.0, 'end': 9.8, 'text': 'a', 'w0': 0, 'w1': 19},
                 {'n': 2, 'start': 10.0, 'end': 17.3, 'text': 'b', 'w0': 20, 'w1': 34},
                 {'n': 3, 'start': 17.5, 'end': 39.8, 'text': 'c', 'w0': 35, 'w1': 79}]
        ed = {'words': WORDS, 'lines': lines, 'src': {'duration': 40.0}, 'items': [
            ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0, 'len': 'line'})]}
        ask_gallery.set_time(ed, ed['items'][0], 11.0)
        self.assertEqual((ed['items'][0]['params']['t0'], ed['items'][0]['params']['t1']), (11.0, 17.3))
        ed['items'][0]['pick'] = {'type': 'frame', 't0': 10.0, 't1': 12.0, 'len': 'line'}
        ask_gallery.set_time(ed, ed['items'][0], 17.0)      # under a second of line left: the 4 s default
        self.assertEqual(ed['items'][0]['params']['t1'], 17.0 + ask_gallery.DEFAULT_LEN)

    def test_picked_music_runs_to_the_next_stop_or_the_end(self):
        ed = {'words': WORDS, 'src': {'duration': 40.0}, 'items': [
            ask_item('i1', {'type': 'frame', 't0': 0.0, 't1': 12.0, 'until': 'stop', 'stops': [5.0, 20.0]},
                     kind='music', params={'file': 'music/a.mp3'})]}
        ask_gallery.set_time(ed, ed['items'][0], 8.0)
        self.assertEqual((ed['items'][0]['params']['t0'], ed['items'][0]['params']['t1']), (8.0, 20.0))
        ask_gallery.set_time(ed, ed['items'][0], 25.0)
        self.assertEqual((ed['items'][0]['params']['t0'], ed['items'][0]['params']['t1']), (25.0, None))

    def test_picked_time_inside_a_cut_moves_out_with_a_needs_line(self):
        cut = {'id': 'c1', 'kind': 'cut', 'start_word': 20, 'end_word': 23, 'params': {'t0': 10.0, 't1': 12.0},
               'status': 'ok', 'question': '', 'by': 'claude', 'source': 'silence'}
        self.set_ed(words=WORDS, items=[cut, ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0, 'len': 3.0})])
        self.pick_step()
        gid = self.item('i1')['pick']['gallery']
        self.answer(gid, next(c for c in self.shown(gid)['cards'] if c['t'] == 11.0)['id'])
        self.apply([gid])
        p = self.item('i1')['params']
        self.assertEqual((p['t0'], p['t1']), (12.0, 15.0))      # the first kept moment after the cut
        self.assertIn('Picked time 0:11 for picture is inside a cut: moved to 0:12', self.needs())

    def test_picked_time_in_a_cut_to_the_end_ends_before_it(self):
        ed = {'words': WORDS, 'src': {'duration': 40.0}, 'items': [
            {'id': 'c', 'kind': 'cut', 'start_word': 60, 'end_word': 79, 'params': {'t0': 30.0, 't1': None},
             'status': 'ok', 'question': '', 'by': 'ed', 'source': 'trim'},
            ask_item('i1', {'type': 'frame', 't0': 28.0, 't1': 40.0, 'len': 2.0})]}
        note = ask_gallery.set_time(ed, ed['items'][1], 35.0)
        p = ed['items'][1]['params']
        self.assertEqual((p['t0'], p['t1']), (28.0, 30.0))
        self.assertIn('inside a cut', note)

    def test_trim_picks_snap_to_line_edges(self):
        """Final review I7: start pick -> the cut ends START_PAD before the chosen line's first word; end pick ->
        it starts END_PAD after the chosen line's last word (a raw time snaps to the line at / after, before it)."""
        lines = BuildTest.LINES
        for side, t, want in (('start', 4.0, (0.0, 3.7, 0, 7)), ('start', 4.6, (0.0, 5.7, 0, 11)),
                              ('end', 7.8, (8.8, None, 16, 79)), ('end', 7.0, (6.8, None, 12, 79))):
            ed = {'words': WORDS, 'lines': lines, 'src': {'duration': 40.0}, 'items': [
                ask_item('i1', {'type': 'frame', 't0': 0.0, 't1': 20.0, 'side': side, 'no_lucky': True}, kind='cut')]}
            it = ed['items'][0]
            ask_gallery.set_time(ed, it, t)
            self.assertEqual((it['params']['t0'], it['params']['t1'], it['start_word'], it['end_word']), want,
                             (side, t))

    def test_bad_card_or_changed_item_not_used(self):
        gid = self.built({'type': 'frame', 't0': 10.0, 't1': 12.0})
        self.answer(gid, '../x')
        self.apply([gid])
        it = self.item('i1')
        self.assertEqual(it['status'], 'ask')
        self.assertTrue(it['pick']['applied'])
        self.assertTrue(any(n.startswith('Pick answer not used') for n in self.needs()))

    def test_unreadable_gallery_marks_applied(self):
        gid = self.built({'type': 'frame', 't0': 10.0, 't1': 12.0})
        self.answer(gid, 'c1')
        with open(os.path.join(self.show, gid, 'gallery.json'), 'w') as f:
            f.write('{broken')
        self.apply([gid])
        self.assertEqual(self.item('i1')['status'], 'ask')
        self.assertEqual(ask_gallery.answered(self.root, self.slug), [])   # never queued again
        self.assertTrue(any(n.startswith('Pick answer not used') for n in self.needs()))

    def test_item_answered_meanwhile_is_final(self):
        gid = self.built({'type': 'frame', 't0': 10.0, 't1': 12.0})
        ed = self.ed()
        ed['items'][0].update(status='ok', by='ed', question='', params={'t0': 5.0, 't1': 6.0})
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.answer(gid, self.shown(gid)['cards'][0]['id'])
        self.apply([gid])
        self.assertEqual(self.item('i1')['params'], {'t0': 5.0, 't1': 6.0})
        self.assertTrue(any(n.startswith('Pick answer not used') for n in self.needs()))

    def test_unanswered_gallery_not_listed(self):
        self.built({'type': 'frame', 't0': 10.0, 't1': 12.0})
        self.assertEqual(ask_gallery.answered(self.root, self.slug), [])


class LuckyTest(Base):
    OPTIONS = {'lucky': True}

    def test_lucky_never_builds_gallery(self):
        self.lib_file('broll/a.mp4')
        self.lib_file('broll/b.mp4')
        self.set_ed(words=WORDS, items=[
            ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0}, kind='text', params={'text': 'Hi'}),
            ask_item('i2', {'type': 'file', 'files': ['broll/missing.mp4', 'broll/b.mp4', 'broll/a.mp4']},
                     q='Which clip?', kind='broll')])
        steps_continue.preview_impl(self.projdir, self.req)
        out = self.pick_step()
        self.assertEqual(out['galleries'], [])
        self.assertEqual(os.listdir(self.show), [])
        self.assertEqual(self.grabs, [])
        ed = self.ed()
        i1, i2 = ed['items']
        self.assertEqual((i1['status'], i1['by'], i1['params']['t0']), ('ok', 'script', 11.0))
        self.assertEqual((i2['status'], i2['params']['file']), ('ok', '/videos/library/broll/b.mp4'))
        needs = self.needs()
        self.assertIn('Lucky: picked the frame at 0:11 for: Where should the cat picture go?', needs)
        self.assertIn('Lucky: picked b.mp4 for: Which clip?', needs)
        self.assertFalse(any(n.startswith('Pick: ') for n in needs))

    def test_picture_without_file_dropped_after_its_pick(self):
        self.set_ed(words=WORDS, items=[ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0})])
        steps_continue.preview_impl(self.projdir, self.req)
        self.assertEqual(self.ed()['items'], [])
        needs = self.needs()
        self.assertIn('Lucky: picked the frame at 0:11 for: Where should the cat picture go?', needs)
        self.assertTrue(any(n.startswith('Lucky: left out picture at 0:11') for n in needs))

    def test_lucky_middle_clamped_to_recording(self):
        ed = {'words': WORDS, 'src': {'duration': 40.0}, 'items': [
            ask_item('i1', {'type': 'frame', 't0': 38.0, 't1': 90.0}, kind='text', params={'text': 'x'})]}
        ask_gallery.lucky_picks(ed)
        self.assertLessEqual(ed['items'][0]['params']['t0'], 40.0)

    def test_lucky_pick_inside_a_cut_is_moved_and_said(self):
        ed = {'words': WORDS, 'src': {'duration': 40.0}, 'items': [
            {'id': 'c', 'kind': 'cut', 'start_word': 20, 'end_word': 23, 'params': {'t0': 10.0, 't1': 12.0},
             'status': 'ok', 'question': '', 'by': 'claude', 'source': 'silence'},
            ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0, 'len': 2.0}, kind='text', params={'text': 'x'})]}
        lines = ask_gallery.lucky_picks(ed)
        self.assertEqual((ed['items'][1]['params']['t0'], ed['items'][1]['params']['t1']), (12.0, 14.0))
        self.assertTrue(any('inside a cut' in l for l in lines))

    def test_lucky_leaves_trim_window_picks(self):
        ed = {'words': WORDS, 'src': {'duration': 40.0}, 'items': [
            ask_item('i1', {'type': 'frame', 't0': 0.0, 't1': 30.0, 'side': 'start', 'no_lucky': True},
                     kind='cut', q='Where does the show start?')]}
        self.assertEqual(ask_gallery.lucky_picks(ed), [])
        self.assertEqual(ed['items'][0]['status'], 'ask')


class RerunTest(Base):
    def test_recreated_item_keeps_its_answered_gallery(self):
        self.set_ed(words=WORDS, items=[ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0})])
        self.pick_step()
        gid = self.item('i1')['pick']['gallery']
        # yt_codes runs again: its item is made anew (new id, no gallery)
        ed = self.ed()
        ed['items'] = [ask_item('i7', {'type': 'frame', 't0': 10.0, 't1': 12.0})]
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.assertEqual(ask_gallery.orphans(self.root, self.slug), [])   # not answered: not an orphan
        self.answer(gid, self.shown(gid)['cards'][2]['id'])
        self.assertEqual([g for g, _ in ask_gallery.orphans(self.root, self.slug)], [gid])
        n = len(self.grabs)
        self.pick_step()
        self.assertEqual(self.item('i7')['pick']['gallery'], gid)
        self.assertEqual(len(self.grabs), n)                 # no new gallery
        self.assertEqual(ask_gallery.orphans(self.root, self.slug), [])
        self.assertEqual(ask_gallery.answered(self.root, self.slug), [gid])
        ask_gallery.apply_impl(self.projdir, dict(self.req, galleries=[gid]))
        self.assertEqual((self.item('i7')['status'], self.item('i7')['params']['t0']), ('ok', 11.0))

    def test_other_question_gets_a_new_gallery(self):
        self.set_ed(words=WORDS, items=[ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0})])
        self.pick_step()
        gid = self.item('i1')['pick']['gallery']
        ed = self.ed()
        ed['items'] = [ask_item('i7', {'type': 'frame', 't0': 10.0, 't1': 12.0}, q='Another question?')]
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.pick_step()
        self.assertNotEqual(self.item('i7')['pick']['gallery'], gid)

    def test_orphan_seen_once_and_applied_never(self):
        self.set_ed(words=WORDS, items=[ask_item('i1', {'type': 'frame', 't0': 10.0, 't1': 12.0})])
        self.pick_step()
        gid = self.item('i1')['pick']['gallery']
        self.answer(gid, 'c1')
        ed = self.ed()
        ed['items'] = []
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.assertEqual(ask_gallery.orphans(self.root, self.slug),
                         [(gid, 'Where should the cat picture go?')])
        ask_gallery.mark_orphan(gid)
        self.assertEqual(ask_gallery.orphans(self.root, self.slug), [])
        # an applied gallery whose item went later is not an orphan
        self.set_ed(items=[ask_item('i2', {'type': 'frame', 't0': 1.0, 't1': 2.0}, q='Q2')])
        self.pick_step()
        g2 = self.item('i2')['pick']['gallery']
        self.answer(g2, 'c1')
        ask_gallery.apply_impl(self.projdir, dict(self.req, galleries=[g2]))
        self.set_ed(items=[])
        self.assertEqual(ask_gallery.orphans(self.root, self.slug), [])


class FilePickTest(Base):
    def test_missing_file_gets_similar_library_files(self):
        for f in ('photos/zebra-1.png', 'photos/zebras.png', 'stickers/zebra.png', 'photos/lion.png',
                  'broll/zebra.mp4', 'photos/.hidden-zebra.png'):
            self.lib_file(f)
        ed = {'words': WORDS, 'items': [
            ask_item('i1', None, kind='picture', q='File not found in videos/library: zebar.png',
                     params={'file': 'zebar.png'}),
            dict(ask_item('i2', None, kind='picture', q='', params={'file': '/videos/library/photos/zebrra.png'}),
                 status='ok'),
            ask_item('i3', None, kind='picture', q='File not found in videos/library: qqq.png',
                     params={'file': 'qqq.png'}),
            dict(ask_item('i4', None, kind='picture', q='', params={'file': '/videos/library/photos/lion.png'}),
                 status='ok'),
            dict(ask_item('i5', None, kind='picture', q='', params={'file': 'zebar.png'}), status='ok', by='ed')]}
        out = dict(ask_item('i6', None, kind='picture', q='', params={'file': '/videos/in/pics/zebar.png'}), status='ok')
        ed['items'].append(out)
        ask_gallery.file_picks(ed)
        self.assertEqual((out['status'], out['pick']), ('ok', None))     # a valid file outside the library folders stays
        i1, i2, i3, i4, i5 = ed['items'][:5]
        self.assertEqual((i5['status'], i5['pick']), ('ok', None))       # Ed's own item: left to the plan
        self.assertEqual(i1['pick']['type'], 'file')
        self.assertEqual(sorted(i1['pick']['files']), ['/videos/library/photos/zebra-1.png',
                                                       '/videos/library/photos/zebras.png',
                                                       '/videos/library/stickers/zebra.png'])
        self.assertEqual((i2['status'], i2['question']), ('ask', 'File not in videos/library: /videos/library/photos/zebrra.png'))
        self.assertTrue(i2['pick']['files'])
        self.assertEqual((i3['status'], i3['pick']), ('ask', None))      # nothing similar: a plain ask
        self.assertEqual((i4['status'], i4['pick']), ('ok', None))       # the file is there
        self.assertLessEqual(len(ask_gallery.similar(['/videos/library/photos/zebra%d.png' % k for k in range(9)],
                                                     'zebra')), ask_gallery.SIMILAR_MAX)


if __name__ == '__main__':
    unittest.main()
