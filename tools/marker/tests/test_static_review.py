import os, tempfile, unittest
from helpers import start, req, HERE

MARKER = os.path.dirname(HERE)

class StaticReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base, self.srv = start(self.tmp.name)
    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.tmp.cleanup()

    def test_static_review_files(self):
        for name, ct in (('review.js', 'application/javascript'), ('review-ui.js', 'application/javascript'), ('review.css', 'text/css')):
            code, hd, body = req(self.base + '/' + name)
            self.assertEqual(code, 200, name)
            self.assertEqual(hd['Content-Type'], ct, name)
            self.assertEqual(body, open(os.path.join(MARKER, name), 'rb').read(), name)

    def test_index_loads_review_files(self):
        html = req(self.base + '/')[2].decode()
        for tag in ('<script src="/review.js"></script>', '<script src="/review-ui.js"></script>', '<link rel="stylesheet" href="/review.css">'):
            self.assertTrue(tag in html, 'missing ' + tag)

    def test_index_has_strip_overlay_settings(self):
        html = req(self.base + '/')[2].decode()
        for frag in ('<div id="strip"></div>', 'id="skipc"', 'id="setb"', 'id="setp"', 'id="cutop"',
                     'RVUI.drawOverlay(ctx,cv,t)', 'RVUI.drawStrip()', 'RVUI.init()'):
            self.assertIn(frag, html)
        # overlay is drawn before shapes and dots
        self.assertLess(html.index('RVUI.drawOverlay(ctx,cv,t)'), html.index('drawShapes();\n'))

if __name__ == '__main__':
    unittest.main()
