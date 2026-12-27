import json, os, subprocess, tempfile, types, unittest
import helpers
from youtube import cover, plan, yt_render
from test_plan import SRC, ed_with, item


class Cover(unittest.TestCase):
    def test_value(self):
        ok = lambda f: '/videos/' + f
        self.assertEqual(cover.value({'file': 'a.png'}, 10, ok), {'file': '/videos/a.png'})
        self.assertEqual(cover.value({'t': 3}, 10, ok), {'t': 3.0})
        self.assertIsNone(cover.value(None, 10, ok))
        for bad in ({}, {'t': 11}, {'t': -1}, {'t': True}, {'t': float('nan')}, {'t': 1, 'file': 'a'}, {'file': ''}, {'x': 1}, 'a'):
            with self.assertRaises(ValueError):
                cover.value(bad, 10, ok)

    def test_size_keeps_the_shape(self):
        self.assertEqual(cover.size(1920, 1080), (1280, 720))
        self.assertEqual(cover.size(1080, 1920), (720, 1280))

    def build(self, c, preview=False, items=()):
        ed = ed_with(list(items), None, None)
        ed['cover'] = c
        return plan.build(ed, preview, SRC)

    def test_plan(self):
        f = {'file': '/videos/library/photos/a.png'}
        self.assertEqual(self.build(f)['cover'], f)
        self.assertIsNone(self.build(f, preview=True)['cover'])
        self.assertIsNone(self.build(None)['cover'])
        self.assertEqual(self.build({'file': '/etc/a.png'})['cover'], {'missing': 'a.png'})
        self.assertEqual(self.build({'file': '/videos/library/broll/a.mp4'})['cover'], {'missing': 'a.mp4'})
        self.assertEqual(self.build({'t': 12.0}, items=[item('cut', 5, 9)])['cover'], {'t': 7.2})      # the cut 5-9.8 is gone

    def test_frame_time_counts_the_intro_and_stays_inside(self):
        p = {'cover': {'t': 4.0}, 'intro': {'dur': 3.0}}
        self.assertEqual(yt_render.cover_time(p, 20), 7.0)
        self.assertAlmostEqual(yt_render.cover_time(p, 5), 4.8)

    def test_bad_picture_is_known_before_the_render(self):
        with tempfile.TemporaryDirectory() as d:
            bad = lambda cmd, stdin=None: types.SimpleNamespace(returncode=1, stderr='no')
            p = {'cover': {'file': '/x.png'}, 'W': 1920, 'H': 1080, 'src': {'fps': 25.0}}
            yt_render.prepare_cover(p, d, run=bad)
            self.assertNotIn('lead', p)                    # rendered as a plain video, sound not moved
            self.assertIsNone(yt_render.add_cover(p, '/none.mp4', d, run=bad))

    def test_lead_moves_the_sound_only_with_a_cover(self):
        p = self.build({'t': 2.0})
        self.assertNotIn('adelay=delays', yt_render.filtergraph(p, '/w'))
        self.assertNotIn('stitchable=1', yt_render.ffmpeg_args(p, '/o.mp4', '/w'))
        yt_render.prepare_cover(p, '/w')
        self.assertEqual(p['lead'], cover.lead_frames(p['src']['fps']))
        self.assertIn('adelay=delays=%dS:all=1[leada]' % round(p['lead'] / p['src']['fps'] * 48000), yt_render.filtergraph(p, '/w'))
        a = yt_render.ffmpeg_args(p, '/o.mp4', '/w')
        self.assertIn('[leada]', a)
        self.assertIn('stitchable=1', a)

    def test_frame_starts_with_its_background(self):       # else the first picture out is only the black behind it
        a = cover.full_args(['-ss', '5', '-i', 'v.mp4'], 1920, 1080, 'o.png', 'bt709')
        self.assertIn('[0:v:0]setpts=PTS-STARTPTS,scale=', a[a.index('-filter_complex') + 1])

    def test_lead_frames_like_capcut(self):
        self.assertEqual([cover.lead_frames(f) for f in (24, 25, 30, 60)], [3, 3, 4, 7])

    def test_lines(self):
        p = {'cover': {'file': '/videos/a.png'}}
        self.assertIn('saved beside it as T.jpg', yt_render.cover_lines({'cover': True, 'thumb': 'T.jpg'}, p)[0])
        self.assertIn('could not use a.png', yt_render.cover_lines({'cover': False, 'thumb': None}, p)[0])
        self.assertEqual(yt_render.cover_lines({}, {'cover': None}), [])

    def test_probe_skips_cover_art(self):
        i = yt_render.probe_info({'streams': [
            {'codec_type': 'video', 'codec_name': 'mjpeg', 'width': 1, 'height': 1, 'disposition': {'attached_pic': 1}},
            {'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1'}]})
        self.assertEqual((i['vcodec'], i['w'], i['cover']), ('h264', 1920, True))

    def test_next_output_never_takes_an_old_cover(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, 'A - YT - cover.jpg'), 'w').close()
            self.assertEqual(os.path.basename(yt_render.next_output(d, 'A')), 'A - YT 2.mp4')


if __name__ == '__main__':
    unittest.main()
