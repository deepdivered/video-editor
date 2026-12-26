import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from youtube import join

A = {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1280, "height": 720, "r_frame_rate": "30/1", "pix_fmt": "yuv420p"},
                 {"codec_type": "audio", "codec_name": "aac", "sample_rate": "48000", "channels": 2}], "format": {"duration": "10.5"}}
B = {"streams": [dict(A["streams"][0], width=1920, height=1080), A["streams"][1]], "format": {"duration": "20"}}
NOAUDIO = {"streams": [A["streams"][0]], "format": {"duration": "5"}}


class Join(unittest.TestCase):
    def test_list_file_quotes_paths(self):
        self.assertEqual(join.concat_list(["/videos/in/youtube/a.mp4", "/videos/in/youtube/it's b.mp4"]),
                         "file '/videos/in/youtube/a.mp4'\nfile '/videos/in/youtube/it'\\''s b.mp4'\n")

    def test_same_formats_copy_different_encode(self):
        self.assertEqual(join.mode([A, dict(A)]), "copy")
        self.assertEqual(join.mode([A, B]), "encode")

    def test_a_clip_without_sound_is_refused_with_its_name(self):
        with self.assertRaises(ValueError) as e:
            join.mode([A, NOAUDIO], names=["a.mp4", "silent.mp4"])
        self.assertIn("silent.mp4", str(e.exception))

    def test_copy_argv_uses_the_concat_demuxer_and_copies(self):
        v = join.copy_argv("/work/p/join.txt", "/work/p/joined.mp4")
        self.assertEqual(v[:7], ["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat"])
        self.assertIn("copy", v)
        self.assertEqual(v[-1], "/work/p/joined.mp4")

    def test_encode_argv_scales_every_clip_to_the_first_clips_size_and_fps(self):
        v = join.encode_argv(["/a.mp4", "/b.mp4"], [A, B], "/o.mp4")
        g = v[v.index("-filter_complex") + 1]
        self.assertEqual(v.count("-i"), 2)
        self.assertIn("scale=1280:720", g)
        self.assertIn("fps=30", g)
        self.assertIn("concat=n=2:v=1:a=1", g)
        self.assertIn("libx264", v)

    def test_offsets_are_the_running_sum_of_durations(self):
        self.assertEqual(join.offsets([A, B], ["a.mp4", "b.mp4"]),
                         [{"name": "a.mp4", "start": 0.0, "dur": 10.5}, {"name": "b.mp4", "start": 10.5, "dur": 20.0}])


if __name__ == "__main__":
    unittest.main()
