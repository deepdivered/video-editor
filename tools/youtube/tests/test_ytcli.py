"""Chat CLI (Task 7): start / list / show / add / notes / continue / render."""
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

import helpers  # noqa: F401  (puts tools/ and marker/ on sys.path)
from youtube import edit, prerun, presets, steps, ytcli
import projects


class CLI(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.td.name, 'projects')
        self.drop = os.path.join(self.td.name, 'in', 'youtube')
        self.lib = os.path.join(self.td.name, 'library')
        for d in (self.root, self.drop, os.path.join(self.lib, 'intro')):
            os.makedirs(d)
        open(os.path.join(self.lib, 'intro', 'open.mp4'), 'wb').close()
        self.rec = os.path.join(self.drop, 'Ep 12.mp4')
        with open(self.rec, 'wb') as f:
            f.write(b'x')
        old = time.time() - 120
        os.utime(self.rec, (old, old))
        p = mock.patch.object(ytcli, 'SLEEP', lambda s: None)   # the settle wait (tests that care patch it)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.td.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = ytcli.main(['--root', self.root, '--drop', self.drop, '--library', self.lib] + list(args),
                          out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def queue(self):
        d = os.path.join(self.root, 'queue')
        return sorted(n for n in os.listdir(d) if n.endswith('.json')) if os.path.isdir(d) else []

    def test_cli_start_uses_preset(self):
        presets.save(self.root, 'Fireside', {'options': dict(steps.OPTION_DEFAULTS, trim_ends=True, broll='mine',
                                                             intro='intro/open.mp4'),
                                             'start_words': 'welcome to fireside', 'end_words': 'bye'})
        sf = os.path.join(self.td.name, 'script.txt')
        with open(sf, 'w') as f:
            f.write('Welcome [text "Alex", lower third] to the show')
        code, out, err = self.run_cli('start', 'Ep 12.mp4', '--preset', 'Fireside', '--title', 'Episode 12',
                                      '--script-file', sf)
        self.assertEqual(code, 0, err)
        slug = out.split()[-1] if out.strip() else None
        self.assertEqual(slug, 'ep-12')        # slugs come from the recording; the title is Ed's
        ed = edit.load(self.root, slug)
        o = ed['options']
        self.assertEqual((o['trim_ends'], o['broll'], o['intro']), (True, 'mine', 'intro/open.mp4'))
        self.assertEqual((o['start_words'], o['end_words'], o['music_file']), ('welcome to fireside', 'bye', None))
        self.assertEqual(ed['script'], 'Welcome [text "Alex", lower third] to the show')
        self.assertEqual(ed['source'], 'Ep 12.mp4')
        self.assertTrue(self.queue()[0].endswith('-ep-12-yt_start.json'))
        self.assertEqual(ed['title'], 'Episode 12')
        self.assertEqual(prerun.last_preset(self.root), 'Fireside')
        self.assertEqual(projects.load(self.root, slug)['job']['state'], 'queued')

    def test_cli_start_uses_last_preset_when_none_given(self):
        presets.save(self.root, 'A', {'options': {'lucky': True}})
        presets.save(self.root, 'B', {'options': {'captions': True}})
        prerun.set_last_preset(self.root, 'B')
        code, out, err = self.run_cli('start', 'Ep 12.mp4')
        self.assertEqual(code, 0, err)
        o = edit.load(self.root, 'ep-12')['options']
        self.assertEqual((o['captions'], o['lucky']), (True, False))
        self.assertIn('preset B', out)

    def test_cli_start_reuses_new_project_and_refuses_bad(self):
        from youtube import watch_in
        slug = watch_in.claim(self.drop, self.root, os.path.join(self.root, 'yt_drop_state.json'), 'Ep 12.mp4')
        self.assertEqual(self.run_cli('start', 'Ep 12.mp4')[0], 0)
        self.assertEqual(sorted(n for n in os.listdir(self.root) if os.path.isdir(os.path.join(self.root, n))
                                and n != 'queue'), [slug])
        code, _, err = self.run_cli('start', 'Ep 12.mp4')
        self.assertNotEqual(code, 0)       # already started: never a second project
        self.assertIn('already', err)
        self.assertNotEqual(self.run_cli('start', 'nope.mp4')[0], 0)
        self.assertNotEqual(self.run_cli('start', 'Ep 12.mp4', '--preset', 'missing')[0], 0)
        self.assertEqual(len(self.queue()), 1)

    def test_cli_start_refuses_file_still_copying(self):
        f = os.path.join(self.drop, 'fresh.mp4')
        with open(f, 'wb') as fh:
            fh.write(b'x')
        old = time.time() - 3600
        os.utime(f, (old, old))       # an old mtime (cp -p, rsync -t) but the size still grows

        def grow(s):
            with open(f, 'ab') as fh:
                fh.write(b'y')
            os.utime(f, (old, old))
        with mock.patch.object(ytcli, 'SLEEP', grow):
            code, out, err = self.run_cli('start', 'fresh.mp4')
        self.assertNotEqual(code, 0)
        self.assertIn('still copying', err)
        self.assertEqual(self.queue(), [])
        with mock.patch.object(ytcli, 'SLEEP', lambda s: None):    # settled: same size and mtime
            self.assertEqual(self.run_cli('start', 'fresh.mp4')[0], 0)

    def test_cli_start_refuses_folder_of_clips(self):
        d = os.path.join(self.drop, 'Ep 3')
        os.makedirs(d)
        for n in ('a.mp4', 'b.mp4'):
            with open(os.path.join(d, n), 'wb') as f:
                f.write(b'x')
            old = time.time() - 120
            os.utime(os.path.join(d, n), (old, old))
        code, _, err = self.run_cli('start', 'Ep 3')
        self.assertNotEqual(code, 0)
        self.assertIn('Folders of several clips come in a later update', err)
        self.assertEqual(self.queue(), [])

    def test_cli_start_trusts_the_watcher(self):
        from youtube import watch_in
        state = os.path.join(self.root, 'yt_drop_state.json')
        watch_in.scan(self.drop, self.root, state, 1000)
        watch_in.scan(self.drop, self.root, state, 1061)       # listed: stable by the watcher
        slept = []
        with mock.patch.object(ytcli, 'SLEEP', slept.append):
            self.assertEqual(self.run_cli('start', 'Ep 12.mp4')[0], 0)
        self.assertEqual(slept, [])

    def test_cli_start_trim_needs_words(self):
        presets.save(self.root, 'T', {'options': {'trim_ends': True}})
        code, _, err = self.run_cli('start', 'Ep 12.mp4', '--preset', 'T')
        self.assertNotEqual(code, 0)
        self.assertIn('Trim the ends needs start or end words', err)

    def test_cli_list_shows_waiting(self):
        a = edit.new_project(self.root, 'Paused one', 'a.mp4', {})
        b = edit.new_project(self.root, 'Done one', 'b.mp4', {})
        projects.job_update(self.root, a, state='waiting')
        projects.job_update(self.root, b, state='ready')
        code, out, _ = self.run_cli('list')
        self.assertEqual(code, 0)
        rows = [ln.split('\t') for ln in out.strip().splitlines()]
        self.assertIn([a, 'Paused one', 'waiting'], rows)
        self.assertIn([b, 'Done one', 'ready'], rows)
        self.assertLess(rows.index([a, 'Paused one', 'waiting']), rows.index([b, 'Done one', 'ready']))

    def test_cli_show_prints_word_indexes_and_options(self):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {'cut_silence': False})
        ed = edit.load(self.root, slug)
        ed['words'] = [{'w': w, 't0': i, 't1': i + 0.5} for i, w in enumerate(['Hello', 'there', 'friends'])]
        ed['lines'] = [{'n': 1, 'start': 0, 'end': 2.5, 'text': 'Hello there friends', 'w0': 0, 'w1': 2},
                       {'n': 2, 'start': 3, 'end': 6, 'text': '[no speech]', 'w0': None, 'w1': None}]
        edit.save(self.root, slug, ed, ed['rev'])
        code, out, _ = self.run_cli('show', slug)
        self.assertEqual(code, 0)
        self.assertIn('0:Hello 1:there 2:friends', out)
        self.assertIn('[no speech]', out)
        self.assertIn('"cut_silence": false', out)

    def test_show_prints_editor_link_and_open_notes(self):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        ed = edit.load(self.root, slug)
        ed['words'] = [{'w': 'a', 't0': 0, 't1': 1}, {'w': 'b', 't0': 65, 't1': 66}]
        ed['items'] = [{'id': 'i1', 'kind': 'cut', 'start_word': 0, 'end_word': 0, 'by': 'ed', 'params': {}},
                       {'id': 'i2', 'kind': 'mute', 'start_word': 1, 'end_word': 1, 'by': 'ed', 'params': {}}]
        ed['notes'] = [
            {'id': 'n1', 't': 65.4, 'target': 'i2', 'status': 'open',
             'thread': [{'at': 'x', 'text': 'first'}, {'at': 'y', 'text': 'louder here'}]},
            {'id': 'n2', 't': 3, 'target': None, 'status': 'open', 'thread': [{'at': 'x', 'text': 'trim intro'}]},
            {'id': 'n3', 't': 9, 'target': 'i1', 'status': 'done', 'thread': [{'at': 'x', 'text': 'finished one'}]},
            {'id': 'n4', 't': 7, 'target': 'i99', 'status': 'open', 'thread': [{'at': 'x', 'text': 'gone item'}]}]
        edit.save(self.root, slug, ed, ed['rev'])
        with mock.patch.dict(os.environ, {'YT_EDITOR_BASE': ''}):
            os.environ.pop('YT_EDITOR_BASE')
            code, out, _ = self.run_cli('show', slug)
        self.assertEqual(code, 0)
        self.assertIn('editor: %s/edit?slug=%s\n' % (ytcli.EDITOR_BASE, slug), out)
        self.assertIn('note n1 at 1:05 on item 2: louder here\n', out)
        self.assertIn('note n2 at 0:03: trim intro\n', out)
        self.assertIn('note n4 at 0:07: gone item\n', out)
        self.assertIn('[done] note n3 at 0:09 on item 1: finished one\n', out)
        with mock.patch.dict(os.environ, {'YT_EDITOR_BASE': 'http://x:1/'}):
            self.assertIn('editor: http://x:1/edit?slug=%s\n' % slug, self.run_cli('show', slug)[1])

    def test_show_marks_notes_new_needs_you_done(self):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        ed = edit.load(self.root, slug)
        th = [{'at': 'x', 'text': 'louder'}]
        ed['notes'] = [
            {'id': 'n1', 't': 1, 'status': 'open', 'thread': th},
            {'id': 'n2', 't': 2, 'status': 'open', 'thread': th, 'seen': 1, 'reply': 'Which one?'},
            {'id': 'n3', 't': 3, 'status': 'done', 'thread': th, 'seen': 1, 'reply': 'Done.'},
            {'id': 'n4', 't': 4, 'status': 'open', 'thread': th + [{'at': 'y', 'text': 'the left one'}],
             'seen': 1, 'reply': 'Which one?'}]
        edit.save(self.root, slug, ed, ed['rev'])
        out = self.run_cli('show', slug)[1]
        self.assertIn('[new] note n1 at 0:01: louder\n', out)
        self.assertIn('[needs you] note n2 at 0:02: louder\n  Claude: Which one?\n', out)
        self.assertIn('[done] note n3 at 0:03: louder\n', out)
        self.assertIn('[new] note n4 at 0:04: the left one\n', out)

    def test_process_queues_the_notes_pass_or_refuses(self):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        projects.job_update(self.root, slug, state='ready')
        code, _, err = self.run_cli('process', slug)
        self.assertEqual((code, 'no new notes to process' in err), (1, True))
        ed = edit.load(self.root, slug)
        ed['notes'] = [{'id': 'n1', 't': 1, 'status': 'open', 'thread': [{'at': 'x', 'text': 'cut it'}]}]
        edit.save(self.root, slug, ed, ed['rev'])
        code, out, _ = self.run_cli('process', slug)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith('queued ') and out.strip().endswith('-yt_notes.json'), out)
        self.assertEqual(self.run_cli('process', slug)[0], 1)           # a job is queued: refused

    def test_cli_add_and_notes(self):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        ed = edit.load(self.root, slug)
        ed['words'] = [{'w': 'a', 't0': 0, 't1': 1}, {'w': 'b', 't0': 1, 't1': 2}]
        edit.save(self.root, slug, ed, ed['rev'])
        code, out, err = self.run_cli('add', slug, 'broll', '0', '1', '{"file": "broll/city/a.mp4"}')
        self.assertEqual(code, 0, err)
        it = edit.load(self.root, slug)['items'][-1]
        self.assertEqual((it['kind'], it['start_word'], it['end_word'], it['by'], it['source'], it['params']),
                         ('broll', 0, 1, 'ed', 'ed', {'file': 'broll/city/a.mp4'}))
        for bad in (('add', slug, 'broll', '0', '5'), ('add', slug, 'nope', '0', '1'),
                    ('add', slug, 'cut', '1', '0'), ('add', slug, 'cut', '0', '1', '[1]')):
            self.assertNotEqual(self.run_cli(*bad)[0], 0, bad)
        self.assertEqual(len(edit.load(self.root, slug)['items']), 1)
        self.assertEqual(self.run_cli('notes', slug, 'paragraph 4: city B-roll')[0], 0)
        self.assertEqual(self.run_cli('notes', slug, 'louder music')[0], 0)
        self.assertEqual(edit.load(self.root, slug)['chat_notes'], 'paragraph 4: city B-roll\nlouder music')

    def test_cli_continue_and_render(self):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        self.assertNotEqual(self.run_cli('continue', slug)[0], 0)
        projects.job_update(self.root, slug, state='waiting')
        self.assertEqual(self.run_cli('continue', slug)[0], 0)
        self.assertTrue(self.queue()[-1].endswith('-yt_continue.json'))
        self.assertNotEqual(self.run_cli('render', slug)[0], 0)      # not ready yet
        os.unlink(os.path.join(self.root, 'queue', self.queue()[-1]))
        projects.job_update(self.root, slug, state='ready')
        self.assertEqual(self.run_cli('render', slug)[0], 0)
        self.assertTrue(self.queue()[-1].endswith('-yt_render.json'))
        with open(os.path.join(self.root, 'queue', self.queue()[-1])) as f:
            body = json.load(f)
        self.assertEqual(body['kind'], 'yt_render')


class CLIAnswers(unittest.TestCase):
    """Final review I1: answering, dropping, re-previewing and retrying from the chat."""
    setUp, tearDown, run_cli, queue = CLI.setUp, CLI.tearDown, CLI.run_cli, CLI.queue

    def _proj(self, state='ready'):
        slug = edit.new_project(self.root, 'T', 'a.mp4', {})
        os.makedirs(os.path.join(self.lib, 'broll'), exist_ok=True)
        open(os.path.join(self.lib, 'broll', 'sun.mp4'), 'wb').close()
        ed = edit.load(self.root, slug)
        ed['words'] = [{'w': w, 't0': i, 't1': i + 0.5} for i, w in enumerate('a b c d e f'.split())]
        edit.add_item(ed, 'broll', 2, 2, status='ask', question='No clip for sunrise', by='claude',
                      source='claude', params={'query': 'sunrise'})
        edit.add_item(ed, 'text', 0, 1, params={'text': 'Hi'})
        edit.add_item(ed, 'music', 3, 3, status='ask', question='couldn\'t find where you said this: [music stop]',
                      by='script', source='code', params={'stop': True},
                      pick={'type': 'frame', 't0': 0, 't1': 5, 'gallery': 'g1'})
        edit.save(self.root, slug, ed, ed['rev'])
        projects.job_update(self.root, slug, state=state)
        return slug

    def test_render_refused_while_asks_remain(self):
        slug = self._proj()
        code, _, err = self.run_cli('render', slug)
        self.assertNotEqual(code, 0)
        self.assertIn('item 1 (broll): No clip for sunrise', err)
        self.assertIn('item 3 (music)', err)
        self.assertEqual(self.queue(), [])
        self.assertEqual(projects.load(self.root, slug)['job']['state'], 'ready')   # never "needs you"

    def test_render_refused_for_what_the_plan_would_ask(self):
        slug = self._proj()
        self.assertEqual(self.run_cli('drop', slug, '3')[0], 0)
        self.assertEqual(self.run_cli('drop', slug, '1')[0], 0)
        ed = edit.load(self.root, slug)          # the text on words 0-1 is all cut away
        edit.add_item(ed, 'cut', 0, 2, params={'t0': 0.0, 't1': 2.5})
        edit.save(self.root, slug, ed, ed['rev'])
        code, _, err = self.run_cli('render', slug)
        self.assertNotEqual(code, 0)
        self.assertIn('item 1 (text): All of this is cut out', err)
        self.assertEqual(self.queue(), [])

    def test_set_answers_an_ask_with_a_file(self):
        slug = self._proj()
        code, out, err = self.run_cli('set', slug, '1', '--file', 'broll/sun.mp4')
        self.assertEqual(code, 0, err)
        it = edit.load(self.root, slug)['items'][0]
        self.assertEqual((it['status'], it['question'], it['by'], it['params']['file']),
                         ('ok', '', 'ed', 'broll/sun.mp4'))
        self.assertNotEqual(self.run_cli('set', slug, '1', '--file', 'broll/missing.mp4')[0], 0)
        self.assertNotEqual(self.run_cli('set', slug, '9', '{"vol": -10}')[0], 0)    # no item 9
        self.assertNotEqual(self.run_cli('set', slug, '0', '{"vol": -10}')[0], 0)    # 1-based
        self.assertNotEqual(self.run_cli('set', slug, '1')[0], 0)                   # nothing to set

    def test_set_words_and_params(self):
        slug = self._proj()
        code, _, err = self.run_cli('set', slug, '3', '--start-word', '4', '--end-word', '4')
        self.assertEqual(code, 0, err)
        it = edit.load(self.root, slug)['items'][2]
        self.assertEqual((it['start_word'], it['end_word'], it['status'], it['by']), (4, 4, 'ok', 'ed'))
        self.assertTrue(it['pick']['applied'])          # the open gallery is never applied over Ed's answer
        code, _, err = self.run_cli('set', slug, '2', '{"text": "Hello", "t0": 1.0}')
        self.assertEqual(code, 0, err)
        it = edit.load(self.root, slug)['items'][1]
        self.assertEqual((it['params']['text'], it['params']['t0'], it['by']), ('Hello', 1.0, 'ed'))
        self.assertNotEqual(self.run_cli('set', slug, '2', '--start-word', '3', '--end-word', '9')[0], 0)
        self.assertNotEqual(self.run_cli('set', slug, '2', '[1]')[0], 0)

    def test_set_with_words_drops_picked_times(self):
        slug = self._proj()
        ed = edit.load(self.root, slug)
        ed['items'][1]['params'].update(t0=2.0, t1=3.0)
        edit.save(self.root, slug, ed, ed['rev'])
        self.assertEqual(self.run_cli('set', slug, '2', '--start-word', '0', '--end-word', '0')[0], 0)
        p = edit.load(self.root, slug)['items'][1]['params']
        self.assertNotIn('t0', p)
        self.assertNotIn('t1', p)

    def test_drop_records_eds_delete(self):
        slug = self._proj()
        code, out, err = self.run_cli('drop', slug, '1')
        self.assertEqual(code, 0, err)
        ed = edit.load(self.root, slug)
        self.assertEqual([it['kind'] for it in ed['items']], ['text', 'music'])
        self.assertEqual(ed['deleted'][-1], {'kind': 'broll', 'start_word': 2, 'end_word': 2,
                                             'params': {'query': 'sunrise'}})
        self.assertNotEqual(self.run_cli('drop', slug, '5')[0], 0)

    def test_preview_queues_apply_without_render(self):
        slug = self._proj()
        code, out, err = self.run_cli('preview', slug)
        self.assertEqual(code, 0, err)
        name = self.queue()[-1]
        self.assertTrue(name.endswith('-%s-yt_apply.json' % slug))
        with open(os.path.join(self.root, 'queue', name)) as f:
            self.assertEqual(json.load(f)['galleries'], [])
        self.assertEqual(projects.load(self.root, slug)['job']['state'], 'queued')
        self.assertNotEqual(self.run_cli('preview', slug)[0], 0)          # busy
        other = self._proj(state='waiting')
        self.assertNotEqual(self.run_cli('preview', other)[0], 0)          # the chat pass has not run yet

    def test_preview_after_a_failed_render(self):
        slug = self._proj(state='needs you')
        fd = os.path.join(self.root, 'queue', 'failed')
        os.makedirs(fd)
        with open(os.path.join(fd, '20261218T000000-%s-yt_render.json' % slug), 'w') as f:
            json.dump({'kind': 'yt_render', 'slug': slug}, f)
        projects.job_update(self.root, slug, request='20261218T000000-%s-yt_render.json' % slug)
        self.assertEqual(self.run_cli('preview', slug)[0], 0)
        slug2 = self._proj(state='needs you')
        with open(os.path.join(fd, '20261218T000001-%s-yt_continue.json' % slug2), 'w') as f:
            json.dump({'kind': 'yt_continue', 'slug': slug2}, f)
        projects.job_update(self.root, slug2, request='20261218T000001-%s-yt_continue.json' % slug2)
        code, _, err = self.run_cli('preview', slug2)
        self.assertNotEqual(code, 0)                  # its chat pass stopped part way: retry that instead
        self.assertIn('retry', err)

    def test_retry_requeues_the_failed_request(self):
        slug = self._proj(state='needs you')
        fd = os.path.join(self.root, 'queue', 'failed')
        os.makedirs(fd)
        name = '20261218T000000-%s-yt_continue.json' % slug
        with open(os.path.join(fd, name), 'w') as f:
            json.dump({'kind': 'yt_continue', 'slug': slug}, f)
        projects.job_update(self.root, slug, request=name)
        code, out, err = self.run_cli('retry', slug)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.queue(), [name])
        self.assertEqual(projects.load(self.root, slug)['job']['state'], 'queued')
        code, _, err = self.run_cli('retry', slug)
        self.assertNotEqual(code, 0)
        self.assertIn('refused', err)


if __name__ == '__main__':
    unittest.main()
