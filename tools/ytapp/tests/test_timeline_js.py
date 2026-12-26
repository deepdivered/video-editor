import json, os, shutil, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.path.join(HERE, "..", "timeline.js")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class TimelineJs(unittest.TestCase):
    def run_node(self, code):
        p = subprocess.run(["node", "-e", "const TL=require(%s);%s" % (json.dumps(os.path.abspath(JS)), code)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_viewmap_hidden_cuts_closes_up(self):
        got = self.run_node("const m=TL.viewMap([[1.5,8]],10,false);"
                            "console.log(JSON.stringify([m.toView(1.5),m.toView(8),m.toView(0.5),m.toSource(3),m.length,m.toView(9)]))")
        self.assertEqual(got, [0, 6.5, 0, 4.5, 6.5, 6.5])

    # ---- phrases: readable text on the words row (Ed 2026-12-21: no squashed word boxes) ----
    PH = ("const M=s=>s.length*7;const W=(n,d,txt)=>Array.from({length:n},(_,i)=>[txt||'word'+(i%10),i*d,i*d+d*0.9]);"
          "const id=(n)=>TL.viewMap([[0,n]],n,false);")

    def test_phrases_show_every_word_whole_at_normal_speech(self):
        got = self.run_node(self.PH + "const w=W(300,0.33);const p=TL.phrases(w,id(99),60,M);"
                            "const seen=p.flatMap(q=>q.words.map(x=>x.i));"
                            "console.log(JSON.stringify([seen.length,p.some(q=>q.more),"
                            "p.every(q=>q.words.every(x=>x.dx+x.w<=q.width+0.01&&x.line<3))]))")
        self.assertEqual(got, [300, False, True])

    def test_phrases_never_overlap_and_start_at_their_time(self):
        got = self.run_node(self.PH + "const w=W(200,0.3);const p=TL.phrases(w,id(60),60,M);let ok=true;"
                            "p.forEach((q,k)=>{if(Math.abs(q.x-w[q.words[0].i][1]*60)>0.01)ok=false;"
                            "if(k&&p[k-1].x+p[k-1].width>q.x+0.01)ok=false});console.log(JSON.stringify(ok))")
        self.assertTrue(got)

    def test_phrases_zoomed_out_say_more(self):
        got = self.run_node(self.PH + "const p=TL.phrases(W(300,0.33),id(99),5,M);"
                            "console.log(JSON.stringify([p.every(q=>q.more||q.words.length>0),p.some(q=>q.more)]))")
        self.assertEqual(got, [True, True])

    def test_phrases_leave_out_cut_words(self):
        got = self.run_node(self.PH + "const w=W(20,0.5);const m=TL.viewMap([[0,2],[6,10]],10,false);"
                            "console.log(JSON.stringify(TL.phrases(w,m,60,M).flatMap(q=>q.words.map(x=>x.i))))")
        self.assertEqual(got, [0, 1, 2, 3, 12, 13, 14, 15, 16, 17, 18, 19])

    def test_words_between_times(self):
        got = self.run_node("const w=[['a',0,1],['b',1,2],['c',5,6]];const f=(a,b)=>TL.wordsBetween(w,a,b);"
                            "console.log(JSON.stringify([f(0.5,1.5),f(1,2),f(3,4),f(7,8),f(0,9)]))")
        self.assertEqual(got, [[0, 1], [1, 1], [1, 1], [2, 2], [0, 2]])

    def test_word_at_point_picks_the_word_under_the_finger(self):
        got = self.run_node(self.PH + "const p=TL.phrases(W(30,0.33),id(10),60,M);const q=p[0];const x=q.words.find(a=>a.line===1);"
                            "console.log(JSON.stringify([x.i,TL.wordAtPoint(p,q.x+x.dx+x.w/2,1),TL.wordAtPoint(p,q.x+q.words[0].dx+2,0),TL.wordAtPoint([],5,0)]))")
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[2:], [0, -1])

    def test_viewmap_two_spans_and_cut_point(self):
        got = self.run_node("const m=TL.viewMap([[0,2],[5,8]],10,false);"
                            "console.log(JSON.stringify([m.length,m.toView(3),m.toView(6),m.toSource(1),m.toSource(3),m.toSource(99)]))")
        self.assertEqual(got, [5, 2, 3, 1, 6, 8])

    def test_viewmap_empty_kept_is_zero(self):
        got = self.run_node("const m=TL.viewMap([],10,false);console.log(JSON.stringify([m.length,m.toView(4),m.toSource(1)]))")
        self.assertEqual(got[:2], [0, 0])

    def test_viewmap_show_cuts_is_identity(self):
        got = self.run_node("const m=TL.viewMap([[1.5,8]],10,true);"
                            "console.log(JSON.stringify([m.length,m.toView(0.5),m.toView(9),m.toSource(3)]))")
        self.assertEqual(got, [10, 0.5, 9, 3])

    def test_visible_words_on_12415_words_returns_only_window(self):
        got = self.run_node("const w=[];for(let i=0;i<12415;i++)w.push(['w',i*0.35,i*0.35+0.3]);"
                            "const m=TL.viewMap([[0,4400]],4400,false);"
                            "const r=TL.visibleWords(w,m,600,610);"
                            "console.log(JSON.stringify({n:r.length,first:w[r[0]][1],last:w[r[r.length-1]][2]}))")
        self.assertTrue(26 <= got["n"] <= 32, got)
        self.assertGreaterEqual(got["first"], 599)
        self.assertLessEqual(got["last"], 611)

    def test_visible_words_skips_words_inside_hidden_cuts(self):
        got = self.run_node("const w=[];for(let i=0;i<20;i++)w.push(['w',i,i+0.9]);"
                            "const m=TL.viewMap([[0,5],[10,20]],20,false);"
                            "console.log(JSON.stringify(TL.visibleWords(w,m,4,8)))")
        self.assertEqual(got, [4, 10, 11, 12, 13])

    def test_word_at_view(self):
        got = self.run_node("const w=[['a',0,1],['b',1.5,2],['c',5,6]];const m=TL.viewMap([[0,6]],6,true);"
                            "console.log(JSON.stringify([TL.wordAtView(w,m,0.5),TL.wordAtView(w,m,1.4),TL.wordAtView(w,m,4),TL.wordAtView(w,m,99),TL.wordAtView([],m,1)]))")
        self.assertEqual(got, [0, 1, 2, 2, -1])

    def test_rows_hide_empty_and_keep_order(self):
        got = self.run_node("""
const it=(kind,row)=>({id:kind,kind,row});
console.log(JSON.stringify([
 TL.rowsInUse([],[],false),
 TL.rowsInUse([it('music','music'),it('mute','audio'),it('picture','overlays')],[{t:1}],false),
 TL.rowsInUse([it('cut','clips')],[],false),
 TL.rowsInUse([it('cut','clips')],[],true),
 TL.rowsInUse([it('intro','clips')],[],false)]))""")
        self.assertEqual(got[0], ["words"])
        self.assertEqual(got[1], ["words", "audio", "overlays", "music", "notes"])
        self.assertEqual(got[2], ["words"])
        self.assertEqual(got[3], ["words", "clips"])
        self.assertEqual(got[4], ["words", "clips"])

    def test_cut_blocks_hidden_unless_show_cuts(self):
        got = self.run_node("""
const items=[{id:'c1',kind:'cut',row:'clips',t0:2,t1:4,status:'ok',label:'Cut'},{id:'m1',kind:'mute',row:'audio',t0:5,t1:6,status:'ok',label:'Mute'}];
const kept=[[0,2],[4,10]];
const a=TL.blocks(items,TL.viewMap(kept,10,false),false), b=TL.blocks(items,TL.viewMap(kept,10,true),true);
console.log(JSON.stringify([a,b]))""")
        a, b = got
        self.assertEqual([x["id"] for x in a], ["m1"])
        self.assertEqual((a[0]["v0"], a[0]["v1"]), (3, 4))
        self.assertEqual([x["id"] for x in b], ["c1", "m1"])
        self.assertEqual((b[0]["v0"], b[0]["v1"], b[0]["row"], b[0]["kind"]), (2, 4, "clips", "cut"))

    def test_ask_cut_visible_as_thin_marker_when_cuts_hidden(self):
        got = self.run_node("""
const items=[{id:'c1',kind:'cut',row:'clips',t0:2,t1:4,status:'ok',label:'Cut'},{id:'c2',kind:'cut',row:'clips',t0:6,t1:6,status:'ask',label:'Cut'}];
const m=TL.viewMap([[0,2],[4,10]],10,false);
console.log(JSON.stringify([TL.blocks(items,m,false),TL.rowsInUse([items[0]],[],false),TL.rowsInUse(items,[],false)]))""")
        b, r0, r1 = got
        self.assertEqual([x["id"] for x in b], ["c2"])
        self.assertTrue(b[0]["thin"])
        self.assertEqual((b[0]["v0"], b[0]["v1"], b[0]["row"], b[0]["status"]), (4, 4, "clips", "ask"))
        self.assertEqual(r0, ["words"])
        self.assertEqual(r1, ["words", "clips"])

    def test_item_fully_cut_is_thin_marker(self):
        got = self.run_node("""
const items=[{id:'m1',kind:'mute',row:'audio',t0:2.5,t1:3.5,status:'ok',label:'Mute'}];
const m=TL.viewMap([[0,2],[4,10]],10,false);
console.log(JSON.stringify(TL.blocks(items,m,false)))""")
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["thin"])
        self.assertEqual(got[0]["v0"], got[0]["v1"])
        self.assertEqual(got[0]["v0"], 2)

    def test_intro_outro_fixed_slots_labelled_by_file(self):
        got = self.run_node("""
const items=[{id:'i',kind:'intro',row:'clips',t0:0,t1:0,file:'/x/intro.mp4',label:'Intro: intro'},{id:'o',kind:'outro',row:'clips',t0:9,t1:9,file:'out.mp4',label:'Outro: out'}];
console.log(JSON.stringify(TL.blocks(items,TL.viewMap([[0,10]],10,false),false)))""")
        self.assertEqual((got[0]["v0"], got[0]["v1"], got[0]["slot"], got[0]["label"]), (0, 0, "before", "intro.mp4"))
        self.assertEqual((got[1]["v0"], got[1]["v1"], got[1]["slot"], got[1]["label"]), (10, 10, "after", "out.mp4"))
        self.assertFalse(got[0].get("thin"))

    def test_handle_hit_44px(self):
        got = self.run_node("""
const b={v0:2,v1:6};
console.log(JSON.stringify([TL.handleHit(b,120,20,0),TL.handleHit(b,100,20,0),TL.handleHit(b,142,20,0),TL.handleHit(b,150,20,0),TL.handleHit(b,300,20,0),
 TL.handleHit({v0:2,v1:2.1},50,20,0),TL.handleHit({v0:2,v1:2.1},40,20,0),TL.handleHit(b,45,20,10)]))""")
        # start x=40, end x=120

        self.assertEqual(got[0], "end")
        self.assertEqual(got[1], "end")   # 100 is 20 from end (120), 60 from start
        self.assertIsNone(got[3])
        self.assertIsNone(got[4])
        self.assertEqual(got[5], "end")   # x=50: start 40 (10), end 42 (8) -> nearer end
        self.assertEqual(got[6], "start")  
        
    def test_nudge_clamps(self):
        got = self.run_node("""
const w=new Array(10).fill(['w',0,1]);
console.log(JSON.stringify([
 TL.nudge(w,{start_word:3,end_word:5},'end',1),TL.nudge(w,{start_word:3,end_word:5},'end',-1),
 TL.nudge(w,{start_word:3,end_word:5},'start',-1),TL.nudge(w,{start_word:5,end_word:5},'start',1),
 TL.nudge(w,{start_word:5,end_word:5},'end',-1),TL.nudge(w,{start_word:0,end_word:9},'end',1),
 TL.nudge(w,{start_word:0,end_word:9},'start',-1)]))""")
        self.assertEqual(got, [
            {"start_word": 3, "end_word": 6}, {"start_word": 3, "end_word": 4},
            {"start_word": 2, "end_word": 5}, {"start_word": 5, "end_word": 5},
            {"start_word": 5, "end_word": 5}, {"start_word": 0, "end_word": 9},
            {"start_word": 0, "end_word": 9}])

    def test_pick_axis(self):
        got = self.run_node("console.log(JSON.stringify([TL.pickAxis(3,4),TL.pickAxis(20,5),TL.pickAxis(20,15),TL.pickAxis(-20,5),TL.pickAxis(2,30),TL.pickAxis(0,-12)]))")
        self.assertEqual(got, [None, "x", None, "x", "y", "y"])

    # ---- undo of the box / text / answer ops: put the whole item back exactly ----
    def test_set_params_ok_and_put_invert_to_put_of_the_previous_item(self):
        got = self.run_node("const prev={id:'i1',kind:'text'};console.log(JSON.stringify(['set_params','ok','put'].map(n=>"
                            "TL.invertOne({op:n,id:'i1'},{prev:prev},{items:[]}))))")
        self.assertEqual(got, [{"op": "put", "item": {"id": "i1", "kind": "text"}}] * 3)

    def test_undo_of_a_box_drag_restores_the_item_exactly(self):
        sys.path.insert(0, os.path.join(HERE, ".."))
        sys.path.insert(0, os.path.join(HERE, "..", ".."))
        import editmodel as em
        item = {"id": "i1", "kind": "text", "start_word": 1, "end_word": 2, "status": "ask", "question": "Say what?", "by": "claude",
                "source": "claude", "pick": {"gallery": "g1"}, "extra": [1, {"a": 2}], "params": {"text": "Hi", "pos": "left", "k": {"z": 1}}}
        ed = {"words": [{"w": "a", "t0": float(i), "t1": i + .9} for i in range(4)], "items": [json.loads(json.dumps(item))],
              "notes": [], "deleted": [], "src": {"duration": 5.0}}
        for op in ({"op": "set_params", "id": "i1", "params": {"box": {"x": .1, "y": .1, "w": .5, "h": .5}}},
                   {"op": "ok", "id": "i1"}):
            work = json.loads(json.dumps(ed))
            res = em.apply_ops(work, [op], "now")
            inv = self.run_node("console.log(JSON.stringify(TL.invertAll(%s,%s,{items:[]})))" % (json.dumps([op]), json.dumps(res)))
            self.assertEqual(inv[0]["op"], "put")
            em.apply_ops(work, inv, "now")
            self.assertEqual(work["items"], ed["items"])

    def test_blocks_carry_a_missing_file(self):
        got = self.run_node("""const items=[{id:'a',kind:'picture',t0:1,t1:2,status:'ok',label:'P',missing:true},{id:'b',kind:'music',t0:1,t1:2,status:'ok',label:'M'}];
console.log(JSON.stringify(TL.blocks(items,TL.viewMap([[0,10]],10,false),false).map(b=>b.missing)))""")
        self.assertEqual(got, [True, False])


if __name__ == "__main__":
    unittest.main()

    # ---- notes (part C): states, colours, links, delete plan, outcome ----
    TH = "const th=[{at:'x',text:'a'}];"

    def test_note_state_and_flag(self):
        got = self.run_node(self.TH + "const f=TL.noteFlag;console.log(JSON.stringify(["
                            "f({status:'open',thread:th}),f({status:'open',thread:th,seen:1,reply:'Which?'}),"
                            "f({status:'open',thread:th.concat(th),seen:1,reply:'Which?'}),f({status:'open',thread:th,seen:1}),"
                            "f({status:'done',thread:th,seen:1,reply:'Done.'}),TL.noteState({status:'open',thread:th,seen:'x'})]))")
        self.assertEqual([g["state"] for g in got], ["new", "needs", "new", "open", "done", "new"])
        self.assertEqual((got[0]["color"], got[0]["mark"]), ("#e80", ""))          # never sent: orange
        self.assertEqual((got[1]["color"], got[1]["mark"]), ("#ffd84d", "❓"))      # needs you: yellow
        self.assertEqual((got[4]["mark"], got[4]["alpha"] < 1), ("✓", True))        # done: dim
        self.assertEqual(got[2]["color"], "#e80")                                  # Ed replied: new for Claude again

    def test_ask_notes_lists_only_those_needing_ed(self):
        got = self.run_node(self.TH + "console.log(JSON.stringify(TL.askNotes([{id:'a',status:'open',thread:th,seen:1,reply:'?'},"
                            "{id:'b',status:'open',thread:th},{id:'c',status:'done',thread:th,seen:1,reply:'ok'}]).map(n=>n.id)))")
        self.assertEqual(got, ["a"])

    def test_note_links_target_and_what_it_made(self):
        got = self.run_node("const it=[{id:'i1'},{id:'i2',note:'n1'},{id:'i3',note:'n2'}];"
                            "console.log(JSON.stringify([TL.noteLinks({id:'n1',status:'open',target:'i1'},it),TL.noteLinks({id:'n1',status:'open',target:'i2'},it),"
                            "TL.noteLinks({id:'n1',status:'open',target:'gone'},it),TL.noteLinks({id:'n1',status:'done',target:'i1'},it),TL.linkedItems(it,'n2').map(x=>x.id)]))")
        self.assertEqual(got, [["i1", "i2"], ["i2"], ["i2"], [], ["i3"]])

    def test_delete_plan_is_one_undoable_step(self):
        js = ("const it=[{id:'i1',note:'n1',by:'claude'},{id:'i2',note:'n1',by:'ed'},{id:'i3',note:'n1',by:'claude'},{id:'i4',by:'claude'}];"
              "const p=TL.deletePlan(it,'n1','i3');"
              "const res=[{item:{id:'i1',note:'n1'}},{note:{id:'n1',thread:[]}}];"
              "console.log(JSON.stringify([p.made,p.kept,p.noteOps,p.bothOps,TL.invertAll(p.bothOps,res,{items:it})]))")
        got = self.run_node(js)
        self.assertEqual(got[0], ["i1"])                       # i2 is Ed's now, i3 is what the note sits on
        self.assertEqual(got[1], ["i2"])
        self.assertEqual(got[2], [{"op": "note_delete", "id": "n1"}])
        self.assertEqual(got[3], [{"op": "delete", "id": "i1"}, {"op": "note_delete", "id": "n1"}])
        self.assertEqual(got[4], [{"op": "note_restore", "note": {"id": "n1", "thread": []}},
                                  {"op": "restore", "item": {"id": "i1", "note": "n1"}}])      # old ids and links come back

    def test_note_outcome_counts_from_the_notes(self):
        js = ("const n=[{status:'done',processed_at:'2026-12-21T10:31:05Z'},{status:'open',processed_at:'2026-12-21T10:31:05Z'},"
              "{status:'open',processed_at:'2026-12-21T10:31:05Z'},{status:'done',processed_at:'2026-12-21T09:00:00Z'},{status:'open'}];"
              "console.log(JSON.stringify([TL.noteOutcome(n,'2026-12-21T10:30:00'),TL.noteOutcome(n,'2026-12-21T10:31:05'),"
              "TL.noteOutcome(n,'2026-12-21T11:00:00'),TL.noteOutcome(n,null),TL.noteOutcome([],'2026-12-21T10:30:00')]))")
        got = self.run_node(js)
        self.assertEqual(got[0], {"done": 1, "need": 2, "text": "Claude did 1, 2 need you"})
        self.assertEqual(got[1]["text"], "Claude did 1, 2 need you")        # the same second counts
        self.assertEqual(got[2:], [None, None, None])                       # nothing answered / unknown: say nothing

    def test_thread_rows_put_the_reply_after_what_claude_read(self):
        got = self.run_node("const L=t=>({at:'x',text:t});const f=n=>TL.threadRows(n).map(r=>r.reply?'R':r.line.text).join('|');"
                            "console.log(JSON.stringify([f({thread:[L('a'),L('b')],seen:1,reply:'?'}),f({thread:[L('a')],seen:1,reply:'?'}),"
                            "f({thread:[L('a'),L('b')],reply:'?'}),f({thread:[L('a')],seen:1,reply:''}),f({thread:[L('a'),L('b')],seen:9,reply:'?'})]))")
        self.assertEqual(got, ["a|R|b", "a|R", "R|a|b", "a", "a|b|R"])

    def test_short_time_is_local_and_short(self):
        got = self.run_node("process.env.TZ='UTC';console.log(JSON.stringify([TL.shortTime('2026-12-25T13:00:00+00:00'),TL.shortTime('2026-01-02T09:05:00Z'),TL.shortTime('junk'),TL.shortTime(null)]))")
        self.assertEqual(got, ["Dec 25, 1:00 PM", "Jan 2, 9:05 AM", "junk", ""])

    def test_rev_check_drops_old_and_resets_on_foreign_changes(self):
        got = self.run_node("console.log(JSON.stringify([TL.revCheck(5,4),TL.revCheck(5,5),TL.revCheck(5,6),TL.revCheck(null,3),TL.revCheck(5,undefined)]))")
        self.assertEqual(got, ["drop", "same", "reset", "same", "same"])

    def test_leave_it_note_status_is_undoable(self):
        got = self.run_node("console.log(JSON.stringify(TL.invertAll([{op:'note_status',id:'n1',status:'done'}],[{prev:'open'}],{items:[]})))")
        self.assertEqual(got, [{"op": "note_status", "id": "n1", "status": "open"}])

