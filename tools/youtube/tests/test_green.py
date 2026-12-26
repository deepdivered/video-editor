import re, unittest
import helpers
from youtube import green, plan, yt_render
from test_plan import SRC, ed_with, item
from test_render_args import WD, args_for, graph, input_index

GREEN = (0, 177, 64)          # 0x00b140
SKIN = (205, 150, 120)
SHIRT = (30, 40, 160)


def frame(w, h, bg, person=None, body_rows=0):
    """rgb24 bytes: bg everywhere, a person block in the middle that also fills the bottom `body_rows` rows
    across the middle third (Ed's shoulders touch the bottom edge)."""
    px = []
    for y in range(h):
        for x in range(w):
            mid = w // 3 <= x < 2 * w // 3
            inner = mid and h // 4 <= y
            px.append(person if person and (inner or (mid and y >= h - body_rows)) else bg)
    return bytes(c for p in px for c in p)


def green_opts(bg='broll/backgrounds/beach.mp4', **kw):
    o = {'look': False, 'green': {'on': True, 'background': bg}}
    o.update(kw)
    return o


def order(g, *needles):
    return [g.index(n) for n in needles]


class GreenTests(unittest.TestCase):
    def test_key_colour_from_border(self):
        w, h = green.SAMPLE_W, green.SAMPLE_H
        frames = [frame(w, h, GREEN, SKIN, body_rows=h // 2), frame(w, h, GREEN, SHIRT, body_rows=h)]
        self.assertEqual(green.key_colour(frames, w, h), '0x00b140')
        f = green.key_filter(frames)
        # chromakey before despill: despill first moves the green off the key colour and nothing is keyed
        # (smoke: the screen came out opaque dark blue); despill after the key keeps the alpha
        self.assertEqual(f, 'chromakey=0x00b140:0.15:0.10,despill=type=green:mix=0.60:expand=0.1,format=yuva420p')
        self.assertEqual(green.key_filter(frames[0]), f)           # one sample frame works too
        self.assertEqual(green.key_filter('0x00b140'), f)          # an already measured colour
        blue = green.key_filter([frame(w, h, (20, 60, 200), SKIN)])
        self.assertIn(',despill=type=blue:', blue)
        self.assertIn('chromakey=0x143cc8:', blue)
        # no screen at the edge (grey, beige wall) or no frames: None, and the filter uses the standard green
        self.assertIsNone(green.key_colour([frame(w, h, (90, 90, 90))], w, h))
        self.assertIsNone(green.key_colour([frame(w, h, (200, 190, 170), SKIN)], w, h))
        self.assertIsNone(green.key_colour([], w, h))
        self.assertIn('chromakey=%s:' % green.DEFAULT_KEY, green.key_filter([frame(w, h, (200, 190, 170))]))

    def test_key_colour_dark_majority_border_still_green(self):
        w, h = green.SAMPLE_W, green.SAMPLE_H
        f = bytearray(frame(w, h, GREEN, SKIN))
        k = 0
        for y in range(h):
            for x in range(w):
                if x < 6 or x >= w - 6 or y < 4 or y >= h - 4:
                    if k % 5 < 3:                                  # 60% of the border is near-black
                        f[(y * w + x) * 3:(y * w + x) * 3 + 3] = bytes((8, 14, 10))
                    k += 1
        self.assertEqual(green.key_colour([bytes(f)], w, h), '0x00b140')
        # dark-ish greens (g largest but < 60, or not 40 above the others) never count
        self.assertIsNone(green.key_colour([frame(w, h, (30, 55, 30))], w, h))
        self.assertIsNone(green.key_colour([frame(w, h, (120, 150, 110))], w, h))
        # a mixed border: the majority family wins (green), a blue shirt does not pull it
        mixed = frame(w, h, GREEN, SHIRT, body_rows=h)
        self.assertEqual(green.key_colour([mixed], w, h), '0x00b140')

    def test_key_colour_needs_a_fifth_of_the_border(self):
        w, h = green.SAMPLE_W, green.SAMPLE_H
        f = bytearray(frame(w, h, (200, 190, 170)))
        n = 0
        for x in range(w):                    # only the top row is green: under 20% of the border
            f[x * 3:x * 3 + 3] = bytes(GREEN); n += 1
        self.assertLess(n, 0.2 * len(green.border_pixels(bytes(f), w, h)))
        self.assertIsNone(green.key_colour([bytes(f)], w, h))

    def test_prepare_green_key_and_note(self):
        p = plan.build(ed_with([], green_opts()), True, SRC)
        msgs = []
        yt_render.prepare_green(p, lambda path, dur, look: None, msgs.append)
        self.assertEqual(p['green']['key'], green.DEFAULT_KEY)
        self.assertEqual(p['green']['key_note'], green.NO_SCREEN)
        self.assertEqual(green.NO_SCREEN,
                         'Green screen: no green/blue screen found at the frame edge — used standard green')
        self.assertIn(green.DEFAULT_KEY, msgs[0])                   # key colour shows in the job log
        out = '/videos/out/drafts/x.mp4'
        self.assertEqual(yt_render.report_lines(p, out), [green.NO_SCREEN, out])
        ok = {'vcodec': 'h264', 'acodec': 'aac', 'duration': 20.0, 'max_volume': -3.0}
        self.assertEqual(yt_render.check_lines(ok, p), [green.NO_SCREEN])
        p = plan.build(ed_with([], green_opts(None)), True, SRC)
        yt_render.prepare_green(p, lambda path, dur, look: '0x10a050', msgs.append)
        self.assertEqual((p['green']['key'], p['green'].get('key_note')), ('0x10a050', None))
        self.assertIn('0x10a050', msgs[-1])
        self.assertEqual(yt_render.report_lines(p, out),
                         ['Green screen: no background picked — used plain dark grey', out])
        p = plan.build(ed_with([]), True, SRC)
        yt_render.prepare_green(p, lambda *a: self.fail('measured with green off'), msgs.append)

    def test_sample_frames_spread_and_looked(self):
        self.assertEqual(green.sample_times(100.0), [10.0, 30.0, 50.0, 70.0, 90.0])
        cmd = green.sample_cmd('/videos/in/youtube/t.mp4', 30.0, 'eq=brightness=0.1')
        vf = cmd[cmd.index('-vf') + 1]
        self.assertTrue(vf.startswith('eq=brightness=0.1,scale=%d:%d' % (green.SAMPLE_W, green.SAMPLE_H)), vf)
        self.assertEqual(cmd[cmd.index('-pix_fmt') + 1], 'rgb24')
        self.assertLess(cmd.index('-ss'), cmd.index('-i'))
        self.assertEqual(cmd[:4], ['nice', '-n', '19', 'ffmpeg'])
        w, h = green.SAMPLE_W, green.SAMPLE_H
        calls = []

        class R:
            def __init__(self, out):
                self.returncode, self.stdout = 0, out

        def run(c, **kw):
            calls.append(c)
            return R(frame(w, h, GREEN, SKIN))
        self.assertEqual(green.measure('/x.mp4', 50.0, '', run=run), '0x00b140')
        self.assertEqual(len(calls), green.FRAMES)
        self.assertIsNone(green.measure('/x.mp4', 50.0, '', run=lambda c, **kw: R(b'')))

    def test_green_background_loops_under_ed(self):
        bg = '/videos/library/broll/backgrounds/beach.mp4'
        p, a = args_for([item('cut', 5, 9)], options=green_opts())
        self.assertEqual(p['green']['background'], bg)
        self.assertEqual(p['green']['bg_kind'], 'video')
        i = a.index(bg)
        self.assertEqual(a[i - 3:i], ['-stream_loop', '-1', '-i'])
        k = input_index(a, bg)
        g = graph(a)
        # cover fit (scale up, crop), held for the whole main video (15.2 s after the cut)
        self.assertIn('[%d:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1,fps=30,'
                      'trim=duration=15.2,setpts=PTS-STARTPTS,format=yuv420p[bg]' % k, g)
        key = green.key_filter(green.DEFAULT_KEY)
        self.assertIn('[vm]%s[ed]' % key, g)
        self.assertIn('[bg][ed]overlay=x=0:y=0', g)
        # a picture background is decoded and scaled once, then its one frame is repeated
        p, a = args_for([], options=green_opts('broll/backgrounds/wall.jpg'))
        f = '/videos/library/broll/backgrounds/wall.jpg'
        i = a.index(f)
        self.assertEqual(a[i - 1], '-i')
        self.assertNotIn(a[i - 3], ('-loop', '-stream_loop'))
        self.assertNotIn('-loop', a)
        k = input_index(a, f)
        self.assertIn('[%d:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1,'
                      'loop=loop=-1:size=1,setpts=N/30/TB,fps=30,trim=duration=20,format=yuv420p[bg]' % k, graph(a))   # fps: the frame rate, not the png's 25
        self.assertEqual(p['green']['bg_kind'], 'picture')
        # a measured key colour is used
        p = plan.build(ed_with([], green_opts()), False, SRC)
        p['green']['key'] = '0x10a050'
        self.assertIn('chromakey=0x10a050:0.15:0.10', yt_render.filtergraph(p, WD))

    def test_no_background_plain_grey_with_needs_line(self):
        for bg in (None, '/etc/passwd'):
            p, a = args_for([], options=green_opts(bg))
            self.assertIsNone(p['green']['background'])
            g = graph(a)
            self.assertIn('color=c=0x202020:s=1280x720:r=30:d=20,format=yuv420p[bg]', g)
            self.assertIn('[bg][ed]overlay', g)
            self.assertTrue(p['green']['note'].startswith('Green screen: '), p['green']['note'])
            self.assertIn('plain dark grey', p['green']['note'])
        self.assertIn('no background picked', plan.build(ed_with([], green_opts(None)), False, SRC)['green']['note'])
        # the file is gone: probed away in fill_media, grey, and a Needs line from --check
        p = plan.build(ed_with([], green_opts()), False, SRC)
        self.assertIsNone(p['green']['note'])

        # a file with no picture in it (probe has no width) is not a background either
        q = plan.build(ed_with([], green_opts()), False, SRC)
        yt_render.fill_media(q, lambda path: {'dur': 3.0, 'audio': True})
        self.assertIsNone(q['green']['background'])
        self.assertEqual(q['green']['note'], 'Green screen: background not found (beach.mp4) — used plain dark grey')

        def fake_probe(path):
            raise RuntimeError('ffprobe failed')
        self.assertEqual(yt_render.fill_media(p, fake_probe), [])        # never an ask: lucky still renders
        self.assertIsNone(p['green']['background'])
        self.assertIn('color=c=0x202020', yt_render.filtergraph(p, WD))
        ok = {'vcodec': 'h264', 'acodec': 'aac', 'duration': 20.0, 'max_volume': -3.0}
        self.assertEqual(yt_render.check_lines(ok, p),
                         ['Green screen: background not found (beach.mp4) — used plain dark grey'])

    def test_background_only_from_broll_backgrounds(self):
        for bg in ('photos/wall.jpg', 'broll/city.mp4', 'broll/free/x.mp4', 'broll/backgrounds/../city.mp4',
                   '/videos/library/music/m.mp3', 'broll/backgrounds'):
            p = plan.build(ed_with([], green_opts(bg)), False, SRC)
            self.assertIsNone(p['green']['background'], bg)
            self.assertEqual(p['green']['note'],
                             'Green screen: background not found in broll/backgrounds (%s) — used plain dark grey' % bg)
            self.assertIn('color=c=0x202020', yt_render.filtergraph(p, WD))
        for bg in ('broll/backgrounds/beach.mp4', '/videos/library/broll/backgrounds/sub/wall.png'):
            p = plan.build(ed_with([], green_opts(bg)), False, SRC)
            self.assertTrue(p['green']['background'].startswith('/videos/library/broll/backgrounds/'), bg)
            self.assertIsNone(p['green']['note'])

    def test_renderer_reports_note_before_file(self):
        p = plan.build(ed_with([], green_opts(None)), True, SRC)
        out = '/videos/out/drafts/Talk - YT preview 1 (low-res).mp4'
        self.assertEqual(yt_render.report_lines(p, out),
                         ['Green screen: no background picked — used plain dark grey', out])
        self.assertEqual(yt_render.report_lines(plan.build(ed_with([], green_opts()), True, SRC), out), [out])
        self.assertEqual(yt_render.report_lines(plan.build(ed_with([]), True, SRC), out), [out])

    def test_behind_item_under_ed_front_item_over(self):
        items = [item('picture', 2, 3, file='photos/front.png'),
                 item('picture', 4, 6, file='photos/back.png', layer='behind', box={'x': 0.5, 'y': 0, 'w': 0.5, 'h': 0.5}),
                 item('text', 1, 8, text='hello')]
        p, a = args_for(items, options=green_opts(), media={'/videos/library/photos/back.png': {'w': 1280, 'h': 720}})
        g = graph(a)
        kb, kf = input_index(a, '/videos/library/photos/back.png'), input_index(a, '/videos/library/photos/front.png')
        self.assertLess(input_index(a, '/videos/library/broll/backgrounds/beach.mp4'), kb)
        # bg -> behind item -> keyed Ed -> front item -> text
        pos = order(g, '[bg][ov2]overlay=x=640:y=0', '[vo2][ed]overlay=x=0:y=0', '[ve][ov1]overlay', 'drawtext=')
        self.assertEqual(pos, sorted(pos))
        self.assertIn('[%d:v]setpts=PTS-STARTPTS+4/TB,scale=640:360[ov2]' % kb, g)   # fit rules unchanged
        self.assertIn('[%d:v]setpts=PTS-STARTPTS+2/TB' % kf, g)
        self.assertEqual([o['layer'] for o in p['overlays']], ['front', 'behind'])

    def test_layer_ignored_when_green_off(self):
        items = [item('picture', 2, 3, file='photos/front.png'),
                 item('broll', 4, 6, file='broll/back.mp4', layer='behind')]
        for opts in ({'look': False}, {'look': False, 'green': {'on': False, 'background': 'broll/backgrounds/b.mp4'}}):
            p, a = args_for(items, options=opts)
            self.assertEqual([o['layer'] for o in p['overlays']], ['front', 'front'])
            g = graph(a)
            pos = order(g, '[vm][ov1]overlay', '[vo1][ov2]overlay')
            self.assertEqual(pos, sorted(pos))

    def test_green_off_no_key(self):
        for opts in ({'look': True}, {'green': {'on': False, 'background': 'broll/backgrounds/b.mp4'}},
                     {'green': None}, {'green': True}):
            p, a = args_for([item('picture', 2, 3, file='photos/a.png')], options=opts)
            self.assertIsNone(p['green'])
            g = graph(a)
            for s in ('chromakey', 'despill', '[bg]', 'color=c=0x202020'):
                self.assertNotIn(s, g)
            self.assertEqual(sum(1 for x in a if x == '-i'), 2)     # recording + the picture only
            self.assertNotIn('/videos/library/broll/backgrounds/b.mp4', a)

    def test_green_keeps_expressions_short_and_preview_labels(self):
        ws = [{'w': 'w%d' % i, 't0': i * 1.0, 't1': i + 0.8, 'p': 0.9} for i in range(600)]
        items = [item('cut', i, i) for i in range(1, 600, 3)]
        items += [item('picture', i, i + 1, file='photos/p%d.png' % i, layer='behind' if i % 2 else 'front')
                  for i in range(2, 600, 40)]
        ed = ed_with(items, green_opts())
        ed['words'] = ws
        p = plan.build(ed, True, dict(SRC, duration=600.0))
        g = yt_render.filtergraph(p, WD)
        worst = max(q.count('+') + 1 for q in re.findall(r"'([^']*)'", g))
        self.assertLessEqual(worst, 40)
        self.assertIn('chromakey=', g)
        self.assertTrue(p['labels'])
        self.assertLess(g.index('[ed]overlay'), g.index("textfile=%s/t1.txt" % WD))   # labels drawn on top


if __name__ == '__main__':
    unittest.main()
