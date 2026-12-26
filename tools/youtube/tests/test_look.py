import re
import unittest
import helpers
from youtube import look


def S(yavg=110, ymin=16, ymax=216, u=128, v=128):
    return {'YAVG': yavg, 'YMIN': ymin, 'YMAX': ymax, 'UAVG': u, 'VAVG': v}


def parse(f):
    """filter string -> {name: {key: float}}"""
    out = {}
    for part in f.split(','):
        name, _, rest = part.partition('=')
        kv = {}
        for item in rest.split(':'):
            if '=' in item:
                k, v = item.split('=')
                kv[k] = float(v)
        out[name] = kv
    return out


class LookTests(unittest.TestCase):
    """Ed, Dec 18: the old fix (added brightness over the whole frame) "made it worse": black bars went grey-green
    and bright walls blew out. Now: gamma only (black stays black), small limits, good footage left alone."""

    def test_dark_footage_brightened_by_gamma_within_clamp(self):
        p = parse(look.filter(look.measure([S(yavg=40, ymin=5, ymax=120)] * 3)))
        eq = p['eq']
        self.assertGreater(eq['gamma'], 1.0)
        self.assertLessEqual(eq['gamma'], look.MAX_GAMMA)
        self.assertLessEqual(eq['contrast'], 1.1)
        self.assertLessEqual(eq['saturation'], 1.15)

    def test_never_lifts_black(self):
        for m in (S(yavg=10, ymin=0, ymax=60), S(yavg=54, ymin=0, ymax=255), S(yavg=250)):
            p = parse(look.filter(look.measure([m])))
            self.assertNotIn('brightness', p['eq'])

    def test_good_footage_left_alone(self):
        p = parse(look.filter(look.measure([S(yavg=95), S(yavg=112), S(yavg=125, u=131, v=126)])))
        self.assertEqual(p['eq']['gamma'], 1.0)
        self.assertLessEqual(p['eq']['contrast'], 1.02)
        for v in p['colorbalance'].values():
            self.assertEqual(v, 0)

    def test_blue_cast_balanced_gently(self):
        p = parse(look.filter(look.measure([S(u=150, v=118)] * 4)))
        self.assertLess(p['colorbalance']['bm'], 0)   # pull blue down
        self.assertGreater(p['colorbalance']['rm'], 0)  # V low -> push red up
        self.assertLessEqual(abs(p['colorbalance']['bm']), look.MAX_BALANCE)

    def test_none_gives_empty(self):
        self.assertIsNone(look.measure([]))
        self.assertEqual(look.filter(None), "")

    def test_extreme_values_clamped(self):
        m = look.measure([S(yavg=10, ymin=100, ymax=110, u=250, v=0)])
        p = parse(look.filter(m))
        self.assertEqual(p['eq']['gamma'], look.MAX_GAMMA)
        self.assertEqual(p['eq']['contrast'], 1.1)
        self.assertEqual(p['colorbalance']['bm'], -look.MAX_BALANCE)
        self.assertEqual(p['colorbalance']['rm'], look.MAX_BALANCE)
        b = parse(look.filter(look.measure([S(yavg=250)])))
        self.assertEqual(b['eq']['gamma'], round(1 / look.MAX_GAMMA, 3))
