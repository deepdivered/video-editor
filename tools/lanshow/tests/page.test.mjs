import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const FR = [
  { file: 'f1.0.jpg', t: 1.0, label: '0:01.0', group: 'cut 1' },
  { file: null, t: 1.5, label: '0:01.5', group: 'cut 1' },
  { file: 'f2.0.jpg', t: 2.0, label: '0:02.0', group: 'cut 1' },
];

function html(render, fr = FR) {
  const code = 'import json,sys;sys.path.insert(0,sys.argv[1]);import page;' +
    'print(page.build(json.loads(sys.argv[2]),"Q <b>?",sys.argv[3]=="1"))';
  return execFileSync('python3', ['-c', code, path.join(here, '..'), JSON.stringify(fr), render ? '1' : '0']).toString();
}

// three scenes: 2 frames, 1 frame, 2 frames
const FR3 = [
  { file: 'a1.jpg', t: 10.0, label: '0:10.0', group: 'cut A', scene: 1 },
  { file: 'a2.jpg', t: 10.5, label: '0:10.5', group: 'cut A', scene: 1 },
  { file: 'b1.jpg', t: 40.0, label: '0:40.0', group: 'cut B', scene: 2 },
  { file: 'c1.jpg', t: 80.0, label: '1:20.0', group: 'cut C', scene: 3 },
  { file: 'c2.jpg', t: 80.5, label: '1:20.5', group: 'cut C', scene: 3 },
];

function load(render = false, fr = FR) {
  const src = html(render, fr).match(/<script>([\s\S]*)<\/script>/)[1];
  const els = {};
  const el = (id) => els[id] ||= { id, style: {}, textContent: '', innerHTML: '', value: '', checked: false,
    clientWidth: 1000, clientHeight: 500, set src(v) { this._src = v; } };
  const document = { getElementById: el };
  const posts = []; let resp = { ok: true };
  const fetch = async (u, o) => { posts.push({ u, body: JSON.parse(o.body) }); return { ok: true, status: 200, json: async () => resp }; };
  const cur = { prompt: () => null };
  const api = new Function('document', 'fetch', 'prompt', src +
    ';return {setAll,pick,go,send,scene,i:()=>k,addDot:(x,y,t)=>addDot(x,y,t),editDot,setNote:(v)=>setNote(v),P:()=>P};')(
    document, fetch, (m, d) => cur.prompt(m, d));
  api.setResp = (v) => { resp = v; };
  api.setPrompt = (f) => { cur.prompt = f; };
  return { api, els, posts, el };
}

test('setAll keep ticks every frame, cut all skips', async () => {
  const { api, posts } = load();
  api.setAll('keep');
  await api.send();
  assert.deepEqual(posts[0].body.frames.map(f => f.choice), ['keep', 'keep', 'keep']);
  const b = load();
  b.api.setAll('skip');
  await b.api.send();
  assert.deepEqual(b.posts[0].body.frames.map(f => f.choice), ['skip', 'skip', 'skip']);
  assert.deepEqual(posts[0].body.frames.map(f => f.t), [1, 1.5, 2]);
  assert.equal(posts[0].body.render, false);
});

test('notes stay with their frame', async () => {
  const { api, posts } = load();
  api.setNote('first');
  api.go(1);
  api.setNote('second');
  api.go(-1);
  await api.send();
  assert.deepEqual(posts[0].body.frames.map(f => f.note), ['first', 'second', '']);
});

test('dots add, edit, remove and escape text', () => {
  const { api, els } = load();
  api.addDot(0.5, 0.25, '<b>hi</b>');
  assert.match(els.dots.innerHTML, /&lt;b&gt;hi&lt;\/b&gt;/);
  assert.doesNotMatch(els.dots.innerHTML, /<b>hi/);
  assert.equal(api.P()[0].length, 1);
});

test('dot edit and remove', () => {
  let answer = 'edited';
  const { api, P } = (() => { const l = load(); return { api: l.api, P: l.api.P }; })();
  api.setPrompt(() => answer);
  api.addDot(0.1, 0.1, 'a');
  api.editDot(0);
  assert.equal(P()[0][0].text, 'edited');
  answer = '';
  api.editDot(0);
  assert.equal(Object.keys(P()).length, 0);
});

test('send refuses an all-empty answer', async () => {
  const { api, posts, els } = load();
  await api.send();
  assert.equal(posts.length, 0);
  assert.match(els.st.textContent, /Nothing ticked/);
});

test('render sends render true', async () => {
  const { api, posts } = load(true);
  api.setAll('keep');
  await api.send(true);
  assert.equal(posts[0].body.render, true);
  assert.equal(posts[0].u, 'answer');
});

test('late answer shows already-answered text', async () => {
  const { api, els } = load();
  api.setResp({ ok: true, late: true });
  api.setAll('keep');
  await api.send();
  assert.match(els.st.textContent, /Already answered: this scene was saved but not used\./);
});

test('fetch sends json content type', () => {
  assert.match(html(false), /'Content-Type':'application\/json'/);
});

const spans = (h) => (h.match(/<span /g) || []).length;

test('one-scene gallery: heading Scene 1 of 1, all frames, scene 1 sent', async () => {
  const { api, els, posts } = load();
  assert.match(els.sn.textContent, /Scene 1 of 1/);
  assert.equal(spans(els.strip.innerHTML), 3);
  api.setAll('keep');
  await api.send();
  assert.equal(posts[0].body.scene, 1);
  assert.match(els.st.textContent, /All scenes sent\. Thanks!/);
  assert.equal(els.ck.disabled, true);
});

test('page shows one scene and its heading', () => {
  const { api, els } = load(false, FR3);
  assert.match(els.sn.textContent, /Scene 1 of 3/);
  assert.equal(spans(els.strip.innerHTML), 2);
  api.go(1); api.go(1); api.go(1);
  assert.equal(api.i(), 1);                       // Next stays inside the scene
  assert.equal(els.ps.disabled, true);            // first scene: no Previous
  assert.equal(els.ns.disabled, false);
  api.scene(1); api.scene(1);
  assert.match(els.sn.textContent, /Scene 3 of 3/);
  assert.equal(els.ns.disabled, true);            // last scene: no Next
  assert.equal(api.i(), 3);
  api.go(-1);
  assert.equal(api.i(), 3);                       // Back stays inside the scene
});

test('Keep all and Cut all only touch the current scene', async () => {
  const { api, posts } = load(false, FR3);
  api.scene(1);
  api.setAll('skip');
  await api.send();
  assert.deepEqual(posts[0].body.frames, [{ t: 40, choice: 'skip', note: '', dots: [] }]);
  assert.equal(posts[0].body.scene, 2);
});

test('send moves to the next scene; a sent scene shows Sent and is locked', async () => {
  const { api, els, posts } = load(false, FR3);
  api.setAll('keep');
  await api.send();
  assert.deepEqual(posts[0].body, { question: 'Q <b>?', scene: 1, render: false,
    frames: [{ t: 10, choice: 'keep', note: '', dots: [] }, { t: 10.5, choice: 'keep', note: '', dots: [] }] });
  assert.match(els.sn.textContent, /Scene 2 of 3/);
  api.scene(-1);
  assert.match(els.sn.textContent, /Scene 1 of 3.*Sent/);
  for (const id of ['ck', 'cs', 'note', 'ka', 'ca', 'sb']) assert.equal(els[id].disabled, true, id);
  api.setAll('skip');
  await api.send();
  assert.equal(posts.length, 1);                  // nothing sent again
  // scene 3 is next after 2; sending 3 then jumps back to unsent 2
  api.scene(2);
  api.setAll('keep');
  await api.send();
  assert.match(els.sn.textContent, /Scene 2 of 3/);
  api.setAll('keep');
  await api.send();
  assert.match(els.st.textContent, /All scenes sent\. Thanks!/);
});

test('moving to the next scene and back keeps the unsent ticks', async () => {
  const { api, els, posts } = load(false, FR3);
  api.go(1);
  api.pick('skip');
  api.setNote('look');
  api.scene(1);
  assert.match(els.sn.textContent, /Scene 2 of 3/);
  assert.equal(posts.length, 0);                  // moving sends nothing
  api.scene(-1);
  api.go(1);
  assert.equal(els.cs.checked, true);
  assert.equal(els.ck.disabled, false);
  await api.send();
  assert.deepEqual(posts[0].body.frames.map(f => [f.choice, f.note]), [[null, ''], ['skip', 'look']]);
});

test('Send & Render only on the last unsent scene, and only with a render button', async () => {
  assert.doesNotMatch(html(false, FR3), /Send &amp; Render/);
  assert.match(html(true, FR3), /Send &amp; Render/);
  const plain = load(false, FR3);
  for (let x = 0; x < 3; x++) { plain.api.scene(1); assert.equal(plain.els.sr.style.display, 'none'); }
  const { api, els, posts } = load(true, FR3);
  assert.equal(els.sr.style.display, 'none');     // scene 1 of 3 unsent
  api.scene(2);
  assert.equal(els.sr.style.display, 'none');     // scene 3, but 1 and 2 still unsent
  api.scene(-2);
  api.setAll('keep'); await api.send();
  api.setAll('keep'); await api.send();
  assert.match(els.sn.textContent, /Scene 3 of 3/);
  assert.equal(els.sr.style.display, '');         // the last unsent scene
  api.setAll('skip');
  await api.send(true);
  assert.deepEqual(posts.map(p => p.body.render), [false, false, true]);
  assert.equal(posts[2].body.scene, 3);
  assert.equal(els.sr.style.display, 'none');
});
