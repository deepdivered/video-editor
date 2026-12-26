import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const RV = require('../review.js');

test('COL and S_CHIPS exact values', () => {
  assert.deepEqual(RV.COL, {C:'#ff6b6b',P:'#6bb6ff',B:'#ffd23f',D:'#c58bff',S:'#4dd0e1',N:'#ffffff',M:'#ff9f43',music:'#3ecf6e',piece:'#666'});
  assert.deepEqual(RV.S_CHIPS, ['music too loud','music too quiet','change track','mute this','dialog hard to hear','swear missed']);
});

test('blocks percent math', () => {
  const [b] = RV.blocks([{mode:'C', start:10, end:20}], 100);
  assert.equal(b.left, 10);
  assert.equal(b.width, 10);
  assert.equal(b.mode, 'C');
  assert.equal(b.color, RV.COL.C);
  assert.equal(b.dim, false);
});

test('blocks zero-length width 0.4', () => {
  const [b] = RV.blocks([{mode:'S', start:50, end:50}], 200);
  assert.equal(b.left, 25);
  assert.equal(b.width, 0.4);
});

test('blocks dim on done/ok only', () => {
  const r = RV.blocks([
    {mode:'N', start:1, end:2, status:'done'},
    {mode:'N', start:1, end:2, status:'ok'},
    {mode:'N', start:1, end:2, status:'open'},
    {mode:'N', start:1, end:2},
  ], 10);
  assert.deepEqual(r.map(x => x.dim), [true, true, false, false]);
});

test('cutAt edges inclusive, only C marks', () => {
  const m = [{mode:'C', start:5, end:8}, {mode:'P', start:20, end:30}];
  assert.equal(RV.cutAt(m, 5), true);
  assert.equal(RV.cutAt(m, 8), true);
  assert.equal(RV.cutAt(m, 6.5), true);
  assert.equal(RV.cutAt(m, 4.99), false);
  assert.equal(RV.cutAt(m, 8.01), false);
  assert.equal(RV.cutAt(m, 25), false);
});

test('wordsToggle add then remove round trip', () => {
  const base = [{mode:'C', start:1, end:2}];
  const w = {t:12.3, end:12.6, word:'shit', muted:false};
  const added = RV.wordsToggle(base, w);
  assert.notEqual(added, base);
  assert.equal(base.length, 1);
  assert.deepEqual(added[1], {mode:'M', start:12.3, end:12.6, note:'shit', by:'ed', status:'open'});
  const removed = RV.wordsToggle(added, {...w, muted:true});
  assert.deepEqual(removed, base);
});

test('wordsToggle removal tolerance 0.05 and ignores other modes', () => {
  const marks = [{mode:'M', start:10.02, end:10.5}, {mode:'C', start:10, end:10.5}];
  const out = RV.wordsToggle(marks, {t:10, end:10.52, word:'x', muted:true});
  assert.deepEqual(out, [{mode:'C', start:10, end:10.5}]);
  // no M mark covers it: the word is not muted (stored flag ignored), so the toggle adds one
  const far = RV.wordsToggle(marks, {t:10.6, end:10.9, word:'x', muted:true});
  assert.equal(far.length, 3);
  assert.equal(far[2].mode, 'M');
  assert.equal(far[2].start, 10.6);
});

test('isMuted: from M marks covering the word (0.05 s slack), stored flag ignored', () => {
  const marks = [{mode:'M', start:10.02, end:10.5}, {mode:'C', start:20, end:20.5}];
  assert.equal(RV.isMuted(marks, {t:10, end:10.52, muted:false}), true);
  assert.equal(RV.isMuted(marks, {t:10.6, end:10.9, muted:true}), false);
  assert.equal(RV.isMuted(marks, {t:20, end:20.5, muted:true}), false);
  assert.equal(RV.isMuted([], {t:1, end:2, muted:true}), false);
  assert.equal(RV.isMuted(null, {t:1, end:2}), false);
});

test('wordsToggle twice from either stale flag: no duplicate M marks', () => {
  for (const flag of [true, false]) {
    // word not muted in marks
    const w = {t:5, end:5.4, word:'shit', muted:flag};
    let m = RV.wordsToggle([], w);
    assert.equal(m.filter(x => x.mode === 'M').length, 1, 'first tap mutes, flag ' + flag);
    m = RV.wordsToggle(m, w);
    assert.equal(m.filter(x => x.mode === 'M').length, 0, 'second tap unmutes, flag ' + flag);
    // word already muted in marks
    const base = [{mode:'M', start:5, end:5.4, note:'shit', by:'ed', status:'open'}];
    let n = RV.wordsToggle(base, w);
    assert.equal(n.filter(x => x.mode === 'M').length, 0, 'first tap unmutes, flag ' + flag);
    n = RV.wordsToggle(n, w);
    assert.equal(n.filter(x => x.mode === 'M').length, 1, 'second tap mutes again, flag ' + flag);
  }
});

test('statusLabel', () => {
  assert.equal(RV.statusLabel({status:'open'}), 'open');
  assert.equal(RV.statusLabel({status:'done', reply:'lowered'}), 'done ✓ lowered');
  assert.equal(RV.statusLabel({status:'ok'}), 'OK');
  assert.equal(RV.statusLabel({}), '');
});

test('openCount', () => {
  assert.equal(RV.openCount([{status:'open'},{status:'done'},{},{status:'open'},{status:'ok'}]), 2);
  assert.equal(RV.openCount([]), 0);
});

test('note box opens by itself only after S and N', () => {
  assert.equal(RV.autoNote('S'), true);
  assert.equal(RV.autoNote('N'), true);
  for (const m of ['C','P','B','D','M']) assert.equal(RV.autoNote(m), false);
});

test('addPin numbers pins 1,2,3 and keeps numbers after a removal', () => {
  const pins = [];
  assert.deepEqual(RV.addPin(pins, 10.1234, 0.25, 0.5), {n:1, t:10.123, x:0.25, y:0.5});
  RV.addPin(pins, 11, 0.5, 0.5);
  RV.addPin(pins, 12, 0.6, 0.6);
  assert.deepEqual(RV.removePin(pins, 2).map(p => p.n), [1, 3]);
  const left = RV.removePin(pins, 2);
  assert.equal(RV.addPin(left, 13, 0.1, 0.1).n, 4);
});

test('addPin clamps to the picture and rounds to 4 places', () => {
  const p = RV.addPin([], 1, -0.2, 1.33339);
  assert.equal(p.x, 0); assert.equal(p.y, 1);
  assert.equal(RV.addPin([], 1, 0.123456, 0.5).x, 0.1235);
});

test('pinsAt shows pins within 0.25 s of their frame', () => {
  const pins = [{n:1, t:10, x:0.5, y:0.5}, {n:2, t:20, x:0.5, y:0.5}];
  assert.deepEqual(RV.pinsAt(pins, 10.2).map(p => p.n), [1]);
  assert.deepEqual(RV.pinsAt(pins, 10.3), []);
  assert.deepEqual(RV.pinsAt(undefined, 10), []);
});

test('pinHit finds the nearest visible pin within the tap radius in screen pixels', () => {
  const pins = [{n:1, t:10, x:0.5, y:0.5}, {n:2, t:10, x:0.52, y:0.5}, {n:3, t:30, x:0.1, y:0.1}];
  // canvas 1000x500: pin 1 at (500,250), pin 2 at (520,250)
  assert.equal(RV.pinHit(pins, 10, 515, 250, 1000, 500, 30).n, 2);
  assert.equal(RV.pinHit(pins, 10, 490, 250, 1000, 500, 30).n, 1);
  assert.equal(RV.pinHit(pins, 10, 700, 250, 1000, 500, 30), null);
  assert.equal(RV.pinHit(pins, 10, 100, 50, 1000, 500, 30), null); // pin 3 is at another time
});

test('movePin sets a clamped position and keeps its frame', () => {
  const p = {n:1, t:10, x:0.5, y:0.5};
  RV.movePin(p, 0.99999, -0.1);
  assert.deepEqual(p, {n:1, t:10, x:1, y:0});
});

test('undo history steps back one change at a time', () => {
  const h = RV.history(100);
  h.reset('A');
  h.record('B', 10000);
  h.record('C', 20000);
  assert.equal(h.undo(), 'B');
  assert.equal(h.undo(), 'A');
  assert.equal(h.undo(), null);
});

test('undo history groups a burst of changes (held nudge) into one step', () => {
  const h = RV.history(100);
  h.reset('A');
  h.record('B1', 10000); h.record('B2', 10200); h.record('B3', 10400);
  h.record('C', 20000);
  assert.equal(h.undo(), 'B3');
  assert.equal(h.undo(), 'A');
});

test('undo history ignores saves that change nothing, keeps a limit, and reset clears it', () => {
  const h = RV.history(2);
  h.reset('A');
  h.record('A', 10000);
  assert.equal(h.size(), 0);
  h.record('B', 20000); h.record('C', 30000); h.record('D', 40000);
  assert.equal(h.size(), 2);
  assert.equal(h.undo(), 'C');
  h.reset('X');
  assert.equal(h.undo(), null);
});

test('a change right after an undo is its own step', () => {
  const h = RV.history(100);
  h.reset('A');
  h.record('B', 10000);
  assert.equal(h.undo(), 'A');
  h.record('Z', 10100);
  assert.equal(h.undo(), 'A');
});

test('redo steps forward again through undone changes', () => {
  const h = RV.history(100);
  h.reset('A');
  h.record('B', 10000); h.record('C', 20000);
  assert.equal(h.undo(), 'B');
  assert.equal(h.undo(), 'A');
  assert.equal(h.redo(), 'B');
  assert.equal(h.redo(), 'C');
  assert.equal(h.redo(), null);
  assert.equal(h.undo(), 'B');
});

test('a new change after undo clears redo', () => {
  const h = RV.history(100);
  h.reset('A');
  h.record('B', 10000);
  assert.equal(h.undo(), 'A');
  h.record('Z', 10100);
  assert.equal(h.redo(), null);
  assert.equal(h.undo(), 'A');
});

test('reset clears redo', () => {
  const h = RV.history(100);
  h.reset('A'); h.record('B', 10000); h.undo();
  h.reset('X');
  assert.equal(h.redo(), null);
});

test('nextMark jumps to the next / previous mark start from the playhead', () => {
  const ms = [{mode:'C', start:10, end:12}, {mode:'B', start:20, end:25}, {mode:'S', start:40, end:41}];
  assert.equal(RV.nextMark(ms, 0, 1), ms[0]);
  assert.equal(RV.nextMark(ms, 15, 1), ms[1]);
  assert.equal(RV.nextMark(ms, 22, -1), ms[1]);   // inside a mark: back to its start
  assert.equal(RV.nextMark(ms, 20, -1), ms[0]);   // at a start: the one before
  assert.equal(RV.nextMark(ms, 40, 1), null);
  assert.equal(RV.nextMark(ms, 5, -1), null);
  assert.equal(RV.nextMark([], 5, 1), null);
});

test('nextMark steps through marks that share a start time one by one', () => {
  const a = {mode:'B', start:20, end:21}, b = {mode:'B', start:20, end:22}, c = {mode:'C', start:30, end:31};
  const ms = [a, b, c];
  assert.equal(RV.nextMark(ms, 10, 1), a);
  assert.equal(RV.nextMark(ms, 20, 1, a), b);
  assert.equal(RV.nextMark(ms, 20, 1, b), c);
  assert.equal(RV.nextMark(ms, 20, -1, b), a);
});

test('blocks are placed inside a zoomed window', () => {
  const [b] = RV.blocks([{mode:'C', start:110, end:120}], 100, 100);
  assert.equal(b.left, 10);
  assert.equal(b.width, 10);
  assert.equal(RV.blocks([{mode:'C', start:10, end:20}], 100)[0].left, 10); // old call still works
});

test('viewWindow keeps the playhead in view and pages forward/back', () => {
  assert.equal(RV.viewWindow(1000, 0, 500, 0), 0);        // full view
  assert.equal(RV.viewWindow(1000, 2000, 500, 0), 0);     // span longer than clip
  assert.equal(RV.viewWindow(1000, 100, 50, 0), 0);       // inside: keep
  assert.equal(RV.viewWindow(1000, 100, 99.5, 0), 89.5);  // near the right edge: page so it sits at 10%
  assert.equal(RV.viewWindow(1000, 100, 300, 0), 290);    // jumped far ahead
  assert.equal(RV.viewWindow(1000, 100, 250, 290), 240);  // jumped back
  assert.equal(RV.viewWindow(1000, 100, 995, 800), 900);  // clamped at the end
});

test('timeline zoom steps', () => {
  assert.deepEqual(RV.SPANS, [0, 3600, 1800, 600, 300, 120, 60, 30, 10, 5]);
  assert.equal(RV.spanLabel(0), 'Full'); assert.equal(RV.spanLabel(3600), '1 h'); assert.equal(RV.spanLabel(600), '10 min'); assert.equal(RV.spanLabel(30), '30 s');
});

test('centerWindow zooms around the playhead, kept inside the clip', () => {
  assert.equal(RV.centerWindow(1000, 100, 500), 450);
  assert.equal(RV.centerWindow(1000, 100, 20), 0);
  assert.equal(RV.centerWindow(1000, 100, 990), 900);
  assert.equal(RV.centerWindow(1000, 0, 500), 0);
});

test('rulerTicks gives 3 to 8 evenly spaced labels on round times', () => {
  const a = RV.rulerTicks(0, 600);           // 10 min view
  assert.ok(a.length >= 3 && a.length <= 8, a.length);
  assert.deepEqual(a.slice(0, 3), [0, 120, 240]);
  const b = RV.rulerTicks(2863.4, 10);       // 10 s view
  assert.ok(b.every(t => t >= 2863.4 && t <= 2873.4));
  assert.equal(b[0], 2864);
  assert.ok(b.length >= 3 && b.length <= 8, b.length);
  assert.deepEqual(RV.rulerTicks(0, 0), []);
});

test('clockOffset maps preview clips to the v10 movie clock', () => {
  assert.equal(RV.clockOffset('prev/K4 NO BOXES AUTO BLUR to check.mp4'), 2769.29);
  assert.equal(RV.clockOffset('prev/K3 NO BOXES with v10 clock.mp4'), 3542.31);
  assert.equal(RV.clockOffset('out/Some Movie.mp4'), 0);
  assert.equal(RV.clockOffset(null), 0);
});

test('bigTime shows m:ss.ss, or h:mm:ss.s past an hour', () => {
  assert.equal(RV.bigTime(94.08), '1:34.08');
  assert.equal(RV.bigTime(2863.37), '47:43.37');
  assert.equal(RV.bigTime(3725.5), '1:02:05.5');
  assert.equal(RV.bigTime(-3), '0:00.00');
});

test('effStyle: a blur\'s own look overrides the default, key by key', () => {
  const def = {effect:'mb', cell:28, sigma:15, darken:0, pad:0.5, feather:20, shape:'oval'};
  assert.deepEqual(RV.effStyle(def, {mode:'B'}), {effect:'mb', cell:28, sigma:15, darken:0, pad:0.5, feather:20});
  assert.deepEqual(RV.effStyle(def, {mode:'B', style:{cell:60, effect:'b'}}), {effect:'b', cell:60, sigma:15, darken:0, pad:0.5, feather:20});
  assert.deepEqual(RV.effStyle({}, null), {effect:'mb', cell:28, sigma:15, darken:0, pad:0.5, feather:20});
});

test('ownLook keeps only the looks keys that differ from the default', () => {
  const def = {effect:'mb', cell:28, sigma:15, darken:0, pad:0.5, feather:20};
  assert.deepEqual(RV.ownLook(def, {effect:'mb', cell:60, sigma:15, darken:0.2, pad:0.5, feather:20}), {cell:60, darken:0.2});
  assert.equal(RV.ownLook(def, {effect:'mb', cell:28, sigma:15, darken:0, pad:0.5, feather:20}), null);
});

test('fxRegion: canvas box a shape covers, rotated shapes use their bounding box, clamped to the picture', () => {
  assert.deepEqual(RV.fxRegion({x:0.5, y:0.5, w:0.2, h:0.1}, 1000, 500), {x:400, y:225, w:200, h:50, X:500, Y:250, W:200, H:50, a:0});
  const r = RV.fxRegion({x:0.5, y:0.5, w:0.2, h:0.1, a:Math.PI/2}, 1000, 500, 'rect');
  assert.equal(r.w, 50); assert.equal(r.h, 200);
  const e = RV.fxRegion({x:0.02, y:0.5, w:0.2, h:0.1}, 1000, 500);
  assert.equal(e.x, 0); assert.equal(e.w, 120);
});

test('blurSegment plays from 1 s before to 1 s after the blur', () => {
  assert.deepEqual(RV.blurSegment({start:10, end:12}), [9, 13]);
  assert.deepEqual(RV.blurSegment({start:0.5, end:2}, 1), [0, 3]);
});

test('hitShape turns a detector box (1080p pixels, top-left) into a centred shape, only when near in time', () => {
  assert.deepEqual(RV.hitShape({t:10.2, d:[{b:[960, 540, 192, 108]}]}, 10), {x:0.55, y:0.55, w:0.1, h:0.1, a:0});
  assert.equal(RV.hitShape({t:12, d:[{b:[0, 0, 10, 10]}]}, 10), null);
  assert.equal(RV.hitShape({}, 10), null);
  assert.equal(RV.hitShape({t:10, d:[]}, 10), null);
});

test('autoFirstOpen adds detector blurs once, never twice, and keeps Ed\'s own marks', () => {
  const mine = [{mode:'C', start:5, end:6}];
  const det = [{mode:'B', start:3, end:4, auto:true, pts:[]}, {mode:'B', start:8, end:9, auto:true, pts:[]}];
  const r = RV.autoFirstOpen(mine, det, false);
  assert.equal(r.added, 2);
  assert.deepEqual(r.marks.map(m => m.start), [3, 5, 8]);
  assert.equal(r.done, true);
  assert.equal(RV.autoFirstOpen(mine, det, true).added, 0);                       // already loaded once (maybe Ed deleted some)
  assert.equal(RV.autoFirstOpen([det[0]], det, false).added, 0);                  // file already has detector blurs
  assert.equal(RV.autoFirstOpen([det[0]], det, false).done, true);
  const none = RV.autoFirstOpen(mine, [], false);
  assert.equal(none.added, 0); assert.equal(none.done, false);
});

test('modeTag whitelists the mode class and label', () => {
  assert.deepEqual(RV.modeTag('C'), {cls:'C', label:'CUT'});
  assert.deepEqual(RV.modeTag('M'), {cls:'M', label:'MUTE'});
  assert.deepEqual(RV.modeTag('B'), {cls:'B', label:'BLUR'});
  assert.deepEqual(RV.modeTag('"><img src=x onerror=alert(1)>'), {cls:'B', label:'BLUR'});
  assert.deepEqual(RV.modeTag(undefined), {cls:'B', label:'BLUR'});
});

test('esc escapes HTML special characters', () => {
  assert.equal(RV.esc('<a href="x">&\'</a>'), '&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;');
  assert.equal(RV.esc(12), '12');
});

test('blurSegment is null for a blur still being recorded (no end)', () => {
  assert.equal(RV.blurSegment({start: 5}), null);
  assert.equal(RV.blurSegment({start: 5, end: NaN}), null);
  assert.deepEqual(RV.blurSegment({start: 5, end: 7}), [4, 8]);
});

test('sameBlur tells apart two blurs with the same start', () => {
  const a = {mode:'B', start:3, end:5, pts:[{t:3, x:.2, y:.3}]};
  const b = {mode:'B', start:3, end:5, pts:[{t:3, x:.7, y:.3}]};
  const c = {mode:'B', start:3, end:6, pts:[{t:3, x:.2, y:.3}]};
  assert.equal(RV.sameBlur(a, JSON.parse(JSON.stringify(a))), true);
  assert.equal(RV.sameBlur(a, b), false);
  assert.equal(RV.sameBlur(a, c), false);
  assert.equal(RV.sameBlur(a, {mode:'C', start:3, end:5, pts:a.pts}), false);
  assert.equal(RV.sameBlur(null, a), false);
});

test('editOwnLook stores against the saved default, so the render matches the preview', () => {
  const saved = Object.assign({}, RV.LOOK_DEF);
  const live = Object.assign({}, RV.LOOK_DEF, {effect:'k'});   // Default tab changed, not saved yet
  assert.deepEqual(RV.editOwnLook(saved, live, {}, 'cell', 50), {effect:'k', cell:50});
  assert.equal(RV.editOwnLook(saved, saved, {style:{cell:50}}, 'cell', saved.cell), null);
});

test('autoFirstOpen leaves an old-tool clip alone', () => {
  const det = [{mode:'B', auto:true, start:2, end:3}];
  const R = RV.autoFirstOpen([{mode:'C', start:1, end:2}], det, false, true);
  assert.equal(R.added, 0); assert.equal(R.done, true); assert.equal(R.skipped, true);
  assert.equal(R.marks.length, 1);
  assert.equal(RV.autoFirstOpen([], det, false, false).added, 1);
});

test('statusLabel is safe on a missing mark or missing status', () => {
  assert.equal(RV.statusLabel(null), '');
  assert.equal(RV.statusLabel({}), '');
  assert.equal(RV.statusLabel({status:'done'}), 'done ✓ ');
});

test('a word counts as muted when an M mark covers it, margins included', () => {
  const w = {word:'fuck', t:10.0, end:10.3};
  assert.equal(RV.isMuted([{mode:'M', start:9.92, end:10.42}], w), true);       // job margins (0.08 / 0.12)
  assert.equal(RV.isMuted([{mode:'M', start:9.5, end:11}], w), true);           // a longer hand-made mute
  assert.equal(RV.isMuted([{mode:'M', start:10.1, end:10.3}], w), false);       // misses the start of the word
  assert.equal(RV.isMuted([{mode:'C', start:9, end:11}], w), false);
});

test('un-muting a word removes only one mute, the tightest one covering it', () => {
  const w = {word:'fuck', t:10.0, end:10.3};
  const near = {mode:'M', start:10.32, end:10.6, note:'next word'};
  const tight = {mode:'M', start:9.95, end:10.35}, wide = {mode:'M', start:9, end:12};
  const out = RV.wordsToggle([wide, tight, near], w);
  assert.deepEqual(out, [wide, near]);
});

test('blocks: zero or unknown duration gives safe positions', () => {
  const [b] = RV.blocks([{mode:'C', start:10, end:20}], 0);
  assert.equal(b.left, 0); assert.equal(b.width, 0.4);
  const [c] = RV.blocks([{mode:'N', start:5, end:5}], 100);
  assert.equal(c.width, 0.4);
});

test('panDir snaps the second tap to up, down, left or right of the edge dot', () => {
  const d = {x:.5, y:.5};
  assert.equal(RV.panDir(d, {x:.5, y:.2}, 16/9), 'u');
  assert.equal(RV.panDir(d, {x:.5, y:.8}, 16/9), 'd');
  assert.equal(RV.panDir(d, {x:.2, y:.45}, 16/9), 'l');
  assert.equal(RV.panDir(d, {x:.8, y:.55}, 16/9), 'r');
  assert.equal(RV.panDir(d, {x:.6, y:.35}, 16/9), 'r');   // 0.1 wide on a 16:9 frame is further than 0.15 tall
});

test('panEdge glides the edge between dots and keeps the last direction', () => {
  const m = {mode:'P', start:10, end:14, pts:[{t:10, x:.4, y:.6, dir:'u'}, {t:12, x:.6, y:.8}]};
  assert.deepEqual(RV.panEdge(m, 11), {x:.5, y:.7, dir:'u', fx:.5, fy:.7});
  assert.deepEqual(RV.panEdge(m, 13), {x:.6, y:.8, dir:'u', fx:.6, fy:.8});
  assert.equal(RV.panEdge({mode:'P', pts:[{t:1, x:.5, y:.5}]}, 1), null);   // no direction yet
  assert.equal(RV.panEdge({mode:'P', pts:[]}, 1), null);
});

test('panSize: one window size for the whole pan, small enough for its tightest edge', () => {
  const full = {x:0, y:0, w:1, h:1};
  const m = {mode:'P', start:0, end:4, pts:[{t:0, x:.5, y:.8, dir:'u'}, {t:2, x:.5, y:.6}, {t:4, x:.5, y:.9}]};
  assert.equal(RV.panSize(m, full), .6);
  assert.equal(RV.panSize({mode:'P', pts:[{t:0, x:.5, y:.1, dir:'u'}]}, full), .25);   // zoom capped at 4x
  assert.equal(RV.panSize({mode:'P', pts:[{t:0, x:.5, y:.5}]}, full), null);            // no arrow yet
  // inside a letterboxed picture (rows .1 to .8): room is measured inside the picture
  const area = {x:0, y:.1, w:1, h:.7};
  assert.equal(Math.round(RV.panSize({mode:'P', pts:[{t:0, x:.5, y:.45, dir:'u'}]}, area) * 1e4) / 1e4, .5);
});

test('panCrop: the window keeps its size and slides along with the edge, inside the picture', () => {
  const r4 = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Math.round(v * 1e4) / 1e4]));
  const full = {x:0, y:0, w:1, h:1};
  assert.deepEqual(r4(RV.panCrop({x:.4, y:.7, dir:'u'}, .6, full)), {x:.1, y:.1, w:.6, h:.6});
  assert.deepEqual(r4(RV.panCrop({x:.4, y:.9, dir:'u'}, .6, full)), {x:.1, y:.3, w:.6, h:.6});
  assert.deepEqual(r4(RV.panCrop({x:.9, y:.6, dir:'d'}, .4, full)), {x:.6, y:.6, w:.4, h:.4});
  assert.deepEqual(r4(RV.panCrop({x:.5, y:.1, dir:'l'}, .5, full)), {x:0, y:0, w:.5, h:.5});
  assert.deepEqual(r4(RV.panCrop({x:.75, y:.5, dir:'r'}, .25, full)), {x:.75, y:.375, w:.25, h:.25});
  const area = {x:0, y:.1, w:1, h:.7};                     // frame fractions out, inside the picture rows
  assert.deepEqual(r4(RV.panCrop({x:.5, y:.45, dir:'u'}, .5, area)), {x:.25, y:.1, w:.5, h:.35});
  assert.equal(RV.panCrop(null, .5, full), null);
});

test('pictureArea finds the picture inside black bars from brightest-seen rows and columns', () => {
  const rows = Array(100).fill(2); for (let i = 3; i <= 86; i++) rows[i] = 200;
  const cols = Array(160).fill(150);
  assert.deepEqual(RV.pictureArea(rows, cols), {x:0, y:.03, w:1, h:.84});
  assert.deepEqual(RV.pictureArea(Array(10).fill(0), Array(10).fill(0)), {x:0, y:0, w:1, h:1});   // all dark: whole frame
});

test('panEdge carries the centre dot, gliding between dots that have one', () => {
  const m = {mode:'P', pts:[{t:0, x:.5, y:.8, dir:'u', fx:.2, fy:.3}, {t:2, x:.5, y:.8, fx:.6, fy:.5}, {t:4, x:.5, y:.9}]};
  const e = RV.panEdge(m, 1);
  assert.equal(e.fx, .4); assert.equal(e.fy, .4);
  assert.equal(RV.panEdge(m, 3).fx, .6);                                   // keeps the last centre
  const n = RV.panEdge({mode:'P', pts:[{t:0, x:.3, y:.7, dir:'u'}]}, 0);   // no centre: the edge dot
  assert.equal(n.fx, .3); assert.equal(n.fy, .7);
});

test('panCrop centres on the centre dot but never crosses the edge or leaves the picture', () => {
  const r4 = o => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Math.round(v * 1e4) / 1e4]));
  const full = {x:0, y:0, w:1, h:1};
  // arrow left from an edge at x .6: window .5 wide, centred on (.2,.5) where it fits
  assert.deepEqual(r4(RV.panCrop({x:.6, y:.5, dir:'l', fx:.3, fy:.5}, .5, full)), {x:.05, y:.25, w:.5, h:.5});
  // centre too near the edge: pushed back so it stops at the edge
  assert.deepEqual(r4(RV.panCrop({x:.6, y:.5, dir:'l', fx:.5, fy:.9}, .5, full)), {x:.1, y:.5, w:.5, h:.5});
  // centre on the top: window stops at the top of the picture
  assert.deepEqual(r4(RV.panCrop({x:.6, y:.5, dir:'l', fx:.2, fy:0}, .5, full)), {x:0, y:0, w:.5, h:.5});
});

test('adoptIds takes ids only when our marks are the server marks', () => {
  const server = [{mode:'C', start:1, end:2, by:'ed', status:'open', note:'x', id:'m1'},
                  {mode:'N', start:5, end:5, pts:[], status:'open', id:'mA'}];
  // matching content (key order and a missing id do not matter) -> ids taken
  const ms = [{id:'m1', mode:'C', start:1, end:2, by:'ed', status:'open', note:'x'},
              {pts:[], mode:'N', start:5, end:5, status:'open'}];
  assert.equal(RV.adoptIds(ms, server), true);
  assert.deepEqual(ms.map(m => m.id), ['m1', 'mA']);
  // same count, different content (a job or another tab changed a mark) -> nothing taken
  const stale = [{mode:'C', start:1, end:2, by:'ed', status:'open', note:'x'},
                 {mode:'N', start:6, end:6, pts:[], status:'open'}];
  assert.equal(RV.adoptIds(stale, server), false);
  assert.deepEqual(stale.map(m => m.id), [undefined, undefined]);
  // Ed added a mark after Send -> nothing taken
  const added = [{mode:'C', start:1, end:2, by:'ed', status:'open', note:'x'},
                 {mode:'N', start:5, end:5, pts:[], status:'open'}, {mode:'M', start:9, end:10}];
  assert.equal(RV.adoptIds(added, server), false);
  assert.equal(added[0].id, undefined);
  // an id of ours that differs, or no server marks -> nothing taken
  assert.equal(RV.adoptIds([{id:'mZ', mode:'C', start:1, end:2, by:'ed', status:'open', note:'x'},
                            {mode:'N', start:5, end:5, pts:[], status:'open'}], server), false);
  assert.equal(RV.adoptIds(ms, undefined), false);
});

// ---- I2: a job's write to the marks never silently drops Ed's edit ----
test('pollAction reloads on a newer rev or a finished job, only with nothing unsaved', () => {
  const run = {state: 'running'}, ready = {state: 'ready'};
  assert.equal(RV.pollAction({rev: 3, dirty: false, busy: true}, {rev: 4, job: run}), 'reload');
  assert.equal(RV.pollAction({rev: 3, dirty: true, busy: true}, {rev: 4, job: run}), 'status');
  assert.equal(RV.pollAction({rev: 3, dirty: false, busy: true}, {rev: 3, job: run}), 'status');
  assert.equal(RV.pollAction({rev: 3, dirty: false, busy: true}, {rev: 3, job: ready}), 'reload');
  assert.equal(RV.pollAction({rev: 3, dirty: true, busy: true}, {rev: 3, job: ready}), 'status');
  assert.equal(RV.pollAction({rev: 3, dirty: false, busy: false}, {rev: 3, job: ready}), 'status');
  assert.equal(RV.jobBusy(run), true);
  assert.equal(RV.jobBusy(ready), false);
  assert.equal(RV.jobBusy({state: 'done'}), false);
  assert.equal(RV.jobBusy(null), false);
});

test('sameMark finds the reloaded mark by id, else null', () => {
  const a = {id: 'm1', mode: 'C', start: 1, end: 2};
  const fresh = [{id: 'm0', mode: 'M', start: 0, end: 1}, {id: 'm1', mode: 'C', start: 1, end: 3}];
  assert.equal(RV.sameMark(a, fresh), fresh[1]);
  assert.equal(RV.sameMark({mode: 'C', start: 1, end: 2}, fresh), null);   // no id
  assert.equal(RV.sameMark({id: 'gone'}, fresh), null);
  assert.equal(RV.sameMark(null, fresh), null);
});

const C = (id, start, end, kw = {}) => Object.assign(id ? {id} : {}, {mode: 'C', start, end, by: 'ed'}, kw);

test('reapply keeps an add, a delete and an edit on top of the job write', () => {
  const base = [C('m1', 10, 20), C('m2', 30, 40), C('m3', 50, 60)];
  const job = {id: 'mj', mode: 'M', start: 70, end: 71, by: 'claude'};
  const server = base.map((m) => ({...m})).concat([job]);                   // the job added a mute
  const mine = [C('m1', 10, 25), C('m3', 50, 60), C(null, 80, 90)];         // edit m1, delete m2, add one
  const r = RV.reapply(base, mine, server);
  assert.equal(r.ok, true);
  assert.deepEqual(r.marks, [C('m1', 10, 25), C('m3', 50, 60), job, C(null, 80, 90)]);
});

test('reapply matches id-less marks the job gave an id to', () => {
  const base = [C(null, 10, 20), C(null, 30, 40)];
  const server = [C('ma', 10, 20), C('mb', 30, 40)];                        // _ensure_ids
  const r = RV.reapply(base, [C(null, 10, 20)], server);                    // Ed deleted 30-40
  assert.equal(r.ok, true);
  assert.deepEqual(r.marks, [C('ma', 10, 20)]);
});

test('reapply refuses an edit of a mark the job removed or changed too', () => {
  const base = [C('m1', 10, 20)];
  let r = RV.reapply(base, [C('m1', 10, 25)], []);
  assert.equal(r.ok, false); assert.match(r.why, /removed/);
  r = RV.reapply(base, [C('m1', 10, 25)], [C('m1', 10, 20, {unsure: true})]);
  assert.equal(r.ok, false); assert.match(r.why, /changed/);
  r = RV.reapply(base, base.map((m) => ({...m})), [C('m1', 10, 20, {unsure: true})]);  // nothing of mine
  assert.equal(r.ok, true); assert.deepEqual(r.marks, [C('m1', 10, 20, {unsure: true})]);
  // deleting a mark the job already removed is fine
  r = RV.reapply([C('m1', 10, 20), C('m2', 1, 2)], [C('m2', 1, 2)], [C('m2', 1, 2)]);
  assert.equal(r.ok, true); assert.deepEqual(r.marks, [C('m2', 1, 2)]);
});

test('canRetry: only a job that needs you gets the Retry button (I5)', () => {
  assert.equal(RV.canRetry({state: 'needs you'}), true);
  for (const s of ['running', 'queued', 'ready', 'notes queued', '', undefined]) assert.equal(RV.canRetry({state: s}), false, s);
  assert.equal(RV.canRetry(null), false);
});

test('reapply: an id-less mark the job changed is not kept twice or reported kept (re-review)', () => {
  const B = (kw = {}) => Object.assign({mode: 'B', start: 100, end: 105, by: 'claude', pts: []}, kw);
  const server = [B({id: 'mb1', unsure: true})];
  let r = RV.reapply([B()], [B({end: 108})], server);                    // edit of the id-less mark
  assert.equal(r.ok, false); assert.match(r.why, /changed the same mark/);
  r = RV.reapply([B()], [], server);                                    // delete of it
  assert.equal(r.ok, false); assert.match(r.why, /changed the same mark/);
});

test('pollAction never reloads onto an older server rev (re-review)', () => {
  assert.equal(RV.pollAction({rev: 5, dirty: false, busy: true}, {rev: 4, job: {state: 'ready'}}), 'status');
});

test('approvalRows formats times and puts unsure first in each group', () => {
  const list = {items: [
    {t0: 5, t1: 9.5, action: 'MUTE ONLY', category: 'Swear word', note: 'detector hit', unsure: false, by: 'claude', story: null},
    {t0: 62, t1: 70, action: 'CUT', category: 'Nudity', note: 'detector hit', unsure: false, by: 'claude', story: null},
    {t0: 62.4, t1: 64, action: 'BLUR', category: 'Nudity', note: 'Claude unsure', unsure: true, by: 'claude', story: 'He says goodbye'},
    {t0: 3725, t1: 3725, action: 'KEEP', category: 'Sex heard', note: 'Claude would leave', unsure: false, by: 'claude', story: null},
    {t0: 4000, t1: 4010, action: 'CUT', category: null, note: null, unsure: false, by: 'ed', story: null},
  ]};
  assert.deepEqual(RV.approvalRows(list), [
    {time: '0:05–0:09', text: 'Swear word · MUTE ONLY · detector hit', action: 'MUTE ONLY', unsure: false},
    {time: '1:02–1:04', text: 'Unsure · Nudity · BLUR · Claude unsure · Story: He says goodbye', action: 'BLUR', unsure: true},
    {time: '1:02–1:10', text: 'Nudity · CUT · detector hit', action: 'CUT', unsure: false},
    {time: '1:02:05', text: 'Sex heard · KEEP · Claude would leave', action: 'KEEP', unsure: false},
    {time: '1:06:40–1:06:50', text: 'Your mark · CUT', action: 'CUT', unsure: false},
  ]);
  assert.deepEqual(RV.approvalRows(null), []);
  assert.deepEqual(RV.approvalRows({items: 'x'}), []);
});

test('approvalHead names the new file and its length, or says length unknown', () => {
  assert.equal(RV.approvalHead({out_name_hint: 'Heat - Clean.mp4', length: 5025.6}), 'New file: Heat - Clean.mp4, about 1:23:45');
  assert.equal(RV.approvalHead({out_name_hint: 'Heat - Clean.mp4', length: 59}), 'New file: Heat - Clean.mp4, about 0:00:59');
  assert.equal(RV.approvalHead({out_name_hint: 'Heat - Clean.mp4', length: null}), 'New file: Heat - Clean.mp4, length unknown');
});

test('canApprove only when the job is ready or rendered; rendered is not busy', () => {
  for (const s of ['ready', 'rendered']) assert.equal(RV.canApprove({state: s}), true, s);
  for (const s of ['running', 'queued', 'render queued', 'needs you', 'notes queued']) assert.equal(RV.canApprove({state: s}), false, s);
  assert.equal(RV.canApprove(null), false);
  // a render whose checks failed: Ed may approve again (I1); any other needs-you may not
  assert.equal(RV.canApprove({state: 'needs you', step: 'render_report'}), true);
  assert.equal(RV.canApprove({state: 'needs you', step: 'render'}), false);
  // M3: a busy state the server says is left over does not lock Ed out
  assert.equal(RV.canApprove({state: 'running', stale: true}), true);
  assert.equal(RV.jobBusy({state: 'running', stale: true}), false);
  assert.equal(RV.jobBusy({state: 'rendered'}), false);
  assert.equal(RV.jobBusy({state: 'render queued'}), true);
});

test('MODES are normal, quick, lucky with their labels', () => {
  assert.deepEqual(RV.MODES, [['normal', 'Normal'], ['quick', 'Quick check'], ['lucky', "I'm feeling lucky"]]);
});

test('jobBody carries the mode', () => {
  const prof = {a: 1};
  for (const m of ['normal', 'quick', 'lucky']) assert.deepEqual(RV.jobBody('m.mkv', prof, m), {movie: 'm.mkv', filters: prof, mode: m});
});

test('jobBody defaults to normal for a missing or unknown mode', () => {
  const prof = {a: 1};
  assert.deepEqual(RV.jobBody('m.mkv', prof), {movie: 'm.mkv', filters: prof, mode: 'normal'});
  assert.deepEqual(RV.jobBody('m.mkv', prof, 'turbo'), {movie: 'm.mkv', filters: prof, mode: 'normal'});
});

test('summary row reads "Mode: Quick check"', () => {
  assert.deepEqual(RV.modeRow('quick'), ['Mode', 'Quick check']);
  assert.deepEqual(RV.modeRow(undefined), ['Mode', 'Normal']);
});

test('modeLabel names each mode', () => {
  assert.equal(RV.modeLabel('quick'), 'Quick check');
  assert.equal(RV.modeLabel('lucky'), "I'm feeling lucky");
  assert.equal(RV.modeLabel('nope'), 'Normal');
});

test('edgeStep moves one frame on the grid', () => {
  const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, a + ' vs ' + b);
  near(RV.edgeStep(1.0, 1, 25), 1.04);
  near(RV.edgeStep(1.04, -1, 25), 1.0);
  near(RV.edgeStep(1.01, 1, 25), 1.04);   // off the grid: next boundary in the pull direction
  near(RV.edgeStep(1.01, -1, 25), 1.0);
  near(RV.edgeStep(0, 1, 25), 0.04);
  near(RV.edgeStep(5.04 + 1e-9, 1, 25), 5.08);  // float noise counts as on the grid
  near(RV.edgeStep(10, 1, 24000 / 1001), 240 * 1001 / 24000);  // 10 s is off the 23.976 grid
  assert.equal(RV.edgeStep(2, 0, 25), 2);
  // an edge saved rounded to 1 microsecond still steps a whole frame either way (never stuck)
  const f = 24000 / 1001, r = k => Math.round(k / f * 1e6) / 1e6;
  for (let k = 1; k < 3000; k++) {
    near(RV.edgeStep(r(k), 1, f), (k + 1) / f);
    near(RV.edgeStep(r(k), -1, f), (k - 1) / f);
  }
});

test('edgeClamp keeps one frame between edges', () => {
  const m = {mode: 'C', start: 10, end: 12};
  assert.equal(RV.edgeClamp(m, 'start', 11.99, 25, 100), 12 - 1 / 25);
  assert.equal(RV.edgeClamp(m, 'start', 5, 25, 100), 5);
  assert.equal(RV.edgeClamp(m, 'start', -3, 25, 100), 0);
  assert.equal(RV.edgeClamp(m, 'end', 10.001, 25, 100), 10 + 1 / 25);
  assert.equal(RV.edgeClamp(m, 'end', 50, 25, 100), 50);
  assert.equal(RV.edgeClamp(m, 'end', 500, 25, 100), 100);
});

test('pullDir dead zone', () => {
  assert.equal(RV.pullDir(0), 0);
  assert.equal(RV.pullDir(6), 0);
  assert.equal(RV.pullDir(-6), 0);
  assert.equal(RV.pullDir(6.5), 1);
  assert.equal(RV.pullDir(-6.5), -1);
  assert.equal(RV.pullDir(10, 12), 0);
  assert.equal(RV.pullDir(-13, 12), -1);
});

test('edgeSeek shows the kept frame, never inside the cut', () => {
  assert.equal(RV.edgeSeek('start', 10, 25), 10 - 1 / 25);
  assert.equal(RV.edgeSeek('start', 0.02, 25), 0);
  assert.equal(RV.edgeSeek('start', 0, 25), 0);
  assert.equal(RV.edgeSeek('end', 12.5, 25), 12.5);
});

// ---- gallery buttons, links, states (Task 6) ----
const GHOST = 'editor.example.ts.net', GH = 'https://' + GHOST + ':8798';
const link = (t) => RV.linkify(t, GHOST);
test('linkify escapes first and links only the gallery host', () => {
  const u = GH + '/m-review-20261216T101010Z/index.html';
  assert.equal(link('Gallery ready: ' + u), 'Gallery ready: <a href="' + u + '" target="_blank" rel="noopener">' + u + '</a>');
  assert.equal(link('<b>x</b> & "y"'), '&lt;b&gt;x&lt;/b&gt; &amp; &quot;y&quot;');
  for (const bad of ['http://editor.example.ts.net:8798/a/index.html', 'https://evil.example/a', 'https://editor.example.ts.net:8799/a',
    'https://editor.example.ts.net:8798.evil.example/a', 'https://xeditor.example.ts.net:8798/a', 'javascript:alert(1)']) {
    assert.ok(!link(bad).includes('<a '), bad);
  }
  assert.ok(!link('see ' + GH + '/a"><script>x</script>').includes('<script>'));
  assert.equal(link('see ' + GH + '/a/b.html.').endsWith('</a>.'), true);
  assert.equal(link(null), '');
});
test('canGallery only when ready or rendered and nothing is busy', () => {
  assert.equal(RV.canGallery({state: 'ready'}), true);
  assert.equal(RV.canGallery({state: 'rendered'}), true);
  for (const s of ['running', 'queued', 'waiting for you', 'needs you', 'render queued', 'done', '', undefined]) assert.equal(RV.canGallery({state: s}), false, String(s));
  assert.equal(RV.canGallery({state: 'running', stale: true}), false);
  assert.equal(RV.canGallery(null), false);
});
test('waiting for you is busy', () => {
  assert.equal(RV.jobBusy({state: 'waiting for you'}), true);
  assert.equal(RV.canApprove({state: 'waiting for you'}), false);
  assert.equal(RV.pollAction({rev: 1, dirty: false, busy: true}, {rev: 1, job: {state: 'waiting for you'}}), 'status');
});

test('linkify: userinfo host is not linked; links after &amp; or a quote', () => {
  assert.ok(!link('https://evil@editor.example.ts.net:8798/a').includes('<a '));
  const u = GH + '/a/index.html';
  assert.ok(link('x&' + u).includes('<a href="' + u + '"'));
  assert.ok(link('"' + u + '"').includes('<a href="' + u + '"'));
  assert.ok(!link('x' + u).includes('<a '));
});
test('linkify source has no lookbehind', () => {
  assert.ok(!/\(\?<[=!]/.test(require('fs').readFileSync(new URL('../review.js', import.meta.url), 'utf8').replace(/\/\/.*$/gm, '')));
});
test('linkify: the host is matched literally, and comes from the page', () => {
  assert.ok(!link('https://editor.exampleXts.net:8798/a').includes('<a '));     // a dot is a dot, not "any character"
  assert.ok(!RV.linkify('https://a.example.ts.net:8798/a', 'x|a').includes('<a '));
  assert.equal(RV.linkify('<i>' + GH + '/a'), '&lt;i&gt;' + GH + '/a');          // no host known (node): text only
  globalThis.location = {hostname: 'other.example.ts.net'};
  try {
    assert.ok(RV.linkify('https://other.example.ts.net:8798/a').includes('<a '));
    assert.ok(!RV.linkify(GH + '/a').includes('<a '));
    globalThis.document = {querySelector: () => ({content: GHOST})};             // server.py's gallery-host tag wins
    assert.ok(RV.linkify(GH + '/a').includes('<a '));
    assert.ok(!RV.linkify('https://other.example.ts.net:8798/a').includes('<a '));
  } finally { delete globalThis.location; delete globalThis.document; }
});
