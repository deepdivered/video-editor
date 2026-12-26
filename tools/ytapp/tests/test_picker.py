import json, os, re, shutil, subprocess, sys, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
JS = os.path.abspath(os.path.join(HERE, "..", "picker.js"))
CSS = os.path.abspath(os.path.join(HERE, "..", "picker.css"))
sys.path.insert(0, os.path.join(HERE, ".."))
import server

FAKE_DOM = r"""
const listeners = {};
class FE {
  constructor(tag) { this.tagName = tag; this.className = ""; this.children = []; this.parentNode = null; this.hidden = false;
    this.disabled = false; this.value = ""; this.style = {}; this.attrs = {}; this.ls = {}; this._text = ""; this.src = ""; }
  get firstChild() { return this.children[0] || null; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(""); }
  set textContent(t) { this._text = String(t); this.children = []; }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  removeChild(c) { this.children = this.children.filter(x => x !== c); c.parentNode = null; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(t, f) { (this.ls[t] = this.ls[t] || []).push(f); }
  fire(t, ev) { (this.ls[t] || []).forEach(f => f(ev || {})); }
  click() { this.fire("click"); }
  find(pred, out = []) { if (pred(this)) out.push(this); this.children.forEach(c => c.find(pred, out)); return out; }
}
const has = (e, cls) => (" " + e.className + " ").includes(" " + cls + " ");
const calls = {fetch: [], back: 0, push: 0, store: {}, popAfter: 0};
global.document = { body: new FE("body"), createElement: t => new FE(t),
  addEventListener: (t, f) => (listeners["d" + t] = listeners["d" + t] || []).push(f),
  removeEventListener: (t, f) => { listeners["d" + t] = (listeners["d" + t] || []).filter(x => x !== f); } };
global.window = { fetch: (u, init) => calls.fetch.push([u, init]) && routes(u, init),
  localStorage: { getItem: k => (k in calls.store ? calls.store[k] : null), setItem: (k, v) => { calls.store[k] = v; } },
  history: { pushState: () => { calls.push++; }, back: () => { calls.back++; setTimeout(() => emit('wpopstate', {type: 'popstate'}), calls.popAfter || 1); } },
  addEventListener: (t, f) => (listeners["w" + t] = listeners["w" + t] || []).push(f),
  removeEventListener: (t, f) => { listeners["w" + t] = (listeners["w" + t] || []).filter(x => x !== f); } };
const emit = (k, ev) => (listeners[k] || []).slice().forEach(f => f(ev || {}));
const reply = (obj, ok = true, status = 200) => Promise.resolve({ ok, status, json: () => Promise.resolve(obj) });
const tick = () => new Promise(r => setTimeout(r, 5));
const P = require(%s);
let routes = () => reply({});
const q = () => document.body.children[0];
const tiles = () => q().find(e => has(e, "pk-tile"));
const byText = (cls, t) => q().find(e => has(e, cls) && e.textContent === t)[0];
const out = v => console.log(JSON.stringify(v));
(async () => { %s })().catch(e => { console.error(e); process.exit(1); });
"""

LIST = ("{folders:[{name:'sub',dir:'library/photos/sub'}],files:["
        "{name:'a.png',path:'library/photos/a.png',kind:'picture',size:1,mtime:2,license:null},"
        "{name:'b #1.png',path:'library/photos/b #1.png',kind:'picture',size:1,mtime:1,license:{source:'Pexels',url:'',license:'CC0',author:'Ann'}}]}")


@unittest.skipUnless(shutil.which("node"), "node not installed")
class PickerJs(unittest.TestCase):
    def node(self, code, check=True):
        p = subprocess.run(["node", "-e", FAKE_DOM % (json.dumps(JS), code)], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def test_toggle_keeps_tap_order(self):
        got = self.node("out([P.toggle([],'a'),P.toggle(['a'],'b'),P.toggle(['a','b','c'],'b'),P.toggle(['a'],'a')])")
        self.assertEqual(got, [["a"], ["a", "b"], ["a", "c"], []])

    def test_toggle_does_not_change_its_input(self):
        self.assertEqual(self.node("const l=['x','y'];P.toggle(l,'z');P.toggle(l,'x');out(l)"), ["x", "y"])

    def test_crumbs(self):
        got = self.node("out([P.crumbs(''),P.crumbs('library/music/a b/'),P.crumbs('/x//y')])")
        self.assertEqual(got[0], [{"name": "Videos", "dir": ""}])
        self.assertEqual(got[1], [{"name": "Videos", "dir": ""}, {"name": "library", "dir": "library"},
                                  {"name": "music", "dir": "library/music"}, {"name": "a b", "dir": "library/music/a b"}])
        self.assertEqual([c["dir"] for c in got[2]], ["", "x", "x/y"])

    def test_start_folders_and_memory_key(self):
        got = self.node("out([P.startDir({kinds:['picture']}),P.startDir({kinds:['video']}),P.startDir({kinds:['audio']}),"
                        "P.startDir({kinds:['audio'],start:'library/sounds'}),P.memoryKey({kinds:['picture']}),"
                        "P.memoryKey({kinds:['audio'],start:'library/sounds'}),P.uploadKind('x.MP3','library/sounds'),"
                        "P.uploadKind('x.mp3','library/music'),P.uploadKind('x.txt','')])")
        self.assertEqual(got, ["library/photos", "library/broll", "library/music", "library/sounds", "ytpicker_picture",
                               "ytpicker_sounds", {"kind": "audio", "up": "sound"}, {"kind": "audio", "up": "music"}, None])

    def test_choose_in_tap_order_and_back_state_removed(self):
        got = self.node("document.body.style.overflow='';routes=u=>reply(%s);const p=P.open({kinds:['picture'],multi:true,start:'library/photos',title:'Pick'});"
                        "await tick();const t=tiles();const names=t.map(x=>x.textContent);"
                        "t[2].click();t[1].click();const sel=byText('pk-go','Select (2)');"
                        "const badges=q().find(e=>has(e,'pk-badge')&&!e.hidden).map(e=>e.textContent);"
                        "sel.click();const r=await p;out({names,badges,r,push:calls.push,back:calls.back,store:calls.store,"
                        "url:calls.fetch[0][0],gone:document.body.children.length,ov:document.body.style.overflow,lock:0})" % LIST)
        self.assertTrue(got["names"][0].endswith("sub"))                                      # the folder comes first
        self.assertEqual(sorted(got["badges"]), ["\u2713 1", "\u2713 2"])
        self.assertEqual([x["name"] for x in got["r"]], ["b #1.png", "a.png"])      # b was tapped first (grid order a, b)
        self.assertEqual(got["r"][0], {"path": "library/photos/b #1.png", "kind": "picture", "name": "b #1.png",
                                       "license": {"source": "Pexels", "url": "", "license": "CC0", "author": "Ann"}})
        self.assertEqual((got["push"], got["back"], got["gone"]), (1, 1, 0))
        self.assertEqual(got["ov"], "")
        self.assertIn("dir=library%2Fphotos", got["url"])
        self.assertIn("kinds=picture", got["url"])

    def test_thumbnail_url_carries_mtime(self):
        got = self.node("routes=u=>reply({folders:[],files:[{name:'a b.png',path:'library/photos/a b.png',kind:'picture',mtime:1700000000.5}]});"
                        "const p=P.open({kinds:['picture'],start:'library/photos'});await tick();"
                        "out(q().find(e=>e.tagName==='img')[0].src)")
        self.assertEqual(got, "/api/media/thumb?path=library%2Fphotos%2Fa%20b.png&v=1700000000.5")

    def test_a_busy_thumbnail_is_asked_again_with_longer_waits_until_it_comes_and_only_404_stops(self):
        got = self.node("const one={folders:[],files:[{name:'a.png',path:'library/photos/a.png',kind:'picture',mtime:1}]};"
                        "let busy=6;routes=u=>{if(u.includes('/thumb')&&u.includes('&r=')){if(gone)return reply({},false,404);"
                        "return busy-->0?reply({},false,503):reply({});}return reply(one);};let gone=false;"
                        "P.retryMs=1;const p=P.open({kinds:['picture'],start:'library/photos'});await tick();"
                        "const img=q().find(e=>e.tagName==='img')[0];const first=img.src;"
                        "img.fire('error');await new Promise(r=>setTimeout(r,300));"
                        "const probes=calls.fetch.map(c=>c[0]).filter(u=>u.includes('&r='));"
                        "const src=img.src;gone=true;img.hidden=false;img.fire('error');await new Promise(r=>setTimeout(r,60));"
                        "out({first,probes,src,hiddenAfter404:img.hidden})")
        n = got["probes"]
        self.assertEqual(n[:6], [got["first"] + "&r=%d" % i for i in range(1, 7)])        # keeps asking (6 busy answers: more than the old 3 tries)
        self.assertEqual(got["src"], got["first"] + "&r=7")                                    # the 7th answer was fine: shown
        self.assertTrue(got["hiddenAfter404"])                                              # 404: given up

    def test_single_mode_replaces_the_pick(self):
        got = self.node("routes=u=>reply(%s);const p=P.open({kinds:['picture'],multi:false,start:'library/photos'});await tick();"
                        "const t=tiles();t[1].click();t[2].click();byText('pk-go','Select (1)').click();out(await p)" % LIST)
        self.assertEqual([x["name"] for x in got], ["b #1.png"])

    def test_back_button_closes_the_picker_not_the_page(self):
        got = self.node("routes=u=>reply(%s);const p=P.open({kinds:['picture']});await tick();emit('wpopstate');"
                        "out([await p,calls.back,document.body.children.length])" % LIST)
        self.assertEqual(got, [None, 0, 0])

    def test_escape_and_x_close_and_remove_the_history_state(self):
        got = self.node("routes=u=>reply(%s);let p=P.open({kinds:['picture']});await tick();emit('dkeydown',{key:'Escape'});"
                        "const a=await p;p=P.open({kinds:['picture']});await tick();emit('dkeydown',{key:'Enter'});"
                        "q().find(e=>has(e,'pk-x'))[0].click();const b=await p;out([a,b,calls.push,calls.back])" % LIST)
        self.assertEqual(got, [None, None, 2, 2])

    def test_selection_survives_changing_folder_and_remembers_it(self):
        got = self.node("routes=u=>reply(u.includes('sub')?{folders:[],files:[{name:'c.png',path:'library/photos/sub/c.png',kind:'picture'}]}:%s);"
                        "const p=P.open({kinds:['picture'],start:'library/photos'});await tick();tiles()[1].click();"
                        "tiles()[0].click();await tick();tiles()[0].click();byText('pk-crumb','photos').click();await tick();"
                        "const r=byText('pk-go','Select (2)');r.click();out([(await p).map(x=>x.path),calls.store.ytpicker_photos])" % LIST)
        self.assertEqual(got, [["library/photos/a.png", "library/photos/sub/c.png"], "library/photos"])

    def test_remembered_folder_is_used_and_a_gone_one_falls_back(self):
        got = self.node("calls.store.ytpicker_photos='library/photos/old';"
                        "routes=u=>u.includes('old')?reply({error:'no such folder'},false,404):reply(%s);"
                        "const p=P.open({kinds:['picture'],start:'library/photos'});await tick();await tick();"
                        "out(calls.fetch.map(c=>decodeURIComponent(c[0])))" % LIST)
        self.assertIn("dir=library/photos/old", got[0])
        self.assertIn("dir=&kinds", got[1])

    def test_free_tab_downloads_one_after_another(self):
        got = self.node("""routes=(u,init)=>{
            if(u.startsWith('/api/media/free?'))return reply({hits:[{token:'t1',title:'One',source:'Pixabay',license:'Pixabay',author:'A',has_thumb:true},
              {token:'t2',title:'Two',source:'Commons',license:'CC0',author:'',has_thumb:false}],notes:['Pexels is not set up here yet, so it was skipped.']});
            if(u==='/api/media/free-get'){const t=JSON.parse(init.body).token;return reply({path:'library/photos/free/'+t+'.jpg',kind:'picture',license:'CC0'});}
            return reply({folders:[],files:[]});};
          const p=P.open({kinds:['picture'],start:'library/photos',free:'photos'});await tick();
          byText('pk-tab','Find free picture').click();const s=q().find(e=>has(e,'pk-search'))[0];s.value='cat';s.fire('input');
          s.fire('keydown',{key:'Enter'});await tick();const t=tiles();const subs=q().find(e=>has(e,'pk-sub')).map(e=>e.textContent);
          t[1].click();t[0].click();const note=q().find(e=>has(e,'pk-status'))[0].textContent;
          byText('pk-go','Select (2)').click();const r=await p;
          out({subs,note,r:r.map(x=>[x.path,x.kind,x.license.license]),posts:calls.fetch.filter(c=>c[0]==='/api/media/free-get').map(c=>c[1].body),
            urls:calls.fetch.map(c=>c[0]).filter(u=>u.includes('free?'))})""")
        self.assertEqual(got["subs"], ["Pixabay \u00b7 Pixabay \u00b7 A", "Commons \u00b7 CC0"])
        self.assertIn("not set up", got["note"])
        self.assertEqual(got["posts"], ['{"token":"t2"}', '{"token":"t1"}'])
        self.assertEqual(got["r"], [["library/photos/free/t2.jpg", "picture", "CC0"], ["library/photos/free/t1.jpg", "picture", "CC0"]])
        self.assertEqual(got["urls"], ["/api/media/free?kind=photos&q=cat"])

    def test_a_failed_free_pick_is_dropped_with_a_message_and_the_rest_goes_on(self):
        got = self.node("""routes=(u,init)=>{
            if(u.startsWith('/api/media/free?'))return reply({hits:[{token:'t1',title:'One',source:'S',license:'CC0',author:'',has_thumb:false},
              {token:'t2',title:'Two',source:'S',license:'CC0',author:'',has_thumb:false}],notes:[]});
            if(u==='/api/media/free-get'){const t=JSON.parse(init.body).token;
              if(t==='t1')return reply({error:'another download is running'},false,409);
              return reply({path:'library/photos/free/'+t+'.jpg',kind:'picture',license:'CC0'});}
            return reply({folders:[],files:[]});};
          const p=P.open({kinds:['picture'],start:'library/photos',free:'photos'});await tick();
          byText('pk-tab','Find free picture').click();const s=q().find(e=>has(e,'pk-search'))[0];s.value='x';s.fire('keydown',{key:'Enter'});await tick();
          const t=tiles();t[0].click();t[1].click();byText('pk-go','Select (2)').click();await tick();await tick();
          const msg=q().find(e=>has(e,'pk-status'))[0].textContent;const open=document.body.children.length;
          const left=q().find(e=>has(e,'pk-go'))[0].textContent;
          byText('pk-go','Select (1)').click();const r=await p;
          out({msg,open,left,r:r.map(x=>x.path),posts:calls.fetch.filter(c=>c[0]==='/api/media/free-get').map(c=>JSON.parse(c[1].body).token)})""")
        self.assertIn("One: another download is running", got["msg"])
        self.assertEqual((got["open"], got["left"]), (1, "Select (1)"))
        self.assertEqual(got["r"], ["library/photos/free/t2.jpg"])
        self.assertEqual(got["posts"], ["t1", "t2"])          # t2 was not fetched again, t1 was left out

    def test_a_new_free_search_drops_ticks_that_are_no_longer_shown(self):
        got = self.node("""routes=u=>u.startsWith('/api/media/free?')?reply({hits:[{token:'t1',title:'One',source:'S',license:'CC0',author:'',has_thumb:false}],notes:[]}):reply({folders:[],files:[]});
          const p=P.open({kinds:['picture'],start:'library/photos',free:'photos'});await tick();
          byText('pk-tab','Find free picture').click();const s=q().find(e=>has(e,'pk-search'))[0];s.value='x';s.fire('keydown',{key:'Enter'});await tick();
          tiles()[0].click();const a=q().find(e=>has(e,'pk-go'))[0].textContent;
          s.value='y';s.fire('keydown',{key:'Enter'});const b=q().find(e=>has(e,'pk-go'))[0].textContent;await tick();
          out([a,b,q().find(e=>has(e,'pk-go'))[0].disabled])""")
        self.assertEqual(got, ["Select (1)", "Select (0)", True])

    def test_free_ticks_are_dropped_on_every_tab_change(self):
        got = self.node("""routes=u=>u.startsWith('/api/media/free?')?reply({hits:[{token:'t1',title:'One',source:'S',license:'CC0',author:'',has_thumb:false}],notes:[]}):reply(%s);
          const p=P.open({kinds:['picture'],start:'library/photos',free:'photos'});await tick();
          const go=()=>q().find(e=>has(e,'pk-go'))[0].textContent;
          byText('pk-tab','Find free picture').click();const s=q().find(e=>has(e,'pk-search'))[0];s.value='x';s.fire('keydown',{key:'Enter'});await tick();
          tiles()[0].click();const a=go();byText('pk-tab','My files').click();await tick();const b=go();
          out([a,b])""" % LIST)
        self.assertEqual(got, ["Select (1)", "Select (0)"])

    def test_uploads_report_every_failure_after_the_last_one_and_the_list_back(self):
        code = ("routes=u=>reply(%s);let n=0;const sent=[];global.XMLHttpRequest=class{constructor(){this.upload={};}open(m,u){sent.push(u);}setRequestHeader(){}"
                "send(){n++;const bad=n===2;this.status=bad?400:200;this.responseText=JSON.stringify(bad?{error:'wrong type'}:{path:'library/photos/p'+n+'.png',name:'p'+n+'.png'});setTimeout(()=>this.onload(),1);}};"
                "const p=P.open({kinds:['picture'],start:'library/photos'});await tick();"
                "const inp=q().find(e=>e.tagName==='input'&&e.type==='file')[0];inp.files=[{name:'a.png'},{name:'photo.png'},{name:'c.png'}];inp.fire('change');"
                "await new Promise(r=>setTimeout(r,80));const st=q().find(e=>has(e,'pk-status'))[0];out([st.textContent,st.className.includes('bad'),sent.length])" % LIST)
        got = self.node(code)
        self.assertEqual(got, ["2 of 3 uploaded. photo.png: wrong type", True, 3])

    def test_upload_says_not_writable_before_anything_is_sent_and_is_off_while_busy(self):
        code = ("routes=u=>reply(Object.assign(%s,{upload:{picture:false,video:true,sound:true,music:true}}));let sent=0;global.XMLHttpRequest=class{constructor(){this.upload={};}open(){sent++;}setRequestHeader(){}"
                "send(){setTimeout(()=>{this.status=200;this.responseText=JSON.stringify({path:'library/photos/a.png',name:'a.png'});this.onload();},30);}abort(){this.aborted=true;this.onabort();}};"
                "const p=P.open({kinds:['picture'],start:'library/photos'});await tick();let clicked=0;"
                "const up=q().find(e=>has(e,'pk-up'))[0];const inp=q().find(e=>e.tagName==='input'&&e.type==='file')[0];inp.click=()=>{clicked++;};"
                "up.click();const st=()=>q().find(e=>has(e,'pk-status'))[0];const said=st().textContent;"
                "inp.files=[{name:'a.png'}];inp.fire('change');await new Promise(r=>setTimeout(r,20));const said2=st().textContent;"
                "out([said,clicked,sent,said2])" % LIST)
        got = self.node(code)
        self.assertEqual(got[0], "This folder is not writable for the app yet")
        self.assertEqual(got[1:3], [0, 0])
        self.assertIn("not writable for the app yet", got[3])

    def test_closing_the_picker_stops_a_running_upload(self):
        code = ("routes=u=>reply(%s);let inst=null,sent=0;global.XMLHttpRequest=class{constructor(){this.upload={};inst=this;}open(){sent++;}setRequestHeader(){}"
                "send(){}abort(){this.aborted=true;this.onabort&&this.onabort();}};"
                "const p=P.open({kinds:['picture'],start:'library/photos'});await tick();"
                "const inp=q().find(e=>e.tagName==='input'&&e.type==='file')[0];const up=q().find(e=>has(e,'pk-up'))[0];"
                "inp.files=[{name:'a.png'},{name:'b.png'}];inp.fire('change');await tick();const busyOff=up.disabled;"
                "emit('dkeydown',{key:'Escape'});await p;await tick();out([busyOff,inst.aborted===true,sent])" % LIST)
        got = self.node(code)
        self.assertEqual(got, [True, True, 1])             # Upload was off while it ran; the close aborted it and the second file never went

    def test_search_uses_the_search_route(self):
        got = self.node("routes=u=>reply(u.includes('/search')?{files:[],more:false}:%s);const p=P.open({kinds:['audio'],start:'library/music'});"
                        "await tick();const s=q().find(e=>has(e,'pk-search'))[0];s.value='Track 1\uff1a #x';s.fire('keydown',{key:'Enter'});"
                        "await tick();out(calls.fetch.map(c=>c[0]))" % LIST)
        self.assertEqual(got[-1], "/api/media/search?q=Track%201%EF%BC%9A%20%23x&kinds=audio")

    def test_status_is_clear_after_loading_and_loading_while_it_loads(self):
        got = self.node("let rel;routes=u=>new Promise(r=>{rel=()=>r({ok:true,status:200,json:()=>Promise.resolve(%s)});});"
                        "const p=P.open({kinds:['picture'],start:'library/photos'});const st=()=>q().find(e=>has(e,'pk-status'))[0].textContent;"
                        "const during=st();rel();await tick();out([during,st(),tiles().length])" % LIST)
        self.assertEqual(got[0], "Loading\u2026")
        self.assertEqual(got[1:], ["", 3])

    def test_a_picker_opened_right_after_one_closed_stays_open(self):
        for after, wait in ((1, 500), (40, 5)):             # the pop comes at once / later than the picker waits for it
            got = self.node("routes=u=>reply(%s);calls.popAfter=%d;P.popWaitMs=%d;let p=P.open({kinds:['picture']});await tick();"
                            "emit('dkeydown',{key:'Escape'});const a=await p;const p2=P.open({kinds:['picture']});await new Promise(r=>setTimeout(r,80));"
                            "const open=document.body.children.length;emit('wpopstate');out([a,open,await p2,document.body.children.length])" % (LIST, after, wait))
            self.assertEqual(got, [None, 1, None, 0], (after, wait))      # still open after the late pop; a real Back then closes it

    def test_a_close_waits_for_its_pop(self):
        got = self.node("routes=u=>reply(%s);calls.popAfter=30;P.popWaitMs=500;let p=P.open({kinds:['picture']});await tick();"
                        "const t0=Date.now();emit('dkeydown',{key:'Escape'});await p;out(Date.now()-t0>=25)" % LIST)
        self.assertTrue(got)

    def test_audio_upload_is_for_music_or_effect(self):
        got = self.node("out([P.uploadKind('a.mp3','library/music','sound').up,P.uploadKind('a.mp3','library/sounds','music').up,"
                        "P.uploadKind('a.mp3','library/sounds').up,P.uploadKind('a.mp3','library/music/x').up,P.uploadKind('a.mp3','',null).up,"
                        "P.uploadKind('a.png','library/sounds','sound').up,P.audioFor('a/sounds/b'),P.audioFor('a/sound')])")
        self.assertEqual(got, ["sound", "music", "sound", "music", "music", "picture", "sound", "music"])

    def test_upload_goes_where_the_choice_says(self):
        code = ("routes=(u,i)=>u.startsWith('/api/media/upload')?reply({path:'library/sounds/a.mp3',name:'a.mp3'}):reply(%s);"
                "const sent=[];global.XMLHttpRequest=class{constructor(){this.upload={};}open(m,u){sent.push(u);}setRequestHeader(){}"
                "send(){this.status=200;this.responseText=JSON.stringify({path:'library/music/a.mp3',name:'a.mp3'});setTimeout(()=>this.onload(),1);}};"
                "const p=P.open({kinds:['audio'],start:'library/music'});await tick();"
                "const inp=q().find(e=>e.tagName==='input'&&e.type==='file')[0];"
                "const send=async()=>{inp.files=[{name:'a.mp3'}];inp.fire('change');await new Promise(r=>setTimeout(r,30));};"
                "await send();byText('pk-sort','Effect').click();await send();byText('pk-sort','Music').click();await send();"
                "emit('dkeydown',{key:'Escape'});await p;out(sent)" % LIST)
        got = self.node(code)
        self.assertEqual([u.split("&")[0] for u in got], ["/api/media/upload?kind=music"] + ["/api/media/upload?kind=sound", "/api/media/upload?kind=music"])

    def test_upload_choice_starts_from_the_folder_or_the_caller_and_only_shows_for_audio(self):
        got = self.node("routes=u=>reply(%s);const on=()=>q().find(e=>has(e,'pk-sort')&&has(e,'on')&&['Music','Effect'].includes(e.textContent)).map(e=>e.textContent);"
                        "const vis=()=>q().find(e=>has(e,'pk-upfor'))[0].hidden;"
                        "let p=P.open({kinds:['audio'],start:'library/sounds'});await tick();const a=[on(),vis()];emit('dkeydown',{key:'Escape'});await p;"
                        "p=P.open({kinds:['audio'],start:'library/sounds',audioFor:'music'});await tick();const b=[on(),vis()];emit('dkeydown',{key:'Escape'});await p;"
                        "p=P.open({kinds:['picture']});await tick();const c=vis();emit('dkeydown',{key:'Escape'});await p;out([a,b,c])" % LIST)
        self.assertEqual(got, [[["Effect"], False], [["Music"], False], True])

    def test_a_late_files_answer_does_not_land_on_the_free_tab(self):
        got = self.node("let rel;routes=u=>new Promise(r=>{rel=()=>r({ok:true,status:200,json:()=>Promise.resolve(%s)});});"
                        "const p=P.open({kinds:['picture'],start:'library/photos',free:'photos'});const st=()=>q().find(e=>has(e,'pk-status'))[0].textContent;"
                        "byText('pk-tab','Find free picture').click();const mid=st();rel();await tick();out([mid,st(),tiles().length])" % LIST)
        self.assertEqual(got, ["Type what to look for and press search.", "Type what to look for and press search.", 0])

    def test_files_error_or_odd_answer_never_leaves_loading(self):
        got = self.node("routes=u=>reply({folders:[{}],files:[null]});const p=P.open({kinds:['picture']});await tick();"
                        "out(q().find(e=>has(e,'pk-status'))[0].textContent)")
        self.assertNotIn("Loading", got)

    def test_free_tab_label_fits_the_kind(self):
        got = self.node("out(['photos','broll','sounds','music'].map(f=>P.freeLabel(f)))")
        self.assertEqual(got, ["Find free picture", "Find free clip", "Find free sound", "Find free music"])
        got = self.node("routes=u=>reply(%s);const p=P.open({kinds:['audio'],free:'sounds'});await tick();"
                        "out(q().find(e=>has(e,'pk-tab')).map(e=>e.textContent));emit('dkeydown',{key:'Escape'});await p" % LIST)
        self.assertEqual(got, ["My files", "Find free sound"])


class PickerSource(unittest.TestCase):
    def read(self, p):
        with open(p, encoding="utf-8") as f:
            return f.read()

    def test_no_innerhtml_and_lazy_thumbnails(self):
        j = self.read(JS)
        self.assertNotIn("innerHTML", j)
        self.assertNotIn("insertAdjacentHTML", j)
        self.assertNotIn("document.write", j)
        self.assertTrue('"loading", "lazy"' in j or "IntersectionObserver" in j)
        self.assertIn("IntersectionObserver", j)

    def test_buttons_cannot_be_selected(self):
        self.assertRegex(self.read(CSS), r"button[^{}]*\{[^}]*user-select:\s*none")

    def test_three_square_tiles_on_a_412px_phone(self):
        c = self.read(CSS)
        m = re.search(r"\.pk-grid\{[^}]*minmax\((\d+)px", c)
        self.assertTrue(m)
        pad, gap, width = 16, 8, 412
        cols = max(1, (width - pad + gap) // (int(m.group(1)) + gap))
        self.assertEqual(cols, 3)
        self.assertIn("aspect-ratio:1/1", c)

    def test_sticky_bar_and_page_lock_and_edit_colours(self):
        c = self.read(CSS)
        self.assertRegex(c, r"\.pk-bar\{[^}]*position:sticky")
        for colour in ("#14161a", "#2c313a", "#4f8cff", "#1e4630", "#4dff88"):
            self.assertIn(colour, c)
        self.assertIn('document.body.style.overflow = "hidden"', self.read(JS))
        self.assertNotRegex(self.read(JS), r"(edit|timeline|BX|TL)\.|getElementById")      # knows nothing about the editor

    def test_served_as_pages(self):
        self.assertEqual(server.PAGES.get("/picker.js"), "picker.js")
        self.assertEqual(server.PAGES.get("/picker.css"), "picker.css")

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_node_check(self):
        p = subprocess.run(["node", "--check", JS], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
