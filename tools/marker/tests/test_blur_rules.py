import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from blur_rules import skip_own_tracking, clean_style, merge_style


class SkipOwnTracking(unittest.TestCase):
    def test_tracks_when_no_marks_file(self):
        self.assertFalse(skip_own_tracking({}))

    def test_skips_when_auto_marks_present(self):
        self.assertTrue(skip_own_tracking({'marks': [{'mode': 'B', 'auto': True}]}))

    def test_skips_when_ed_deleted_every_detector_blur(self):
        self.assertTrue(skip_own_tracking({'marks': [], 'auto_loaded': True}))

    def test_tracks_for_old_file_without_flag_or_auto(self):
        self.assertFalse(skip_own_tracking({'marks': [{'mode': 'B'}]}))


class CleanStyle(unittest.TestCase):
    def test_non_dict_is_empty(self):
        for bad in (None, 'black', 5, [1]):
            self.assertEqual(clean_style(bad), {})

    def test_numbers_coerced_and_bad_dropped(self):
        self.assertEqual(clean_style({'cell': '40', 'sigma': 'lots', 'darken': 0.5, 'effect': 'k', 'x': 1}),
                         {'cell': 40.0, 'darken': 0.5, 'effect': 'k'})

    def test_bad_effect_and_shape_dropped(self):
        self.assertEqual(clean_style({'effect': 'zz', 'shape': 'star'}), {})
        self.assertEqual(clean_style({'shape': 'oval'}), {'shape': 'oval'})

    def test_out_of_range_dropped(self):
        self.assertEqual(clean_style({'cell': 0, 'darken': 2, 'sigma': 5}), {'sigma': 5.0})

    def test_nan_and_negative_dropped(self):
        self.assertEqual(clean_style({'cell': float('nan'), 'sigma': -3, 'feather': 'inf'}), {})


class MergeStyle(unittest.TestCase):
    BASE = {'effect': 'mb', 'cell': 28, 'sigma': 15, 'darken': 0, 'pad': 0.5, 'feather': 20, 'shape': 'rect'}

    def test_own_look_overrides_only_look_keys(self):
        got = merge_style(self.BASE, {'effect': 'k', 'cell': 60, 'pad': 9, 'shape': 'oval'})
        self.assertEqual(got['effect'], 'k'); self.assertEqual(got['cell'], 60)
        self.assertEqual(got['pad'], 0.5); self.assertEqual(got['shape'], 'rect')

    def test_bad_own_look_keeps_default(self):
        self.assertEqual(merge_style(self.BASE, 'black'), self.BASE)
        self.assertEqual(merge_style(self.BASE, {'cell': 'big'}), self.BASE)


if __name__ == '__main__':
    unittest.main()
