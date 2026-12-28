import unittest
import helpers
from youtube import transcript


def W(w, t0, t1):
    return {'w': w, 't0': t0, 't1': t1, 'p': 0.9}


def run(texts, step=0.4, start=0.0):
    t, out = start, []
    for x in texts:
        out.append(W(x, t, t + 0.3)); t += step
    return out


class T(unittest.TestCase):
    def test_lines_break_at_sentence_and_length(self):
        words = run(['Hello', 'there.', 'This', 'is', 'fine.'])
        ls = transcript.lines(words, [])
        self.assertEqual([l['text'] for l in ls], ['Hello there.', 'This is fine.'])
        self.assertEqual([(l['n'], l['w0'], l['w1']) for l in ls], [(1, 0, 1), (2, 2, 4)])
        self.assertEqual((ls[0]['start'], ls[0]['end']), (0.0, 0.7))
        # length: 2 rows of <= 42, then a new line
        long_words = run(['abcdefghi'] * 12)  # 9 chars each
        ls = transcript.lines(long_words, [])
        for l in ls:
            rows = l['text'].split('\n')
            self.assertLessEqual(len(rows), 2)
            self.assertTrue(all(len(r) <= 42 for r in rows))
        self.assertGreater(len(ls), 1)
        self.assertIn('\n', ls[0]['text'])
        self.assertEqual(ls[0]['w0'], 0)
        self.assertEqual(ls[1]['w0'], ls[0]['w1'] + 1)
        self.assertEqual(ls[-1]['w1'], 11)
        # gap > 0.7 s breaks without punctuation
        gap = [W('one', 0, .3), W('two', 1.5, 1.8)]
        self.assertEqual(len(transcript.lines(gap, [])), 2)

    def test_sounds_are_lines_and_take_their_part_of_a_gap(self):
        words = [W('Hi', 0, .4), W('there', 1.0, 1.4), W('Back.', 12.0, 12.4)]
        ls = transcript.lines(words, [[1.5, 11.9]], [{'label': 'laughter', 'start': .5, 'end': .9},
                                                     {'label': 'music', 'start': 2.0, 'end': 8.0}])
        self.assertEqual([(l['text'], l['start'], l['end']) for l in ls],
                         [('Hi', 0, .4), ('[laughter]', .5, .9), ('there', 1.0, 1.4), ('[music]', 2.0, 8.0),
                          ('[no speech]', 8.0, 11.9), ('Back.', 12.0, 12.4)])
        self.assertEqual([l['w0'] for l in ls], [0, None, 1, None, None, 2])

    def test_a_word_stretched_over_a_laugh_ends_where_the_laugh_starts(self):
        words = [W('real', 0, 5.0), W('yes', 5.2, 5.5)]
        ls = transcript.lines(words, [], [{'label': 'laughter', 'start': 1.1, 'end': 4.8}])
        self.assertEqual([(l['text'], l['start'], l['end']) for l in ls],
                         [('real', 0, 1.1), ('[laughter]', 1.1, 4.8), ('yes', 5.2, 5.5)])

    def test_no_speech_line_for_long_gap(self):
        words = [W('Hi.', 0, .4), W('Back.', 6.0, 6.4)]
        ls = transcript.lines(words, [[0.5, 5.9], [7.0, 8.0]])
        self.assertEqual([l['text'] for l in ls], ['Hi.', '[no speech]', 'Back.'])
        ns = ls[1]
        self.assertEqual((ns['start'], ns['end'], ns['w0'], ns['w1']), (0.5, 5.9, None, None))
        self.assertEqual([l['n'] for l in ls], [1, 2, 3])  # 1-second span ignored

    def test_sound_tag_kept(self):
        words = run(['Funny', '[laughs]', 'ok.'])
        ls = transcript.lines(words, [])
        self.assertIn('[laughs]', ls[0]['text'])

    def test_srt_format(self):
        ls = [{'n': 1, 'start': 1.5, 'end': 3661.0049, 'text': 'A\nB', 'w0': 0, 'w1': 1},
              {'n': 2, 'start': 4.0, 'end': 5.0, 'text': '[no speech]', 'w0': None, 'w1': None}]
        self.assertEqual(transcript.srt(ls),
                         '1\n00:00:01,500 --> 01:01:01,005\nA\nB\n\n2\n00:00:04,000 --> 00:00:05,000\n[no speech]\n')
        self.assertEqual(transcript.srt([]), '')


if __name__ == '__main__':
    unittest.main()
