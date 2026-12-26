import unittest
import helpers
from youtube import cleanup


def W(w, t0, t1):
    return {'w': w, 't0': t0, 't1': t1, 'p': 0.9}


class T(unittest.TestCase):
    def test_silence_keeps_padding(self):
        words = [W('hello', 0.0, 0.5), W('there', 2.0, 2.4)]
        self.assertEqual(cleanup.silences(words), [(0.65, 1.85)])

    def test_short_gap_not_cut(self):
        words = [W('a', 0.0, 0.3), W('b', 0.8, 1.0), W('c', 1.3, 1.5)]
        self.assertEqual(cleanup.silences(words), [])  # 0.5 exactly is not over min_gap

    def test_fillers_found(self):
        words = [W('So', 0, .2), W('um,', .3, .5), W('I', .6, .7), W('Uh', .8, .9),
                 W('think', 1.0, 1.2), W('Hmm.', 1.3, 1.5), W('umbrella', 1.6, 1.9)]
        self.assertEqual(cleanup.fillers(words), [1, 3, 5])

    def test_sniff_never_overlaps_a_word(self):
        words = [W('a', 0.0, 1.0), W('b', 2.0, 3.0)]
        # inside the gap: clipped to 0.05 margins
        self.assertEqual(cleanup.sniffs(words, [(1.02, 1.4)]), [(1.05, 1.4)])
        self.assertEqual(cleanup.sniffs(words, [(1.7, 2.0)]), [(1.7, 1.95)])
        # overlaps a word, before the first word, after the last: dropped
        self.assertEqual(cleanup.sniffs(words, [(0.8, 1.2), (1.8, 2.2), (-0.5, -0.2), (3.1, 3.4)]), [])
        # gap too tight for any margin: dropped
        tight = [W('a', 0.0, 1.0), W('b', 1.1, 2.0)]
        self.assertEqual(cleanup.sniffs(tight, [(1.02, 1.08)]), [])

    def test_burst_length_limits(self):
        words = [W('a', 0.0, 1.0), W('b', 5.0, 6.0)]
        self.assertEqual(cleanup.sniffs(words, [(2.0, 2.05), (2.0, 2.7)]), [])
        self.assertEqual(cleanup.sniffs(words, [(2.0, 2.1), (3.0, 3.6)]), [(2.0, 2.1), (3.0, 3.6)])


if __name__ == '__main__':
    unittest.main()
