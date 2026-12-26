import unittest
import helpers
from youtube import plan

SRC = {'path': '/videos/in/youtube/talk.mp4', 'duration': 20.0, 'width': 1280, 'height': 720, 'fps': 30.0}


def words(n=20):
    """word i spans i .. i+0.8 s"""
    return [{'w': 'w%d' % i, 't0': float(i), 't1': i + 0.8, 'p': 0.9} for i in range(n)]


def item(kind, a, b, status='ok', **params):
    return {'kind': kind, 'start_word': a, 'end_word': b, 'params': params, 'status': status,
            'question': '' if status == 'ok' else 'Which file?', 'by': 'claude', 'source': 'claude'}


def ed_with(items, options=None, lines=None, look=None):
    return {'title': 'Talk', 'source': 'talk.mp4', 'options': options or {'look': True}, 'words': words(),
            'lines': lines or [], 'items': items, 'deleted': [], 'look': look}


class PlanTests(unittest.TestCase):
    def test_cuts_map_times(self):
        p = plan.build(ed_with([item('cut', 5, 9), item('text', 12, 13, text='hi')]), False, SRC)
        self.assertEqual(p['spans'], [[0.0, 5.0], [9.8, 20.0]])
        self.assertAlmostEqual(p['duration'], 15.2)
        t = p['texts'][0]
        self.assertAlmostEqual(t['t0'], 7.2)
        self.assertAlmostEqual(t['t1'], 9.0)
        self.assertAlmostEqual(plan.to_out(p['spans'], 7.0), 5.0)    # inside the cut -> the join
        self.assertAlmostEqual(plan.to_out(p['spans'], 10.0), 5.2)

    def test_trim_params_override_word_times(self):
        p = plan.build(ed_with([item('cut', 0, 2, t0=0.0, t1=1.5)]), False, SRC)
        self.assertEqual(p['spans'], [[1.5, 20.0]])

    def test_tail_cut_to_video_end(self):
        p = plan.build(ed_with([item('cut', 18, 19, t0=18.5, t1=None)]), False, SRC)
        self.assertEqual(p['spans'], [[0.0, 18.5]])
        # a tail cut whose start lies past the end of the video changes nothing (clamped)
        p = plan.build(ed_with([item('cut', 19, 19, t0=25.0, t1=None)]), False, SRC)
        self.assertEqual(p['spans'], [[0.0, 20.0]])

    def test_mute_windows(self):
        p = plan.build(ed_with([item('cut', 5, 9), item('mute', 12, 12)]), False, SRC)
        self.assertEqual(len(p['mutes']), 1)
        a, b = p['mutes'][0]
        self.assertAlmostEqual(a, 7.2)
        self.assertAlmostEqual(b, 8.0)

    def test_mute_across_cut_split(self):
        p = plan.build(ed_with([item('cut', 5, 9), item('mute', 4, 10)]), False, SRC)
        self.assertEqual([[round(a, 3), round(b, 3)] for a, b in p['mutes']], [[4.0, 6.0]])   # one window, cut removed

    def test_render_refuses_ask_items(self):
        e = ed_with([item('broll', 3, 4, status='ask')])
        with self.assertRaises(plan.AskItems) as cm:
            plan.build(e, False, SRC)
        self.assertIn('Which file?', str(cm.exception))
        p = plan.build(e, True, SRC)    # preview renders anyway
        self.assertEqual(p['asks'], [{'n': 1, 'kind': 'broll', 'question': 'Which file?'}])
        self.assertEqual(p['overlays'], [])
        self.assertTrue(any(l['text'].startswith('1 ') for l in p['labels']))

    def test_preview_size(self):
        p = plan.build(ed_with([]), True, dict(SRC, width=1920, height=1080))
        self.assertEqual((p['W'], p['H']), (640, 360))
        p = plan.build(ed_with([]), False, dict(SRC, width=1920, height=1080))
        self.assertEqual((p['W'], p['H']), (1920, 1080))
        self.assertEqual(p['labels'], [])

    def test_relative_media_paths_inside_library_only(self):
        p = plan.build(ed_with([item('broll', 3, 4, file='broll/city.mp4')]), True, SRC)
        self.assertEqual(p['overlays'][0]['file'], '/videos/library/broll/city.mp4')
        with self.assertRaises(plan.AskItems):
            plan.build(ed_with([item('broll', 3, 4, file='../in/youtube/other.mp4')]), False, SRC)
        for bad in ('other/x.mp4', 'x.mp4', '/other/broll/a.mp4', '/videoslib/broll/a.mp4'):
            with self.assertRaises(plan.AskItems, msg=bad):
                plan.build(ed_with([item('broll', 3, 4, file=bad)]), False, SRC)
        p = plan.build(ed_with([item('picture', 3, 4, file='stickers/s.png')]), False, SRC)
        self.assertEqual(p['overlays'][0]['file'], '/videos/library/stickers/s.png')

    def test_item_path_allows_videos_in(self):
        self.assertEqual(plan.item_path('/videos/in/youtube/pic.png'), '/videos/in/youtube/pic.png')
        self.assertEqual(plan.item_path('/videos/music/a/../b.mp3'), '/videos/music/b.mp3')
        self.assertEqual(plan.item_path('/videos/library/other/x.png'), '/videos/library/other/x.png')
        self.assertEqual(plan.item_path('broll/c.mp4'), '/videos/library/broll/c.mp4')    # as media_path
        self.assertEqual(plan.item_path('/videos/music/a\u2236b #1 %20 \'q\' \U0001f600.mp3'),
                         '/videos/music/a\u2236b #1 %20 \'q\' \U0001f600.mp3')

    def test_item_path_refuses_editor_work_and_dotdot(self):
        for bad in ('/videos/library/editor/work/x.png', '/videos/library/editor', '/videos/library/editor/../editor/x.png',
                    '/videos/library/x/../editor/work/y.png', '/videos/../etc/passwd', '/videos', '/videos/', '/etc/passwd',
                    '/videosx/a.png', '../in/youtube/other.mp4', 'in/x.png', '', None, 5):
            self.assertIsNone(plan.item_path(bad), bad)

    def test_build_uses_a_picture_from_videos_in(self):
        p = plan.build(ed_with([item('picture', 3, 4, file='/videos/in/pics/a #1.png'),
                                item('music', 3, 8, file='/videos/music/x.mp3'),
                                item('intro', 0, 0, file='/videos/in/pics/intro.mp4')]), False, SRC)
        self.assertEqual(p['overlays'][0]['file'], '/videos/in/pics/a #1.png')
        self.assertEqual(p['audio'][0]['file'], '/videos/music/x.mp3')
        self.assertEqual(p['intro']['file'], '/videos/in/pics/intro.mp4')
        with self.assertRaises(plan.AskItems) as cm:
            plan.build(ed_with([item('picture', 3, 4, file='/videos/library/editor/work/a.png')]), False, SRC)
        self.assertEqual(cm.exception.asks[0]['question'],
                         'File not in the videos folder: /videos/library/editor/work/a.png')

    def test_item_path_refuses_hidden_and_non_media_names(self):
        for bad in ('/videos/in/.secret.png', '/videos/in/a.png.part', '/videos/in/a.tmp', '/videos/in/a.png.license.json',
                    '/videos/in/notes.txt', '/videos/in/noext', '/videos/in/.hid/a.png', '/videos/in/x.PART/a.png',
                    'photos/.a.png', 'photos/a.txt'):
            self.assertIsNone(plan.item_path(bad), bad)
        self.assertEqual(plan.item_path('/videos/in/A.PNG'), '/videos/in/A.PNG')
        self.assertEqual(plan.item_path('/videos/music/a.opus'), '/videos/music/a.opus')

    def test_green_background_still_library_only(self):
        g = plan.green_plan({'on': True, 'background': '/videos/in/pics/bg.png'})
        self.assertIsNone(g['background'])
        g = plan.green_plan({'on': True, 'background': 'broll/backgrounds/bg.png'})
        self.assertEqual(g['background'], '/videos/library/broll/backgrounds/bg.png')

    def test_claude_lib_file_unchanged(self):
        self.assertIsNone(plan.media_path('/videos/in/youtube/pic.png'))
        self.assertIsNone(plan.media_path('/videos/library/other/x.png'))
        self.assertEqual(plan.media_path('photos/p.png'), '/videos/library/photos/p.png')

    def test_all_cut_raises(self):
        with self.assertRaises(plan.NothingLeft):
            plan.build(ed_with([item('cut', 0, 19, t0=0.0, t1=None)]), True, SRC)

    def test_speech_spans_merge_short_gaps(self):
        e = ed_with([item('cut', 5, 9)])
        e['words'][15]['t0'], e['words'][15]['t1'] = 14.9, 15.0   # 1.1 s gap after it, before word 16 (16.0)
        e['words'] = e['words'][:16] + e['words'][17:]           # and word 16 gone: gap 15.0 -> 17.0
        p = plan.build(e, False, SRC)
        self.assertEqual(p['speech'], [[0.0, 10.2], [12.2, 15.0]])

    def test_label_rows_do_not_overlap(self):
        p = plan.build(ed_with([item('text', 2, 4, text='a'), item('text', 3, 4, text='b'),
                                item('mute', 3, 3), item('text', 10, 11, text='c')]), True, SRC)
        self.assertEqual([(l['text'], l['row']) for l in p['labels']],
                         [('1 text', 0), ('2 text', 1), ('3 mute', 2), ('4 text', 0)])

    def test_look_and_captions(self):
        lines = [{'n': 1, 'start': 0.0, 'end': 1.8, 'text': 'w0 w1', 'w0': 0, 'w1': 1},
                 {'n': 2, 'start': 2.0, 'end': 4.0, 'text': '[no speech]', 'w0': None, 'w1': None}]
        m = {'YAVG': 60, 'YMIN': 10, 'YMAX': 200, 'UAVG': 128, 'VAVG': 128}
        p = plan.build(ed_with([], {'look': True, 'captions': True}, lines, m), False, SRC)
        self.assertTrue(p['look'].startswith('eq='))
        self.assertEqual([c['text'] for c in p['captions']], ['w0 w1'])
        p = plan.build(ed_with([], {'look': False, 'captions': False}, lines, m), False, SRC)
        self.assertEqual((p['look'], p['captions']), ('', []))

    def test_overlays_keep_item_order_and_layer(self):
        p = plan.build(ed_with([item('picture', 6, 7, file='photos/b.png'),
                                item('broll', 2, 3, file='broll/a.mp4', layer='behind')],
                               {'green': {'on': True, 'background': None}}), True, SRC)
        self.assertEqual([o['n'] for o in p['overlays']], [2, 1])   # by start time
        self.assertEqual(p['overlays'][0]['layer'], 'behind')       # (green off: all front, test_green)



class FullyCutItemTest(unittest.TestCase):
    """Final review I3: an item whose whole time is cut is never dropped silently: the plan asks."""
    def test_fully_cut_overlay_asks(self):
        from youtube import plan
        words = [{'w': 'w%d' % k, 't0': k * 1.0, 't1': k * 1.0 + 0.5} for k in range(10)]
        ed = {'words': words, 'src': {'duration': 10.0}, 'options': {}, 'items': [
            {'kind': 'cut', 'start_word': 2, 'end_word': 4, 'params': {'t0': 2.0, 't1': 5.0}, 'status': 'ok'},
            {'kind': 'picture', 'start_word': 3, 'end_word': 3, 'params': {'file': 'photos/a.png', 't0': 3.0,
                                                                           't1': 4.0}, 'status': 'ok', 'by': 'ed'},
            {'kind': 'text', 'start_word': 3, 'end_word': 3, 'params': {'text': 'hi', 't0': 3.0, 't1': 4.0},
             'status': 'ok', 'by': 'ed'}]}
        p = plan.build(ed, True)
        self.assertEqual([(a['n'], a['kind']) for a in p['asks']], [(2, 'picture'), (3, 'text')])
        self.assertIn('cut', p['asks'][0]['question'])
        with self.assertRaises(plan.AskItems):
            plan.build(ed, False)


if __name__ == '__main__':
    unittest.main()
