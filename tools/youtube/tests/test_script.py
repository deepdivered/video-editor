import unittest
import helpers
from youtube import script


def W(w, t0=0.0, t1=0.3):
    return {'w': w, 't0': t0, 't1': t1, 'p': 0.9}


def run(texts, step=0.5):
    return [W(x, i * step, i * step + 0.3) for i, x in enumerate(texts)]


class T(unittest.TestCase):
    def test_parse_codes_and_close(self):
        plain, codes = script.parse(
            'Hello there. [image cat, left, 5s] Look at this. [cut] oops [/] Bye now.')
        self.assertEqual(plain, ['Hello', 'there.', 'Look', 'at', 'this.', 'oops', 'Bye', 'now.'])
        self.assertEqual(codes[0], {'code': 'image cat, left, 5s', 'after': 2})
        self.assertEqual(codes[1], {'code': 'cut', 'after': 5, 'close': 6})
        self.assertEqual(len(codes), 2)

    def test_hash_lines_ignored(self):
        plain, codes = script.parse(
            '# template: [image NAME, left]\n   # another comment\nHello [sound pop] world\n')
        self.assertEqual(plain, ['Hello', 'world'])
        self.assertEqual(codes, [{'code': 'sound pop', 'after': 1}])

    def test_codes_list_complete(self):
        self.assertEqual(len(script.CODES), 8)
        for ex, meaning in script.CODES:
            self.assertTrue(ex.startswith('[') or ex.startswith(','), ex)
            self.assertTrue(meaning)

    def test_norm(self):
        self.assertEqual(script.norm('Today.'), 'today')
        self.assertEqual(script.norm('"Hello,"'), 'hello')
        self.assertEqual(script.norm("don't"), script.norm('don’t'))
        self.assertEqual(script.norm("I'm"), 'i am')
        self.assertEqual(script.norm("they're"), 'they are')
        self.assertEqual(script.norm("we've"), 'we have')
        self.assertEqual(script.norm("it'll"), 'it will')
        self.assertEqual(script.norm("he'd"), 'he would')
        self.assertEqual(script.norm("isn't"), 'is not')

    def test_align_with_adlib_and_skipped_line(self):
        plain, _ = script.parse(
            'Welcome to the show. Today we cook pasta. Add salt now. Thanks for watching.')
        said = ['Welcome', 'to', 'the', 'show.', 'um', 'so', 'Today', 'we', 'cook', 'pasta.',
                '[laughs]', 'Thanks', 'for', 'watching.']  # "Add salt now." skipped
        words = run(said)
        m = script.align(plain, words)
        self.assertEqual(m[0], 0)
        self.assertEqual(m[4], 6)   # Today
        self.assertEqual(m[7], 9)   # pasta.
        for i in (8, 9, 10):        # skipped line
            self.assertNotIn(i, m)
        self.assertEqual(m[11], 11)
        self.assertNotIn(10, m.values())  # sound tag never matched

    def test_align_prefers_last_take(self):
        plain, _ = script.parse('Hello there friend.')
        words = run(['Hello', 'there', 'oops', 'Hello', 'there', 'friend.'])
        m = script.align(plain, words)
        self.assertEqual(m[0], 3)

    def test_place_skipped_code_asks(self):
        plain, codes = script.parse(
            'Welcome to the show. [image cat, left] Add salt now and stir well please okay '
            'and more words here. Thanks for watching.')
        words = run(['Welcome', 'to', 'the', 'show.', 'Thanks', 'for', 'watching.'])
        m = script.align(plain, words)
        out = script.place(codes, m, words)
        self.assertEqual(out[0]['code'], 'image cat, left')
        self.assertIn('ask', out[0])
        self.assertIn("couldn't find where you said this", out[0]['ask'])

    def test_place_start_and_sentence_end_and_close(self):
        plain, codes = script.parse(
            'Hi all. [image a] Look here now. Then more. [cut] drop this bit [/] Done.')
        said = ['Hi', 'all.', 'Look', 'here', 'now.', 'Then', 'more.', 'drop', 'this', 'bit', 'Done.']
        words = run(said)
        m = script.align(plain, words)
        out = script.place(codes, m, words)
        self.assertEqual((out[0]['start_word'], out[0]['end_word']), (2, 4))
        self.assertEqual((out[1]['start_word'], out[1]['end_word']), (7, 9))

    def test_place_length_5s(self):
        plain, codes = script.parse('Intro words. [image a, right, 5s] one two three four five six')
        said = ['Intro', 'words.', 'one', 'two', 'three', 'four', 'five', 'six']
        words = run(said, step=2.0)  # one at t=4
        m = script.align(plain, words)
        out = script.place(codes, m, words)
        self.assertEqual(out[0]['start_word'], 2)
        self.assertEqual(out[0]['end_word'], 4)  # t0 4,6,8 < 4+5

    def test_place_code_after_unmatched_word_within_window(self):
        plain, codes = script.parse('Start here. [sound pop] skipped Then this. End.')
        words = run(['Start', 'here.', 'Then', 'this.', 'End.'])
        out = script.place(codes, script.align(plain, words), words)
        self.assertEqual(out[0]['start_word'], 2)

    def test_spelling_from_script(self):
        plain, _ = script.parse('Meet Kubernetes, ok?')
        words = run(['meet', 'kubernetes', 'ok'])
        m = script.align(plain, words)
        out = script.spelling(plain, m, words)
        self.assertEqual([w['w'] for w in out], ['Meet', 'Kubernetes,', 'ok?'])
        self.assertEqual(out[1]['t0'], words[1]['t0'])
        self.assertEqual(words[0]['w'], 'meet')  # input untouched

    def test_place_close_never_cuts_unrelated_word(self):
        plain, codes = script.parse('A b. [cut] gone words [/] Next sentence here.')
        words = run(['A', 'b.', 'Next', 'sentence', 'here.'])
        out = script.place(codes, script.align(plain, words), words)
        self.assertIn('ask', out[0])
        self.assertNotIn('start_word', out[0])

    def test_norm_unicode_punctuation(self):
        self.assertEqual(script.norm('\u201cHello,\u201d'), 'hello')
        self.assertEqual(script.norm('wait\u2014what'), 'waitwhat')
        plain, _ = script.parse('wait\u2014what\u2026 ok \u2013 go')
        self.assertEqual(plain, ['wait', 'what', 'ok', 'go'])

    def test_sound_and_music_codes_not_closed_by_slash(self):
        plain, codes = script.parse('[cut] a [sound pop] b [music x] c [/] d')
        self.assertEqual(codes[0]['close'], 3)
        self.assertNotIn('close', codes[1])
        self.assertNotIn('close', codes[2])

    def test_align_large_memory_bounded(self):
        import random, tracemalloc
        rnd = random.Random(1)
        vocab = ['w%d' % i for i in range(1500)]
        plain = [rnd.choice(vocab) for _ in range(9000)]
        said = []
        for w in plain:
            r = rnd.random()
            if r < 0.03:
                continue
            said.append(w)
            if r > 0.97:
                said.append('um')
        words = run(said, step=0.1)
        tracemalloc.start()
        m = script.align(plain, words)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertLess(peak, 50 * 1024 * 1024)
        good = sum(1 for si, ti in m.items() if norm_eq(plain[si], words[ti]['w']))
        self.assertEqual(good, len(m))
        self.assertGreater(len(m), 8500)

    def test_align_small_vocabulary_no_anchors(self):
        import random, tracemalloc
        rnd = random.Random(2)
        vocab = ['v%d' % i for i in range(40)]
        plain = [rnd.choice(vocab) for _ in range(9000)]
        said = list(plain)
        for pos in (7000, 4000, 1500):  # ad-libs
            said[pos:pos] = ['um', 'okay']
        words = run(said, step=0.1)
        tracemalloc.start()
        m = script.align(plain, words)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertLess(peak, 50 * 1024 * 1024)
        self.assertEqual(len(m), len(plain))
        self.assertTrue(all(norm_eq(plain[si], words[ti]['w']) for si, ti in m.items()))
        ts = [m[k] for k in sorted(m)]
        self.assertEqual(ts, sorted(set(ts)))  # monotonic


def norm_eq(a, b):
    return script.norm(a) == script.norm(b)


if __name__ == '__main__':
    unittest.main()
