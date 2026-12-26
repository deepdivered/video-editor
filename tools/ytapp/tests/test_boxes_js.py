import json, math, os, shutil, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.path.join(HERE, "..", "boxes.js")
sys.path.insert(0, os.path.join(HERE, "..", ".."))      # tools/
sys.path.insert(1, os.path.join(HERE, "..", "..", "marker"))      # projects, needed by youtube.steps_continue
from youtube import plan as plan_mod, steps_continue, yt_render


@unittest.skipUnless(shutil.which("node"), "node not installed")
class BoxesJs(unittest.TestCase):
    def run_node(self, code):
        p = subprocess.run(["node", "-e", "const BX=require(%s);%s" % (json.dumps(os.path.abspath(JS)), code)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_places_match_the_pipeline(self):
        got = self.run_node("console.log(JSON.stringify([BX.quick('picture','left'),BX.quick('broll','right'),BX.quick('text','top'),"
                            "BX.quick('text','lower'),BX.quick('text','full'),BX.quick('picture','full')]))")
        P = steps_continue.PLACES
        self.assertEqual(got, [P["left"], P["right"], P["top"], P["lower third"], {"x": 0.05, "y": 0.05, "w": 0.9, "h": 0.9}, None])
        self.assertEqual(self.run_node("console.log(JSON.stringify(BX.PLACES))"),
                         {k: P[k] for k in ("left", "right", "top", "lower third")})

    def test_quick_returns_a_copy(self):
        got = self.run_node("const a=BX.quick('text','left');a.x=9;console.log(JSON.stringify([BX.quick('text','left').x,BX.PLACES.left.x]))")
        self.assertEqual(got, [0.03, 0.03])

    def test_content_rect_letterbox_and_pillarbox(self):
        got = self.run_node("console.log(JSON.stringify([BX.contentRect(400,400,1920,1080),BX.contentRect(400,400,1080,1920),"
                            "BX.contentRect(400,300,0,0),BX.contentRect(400,225,1920,1080)]))")
        self.assertEqual(got, [{"x": 0, "y": 87.5, "w": 400, "h": 225}, {"x": 87.5, "y": 0, "w": 225, "h": 400},
                               {"x": 0, "y": 0, "w": 400, "h": 300}, {"x": 0, "y": 0, "w": 400, "h": 225}])

    def test_to_frac_clamps(self):
        got = self.run_node("const r={x:0,y:87.5,w:400,h:225};console.log(JSON.stringify([BX.toFrac(200,200,r),BX.toFrac(-5,0,r),BX.toFrac(999,999,r)]))")
        self.assertEqual(got, [{"x": 0.5, "y": 0.5}, {"x": 0, "y": 0}, {"x": 1, "y": 1}])

    def test_hit_prefers_corner(self):
        got = self.run_node("const r={x:0,y:0,w:400,h:400};const b={x:0.2,y:0.2,w:0.4,h:0.4};"
                            "console.log(JSON.stringify([BX.hit(b,0.21,0.21,r,22),BX.hit(b,0.59,0.21,r,22),BX.hit(b,0.2,0.6,r,22),"
                            "BX.hit(b,0.6,0.6,r,22),BX.hit(b,0.4,0.4,r,22),BX.hit(b,0.9,0.9,r,22),BX.hit(b,0.3,0.21,r,22)]))")
        self.assertEqual(got, ["nw", "ne", "sw", "se", "move", None, "move"])

    def test_hit_slop_is_pixels_not_fractions(self):
        got = self.run_node("const b={x:0.2,y:0.2,w:0.4,h:0.4};"
                            "console.log(JSON.stringify([BX.hit(b,0.25,0.2,{x:0,y:0,w:100,h:100},22),BX.hit(b,0.25,0.2,{x:0,y:0,w:1000,h:1000},22)]))")
        self.assertEqual(got, ["nw", "move"])

    def test_drag_stays_inside_and_keeps_min_size(self):
        got = self.run_node("const b={x:0.2,y:0.2,w:0.4,h:0.4};const f=(h,a,c)=>BX.drag(b,h,a,c);"
                            "console.log(JSON.stringify([f('move',0.1,-0.1),f('move',5,5),f('move',-5,-5),f('se',-5,-5),f('nw',5,5),f('ne',0.1,-0.1),f('sw',-0.1,0.1),f('se',5,5)]))")
        near = lambda a, b: all(abs(a[k] - b[k]) < 1e-9 for k in "xywh")
        want = [{"x": 0.3, "y": 0.1, "w": 0.4, "h": 0.4}, {"x": 0.6, "y": 0.6, "w": 0.4, "h": 0.4}, {"x": 0, "y": 0, "w": 0.4, "h": 0.4},
                {"x": 0.2, "y": 0.2, "w": 0.05, "h": 0.05}, {"x": 0.55, "y": 0.55, "w": 0.05, "h": 0.05},
                {"x": 0.2, "y": 0.1, "w": 0.5, "h": 0.5}, {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.5}, {"x": 0.2, "y": 0.2, "w": 0.8, "h": 0.8}]
        for g, w in zip(got, want):
            self.assertTrue(near(g, w), (g, w))

    def test_snap_to_centre_and_neighbour(self):
        got = self.run_node("const b={x:0.29,y:0.1,w:0.4,h:0.4};const o=[{x:0.6,y:0.7,w:0.2,h:0.2}];"
                            "console.log(JSON.stringify([BX.snap(b,'move',[]),BX.snap({x:0.0099,y:0.3,w:0.2,h:0.2},'move',[]),"
                            "BX.snap({x:0.41,y:0.3,w:0.18,h:0.2},'se',o),BX.snap({x:0.2,y:0.3,w:0.18,h:0.2},'se',o)]))")
        self.assertAlmostEqual(got[0]["x"], 0.3)         # centre 0.49 -> 0.5 (x 0.3)
        self.assertEqual(got[1]["x"], 0)
        # se corner: right edge 0.59 snaps to the neighbour's left edge 0.6; bottom 0.5 does not; the origin stays
        self.assertAlmostEqual(got[2]["w"], 0.19)
        self.assertEqual((got[2]["x"], got[2]["y"], got[2]["h"]), (0.41, 0.3, 0.2))
        self.assertEqual(got[3], {"x": 0.2, "y": 0.3, "w": 0.18, "h": 0.2})

    def test_snap_move_keeps_size(self):
        got = self.run_node("const b={x:0.585,y:0.69,w:0.3,h:0.25};const o=[{x:0.6,y:0.7,w:0.2,h:0.2}];const s=BX.snap(b,'move',o);"
                            "console.log(JSON.stringify([s.x,s.y,s.w,s.h]))")
        self.assertAlmostEqual(got[0], 0.6)
        self.assertAlmostEqual(got[1], 0.7)
        self.assertEqual(got[2:], [0.3, 0.25])

    def test_snap_corner_moves_only_its_two_edges(self):
        got = self.run_node("const s=BX.snap({x:0.015,y:0.31,w:0.3,h:0.19},'nw',[]);console.log(JSON.stringify(s))")
        self.assertEqual(got["x"], 0)
        self.assertAlmostEqual(got["w"], 0.315)
        self.assertEqual((got["y"], got["h"]), (0.31, 0.19))

    def test_text_size_equals_renderer(self):
        cases = [("Hello world", 1920, 1080), ("one\ntwo\nthree", 1920, 1080), ("x" * 500, 1920, 1080), ("Hi", 1280, 720),
                 ("line\n" * 60 + "end", 1920, 1080), ("W", 1920, 1080), ("héllo wörld", 1920, 1080)]
        box = {"x": 0.05, "y": 0.72, "w": 0.6, "h": 0.2}
        for text, W, H in cases:
            line = yt_render._drawtext("text", {"box": box, "text": text, "t0": 0, "t1": 1}, "/t.txt", W, H, "/f.ttf")
            want = int(line.split("fontsize=")[1].split(":")[0])
            got = self.run_node("console.log(JSON.stringify(BX.textSize(%s,%s,%d,%d)))" % (json.dumps(text), json.dumps(box), W, H))
            self.assertEqual(got, want, repr(text[:20]))

    def test_text_size_trims_like_the_plan(self):
        box = {"x": 0.05, "y": 0.72, "w": 0.6, "h": 0.2}
        for text in ("  Hello world  ", "\n\nline one\nline two\n\n", "\t a b \n", "  in  side  "):
            line = yt_render._drawtext("text", {"box": box, "text": text.strip(), "t0": 0, "t1": 1}, "/t.txt", 1920, 1080, "/f.ttf")
            want = int(line.split("fontsize=")[1].split(":")[0])
            got = self.run_node("console.log(JSON.stringify(BX.textSize(%s,%s,1920,1080)))" % (json.dumps(text), json.dumps(box)))
            self.assertEqual(got, want, repr(text))

    def test_text_size_minimum_and_always_a_number(self):
        got = self.run_node("const b={x:0,y:0,w:0.05,h:0.05};console.log(JSON.stringify([BX.textSize('x'.repeat(5000),b,1920,1080),"
                            "BX.textSize('',b,1920,1080),BX.textSize('a\\n'.repeat(500),b,1920,1080),BX.textSize('<b>&amp;</b>',{x:0,y:0,w:0.5,h:0.5},1920,1080)]))")
        self.assertEqual((got[0], got[2]), (10, 10))
        self.assertEqual(got[1], 41)        # empty text: the box height decides, no division by zero
        self.assertGreater(got[3], 10)

    def test_active_order(self):
        got = self.run_node("const it=[{id:'t1',kind:'text',status:'ok',t0:0,t1:5},{id:'p2',kind:'picture',status:'ok',t0:2,t1:5},"
                            "{id:'b1',kind:'broll',status:'ask',t0:1,t1:5},{id:'c',kind:'cut',status:'ok',t0:0,t1:5},"
                            "{id:'p3',kind:'picture',status:'ok',t0:1,t1:5},{id:'t2',kind:'text',status:'ask',t0:0,t1:5},"
                            "{id:'late',kind:'picture',status:'ok',t0:6,t1:9},{id:'end',kind:'picture',status:'ok',t0:0,t1:3},"
                            "{id:'x',kind:'picture',status:'bad',t0:0,t1:9}];"
                            "console.log(JSON.stringify([BX.activeAt(it,3).map(i=>i.id),BX.activeAt(it,0).map(i=>i.id),BX.activeAt(it,5).map(i=>i.id)]))")
        self.assertEqual(got, [["b1", "p3", "p2", "t1", "t2"], ["end", "t1", "t2"], []])

    def test_behind_goes_first_only_with_the_green_screen(self):
        got = self.run_node("const it=[{id:'a',kind:'picture',status:'ok',t0:0,t1:9,layer:'front'},{id:'b',kind:'picture',status:'ok',t0:5,t1:9,layer:'behind'},"
                            "{id:'t',kind:'text',status:'ok',t0:0,t1:9}];"
                            "console.log(JSON.stringify([BX.activeAt(it,6,true).map(i=>i.id),BX.activeAt(it,6,false).map(i=>i.id),BX.activeAt(it,6).map(i=>i.id)]))")
        self.assertEqual(got, [["b", "a", "t"], ["a", "b", "t"], ["a", "b", "t"]])

    def test_due_pictures_alreadyin_and_step_vol(self):
        got = self.run_node("const it=[{id:'p',kind:'picture',status:'ok',file:'/f.png',t0:10,t1:20},{id:'m',kind:'picture',status:'ok',file:'/f.png',t0:10,t1:20,missing:true},"
                            "{id:'q',kind:'picture',status:'ask',file:'/f.png',t0:10,t1:20}];const k=[[0,100]];"
                            "const items=[{kind:'picture',start_word:1,end_word:2,file:'/a.png'},{kind:'text',start_word:3,end_word:3,text:'Hi'}];"
                            "const add=(kind,a,b,p)=>({op:'add',kind,start_word:a,end_word:b,params:p});"
                            "console.log(JSON.stringify([BX.duePictures(it,5,{kept:k}),BX.duePictures(it,8.6,{kept:k}),BX.duePictures(it,12,{kept:k}),BX.duePictures(it,20,{kept:k}),"
                            "BX.alreadyIn(items,[add('picture',1,2,{file:'/a.png'})]),BX.alreadyIn(items,[add('picture',1,2,{file:'/a.png'}),add('picture',3,4,{file:'/b.png'})]),"
                            "BX.alreadyIn(items,[add('text',3,3,{text:'Hi'})]),BX.alreadyIn(items,[add('text',3,3,{text:'Ho'})]),BX.alreadyIn(items,[]),"
                            "BX.stepVol([-40,0],-20,1),BX.stepVol([-40,0],0,1),BX.stepVol([-30,6],-30,-1),BX.stepVol([-30,6],-6,-1)]))")
        self.assertEqual(got, [[], ["p"], ["p"], [], True, False, True, False, False, -18, None, None, -8])

    def test_seek_for_makes_the_item_visible(self):
        got = self.run_node("const it={kind:'text',status:'ok',t0:4,t1:6};"
                            "console.log(JSON.stringify([BX.seekFor(it,5),BX.seekFor(it,1),BX.seekFor(it,6),BX.seekFor(it,3.99),"
                            "BX.seekFor({kind:'text',status:'ask',t0:4,t1:4.02},0),BX.seekFor({kind:'cut',t0:4,t1:6},0),"
                            "BX.seekFor({kind:'picture',status:'ok',t0:4,t1:null},9),BX.seekFor({kind:'picture',status:'ok',t0:4,t1:null},1)]))")
        self.assertEqual(got, [None, 4.05, 4.05, 4.05, 4.01, None, None, 4.05])

    def test_default_box(self):
        got = self.run_node("console.log(JSON.stringify([BX.itemBox({kind:'text',box:null}),BX.itemBox({kind:'picture',box:null}),"
                            "BX.itemBox({kind:'broll',box:{x:.1,y:.2,w:.3,h:.4}})]))")
        self.assertEqual(got, [steps_continue.PLACES["lower third"], {"x": 0, "y": 0, "w": 1, "h": 1}, {"x": .1, "y": .2, "w": .3, "h": .4}])

    def test_text_and_picture_fit_checks(self):
        got = self.run_node("console.log(JSON.stringify([BX.boxPx({x:.5,y:.25,w:.25,h:.5},{x:10,y:20,w:200,h:100})]))")
        self.assertEqual(got, [{"x": 110, "y": 45, "w": 50, "h": 50}])

    # ---- final review wave ----
    def test_drag_starts_after_8px(self):
        got = self.run_node("console.log(JSON.stringify([BX.dragStarted(3,3),BX.dragStarted(6,6),BX.dragStarted(-8,0),BX.dragStarted(0,7.9)]))")
        self.assertEqual(got, [False, True, True, False])

    def test_same_box(self):
        got = self.run_node("const b={x:.1,y:.2,w:.3,h:.4};console.log(JSON.stringify([BX.sameBox(b,{x:.1001,y:.2,w:.3,h:.4}),"
                            "BX.sameBox(b,{x:.12,y:.2,w:.3,h:.4}),BX.sameBox(b,null),BX.sameBox(null,null)]))")
        self.assertEqual(got, [True, False, False, False])

    def test_handles_move_out_per_axis_on_small_boxes(self):
        got = self.run_node("const f=BX.handleOffset;console.log(JSON.stringify([f(300,200),f(89,200),f(300,60),f(90,90),f(40,50)]))")
        self.assertEqual(got, [{"x": 0, "y": 0}, {"x": 22, "y": 0}, {"x": 0, "y": 22}, {"x": 0, "y": 0}, {"x": 22, "y": 22}])

    def test_drag_goes_on_only_for_the_selected_box(self):
        got = self.run_node("const k=BX.keepDrag;console.log(JSON.stringify([k('i1','i1',true,false,true,true),k('i1','i2',true,false,true,true),"
                            "k('i1',null,false,false,true,true),k('i1','i1',false,false,true,true),k('i1','i1',true,true,true,true),"
                            "k('i1','i1',true,false,false,true),k('i1','i1',true,false,true,false),k(null,'i1',true,false,true,true)]))")
        self.assertEqual(got, [True, False, False, False, False, False, False, False])

    def test_overlay_uses_them_and_keeps_the_dot_on_the_corner(self):
        o = open(os.path.join(HERE, "..", "overlay.js"), encoding="utf-8").read()
        self.assertIn("BX.keepDrag(", o)
        self.assertIn("BX.handleOffset(", o)
        self.assertNotIn("handlePad", o)
        self.assertIn("--dx", o)
        c = open(os.path.join(HERE, "..", "edit.css"), encoding="utf-8").read()
        self.assertRegex(c, r"\.ovh::after\{[^}]*var\(--dx")

    def test_note_tap_point(self):
        js = ("const f=(x,y,c)=>BX.noteTap(x,y,400,225,1600,900,c);"
              "console.log(JSON.stringify([f(200,100,true),f(200,200,true),f(200,200,false),"
              "BX.noteTap(5,100,600,300,1600,900,false),BX.noteTap(200,20,400,300,1600,900,false),BX.noteTap(200,150,400,300,1600,900,true)]))")
        got = self.run_node(js)
        self.assertEqual(got[0], {"x": 0.5, "y": 100 / 225})
        self.assertIsNone(got[1])                  # bottom 48 px with native controls
        self.assertEqual(got[2], {"x": 0.5, "y": 200 / 225})
        self.assertIsNone(got[3])                  # black bar left (400x300 element, 16:9 picture centred)
        self.assertIsNone(got[4])                  # black bar top
        self.assertEqual(got[5], {"x": 0.5, "y": 0.5})

    def test_inside_time_and_kept(self):
        got = self.run_node("console.log(JSON.stringify([BX.insideTime({kind:'text',t0:4,t1:6}),BX.insideTime({kind:'picture',t0:4,t1:4.02}),"
                            "BX.insideTime({kind:'cut',t0:4,t1:6}),BX.inKept([[0,3],[5,9]],4.05),BX.inKept([[0,3],[5,9]],6),BX.inKept([],1)]))")
        self.assertEqual(got, [4.05, 4.01, None, False, True, True])

    def test_draft_on_select(self):
        got = self.run_node("console.log(JSON.stringify([BX.draftOnSelect(null,'x'),BX.draftOnSelect({a:1},''),BX.draftOnSelect({a:1},'  \\n'),BX.draftOnSelect({a:1},'Hi')]))")
        self.assertEqual(got, ["ok", "drop", "drop", "refuse"])

    def test_field_refill_rule(self):
        got = self.run_node("console.log(JSON.stringify([BX.refillField('abc','abc','new'),BX.refillField('abcd','abc','new'),"
                            "BX.refillField('abc','abc','abc'),BX.refillField('','','x')]))")
        self.assertEqual(got, [True, False, False, True])

    def test_answer_op_saves_unsaved_typing(self):
        got = self.run_node("const t={id:'i1',kind:'text',text:'Old'},p={id:'i2',kind:'picture',text:''};"
                            "console.log(JSON.stringify([BX.answerOp(t,'Old'),BX.answerOp(t,'New'),BX.answerOp(t,null),BX.answerOp(p,'zzz')]))")
        self.assertEqual(got, [{"op": "ok", "id": "i1"}, {"op": "set_params", "id": "i1", "params": {"text": "New"}},
                               {"op": "ok", "id": "i1"}, {"op": "ok", "id": "i2"}])

@unittest.skipUnless(shutil.which("node"), "node not installed")
class LiveMedia(unittest.TestCase):
    """The page's clip and sound decisions, checked against the renderer's own functions."""
    def run_node(self, code):
        p = subprocess.run(["node", "-e", "const BX=require(%s);%s" % (json.dumps(os.path.abspath(JS)), code)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    KEPT = [[1.5, 4.0], [6.0, 10.0]]
    WORDS = [["a", 1.5, 2.0], ["b", 2.1, 2.6], ["c", 3.0, 3.9], ["d", 6.2, 6.8], ["e", 7.0, 7.4], ["f", 9.0, 9.9], ["g", 12.0, 12.5]]

    def test_out_time_and_speech_match_the_plan(self):
        ts = [0, 1.5, 2, 3.99, 4, 5, 6, 6.5, 9.9, 10, 11]
        got = self.run_node("console.log(JSON.stringify(%s.map(t=>BX.outTime(%s,t))))" % (ts, self.KEPT))
        self.assertEqual(got, [plan_mod.to_out(self.KEPT, t) for t in ts])
        words = [{"t0": w[1], "t1": w[2]} for w in self.WORDS]
        sp = self.run_node("console.log(JSON.stringify(BX.speechOut(%s,%s)))" % (json.dumps(self.WORDS), self.KEPT))
        want = plan_mod.speech_spans(words, self.KEPT)
        self.assertEqual(len(sp), len(want))
        for a, b in zip(sp, want):
            self.assertAlmostEqual(a[0], b[0], 5)
            self.assertAlmostEqual(a[1], b[1], 5)
        self.assertEqual(self.run_node("console.log(JSON.stringify(BX.outTime([],3.25)))"), 3.25)

    def test_duck_matches_the_render_expression(self):
        speech = [[1.0, 2.0], [2.4, 3.0], [8.0, 9.5]]
        expr = yt_render.duck_expr(speech)
        ts = [0, 0.7, 0.9, 1.0, 1.5, 2.1, 2.2, 2.7, 3.1, 3.3, 5, 7.9, 8.1, 9.6, 9.8]
        clip = lambda x, a, b: max(a, min(b, x))
        want = [eval(expr, {"clip": clip, "min": min, "t": t}) for t in ts]
        got = self.run_node("console.log(JSON.stringify(%s.map(t=>BX.duckGain(%s,t))))" % (ts, speech))
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, 4)
        self.assertEqual(self.run_node("console.log(BX.DUCK_DB)"), yt_render.DUCK_DB)
        self.assertAlmostEqual(self.run_node("console.log(BX.duckGain([[0,5]],2))"), 10 ** (yt_render.DUCK_DB / 20), 4)
        self.assertEqual(self.run_node("console.log(BX.duckGain([],2))"), 1)

    def test_music_volume_is_its_db_faded_and_ducked_effects_are_not(self):
        got = self.run_node("console.log(JSON.stringify([BX.audioVolume('music',-20,5,12,5,[]),BX.audioVolume('music',-20,0,12,0,[]),"
                            "BX.audioVolume('music',-20,0.75,12,0.75,[]),BX.audioVolume('music',-20,11.25,12,11.25,[]),"
                            "BX.audioVolume('music',-20,5,12,5,[[0,9]]),BX.audioVolume('sound',-6,5,12,5,[[0,9]]),"
                            "BX.audioVolume('sound',6,0,1,0,[]),BX.audioVolume('music',-20,2.5,3,2.5,[])]))")
        self.assertAlmostEqual(got[0], 0.1, 5)
        self.assertEqual(got[1], 0)
        self.assertAlmostEqual(got[2], 0.05, 5)          # half way through the 1.5 s fade in
        self.assertAlmostEqual(got[3], 0.05, 5)
        self.assertAlmostEqual(got[4], 0.1 * 10 ** (-14 / 20), 5)
        self.assertAlmostEqual(got[5], 10 ** (-6 / 20), 5)
        self.assertEqual(got[6], 1)                      # +6 dB cannot be louder than the element's own 1
        self.assertAlmostEqual(got[7], 0.1 * 0.5, 4)     # a 3 s item fades over 1 s: at 2.5 s it is half way out

    def test_fade_and_vol_ranges_match_the_plan(self):
        for kind, (lo, hi) in plan_mod.VOL_RANGE.items():
            self.assertTrue(lo < hi)
        self.assertEqual(self.run_node("console.log(BX.fadeGain(1.5,3))"), 1.0)      # fi = min(1.5, 1) = 1 -> the middle is full
        self.assertEqual(self.run_node("console.log(BX.fadeGain(0,0))"), 1)

    def test_loop_time_and_drift(self):
        got = self.run_node("console.log(JSON.stringify([BX.loopTime(7,3),BX.loopTime(2,3),BX.loopTime(-1,3),BX.loopTime(5,NaN),BX.loopTime(5,0),BX.loopTime(3,3),"
                            "BX.fixTime(1,1.2,true,0),BX.fixTime(1,1.4,true,0),BX.fixTime(1,1.1,false,0),BX.fixTime(0.1,2.95,true,3),BX.fixTime(0.1,2.5,true,3)]))")
        self.assertEqual(got, [1, 2, 0, 5, 5, 0, None, 1.4, 1.1, None, 2.5])

    def test_the_main_video_is_the_clock(self):
        got = self.run_node("const f=BX.shouldPlay;console.log(JSON.stringify([f({paused:false}),f({paused:true}),f({paused:false,waiting:true}),"
                            "f({paused:false,seeking:true}),f({paused:false,hidden:true}),f(null)]))")
        self.assertEqual(got, [True, False, False, False, False, False])

    def items(self):
        mk = lambda i, k, t0, t1, **kw: dict({"id": i, "kind": k, "status": "ok", "file": "/videos/x/" + i, "t0": t0, "t1": t1, "missing": False}, **kw)
        return [mk("c1", "broll", 2.0, 3.5), mk("c2", "broll", 2.5, 3.9), mk("c3", "broll", 2.2, 3.0), mk("c4", "broll", 7.0, 9.0),
                mk("m1", "music", 2.0, 9.0), mk("s1", "sound", 3.0, 3.2), mk("m2", "music", 7.0, 8.0), mk("s2", "sound", 6.0, 6.1),
                mk("p1", "picture", 2.0, 3.0), mk("x1", "broll", 2.0, 3.0, status="ask"), mk("x2", "broll", 2.0, 3.0, missing=True)]

    def due(self, t, extra=""):
        return self.run_node("console.log(JSON.stringify(BX.dueMedia(%s,%s,{kept:%s%s})))" % (json.dumps(self.items()), t, self.KEPT, extra))

    # output times of the fixture: c1 0.5-2.0, c2 1.0-2.4, c3 0.7-1.5, c4 3.5-5.5, m1 0.5-5.5, s1 1.5-1.7, m2 3.5-4.5, s2 2.5-2.6
    def test_due_media_near_time_at_most_two_clips_three_audio(self):
        d = self.due(2.6)                                  # out 1.1: three clips run, the earliest two are kept
        self.assertEqual(d["clips"], ["c1", "c3"])
        self.assertEqual(d["audio"], ["m1", "s1", "s2"])   # music runs; s1 and s2 are within 1.5 s of their start
        d = self.due(1.5)                                  # out 0: nothing runs yet, c1 and c3 are the nearest
        self.assertEqual(d["clips"], ["c1", "c3"])
        self.assertEqual(d["audio"], ["m1", "s1"])         # s2 starts at 2.5, more than 1.5 s away

    def test_due_media_leaves_ask_missing_pictures_and_far_items(self):
        for t in (0, 1.5, 2.6, 3.5, 7.2, 9.5):
            d = self.due(t)
            for gone in ("x1", "x2", "p1"):
                self.assertNotIn(gone, d["clips"] + d["audio"])
        self.assertEqual(self.due(9.9), {"clips": [], "audio": ["s1", "s2"]})     # only sounds that could still be playing

    def test_running_ones_come_before_ones_only_near_and_overrun_sounds_last(self):
        d = self.due(7.2)                                  # out 3.7
        self.assertEqual(d["clips"], ["c4"])
        self.assertEqual(d["audio"], ["m1", "m2", "s1"])   # s1 and s2 are past their planned end: after the running ones

    def test_a_sound_runs_past_its_end_until_it_ends(self):
        self.assertEqual(self.due(3.3)["audio"], ["m1", "s2", "s1"])       # out 1.8: s1 planned to end at 1.7 but plays to its own length
        self.assertEqual(self.due(3.3, ",ended:{s1:true}")["audio"], ["m1", "s2"])
        self.assertEqual(self.due(3.3, ",lens:{s1:0.1}")["audio"], ["m1", "s2"])
        self.assertEqual(self.due(3.3, ",lens:{s1:5}")["audio"], ["m1", "s2", "s1"])

    def test_clip_offset_skips_cuts_like_the_render(self):
        it = {"t0": 3.0, "t1": 8.0}
        got = self.run_node("console.log(JSON.stringify([BX.clipOffset(%s,%s,3.5),BX.clipOffset(%s,%s,6.5),BX.clipOffset(%s,%s,2)]))"
                            % (self.KEPT, json.dumps(it), self.KEPT, json.dumps(it), self.KEPT, json.dumps(it)))
        self.assertEqual(got[0], 0.5)
        self.assertEqual(got[1], 1.0 + 0.5)               # 1 s kept before the cut, then 0.5 s after it
        self.assertEqual(got[2], -1.0)                 # before its start: negative = not started yet

    def test_split_span_matches_the_model(self):
        import editmodel
        cases = [(0, 5, 3), (2, 8, 3), (4, 4, 1), (0, 6, 2), (0, 9, 4)]
        got = self.run_node("console.log(JSON.stringify(%s.map(c=>BX.splitSpan(c[0],c[1],c[2]))))" % json.dumps(cases))
        for c, g in zip(cases, got):
            self.assertEqual([tuple(x) for x in g], editmodel.split_span(*c))
        self.assertEqual(self.run_node("console.log(JSON.stringify([BX.splitSpan(3,4,3),BX.splitSpan(0,3,0)]))"), [None, None])

    def test_insert_ops(self):
        words = [[str(i), float(i), i + 0.9] for i in range(8)]
        d = {"kind": "picture", "a": 0, "b": 5, "box": {"x": 0.5, "y": 0.1, "w": 0.44, "h": 0.8}, "layer": "front"}
        got = self.run_node("console.log(JSON.stringify(BX.insertOps(%s,['/videos/a.png','/videos/b.png'],%s,8)))" % (json.dumps(d), json.dumps(words)))
        self.assertEqual([(o["start_word"], o["end_word"], o["params"]["file"]) for o in got], [(0, 2, "/videos/a.png"), (3, 5, "/videos/b.png")])
        self.assertTrue(all(o["op"] == "add" and o["kind"] == "picture" and o["params"]["box"]["x"] == 0.5 for o in got))
        self.assertTrue(all("t0" not in o and "layer" not in o["params"] for o in got))
        d = dict(d, exact=True, t0=0.25, t1=5.5, layer="behind", box=None)
        got = self.run_node("console.log(JSON.stringify(BX.insertOps(%s,['/videos/a.png','/videos/b.png'],%s,8)))" % (json.dumps(d), json.dumps(words)))
        self.assertEqual([(o["t0"], o["t1"]) for o in got], [(0.25, 2.9), (3.0, 5.5)])
        self.assertTrue(all(o["params"]["layer"] == "behind" and "box" not in o["params"] for o in got))
        d = {"kind": "music", "a": 1, "b": 6}
        got = self.run_node("console.log(JSON.stringify(BX.insertOps(%s,['/videos/m.mp3'],%s,8)))" % (json.dumps(d), json.dumps(words)))
        self.assertEqual([(o["kind"], o["start_word"], o["end_word"]) for o in got], [("music", 1, 6)])
        d = {"kind": "sound", "a": 2, "b": 6, "exact": True, "t0": 2.3, "t1": 6.1}
        got = self.run_node("console.log(JSON.stringify(BX.insertOps(%s,['/videos/s.wav'],%s,8)))" % (json.dumps(d), json.dumps(words)))
        self.assertEqual([(o["start_word"], o["end_word"]) for o in got], [(2, 2)])
        self.assertAlmostEqual(got[0]["t0"], 2.3)
        self.assertGreater(got[0]["t1"], got[0]["t0"])
        d = {"kind": "broll", "a": 0, "b": 1, "sound": True}
        got = self.run_node("console.log(JSON.stringify(BX.insertOps(%s,['/videos/a.mp4','/videos/b.mp4','/videos/c.mp4'],%s,8)))" % (json.dumps(d), json.dumps(words)))
        self.assertIsNone(got)                                              # 3 files, 2 words
        got = self.run_node("console.log(JSON.stringify(BX.insertOps(%s,['/videos/a.mp4'],%s,8)))" % (json.dumps(d), json.dumps(words)))
        self.assertTrue(got[0]["params"]["sound"])

