import json, os, shutil, subprocess, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.abspath(os.path.join(HERE, ".."))

FAKE = r"""
const BX = require(%s);
global.BX = BX;
class Media {
  constructor() { this.attrs = {}; this.paused = true; this.currentTime = 0; this.duration = NaN; this.muted = false; this.volume = 1; this.playbackRate = 1;
    this.seeking = false; this.parentNode = null; this.ls = {}; this.plays = 0; this.loaded = 0; this._src = ""; this.reject = null; }
  get src() { return this._src; } set src(v) { this._src = v; this.attrs.src = v; }
  removeAttribute(k) { delete this.attrs[k]; if (k === "src") this._src = ""; }
  addEventListener(t, f) { (this.ls[t] = this.ls[t] || []).push(f); }
  fire(t) { (this.ls[t] || []).forEach(f => f()); }
  load() { this.loaded++; }
  pause() { this.paused = true; }
  play() { this.plays++; if (this.reject) return Promise.reject({name: this.reject}); this.paused = false; return Promise.resolve(); }
}
const made = [];
global.Audio = class extends Media { constructor() { super(); made.push(this); } };
const vls = {};
global.document = {hidden: false, addEventListener: (t, f) => { (vls[t] = vls[t] || []).push(f); }};
const video = Object.assign(new Media(), {ended: false});
video.paused = false;
global.window = global;
global.URLSearchParams = URLSearchParams;
eval(require("fs").readFileSync(%s, "utf8").replace(/^window\.(LP|SND) = /mg, "global.$1 = "));
let refused = 0;
LP.init(video, () => {});
SND.init({video, slug: "s", onRefused: () => { refused++; }});
const item = (id, kind, t0, t1, extra) => Object.assign({id, kind, status: "ok", file: "/videos/x/" + id + ".mp3", t0, t1, missing: false, vol: kind === "music" ? -20 : -6}, extra || {});
const st = items => ({items, kept: [[0, 100]], words: [["a", 10, 11]]});
let clock = 1e6; Date.now = () => clock;
const tick = () => new Promise(r => setTimeout(r, 2));
const out = v => console.log(JSON.stringify(v));
(async () => { %s })().catch(e => { console.error(e); process.exit(1); });
"""


@unittest.skipUnless(shutil.which("node"), "node not installed")
class LivePlay(unittest.TestCase):
    def node(self, code):
        p = subprocess.run(["node", "-e", FAKE % (json.dumps(os.path.join(APP, "boxes.js")), json.dumps(os.path.join(APP, "liveplay.js")), code)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def test_elements_are_made_near_their_time_and_released_after(self):
        got = self.node("const s=st([item('m1','music',50,60)]);SND.update(s,10);const far=made.length;SND.update(s,49);const near=made.length;"
                        "const el=made[0];SND.update(s,55);const playing=!el.paused;SND.update(s,70);"
                        "out({far,near,playing,src:el.src,loaded:el.loaded,count:SND.count(),url:el.attrs.src||''})")
        self.assertEqual((got["far"], got["near"], got["playing"], got["count"]), (0, 1, True, 0))
        self.assertEqual((got["src"], got["loaded"]), ("", 1))                  # src removed and the element told to let go

    def test_at_most_three_audio_elements(self):
        got = self.node("const s=st(['a','b','c','d','e'].map(i=>item(i,'music',50,60)));SND.update(s,55);out([made.length,SND.count()])")
        self.assertEqual(got, [3, 3])

    def test_the_main_video_is_the_clock(self):
        got = self.node("const s=st([item('m1','music',50,60)]);const U=async()=>{SND.update(s,55);await tick();};await U();const el=made[0];const r=[!el.paused];"
                        "video.paused=true;await U();r.push(el.paused);video.paused=false;await U();r.push(!el.paused);"
                        "video.seeking=true;await U();r.push(el.paused);video.seeking=false;await U();r.push(!el.paused);"
                        "document.hidden=true;await U();r.push(el.paused);document.hidden=false;await U();r.push(!el.paused);out(r)")
        self.assertEqual(got, [True] * 7)

    def test_waiting_and_rate_follow_the_video(self):
        got = self.node("const s=st([item('m1','music',50,60)]);SND.update(s,55);await tick();const el=made[0];video.fire('waiting');SND.update(s,55);await tick();const w=el.paused;"
                        "video.fire('playing');video.playbackRate=1.5;SND.update(s,55);await tick();out([w,!el.paused,el.playbackRate])")
        self.assertEqual(got, [True, True, 1.5])

    def test_drift_is_corrected_and_music_loops(self):
        got = self.node("const s=st([item('m1','music',50,60)]);SND.update(s,52);const el=made[0];el.duration=4;el.currentTime=2;"
                        "SND.update(s,52);const ok=el.currentTime;clock+=2500;SND.update(s,54.5);const wrapped=el.currentTime;"
                        "el.currentTime=0.4;SND.update(s,54.5);out([ok,wrapped,el.currentTime])")
        self.assertEqual(got[0], 2)                      # 2 s in, element at 2 s: left alone
        self.assertAlmostEqual(got[1], 0.5, 5)           # 4.5 s in a 4 s file: back to 0.5 s
        self.assertAlmostEqual(got[2], 0.4, 5)           # 0.1 s off: left alone

    def test_music_volume_is_its_db_and_ducks_under_speech(self):
        got = self.node("const s=st([item('m1','music',0,100)]);s.words=[['x',50,60]];SND.update(s,30);const el=made[0];const a=el.volume;SND.update(s,55);out([a,el.volume])")
        self.assertAlmostEqual(got[0], 0.1, 4)
        self.assertAlmostEqual(got[1], 0.1 * 10 ** (-14 / 20), 4)

    def test_a_refused_play_is_quiet_and_says_one_line_then_starts_in_the_tap(self):
        got = self.node("const s=st([item('m1','music',50,60)]);SND.update(s,48.6);const el=made[0];"
                        "el.reject='NotAllowedError';SND.update(s,55);await tick();SND.update(s,55);await tick();SND.update(s,55);await tick();"
                        "const plays=el.plays,said=refused;el.reject=null;video.currentTime=55;SND.gesture();await tick();out([plays,said,el.plays,!el.paused])")
        self.assertEqual(got, [1, 1, 2, True])           # refused once, not tried again every frame, one line said, then it starts in the tap

    def test_an_aborted_play_does_not_say_anything(self):
        got = self.node("const s=st([item('m1','music',50,60)]);SND.update(s,55);const el=made[0];el.paused=true;el.reject='AbortError';SND.update(s,55);await tick();out(refused)")
        self.assertEqual(got, 0)

    def test_effect_plays_once_and_is_released_when_it_ends(self):
        got = self.node("const s=st([item('s1','sound',50,50.2)]);SND.update(s,50.1);const el=made[0];el.duration=1;SND.update(s,50.4);const on=!el.paused;"
                        "el.paused=true;SND.update(s,51.0);el.fire('ended');SND.update(s,51.1);out([on,SND.count(),el.loop,made.length])")
        self.assertEqual(got, [True, 0, False, 1])

    def test_an_effect_replayed_from_its_own_word_or_seeked_into_plays_again(self):
        got = self.node("const s=st([item('s1','sound',50,50.2)]);SND.update(s,50.1);const el=made[0];el.duration=2;SND.update(s,50.3);"
                        "el.paused=true;el.fire('ended');SND.update(s,52.1);const quiet=SND.count();"
                        "SND.update(s,50);const seek=SND.count();const again=made.length;"          # seeked to exactly its first word
                        "made[1].duration=2;SND.update(s,52.1);const later=SND.count();SND.update(s,51.9);out([quiet,seek,again,later,SND.count()])")
        self.assertEqual(got[:3], [0, 1, 2])
        self.assertEqual(got[3], 0)                      # it has played out again
        self.assertEqual(got[4], 0)                      # not once more when the playhead is in its last 0.35 s

    def test_drift_is_corrected_at_most_every_two_seconds_while_playing(self):
        got = self.node("const s=st([item('m1','music',50,80)]);SND.update(s,52);const el=made[0];el.duration=30;await tick();"
                        "el.currentTime=9;SND.update(s,52.1);const a=el.currentTime;"                   # first fix already used just now
                        "clock+=500;el.currentTime=9;SND.update(s,52.2);const b=el.currentTime;"       # 0.5 s later: left alone
                        "clock+=2000;SND.update(s,52.3);const c=el.currentTime;"                       # 2 s later: corrected
                        "clock+=100;el.currentTime=9;video.fire('seeked');SND.update(s,60);const d=el.currentTime;"   # a seek is followed at once
                        "out([a,b,c,d])")
        self.assertEqual(got[1], 9)
        self.assertAlmostEqual(got[2], 2.3, 5)
        self.assertAlmostEqual(got[3], 10, 5)

    def test_the_videos_own_play_event_lets_a_refused_element_try_again(self):
        got = self.node("const s=st([item('m1','music',50,60)]);SND.update(s,48.6);const el=made[0];el.reject='NotAllowedError';SND.update(s,55);await tick();"
                        "SND.update(s,55);await tick();const before=el.plays;el.reject=null;video.currentTime=55;video.fire('play');await tick();out([before,el.plays,!el.paused])")
        self.assertEqual(got, [1, 2, True])

    def test_changing_the_file_makes_a_new_element(self):
        got = self.node("const a=st([item('m1','music',50,60)]);SND.update(a,55);const b=st([item('m1','music',50,60,{file:'/videos/y.mp3'})]);SND.update(b,55);"
                        "out([made.length,made[0].src,made[1].src.includes('y.mp3')])")
        self.assertEqual(got, [2, "", True])

    def test_missing_or_ask_items_make_no_element(self):
        got = self.node("const s=st([item('m1','music',50,60,{missing:true}),item('m2','music',50,60,{status:'ask'})]);SND.update(s,55);out(made.length)")
        self.assertEqual(got, 0)


if __name__ == "__main__":
    unittest.main()
