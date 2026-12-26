import os, re, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import page

FR = [{"file": "f1.0.jpg", "t": 1.0, "label": "0:01.0", "group": "cut 1"},
      {"file": "f1.5.jpg", "t": 1.5, "label": "0:01.5", "group": "cut 1"}]


class PageTest(unittest.TestCase):
    def test_page_has_checkboxes_and_buttons(self):
        h = page.build(FR, "Q?", False)
        self.assertEqual(len(re.findall(r'<input type=checkbox', h)), 2)
        for b in ('Back', 'Next', 'Keep all', 'Cut all', 'Send this scene', 'Previous scene',
                  'Next scene'):
            self.assertIn(b, h)
        self.assertNotIn('Send &amp; Render', h)
        self.assertIn('Send &amp; Render', page.build(FR, "Q?", True))
        self.assertNotIn('Send answer', h)

    def test_edge_gallery_asks_clean_or_not(self):
        h = page.build(FR, "Q?", False, clean=True)
        for t in ('>Clean<', '>Not clean<', '>All clean<', '>None clean<', 'tick Clean/Not clean'):
            self.assertIn(t, h)
        for t in ('>Keep<', '>Skip<', 'Keep all', 'Cut all'):
            self.assertNotIn(t, h)
        self.assertIn("pick(this.checked?'keep':null)", h)    # Clean still means keep
        self.assertIn("setAll('skip')", h)                    # None clean still means cut
        self.assertIn('>Keep<', page.build(FR, "Q?", False))  # unsure-spot galleries unchanged

    def test_title_and_what_to_look_for_on_top(self):
        h = page.build(FR, "Q?", False, title="EDGE CHECK", help="Look for where it starts.")
        self.assertIn('<div id=tt>EDGE CHECK</div><div id=hl>Look for where it starts.</div>', h)
        self.assertLess(h.index('id=tt>'), h.index('<div id=q>'))
        self.assertIn('<div id=tt></div><div id=hl></div>', page.build(FR, "Q?", False))
        self.assertIn('&lt;b&gt;', page.build(FR, "Q?", False, title="<b>"))   # escaped

    def test_hidden_tile(self):
        h = page.build([{"file": None, "t": 2.0, "label": "0:02.0", "group": "g"}], "Q", False)
        self.assertIn('hidden: could not blur safely', h)
        self.assertNotIn('<img src', h)
        self.assertNotIn('null.jpg', h)

    def test_hidden_tile_own_reason(self):
        h = page.build([{"file": None, "t": 2.0, "label": "0:02.0", "group": "g",
                         "hidden": "hidden: frame could not be read"},
                        {"file": None, "t": 2.5, "label": "0:02.5", "group": "g"},
                        {"file": "a.jpg", "t": 3.0, "label": "0:03.0", "group": "g", "hidden": "x"}],
                       "Q", False)
        self.assertIn('"hidden": "hidden: frame could not be read"', h)
        self.assertIn('"hidden": null', h)               # the default text is used
        self.assertEqual(h.count('"hidden": "x"'), 0)    # a shown frame has no hidden text
        self.assertIn("f.hidden||'hidden: could not blur safely'", h)

    def test_frames_carry_scene(self):
        h = page.build(FR + [{"file": "b.jpg", "t": 50.0, "label": "0:50.0", "group": "g",
                              "scene": 2}], "Q", False)
        self.assertEqual(h.count('"scene": 1'), 2)      # no scene: scene 1
        self.assertEqual(h.count('"scene": 2'), 1)

    def test_hold_to_unblur_button_and_raw(self):
        h = page.build([{"file": "f1.jpg", "raw": "raw-f1.jpg", "t": 1.0, "label": "0:01.0"},
                        {"file": "f2.jpg", "t": 2.0, "label": "0:02.0"}], "Q", False)
        self.assertIn('Hold to remove blur', h)
        self.assertIn('"raw": "raw-f1.jpg"', h)
        self.assertIn('"raw": null', h)                  # a clean frame has no raw copy

    def test_script_close_in_question_is_escaped(self):
        h = page.build(FR, "</script><b>", False)
        self.assertEqual(h.count('</script>'), 1)


PICK = [{"id": "c1", "file": "c1.jpg", "label": "0:10.0"},
        {"id": "c2", "file": "c2.jpg", "label": "0:10.5"},
        {"id": "c3", "file": None, "label": "gone.mp4"}]


class PickPageTest(unittest.TestCase):
    def test_one_pick_button_per_card_and_heading(self):
        h = page.build_pick(PICK, "Where should it go?", title="PICK A FRAME", help="Tap one.")
        self.assertIn('<div id=tt>PICK A FRAME</div><div id=hl>Tap one.</div>', h)
        self.assertIn('Pick this', h)
        self.assertIn('Send my pick', h)
        self.assertIn('"id": "c2"', h)
        self.assertIn('"Where should it go?"', h)
        for t in ('Keep all', 'Cut all', 'Hold to remove blur', 'Send this scene', 'type=checkbox'):
            self.assertNotIn(t, h)

    def test_pick_ids_only_in_data_attributes(self):
        h = page.build_pick([{"id": "c1'x", "file": "c1.jpg", "label": "a"}], "Q")
        self.assertNotIn("choose(\\'", h)
        self.assertIn('data-id="', h)
        self.assertIn("addEventListener('click'", h)

    def test_pick_page_escapes(self):
        h = page.build_pick([{"id": "c1", "file": "c1.jpg", "label": "</script>"}], "</script><b>",
                            title="<b>", help="")
        self.assertEqual(h.count('</script>'), 1)
        self.assertIn('&lt;b&gt;', h)


if __name__ == '__main__':
    unittest.main()
