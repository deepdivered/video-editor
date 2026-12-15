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
  // no M mark within 0.05 s: the word is not muted (stored flag ignored), so the toggle adds one
  const far = RV.wordsToggle(marks, {t:10.2, end:10.5, word:'x', muted:true});
  assert.equal(far.length, 3);
  assert.equal(far[2].mode, 'M');
  assert.equal(far[2].start, 10.2);
});

test('isMuted: from M marks within 0.05 s, stored flag ignored', () => {
  const marks = [{mode:'M', start:10.02, end:10.5}, {mode:'C', start:20, end:20.5}];
  assert.equal(RV.isMuted(marks, {t:10, end:10.52, muted:false}), true);
  assert.equal(RV.isMuted(marks, {t:10.2, end:10.5, muted:true}), false);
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
