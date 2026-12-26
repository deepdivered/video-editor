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
            with open(os.path.join(MARKER, name), 'rb') as f: self.assertEqual(body, f.read(), name)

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
        self.assertLess(html.index('RVUI.drawOverlay(ctx,cv,t)'), html.index('{drawShapes();drawPanLines(t)}'))

    def test_index_has_job_words_needs(self):
        html = req(self.base + '/')[2].decode()
        for frag in ('id="startjob"', '<span id="jobst"></span>', 'id="sendn"', 'Send notes to Claude',
                     '<div id="needs" hidden></div>', '<div id="words" hidden></div>', 'RVUI.renderReview()',
                     'guide_items:r.guide_items', 'async function openId('):
            self.assertIn(frag, html)
        # Needs you sits above the marks list, Words found under it
        self.assertLess(html.index('id="needs"'), html.index('<div id="list">'))
        self.assertLess(html.index('<div id="list">'), html.index('<div id="words"'))

if __name__ == '__main__':
    unittest.main()


class Conflict409(unittest.TestCase):
    def test_409_reads_local_state_after_the_refetch(self):
        # re-review: an edit made while the server's marks are fetched is neither posted stale
        # (saveSnap cleared too early) nor lost (mine read before the await)
        with open(os.path.join(MARKER, 'index.html')) as f: html = f.read()
        blk = html[html.index('if(r.status==409)'):]
        blk = blk[:blk.index('takeServer(d,mine)')]
        got = blk.index('await fetch(u)')
        self.assertGreater(blk.index('saveSnap=null'), got)
        self.assertGreater(blk.index('mine=marks'), got)
