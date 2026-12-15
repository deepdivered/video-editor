import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from blur_rules import skip_own_tracking


class SkipOwnTracking(unittest.TestCase):
    def test_tracks_when_no_marks_file(self):
        self.assertFalse(skip_own_tracking({}))

    def test_skips_when_auto_marks_present(self):
        self.assertTrue(skip_own_tracking({'marks': [{'mode': 'B', 'auto': True}]}))

    def test_skips_when_ed_deleted_every_detector_blur(self):
        self.assertTrue(skip_own_tracking({'marks': [], 'auto_loaded': True}))

    def test_tracks_for_old_file_without_flag_or_auto(self):
        self.assertFalse(skip_own_tracking({'marks': [{'mode': 'B'}]}))


if __name__ == '__main__':
    unittest.main()
