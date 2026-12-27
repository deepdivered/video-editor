import os, tempfile, unittest
import helpers  # noqa: F401
from youtube import embed_cover as ec

S = lambda i, t, c, pic=0: {'index': i, 'codec_type': t, 'codec_name': c, 'disposition': {'attached_pic': pic}}


class Embed(unittest.TestCase):
    def test_layout_drops_the_old_cover_and_keeps_every_stream(self):
        v, a, s = ec.layout({'streams': [S(0, 'video', 'h264'), S(1, 'audio', 'aac'), S(2, 'audio', 'aac'), S(3, 'subtitle', 'mov_text'), S(4, 'video', 'mjpeg', 1)]})
        self.assertEqual([[x['index'] for x in k] for k in (v, a, s)], [[0], [1, 2], [3]])
        args = ec.mux_args('i.mp4', 'c.jpg', v, a, s, 'o.mp4')
        self.assertEqual([args[k + 1] for k, x in enumerate(args) if x == '-map'], ['0:0', '0:1', '0:2', '0:3', '1:v:0'])
        self.assertEqual(args[args.index('-c') + 1], 'copy')
        self.assertIn('-disposition:v:1', args)
        self.assertNotIn('-vf', args)

    def test_refuses_what_would_need_converting(self):
        for streams in ([S(0, 'audio', 'aac')], [S(0, 'video', 'prores')], [S(0, 'video', 'h264'), S(1, 'audio', 'vorbis')]):
            with self.assertRaises(ec.Refused):
                ec.layout({'streams': streams})

    def test_names_never_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            n = lambda: os.path.basename(ec.free_name(d, 'A.b - with cover', '.mp4', '.jpg'))
            self.assertEqual(n(), 'A.b - with cover')
            open(os.path.join(d, 'A.b - with cover.jpg'), 'w').close()
            self.assertEqual(n(), 'A.b - with cover 2')


if __name__ == '__main__':
    unittest.main()
