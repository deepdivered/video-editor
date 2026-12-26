import os, unittest
import helpers
from youtube import presets

OPTS = {'lucky': False, 'trim_ends': True, 'cut_silence': True}


class P(unittest.TestCase):
    def setUp(self):
        self.td = helpers.make_root()
        self.root = self.td.name

    def tearDown(self):
        self.td.cleanup()

    def test_preset_save_update_delete(self):
        self.assertEqual(presets.load(self.root), {})
        presets.save(self.root, 'Fireside', {'options': OPTS, 'start_words': 'welcome to fireside', 'end_words': None})
        self.assertEqual(presets.load(self.root)['Fireside']['start_words'], 'welcome to fireside')
        presets.save(self.root, 'Fireside', {'options': dict(OPTS, lucky=True), 'start_words': 'welcome', 'end_words': 'later'})
        got = presets.load(self.root)
        self.assertEqual(list(got), ['Fireside'])
        self.assertTrue(got['Fireside']['options']['lucky'])
        self.assertEqual(got['Fireside']['end_words'], 'later')
        presets.save(self.root, 'Other', {'options': OPTS})
        self.assertEqual(presets.load(self.root)['Other'], {'options': OPTS, 'start_words': None, 'end_words': None})
        presets.delete(self.root, 'Fireside')
        self.assertEqual(list(presets.load(self.root)), ['Other'])
        presets.delete(self.root, 'nope')  # unknown name is fine
        self.assertEqual([f for f in os.listdir(self.root) if f.endswith('.tmp')], [])

    def test_loaded_preset_is_a_copy(self):
        presets.save(self.root, 'A', {'options': dict(OPTS), 'start_words': None, 'end_words': None})
        got = presets.load(self.root)
        got['A']['options']['lucky'] = True
        got['B'] = {}
        self.assertEqual(presets.load(self.root), {'A': {'options': OPTS, 'start_words': None, 'end_words': None}})

    def test_corrupt_file_and_bad_entries(self):
        path = os.path.join(self.root, 'yt_presets.json')
        with open(path, 'w') as f:
            f.write('{not json')
        self.assertEqual(presets.load(self.root), {})
        with open(path, 'w') as f:
            f.write('{"ok": {"options": {}}, "bad": 5, "worse": [1], "noopts": {"start_words": "x"}}')
        self.assertEqual(list(presets.load(self.root)), ['ok'])
