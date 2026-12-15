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
