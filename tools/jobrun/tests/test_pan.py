"""pan.py must give exactly what review.js gives (node runs the JS on the same cases)."""
import json
import os
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))

from jobrun import pan  # noqa: E402

REVIEW_JS = os.path.normpath(os.path.join(HERE, "..", "..", "marker", "review.js"))
LETTERBOX = {"x": 0, "y": 0.125, "w": 1, "h": 0.75}
PILLAR = {"x": 0.1, "y": 0, "w": 0.8, "h": 1}

MARKS = [
    {"mode": "P", "pts": []},
    {"mode": "P", "pts": [{"t": 1, "x": 0.5, "y": 0.5}]},                      # no arrow yet
    {"mode": "P", "pts": [{"t": 1, "x": 0.3, "y": 0.4, "dir": "r"}]},
    {"mode": "P", "pts": [{"t": 1, "x": 0.7, "y": 0.4, "dir": "l", "fx": 0.2, "fy": 0.3}]},
    {"mode": "P", "pts": [{"t": 2, "x": 0.5, "y": 0.35, "dir": "d"},
                          {"t": 1, "x": 0.5, "y": 0.6, "dir": "u", "fx": 0.4, "fy": 0.2},
                          {"t": 4, "x": 0.45, "y": 0.62, "fx": 0.55, "fy": 0.25}]},
    {"mode": "P", "pts": [{"t": 3, "x": 0.25, "y": 0.5},
                          {"t": 5, "x": 0.35, "y": 0.55, "dir": "r", "fx": 0.8, "fy": 0.5},
                          {"t": 7, "x": 0.333333, "y": 0.1, "dir": "u"},
                          {"t": 6, "x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2, "id": 0}]},  # blur kf ignored
    {"mode": "P", "pts": [{"t": 0.5, "x": 0.95, "y": 0.5, "dir": "r"}]},          # tiny room: zoom cap
    {"mode": "P", "pts": [{"t": 0.5, "x": 0.02, "y": 0.05, "dir": "d"},
                          {"t": 1.5, "x": 0.98, "y": 0.97, "dir": "l"}]},         # dots in the bars
]
TIMES = [0, 0.5, 1, 1.25, 1.5, 2, 3, 3.3, 4, 5, 5.5, 6.75, 7, 9]
AREAS = [None, LETTERBOX, PILLAR]
ZOOMS = [None, 2, 8]
AREA_CASES = [
    ([0] * 10, [0] * 16, None),
    ([0, 0, 40, 200, 255, 31, 30, 0], [10, 50, 50, 50, 50, 50, 50, 5], None),
    ([0, 0, 40, 200, 255, 31, 30, 0], [10, 50, 50, 50, 50, 50, 50, 5], 45),
    ([255] * 90, [0, 0, 0] + [99] * 154 + [0, 0, 0], None),
    ([0] * 11 + [80] * 67 + [0] * 12, [33] * 160, 32),
]

JS = r"""
const RV = require(process.argv[1]);
const C = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const und = v => v === null ? undefined : v;
const out = {area: C.areaCases.map(a => RV.pictureArea(a[0], a[1], und(a[2]))), edge: [], size: [], crop: []};
C.marks.forEach(m => {
  out.edge.push(C.times.map(t => RV.panEdge(m, t)));
  out.size.push(C.areas.map(a => C.zooms.map(z => RV.panSize(m, und(a), und(z)))));
  out.crop.push(C.areas.map(a => {
    const s = RV.panSize(m, und(a));
    return C.times.map(t => RV.panCrop(RV.panEdge(m, t), s, und(a)));
  }));
});
process.stdout.write(JSON.stringify(out));
"""


def python_results():
    out = {"area": [pan.picture_area(r, c, *([] if t is None else [t])) for r, c, t in AREA_CASES],
           "edge": [], "size": [], "crop": []}
    for m in MARKS:
        out["edge"].append([pan.pan_edge(m, t) for t in TIMES])
        out["size"].append([[pan.pan_size(m, a, z) for z in ZOOMS] for a in AREAS])
        out["crop"].append([[pan.pan_crop(pan.pan_edge(m, t), pan.pan_size(m, a), a)
                             for t in TIMES] for a in AREAS])
    return out


class PanPortTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_matches_review_js(self):
        cases = {"marks": MARKS, "times": TIMES, "areas": AREAS, "zooms": ZOOMS,
                 "areaCases": [list(c) for c in AREA_CASES]}
        r = subprocess.run(["node", "-e", JS, REVIEW_JS], input=json.dumps(cases),
                           capture_output=True, text=True, timeout=60, check=True)
        js = json.loads(r.stdout)
        py = json.loads(json.dumps(python_results()))
        for key in ("area", "edge", "size", "crop"):
            self.assertEqual(py[key], js[key], key)
        # the cases reach every branch: arrows set, crops made, zoom cap and nulls
        self.assertTrue(any(c for row in js["crop"] for a in row for c in a))
        self.assertIn(None, js["edge"][1])
        self.assertIn(0.25, [s for row in js["size"] for a in row for s in a])

    def test_crop_keeps_arrow_side_and_bars(self):
        m = MARKS[2]  # edge at x 0.3, arrow right: the window stays right of it
        e = pan.pan_edge(m, 1)
        s = pan.pan_size(m, LETTERBOX)
        c = pan.pan_crop(e, s, LETTERBOX)
        self.assertGreaterEqual(c["x"], 0.3 - 1e-9)
        self.assertGreaterEqual(c["y"], LETTERBOX["y"] - 1e-9)
        self.assertLessEqual(c["y"] + c["h"], LETTERBOX["y"] + LETTERBOX["h"] + 1e-9)
        self.assertIsNone(pan.pan_crop(None, s, LETTERBOX))
        self.assertIsNone(pan.pan_size(MARKS[1], None))

    def test_js_round_halves_go_up(self):
        self.assertEqual(pan.js_round(2.5), 3)
        self.assertEqual(pan.js_round(-2.5), -2)
        self.assertEqual(pan.js_round(0.49999999999999994), 0)


if __name__ == "__main__":
    unittest.main()
