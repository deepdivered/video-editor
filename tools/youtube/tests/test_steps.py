"""YouTube start/continue job steps (Task 6). Container and Claude calls are faked."""
import json
import os
import tempfile
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts tools/ and marker/ on sys.path)
import editorconf
from youtube import edit, steps, steps_continue, trim
from jobrun import claude_step
import projects


def W(words, t0=0.0, step=0.5, dur=0.3):
    out, t = [], t0
    for w in words:
        out.append({'w': w, 't0': round(t, 3), 't1': round(t + dur, 3), 'p': 0.9})
        t += step
    return out


PROBE = {'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080,
                      'avg_frame_rate': '30/1'},
                     {'codec_type': 'audio', 'codec_name': 'aac'}],
         'format': {'duration': '60.0'}}
STATS = ''.join('frame:0 pts:0 pts_time:0\nlavfi.signalstats.YMIN=10\nlavfi.signalstats.YAVG=60\n'
                'lavfi.signalstats.YMAX=200\nlavfi.signalstats.UAVG=128\nlavfi.signalstats.VAVG=128\n'
                for _ in range(1))


class FakeContainer:
    """Stands in for docker exec: answers ffprobe, silencedetect and signalstats calls."""

    def __init__(self, silences=''):
        self.calls = []
        self.silences = silences
        self.stats_fail = lambda k: False   # k-th signalstats call fails
        self.preview_out = '/videos/out/drafts/Test video - YT preview 1 (low-res).mp4\n'
        self.render_out = '/videos/out/Test video - YT.mp4\n'
        self.check_out = ''
        self.nstats = 0
        self.sounds = '{"scores": {}}'   # sounds.py output
        self.crop = ''    # cropdetect output (stderr)

    def __call__(self, argv, timeout=None):
        self.calls.append(argv)
        r = mock.Mock(returncode=0, stdout='', stderr='')
        if argv[0] == 'ffprobe':
            r.stdout = json.dumps(PROBE)
        elif any('silencedetect' in a for a in argv):
            r.stderr = self.silences
        elif any('cropdetect' in a for a in argv):
            r.stderr = self.crop
        elif any('signalstats' in a for a in argv):
            self.nstats += 1
            if self.stats_fail(self.nstats):
                r.returncode, r.stderr = 1, 'boom: cannot decode frame %d' % self.nstats
            else:
                r.stdout = STATS
        elif any(a.endswith('sounds.py') for a in argv):
            r.stdout = self.sounds
        elif any(a.endswith('yt_render.py') for a in argv):
            r.stdout = (self.check_out if '--check' in argv else
                        self.preview_out if '--preview' in argv else self.render_out)
        return r

    def kinds(self):
        out = []
        for a in self.calls:
            s = ' '.join(a)
            out.append('probe' if a[0] == 'ffprobe' else 'silence' if 'silencedetect' in s
                       else 'stats' if 'signalstats' in s else 'crop' if 'cropdetect' in s else 'render' if 'yt_render.py' in s else s)
        return out


class Base(unittest.TestCase):
    OPTIONS = {}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.join(self._tmp.name, 'projects')
        self.drop = os.path.join(self._tmp.name, 'in', 'youtube')
        self.lib = os.path.join(self._tmp.name, 'library')
        os.makedirs(self.drop)
        with open(os.path.join(self.drop, 'test.mp4'), 'wb') as f:
            f.write(b'x' * 100)
        for k, v in (('YT_IN', self.drop), ('LIB_HOST', self.lib)):
            p = mock.patch.object(steps, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.box = FakeContainer()
        p = mock.patch.object(steps, '_exec', self.box)
        p.start()
        self.addCleanup(p.stop)
        self.logged = []

        def exec_logged(projdir, stem, argv, timeout, on_kill=None):
            self.logged.append((stem, argv, on_kill))
            r = self.box(argv, timeout)
            return r.returncode, (r.stdout or '') + (r.stderr or '')
        p = mock.patch.object(steps, 'exec_logged', exec_logged)
        p.start()
        self.addCleanup(p.stop)
        self.slug = edit.new_project(self.root, 'Test video', 'test.mp4', dict(self.OPTIONS))
        self.projdir = os.path.join(self.root, self.slug, 'runs', 'r1')
        os.makedirs(self.projdir)
        self.req = {'root': self.root, 'slug': self.slug, 'projdir': self.projdir, 'kind': 'yt_start'}

    def set_ed(self, **fields):
        ed = edit.load(self.root, self.slug)
        ed.update(fields)
        edit.save(self.root, self.slug, ed, ed['rev'])

    def ed(self):
        return edit.load(self.root, self.slug)

    def lib_file(self, rel):
        p = os.path.join(self.lib, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, 'w').close()


class WordsTest(Base):
    def test_words_cached(self):
        calls = []

        def fake_wt(projdir, movie, windows, out):
            calls.append(movie)
            with open(out, 'w') as f:
                json.dump([{'w': ' Hello', 't0': 0.0, 't1': 0.4, 'p': 0.9},
                           {'w': ' world.', 't0': 0.5, 't1': 0.9, 'p': 0.9}], f)
            return 0, ''
        with mock.patch.object(steps, 'run_word_times', fake_wt):
            a = steps.words_impl(self.projdir, self.req)
            b = steps.words_impl(self.projdir, self.req)
            self.assertEqual(calls, ['/videos/in/youtube/test.mp4'])
            self.assertFalse(a['cached'])
            self.assertTrue(b['cached'])
            os.utime(os.path.join(self.drop, 'test.mp4'), (1, 1))   # the recording changed
            steps.words_impl(self.projdir, self.req)
            self.assertEqual(len(calls), 2)
        ed = self.ed()
        self.assertEqual([w['w'] for w in ed['words']], ['Hello', 'world.'])
        self.assertEqual(ed['src']['duration'], 60.0)

    def _sounds(self, stdout):
        self.box.sounds = stdout

        def fake_wt(projdir, movie, windows, out):
            with open(out, 'w') as f:
                json.dump([{'w': 'Hi.', 't0': 0.0, 't1': 0.4, 'p': 0.9}, {'w': 'Bye.', 't0': 6.0, 't1': 6.4, 'p': 0.9}], f)
            return 0, ''
        with mock.patch.object(steps, 'run_word_times', fake_wt):
            out = steps.words_impl(self.projdir, self.req)
        steps._record(self.projdir, 'yt_words', out)
        steps.transcript_impl(self.projdir, self.req)
        return out, [l['text'] for l in self.ed()['lines']]

    def test_laughter_between_words_gets_its_own_line(self):
        out, texts = self._sounds(json.dumps({'scores': {'laughter': [0.0] * 4 + [0.5] * 3}}))
        self.assertEqual(texts, ['Hi.', '[laughter]', 'Bye.'])
        self.assertIn('1 sound labels', out['summary'])

    def test_a_failed_tagger_never_stops_the_transcript(self):
        out, texts = self._sounds('not json')
        self.assertEqual((out['ok'], texts), (True, ['Hi.', 'Bye.']))
        self.assertIn('sound labels failed', out['summary'])

    def test_script_spelling_and_codes_placed(self):
        self.set_ed(script='Look to my right [image dog, right] show me the money.')

        def fake_wt(projdir, movie, windows, out):
            with open(out, 'w') as f:
                json.dump(W(['look', 'to', 'my', 'right', 'show', 'me', 'the', 'munny']), f)
            return 0, ''
        with mock.patch.object(steps, 'run_word_times', fake_wt):
            steps.words_impl(self.projdir, self.req)
        ed = self.ed()
        self.assertEqual(ed['words'][0]['w'], 'Look')   # script spelling
        self.assertEqual(ed['codes'], [{'code': 'image dog, right', 'start_word': 4, 'end_word': 7}])


class TranscriptTest(Base):
    def test_transcript_saved_and_srt_written(self):
        self.set_ed(words=W(['Hello', 'there.', 'Bye', 'now.']))
        steps._record(self.projdir, 'yt_words', {'ok': True, 'gaps': [], 'words': 4})
        out = steps.transcript_impl(self.projdir, self.req)
        self.assertEqual(len(self.ed()['lines']), 2)
        with open(out['srt']) as f:
            self.assertIn('Hello there.', f.read())
        self.assertEqual(os.path.basename(out['srt']), 'Test video.en.hi.srt')


class CleanupTest(Base):
    def words(self):
        # um at 2; a 2 s silence between 4 and 5
        ws = W(['so', 'we', 'um', 'go', 'there'])
        ws += W(['and', 'back.'], t0=ws[-1]['t1'] + 2.0)
        return ws

    def test_cleanup_respects_options(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'cut_fillers': True,
                                                 'mute_sniffs': False, 'look': False})
        steps.cleanup_impl(self.projdir, self.req)
        ed = self.ed()
        self.assertEqual([(i['kind'], i['source'], i['start_word']) for i in ed['items']],
                         [('cut', 'filler', 2)])
        self.assertIsNone(ed['look'])
        self.assertEqual(self.box.kinds(), [])          # nothing measured for options that are off
        # all on (defaults): silence cut, sniff mute, look measured
        self.box.silences = ('[silencedetect @ 0x1] silence_start: 0\n'
                             '[silencedetect @ 0x1] silence_end: 3.5 | silence_duration: 3.5\n'
                             '[silencedetect @ 0x1] silence_start: 3.8\n'
                             '[silencedetect @ 0x1] silence_end: 60 | silence_duration: 1\n')
        self.set_ed(options={})
        steps.cleanup_impl(self.projdir, self.req)
        ed = self.ed()
        got = sorted((i['kind'], i['source']) for i in ed['items'])
        self.assertEqual(got, [('cut', 'filler'), ('cut', 'silence'), ('mute', 'sniff')])
        sil = next(i for i in ed['items'] if i['source'] == 'silence')
        self.assertEqual((sil['start_word'], sil['end_word']), (4, 5))
        self.assertAlmostEqual(sil['params']['t0'], ed['words'][4]['t1'] + 0.15)
        sn = next(i for i in ed['items'] if i['source'] == 'sniff')
        self.assertTrue(ed['words'][4]['t1'] < sn['params']['t0'] < sn['params']['t1'] < ed['words'][5]['t0'])

    def test_look_grades_the_picture_and_stores_the_copy(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'cut_fillers': False,
                                                 'mute_sniffs': False, 'look': True})
        self.box.crop = ('[Parsed_cropdetect_0 @ 0x1] x1:0 x2:1279 y1:180 y2:539 w:1280 h:360 x:0 y:180 '
                         'pts:1 t:0.04 limit:0.094 crop=1280:360:0:180\n')
        seen = []

        def fake_run(name, argv, timeout, log, **kw):
            seen.append(argv)
            return 0, ''
        with mock.patch.object(steps.ss, '_run', fake_run), mock.patch.object(steps, 'HOST_WORK', self.root):
            steps.cleanup_impl(self.projdir, self.req)
        ed = self.ed()
        self.assertEqual(ed['graded'], '/work/%s/graded.mp4' % self.slug)
        self.assertIsNone(ed['look'])
        a = seen[0]
        self.assertEqual(a[a.index('--box') + 1], '1280:360:0:180')
        self.assertEqual(a[a.index('--out') + 1], ed['graded'])

    def test_look_without_bars_grades_the_whole_frame(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'cut_fillers': False,
                                                 'mute_sniffs': False, 'look': True})
        seen = []
        with mock.patch.object(steps.ss, '_run', lambda n, argv, t, l, **k: (seen.append(argv), (0, ''))[1]), \
                mock.patch.object(steps, 'HOST_WORK', self.root):
            steps.cleanup_impl(self.projdir, self.req)
        a = seen[0]
        self.assertEqual(a[a.index('--box') + 1], '1920:1080:0:0')

    def test_look_worker_failure_keeps_original_and_logs(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'cut_fillers': False,
                                                 'mute_sniffs': False, 'look': True})
        with mock.patch.object(steps.ss, '_run', lambda *a, **k: (1, 'boom')), \
                mock.patch.object(steps, 'HOST_WORK', self.root):
            steps.cleanup_impl(self.projdir, self.req)
        self.assertFalse(self.ed().get('graded'))
        self.assertTrue(any('picture not graded' in l for l in projects.load(self.root, self.slug)['job']['log']))

    def test_saved_look_grades_even_when_the_look_option_is_off(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'cut_fillers': False,
                                                 'mute_sniffs': False, 'look': False})
        with open(os.path.join(self.root, self.slug, 'look.json'), 'w') as f:
            f.write('{"mode": 1, "sides": [{"tool": "manual", "bars": {}}]}')
        seen = []
        with mock.patch.object(steps.ss, '_run', lambda n, argv, t, l, **k: (seen.append(argv), (0, ''))[1]), \
                mock.patch.object(steps, 'HOST_WORK', self.root):
            steps.cleanup_impl(self.projdir, self.req)
        a = seen[0]
        self.assertEqual(a[a.index('--look') + 1], os.path.join(self.root, self.slug, 'look.json'))
        self.assertEqual(self.ed()['graded'], '/work/%s/graded.mp4' % self.slug)

    def test_look_off_does_not_grade(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'cut_fillers': False,
                                                 'mute_sniffs': False, 'look': False})
        with mock.patch.object(steps.ss, '_run', side_effect=AssertionError('graded')):
            steps.cleanup_impl(self.projdir, self.req)
        self.assertFalse(self.ed().get('graded'))

    def test_rerun_does_not_duplicate_and_keeps_ed_items(self):
        self.set_ed(words=self.words(), options={'cut_silence': False, 'mute_sniffs': False, 'look': False})
        ed = self.ed()
        edit.add_item(ed, 'mute', 0, 0, by='ed', source='ed')
        edit.save(self.root, self.slug, ed, ed['rev'])
        steps.cleanup_impl(self.projdir, self.req)
        steps.cleanup_impl(self.projdir, self.req)
        self.assertEqual(sorted((i['kind'], i['by']) for i in self.ed()['items']),
                         [('cut', 'claude'), ('mute', 'ed')])

    def test_ed_deleted_cleanup_not_readded(self):
        words = W(['so', 'um', 'we', 'uh', 'go'])
        # Ed deleted a cut over words 0..1 (it overlaps the um at 1); the uh at 3 is new
        self.set_ed(words=words, options={'cut_silence': False, 'mute_sniffs': False, 'look': False},
                    deleted=[{'kind': 'cut', 'start_word': 0, 'end_word': 1}])
        steps.cleanup_impl(self.projdir, self.req)
        self.assertEqual([(i['kind'], i['start_word']) for i in self.ed()['items']], [('cut', 3)])


class TrimTest(Base):
    def test_trim_off_adds_nothing(self):
        self.set_ed(words=W(['hi']), lines=[])
        out = steps.trim_impl(self.projdir, self.req)
        self.assertEqual(self.ed()['items'], [])
        self.assertTrue(out['ok'])

    def test_trim_asks_claude_and_adds_cuts(self):
        from youtube import transcript
        # two welcomes -> Claude decides (it picks the last take)
        words = W(['welcome', 'to', 'fireside.', 'oops.', 'welcome', 'to', 'fireside.', 'body.', 'bye', 'now.',
                   'end.'])
        lines = transcript.lines(words, [])
        self.set_ed(words=words, lines=lines,
                    options={'trim_ends': True, 'start_words': 'welcome to fireside'})
        asked = []

        def fake_ask(prompt_name, inputs, out_file, timeout=1800, projdir=None, tools=None):
            with open(inputs['batch_file']) as f:
                item = json.load(f)['items'][0]
            asked.append((prompt_name, item))
            self.assertEqual(tools, steps.batch_tools(self.projdir))
            with open(out_file, 'w') as f:
                json.dump({'answers': [{'id': 'trim', 'start': item['start_candidates'][-1],
                                        'end': item['end_candidates'][-1]}]}, f)
            return {}
        with mock.patch.object(claude_step, 'ask', fake_ask):
            steps.trim_impl(self.projdir, self.req)
        self.assertTrue(asked[0][0].endswith('youtube/prompts/trim'))
        items = self.ed()['items']
        self.assertEqual([(i['kind'], i['source'], i['start_word'], i['status']) for i in items],
                         [('cut', 'trim', 0, 'ok'), ('cut', 'trim', 10, 'ok')])
        self.assertEqual(items[0]['end_word'], 3)


    def lucky_find(self, start, end):
        """Claude's find answer for the lucky trim step; returns the items it was given."""
        got = []

        def ask(prompt_name, inputs, out_file, timeout=1800, projdir=None, tools=None):
            with open(inputs['batch_file']) as f:
                item = json.load(f)['items'][0]
            got.append((prompt_name, item))
            with open(out_file, 'w') as f:
                json.dump({'answers': [{'id': 'trim', 'start': start, 'end': end}]}, f)
            return {}
        p = mock.patch.object(claude_step, 'ask', ask)
        p.start()
        self.addCleanup(p.stop)
        return got

    def test_lucky_finds_the_ends_with_no_words_to_go_on(self):
        from youtube import transcript
        words = W(['ok', 'ready?', 'hi', 'everyone.', 'body', 'here.', 'thats', 'our', 'show.', 'off.'])
        lines = transcript.lines(words, [])
        self.set_ed(words=words, lines=lines,
                    options={'lucky': True, 'trim_ends': True, 'start_words': 'welcome to fireside'})
        got = self.lucky_find(lines[1]['n'], lines[-2]['n'])
        steps.trim_impl(self.projdir, self.req)
        self.assertTrue(got[0][0].endswith('youtube/prompts/trim_find'))
        item = got[0][1]
        self.assertEqual(sorted(item['need']), ['end', 'start'])
        self.assertTrue(item['head_sheet'].startswith(os.path.join(self.projdir, 'scratch')))
        self.assertTrue(any('tile=' in ' '.join(c) for c in self.box.calls))
        self.assertEqual(trim.sides(self.ed()['items']), {'start', 'end'})
        self.assertEqual(projects.load(self.root, self.slug)['job'].get('needs') or [], [])

    def test_lucky_never_asks_and_says_what_it_kept(self):
        words = W(['hello', 'there.', 'chat', 'chat.', 'more.'])
        from youtube import transcript
        self.set_ed(words=words, lines=transcript.lines(words, []),
                    options={'lucky': True, 'trim_ends': True, 'start_words': 'welcome to fireside'})
        self.lucky_find(None, None)
        steps.trim_impl(self.projdir, self.req)
        self.assertEqual([i for i in self.ed()['items'] if i['status'] == 'ask'], [])
        needs = projects.load(self.root, self.slug)['job'].get('needs') or []
        self.assertTrue(any(n.startswith('Lucky: could not place the start') for n in needs), needs)
        self.assertTrue(any(n.startswith('Lucky: could not place the end') for n in needs), needs)


def fake_codes_ask(answer_for):
    """claude_step.ask stand-in: answers each batch item with answer_for(item)."""
    def ask(prompt_name, inputs, out_file, timeout=1800, projdir=None, tools=None):
        assert tools == steps.batch_tools(projdir), tools
        with open(inputs['batch_file']) as f:
            items = json.load(f)['items']
        with open(out_file, 'w') as f:
            json.dump({'answers': [dict(answer_for(it), id=it['id']) for it in items]}, f)
        return {}
    return ask


class AfterNotesTest(Base):
    def test_after_notes_puts_the_state_back_and_counts_this_pass(self):
        projects = steps.projects
        note = {'t': 0.0, 'thread': [], 'processed_at': '2026-12-25T10:00:05+00:00'}
        self.set_ed(notes=[dict(note, id='n1', status='done'), dict(note, id='n2', status='open'),
                           dict(note, id='n3', status='done', processed_at='2026-12-25T09:00:00+00:00'),
                           {'id': 'n4', 't': 0.0, 'status': 'open', 'thread': []}])
        for prev, want in (('waiting', 'waiting'), ('rendered', 'rendered'), (None, 'ready'), ('needs you', 'ready')):
            steps.after_job(self.root, self.slug, 'yt_notes', {'prev_state': prev, 'made_at': '2026-12-25T10:00:00Z'})
            job = projects.load(self.root, self.slug)['job']
            self.assertEqual((job['state'], job['log'][-1]), (want, 'notes: 1 done, 1 need you'))
        self.assertFalse(os.path.isdir(os.path.join(self.root, 'queue'))
                         and [n for n in os.listdir(os.path.join(self.root, 'queue')) if n.endswith('.json')])


class CodesTest(Base):
    def setUp(self):
        super().setUp()
        self.req['kind'] = 'yt_continue'

    def test_codes_missing_file_asks(self):
        self.lib_file('photos/cat.png')
        self.set_ed(words=W(['look', 'here', 'show', 'me', 'the', 'money.', 'and', 'here.']),
                    codes=[{'code': 'image dog, right', 'start_word': 2, 'end_word': 5},
                           {'code': 'image cat, left', 'start_word': 6, 'end_word': 7},
                           {'code': 'image owl', 'ask': script_ask(), 'near': 1}])

        def answer(it):
            name = it['code'].split()[1].rstrip(',')
            return {'kind': 'picture', 'params': {'file': 'photos/%s.png' % name, 'place': 'right'},
                    'status': 'ok', 'question': ''}
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(answer)):
            steps_continue.codes_impl(self.projdir, self.req)
        items = self.ed()['items']
        self.assertEqual([(i['status'], i['start_word'], i['by'], i['source']) for i in items],
                         [('ask', 2, 'script', 'code'), ('ok', 6, 'script', 'code'), ('ask', 1, 'script', 'code')])
        self.assertIn('photos/dog.png', items[0]['question'])
        self.assertIn('videos/library', items[0]['question'])
        self.assertEqual(items[1]['params']['file'], '/videos/library/photos/cat.png')
        self.assertEqual(items[1]['params']['box'], steps_continue.PLACES['right'])
        self.assertIn("couldn't find where you said this", items[2]['question'])

    def test_cut_shrinks_code_item(self):
        words = W(['so', 'look', 'um', 'at', 'this', 'uh'])
        self.set_ed(words=words, items=[
            {'id': 'i1', 'kind': 'cut', 'start_word': 2, 'end_word': 2, 'params': {}, 'status': 'ok',
             'question': '', 'by': 'claude', 'source': 'filler'},
            {'id': 'i2', 'kind': 'cut', 'start_word': 5, 'end_word': 5, 'params': {}, 'status': 'ok',
             'question': '', 'by': 'claude', 'source': 'filler'}],
            codes=[{'code': 'text "hi"', 'start_word': 2, 'end_word': 5},
                   {'code': 'text "uh"', 'start_word': 5, 'end_word': 5}])

        def answer(it):
            return {'kind': 'text', 'params': {'text': 'hi'}, 'status': 'ok', 'question': ''}
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(answer)):
            steps_continue.codes_impl(self.projdir, self.req)
        items = self.ed()['items']
        self.assertEqual([(i['start_word'], i['end_word'], i['status']) for i in items[2:]],
                         [(3, 4, 'ok'), (5, 5, 'ask')])
        self.assertTrue(items[3]['question'])

    def test_ed_items_never_shrunk(self):
        ed = {'words': W(['a', 'um', 'b']), 'items': [
            {'kind': 'cut', 'start_word': 1, 'end_word': 1, 'params': {}, 'status': 'ok', 'by': 'claude'},
            {'kind': 'text', 'start_word': 1, 'end_word': 2, 'params': {}, 'status': 'ok', 'by': 'ed'}]}
        steps.apply_cuts(ed)
        self.assertEqual((ed['items'][1]['start_word'], ed['items'][1]['status']), (1, 'ok'))

    def test_music_runs_to_stop_and_notes_items(self):
        self.lib_file('music/calm.mp3')
        self.set_ed(words=W(['one', 'two', 'three', 'four', 'five', 'six']),
                    chat_notes='put text Hello on word two',
                    codes=[{'code': 'music calm', 'start_word': 1, 'end_word': 1},
                           {'code': 'music stop', 'start_word': 4, 'end_word': 4}])

        def answer(it):
            if it['id'] == 'notes':
                return {'items': [{'kind': 'text', 'start_word': 1, 'end_word': 1,
                                   'params': {'text': 'Hello'}, 'status': 'ok', 'question': ''}]}
            if 'stop' in it['code']:
                return {'kind': 'music', 'params': {'stop': True}, 'status': 'ok', 'question': ''}
            return {'kind': 'music', 'params': {'file': 'music/calm.mp3'}, 'status': 'ok', 'question': ''}
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(answer)):
            steps_continue.codes_impl(self.projdir, self.req)
        items = self.ed()['items']
        self.assertEqual([(i['kind'], i['start_word'], i['end_word'], i['source']) for i in items],
                         [('music', 1, 3, 'code'), ('text', 1, 1, 'claude')])

    def test_unplaced_music_stop_asks(self):
        self.lib_file('music/calm.mp3')
        self.set_ed(words=W(['one', 'two', 'three', 'four', 'five', 'six']),
                    codes=[{'code': 'music calm', 'start_word': 1, 'end_word': 1},
                           {'code': 'music stop', 'ask': script_ask(), 'near': 3}])

        def answer(it):
            if 'stop' in it['code']:
                return {'kind': 'music', 'params': {'stop': True}, 'status': 'ok', 'question': ''}
            return {'kind': 'music', 'params': {'file': 'music/calm.mp3'}, 'status': 'ok', 'question': ''}
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(answer)):
            steps_continue.codes_impl(self.projdir, self.req)
        items = self.ed()['items']
        self.assertEqual([(i['kind'], i['start_word'], i['end_word'], i['status']) for i in items],
                         [('music', 1, 5, 'ok'), ('music', 3, 3, 'ask')])
        self.assertIn('music stop', items[1]['question'])

    def test_notes_item_past_end_asks(self):
        self.set_ed(words=W(['one', 'two', 'three']), chat_notes='text Bye at the very end')

        def answer(it):
            return {'items': [{'kind': 'text', 'start_word': 7, 'end_word': 9,
                               'params': {'text': 'Bye'}, 'status': 'ok', 'question': ''}]}
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(answer)):
            steps_continue.codes_impl(self.projdir, self.req)
        items = self.ed()['items']
        self.assertEqual([(i['kind'], i['start_word'], i['end_word'], i['status']) for i in items],
                         [('text', 2, 2, 'ask')])
        self.assertTrue(items[0]['question'])
        self.assertEqual(items[0]['params']['text'], 'Bye')

    def test_rerun_codes_no_duplicates(self):
        self.set_ed(words=W(['a', 'b', 'c']), codes=[{'code': 'cut', 'start_word': 1, 'end_word': 1}])

        def answer(it):
            return {'kind': 'cut', 'params': {}, 'status': 'ok', 'question': ''}
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(answer)):
            steps_continue.codes_impl(self.projdir, self.req)
            steps_continue.codes_impl(self.projdir, self.req)
        self.assertEqual(len(self.ed()['items']), 1)


def script_ask():
    from youtube import script
    return script.ASK_TEXT


class CodePicksTest(Base):
    def test_unplaced_code_and_late_note_get_frame_picks(self):
        words = W(['w%d' % k for k in range(80)])      # 0..40 s
        ed = {'words': words, 'src': {'duration': 40.0},
              'codes': [{'code': 'image owl', 'ask': script_ask(), 'near': 30},
                        {'code': 'image cat', 'start_word': 2, 'end_word': 3},
                        {'code': 'music stop', 'ask': script_ask(), 'near': 5}]}
        answers = [{'id': 'c1', 'kind': 'text', 'params': {'text': 'owl'}, 'status': 'ok', 'question': ''},
                   {'id': 'c2', 'kind': 'text', 'params': {'text': 'cat'}, 'status': 'ok', 'question': ''},
                   {'id': 'c3', 'kind': 'music', 'params': {'stop': True}, 'status': 'ok', 'question': ''},
                   {'id': 'notes', 'items': [{'kind': 'text', 'start_word': 500, 'end_word': 500,
                                              'params': {'text': 'late'}, 'status': 'ok', 'question': ''}]}]
        out = steps_continue.code_items(ed, answers)
        picks = [t[8].get('pick') if len(t) > 8 else None for t in out]
        self.assertEqual(picks[0], {'type': 'frame', 't0': 5.0, 't1': 25.8,     # w30 15.0 .. w31 15.8, +-10 s
                                    'len': 'line'})                             # I3: to the line's end
        self.assertIsNone(picks[1])                                             # placed: no pick
        self.assertIsNone(picks[2])                                             # where music stops: plain ask
        self.assertEqual(picks[3], {'type': 'frame', 't0': 20.0, 't1': 40.0, 'len': 'line'})   # the last 20 s

    def test_unplaced_code_pick_keeps_its_intended_length(self):
        """Final review I3: an unplaced code's pick says how long the item runs once Ed picks the time."""
        words = W(['w%d' % k for k in range(80)])
        ed = {'words': words, 'src': {'duration': 40.0},
              'codes': [{'code': 'image owl, right, 5s', 'ask': script_ask(), 'near': 10},
                        {'code': 'music calm', 'ask': script_ask(), 'near': 4},
                        {'code': 'music stop', 'start_word': 40, 'end_word': 40},
                        {'code': 'music stop', 'start_word': 60, 'end_word': 60}]}
        answers = [{'id': 'c1', 'kind': 'picture', 'params': {}, 'status': 'ask', 'question': 'x'},
                   {'id': 'c2', 'kind': 'music', 'params': {'file': 'calm.mp3'}, 'status': 'ok', 'question': ''},
                   {'id': 'c3', 'kind': 'music', 'params': {'stop': True}, 'status': 'ok', 'question': ''},
                   {'id': 'c4', 'kind': 'music', 'params': {'stop': True}, 'status': 'ok', 'question': ''}]
        out = steps_continue.code_items(ed, answers)
        picks = [t[8].get('pick') for t in out]
        self.assertEqual(picks[0]['len'], 5.0)
        self.assertEqual((picks[1]['until'], picks[1]['stops']), ('stop', [20.0, 30.0]))

    def test_code_pick_reaches_the_item(self):
        self.req['kind'] = 'yt_continue'
        self.set_ed(words=W(['a', 'b', 'c', 'd']), src={'duration': 2.0},
                    codes=[{'code': 'text hi', 'ask': script_ask(), 'near': 1}])
        with mock.patch.object(claude_step, 'ask', fake_codes_ask(
                lambda it: {'kind': 'text', 'params': {'text': 'hi'}, 'status': 'ok', 'question': ''})):
            steps_continue.codes_impl(self.projdir, self.req)
        it = self.ed()['items'][0]
        self.assertEqual((it['status'], it['pick']['type']), ('ask', 'frame'))


class PreviewNeedsReplacedTest(Base):
    def test_preview_replaces_old_ask_and_ready_lines(self):
        self.set_ed(words=W(['a', 'b', 'c']))
        projects.add_needs(self.root, self.slug, ['Preview ready: old.mp4', 'Ask: item 3 (text) at 0:01: gone?',
                                                  'Other line'])
        steps_continue.preview_impl(self.projdir, self.req)
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertNotIn('Preview ready: old.mp4', needs)
        self.assertNotIn('Ask: item 3 (text) at 0:01: gone?', needs)
        self.assertIn('Other line', needs)


class FirstPassTest(Base):
    def test_intro_outro_music_from_options(self):
        self.lib_file('intro/hi.mp4')
        self.lib_file('music/bed.mp3')
        self.set_ed(words=W(['a', 'b', 'c']),
                    options={'intro': 'hi.mp4', 'outro': 'outro/missing.mp4', 'music': 'mine',
                             'music_file': 'music/bed.mp3'})
        steps_continue.first_pass_impl(self.projdir, self.req)
        items = self.ed()['items']
        self.assertEqual([(i['kind'], i['start_word'], i['end_word'], i['status']) for i in items],
                         [('intro', 0, 0, 'ok'), ('outro', 2, 2, 'ask'), ('music', 0, 2, 'ok')])
        self.assertEqual(items[0]['params']['file'], '/videos/library/intro/hi.mp4')


class PreviewTest(Base):
    def items(self):
        return [{'id': 'i1', 'kind': 'cut', 'start_word': 1, 'end_word': 1, 'params': {}, 'status': 'ok',
                 'question': '', 'by': 'claude', 'source': 'filler'},
                {'id': 'i2', 'kind': 'picture', 'start_word': 2, 'end_word': 2, 'params': {},
                 'status': 'ask', 'question': 'Which picture?', 'by': 'script', 'source': 'code'}]

    def test_preview_needs_lines(self):
        self.set_ed(words=W(['a', 'um', 'b', 'c']), items=self.items())
        out = steps_continue.preview_impl(self.projdir, self.req)
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertEqual(needs[0], 'Preview ready: /videos/out/drafts/Test video - YT preview 1 (low-res).mp4')
        self.assertEqual(needs[1:], ['Ask: item 2 (picture) at 0:01: Which picture?'])
        self.assertEqual(len(self.ed()['items']), 2)
        render = next(c for c in self.box.calls if any(a.endswith('yt_render.py') for a in c))
        self.assertIn('--preview', render)
        self.assertEqual(render[-2], '/videos/out/drafts')
        with open(out['plan']) as f:
            self.assertTrue(json.load(f)['preview'])

    def test_lucky_drops_ask_items_with_note(self):
        self.set_ed(words=W(['a', 'um', 'b', 'c']), items=self.items(), options={'lucky': True})
        steps_continue.preview_impl(self.projdir, self.req)
        ed = self.ed()
        self.assertEqual([i['id'] for i in ed['items']], ['i1'])
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertIn('Lucky: left out picture at 0:01: Which picture?', needs)
        self.assertFalse(any(n.startswith('Ask:') for n in needs))


class GreenNeedsTest(Base):
    NOTE = 'Green screen: no background picked — used plain dark grey'

    def test_preview_passes_green_note_to_needs(self):
        self.set_ed(words=W(['a', 'b']), options={'green': {'on': True, 'background': None}})
        projects.add_needs(self.root, self.slug, ['Green screen: background not found (old.mp4) — used plain dark grey'])
        self.box.preview_out = ('Green screen key colour: 0x00b140 (standard, no screen found)\n' + self.NOTE +
                                '\nGreen screen: no green/blue screen found at the frame edge — used standard green'
                                '\n/videos/out/drafts/Test video - YT preview 1 (low-res).mp4\n')
        out = steps_continue.preview_impl(self.projdir, self.req)
        self.assertEqual(out['file'], '/videos/out/drafts/Test video - YT preview 1 (low-res).mp4')
        steps_continue.preview_impl(self.projdir, self.req)      # a second preview: no duplicate
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertEqual([n for n in needs if n.startswith('Green screen')],      # stale one gone, log line never
                         [self.NOTE, 'Green screen: no green/blue screen found at the frame edge — used standard green'])
        self.assertIn('Preview ready: /videos/out/drafts/Test video - YT preview 1 (low-res).mp4', needs)

    def test_background_picked_later_clears_note(self):
        self.set_ed(words=W(['a', 'b']))
        projects.add_needs(self.root, self.slug, [self.NOTE])
        steps_continue.preview_impl(self.projdir, self.req)
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertFalse(any(n.startswith('Green screen: ') for n in needs))

    def test_render_check_replaces_green_note(self):
        self.set_ed(words=W(['a', 'b']))
        projects.add_needs(self.root, self.slug, [self.NOTE])
        self.box.check_out = self.NOTE + '\n'
        out = steps_continue.render_impl(self.projdir, self.req)
        steps._record(self.projdir, 'yt_render', out)
        steps_continue.check_impl(self.projdir, self.req)
        needs = projects.load(self.root, self.slug)['job']['needs']
        self.assertEqual(needs, ['Rendered: /videos/out/Test video - YT.mp4', self.NOTE])


class RenderStepsTest(Base):
    def test_render_refuses_ask_items(self):
        from jobrun import checklist as cl
        self.set_ed(words=W(['a', 'b']), items=[
            {'id': 'i1', 'kind': 'picture', 'start_word': 0, 'end_word': 0, 'params': {},
             'status': 'ask', 'question': 'Which?', 'by': 'script', 'source': 'code'}])
        with self.assertRaises(cl.Stop):
            steps_continue.render_impl(self.projdir, self.req)
        self.assertFalse(any('yt_render.py' in ' '.join(c) for c in self.box.calls))

    def test_render_then_check(self):
        self.set_ed(words=W(['a', 'b']))
        projects.add_needs(self.root, self.slug, [
            'Preview ready: /videos/out/drafts/x.mp4', 'Ask: item 1 (picture) at 0:00: Which?',
            'Lucky: left out sound at 0:01: Which?', 'Something else'])
        self.box.check_out = 'Render check: the sound is silent\n'
        out = steps_continue.render_impl(self.projdir, self.req)
        self.assertEqual(out['file'], '/videos/out/Test video - YT.mp4')
        steps._record(self.projdir, 'yt_render', out)
        chk = steps_continue.check_impl(self.projdir, self.req)
        self.assertEqual(chk['problems'], ['Render check: the sound is silent'])
        job = projects.load(self.root, self.slug)['job']
        self.assertEqual(job['state'], 'rendered')
        self.assertEqual(job['needs'], ['Lucky: left out sound at 0:01: Which?', 'Something else',
                                        'Rendered: /videos/out/Test video - YT.mp4',
                                        'Render check: the sound is silent'])

    def test_a_look_saved_later_reaches_the_render(self):
        self.set_ed(words=W(['a', 'b']))
        d = os.path.join(self.root, self.slug)
        look, graded = os.path.join(d, 'look.json'), os.path.join(d, 'graded.mp4')
        with mock.patch.object(steps, 'make_graded', return_value=('/work/g.mp4', None)) as g:
            steps_continue.refresh_look(self.root, self.slug)
            self.assertFalse(g.called)                                      # no look: nothing to do
            open(look, 'w').close()
            steps_continue.render_impl(self.projdir, self.req)
            self.assertEqual(g.call_count, 1)
            self.assertEqual(edit.load(self.root, self.slug)['graded'], '/work/g.mp4')
            open(graded, 'w').close()
            os.utime(look, (1, 1))
            steps_continue.refresh_look(self.root, self.slug)
            self.assertEqual(g.call_count, 1)                               # the graded copy is newer than the look
            os.utime(graded, (0, 0))
            steps_continue.refresh_look(self.root, self.slug)
            self.assertEqual(g.call_count, 2)                               # the look was changed again

    def test_subtitles_follow_the_cuts(self):
        ed = {'lines': [{'n': 1, 'start': 1.0, 'end': 3.0, 'text': 'one'}, {'n': 2, 'start': 5.0, 'end': 7.0, 'text': 'cut away'},
                        {'n': 3, 'start': 9.0, 'end': 12.0, 'text': 'half'}, {'n': 4, 'start': 20.0, 'end': 21.0, 'text': 'last'}]}
        got = steps_continue.subtitle_lines(ed, {'spans': [[0, 4], [10, 30]]}, 2.0)
        self.assertEqual([(l['n'], l['start'], l['end'], l['text']) for l in got], [(1, 3.0, 5.0, 'one'), (2, 6.0, 8.0, 'half'), (3, 16.0, 17.0, 'last')])

    def test_subtitles_are_saved_beside_the_video_only_when_ticked(self):
        with tempfile.TemporaryDirectory() as d:
            pl = os.path.join(d, 'plan-full.json')
            with open(pl, 'w') as f:
                json.dump({'spans': [[0.0, 10.0]], 'intro': None}, f)
            ed = {'lines': [{'n': 1, 'start': 1.0, 'end': 2.0, 'text': 'Hi.'}], 'options': {}}
            ran = []

            def box(argv, timeout=None):
                ran.append(argv)
                return mock.Mock(returncode=len(ran) - 1, stdout='', stderr='no room')
            with mock.patch.object(steps, '_exec', box), \
                    mock.patch.object(steps_continue.claude_step, 'container_path', lambda h: '/work/' + os.path.basename(h)):
                self.assertIsNone(steps_continue.save_subtitles(ed, pl, '/videos/out/A - YT.mp4'))
                self.assertEqual(ran, [])
                ed['options'] = {'subtitles': True}
                self.assertIn('A - YT.en.hi.srt', steps_continue.save_subtitles(ed, pl, '/videos/out/A - YT.mp4'))
                self.assertEqual(ran, [['cp', '/work/subtitles.srt', '/videos/out/A - YT.en.hi.srt']])
                with self.assertRaises(OSError):         # the copy failed: check_impl says so
                    steps_continue.save_subtitles(ed, pl, '/videos/out/A - YT.mp4')
            with open(os.path.join(d, 'subtitles.srt')) as f:
                self.assertIn('Hi.', f.read())

    def test_render_kill_stops_container_render(self):
        from youtube import steps as S
        self.set_ed(words=W(['a', 'b']))
        killed = []

        def fake_run(name, argv, timeout, log_path, cwd=None, on_kill=None):
            self.assertEqual(argv[:6], ['docker', 'exec', 'video-editor', 'nice', '-n', '19'])
            on_kill()
            raise claude_step.StepTimeout(['%s: no result' % name])
        with mock.patch.object(S, 'exec_logged', REAL_EXEC_LOGGED), \
                mock.patch.object(S.ss, '_run', fake_run), \
                mock.patch.object(S.subprocess, 'run', lambda argv, **kw: killed.append(argv)):
            with self.assertRaises(claude_step.StepTimeout):
                steps_continue.render_impl(self.projdir, self.req)
        plan_c = claude_step.container_path(os.path.join(self.root, self.slug, 'plan-full.json'))
        self.assertEqual(len(killed), 1)
        self.assertEqual(killed[0][:3], ['docker', 'exec', 'video-editor'])
        self.assertIn("'[y]t_render.py %s'" % plan_c, ' '.join(killed[0]))


REAL_EXEC_LOGGED = steps.exec_logged


class PureTest(unittest.TestCase):
    def test_bursts_between_silences(self):
        sil = [[0.0, 1.0], [1.3, 3.0], [5.0, 6.0]]
        self.assertEqual(steps.bursts(sil, 6.0), [(1.0, 1.3)])

    def test_parse_silences_open_end(self):
        text = ('[silencedetect @ 0x1] silence_start: 0\n'
                '[silencedetect @ 0x1] silence_end: 1.5 | silence_duration: 1.5\n'
                '[silencedetect @ 0x1] silence_start: 4\n')
        self.assertEqual(steps.parse_silences(text, 6.0), [[0.0, 1.5], [4.0, 6.0]])

    def test_parse_signalstats_skips_incomplete(self):
        text = STATS + 'frame:1\nlavfi.signalstats.YAVG=1\n'
        got = steps.parse_signalstats(text)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]['YAVG'], 60.0)


class JoinTest(Base):
    A = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720, "r_frame_rate": "30/1", "pix_fmt": "yuv420p"},
                     {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}], "format": {"duration": "10"}}

    def setUp(self):
        super().setUp()
        for n in ('a.mp4', 'b.mp4'):
            with open(os.path.join(self.drop, n), 'wb') as f:
                f.write(b'y' * 50)
        p = mock.patch.object(steps, 'HOST_WORK', self._tmp.name)
        p.start()
        self.addCleanup(p.stop)
        self.infos = {'/videos/in/youtube/a.mp4': self.A, '/videos/in/youtube/b.mp4': self.A}
        p = mock.patch.object(steps, '_probe_raw', lambda movie: self.infos[movie])
        p.start()
        self.addCleanup(p.stop)
        self.runs = []

        def run(projdir, stem, argv, timeout, on_kill=None):
            self.runs.append(argv)
            with open(os.path.join(self.root, self.slug, 'joined.mp4'), 'wb') as f:
                f.write(b'joined')
            return 0, ''
        p = mock.patch.object(steps, 'exec_logged', run)
        p.start()
        self.addCleanup(p.stop)

        def fn(e):
            e['join'] = ['a.mp4', 'b.mp4']
        steps.update(self.root, self.slug, fn)

    def test_source_paths_prefers_the_joined_file(self):
        host, cont = steps.source_paths({'source': 'a.mp4', 'joined': '/work/projects/%s/joined.mp4' % self.slug})
        self.assertEqual(cont, '/work/projects/%s/joined.mp4' % self.slug)
        self.assertEqual(host, os.path.join(self._tmp.name, 'projects', self.slug, 'joined.mp4'))

    def test_same_format_clips_are_joined_by_copying_and_offsets_are_kept(self):
        ed = steps.ensure_joined(self.root, self.slug, self.projdir)
        self.assertEqual(len(self.runs), 1)
        self.assertIn('concat', self.runs[0])
        self.assertIn('copy', self.runs[0])
        self.assertEqual(ed['joined'], '/work/projects/%s/joined.mp4' % self.slug)
        self.assertEqual([(c['name'], c['start']) for c in ed['clip_info']], [('a.mp4', 0.0), ('b.mp4', 10.0)])
        self.assertEqual(self.ed()['joined'], ed['joined'])

    def test_different_formats_are_re_encoded(self):
        self.infos['/videos/in/youtube/b.mp4'] = dict(self.A, streams=[dict(self.A['streams'][0], width=1920, height=1080), self.A['streams'][1]])
        steps.ensure_joined(self.root, self.slug, self.projdir)
        self.assertIn('-filter_complex', self.runs[0])

    def test_unchanged_join_is_not_made_twice_but_a_new_order_is(self):
        steps.ensure_joined(self.root, self.slug, self.projdir)
        steps.ensure_joined(self.root, self.slug, self.projdir)
        self.assertEqual(len(self.runs), 1)
        steps.update(self.root, self.slug, lambda e: e.update(join=['b.mp4', 'a.mp4']))
        steps.ensure_joined(self.root, self.slug, self.projdir)
        self.assertEqual(len(self.runs), 2)

    def test_no_join_means_nothing_happens(self):
        steps.update(self.root, self.slug, lambda e: e.pop('join'))
        ed = steps.ensure_joined(self.root, self.slug, self.projdir)
        self.assertEqual(self.runs, [])
        self.assertNotIn('joined', ed)

    def test_a_failed_join_says_why(self):
        with mock.patch.object(steps, 'exec_logged', lambda *a, **k: (1, 'boom')):
            with self.assertRaises(steps.cl.Invalid) as e:
                steps.ensure_joined(self.root, self.slug, self.projdir)
        self.assertIn('boom', str(e.exception))

    def test_words_run_on_the_joined_file(self):
        seen = []

        def fake_wt(projdir, movie, windows, out):
            seen.append(movie)
            with open(out, 'w') as f:
                json.dump([{'w': ' Hi', 't0': 0.0, 't1': 0.4, 'p': 0.9}], f)
            return 0, ''
        with mock.patch.object(steps, 'run_word_times', fake_wt):
            steps.words_impl(self.projdir, self.req)
        self.assertEqual(seen, ['/work/projects/%s/joined.mp4' % self.slug])


if __name__ == '__main__':
    unittest.main()


class DropFolderTest(unittest.TestCase):
    def test_default_drop_is_videos_in_youtube_not_under_movies(self):
        import importlib, subprocess, sys
        env = {k: v for k, v in os.environ.items() if k not in ('JOB_YT_IN', 'JOB_VIDEOS_IN')}
        out = subprocess.run([sys.executable, '-c', 'import sys; sys.path[:0]=%r; from youtube import steps; print(steps.YT_IN)'
                              % [os.path.dirname(os.path.dirname(helpers.HERE)), os.path.join(os.path.dirname(os.path.dirname(helpers.HERE)), 'marker')]],
                             capture_output=True, text=True, env=env)
        self.assertEqual(out.stdout.strip(), editorconf.VIDEOS + '/in/youtube', out.stderr)
