"""Tools against a scratch projects root, through the same functions ytcli uses."""
import json
import os
import unittest

import helpers
from youtube import edit
import projects


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        self.t = self.s.tools

    def test_list_empty_and_rows(self):
        self.assertIn('no YouTube projects', self.t.yt_list())
        slug = self.s.project()
        out = self.t.yt_list()
        self.assertIn(slug, out)
        self.assertIn('ready', out)

    def test_show(self):
        slug = self.s.project()
        out = self.t.yt_show(slug)
        self.assertIn('0:a', out)
        self.assertIn('state: ready', out)

    def test_add_set_drop_use_ytcli(self):
        slug = self.s.project()
        out = self.t.yt_add(slug, 'text', 0, 1, params={'text': 'Hi'})
        self.assertIn('added', out)
        out = self.t.yt_add(slug, 'mute', 2, 3, params='{"x": 1}')                # params as a JSON string too
        self.assertIn('added', out)
        items = edit.load(self.s.root, slug)['items']
        self.assertEqual([i['kind'] for i in items], ['text', 'mute'])
        self.assertEqual(items[0]['by'], 'ed')
        out = self.t.yt_set(slug, 1, params={'text': 'Hello'}, start_word=1, end_word=2)
        self.assertIn('item 1 (text) set', out)
        it = edit.load(self.s.root, slug)['items'][0]
        self.assertEqual((it['start_word'], it['end_word'], it['params']['text']), (1, 2, 'Hello'))
        self.assertIn('dropped item 2', self.t.yt_drop(slug, 2))
        self.assertEqual(len(edit.load(self.s.root, slug)['items']), 1)
        self.assertEqual(len(edit.load(self.s.root, slug)['deleted']), 1)

    def test_set_file_from_library(self):
        slug = self.s.project()
        open(os.path.join(self.s.lib, 'broll', 'sun.mp4'), 'wb').close()
        self.t.yt_add(slug, 'broll', 0, 1)
        out = self.t.yt_set(slug, 1, file='/videos/library/broll/sun.mp4')
        self.assertIn('set', out)
        self.assertEqual(edit.load(self.s.root, slug)['items'][0]['params']['file'], 'broll/sun.mp4')

    def test_cover(self):
        slug = self.s.project()
        os.makedirs(os.path.join(self.s.lib, 'photos'), exist_ok=True)
        open(os.path.join(self.s.lib, 'photos', 'a.png'), 'wb').close()
        self.assertIn('cover image: none', self.t.yt_cover(slug))
        self.assertIn('/videos/library/photos/a.png', self.t.yt_cover(slug, file='library/photos/a.png'))
        self.assertEqual(edit.load(self.s.root, slug)['cover'], {'file': '/videos/library/photos/a.png'})
        self.assertIn('cover image: /videos/library/photos/a.png', self.t.yt_show(slug))
        self.assertIn('frame at 0:00', self.t.yt_cover(slug, time='0:00'))
        self.assertTrue(self.t.yt_cover(slug, file='library/photos/no.png').startswith('error'))
        self.assertTrue(self.t.yt_cover(slug, time='9:99:99').startswith('error'))
        self.assertTrue(self.t.yt_cover(slug, file='library/photos/a.png', time='1').startswith('error'))
        self.assertIn('cover image: none', self.t.yt_cover(slug, remove=True))
        self.assertNotIn('cover', edit.load(self.s.root, slug))

    def test_notes(self):
        slug = self.s.project()
        self.assertEqual(self.t.yt_notes(slug, 'first').strip(), 'noted')
        self.t.yt_notes(slug, '-dash start')
        self.assertEqual(edit.load(self.s.root, slug)['chat_notes'], 'first\n-dash start')

    def test_process_notes_queues_or_refuses_in_text(self):
        from videotools import tools as vt
        self.assertIn('yt_process_notes', vt.TOOL_NAMES)
        slug = self.s.project()
        out = self.t.yt_process_notes(slug)
        self.assertTrue(out.startswith('refused') and 'no new notes to process' in out, out)
        self.assertTrue(self.t.yt_process_notes('nope').startswith('error'))
        ed = edit.load(self.s.root, slug)
        ed['notes'] = [{'id': 'n1', 't': 1, 'status': 'open', 'thread': [{'at': 'x', 'text': 'cut it'}]}]
        edit.save(self.s.root, slug, ed, ed['rev'])
        self.assertTrue(self.t.yt_process_notes(slug).startswith('queued '))
        self.assertEqual(self.s.kinds(), ['yt_notes'])
        self.assertIn('refused', self.t.yt_process_notes(slug))

    def test_errors_are_text_not_tracebacks(self):
        slug = self.s.project()
        cases = [self.t.yt_show('nope'), self.t.yt_show('../x'), self.t.yt_show(''),
                 self.t.yt_add(slug, 'bogus', 0, 1), self.t.yt_add(slug, 'text', 0, 99),
                 self.t.yt_add(slug, 'text', 0, 1, params='{bad'), self.t.yt_add(slug, 'text', 0, 1, params='[1]'),
                 self.t.yt_set(slug, 9, params={'a': 1}), self.t.yt_set(slug, 1), self.t.yt_drop(slug, 5),
                 self.t.yt_continue('nope'), self.t.yt_preview('nope'), self.t.yt_retry(slug),
                 self.t.yt_start('missing.mp4'), self.t.yt_start('../x.mp4'), self.t.yt_start('/etc/passwd')]
        for c in cases:
            self.assertTrue(c.startswith(('error', 'refused')), c)
            self.assertNotIn('Traceback', c)

    def test_unexpected_exception_is_contained(self):
        from unittest import mock
        from videotools import tools
        with mock.patch.object(tools.ytcli, 'cmd_list', side_effect=RuntimeError('boom /secret/path')):
            out = self.t.yt_list()
        self.assertTrue(out.startswith('error'))
        self.assertNotIn('Traceback', out)

    def test_continue_preview_retry_render(self):
        slug = self.s.project(state='waiting')
        self.assertIn('queued', self.t.yt_continue(slug))
        self.assertEqual(self.s.kinds(), ['yt_continue'])
        slug2 = self.s.project(state='ready')
        self.assertIn('queued', self.t.yt_render(slug2))
        self.assertEqual(sorted(self.s.kinds()), ['yt_continue', 'yt_render'])
        slug3 = self.s.project(state='ready')
        self.assertIn('queued', self.t.yt_preview(slug3))

    def test_render_refused_with_open_asks_passes_ytcli_text(self):
        slug = self.s.project(state='ready', asks=True)
        out = self.t.yt_render(slug)
        self.assertTrue(out.startswith('refused'), out)
        self.assertIn('item 1 (broll): No clip for sunrise', out)
        self.assertEqual(self.s.queue(), [])
        self.assertEqual(projects.load(self.s.root, slug)['job']['state'], 'ready')

    def test_start_from_drop(self):
        import time
        from unittest import mock
        from videotools import tools
        rec = os.path.join(self.s.drop, 'Ep 1.mp4')
        open(rec, 'wb').write(b'x')
        old = time.time() - 120
        os.utime(rec, (old, old))
        with mock.patch.object(tools.ytcli, 'SLEEP', lambda s: None):
            out = self.t.yt_start('Ep 1.mp4', title='Episode 1', script='Hello [text "Alex"] there')
        self.assertIn('started Episode 1', out, out)
        ed = edit.load(self.s.root, 'ep-1')
        self.assertEqual(ed['script'], 'Hello [text "Alex"] there')
        self.assertEqual(self.s.kinds(), ['yt_start'])

    def test_job_status(self):
        out = json.loads(self.t.job_status())
        self.assertIn('queued', out)
        self.assertIn('runner', out)
        self.assertIn('memory', out)
        slug = self.s.project(state='waiting')
        self.t.yt_continue(slug)
        out = json.loads(self.t.job_status())
        self.assertEqual(len(out['queued']), 1)
        self.assertEqual(out['runner'], 'busy')

    def test_config_from_env(self):
        from videotools import tools
        env = {'VT_ROOT': '/a/projects', 'VT_DROP': '/a/in/youtube', 'VT_LIBRARY': '/a/library'}
        c = tools.Config.from_env(env)
        self.assertEqual((c.root, c.drop, c.library), ('/a/projects', '/a/in/youtube', '/a/library'))
        d = tools.Config.from_env({})
        self.assertEqual(d.root, tools.ytcli.default_root())


if __name__ == '__main__':
    unittest.main()
