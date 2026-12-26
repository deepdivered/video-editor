import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const RVUI = require('../review-ui.js');

test('S note joins chip and text, status open, by ed', () => {
  const m = {mode:'S', start:1, end:2, pts:[]};
  const r = RVUI.applyNote(m, 'from 1:02', 'music too loud', 'S');
  assert.equal(r, m);
  assert.equal(r.note, 'music too loud — from 1:02');
  assert.equal(r.status, 'open');
  assert.equal(r.by, 'ed');
});

test('S chip only / text only', () => {
  assert.equal(RVUI.applyNote({mode:'S'}, '', 'change track', 'S').note, 'change track');
  assert.equal(RVUI.applyNote({mode:'S'}, '  quieter  ', null, 'S').note, 'quieter');
});

test('N with text gets open status', () => {
  const r = RVUI.applyNote({mode:'N', start:5, end:5}, 'fix this', null, 'N');
  assert.equal(r.note, 'fix this');
  assert.equal(r.status, 'open');
  assert.equal(r.by, 'ed');
});

test('N with empty note still open', () => {
  const r = RVUI.applyNote({mode:'N', start:5, end:5}, '', null, 'N');
  assert.equal(r.status, 'open');
});

test('C with empty note gets no status', () => {
  const r = RVUI.applyNote({mode:'C', start:1, end:2}, '', null, 'C');
  assert.equal('status' in r, false);
  assert.equal('note' in r, false);
  assert.equal('by' in r, false);
});

test('C with note gets open status', () => {
  const r = RVUI.applyNote({mode:'C', start:1, end:2}, 'cut a bit earlier', null, 'C');
  assert.equal(r.note, 'cut a bit earlier');
  assert.equal(r.status, 'open');
  assert.equal(r.by, 'ed');
});

test('mode falls back to m.mode', () => {
  assert.equal(RVUI.applyNote({mode:'S'}, '', null).status, 'open');
});

test('clearing an ed note on C removes note and status', () => {
  const r = RVUI.applyNote({mode:'P', note:'x', status:'open', by:'ed'}, '', null, 'P');
  assert.equal('note' in r || 'status' in r || 'by' in r, false);
});

test('clearing on C keeps claude fields', () => {
  const r = RVUI.applyNote({mode:'C', note:'x', reason:'r', status:'done', by:'claude'}, '', null, 'C');
  assert.equal(r.status, 'done');
  assert.equal(r.by, 'claude');
});

test('cutLabel: length of the containing cut as m:ss', () => {
  const m = [{mode:'C', start:10, end:144}, {mode:'P', start:0, end:500}];
  assert.equal(RVUI.cutLabel(m, 50), 'CUT 2:14');
  assert.equal(RVUI.cutLabel(m, 10), 'CUT 2:14');
  assert.equal(RVUI.cutLabel(m, 144), 'CUT 2:14');
  assert.equal(RVUI.cutLabel([{mode:'C', start:1, end:9.4}], 5), 'CUT 0:08');
});

test('cutLabel: null outside cuts and for non-C marks', () => {
  const m = [{mode:'C', start:10, end:20}, {mode:'B', start:30, end:40}, {mode:'M', start:50, end:60}];
  assert.equal(RVUI.cutLabel(m, 9.99), null);
  assert.equal(RVUI.cutLabel(m, 20.01), null);
  assert.equal(RVUI.cutLabel(m, 35), null);
  assert.equal(RVUI.cutLabel(m, 55), null);
  assert.equal(RVUI.cutLabel([], 5), null);
  assert.equal(RVUI.cutLabel(null, 5), null);
});

test('cutOf: overlapping cuts pick the one ending last; marks without end ignored', () => {
  const a = {mode:'C', start:10, end:20}, b = {mode:'C', start:15, end:30}, c = {mode:'C', start:12};
  assert.equal(RVUI.cutOf([a, b, c], 16), b);
  assert.equal(RVUI.cutOf([a, b, c], 12), a);
  assert.equal(RVUI.cutLabel([a, b], 16), 'CUT 0:15');
});

test('skipTarget: jumps past chained cuts, null outside', () => {
  const m = [{mode:'C', start:10, end:20}, {mode:'C', start:20.005, end:25}, {mode:'C', start:40, end:50}];
  assert.equal(RVUI.skipTarget(m, 12), 25.01);
  assert.equal(RVUI.skipTarget(m, 45), 50.01);
  assert.equal(RVUI.skipTarget(m, 30), null);
});

test('cutOpacity: default 0.85, clamps to 0..1, keeps 0', () => {
  assert.equal(RVUI.cutOpacity(null), 0.85);
  assert.equal(RVUI.cutOpacity(''), 0.85);
  assert.equal(RVUI.cutOpacity('abc'), 0.85);
  assert.equal(RVUI.cutOpacity('0.5'), 0.5);
  assert.equal(RVUI.cutOpacity('0'), 0);
  assert.equal(RVUI.cutOpacity('1'), 1);
  assert.equal(RVUI.cutOpacity('7'), 1);
  assert.equal(RVUI.cutOpacity('-1'), 0);
});

test('overlayAlpha: opaque while marks load, op inside a cut, 0 otherwise', () => {
  assert.equal(RVUI.overlayAlpha({loading:true, inCut:false, op:0.85}), 1);
  assert.equal(RVUI.overlayAlpha({loading:true, inCut:true, op:0.3}), 1);
  assert.equal(RVUI.overlayAlpha({loading:false, inCut:true, op:0.85}), 0.85);
  assert.equal(RVUI.overlayAlpha({loading:false, inCut:true, op:0}), 0);
  assert.equal(RVUI.overlayAlpha({loading:false, inCut:false, op:0.85}), 0);
});

test('catState: on when all true, off when none, some when mixed', () => {
  assert.equal(RVUI.catState({fuck:true, shit:true}), 'on');
  assert.equal(RVUI.catState({hell:false, damn:false}), 'off');
  assert.equal(RVUI.catState({ass:true, crap:false}), 'some');
  assert.equal(RVUI.catState({}), 'off');
  assert.equal(RVUI.catState(null), 'off');
});

test('groupWords: one row per word, count desc, items by time', () => {
  const w = [
    {word:'shit', cat:'profanity', t:50, end:50.4, muted:true},
    {word:'fuck', cat:'profanity', t:30, end:30.3, muted:true},
    {word:'fuck', cat:'profanity', t:10, end:10.3, muted:false},
    {word:'ass', cat:'crude', t:5, end:5.2, muted:true},
    {word:'fuck', cat:'profanity', t:20, end:20.3, muted:true},
    {word:'shit', cat:'profanity', t:40, end:40.4, muted:false},
  ];
  const g = RVUI.groupWords(w);
  assert.deepEqual(g.map(x => [x.word, x.count]), [['fuck', 3], ['shit', 2], ['ass', 1]]);
  assert.deepEqual(g[0].items.map(x => x.t), [10, 20, 30]);
  assert.equal(g[0].items[0], w[2]);
});

test('groupWords: ties by word, empty input', () => {
  const g = RVUI.groupWords([{word:'b', t:1, end:2}, {word:'a', t:3, end:4}]);
  assert.deepEqual(g.map(x => x.word), ['a', 'b']);
  assert.deepEqual(RVUI.groupWords([]), []);
  assert.deepEqual(RVUI.groupWords(null), []);
});

test('a note on a Claude mark keeps it Claude\'s (reason shown) and marks it touched', () => {
  const m = {mode:'C', start:1, end:4, by:'claude', reason:'nudity 0:01', status:'open'};
  RVUI.applyNote(m, 'end later', null, 'C');
  assert.equal(m.by, 'claude'); assert.equal(m.reason, 'nudity 0:01');
  assert.equal(m.touched, true); assert.equal(m.note, 'end later'); assert.equal(m.status, 'open');
  RVUI.applyNote(m, '', null, 'C');                       // note cleared: still Claude's, status kept
  assert.equal(m.by, 'claude'); assert.equal(m.status, 'open'); assert.equal(m.note, undefined);
});

test('a note on Ed\'s own unlabelled mark makes it Ed\'s', () => {
  const m = {mode:'C', start:1, end:4};
  RVUI.applyNote(m, 'check', null, 'C');
  assert.equal(m.by, 'ed'); assert.equal(m.touched, undefined);
});

test('cutLabel shows tenths for a cut under a second', () => {
  assert.equal(RVUI.cutLabel([{mode:'C', start:10, end:10.4}], 10.1), 'CUT 0:00.4');
  assert.equal(RVUI.cutLabel([{mode:'C', start:10, end:11.4}], 10.1), 'CUT 0:01');
});

test('recCut: a cut being recorded counts as a cut from its start to now', () => {
  assert.deepEqual(RVUI.recCut({mode:'C', start:5, pts:[]}, 8), {mode:'C', start:5, end:8, rec:true});
  assert.equal(RVUI.recCut({mode:'C', start:5, pts:[]}, 4), null);
  assert.equal(RVUI.recCut({mode:'B', start:5, pts:[]}, 8), null);
  assert.equal(RVUI.recCut(null, 8), null);
});

test('pickFolder keeps a saved folder that exists, and says when it is gone', () => {
  assert.deepEqual(RVUI.pickFolder('music/halloween', ['music', 'music/halloween']), {folder:'music/halloween', missing:null});
  assert.deepEqual(RVUI.pickFolder('music/old', ['music', 'music/halloween']), {folder:'music', missing:'music/old'});
  assert.deepEqual(RVUI.pickFolder('music', []), {folder:'music', missing:null});
});
