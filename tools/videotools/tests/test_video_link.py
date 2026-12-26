import os
import unittest

import helpers
from videotools import tools as vt_tools


class VideoLinkTest(unittest.TestCase):
    def setUp(self):
        self.s = helpers.Scratch()
        self.addCleanup(self.s.cleanup)
        t = self.s.td.name
        self.out, self.work = os.path.join(t, 'out'), os.path.join(t, 'work')
        os.makedirs(os.path.join(self.out, 'drafts'))
        os.makedirs(os.path.join(self.work, 'projects'))
        for p in (os.path.join(self.out, 'A & B - YT.mp4'), os.path.join(self.out, 'drafts', 'p (low-res).mp4'),
                  os.path.join(self.work, 'projects', 'x.mp4'), os.path.join(self.out, 'n.txt')):
            open(p, 'w').close()
        self.s.cfg.videos = {'': self.out, 'work': self.work}
        self.t = vt_tools.Tools(self.s.cfg)

    def test_finished_video_link(self):
        self.assertEqual(self.t.video_link('A & B - YT.mp4'),
                         vt_tools.WATCH_BASE + 'A%20%26%20B%20-%20YT.mp4')

    def test_container_and_host_paths_and_drafts(self):
        want = vt_tools.WATCH_BASE + 'drafts/p%20%28low-res%29.mp4'
        self.assertEqual(self.t.video_link('/videos/out/drafts/p (low-res).mp4'), want)
        self.assertEqual(self.t.video_link(os.path.join(self.out, 'drafts', 'p (low-res).mp4')), want)

    def test_work_folder(self):
        self.assertEqual(self.t.video_link(os.path.join(self.work, 'projects', 'x.mp4')),
                         vt_tools.WATCH_BASE + 'work/projects/x.mp4')

    def test_refusals_are_text(self):
        for bad in ('missing.mp4', 'n.txt', '../secret.mp4', '/etc/passwd'):
            self.assertTrue(self.t.video_link(bad).startswith('no playable video'), bad)

    def test_registered(self):
        self.assertIn('video_link', vt_tools.TOOL_NAMES)
