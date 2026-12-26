import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import autoparams as ap


class Clean(unittest.TestCase):
    def test_keeps_only_differences_from_default(self):
        self.assertEqual(ap.clean("autoadjust", {"dark_limit": 1.5, "gamma_limit": 3, "use_dither": False}), {"gamma_limit": 3.0, "use_dither": False})

    def test_empty_and_none(self):
        self.assertEqual(ap.clean("autolevels", None), {})
        self.assertEqual(ap.clean("autolevels", {}), {})

    def test_refuses_unknown_range_and_type_errors(self):
        for tool, bad in (("autoadjust", {"nope": 1}), ("autoadjust", {"dark_limit": 0.5}), ("autoadjust", {"balance_str": 2}),
                          ("autoadjust", {"auto_gain": 1}), ("autoadjust", {"scd_threshold": 5.5}), ("autoadjust", {"dark_limit": True}),
                          ("autolevels", {"midpoint": 1.5}), ("photo", {"a": 1}), ("autolevels", [1])):
            with self.assertRaises(ValueError, msg=(tool, bad)):
                ap.clean(tool, bad)

    def test_every_default_sits_inside_its_own_range(self):
        for tool, ps in ap.SCHEMA.items():
            for p in ps:
                if p["kind"] != "bool" and p["default"] is not None:
                    self.assertTrue(p["min"] <= p["default"] <= p["max"], (tool, p["key"]))


class Stages(unittest.TestCase):
    def test_autoadjust_defaults_match_what_the_lab_always_used_plus_radius_from_speed(self):
        (name, kw), = ap._stages("autoadjust", {}, "fast")
        self.assertEqual(name, "autoadjust.AutoAdjust")
        self.assertEqual((kw["auto_gain"], kw["auto_balance"], kw["temporal_radius"]), (1, 1, 8))

    def test_moved_radius_beats_the_speed(self):
        (_, kw), = ap._stages("autoadjust", {"temporal_radius": 3}, "slow")
        self.assertEqual(kw["temporal_radius"], 3)

    def test_autolevels_is_the_same_two_step_chain_as_before(self):
        (n1, a), (n2, b) = ap._stages("autolevels", {}, None)
        self.assertEqual((n1, n2), ("autolevels.AutoLevels", "autolevels.AutoGamma"))
        self.assertEqual((a["autolevel"], a["autogamma"]), (1, 0))
        self.assertEqual((b["autolevel"], b["autogamma"], b["midpoint"]), (0, 1, 0.5))

    def test_autolevels_params_land_in_the_right_step(self):
        (_, a), (_, b) = ap._stages("autolevels", {"midpoint": 0.4, "ignore": 0.01, "sceneChgThresh": 50}, "medium")
        self.assertEqual(b["midpoint"], 0.4)
        self.assertEqual(a["ignore"], 0.01)
        self.assertEqual((a["sceneChgThresh"], b["sceneChgThresh"], a["filterRadius"]), (50, 50, 20))


class InputLevels(unittest.TestCase):
    def test_black_and_white_points_reach_the_levels_step_only(self):
        (_, a), (_, b) = ap._stages("autolevels", ap.clean("autolevels", {"input_low": 20, "input_high": 200}), None)
        self.assertEqual((a["input_low"], a["input_high"]), (20, 200))
        self.assertNotIn("input_low", b)

    def test_unset_means_measured(self):
        (_, a), _ = ap._stages("autolevels", {}, None)
        self.assertNotIn("input_low", a)

    def test_black_point_must_be_below_white_point(self):
        with self.assertRaises(ValueError):
            ap.clean("autolevels", {"input_low": 200, "input_high": 100})
        with self.assertRaises(ValueError):
            ap.clean("autolevels", {"input_low": 250, "input_high": 250})


class Radius(unittest.TestCase):
    def test_frames_the_tool_looks_at_either_side(self):
        self.assertEqual(ap.radius("autoadjust", {}, "slow"), 40)
        self.assertEqual(ap.radius("autolevels", {}, "fast"), 8)
        self.assertEqual(ap.radius("autoadjust", {"temporal_radius": 12}, "slow"), 12)
        self.assertEqual(ap.radius("autolevels", {"filterRadius": 3}, None), 3)
        self.assertIsInstance(ap.radius("autoadjust", {}, None), int)

if __name__ == "__main__":
    unittest.main()
