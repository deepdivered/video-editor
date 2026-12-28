import unittest
import helpers  # noqa: F401
from youtube import sounds


class T(unittest.TestCase):
    def test_spans_join_short_breaks_and_the_telling_label_wins(self):
        got = sounds.spans({"music": [0.9, 0.9, 0.1, 0.9, 0.9, 0.9], "laughter": [0, 0, 0, 0, 0.5, 0]})
        self.assertEqual([s["label"] for s in got], ["music", "laughter", "music"])
        self.assertEqual((got[0]["start"], got[0]["end"]), (0.0, 2.16))

    def test_quiet_scores_give_nothing(self):
        self.assertEqual(sounds.spans({"music": [0.2] * 5, "laughter": [0.1] * 5}), [])
        self.assertEqual(sounds.spans({}), [])

    def test_free_keeps_labels_off_the_words(self):
        words = [{"w": "a", "t0": 2.0, "t1": 3.0}, {"w": "b", "t0": 3.3, "t1": 4.0}]
        got = sounds.free([{"label": "music", "start": 0.0, "end": 10.0}], words, 8.0)
        self.assertEqual([(s["start"], s["end"]) for s in got], [(0.0, 1.9), (4.1, 8.0)])

    def test_a_stretched_word_only_counts_for_its_first_second(self):
        got = sounds.free([{"label": "laughter", "start": 1.2, "end": 5.0}], [{"w": "a", "t0": 1.0, "t1": 6.0}], 8.0)
        self.assertEqual(got, [{"label": "laughter", "start": 2.1, "end": 5.0}])

    def test_no_words_at_all(self):
        got = sounds.free([{"label": "music", "start": 0.0, "end": 10.0}], [], 8.0)
        self.assertEqual(got, [{"label": "music", "start": 0.0, "end": 8.0}])


if __name__ == "__main__":
    unittest.main()
