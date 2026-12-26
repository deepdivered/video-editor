"""yt_media: B-roll, sound and music picks from Ed's library and free use (Task 8b). Claude and the
network are faked."""
import json
import os
import unittest
from unittest import mock

import helpers  # noqa: F401
import test_steps as ts
from youtube import free, media, steps, steps_continue
from jobrun import claude_step

WORDS = ['so', 'the', 'ocean', 'was', 'huge.', 'then', 'a', 'dog', 'barked.', 'calm', 'ending.']
LINES = [{'n': 1, 'start': 0.0, 'end': 2.3, 'text': 'so the ocean was huge.', 'w0': 0, 'w1': 4},
         {'n': 2, 'start': 2.5, 'end': 4.3, 'text': 'then a dog barked.', 'w0': 5, 'w1': 8},
         {'n': 3, 'start': 4.5, 'end': 5.0, 'text': '[no speech]', 'w0': None, 'w1': None},
         {'n': 4, 'start': 5.0, 'end': 6.0, 'text': 'calm ending.', 'w0': 9, 'w1': 10}]


def answers(broll=None, sounds=None, music=None):
    def answer_for(it):
        if it['id'] == 'broll':
            return {'picks': broll or []}
        if it['id'] == 'sounds':
            return {'picks': sounds or []}
        return {'pick': music}
    return answer_for


class MediaBase(ts.Base):
    def setUp(self):
        super().setUp()
        self.req['kind'] = 'yt_continue'
        self.free_calls = []
        self.hits = {}

        def search(kind, query, n=6, notes=None, sources=None):
            self.free_calls.append(('search', kind, query))
            return list(self.hits.get(kind, []))

        def fetch(hit, kind, lib=None, opener=None, now=None):
            self.free_calls.append(('fetch', kind, hit['url']))
            rel = '%s/free/%s' % (kind, hit['url'].rsplit('/', 1)[1])
            self.lib_file(rel)
            return os.path.join(self.lib, rel)
        for name, fn in (('search', search), ('fetch', fetch)):
            p = mock.patch.object(free, name, fn)
            p.start()
            self.addCleanup(p.stop)

    def setup_ed(self, **options):
        self.set_ed(words=ts.W(WORDS), lines=LINES, options=options)

    def run_media(self, answer):
        self.asked = []
        base = ts.fake_codes_ask(answer)

        def ask(*a, **k):
            self.asked.append(a[0])
            return base(*a, **k)
        with mock.patch.object(claude_step, 'ask', ask):
            return steps_continue.media_impl(self.projdir, self.req)

    def media_items(self):
        return [i for i in self.ed()['items'] if i.get('step') == 'yt_media']


def hit(name, kind='broll'):
    return {'url': 'https://x.test/%s' % name, 'license': 'CC0', 'source': 'Fake', 'preview': None}


class LibraryTest(MediaBase):
    def test_library_tags_and_free_folder(self):
        self.lib_file('broll/ocean/big-wave.mp4')
        self.lib_file('broll/free/Sunset-Sky-1234abcd.mp4')
        self.lib_file('broll/free/Sunset-Sky-1234abcd.mp4.license.json')
        self.lib_file('broll/.hidden.mp4')
        self.lib_file('music/calm piano.mp3')
        got = media.library('broll')
        self.assertEqual([g['file'] for g in got], ['broll/free/Sunset-Sky-1234abcd.mp4', 'broll/ocean/big-wave.mp4'])
        self.assertEqual(got[1]['name'], 'big-wave.mp4')
        self.assertTrue({'ocean', 'big', 'wave'} <= set(got[1]['tags']))
        self.assertTrue({'sunset', 'sky', 'free'} <= set(got[0]['tags']))
        self.assertEqual([g['file'] for g in media.library('music')], ['music/calm piano.mp3'])
        with self.assertRaises(ValueError):
            media.library('photos')


class PicksTest(MediaBase):
    def test_off_adds_nothing(self):
        self.lib_file('broll/ocean.mp4')
        self.lib_file('music/calm.mp3')
        self.setup_ed(broll='off', sounds='off', music='off')
        out = self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        self.assertEqual(self.media_items(), [])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.free_calls, [])
        self.assertEqual(out['items'], 0)

    def test_media_items_pinned_to_words(self):
        self.lib_file('broll/ocean/big wave.mp4')
        self.lib_file('sounds/dog bark.wav')
        self.lib_file('music/calm piano.mp3')
        self.setup_ed(broll='mine', sounds='mine', music='mine')
        out = self.run_media(answers(
            broll=[{'line': 1, 'query': 'ocean wave', 'place': 'right'}, {'line': 3, 'query': 'ocean'}],
            sounds=[{'line': 2, 'query': 'dog bark'}], music={'query': 'calm piano', 'file': None}))
        items = {i['kind']: i for i in self.media_items()}
        self.assertEqual(sorted(items), ['broll', 'music', 'sound'])
        b, s, m = items['broll'], items['sound'], items['music']
        self.assertEqual((b['start_word'], b['end_word']), (0, 4))
        self.assertEqual(b['params']['file'], 'broll/ocean/big wave.mp4')
        self.assertEqual(b['params']['box'], steps_continue.PLACES['right'])
        self.assertEqual((s['start_word'], s['end_word'], s['params']), (5, 5, {'file': 'sounds/dog bark.wav'}))
        self.assertEqual((m['start_word'], m['end_word'], m['params']), (0, 10, {'file': 'music/calm piano.mp3'}))
        for i in (b, s, m):
            self.assertEqual((i['by'], i['source'], i['status'], i['step']), ('claude', 'claude', 'ok', 'yt_media'))
        self.assertEqual(len(self.media_items()), 3)    # the [no speech] line (w0 None) got no broll
        self.assertEqual(out['items'], 3)
        self.assertEqual(self.free_calls, [])

    def test_transcript_goes_in_input_file_not_prompt(self):
        self.setup_ed(broll='mine', music='off')
        self.run_media(answers())
        sd = os.path.join(self.projdir, 'scratch')
        with open(os.path.join(sd, 'yt-media-lines.json')) as f:
            lines = json.load(f)
        self.assertEqual(lines[1]['text'], 'then a dog barked.')
        self.assertEqual([l['n'] for l in lines], [1, 2, 4])

    def test_both_prefers_mine(self):
        self.lib_file('broll/ocean/wave.mp4')
        self.hits['broll'] = [hit('free-ocean.mp4')]
        self.setup_ed(broll='both', sounds='off', music='off')
        self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        self.assertEqual([i['params']['file'] for i in self.media_items()], ['broll/ocean/wave.mp4'])
        self.assertEqual(self.free_calls, [])

    def test_both_goes_free_when_library_has_nothing(self):
        self.lib_file('broll/forest.mp4')
        self.hits['broll'] = [hit('ocean-wave.mp4')]
        self.setup_ed(broll='both', sounds='off', music='off')
        self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        self.assertEqual([i['params']['file'] for i in self.media_items()], ['broll/free/ocean-wave.mp4'])
        self.assertEqual([c[0] for c in self.free_calls], ['search', 'fetch'])

    def test_mine_never_downloads_and_free_ignores_library(self):
        self.lib_file('broll/ocean.mp4')
        self.hits['broll'] = [hit('f.mp4')]
        self.setup_ed(broll='mine', music='off')
        self.run_media(answers(broll=[{'line': 2, 'query': 'zebra'}]))
        self.assertEqual((self.media_items(), self.free_calls), ([], []))    # nothing found: no item, no ask
        self.setup_ed(broll='free', music='off')
        self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        self.assertEqual([i['params']['file'] for i in self.media_items()], ['broll/free/f.mp4'])

    def test_claude_file_choice_is_used_when_in_library(self):
        self.lib_file('broll/a.mp4')
        self.lib_file('broll/b.mp4')
        self.setup_ed(broll='mine', music='off')
        self.run_media(answers(broll=[{'line': 1, 'query': 'x', 'file': 'broll/b.mp4'}]))
        self.assertEqual([i['params']['file'] for i in self.media_items()], ['broll/b.mp4'])

    def test_music_file_from_ed_is_left_to_first_pass(self):
        self.lib_file('music/mine.mp3')
        self.lib_file('music/calm.mp3')
        self.setup_ed(music='mine', music_file='music/mine.mp3', broll='off')
        self.run_media(answers(music={'query': 'calm'}))
        self.assertEqual(self.media_items(), [])
        self.assertEqual(self.asked, [])

    def test_music_free(self):
        self.hits['music'] = [hit('tune.mp3')]
        self.setup_ed(music='free', broll='off')
        self.run_media(answers(music={'query': 'calm'}))
        m = self.media_items()
        self.assertEqual([(i['kind'], i['params']['file'], i['end_word']) for i in m],
                         [('music', 'music/free/tune.mp3', 10)])

    def test_no_key_needs_line(self):
        def search(kind, query, n=6, notes=None, sources=None):
            notes.append('free broll: no key for pexels')
            return []
        self.setup_ed(broll='free', music='off')
        with mock.patch.object(free, 'search', search):
            self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        import projects
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertIn('free broll: no key for pexels', needs)
        self.assertEqual(self.media_items(), [])

    def test_rerun_does_not_duplicate_and_keeps_ed(self):
        self.lib_file('broll/ocean.mp4')
        self.setup_ed(broll='mine', music='off')
        ed = self.ed()
        ed['items'].append({'id': 'i9', 'kind': 'broll', 'start_word': 5, 'end_word': 8, 'params': {'file': 'broll/ocean.mp4'},
                            'status': 'ok', 'question': '', 'by': 'ed', 'source': 'ed'})
        from youtube import edit
        edit.save(self.root, self.slug, ed, ed['rev'])
        a = answers(broll=[{'line': 1, 'query': 'ocean'}, {'line': 2, 'query': 'ocean'}])
        self.run_media(a)
        self.run_media(a)
        got = [(i['start_word'], i['end_word']) for i in self.media_items()]
        self.assertEqual(got, [(0, 4)])        # line 2 overlaps Ed's own broll
        self.assertEqual(len([i for i in self.ed()['items'] if i['by'] == 'ed']), 1)

    def test_ed_deleted_span_not_readded(self):
        self.lib_file('broll/ocean.mp4')
        self.setup_ed(broll='mine', music='off')
        ed = self.ed()
        ed['deleted'] = [{'kind': 'broll', 'start_word': 0, 'end_word': 4, 'params': {}}]
        from youtube import edit
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        self.assertEqual(self.media_items(), [])

    def test_ask_broll_with_subject_gets_resolved(self):
        self.lib_file('broll/ocean/wave.mp4')
        self.setup_ed(broll='mine', music='off')
        ed = self.ed()
        ed['items'] += [
            {'id': 'i1', 'kind': 'broll', 'start_word': 2, 'end_word': 4, 'params': {'query': 'ocean', 'box': {'x': 0.03}},
             'status': 'ask', 'question': 'No clip for ocean in videos/library/broll', 'by': 'script', 'source': 'code',
             'step': 'yt_codes'},
            {'id': 'i2', 'kind': 'broll', 'start_word': 6, 'end_word': 7, 'params': {'subject': 'zebra'},
             'status': 'ask', 'question': 'No clip for zebra', 'by': 'script', 'source': 'code', 'step': 'yt_codes'}]
        from youtube import edit
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.run_media(answers())
        items = {i['id']: i for i in self.ed()['items']}
        self.assertEqual((items['i1']['status'], items['i1']['question']), ('ok', ''))
        self.assertEqual(items['i1']['params'], {'file': 'broll/ocean/wave.mp4', 'box': {'x': 0.03}})
        self.assertEqual(items['i2']['status'], 'ask')

    def test_unresolved_subject_gets_a_file_pick_of_near_misses(self):
        for f in ('broll/zebre.mp4', 'broll/zebraa-run.mp4', 'broll/ocean.mp4'):
            self.lib_file(f)
        self.setup_ed(broll='mine', music='off')
        ed = self.ed()
        ed['items'] += [
            {'id': 'i2', 'kind': 'broll', 'start_word': 6, 'end_word': 7, 'params': {'subject': 'zebra'},
             'status': 'ask', 'question': 'No clip for zebra', 'by': 'script', 'source': 'code', 'step': 'yt_codes'},
            {'id': 'i3', 'kind': 'broll', 'start_word': 8, 'end_word': 8, 'params': {'subject': 'qqqq'},
             'status': 'ask', 'question': 'No clip for qqqq', 'by': 'script', 'source': 'code', 'step': 'yt_codes'}]
        from youtube import edit
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.run_media(answers())
        items = {i['id']: i for i in self.ed()['items']}
        self.assertEqual(items['i2']['status'], 'ask')
        self.assertEqual(sorted(items['i2']['pick']['files']), ['/videos/library/broll/zebraa-run.mp4',
                                                               '/videos/library/broll/zebre.mp4'])
        self.assertIsNone(items['i3'].get('pick'))

    def test_where_ask_is_never_placed_by_media(self):
        """Final review I2: an unplaced code's "where" ask keeps asking; a found clip only fills params.file."""
        from youtube import script
        self.lib_file('broll/sunrise.mp4')
        self.setup_ed(broll='mine', music='off')
        pick = {'type': 'frame', 't0': 0.0, 't1': 12.0}
        q = '%s: [broll sunrise]' % script.ASK_TEXT
        self.item(kind='broll', start_word=5, end_word=5, params={'query': 'sunrise'}, status='ask', question=q,
                  pick=dict(pick))
        self.item(kind='broll', start_word=2, end_word=2, params={'query': 'sunrise'}, status='ask',
                  question='Every word this was on is cut. Where should it go?')
        out = self.run_media(answers())
        a, b = self.ed()['items']
        self.assertEqual((a['status'], a['question'], a['pick'], a['start_word'], a['end_word']),
                         ('ask', q, pick, 5, 5))
        self.assertEqual(a['params']['file'], 'broll/sunrise.mp4')     # ready for when Ed picks the time
        self.assertEqual((b['status'], b['question']), ('ask', 'Every word this was on is cut. Where should it go?'))
        self.assertEqual(out['resolved_asks'], 0)

    def test_where_ask_without_a_clip_gets_no_file_pick_over_its_frame_pick(self):
        from youtube import script
        self.lib_file('broll/zebre.mp4')
        self.setup_ed(broll='mine', music='off')
        pick = {'type': 'frame', 't0': 0.0, 't1': 12.0}
        self.item(kind='broll', start_word=5, end_word=5, params={'query': 'zebra'}, status='ask',
                  question='%s: [broll zebra]' % script.ASK_TEXT, pick=dict(pick))
        self.item(kind='broll', start_word=2, end_word=2, params={'query': 'zebra'}, status='ask',
                  question='Every word this was on is cut. Where should it go?')
        self.run_media(answers())
        self.assertEqual(self.ed()['items'][0]['pick'], pick)
        self.assertIsNone(self.ed()['items'][1].get('pick'))    # a file pick would answer only the file

    def test_ask_broll_untouched_when_broll_off(self):
        self.lib_file('broll/ocean.mp4')
        self.setup_ed(broll='off', music='off')
        ed = self.ed()
        ed['items'].append({'id': 'i1', 'kind': 'broll', 'start_word': 2, 'end_word': 4, 'params': {'query': 'ocean'},
                            'status': 'ask', 'question': 'q', 'by': 'script', 'source': 'code', 'step': 'yt_codes'})
        from youtube import edit
        edit.save(self.root, self.slug, ed, ed['rev'])
        self.run_media(answers())
        self.assertEqual(self.ed()['items'][0]['status'], 'ask')
        self.assertEqual(self.free_calls, [])

    def item(self, **f):
        d = {'id': 'i%d' % (len(self.ed()['items']) + 1), 'params': {}, 'status': 'ok', 'question': '', 'by': 'script',
             'source': 'code', 'step': 'yt_codes'}
        d.update(f)
        from youtube import edit
        ed = self.ed()
        ed['items'].append(d)
        edit.save(self.root, self.slug, ed, ed['rev'])

    def test_script_music_wins(self):
        self.lib_file('music/calm.mp3')
        self.lib_file('music/other.mp3')
        self.setup_ed(music='mine', broll='off')
        self.item(kind='music', start_word=2, end_word=6, params={'file': '/videos/library/music/other.mp3'})
        self.run_media(answers(music={'query': 'calm'}))
        self.assertEqual([i['kind'] for i in self.ed()['items']], ['music'])
        self.assertEqual(self.asked, [])        # no music request is even made

    def test_script_broll_not_picked_again(self):
        self.lib_file('broll/ocean.mp4')
        self.setup_ed(broll='mine', music='off')
        self.item(kind='broll', start_word=3, end_word=4, params={'file': 'broll/x.mp4'})
        self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}, {'line': 2, 'query': 'ocean'}]))
        self.assertEqual([(i['start_word'], i['end_word']) for i in self.media_items()], [(5, 8)])

    def test_pick_fully_cut_gives_no_item_and_no_ask(self):
        self.lib_file('broll/ocean.mp4')
        self.setup_ed(broll='mine', music='off')
        self.item(kind='cut', start_word=0, end_word=4, by='claude', source='filler', step='yt_cleanup')
        out = self.run_media(answers(broll=[{'line': 1, 'query': 'ocean'}]))
        self.assertEqual([i['kind'] for i in self.ed()['items']], ['cut'])
        self.assertEqual(out['items'], 0)

    def test_ask_subjects_capped_at_five(self):
        self.lib_file('broll/ocean.mp4')
        self.setup_ed(broll='mine', music='off')
        for k in range(8):
            self.item(kind='broll', start_word=k, end_word=k, params={'query': 'ocean'}, status='ask', question='q')
        out = self.run_media(answers())
        self.assertEqual(out['resolved_asks'], 5)
        self.assertEqual(sum(1 for i in self.ed()['items'] if i['status'] == 'ok'), 5)

    def test_needs_lines_not_duplicated_across_runs(self):
        def search(kind, query, n=6, notes=None, sources=None):
            notes.append('free broll: no key for pexels')
            return []
        self.setup_ed(broll='free', music='off')
        a = answers(broll=[{'line': 1, 'query': 'a'}, {'line': 2, 'query': 'b'}])
        with mock.patch.object(free, 'search', search):
            self.run_media(a)
            self.run_media(a)
        import projects
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertEqual(needs.count('free broll: no key for pexels'), 1)

    def test_free_file_without_license_not_in_library(self):
        self.lib_file('broll/free/orphan.mp4')
        self.assertEqual(media.library('broll'), [])

    def test_check_rejects_bad_answers(self):
        chk = claude_step.ANSWER_CHECKS[steps_continue.MEDIA_PROMPT]
        self.assertEqual(chk({'id': 'broll', 'picks': [{'line': 1, 'query': 'x'}]}), [])
        self.assertEqual(chk({'id': 'music', 'pick': None}), [])
        self.assertTrue(chk({'id': 'broll', 'picks': [{'line': 'one', 'query': 'x'}]}))
        self.assertTrue(chk({'id': 'broll', 'picks': 'x'}))
        self.assertTrue(chk({'id': 'music', 'pick': {'query': ''}}))


if __name__ == '__main__':
    unittest.main()
