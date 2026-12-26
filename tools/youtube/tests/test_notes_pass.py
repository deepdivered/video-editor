"""yt_notes: Claude works through Ed's notes (Task 2 of part C). Claude, the container and the network are faked."""
import json
import os
import subprocess
import unittest
from unittest import mock

import helpers  # noqa: F401
import test_steps as ts
from youtube import media, notes_pass as np, steps, steps_continue
from jobrun import claude_step

NOW = '2026-12-25T10:00:00+00:00'
WORDS = ['so', 'the', 'ocean', 'was', 'huge.', 'then', 'a', 'dog', 'barked.', 'calm', 'ending.', 'bye']


def note(nid='n1', text='fix this', target=None, t=1.0, **kw):
    n = {'id': nid, 't': t, 'word': 2, 'target': target, 'x': None, 'y': None,
         'thread': [{'at': NOW, 'text': text}], 'status': 'open', 'reply': ''}
    n.update(kw)
    return n


def item(iid, kind='text', a=2, b=3, by='claude', **kw):
    it = {'id': iid, 'kind': kind, 'start_word': a, 'end_word': b, 'params': {'text': 'old'} if kind == 'text' else {},
          'status': 'ok', 'question': '', 'by': by, 'source': 'claude'}
    it.update(kw)
    return it


def ans(nid, changes=None, status='done', reply='Done it.'):
    return {'id': nid, 'status': status, 'reply': reply, 'changes': changes or []}


def add(kind='text', a=2, b=3, **params):
    return {'do': 'add', 'kind': kind, 'start_word': a, 'end_word': b, 'params': params}


def change(iid, **params):
    return {'do': 'change', 'item': iid, 'params': params}


class Base(ts.Base):
    def setUp(self):
        super().setUp()
        self.req['kind'] = 'yt_notes'
        self.found = {}
        self.resolved = []

    def resolve(self, query, file, kind=None):
        self.resolved.append((kind, query, file))
        return self.found.get(query) or file

    def ed_with(self, notes=(), items=(), **kw):
        ed = {'words': ts.W(WORDS), 'src': {'duration': 20.0}, 'items': list(items), 'notes': list(notes),
              'deleted': [], 'options': {}, 'look': None}
        ed.update(kw)
        return ed

    def apply(self, ed, answers):
        return np.apply(ed, answers, NOW, self.resolve)

    def reread(self, ed, nid='n1', text='again'):
        n = [x for x in ed['notes'] if x['id'] == nid][0]
        n['thread'].append({'at': NOW, 'text': text})
        n['status'] = 'open'


class PendingTest(Base):
    def test_pending_needs_open_and_new_lines(self):
        d = note('n4', seen=1)
        d['thread'].append({'at': NOW, 'text': 'and also this'})
        ed = self.ed_with([note('n1'), note('n2', status='done'), note('n3', seen=1), d, note('n5', seen='x')])
        self.assertEqual([n['id'] for n in np.pending(ed)], ['n1', 'n4', 'n5'])


class ApplyTest(Base):
    def test_add_links_item_and_marks_note_done(self):
        ed = self.ed_with([note()])
        out = self.apply(ed, [ans('n1', [add(text='  Chapter one  ', place='lower third')], reply='Added the title.')])
        self.assertEqual(out, {'done': 1, 'open': 0})
        (it,) = ed['items']
        self.assertEqual((it['kind'], it['by'], it['source'], it['step'], it['note'], it['status']),
                         ('text', 'claude', 'claude', 'yt_notes', 'n1', 'ok'))
        self.assertEqual(it['params']['text'], 'Chapter one')
        self.assertEqual(it['params']['box'], steps_continue.PLACES['lower third'])
        n = ed['notes'][0]
        self.assertEqual((n['status'], n['reply'], n['seen'], n['processed_at']), ('done', 'Added the title.', 1, NOW))
        self.assertEqual(len(ed['notes']), 1)

    def test_followup_changes_linked_item_in_place(self):
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add(text='One')])])
        iid = ed['items'][0]['id']
        self.reread(ed)
        self.assertEqual(len(np.pending(ed)), 1)
        self.apply(ed, [ans('n1', [change(iid, text='Two', place='right')])])
        self.assertEqual(len(ed['items']), 1)
        self.assertEqual((ed['items'][0]['id'], ed['items'][0]['params']['text']), (iid, 'Two'))
        self.assertEqual(ed['items'][0]['params']['box'], steps_continue.PLACES['right'])
        self.assertEqual(ed['notes'][0]['seen'], 2)

    def test_item_ed_moved_is_left_and_reply_says_so(self):
        ed = self.ed_with([note()], [item('i1', note='n1', by='ed')])
        before = json.dumps(ed['items'])
        self.apply(ed, [ans('n1', [change('i1', text='New')])])
        self.assertEqual(json.dumps(ed['items']), before)
        n = ed['notes'][0]
        self.assertEqual(n['status'], 'open')
        self.assertIn('yourself', n['reply'])
        self.assertNotIn('i1', n['reply'])

    def test_target_made_by_ed_may_be_changed(self):
        ed = self.ed_with([note(target='i1')], [item('i1', by='ed')])
        self.apply(ed, [ans('n1', [change('i1', text='New')])])
        self.assertEqual((ed['items'][0]['params']['text'], ed['items'][0]['by']), ('New', 'claude'))
        self.assertNotIn('note', ed['items'][0])          # no link: it was not made for the note
        self.assertEqual(ed['notes'][0]['status'], 'done')

    def test_other_items_refused(self):
        ed = self.ed_with([note(target='i1')], [item('i1'), item('i2')])
        before = json.dumps(ed['items'])
        self.apply(ed, [ans('n1', [{'do': 'remove', 'item': 'i2'}])])
        self.reread(ed)
        self.apply(ed, [ans('n1', [change('i2', text='x')])])
        self.assertEqual(json.dumps(ed['items']), before)
        self.assertEqual(ed['notes'][0]['status'], 'open')
        self.assertEqual(ed['deleted'], [])

    def test_bad_change_rolls_back_that_note_only(self):
        ed = self.ed_with([note('n1'), note('n2', t=3.0)], [item('i9')])
        out = self.apply(ed, [ans('n1', [add(text='good'), {'do': 'remove', 'item': 'i9'}]),
                              ans('n2', [add(text='fine', a=4, b=5)])])
        self.assertEqual(out, {'done': 1, 'open': 1})
        self.assertEqual([(i['id'], i['note']) for i in ed['items'] if 'note' in i], [('i10', 'n2')])   # i10: n1's add was not kept
        self.assertIn('i9', [i['id'] for i in ed['items']])
        self.assertEqual([n['status'] for n in ed['notes']], ['open', 'done'])
        self.assertEqual(ed['notes'][0]['seen'], 1)     # read, so it is not asked again until Ed writes more

    def test_missing_file_leaves_note_open_without_ask_item(self):
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add('broll', query='ocean waves')])])
        self.assertEqual(ed['items'], [])
        self.assertEqual(ed['notes'][0]['status'], 'open')
        self.assertIn('ocean waves', ed['notes'][0]['reply'])
        self.assertEqual(self.resolved, [('broll', 'ocean waves', None)])
        for params in ({}, {'text': '   '}):
            ed = self.ed_with([note()])
            self.apply(ed, [ans('n1', [add('text', **params)])])
            self.assertEqual((ed['items'], ed['notes'][0]['status']), ([], 'open'))
            self.assertIn('text', ed['notes'][0]['reply'])

    def test_files_found_in_library(self):
        self.lib_file('broll/ocean/wave.mp4')
        self.lib_file('photos/dog.png')
        self.found['ocean waves'] = 'broll/ocean/wave.mp4'
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add('broll', query='ocean waves', place='left'),
                                   add('picture', 4, 5, file='photos/dog.png', layer='behind')])])
        b, p = ed['items']
        self.assertEqual(b['params'], {'file': '/videos/library/broll/ocean/wave.mp4', 'box': steps_continue.PLACES['left']})
        self.assertEqual(p['params'], {'file': '/videos/library/photos/dog.png', 'layer': 'behind'})
        self.assertEqual(ed['notes'][0]['status'], 'done')

    def test_remove_records_deleted(self):
        ed = self.ed_with([note(target='i1')], [item('i1', 'cut', 4, 5)])
        self.apply(ed, [ans('n1', [{'do': 'remove', 'item': 'i1'}])])
        self.assertEqual(ed['items'], [])
        self.assertEqual(ed['deleted'], [{'kind': 'cut', 'start_word': 4, 'end_word': 5}])
        self.assertEqual(ed['notes'][0]['status'], 'done')

    def test_cut_again_after_ed_deleted_it(self):
        ed = self.ed_with([note()], deleted=[{'kind': 'cut', 'start_word': 4, 'end_word': 5}])
        self.apply(ed, [ans('n1', [add('cut', 4, 5)])])
        self.assertEqual([(i['kind'], i['start_word'], i['end_word']) for i in ed['items']], [('cut', 4, 5)])
        self.assertEqual(ed['deleted'], [])

    def test_two_notes_same_item_in_order(self):
        def two():
            return self.ed_with([note('n1', target='i1'), note('n2', 'also', target='i1', t=2.0)], [item('i1')])
        ed = two()
        self.apply(ed, [ans('n2', [change('i1', text='second')]), ans('n1', [change('i1', text='first')])])
        self.assertEqual(ed['items'][0]['params']['text'], 'second')    # note order, not answer order
        ed = two()
        self.apply(ed, [ans('n1', [{'do': 'remove', 'item': 'i1'}]), ans('n2', [change('i1', text='x')])])
        self.assertEqual([n['status'] for n in ed['notes']], ['done', 'open'])   # the second sees it gone
        self.assertEqual(ed['items'], [])

    def test_note_target_gone(self):
        ed = self.ed_with([note(target='i1')], [item('i2')])
        self.apply(ed, [ans('n1', [change('i1', text='x')])])
        self.assertEqual(ed['notes'][0]['status'], 'open')
        self.assertIn('any more', ed['notes'][0]['reply'])
        self.assertEqual(ed['items'][0]['params'], {'text': 'old'})
        view = np.batch_item(ed, ed['notes'][0], None)
        self.assertEqual((view['target'], view['target_gone']), (None, True))
        self.reread(ed)
        self.apply(ed, [ans('n1', [add(text='new')])])      # an answer with its own item still works
        self.assertEqual((len(ed['items']), ed['notes'][0]['status']), (2, 'done'))

    def test_change_drops_time_override(self):
        it = item('i1', a=2, b=4, params={'text': 'x', 't0': 1.1, 't1': 2.2})
        ed = self.ed_with([note(target='i1')], [it])
        self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'start_word': 3}])])
        it = ed['items'][0]
        self.assertEqual((it['start_word'], it['params']), (3, {'text': 'x', 't1': 2.2}))
        self.reread(ed)
        self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'end_word': 6}])])
        it = ed['items'][0]
        self.assertEqual((it['end_word'], it['params']), (6, {'text': 'x'}))
        self.reread(ed)
        self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'end_word': 6}])])   # not moved: nothing dropped
        self.assertEqual(ed['notes'][0]['status'], 'done')

    def test_answers_that_do_not_fit_leave_that_note_open_and_the_others_apply(self):
        pic = item('i1', 'picture', 7, 8, params={'file': '/videos/library/photos/a.png'})
        self.lib_file('photos/a.png')
        bad = [add(a=40, b=41, text='x'),                                # past the last word
               add('video', text='x'),                                   # a kind the page does not know
               add('text', 3, 2, text='x'),                              # backwards
               add('text', 1.5, 2, text='x'),
               add('text', text='x', box={'x': 0.9, 'y': 0.9, 'w': 0.5, 'h': 0.5}),
               add('text', text='x', color='red'),                       # a setting it does not have
               add('picture', file='/etc/passwd'), add('picture', file='photos/../../x.png'),
               add('picture', file='photos/missing.png'),
               {'do': 'change', 'item': 'nope', 'params': {'text': 'x'}},
               {'do': 'change', 'item': 'i1', 'params': {'file': '/videos/library/photos/../../etc/x.png'}},
               {'do': 'zap'}, {'do': 'change', 'item': 'i1'}]
        for c in bad:
            ed = self.ed_with([note('n1', target='i1'), note('n2', t=2.0)], [dict(pic)])
            out = self.apply(ed, [ans('n1', [c]), ans('n2', [add(text='fine', a=4, b=5)])])
            self.assertEqual(out, {'done': 1, 'open': 1}, c)
            self.assertEqual(ed['notes'][0]['status'], 'open', c)
            self.assertTrue(ed['notes'][0]['reply'], c)
            self.assertEqual([(i['kind'], i.get('note')) for i in ed['items']], [('picture', None), ('text', 'n2')], c)
            self.assertEqual(ed['items'][0]['params'], pic['params'], c)

    def test_text_is_stripped_and_boxes_must_be_fractions(self):
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add(text='\n Hi \n', box={'x': 0.1, 'y': 0.2, 'w': 0.5, 'h': 0.25})])])
        self.assertEqual(ed['items'][0]['params'], {'text': 'Hi', 'box': {'x': 0.1, 'y': 0.2, 'w': 0.5, 'h': 0.25}})
        for box in ({'x': 0.1, 'y': 0.2, 'w': 0, 'h': 0.2}, {'x': 'a', 'y': 0, 'w': 1, 'h': 1}, {'x': 0, 'y': 0, 'w': 2, 'h': 1}, 3):
            e2 = self.ed_with([note()])
            self.apply(e2, [ans('n1', [add(text='Hi', box=box)])])
            self.assertEqual((e2['items'], e2['notes'][0]['status']), ([], 'open'), box)

    def test_ids_never_reused_when_the_pass_adds_after_a_delete(self):
        ed = self.ed_with([note()], [item('i1'), item('i2')], last_ids={'i': 2})
        ed['items'].pop()          # Ed deleted the newest item
        self.apply(ed, [ans('n1', [add(text='new')])])
        self.assertEqual(ed['items'][-1]['id'], 'i3')
        self.assertEqual(ed['last_ids']['i'], 3)

    def test_a_cut_may_not_leave_an_item_with_no_words(self):
        pic = item('i1', 'picture', 3, 4, params={'file': '/videos/library/photos/a.png'}, note='n9')
        ed = self.ed_with([note('n1')], [pic])
        self.apply(ed, [ans('n1', [add('cut', 3, 4)])])
        self.assertEqual((len(ed['items']), ed['notes'][0]['status'], pic['status']), (1, 'open', 'ok'))
        self.assertIn('is inside that part. Delete or move it first, then reply here.', ed['notes'][0]['reply'])
        self.assertNotIn('word', ed['notes'][0]['reply'])

    def test_same_item_for_the_same_note_is_not_added_twice(self):
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add(text='One')])])
        self.reread(ed)
        self.apply(ed, [ans('n1', [add(text='One')])])
        self.assertEqual(len(ed['items']), 1)
        self.assertEqual(ed['notes'][0]['seen'], 2)

    def test_open_answer_keeps_note_open_and_done_needs_no_changes(self):
        ed = self.ed_with([note('n1'), note('n2', t=2.0)])
        out = self.apply(ed, [ans('n1', status='open', reply='Which picture do you mean?'),
                              ans('n2', reply='Yes, that is already in.')])
        self.assertEqual(out, {'done': 1, 'open': 1})
        self.assertEqual([(n['status'], n['reply']) for n in ed['notes']],
                         [('open', 'Which picture do you mean?'), ('done', 'Yes, that is already in.')])
        self.assertEqual(ed['items'], [])

    def test_seen_is_what_claude_read_and_a_grown_thread_stays_pending(self):
        ed = self.ed_with([note('n1'), note('n2', t=2.0)])
        ed['notes'][0]['thread'].append({'at': NOW, 'text': 'one more'})      # Ed wrote while Claude worked
        out = np.apply(ed, [ans('n1', [add(text='A')], reply='Did A.'), ans('n2', [add(text='B', a=5, b=6)])],
                       NOW, self.resolve, read={'n1': 1, 'n2': 1})
        self.assertEqual(len(ed['items']), 2)                                  # the changes still apply
        n1, n2 = ed['notes']
        self.assertEqual((n1['status'], n1['seen'], n1['reply']), ('open', 1, 'Did A.'))
        self.assertEqual((n2['status'], n2['seen']), ('done', 1))
        self.assertEqual([n['id'] for n in np.pending(ed)], ['n1'])
        self.assertEqual(out, {'done': 1, 'open': 1})

    def test_long_reply_is_cut_not_rejected(self):
        self.assertEqual(np.check_answer(ans('n1', reply='x' * 900)), [])
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', reply='word ' * 200)])
        self.assertEqual((ed['notes'][0]['status'], len(ed['notes'][0]['reply'])), ('done', 300))

    def test_unexpected_shapes_leave_only_that_note_open_with_plain_reply(self):
        ed = self.ed_with([note('n1'), note('n2', t=2.0)])
        odd = [{'do': 'add', 'kind': 'text', 'start_word': 1, 'end_word': 2, 'params': {'text': 5}},
               {'do': 'add', 'kind': ['x'], 'start_word': 1, 'end_word': 2},
               {'do': 'change', 'item': ['i1'], 'params': {}},
               {'do': 'add', 'kind': 'text', 'start_word': 1, 'end_word': 2, 'params': {'text': 'a', 'place': {}}},
               'junk', None]
        for c in odd:
            e = self.ed_with([note('n1'), note('n2', t=2.0)], [item('i1')])
            self.apply(e, [ans('n1', [c]), {'id': ['x'], 'status': 'done'}, ans('n2', [add(text='ok', a=6, b=7)])])
            self.assertEqual([n['status'] for n in e['notes']], ['open', 'done'], c)
            r = e['notes'][0]['reply']
            self.assertTrue(r and 'Error' not in r and 'object' not in r and '[' not in r, (c, r))

    def test_open_answer_makes_no_changes(self):
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add(text='x')], status='open', reply='Which one?')])
        self.assertEqual((ed['items'], ed['notes'][0]['reply']), ([], 'Which one?'))

    def test_change_keeps_a_file_ed_picked_outside_the_library(self):
        pic = item('i1', 'picture', params={'file': '/videos/in/pics/mine #1.png'}, by='ed')
        ed = self.ed_with([note(target='i1')], [pic])
        self.apply(ed, [ans('n1', [change('i1', place='right')])])
        self.assertEqual(ed['notes'][0]['status'], 'done')
        self.assertEqual(ed['items'][0]['params']['file'], '/videos/in/pics/mine #1.png')
        self.assertEqual(ed['items'][0]['params']['box'], steps_continue.PLACES['right'])
        ask = item('i2', 'picture', params={'file': '/videos/in/pics/mine.png'}, by='ed', status='ask', question='?')
        ed = self.ed_with([note(target='i2')], [ask])
        self.apply(ed, [ans('n1', [change('i2', place='left')])])
        self.assertEqual(ed['items'][0]['status'], 'ok')              # the file is there already: the ask is answered

    def test_one_list_of_file_types(self):
        from youtube import mediarules
        self.assertEqual(np.FILE_TYPES['picture'], mediarules.KINDS['picture'])
        self.assertEqual(np.FILE_TYPES['broll'], mediarules.KINDS['video'])
        self.assertEqual(np.FILE_TYPES['sound'], mediarules.KINDS['audio'])
        for e in ('.gif', '.aac'):
            self.assertTrue(any(e in v for v in mediarules.KINDS.values()))

    def test_file_must_fit_the_kind(self):
        for rel in ('photos/a.png', 'broll/a.mp4', 'sounds/a.mp3', 'music/a.mp3', 'photos/clip.mp4', 'broll/x.txt'):
            self.lib_file(rel)
        self.found.update(boom='sounds/a.mp3', wave='photos/a.png', odd='broll/x.txt')
        bad = [add('picture', file='broll/a.mp4'), add('picture', file='photos/clip.mp4'),
               add('sound', file='music/a.mp3'), add('music', file='sounds/a.mp3'),
               add('broll', query='wave'), add('broll', query='odd'), add('sound', query='wave'),
               add('picture', file='sounds/a.mp3')]
        for c in bad:
            ed = self.ed_with([note()])
            self.apply(ed, [ans('n1', [c])])
            self.assertEqual((ed['items'], ed['notes'][0]['status']), ([], 'open'), c)
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add('picture', file='photos/a.png'), add('broll', 3, 4, file='broll/a.mp4'),
                                   add('sound', 5, 5, query='boom'), add('music', 0, 9, file='music/a.mp3')])])
        self.assertEqual((len(ed['items']), ed['notes'][0]['status'], ed['notes'][0]['reply']), (4, 'done', 'Done it.'))

    def test_place_and_box_win_in_any_key_order(self):
        import itertools
        right, mine = steps_continue.PLACES['right'], {'x': 0.1, 'y': 0.2, 'w': 0.5, 'h': 0.25}
        old = {'x': 0.3, 'y': 0.3, 'w': 0.3, 'h': 0.3}
        full = {'x': 0.05, 'y': 0.05, 'w': 0.9, 'h': 0.9}      # full on a text
        cases = [({'place': 'right', 'box': None}, right), ({'place': 'full', 'box': None}, full),
                 ({'place': 'right', 'box': mine}, mine), ({'place': 'full'}, full), ({'box': None}, None),
                 ({'place': ' Right '}, right), ({'box': mine}, mine)]
        for given, want in cases:
            for keys in itertools.permutations(given):
                g = {k: given[k] for k in keys}
                ed = self.ed_with([note(target='i1')], [item('i1', params={'text': 'x', 'box': dict(old)})])
                self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'params': dict(g, text='Samuel Green')}])])
                self.assertEqual(ed['notes'][0]['status'], 'done', g)
                self.assertEqual(ed['items'][0]['params'].get('box'), want, g)
                ed = self.ed_with([note()])
                self.apply(ed, [ans('n1', [add(text='Hi', **g)])])
                self.assertEqual(ed['items'][0]['params'].get('box'), want, g)
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add(text='Hi', place='nowhere', box=mine)])])
        self.assertEqual(ed['notes'][0]['status'], 'open')

    def test_never_touches_words_options_look(self):
        ed = self.ed_with([note()])
        snap = json.dumps([ed['words'], ed['options'], ed['look']])
        self.apply(ed, [ans('n1', [add(text='x')])])
        self.assertEqual(json.dumps([ed['words'], ed['options'], ed['look']]), snap)


class ReviewFixesTest(Base):
    def test_moving_an_asking_item_to_new_words_clears_the_ask_when_complete(self):
        it = item('i1', 'text', 2, 3, params={'text': 'Hi'}, status='ask', question='Right words?',
                  pick={'gallery': 'g1', 'applied': False})
        ed = self.ed_with([note(target='i1')], [it])
        self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'start_word': 5, 'end_word': 6}])])
        it = ed['items'][0]
        self.assertEqual((it['status'], it['question'], it['pick']['applied'], it['start_word']), ('ok', '', True, 5))
        cut = item('i2', 'cut', 2, 3, status='ask', question='?')
        ed = self.ed_with([note(target='i2')], [cut])
        self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i2', 'start_word': 5, 'end_word': 6}])])
        self.assertEqual(ed['items'][0]['status'], 'ok')

    def test_an_incomplete_asking_item_stays_asking_when_moved(self):
        it = item('i1', 'text', 2, 3, params={}, status='ask', question='What text?')
        ed = self.ed_with([note(target='i1')], [it])
        self.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'start_word': 5, 'end_word': 6}])])
        self.assertEqual((ed['notes'][0]['status'], ed['items'][0]['status']), ('done', 'ask'))     # moved, but the text is still missing: it keeps asking

    def test_picks_of_answered_or_removed_asks_are_reported(self):
        a = item('i1', 'text', 2, 3, params={'text': 'Hi'}, status='ask', question='?', pick={'gallery': 'g1'})
        b = item('i2', 'text', 4, 5, params={'text': 'Yo'}, status='ask', question='?', pick={'gallery': 'g2'})
        c = item('i3', 'text', 6, 7, params={'text': 'Yo'}, status='ask', question='?', pick={'gallery': 'g3'})
        ed = self.ed_with([note(target='i1'), note('n2', target='i2')], [a, b, c])
        picks = []
        np.apply(ed, [ans('n1', [{'do': 'change', 'item': 'i1', 'start_word': 8, 'end_word': 9}]),
                      ans('n2', [{'do': 'remove', 'item': 'i2'}])], NOW, self.resolve, None, picks)
        self.assertEqual(sorted(picks), ['g1', 'g2'])

    def test_apply_cuts_only_runs_when_a_note_changed_something(self):
        ed = self.ed_with([note()])
        with mock.patch.object(steps, 'apply_cuts') as ac:
            self.apply(ed, [ans('n1', [], reply='It is a dog.')])
            self.assertFalse(any(c.args[0] is ed for c in ac.call_args_list))      # (the flips check uses a copy)
            ed = self.ed_with([note()])
            self.apply(ed, [ans('n1', [add(text='Hi')])])
            self.assertTrue(any(c.args[0] is ed for c in ac.call_args_list))

    def test_refusal_texts_have_a_next_step_and_no_word_numbers(self):
        ed = self.ed_with([note()])
        self.apply(ed, [ans('n1', [add(text='Hi', a=90, b=99)])])
        r = ed['notes'][0]['reply']
        self.assertIn('reply here', r)
        self.assertNotRegex(r, r'\d')


class CheckTest(Base):
    def test_check_answer_shapes(self):
        ok = ans('n1', [add(), change('i1'), {'do': 'remove', 'item': 'i1'}])
        self.assertEqual(np.check_answer(ok), [])
        self.assertEqual(np.check_answer(ans('n1', status='open')), [])
        self.assertEqual(np.check_answer(dict(ok, status='maybe')), ['status must be done or open'])
        self.assertTrue(np.check_answer(dict(ok, reply='')))
        self.assertTrue(np.check_answer({'id': 'n1', 'status': 'done', 'reply': 'ok'}))          # changes missing
        for bad in ([{'do': 'zap'}], ['x'], [{'do': 'add'}], [{'do': 'remove'}], [{'do': 'change', 'item': 'i1', 'params': 3}]):
            self.assertTrue(np.check_answer(dict(ok, changes=bad)), bad)
        self.assertIs(claude_step.ANSWER_CHECKS[np.PROMPT], np.check_answer)
        self.assertEqual(claude_step.ANSWER_CHECKS['notes'].__name__, '_check_note')   # the movie notes check is not replaced

    def test_prompt_fills(self):
        text = claude_step.fill(np.PROMPT, {k: 'X' for k in ('batch_file', 'batch_ids', 'words_file', 'library_file', 'scratch', 'out_file')})
        self.assertIn('new_from', text)
        self.assertIn('target_gone', text)


class BatchTest(Base):
    def test_batch_item_view(self):
        words = ts.W(WORDS) + ts.W(['far'], t0=100.0)
        it = item('i1', 'text', 2, 4, params={'text': 'x', 't0': 1.2, 't1': 1.7}, note='n1')
        locked = item('i2', 'text', 5, 6, by='ed', note='n1')
        ed = self.ed_with([note(target='i3', x=0.4, y=0.5, seen=1, reply='did it')],
                          [it, locked, item('i3', 'cut', 7, 7), item('i4', 'text', 8, 8)], words=words)
        ed['notes'][0]['thread'].append({'at': NOW, 'text': 'more'})
        v = np.batch_item(ed, ed['notes'][0], '/s/still.jpg')
        self.assertEqual((v['id'], v['at'], v['thread'], v['new_from'], v['last_reply']),
                         ('n1', 1.0, ['fix this', 'more'], 1, 'did it'))
        self.assertEqual(v['target']['id'], 'i3')
        self.assertEqual([(m['id'], m['locked']) for m in v['made']], [('i1', False), ('i2', True)])
        self.assertEqual((v['made'][0]['t0'], v['made'][0]['t1']), (1.2, 1.7))     # the renderer's times, not the words'
        self.assertEqual(v['made'][0]['said'], 'ocean was')
        self.assertEqual(v['point'], {'x': 0.4, 'y': 0.5})
        self.assertEqual(v['still'], '/s/still.jpg')
        self.assertEqual(v['near'][0], [0, 'so', 0.0])
        self.assertNotIn('far', [n[1] for n in v['near']])
        self.assertIsNone(np.batch_item(self.ed_with([note()]), note(), None)['point'])

    def test_grab_still_uses_the_container_with_a_timeout(self):
        work = os.path.join(self._tmp.name, 'work')
        calls = []

        def fake(argv, timeout=None):
            calls.append((argv, timeout))
            out = argv[-1].replace('/work', work, 1)
            open(out, 'w').close()
            return mock.Mock(returncode=0, stdout='', stderr='')
        ed = self.ed_with([note(x=0.5, y=0.5)], source='test.mp4')
        n = ed['notes'][0]
        pd = os.path.join(work, 'proj')
        with mock.patch.object(steps, '_exec', fake), mock.patch.object(claude_step, 'DEFAULT_WORK', work), \
                mock.patch.dict(os.environ, {'JOB_WORK_HOST': work}):
            got = np.grab_still(pd, ed, n)
            self.assertTrue(got and got.endswith('.jpg') and os.path.isfile(got))
            argv, timeout = calls[0]
            self.assertTrue(timeout and 'scale=960:-2' in argv and '/videos/in/youtube/test.mp4' in argv)
            self.assertIsNone(np.grab_still(pd, ed, dict(n, x=None)))           # no pointer, no still
            with mock.patch.object(steps, '_exec', lambda argv, timeout=None: mock.Mock(returncode=1, stderr='no')):
                self.assertIsNone(np.grab_still(pd, ed, n))                      # a failed grab: the note goes on

            def slow(argv, timeout=None):
                raise subprocess.TimeoutExpired(argv, timeout)
            with mock.patch.object(steps, '_exec', slow):
                self.assertIsNone(np.grab_still(pd, ed, n))


class RunTest(Base):
    def test_run_asks_claude_nothing_when_no_pending_notes(self):
        self.set_ed(words=ts.W(WORDS), notes=[note(status='done'), note('n2', seen=1)])
        with mock.patch.object(claude_step, 'ask', side_effect=AssertionError('no Claude call')):
            out = np.run(self.projdir, self.req)
        self.assertEqual((out['ok'], out['done'], out['open']), (True, 0, 0))

    def test_run_does_not_resolve_for_open_answers_and_strips_the_same_way(self):
        self.lib_file('broll/ocean/wave.mp4')
        self.set_ed(words=ts.W(WORDS), src={'duration': 20.0}, notes=[note('n1'), note('n2', t=3.0)])
        got = []

        def answer(it):
            if it['id'] == 'n1':
                return ans('n1', [add('broll', 5, 6, query='  ocean ')], status='open', reply='Which?')
            return ans('n2', [add('broll', 5, 6, query=' ocean  ', file='  ')])

        def resolve(kind, pick, mode, notes):
            got.append((kind, pick))
            return 'broll/ocean/wave.mp4'
        with mock.patch.object(claude_step, 'ask', ts.fake_codes_ask(answer)), mock.patch.object(media, 'resolve', resolve):
            out = np.run(self.projdir, self.req)
        self.assertEqual(got, [('broll', {'query': 'ocean', 'file': None})])
        self.assertEqual((out['done'], out['open']), (1, 1))
        self.assertEqual(len(self.ed()['items']), 1)

    def test_run_notes_written_while_claude_worked_stay_pending(self):
        self.set_ed(words=ts.W(WORDS), src={'duration': 20.0}, notes=[note('n1')])

        def ask(prompt, inputs, out_file, timeout=1800, projdir=None, tools=None):
            ed = self.ed()
            ed['notes'][0]['thread'].append({'at': NOW, 'text': 'wait, bigger'})
            steps.edit.save(self.root, self.slug, ed, ed['rev'])
            return ts.fake_codes_ask(lambda it: ans('n1', [add(text='Hi')]))(prompt, inputs, out_file, timeout, projdir, tools)
        with mock.patch.object(claude_step, 'ask', ask):
            np.run(self.projdir, self.req)
        n = self.ed()['notes'][0]
        self.assertEqual((n['status'], n['seen'], len(self.ed()['items'])), ('open', 1, 1))
        self.assertEqual(len(np.pending(self.ed())), 1)

    def test_run_applies_answers_and_finds_files_before_saving(self):
        self.lib_file('broll/ocean/wave.mp4')
        self.set_ed(words=ts.W(WORDS), src={'duration': 20.0}, notes=[note('n1'), note('n2', t=3.0)])
        seen = {}

        def answer(it):
            seen[it['id']] = it
            if it['id'] == 'n1':
                return ans('n1', [add(text='Hello'), add('broll', 5, 6, query='ocean')])
            return ans('n2', status='open', reply='Which dog?')
        order = []
        real_update = steps.update

        def update(*a, **k):
            order.append('update')
            return real_update(*a, **k)

        def resolve(kind, pick, mode, notes):
            order.append('resolve')
            self.assertEqual((kind, pick, mode), ('broll', {'query': 'ocean', 'file': None}, 'both'))
            return 'broll/ocean/wave.mp4'
        with mock.patch.object(claude_step, 'ask', ts.fake_codes_ask(answer)), \
                mock.patch.object(media, 'resolve', resolve), mock.patch.object(steps, 'update', update):
            out = np.run(self.projdir, self.req)
        self.assertEqual(order, ['resolve', 'update'])
        self.assertEqual((out['ok'], out['done'], out['open']), (True, 1, 1))
        ed = self.ed()
        self.assertEqual([(i['kind'], i['note']) for i in ed['items']], [('text', 'n1'), ('broll', 'n1')])
        self.assertEqual([(n['status'], n['seen']) for n in ed['notes']], [('done', 1), ('open', 1)])
        self.assertEqual(ed['notes'][1]['reply'], 'Which dog?')
        self.assertEqual(sorted(seen), ['n1', 'n2'])
        with open(os.path.join(self.projdir, 'scratch', 'yt-notes-words.tsv')) as f:
            self.assertEqual(f.readline(), '0\tso\t0.00\n')



class NoteStateTest(unittest.TestCase):
    def test_states(self):
        th = [{"at": "x", "text": "a"}]
        f = np.note_state
        self.assertEqual(f({"status": "open", "thread": th}), "new")
        self.assertEqual(f({"status": "open", "thread": th, "seen": 1, "reply": "Which?"}), "needs you")
        self.assertEqual(f({"status": "open", "thread": th + th, "seen": 1, "reply": "Which?"}), "new")
        self.assertEqual(f({"status": "open", "thread": th, "seen": 1}), "open")
        self.assertEqual(f({"status": "done", "thread": th, "seen": 1, "reply": "Done."}), "done")
        self.assertEqual([n["id"] for n in np.needing_you(
            {"notes": [{"id": "a", "status": "open", "thread": th, "seen": 1, "reply": "?"}, {"id": "b", "status": "open", "thread": th}]})], ["a"])


if __name__ == '__main__':
    unittest.main()

