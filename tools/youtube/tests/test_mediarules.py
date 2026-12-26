import os, tempfile, unittest
import helpers  # noqa: F401
from youtube import mediarules as R


class Rules(unittest.TestCase):
    def test_hidden_names(self):
        for n in ('.a', 'a.part', 'A.PART', 'a.tmp', 'a.png.license.json', 'a.LICENSE.JSON'):
            self.assertTrue(R.hidden_name(n), n)
        for n in ('a.png', 'part', 'tmp.png', 'my.partial.png'):
            self.assertFalse(R.hidden_name(n), n)

    def test_usable_path(self):
        self.assertTrue(R.usable_path(['in', 'a b.PNG']))
        for bad in ([], ['in', 'a.txt'], ['.in', 'a.png'], ['in', 'a.png.part'], ['x.tmp', 'a.png']):
            self.assertFalse(R.usable_path(bad), bad)

    def test_unlicensed_free_any_case(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, 'a.mp3')
            open(f, 'w').close()
            self.assertTrue(R.unlicensed_free(f, ['library', 'music', 'Free', 'a.mp3']))
            self.assertFalse(R.unlicensed_free(f, ['library', 'music', 'a.mp3']))
            self.assertFalse(R.unlicensed_free(f, ['free']))        # the file itself is named free: not a folder
            open(f + '.license.json', 'w').close()
            self.assertFalse(R.unlicensed_free(f, ['library', 'music', 'FREE', 'a.mp3']))


if __name__ == '__main__':
    unittest.main()
