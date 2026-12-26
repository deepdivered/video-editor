import unittest
import helpers
from youtube import grade


class WindowsTest(unittest.TestCase):
    def test_two_up_zoom_box_splits_in_two(self):
        self.assertEqual(grade.windows("1280:360:0:180"), [(640, 360, 0, 0), (640, 360, 640, 0)])

    def test_odd_half_width_stays_even(self):
        w = grade.windows("1282:360:0:180")
        self.assertEqual([(a, b) for a, _, b, _ in w], [(640, 0), (642, 640)])
        self.assertTrue(all(a % 2 == 0 and b % 2 == 0 for a, _, b, _ in w))

    def test_single_picture_is_one_window(self):
        self.assertEqual(grade.windows("1280:720:0:0"), [(1280, 720, 0, 0)])

    def test_evenize(self):
        self.assertEqual(grade.evenize("1281:361:1:3"), "1280:360:0:2")

    def test_worker_argv(self):
        a = grade.worker_argv("/videos/in/youtube/a.mp4", "/work/projects/p/graded.mp4", "1280:360:0:180", 25.0, 1000, py="py")
        self.assertEqual(a[0], "py")
        self.assertEqual(a[a.index("--box") + 1], "1280:360:0:180")
        self.assertEqual(a[a.index("--frames") + 1], "1000")
        self.assertEqual(a[a.index("--fps") + 1], "25")

    def test_lut_graph_two_windows(self):
        g = grade.lut_graph("1280:360:0:180", ["/t/L.cube", "/t/R.cube"], 25.0)
        self.assertEqual(g, "[0:v]fps=25,split=3[s0][s1][s2];"
                            "[s1]crop=640:360:0:180,lut3d=file=/t/L.cube:interp=trilinear[w0];[s0][w0]overlay=0:180[o0];"
                            "[s2]crop=640:360:640:180,lut3d=file=/t/R.cube:interp=trilinear[w1];"
                            "[o0][w1]overlay=640:180,format=yuv420p[v]")

    def test_lut_graph_single_window(self):
        g = grade.lut_graph("1280:720:0:0", ["/t/A.cube"], 30.0)
        self.assertTrue(g.endswith("[s0][w0]overlay=0:0,format=yuv420p[v]"))


    def test_mode_1_makes_the_whole_two_up_box_one_window(self):
        self.assertEqual(grade.windows('1280:360:0:180', 1), [(1280, 360, 0, 0)])
        self.assertEqual(len(grade.windows('1280:360:0:180', 2)), 2)
        g = grade.lut_graph('1280:360:0:180', ['/tmp/a.cube'], 25, mode=1)
        self.assertIn('crop=1280:360:0:180,lut3d=file=/tmp/a.cube', g)

    def test_worker_argv_passes_the_saved_look(self):
        a = grade.worker_argv('/videos/in/x.mp4', '/work/p/graded.mp4', '1280:360:0:180', 25, 100, look='/p/look.json')
        self.assertEqual(a[a.index('--look') + 1], '/p/look.json')
        self.assertNotIn('--look', grade.worker_argv('/v/x.mp4', '/w/o.mp4', '1280:360:0:180', 25, 100))

    def test_follow_window_reads_the_tool_clip_input_not_the_recording(self):
        g = grade.lut_graph('1280:360:0:180', ['/t/a.cube', '/t/b.cube'], 25, follow={0: 1})
        self.assertIn('[1:v]lut3d=file=/t/a.cube', g)                        # window 0 comes from input 1 (the tool's clip)
        self.assertIn('crop=640:360:640:180,lut3d=file=/t/b.cube', g)        # window 1 is cut from the recording as before
        self.assertNotIn('crop=640:360:0:180', g)

    def test_detail_filter_goes_after_the_look_for_that_window_only(self):
        g = grade.lut_graph('1280:360:0:180', ['/t/a.cube', '/t/b.cube'], 25, detail={1: 'unsharp=lx=5:ly=5:la=1.5:cx=5:cy=5:ca=0'})
        self.assertIn('lut3d=file=/t/b.cube:interp=trilinear,format=yuv444p,unsharp=lx=5:ly=5:la=1.5:cx=5:cy=5:ca=0[w1]', g)
        self.assertIn('lut3d=file=/t/a.cube:interp=trilinear[w0]', g)


if __name__ == "__main__":
    unittest.main()
