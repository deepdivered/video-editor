import json, os, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))

FAKE = r"""
global.window = global;
global.BX = require(%s);
class FE {
  constructor(tag) { this.tagName = tag; this.className = ""; this.children = []; this.parentNode = null; this.hidden = false; this.style = {setProperty() {}};
    this.attrs = {}; this.ls = {}; this._text = ""; this.dataset = {}; this.classes = new Set(); this.paused = true; this.currentTime = 0; this.duration = NaN;
    this.muted = false; this.volume = 1; this.playbackRate = 1; this.seeking = false; this.loop = false; this.plays = 0; this._src = "";
    const self = this; this.classList = {toggle: (c, on) => { on ? self.classes.add(c) : self.classes.delete(c); }, add: c => self.classes.add(c), remove: c => self.classes.delete(c)}; }
  get firstChild() { return this.children[0] || null; }
  get nextSibling() { const p = this.parentNode; if (!p) return null; const i = p.children.indexOf(this); return p.children[i + 1] || null; }
  get textContent() { return this._text; } set textContent(t) { this._text = String(t); }
  get src() { return this._src; } set src(v) { this._src = v; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.children.push(c); return c; }
  insertBefore(c, ref) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; const i = ref ? this.children.indexOf(ref) : -1; if (i < 0) this.children.push(c); else this.children.splice(i, 0, c); return c; }
  removeChild(c) { this.children = this.children.filter(x => x !== c); c.parentNode = null; return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); } removeAttribute(k) { delete this.attrs[k]; if (k === "src") this._src = ""; }
  addEventListener(t, f) { (this.ls[t] = this.ls[t] || []).push(f); } fire(t) { (this.ls[t] || []).forEach(f => f({})); }
  querySelector() { return this.layer; }
  find(pred, out = []) { if (pred(this)) out.push(this); this.children.forEach(c => c.find(pred, out)); return out; }
  pause() { this.paused = true; } load() {} play() { this.plays++; this.paused = false; return Promise.resolve(); }
  getBoundingClientRect() { return {left: 0, top: 0, width: 400, height: 225}; }
}
global.document = {hidden: false, createElement: t => new FE(t), addEventListener() {}};
global.addEventListener = () => {};
const preloaded = [];
global.Image = class { set src(v) { preloaded.push(v); } };
const layer = new FE("div"), wrap = new FE("div"); wrap.layer = layer;
const video = new FE("video"); Object.assign(video, {clientWidth: 400, clientHeight: 225, videoWidth: 1920, videoHeight: 1080, paused: false});
eval(require("fs").readFileSync(%s, "utf8").replace(/^window\.(LP|SND) = /mg, "global.$1 = "));
eval(require("fs").readFileSync(%s, "utf8").replace(/^window\.OV = /m, "global.OV = "));
LP.init(video, () => {});
OV.init({wrap, video, slug: "s", onRefused: () => {}});
const clip = (id, t0, t1, extra) => Object.assign({id, kind: "broll", status: "ok", file: "/videos/x/" + id + ".mp4", t0, t1, missing: false, box: null, layer: "front", sound: false,
  text: "", label: "Clip: " + id}, extra || {});
const st = items => ({items, kept: [[0, 100]], words: [], busy: false, out_size: [1920, 1080]});
const clips = () => layer.find(e => e.tagName === "video");
const out = v => console.log(JSON.stringify(v));
(async () => { %s })().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "node not installed")
class OverlayClips(unittest.TestCase):
    def node(self, code):
        p = subprocess.run(["node", "-e", FAKE % (json.dumps(os.path.join(APP, "boxes.js")), json.dumps(os.path.join(APP, "liveplay.js")),
                                                  json.dumps(os.path.join(APP, "overlay.js")), code)], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def test_a_clip_plays_muted_looping_in_its_box_and_is_released_after(self):
        got = self.node("const s=st([clip('c1',10,20)]);OV.update(s,12);const v=clips()[0];const a={n:clips().length,muted:v.muted,loop:v.loop,paused:v.paused,"
                        "attrs:Object.keys(v.attrs).sort(),src:v.src};OV.update(s,40);out([a,clips().length,v.src,v.paused])")
        a = got[0]
        self.assertEqual((a["n"], a["muted"], a["loop"], a["paused"]), (1, True, True, False))
        self.assertIn("playsinline", a["attrs"])
        self.assertIn("/api/edit/media?slug=s&item=c1", a["src"])
        self.assertEqual(got[1:], [0, "", True])

    def test_at_most_two_clip_elements_the_third_shows_its_thumbnail(self):
        got = self.node("const s=st([clip('c1',10,20),clip('c2',10,20),clip('c3',10,20)]);OV.update(s,12);"
                        "const imgs=layer.find(e=>e.tagName==='img'&&!e.hidden).map(e=>e.src);out([clips().length,imgs])")
        self.assertEqual(got[0], 2)
        self.assertEqual(len(got[1]), 1)
        self.assertEqual(got[1][0], "/api/media/thumb?path=x%2Fc3.mp4")

    def test_clip_sound_is_heard_only_when_the_item_says_so(self):
        got = self.node("const s=st([clip('c1',10,20,{sound:true})]);OV.update(s,12);const v=clips()[0];const on=[v.muted,v.volume];"
                        "s.items[0].sound=false;OV.update(s,12);out([on,v.muted])")
        self.assertEqual(got, [[False, 1], True])

    def test_the_main_video_is_the_clock_for_clips(self):
        got = self.node("const s=st([clip('c1',10,20)]);const U=async()=>{OV.update(s,12);await new Promise(r=>setTimeout(r,2));};await U();const v=clips()[0];const r=[!v.paused];"
                        "video.paused=true;await U();r.push(v.paused);video.paused=false;await U();r.push(!v.paused);"
                        "video.fire('waiting');await U();r.push(v.paused);video.fire('playing');await U();r.push(!v.paused);"
                        "document.hidden=true;await U();r.push(v.paused);document.hidden=false;await U();r.push(!v.paused);out(r)")
        self.assertEqual(got, [True] * 7)

    def test_clip_follows_the_playhead_and_loops(self):
        got = self.node("const s=st([clip('c1',10,40)]);OV.update(s,12);const v=clips()[0];v.duration=5;v.currentTime=2;OV.update(s,12);const a=v.currentTime;"
                        "video.fire('seeked');OV.update(s,26);const wrapped=v.currentTime;video.paused=true;v.currentTime=1.0;OV.update(s,11);out([a,wrapped,v.currentTime])")
        self.assertEqual(got[0], 2)
        self.assertEqual(got[1], 1)          # 16 s in a 5 s clip: 1 s
        self.assertEqual(got[2], 1)          # paused at 1 s in: set to the frame being shown

    def test_pictures_are_fetched_ahead_within_the_lead_and_the_address_carries_the_version(self):
        got = self.node("const pic=(id,t0,t1,extra)=>Object.assign({id,kind:'picture',status:'ok',file:'/videos/x/'+id+'.png',t0,t1,missing:false,box:null,layer:'front',ver:'77-9'},extra||{});"
                        "const s=st([pic('p1',10,20)]);OV.update(s,5);const far=preloaded.length;OV.update(s,9);OV.update(s,9.1);const near=preloaded.slice();"
                        "OV.update(s,12);const shown=layer.find(e=>e.tagName==='img'&&!e.hidden).map(e=>e.src);out([far,near,shown])")
        self.assertEqual(got[0], 0)
        self.assertEqual(len(got[1]), 1)                 # once, not every frame
        self.assertIn("v=77-9", got[1][0])
        self.assertEqual(got[2], got[1])

    def test_behind_pictures_are_drawn_first_only_when_the_green_screen_is_on(self):
        got = self.node("const pic=(id,layer)=>({id,kind:'picture',status:'ok',file:'/videos/x/'+id+'.png',t0:0,t1:20,missing:false,box:null,layer});"
                        "const order=()=>layer.children.map(e=>e.className);const s=st([pic('a','front'),pic('b','behind')]);s.green=true;OV.update(s,5);"
                        "const on=layer.children.map(e=>e.children[0].children[0].src);s.green=false;OV.update(s,5.1);const off=layer.children.map(e=>e.children[0].children[0].src);out([on,off])")
        self.assertIn("item=b", got[0][0])
        self.assertIn("item=a", got[1][0])

    def test_the_videos_own_play_event_lets_a_refused_clip_try_again(self):
        got = self.node("const s=st([clip('c1',10,20,{sound:true})]);OV.update(s,10.5);const v=clips()[0];v.paused=true;"
                        "v.play=()=>{v.plays++;return Promise.reject({name:'NotAllowedError'});};video.currentTime=12;OV.update(s,12);await new Promise(r=>setTimeout(r,5));"
                        "OV.update(s,12);await new Promise(r=>setTimeout(r,5));const before=v.plays;"
                        "v.play=()=>{v.plays++;v.paused=false;return Promise.resolve();};video.fire('play');await new Promise(r=>setTimeout(r,5));out([before===v.plays-1,!v.paused])")
        self.assertEqual(got, [True, True])

    def test_a_missing_clip_has_no_element_and_says_so(self):
        got = self.node("const s=st([clip('c1',10,20,{missing:true})]);OV.update(s,12);out([clips().length,layer.find(e=>e.className==='ovmiss'&&!e.hidden).length])")
        self.assertEqual(got, [0, 1])

    def test_a_clip_the_browser_cannot_play_keeps_its_thumbnail(self):
        got = self.node("const s=st([clip('c1',10,20)]);OV.update(s,12);clips()[0].fire('error');OV.update(s,12);"
                        "out([clips().length,layer.find(e=>e.tagName==='img'&&!e.hidden).length])")
        self.assertEqual(got, [0, 1])

    def test_a_changed_file_gets_a_new_element(self):
        got = self.node("let s=st([clip('c1',10,20)]);OV.update(s,12);const a=clips()[0];s=st([clip('c1',10,20,{file:'/videos/y/n.mp4'})]);OV.update(s,12);"
                        "out([clips().length,a.src,clips()[0].src.includes('n.mp4')])")
        self.assertEqual(got, [1, "", True])


if __name__ == "__main__":
    unittest.main()
