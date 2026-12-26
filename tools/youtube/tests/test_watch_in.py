"""Drop folder watcher (Task 7): a recording shows on the pre-run page once its size is stable for 60 s."""
import json
import os
import tempfile
import unittest

import helpers  # noqa: F401  (puts tools/ and marker/ on sys.path)
from youtube import edit, watch_in


class WatchIn(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.drop = os.path.join(self.td.name, 'in', 'youtube')
        self.root = os.path.join(self.td.name, 'projects')
        os.makedirs(self.drop)
        os.makedirs(self.root)
        self.state = os.path.join(self.root, 'yt_drop_state.json')

    def tearDown(self):
        self.td.cleanup()

    def put(self, name, data=b'x' * 10):
        p = os.path.join(self.drop, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'ab') as f:
            f.write(data)
        return p

    def scan(self, now):
        return watch_in.scan(self.drop, self.root, self.state, now)

    def projects(self):
        return sorted(n for n in os.listdir(self.root) if os.path.isfile(os.path.join(self.root, n, 'project.json')))

    def test_unstable_file_waits(self):
        self.put('talk.mp4')
        self.assertEqual(self.scan(1000), [])
        self.assertEqual(self.scan(1030), [])
        self.put('talk.mp4', b'more')          # still copying: the size changed
        self.assertEqual(self.scan(1070), [])   # 70 s after first seen, but only 0 s since the change
        self.assertEqual(self.scan(1129), [])
        self.assertEqual(self.projects(), [])
        got = self.scan(1130)
        self.assertEqual(len(got), 1)

    def test_stable_file_listed_once(self):
        self.put('My Talk.mp4')
        self.assertEqual(self.scan(1000), [])
        got = self.scan(1060)
        self.assertEqual(got, ['my-talk'])
        self.assertEqual(self.scan(1200), [])
        self.assertEqual(self.scan(5000), [])
        self.assertEqual(self.projects(), ['my-talk'])
        with open(os.path.join(self.root, 'my-talk', 'project.json')) as f:
            P = json.load(f)
        self.assertEqual((P['kind'], P['job']['state'], P['title']), ('youtube', 'new', 'My Talk'))
        ed = edit.load(self.root, 'my-talk')
        self.assertEqual(ed['source'], 'My Talk.mp4')
        self.assertFalse(os.path.isdir(os.path.join(self.root, 'queue')))   # no job starts by itself

    def test_folder_is_one_recording_with_clips_in_name_order(self):
        self.put('Ep 3/b part.mp4')
        self.put('Ep 3/a part.MOV')
        self.put('Ep 3/notes.txt')
        self.scan(1000)
        self.assertEqual(self.scan(1061), ['ep-3'])
        ed = edit.load(self.root, 'ep-3')
        self.assertEqual((ed['title'], ed['source'], ed['clips']), ('Ep 3', 'Ep 3', ['a part.MOV', 'b part.mp4']))
        self.put('Ep 3/c part.mp4')            # a clip added later is not a second recording
        self.assertEqual(self.scan(1200), [])
        self.assertEqual(self.scan(1400), [])
        self.assertEqual(self.projects(), ['ep-3'])
        self.assertEqual(edit.load(self.root, 'ep-3')['clips'], ['a part.MOV', 'b part.mp4', 'c part.mp4'])

    def test_clip_added_after_listing_is_unstable_until_settled(self):
        from youtube import prerun, ytjobs
        self.put('Ep 5/b.mp4')
        self.scan(1000)
        self.assertEqual(self.scan(1061), ['ep-5'])
        self.put('Ep 5/a.mp4')                 # copied in well after the first clip was listed
        self.scan(1200)
        ed = edit.load(self.root, 'ep-5')
        self.assertTrue(ed.get('copying'))
        self.assertEqual(ed['clips'], ['b.mp4'])
        rows = {p['slug']: p for p in prerun.yt_projects(self.root)}
        self.assertTrue(rows['ep-5']['copying'])
        page = prerun.page(prerun.yt_projects(self.root), {}, None, {})
        self.assertNotIn('data-slug="ep-5"', page)               # not offered for Go
        self.assertIn('Still copying', page)
        with self.assertRaises(ytjobs.JobRefused) as e:
            ytjobs.start(self.root, 'ep-5', 'Ep 5', None, {})
        self.assertIn('still copying', str(e.exception))
        self.put('Ep 5/a.mp4', b'more')        # still growing
        self.scan(1250)
        self.scan(1300)
        self.assertTrue(edit.load(self.root, 'ep-5').get('copying'))
        self.scan(1311)
        ed = edit.load(self.root, 'ep-5')
        self.assertFalse(ed.get('copying'))
        self.assertEqual(ed['clips'], ['a.mp4', 'b.mp4'])
        self.assertIn('data-slug="ep-5"', prerun.page(prerun.yt_projects(self.root), {}, None, {}))

    def test_clip_added_after_start_changes_nothing(self):
        import projects
        self.put('Ep 6/a.mp4')
        self.scan(1000)
        self.scan(1061)
        projects.job_update(self.root, 'ep-6', state='queued')
        self.put('Ep 6/b.mp4')
        self.scan(1200)
        self.scan(1400)
        ed = edit.load(self.root, 'ep-6')
        self.assertFalse(ed.get('copying'))
        self.assertEqual(ed['clips'], ['a.mp4'])
        self.assertEqual(self.projects(), ['ep-6'])

    def test_folder_still_copying_waits(self):
        self.put('Ep 4/a.mp4')
        self.scan(1000)
        self.put('Ep 4/b.mp4')
        self.assertEqual(self.scan(1061), [])
        self.assertEqual(self.scan(1122), ['ep-4'])

    def test_other_files_ignored_and_drop_untouched(self):
        self.put('readme.txt')
        self.put('.hidden.mp4')
        self.put('clip.mp4.part')
        os.makedirs(os.path.join(self.drop, 'empty'))
        v = self.put('v.mkv')
        before = {n: os.stat(os.path.join(self.drop, n)).st_mtime_ns for n in os.listdir(self.drop)}
        self.scan(1000)
        self.assertEqual(self.scan(1100), ['v'])
        after = {n: os.stat(os.path.join(self.drop, n)).st_mtime_ns for n in os.listdir(self.drop)}
        self.assertEqual(before, after)
        self.assertTrue(os.path.isfile(v))

    def test_missing_drop_and_corrupt_state(self):
        self.assertEqual(watch_in.scan(os.path.join(self.td.name, 'nope'), self.root, self.state, 1000), [])
        with open(self.state, 'w') as f:
            f.write('{bad')
        self.put('a.mp4')
        self.scan(1000)
        self.assertEqual(self.scan(1060), ['a'])

    def test_gone_then_dropped_again_is_new(self):
        p = self.put('a.mp4')
        self.scan(1000)
        self.assertEqual(self.scan(1060), ['a'])
        os.unlink(p)
        self.assertEqual(self.scan(1100), [])
        self.put('a.mp4', b'other take')
        self.scan(1200)
        self.assertEqual(self.scan(1260), [])          # its project was never started: still the one listed
        self.assertEqual(self.projects(), ['a'])
        import projects
        projects.job_update(self.root, 'a', state='ready')   # that one was used; now drop it once more
        os.unlink(p)
        self.scan(1300)
        self.put('a.mp4', b'the third take')
        self.scan(1400)
        self.assertEqual(self.scan(1460), ['a-2'])

    def test_short_listing_never_relists_started(self):
        p = self.put('a.mp4')
        self.scan(1000)
        self.assertEqual(self.scan(1060), ['a'])
        import projects
        projects.job_update(self.root, 'a', state='queued')
        tmp = p + '.away'
        os.rename(p, tmp)                 # the listing comes back without it for a moment
        self.assertEqual(self.scan(1100), [])
        os.rename(tmp, p)
        self.scan(1200)
        self.assertEqual(self.scan(1300), [])
        self.assertEqual(self.projects(), ['a'])

    def test_claim_makes_or_reuses_one_project(self):
        self.put('a.mp4')
        slug = watch_in.claim(self.drop, self.root, self.state, 'a.mp4')
        self.assertEqual(watch_in.claim(self.drop, self.root, self.state, 'a.mp4'), slug)
        self.scan(1000)
        self.assertEqual(self.scan(1100), [])     # the chat start already made it
        self.assertEqual(self.projects(), [slug])
        with self.assertRaises(ValueError):
            watch_in.claim(self.drop, self.root, self.state, '../x.mp4')
        with self.assertRaises(ValueError):
            watch_in.claim(self.drop, self.root, self.state, 'missing.mp4')

    def test_lost_state_never_duplicates_started_recording(self):
        import projects
        self.put('a.mp4')
        self.scan(1000)
        self.assertEqual(self.scan(1060), ['a'])
        projects.job_update(self.root, 'a', state='ready')
        with open(self.state, 'w') as f:
            f.write('{bad')
        self.scan(2000)
        self.assertEqual(self.scan(2100), [])
        self.assertEqual(self.projects(), ['a'])

    def test_scan_finds_existing_new_project_when_state_lost(self):
        self.put('a.mp4')
        slug = watch_in.claim(self.drop, self.root, self.state, 'a.mp4')
        os.unlink(self.state)
        self.scan(1000)
        self.assertEqual(self.scan(1100), [])
        self.assertEqual(self.projects(), [slug])


if __name__ == '__main__':
    unittest.main()
