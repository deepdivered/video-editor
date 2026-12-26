import json, os, sys, tempfile, unittest
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import lab
import lookmodel as lm


class Deps:
    """Fake edges: no docker, no models."""
    def __init__(self):
        self.img = (np.random.RandomState(2).rand(360, 640, 3) * 255).astype(np.uint8)
        self.calls = []

    def source(self, ed):
        return "/videos/in/youtube/" + ed["source"].split("/")[-1]

    def windows(self, slug, src):
        assert src.startswith("/videos/in/youtube/"), src
        return [(0, 0, 640, 360), (640, 0, 640, 360)]

    def grab(self, src, t, box=None):
        self.calls.append(("grab", t, box))
        return self.img

    def toolclip(self, src, win, t, tool, speed=None, params=None):
        """The tool run over the real frames around t (not a single still); returns its result on frame t."""
        assert src.startswith("/videos/in/youtube/"), src
        self.calls.append(("tool", tool))
        self.last_params = params
        self.last_clip = (win, t, speed)
        return lm.apply(dict(lm.flat(), brightness=25), self.img)

    def autotool(self, tool, img, speed=None, params=None):
        self.calls.append(("tool", tool))
        self.last_params = params
        return lm.apply(dict(lm.flat(), brightness=25), img)


class Lab(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.keep = tempfile.mkdtemp()
        os.makedirs(self.root + "/proj-1")
        json.dump({"source": "x.mp4", "src": {"duration": 100.0}}, open(self.root + "/proj-1/edit.json", "w"))
        self.d = Deps()
        self.L = lab.Lab(self.root, self.keep, self.d)

    def test_slug_cannot_escape(self):
        for bad in ("../etc", "a/b", "", "proj-1/../x", "nope"):
            self.assertEqual(self.L.frame({"slug": [bad], "t": ["5"]})[0], 400, bad)

    def test_time_must_be_inside_the_recording(self):
        for bad in ("-1", "101", "abc", "nan"):
            self.assertEqual(self.L.frame({"slug": ["proj-1"], "t": [bad]})[0], 400, bad)

    def test_frame_returns_windows_and_png_url(self):
        code, out = self.L.frame({"slug": ["proj-1"], "t": ["5"]})
        self.assertEqual(code, 200)
        self.assertEqual(out["mode"], 2)
        self.assertEqual(out["windows"], [{"x": 0, "y": 0, "w": 640, "h": 360}, {"x": 640, "y": 0, "w": 640, "h": 360}])
        self.assertIn("/api/lab/img", out["url"])

    def test_mode_1_makes_one_window_of_the_whole_picture(self):
        code, out = self.L.frame({"slug": ["proj-1"], "t": ["5"], "mode": ["1"]})
        self.assertEqual(out["windows"], [{"x": 0, "y": 0, "w": 1280, "h": 360}])
        self.assertEqual(out["mode"], 1)

    def test_look_returns_the_saved_look_or_none(self):
        self.assertEqual(self.L.look({"slug": ["proj-1"]}), (200, {"look": None}))
        self.L.save(self.look())
        self.assertEqual(self.L.look({"slug": ["proj-1"]})[1]["look"]["mode"], 2)

    def test_img_serves_the_grabbed_frame_as_png(self):
        code, out = self.L.img({"slug": ["proj-1"], "t": ["5"], "side": ["0"]})
        self.assertEqual(code, 200)
        data, ctype = out
        self.assertEqual(ctype, "image/png")
        self.assertTrue(data.startswith(b"\x89PNG"))

    def test_auto_fits_bars_to_the_tool_result(self):
        code, out = self.L.auto({"slug": ["proj-1"], "t": ["5"], "side": ["0"], "tool": ["autoadjust"]})
        self.assertEqual(code, 200)
        self.assertGreater(out["bars"]["brightness"], 5)
        self.assertEqual(set(out["bars"]), set(lm.BARS))

    def test_auto_rejects_unknown_tool_and_side(self):
        self.assertEqual(self.L.auto({"slug": ["proj-1"], "t": ["5"], "side": ["0"], "tool": ["rm -rf"]})[0], 400)
        self.assertEqual(self.L.auto({"slug": ["proj-1"], "t": ["5"], "side": ["7"], "tool": ["photo"]})[0], 400)

    def look(self, **kw):
        b = {"slug": "proj-1", "mode": 2, "sides": [{"tool": "manual", "bars": dict(lm.flat(), contrast=20)},
                                                   {"tool": "original", "bars": lm.flat()}]}
        b.update(kw)
        return b

    def test_save_writes_look_json_and_a_log_line(self):
        code, out = self.L.save(self.look())
        self.assertEqual(code, 200, out)
        got = json.load(open(self.root + "/proj-1/look.json"))
        self.assertEqual(got["mode"], 2)
        self.assertEqual(got["sides"][0]["bars"]["contrast"], 20)
        lines = open(self.keep + "/log.jsonl").read().strip().splitlines()
        self.assertEqual(len(lines), 1)
        row = json.loads(lines[0])
        self.assertEqual(row["slug"], "proj-1")
        self.assertEqual(len(row["sides"]), 2)
        self.assertIn("mid", row["sides"][0]["summary"])

    def test_save_validates(self):
        self.assertEqual(self.L.save(self.look(mode=3))[0], 400)
        self.assertEqual(self.L.save(self.look(sides=[{"tool": "manual", "bars": lm.flat()}]))[0], 400)   # mode 2 needs 2 sides
        self.assertEqual(self.L.save(self.look(sides=[{"tool": "x", "bars": lm.flat()}] * 2))[0], 400)
        self.assertEqual(self.L.save(self.look(sides=[{"tool": "manual", "bars": {"contrast": 500}}] * 2))[0], 400)
        self.assertEqual(self.L.save(self.look(slug="../x"))[0], 400)
        self.assertFalse(os.path.exists(self.root + "/proj-1/look.json"))


    def test_save_follow_only_for_the_tools_that_can(self):
        ok = [{"tool": "autoadjust", "follow": True, "speed": "fast", "bars": lm.flat()}, {"tool": "original", "bars": lm.flat()}]
        code, out = self.L.save(self.look(sides=ok))
        self.assertEqual(code, 200, out)
        self.assertEqual(out["look"]["sides"][0]["follow"], True)
        self.assertEqual(out["look"]["sides"][0]["speed"], "fast")
        self.assertNotIn("follow", out["look"]["sides"][1])
        for bad in ({"tool": "photo", "follow": True}, {"tool": "autoadjust", "follow": True, "speed": "warp"},
                    {"tool": "autoadjust", "follow": "yes"}):
            sides = [dict(bad, bars=lm.flat()), {"tool": "original", "bars": lm.flat()}]
            self.assertEqual(self.L.save(self.look(sides=sides))[0], 400, bad)

    def test_toolimg_returns_the_tool_result_png(self):
        code, (data, ctype) = self.L.toolimg({"slug": ["proj-1"], "t": ["5"], "side": ["0"], "tool": ["autoadjust"], "speed": ["fast"]})
        self.assertEqual((code, ctype), (200, "image/png"))
        self.assertTrue(data.startswith(b"\x89PNG"))
        self.assertEqual(self.L.toolimg({"slug": ["proj-1"], "t": ["5"], "side": ["0"], "tool": ["photo"]})[0], 400)

    def test_save_keeps_only_valid_settings_and_cleans_defaults(self):
        side = {"tool": "autoadjust", "bars": lm.flat(), "params": {"gamma_limit": 2.0, "dark_limit": 1.5}}
        code, out = self.L.save(self.look(sides=[side, {"tool": "original", "bars": lm.flat()}]))
        self.assertEqual(code, 200, out)
        self.assertEqual(out["look"]["sides"][0]["params"], {"gamma_limit": 2.0})
        for bad in ({"tool": "autoadjust", "params": {"dark_limit": 0}}, {"tool": "photo", "params": {"a": 1}},
                    {"tool": "autolevels", "params": {"nope": 1}}):
            sides = [dict(bad, bars=lm.flat()), {"tool": "original", "bars": lm.flat()}]
            self.assertEqual(self.L.save(self.look(sides=sides))[0], 400, bad)

    def test_params_endpoint_lists_every_setting_of_both_tools(self):
        code, out = self.L.params({})
        self.assertEqual(code, 200)
        self.assertEqual(set(out["tools"]), {"autoadjust", "autolevels"})
        self.assertIn("balance_str", [p["key"] for p in out["tools"]["autoadjust"]])
        self.assertEqual(out["speeds"], {"slow": 40, "medium": 20, "fast": 8})

    def test_auto_and_toolimg_pass_settings_to_the_tool(self):
        q = {"slug": ["proj-1"], "t": ["5"], "side": ["0"], "tool": ["autoadjust"], "params": ['{"gamma_limit": 3}']}
        self.assertEqual(self.L.auto(q)[0], 200)
        self.assertEqual(self.d.last_params, {"gamma_limit": 3.0})
        self.assertEqual(self.L.toolimg(dict(q, speed=["fast"]))[0], 200)
        self.assertEqual(self.L.auto(dict(q, params=['{"gamma_limit": 0}']))[0], 400)
        self.assertEqual(self.L.auto(dict(q, params=["not json"]))[0], 400)

    def test_only_manual_and_the_two_auto_tools_remain(self):
        code, out = self.L.frame({"slug": ["proj-1"], "t": ["5"]})
        self.assertEqual(out["tools"], ["manual", "autoadjust", "autolevels"])
        for gone in ("photo", "normalize"):
            self.assertEqual(self.L.auto({"slug": ["proj-1"], "t": ["5"], "side": ["0"], "tool": [gone]})[0], 400, gone)
            self.assertEqual(self.L.save(self.look(sides=[{"tool": gone, "bars": lm.flat()}, {"tool": "manual", "bars": lm.flat()}]))[0], 400, gone)

    def test_an_older_original_look_is_saved_as_manual(self):
        code, out = self.L.save(self.look(sides=[{"tool": "original", "bars": lm.flat()}, {"tool": "manual", "bars": lm.flat()}]))
        self.assertEqual((code, out["look"]["sides"][0]["tool"]), (200, "manual"))

    def test_detail_sliders_are_saved_checked_and_dropped_when_zero(self):
        side = {"tool": "manual", "bars": lm.flat(), "detail": {"sharpness": 40, "definition": -20}}
        other = {"tool": "manual", "bars": lm.flat(), "detail": {"sharpness": 0, "definition": 0}}
        code, out = self.L.save(self.look(sides=[side, other]))
        self.assertEqual(code, 200, out)
        self.assertEqual(out["look"]["sides"][0]["detail"], {"sharpness": 40, "definition": -20})
        self.assertNotIn("detail", out["look"]["sides"][1])
        for bad in ({"sharpness": 101}, {"definition": "a"}, {"blur": 5}, [1]):
            self.assertEqual(self.L.save(self.look(sides=[dict(side, detail=bad), other]))[0], 400, bad)

    def test_auto_layer_is_saved_only_for_a_non_following_auto_tool(self):
        flat = lm.flat()
        auto = dict(flat, brightness=20, gamma=-10)
        side = {"tool": "autoadjust", "bars": flat, "autobars": auto}
        code, out = self.L.save(self.look(sides=[side, {"tool": "manual", "bars": flat}]))
        self.assertEqual(code, 200, out)
        self.assertEqual(out["look"]["sides"][0]["autobars"], auto)
        for bad in (dict(side, tool="manual"), dict(side, follow=True), dict(side, autobars={"brightness": 500}), dict(side, autobars=[1])):
            self.assertEqual(self.L.save(self.look(sides=[bad, {"tool": "manual", "bars": flat}]))[0], 400, bad)
    def test_auto_and_toolimg_run_the_tool_over_the_frames_around_the_moment(self):
        self.L.auto({"slug": ["proj-1"], "t": ["5"], "side": ["1"], "tool": ["autoadjust"]})
        self.assertEqual(self.d.last_clip[:2], ((640, 0, 640, 360), 5.0))
        self.L.toolimg({"slug": ["proj-1"], "t": ["7"], "side": ["0"], "tool": ["autolevels"], "speed": ["slow"]})
        self.assertEqual(self.d.last_clip, ((0, 0, 640, 360), 7.0, "slow"))


if __name__ == "__main__":
    unittest.main()
