import os, re, shutil, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "..")
sys.path.insert(0, APP)


def read(name):
    with open(os.path.join(APP, name), encoding="utf-8") as f:
        return f.read()


class EditPage(unittest.TestCase):
    def test_html_loads_css_and_scripts_in_order(self):
        h = read("edit.html")
        self.assertIn('href="/edit.css"', h)
        a, b, l, c, pk, d = (h.find('src="/%s.js"' % n) for n in ("timeline", "boxes", "liveplay", "overlay", "picker", "edit"))
        self.assertTrue(0 < a < b < l < c < pk < d, "scripts must load in the order timeline, boxes, liveplay, overlay, picker, edit")
        self.assertIn('href="/picker.css"', h)

    def test_html_has_the_ids(self):
        h = read("edit.html")
        for i in "video tl overview undo redo del showcuts lab preview render help".split():
            self.assertRegex(h, r'id="%s"' % i, i)

    def test_cover_panel(self):
        h, j = read("edit.html"), read("edit.js")
        for i in "cover coverbox coverpic covertext coverframe coverfile coveroff coverclose".split():
            self.assertRegex(h, r'id="%s"' % i, i)
            self.assertIn('$("%s")' % i, j)

    def test_layout_order_video_timeline_buttons(self):
        h = read("edit.html")
        self.assertLess(h.find('id="video"'), h.find('id="tl"'))
        self.assertLess(h.find('id="tl"'), h.find('id="undo"'))

    def test_player_and_selection_controls(self):
        h = read("edit.html")
        for i in "pback pfb pplay pff pfwd markstart markstop rangebar rangetext rangeclear".split():
            self.assertRegex(h, r'id="%s"' % i, i)

    def test_stage_layer_and_overlay(self):
        h = read("edit.html")
        self.assertRegex(h, r'id="stage"')
        self.assertRegex(h, r'id="layer"')
        self.assertLess(h.find('id="stage"'), h.find('id="video"'))
        self.assertLess(h.find('id="video"'), h.find('id="layer"'))
        o = read("overlay.js")
        self.assertNotIn("innerHTML", o)
        self.assertIn("window.OV", o)
        c = read("edit.css")
        self.assertRegex(c, r"#layer[^{}]*\{[^}]*pointer-events:\s*none")
        j = read("edit.js")
        for s in ("OV.update", "OV.init", "set_params"):
            self.assertIn(s, j)
        self.assertNotIn("innerHTML", j)

    def test_text_mode_and_item_panel(self):
        h = read("edit.html")
        for i in "mtext itempanel itemtext itemsave itemcancel qleft qright qfull qlower qtop behind clipsound askok".split():
            self.assertRegex(h, r'id="%s"' % i, i)
        self.assertLess(h.find('id="mcut"'), h.find('id="mtext"'))
        self.assertLess(h.find('id="mmute"'), h.find('id="mtext"'))
        self.assertLess(h.find('id="mtext"'), h.find('id="mnote"'))
        self.assertLess(h.find('id="tl"'), h.find('id="itempanel"'))
        self.assertRegex(h, r'id="itemtext"[^>]*maxlength="2000"')
        self.assertIn("Text", h[h.find('id="helpbox"'):])

    def test_process_notes_button_and_wording(self):
        h, j = read("edit.html"), read("edit.js")
        self.assertRegex(h, r'id="process"')
        self.assertLess(h.find('id="process"'), h.find('id="preview"'))
        for s in ("/api/edit/process", "Process notes (", "Claude is working on your notes", "Also remove what it made?", "OK = the note and what it made. Cancel = only the note.",
                  "Your notes are in line; editing is paused", "Claude is working on your notes; editing is paused",
                  "That part is cut; turn on Show cuts", "note_status", "TL.revCheck", "TL.threadRows", "load(true)", "S.flight", "S.jobTap",
                  "→ ", "Tap Process notes again"):
            self.assertIn(s, j, s)
        self.assertNotIn("innerHTML", j)
        self.assertRegex(h, r'id="noteok"[^>]*class="ed go"|class="ed go"[^>]*id="noteok"')
        self.assertRegex(h, r'id="leaveit"')

    def test_review_wave_static(self):
        c, o, j, h = read("edit.css"), read("overlay.js"), read("edit.js"), read("edit.html")
        self.assertRegex(c, r"\.ovin[^{}]*\{[^}]*pointer-events:\s*none")
        self.assertRegex(c, r"main\{[^}]*overflow-x:\s*clip")
        self.assertIn("-webkit-touch-callout", c)
        self.assertIn("contextmenu", o)
        self.assertIn("ResizeObserver", o)
        self.assertIn("window.addEventListener(\"pointermove\"", o)
        for i in "qleft qright qfull qlower qtop".split():
            self.assertRegex(h, r'id="%s"[^>]*><i class="pl ' % i, i)
        for g in "◧ ◨ ⛶ ▃ ▀".split():
            self.assertNotIn(g, h)
        self.assertIn("your last change was not saved, do it again", j)
        self.assertIn("Add or cancel the new text first", j)

    def test_css_rules(self):
        c = read("edit.css")
        self.assertRegex(c, r"button[^{}]*\{[^}]*user-select:\s*none")
        self.assertRegex(c, r"#tl[^{}]*\{[^}]*touch-action:\s*pan-y")

    def test_js_constants_from_the_brief(self):
        j = read("edit.js")
        for s in ("ytedit_showcuts", "Render the full video now?", "/api/edit/ops", "application/json"):
            self.assertIn(s, j)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_node_check(self):
        for f in ("edit.js", "timeline.js", "boxes.js", "overlay.js"):
            p = subprocess.run(["node", "--check", os.path.join(APP, f)], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)

    def test_insert_buttons_and_panel(self):
        h, j, o = read("edit.html"), read("edit.js"), read("overlay.js")
        for i in "mpicture mclip msound changefile insbar ifront ibox ibehind imusic ieffect iinsert icancel filemiss itemlicense voldown volup".split():
            self.assertRegex(h, r'id="%s"' % i, i)
        self.assertLess(h.find('id="mtext"'), h.find('id="mpicture"'))
        self.assertLess(h.find('id="msound"'), h.find('id="mnote"'))
        help_ = h[h.find('id="helpbox"'):]
        for s in ("🖼️ Picture", "📹 Clip", "🎵 Sound", "In a box", "Change file", "file missing", "▶ Play"):
            self.assertIn(s, help_, s)
        for s in ("Insert picture", "Insert video", "Find free picture", "Find free clip", "Find free sound", "Find free music", "Tap Play again to hear the music",
                  "SND.gesture", "OV.gesture", "Picker.open", "BX.insertOps", "Insert or cancel the new", "file missing", "S.insDraft"):
            self.assertIn(s, j, s)
        self.assertNotIn("innerHTML", j)
        self.assertIn("Tap Play again", read("edit.js"))
        self.assertNotIn("innerHTML", read("liveplay.js"))
        self.assertNotIn("innerHTML", o)

    def test_final_review_wiring(self):
        h, j, c = read("edit.html"), read("edit.js"), read("edit.css")
        self.assertIn('id="retryfile"', h)
        for s in ("Save file again", "S.changePick", "saveChange", "S.needFull", "BX.alreadyIn", "BX.stepVol", "d.needWords", "d.tried", "video.pause()"):
            self.assertIn(s, j, s)
        self.assertRegex(j, r'intro: \{kinds: \["video"\]')
        self.assertRegex(j, r'outro: \{kinds: \["video"\]')
        self.assertLess(j.find("video.pause()"), j.find("Picker.open(o)"))                # the video stops before the picker covers the page
        self.assertRegex(c, r"\.ovin video\{[^}]*background:transparent")
        self.assertNotIn("Broll", j)
        self.assertNotIn("Broll", h)

    def test_server_serves_the_new_script(self):
        import server
        self.assertEqual(server.PAGES["/liveplay.js"], "liveplay.js")
        self.assertEqual(server.PAGES["/picker.js"], "picker.js")
        self.assertEqual(server.PAGES["/picker.css"], "picker.css")

