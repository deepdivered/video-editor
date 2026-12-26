import json, os, unittest
import helpers
from youtube import edit


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = helpers.make_root(); self.root = self.tmp.name
    def tearDown(self): self.tmp.cleanup()

    def test_new_project_files(self):
        slug = edit.new_project(self.root, 'My Video', 'my.mp4', {'cut_silence': True})
        self.assertEqual(slug, 'my-video')
        with open(os.path.join(self.root, slug, 'project.json')) as f: p = json.load(f)
        self.assertEqual(p, {'kind': 'youtube', 'title': 'My Video', 'slug': slug, 'rev': 1, 'marks': [],
                             'source': {'file': '/videos/in/youtube/my.mp4'},
                             'job': {'state': 'new', 'step': '', 'log': [], 'needs': []}})
        ed = edit.load(self.root, slug)
        self.assertEqual(ed, {'title': 'My Video', 'source': 'my.mp4', 'options': {'cut_silence': True},
                              'script': None, 'rev': 1, 'words': [], 'lines': [], 'items': [],
                              'deleted': [], 'look': None})

    def test_slug_suffix(self):
        a = edit.new_project(self.root, 'Same', 'a.mp4', {})
        b = edit.new_project(self.root, 'Same', 'b.mp4', {})
        self.assertEqual((a, b), ('same', 'same-2'))

    def test_save_stale_rev(self):
        slug = edit.new_project(self.root, 'X', 'x.mp4', {})
        ed = edit.load(self.root, slug)
        rev = edit.save(self.root, slug, ed, 1)
        self.assertEqual(rev, 2)
        self.assertEqual(edit.load(self.root, slug)['rev'], 2)
        with self.assertRaises(edit.StaleRev):
            edit.save(self.root, slug, ed, 1)
        self.assertEqual(os.listdir(os.path.join(self.root, slug)).count('edit.json'), 1)
        self.assertFalse([n for n in os.listdir(os.path.join(self.root, slug)) if n.endswith('.tmp')])

    def test_add_item_bad_kind(self):
        ed = {'items': [], 'deleted': []}
        with self.assertRaises(ValueError):
            edit.add_item(ed, 'nope', 0, 1)
        self.assertEqual(ed['items'], [])

    def test_add_item_defaults_and_ids(self):
        ed = {'items': [], 'deleted': []}
        a = edit.add_item(ed, 'cut', 2, 3, source='silence')
        b = edit.add_item(ed, 'mute', 5, 5, by='ed', source='ed', params={'x': 1})
        self.assertNotEqual(a['id'], b['id'])
        self.assertEqual((a['status'], a['by'], a['params'], a['question']), ('ok', 'claude', {}, ''))
        self.assertEqual((b['by'], b['params']), ('ed', {'x': 1}))
        self.assertEqual(ed['items'], [a, b])
        with self.assertRaises(ValueError):
            edit.add_item(ed, 'cut', 1, 1, status='maybe')

    def test_deleted_span_never_readded(self):
        ed = {'items': [], 'deleted': [{'kind': 'cut', 'start_word': 4, 'end_word': 6}]}
        self.assertIsNone(edit.add_item(ed, 'cut', 4, 6))
        self.assertEqual(ed['items'], [])
        self.assertIsNotNone(edit.add_item(ed, 'mute', 4, 6))  # other kind is fine
        self.assertIsNotNone(edit.add_item(ed, 'cut', 4, 7))   # different span is fine

    def test_helper_make_project(self):
        slug = helpers.make_project(self.root, ['hi', 'there'])
        ed = edit.load(self.root, slug)
        self.assertEqual([w['w'] for w in ed['words']], ['hi', 'there'])
        self.assertEqual(ed['rev'], 2)

    def test_deleted_newest_item_id_is_not_reused(self):
        ed = {'items': [], 'deleted': []}
        a = edit.add_item(ed, 'cut', 0, 1)
        b = edit.add_item(ed, 'cut', 2, 3)
        ed['items'].remove(b)
        c = edit.add_item(ed, 'cut', 4, 5)
        self.assertEqual((a['id'], b['id'], c['id']), ('i1', 'i2', 'i3'))
        self.assertEqual(ed['last_ids']['i'], 3)

    def test_note_id_not_reused_after_delete(self):
        ed = {'notes': [{'id': 'n1'}, {'id': 'n2'}]}
        self.assertEqual(edit.next_id(ed, 'n'), 'n3')
        ed['notes'].pop()
        ed['notes'].pop()
        self.assertEqual(edit.next_id(ed, 'n'), 'n4')
        self.assertEqual(edit.next_id({'items': [{'id': 'i7'}]}, 'i'), 'i8')
        with self.assertRaises(ValueError):
            edit.next_id(ed, 'x')

    def test_restore_then_add_gives_new_id(self):
        ed = {'items': [], 'deleted': []}
        a = edit.add_item(ed, 'cut', 0, 1)
        ed['items'].remove(a)
        edit.add_item(ed, 'cut', 2, 3, id='i9')      # an id that comes back raises the mark
        self.assertEqual(ed['last_ids']['i'], 9)
        edit.keep_id(ed, 'i', 'i2')                   # a lower id never lowers it
        self.assertEqual(ed['last_ids']['i'], 9)
        self.assertEqual(edit.add_item(ed, 'cut', 6, 7)['id'], 'i10')

    def test_old_project_without_last_ids(self):
        ed = {'items': [{'id': 'i4'}, {'id': 'x'}], 'deleted': [], 'notes': [{'id': 'n2'}]}
        self.assertEqual(edit.add_item(ed, 'cut', 0, 1)['id'], 'i5')
        self.assertEqual(edit.next_id(ed, 'n'), 'n3')
        ed['last_ids'] = {'i': True}                  # junk mark is ignored
        self.assertEqual(edit.next_id(ed, 'i'), 'i6')


if __name__ == '__main__':
    unittest.main()
