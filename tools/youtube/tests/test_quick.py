import unittest
import helpers  # noqa: F401
from youtube import quick, yt_render

I = {'dur': 60.0, 'w': 1280, 'h': 720, 'fps': 29.85, 'audio': True}


class Quick(unittest.TestCase):
    def test_keep_becomes_cuts(self):
        self.assertEqual(quick.cuts_from_keep([[10, 20], [30, 40]], 60), [[0.0, 10], [20, 30], [40, 60]])
        self.assertEqual(quick.cuts_from_keep([[0, 60]], 60), [])
        self.assertEqual(quick.cuts_from_keep([[5, 20], [10, 15]], 60), [[0.0, 5], [20, 60]])

    def test_plan_has_only_what_was_asked(self):
        p = quick.edit_plan({'name': 'A', 'video': '/videos/in/a.mp4', 'cuts': [[10, 20]], 'mutes': [[30, 31]], 'intro': '/videos/library/intro/i.mp4'}, I)
        self.assertEqual((p['spans'], p['mutes'], p['duration']), ([[0.0, 10.0], [20.0, 60.0]], [[20.0, 21.0]], 50.0))
        self.assertEqual((p['intro']['file'], p['outro'], p['look'], p['texts'], p['captions'], p['asks'], p['cover']),
                         ('/videos/library/intro/i.mp4', None, '', [], [], [], None))
        self.assertEqual(p["src"]["fps"], 30000 / 1001)
        self.assertIn('/videos/in/a.mp4', yt_render.ffmpeg_args(p, '/o.mp4', '/w'))

    def test_joins_and_rates(self):
        self.assertEqual(quick.joins([[0, 10], [20, 25], [30, 60]], 3), [3, 13, 18])
        self.assertEqual(quick.joins([[0, 60]]), [])
        self.assertEqual([quick.steady(f) for f in (29.97002997, 25, 29.846, 15)], [29.97002997, 25, 30000 / 1001, 15])

    def test_loudness_second_pass(self):
        rep = 'x\n{\n"input_i" : "-23.1", "input_tp" : "-5.0", "input_lra" : "6.0", "input_thresh" : "-33.0", "target_offset" : "0.1"\n}'
        self.assertIn('measured_I=-23.1', quick.loud_filter(rep))
        for bad in ('', rep.replace('-23.1', '-inf')):
            with self.assertRaises(quick.Refused):
                quick.loud_filter(bad)


if __name__ == '__main__':
    unittest.main()
