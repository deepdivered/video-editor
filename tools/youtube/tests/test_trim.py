import unittest
import helpers
from youtube import trim, transcript

START = 'welcome to fireside'


def mk(spec):
    """spec: [(text, t0)] one line each (each text ends with a period/question mark or gap-separated)."""
    words = []
    for text, t0 in spec:
        t = t0
        for w in text.split():
            words.append({'w': w, 't0': t, 't1': t + 0.3, 'p': 0.9}); t += 0.4
    return words


def lines_of(spec):
    words = mk(spec)
    return words, transcript.lines(words, [])


class FakeDecide:
    def __init__(self, ans):
        self.ans, self.calls = ans, []

    def __call__(self, head, tail, cands):
        self.calls.append((head, tail, cands))
        return self.ans


class T(unittest.TestCase):
    def setUp(self):
        self.words, self.lines = lines_of([
            ('so is this on?', 0.0), ('Ready?', 8.0), ('Welcome Alex to Fireside.', 12.0),
            ('Today we talk shop.', 20.0), ('middle talk here.', 400.0), ('That is all folks.', 800.0),
            ('Thanks for watching, bye.', 810.0), ('okay did that record?', 830.0)])

    def test_start_found_cuts_chat_and_ready(self):
        cands = trim.candidates(self.lines, START, None)
        self.assertEqual(len(cands['start']), 1)
        d = FakeDecide({})
        items = trim.items(self.lines, self.words, START, None, d)
        self.assertEqual(d.calls, [])  # one start, one end candidate: no Claude call
        cut = items[0]
        self.assertEqual((cut['kind'], cut['source'], cut['status']), ('cut', 'trim', 'ok'))
        wl = self.lines[cands['start'][0] - 1]
        self.assertEqual((cut['start_word'], cut['end_word']), (0, wl['w0'] - 1))
        self.assertEqual(self.words[cut['end_word'] + 1]['w'], 'Welcome')  # ends just before "Welcome"
        self.assertEqual(cut['params'], {'t0': 0.0, 't1': round(self.words[cut['end_word'] + 1]['t0'] - 0.3, 6)})

    def test_end_cuts_after_last_goodbye_plus_1s(self):
        d = FakeDecide({})
        items = trim.items(self.lines, self.words, START, None, d)
        cut = [i for i in items if i['params'].get('t1', 0) is None][0]
        self.assertEqual(self.words[cut['start_word'] - 1]['w'], 'bye.')
        self.assertEqual(cut['end_word'], len(self.words) - 1)
        self.assertEqual(cut['params'], {'t0': round(self.words[cut['start_word'] - 1]['t1'] + 1.0, 6), 't1': None})
        self.assertEqual((cut['kind'], cut['source']), ('cut', 'trim'))

    def test_no_start_words_asks(self):
        words, lines = lines_of([('hello there.', 0.0), ('chat chat.', 10.0), ('goodbye.', 500.0)])
        items = trim.items(lines, words, START, None, FakeDecide({'start': None, 'end': None}))
        asks = [i for i in items if i['status'] == 'ask']
        self.assertEqual([a['question'] for a in asks], ['Where does the show start?'])
        self.assertEqual(asks[0]['source'], 'trim')
        self.assertFalse([i for i in items if i['status'] == 'ok' and i['params'].get('t0') == 0.0])

    def test_no_goodbye_asks(self):
        words, lines = lines_of([('Welcome to Fireside.', 2.0), ('chat chat.', 10.0), ('the end.', 500.0)])
        items = trim.items(lines, words, START, None, FakeDecide({}))
        self.assertEqual([i['question'] for i in items if i['status'] == 'ask'], ['Where does it end?'])

    def test_two_welcomes_go_to_claude(self):
        words, lines = lines_of([('Welcome to Fireside.', 1.0), ('oops redo.', 6.0),
                                 ('Welcome to Fireside.', 12.0), ('stuff.', 500.0), ('bye.', 600.0)])
        d = FakeDecide({'start': 3, 'end': 5})
        items = trim.items(lines, words, START, None, d)
        self.assertEqual(len(d.calls), 1)
        head, tail, cands = d.calls[0]
        self.assertEqual(cands['start'], [1, 3])
        self.assertEqual(cands['end'], [5])
        cut = items[0]
        self.assertEqual(cut['end_word'], lines[2]['w0'] - 1)

    def test_decide_none_asks(self):
        words, lines = lines_of([('Welcome to Fireside.', 1.0), ('Welcome to Fireside.', 12.0), ('bye.', 600.0)])
        items = trim.items(lines, words, START, None, FakeDecide({'start': None, 'end': 3}))
        self.assertEqual([i['question'] for i in items if i['status'] == 'ask'], ['Where does the show start?'])

    def test_goodbye_on_last_line_still_cuts_dead_air(self):
        words, lines = lines_of([('Welcome to Fireside.', 0.0), ('talk.', 20.0), ('catch you later.', 600.0)])
        items = trim.items(lines, words, START, 'catch you later', FakeDecide({}))
        self.assertEqual(len(items), 1)  # nothing before the start; tail cut after the last word
        c = items[0]
        last = len(words) - 1
        self.assertEqual((c['start_word'], c['end_word'], c['status']), (last, last, 'ok'))
        self.assertEqual(c['params'], {'t0': round(words[last]['t1'] + 1.0, 6), 't1': None})

    def test_end_not_after_start_asks(self):
        words, lines = lines_of([('chat see you in a sec.', 0.0), ('Welcome to Fireside.', 10.0), ('the end.', 30.0)])
        items = trim.items(lines, words, START, None, FakeDecide({}))
        self.assertEqual([(i['status'], i['question']) for i in items],
                         [('ok', ''), ('ask', 'Where does it end?')])
        self.assertEqual((items[0]['start_word'], items[0]['params']['t0']), (0, 0.0))


    def test_asks_carry_a_frame_pick(self):
        words, lines = lines_of([('hello there.', 0.0), ('chat chat.', 10.0), ('the end.', 500.0)])
        items = trim.items(lines, words, START, None, FakeDecide({}))
        start, end = [i for i in items if i['status'] == 'ask']
        total = lines[-1]['end']
        self.assertEqual(start['pick'], {'type': 'frame', 't0': 0.0, 't1': 300.0, 'side': 'start', 'no_lucky': True})
        self.assertEqual(end['pick'], {'type': 'frame', 't0': round(total - 300, 3), 't1': total, 'side': 'end',
                                       'no_lucky': True})

    def test_undecided_candidates_bound_the_pick(self):
        words, lines = lines_of([('Welcome to Fireside.', 1.0), ('Welcome to Fireside.', 12.0), ('bye.', 600.0)])
        items = trim.items(lines, words, START, None, FakeDecide({'start': None, 'end': 3}))
        ask = [i for i in items if i['status'] == 'ask'][0]
        self.assertEqual((ask['pick']['t0'], ask['pick']['t1']), (round(lines[0]['start'], 3), round(lines[1]['end'], 3)))


if __name__ == '__main__':
    unittest.main()


class LuckyTest(unittest.TestCase):
    """Lucky never asks Ed: trim takes its best guess."""

    def test_lucky_takes_last_take_when_claude_cannot_choose(self):
        words, lines = lines_of([('Welcome to Fireside.', 1.0), ('Welcome to Fireside.', 12.0), ('bye.', 600.0),
                                 ('ok bye.', 610.0)])
        items = trim.items(lines, words, START, None, FakeDecide({'start': None, 'end': None}), lucky=True)
        self.assertEqual([i['status'] for i in items], ['ok', 'ok'])
        self.assertEqual(items[0]['end_word'], lines[1]['w0'] - 1)          # cut up to the second take
        self.assertEqual(items[1]['params']['t0'], round(words[lines[3]['w1']]['t1'] + 1.0, 6))   # after the last bye

    def test_lucky_keeps_a_side_it_cannot_find(self):
        words, lines = lines_of([('hello there.', 0.0), ('chat chat.', 10.0), ('the end.', 500.0)])
        items = trim.items(lines, words, START, None, FakeDecide({}), lucky=True)
        self.assertEqual(items, [])
        self.assertEqual(trim.sides(items), set())

    def test_lucky_asks_claude_to_find_a_side_with_no_words(self):
        words, lines = lines_of([('ok ready?', 0.0), ('hi everyone and thanks for watching.', 10.0),
                                 ('body.', 300.0), ('that is our show.', 590.0), ('turn it off.', 600.0)])
        seen = []

        def find(head, tail, need):
            seen.append(sorted(need))
            return {'start': 2, 'end': 4}
        items = trim.items(lines, words, START, None, FakeDecide({}), lucky=True, find=find)
        self.assertEqual(seen, [['end', 'start']])
        self.assertEqual(trim.sides(items), {'start', 'end'})
        self.assertEqual(items[0]['end_word'], lines[1]['w0'] - 1)
        self.assertEqual(items[1]['params']['t0'], round(words[lines[3]['w1']]['t1'] + 1.0, 6))

    def test_lucky_find_answer_outside_its_window_is_ignored(self):
        words, lines = lines_of([('ok ready?', 0.0), ('body.', 400.0), ('more body.', 800.0), ('off.', 1300.0)])
        items = trim.items(lines, words, START, None, FakeDecide({}), lucky=True,
                           find=lambda h, t, need: {'start': 4, 'end': 1})
        self.assertEqual(items, [])

    def test_find_is_not_used_without_lucky(self):
        words, lines = lines_of([('hello there.', 0.0), ('the end.', 500.0)])
        called = []
        trim.items(lines, words, START, None, FakeDecide({}), find=lambda *a: called.append(a))
        self.assertEqual(called, [])

    def test_lucky_end_not_after_start_keeps_the_end(self):
        words, lines = lines_of([('chat see you in a sec.', 0.0), ('Welcome to Fireside.', 10.0), ('the end.', 30.0)])
        items = trim.items(lines, words, START, None, FakeDecide({}), lucky=True)
        self.assertEqual([i['status'] for i in items], ['ok'])
        self.assertEqual(trim.sides(items), {'start'})
