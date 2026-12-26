import json, os, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.path.join(HERE, "..", "lab.js")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class LabJs(unittest.TestCase):
    def run_node(self, code):
        p = subprocess.run(["node", "-e", "const L=require(%s);%s" % (json.dumps(os.path.abspath(JS)), code)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_flat_curves_are_identity(self):
        got = self.run_node("console.log(JSON.stringify(L.curves(L.flat())))")
        for ch in got:
            self.assertEqual(ch, list(range(256)))

    def test_matches_the_python_golden_vectors(self):
        gold = json.load(open(os.path.join(HERE, "golden.json")))
        for case in gold:
            got = self.run_node("console.log(JSON.stringify(L.curves(%s)))" % json.dumps(case["bars"]))
            samples = [[ch[i] for i in (0, 32, 64, 128, 192, 255)] for ch in got]
            for a, b in zip(samples, case["samples"]):
                for x, y in zip(a, b):
                    self.assertLessEqual(abs(x - y), 1, case["bars"])      # float rounding at .5 may differ by one step

    def test_apply_pixel_saturation_zero_leaves_colour_and_minus100_is_grey(self):
        got = self.run_node("const c=L.curves(L.flat());"
                            "console.log(JSON.stringify([L.pixel(c,0,[200,100,50]),L.pixel(c,-100,[200,100,50])]))")
        self.assertEqual(got[0], [200, 100, 50])
        self.assertLessEqual(max(got[1]) - min(got[1]), 1)


if __name__ == "__main__":
    unittest.main()
