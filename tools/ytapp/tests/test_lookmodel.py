import json, os, sys, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import lookmodel as lm

GOLD = os.path.join(os.path.dirname(__file__), "golden.json")


class Curves(unittest.TestCase):
    def test_flat_is_identity(self):
        c = lm.curves(lm.flat())
        for ch in c:
            self.assertEqual(ch, list(range(256)))

    def test_brightness_raises_mid_and_stays_in_range(self):
        b = lm.flat(); b["brightness"] = 50
        c = lm.curves(b)
        for ch in c:
            self.assertGreater(ch[128], 128)
            self.assertTrue(all(0 <= v <= 255 for v in ch))

    def test_monotone_over_a_grid(self):
        for name in lm.BARS:
            for v in (-100, -50, 50, 100):
                b = lm.flat(); b[name] = v
                for ch in lm.curves(b):
                    self.assertTrue(all(ch[i] <= ch[i + 1] for i in range(255)), (name, v))

    def test_saturation_zero_is_identity_and_minus100_is_grey(self):
        img = np.random.RandomState(1).randint(0, 256, (8, 8, 3)).astype(np.uint8)
        self.assertTrue(np.array_equal(lm.apply(lm.flat(), img), img))
        b = lm.flat(); b["saturation"] = -100
        out = lm.apply(b, img).astype(int)
        self.assertLessEqual(int(np.abs(out[..., 0] - out[..., 1]).max()), 1)

    def test_unknown_or_out_of_range_bar_rejected(self):
        with self.assertRaises(ValueError):
            lm.curves({"nope": 1})
        with self.assertRaises(ValueError):
            lm.curves(dict(lm.flat(), gamma=101))

    def test_golden_vectors(self):
        for case in json.load(open(GOLD)):
            c = lm.curves(case["bars"])
            got = [[ch[i] for i in (0, 32, 64, 128, 192, 255)] for ch in c]
            self.assertEqual(got, case["samples"], case["bars"])


class Fit(unittest.TestCase):
    def test_fit_reproduces_the_picture(self):
        rs = np.random.RandomState(3)
        img = (rs.rand(60, 80, 3) * 255).astype(np.uint8)
        truth = dict(lm.flat(), brightness=20, contrast=30, saturation=-25, warmth=15)
        want = lm.apply(truth, img)
        got = lm.fit_bars(img, want)
        # bars overlap (brightness / gamma / shadows lift similar tones), so judge the picture, not each bar
        self.assertLess(float(np.abs(lm.apply(got, img).astype(float) - want).mean()), 2.0)
        self.assertLess(float(np.abs(lm.apply(lm.flat(), img).astype(float) - want).mean()), 99)

    def test_summary_keys(self):
        s = lm.summary(lm.curves(lm.flat()))
        self.assertEqual(set(s), {"black", "white", "mid", "lean"})


class Unsharp(unittest.TestCase):
    def test_zero_is_no_filter_and_sliders_make_luma_only_unsharp(self):
        self.assertEqual(lm.unsharp_args(None), "")
        self.assertEqual(lm.unsharp_args({"sharpness": 0, "definition": 0}), "")
        a = lm.unsharp_args({"sharpness": 100, "definition": 0})
        self.assertEqual(a, "unsharp=lx=5:ly=5:la=1.5:cx=5:cy=5:ca=0")
        d = lm.unsharp_args({"sharpness": 0, "definition": -50})
        self.assertEqual(d, "unsharp=lx=13:ly=13:la=-0.4:cx=13:cy=13:ca=0")
        both = lm.unsharp_args({"sharpness": 50, "definition": 50})
        self.assertEqual(both.count("unsharp="), 2)

class Layers(unittest.TestCase):
    def test_cube_of_two_layers_is_the_first_then_the_second(self):
        a = dict(lm.flat(), brightness=30, saturation=-20)
        b = dict(lm.flat(), contrast=25, warmth=15)
        n = 9
        cube = lm.cube([a, b], n)                       # lut[b, g, r, c]
        ax = np.linspace(0, 1, n)
        for ib, ig, ir in ((0, 0, 0), (8, 8, 8), (2, 5, 7), (6, 3, 1)):
            px = np.array([[[round(ax[ib] * 255), round(ax[ig] * 255), round(ax[ir] * 255)]]], np.uint8)     # BGR
            want = lm.apply(b, lm.apply(a, px))[0, 0][::-1] / 255.0
            self.assertLess(np.abs(cube[ib, ig, ir] - want).max(), 0.03)
        self.assertTrue(np.allclose(lm.cube([a], n), lm.cube(a, n)))

if __name__ == "__main__":
    unittest.main()
