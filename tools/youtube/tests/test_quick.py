import os
import tempfile
import unittest
import wave
from unittest import mock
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

    def test_denoise_keeps_the_length_across_chunks(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst, fake = (os.path.join(d, n) for n in ('a.wav', 'b.wav', 'dfn'))
            data = bytes(i % 251 for i in range(2 * 2500))
            with wave.open(src, 'wb') as w:
                w.setparams((1, 2, 1000, 0, 'NONE', ''))
                w.writeframes(data)
            with open(fake, 'w') as f:              # a cleaner that changes nothing: the pieces must join without a gap or a repeat
                f.write('#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\nmkdir -p "$2" && cp "$3" "$2/"\n')
            os.chmod(fake, 0o755)
            with mock.patch.multiple(quick, DFN=fake, CHUNK=1, ROLL=1):
                quick.denoise(src, dst, ['--pf'])
            with wave.open(dst) as w:
                self.assertEqual(w.readframes(w.getnframes()), data)

    def test_clean_without_the_cleaner_says_so(self):
        with mock.patch.object(quick, 'DFN', '/nowhere/deep-filter'), mock.patch.object(quick, '_probe', return_value=I):
            with self.assertRaisesRegex(quick.Refused, 'not installed'):
                quick.clean({'src': 'a.mp4', 'strength': 'strong', 'name': 'a'}, str)


if __name__ == '__main__':
    unittest.main()
