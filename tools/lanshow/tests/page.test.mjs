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

// saved: files the server already has ({'answer-scene-1.json': body, ...}); GETs of others 404
async function load(render = false, fr = FR, saved = {}) {
  const src = html(render, fr).match(/<script>([\s\S]*)<\/script>/)[1];
  const els = {};
  const el = (id) => els[id] ||= { id, style: {}, textContent: '', innerHTML: '', value: '', checked: false,
    clientWidth: 1000, clientHeight: 500, set src(v) { this._src = v; } };
  const document = { getElementById: el };
  const posts = [], gets = []; let resp = { ok: true }, fail = false;
  const fetch = async (u, o) => {
    if (!o || !o.method || o.method === 'GET') {
      gets.push(u);
      const has = Object.prototype.hasOwnProperty.call(saved, u);
      return { ok: has, status: has ? 200 : 404, json: async () => saved[u] };
    }
    posts.push({ u, body: JSON.parse(o.body) });
    await new Promise(r => setTimeout(r, 1));
    return { ok: !fail, status: fail ? 500 : 200, json: async () => resp };
  };
  const cur = { prompt: () => null };
  const api = new Function('document', 'fetch', 'prompt', src +
    ';return {peek,setAll,pick,go,send,scene,ready:READY,i:()=>k,addDot:(x,y,t)=>addDot(x,y,t),editDot,setNote:(v)=>setNote(v),P:()=>P};')(
    document, fetch, (m, d) => cur.prompt(m, d));
  api.setResp = (v) => { resp = v; };
  api.setFail = (v) => { fail = v; };
  api.setPrompt = (f) => { cur.prompt = f; };
  await api.ready;
  return { api, els, posts, gets, el };
}

test('setAll keep ticks every frame, cut all skips', async () => {
  const { api, posts } = await load();
  api.setAll('keep');
  await api.send();
  assert.deepEqual(posts[0].body.frames.map(f => f.choice), ['keep', 'keep', 'keep']);
  const b = await load();
  b.api.setAll('skip');
  await b.api.send();
  assert.deepEqual(b.posts[0].body.frames.map(f => f.choice), ['skip', 'skip', 'skip']);
  assert.deepEqual(posts[0].body.frames.map(f => f.t), [1, 1.5, 2]);
  assert.equal(posts[0].body.render, false);
});

test('notes stay with their frame', async () => {
  const { api, posts } = await load();
  api.setNote('first');
  api.go(1);
  api.setNote('second');
  api.go(-1);
  await api.send();
  assert.deepEqual(posts[0].body.frames.map(f => f.note), ['first', 'second', '']);
});

test('dots add, edit, remove and escape text', async () => {
  const { api, els } = await load();
  api.addDot(0.5, 0.25, '<b>hi</b>');
  assert.match(els.dots.innerHTML, /&lt;b&gt;hi&lt;\/b&gt;/);
  assert.doesNotMatch(els.dots.innerHTML, /<b>hi/);
  assert.equal(api.P()[0].length, 1);
});

test('dot edit and remove', async () => {
  let answer = 'edited';
  const l = await load(); const api = l.api, P = l.api.P;
  api.setPrompt(() => answer);
  api.addDot(0.1, 0.1, 'a');
  api.editDot(0);
  assert.equal(P()[0][0].text, 'edited');
  answer = '';
  api.editDot(0);
  assert.equal(Object.keys(P()).length, 0);
});

test('send refuses an all-empty answer', async () => {
  const { api, posts, els } = await load();
  await api.send();
  assert.equal(posts.length, 0);
  assert.match(els.st.textContent, /Nothing ticked/);
});

test('render sends render true', async () => {
  const { api, posts } = await load(true);
  api.setAll('keep');
  await api.send(true);
  assert.equal(posts[0].body.render, true);
  assert.equal(posts[0].u, 'answer');
});

test('late answer shows already-answered text', async () => {
  const { api, els } = await load();
  api.setResp({ ok: true, late: true });
  api.setAll('keep');
  await api.send();
  assert.match(els.st.textContent, /Already answered: this scene was saved but not used\./);
});

test('fetch sends json content type', async () => {
  assert.match(html(false), /'Content-Type':'application\/json'/);
});

const spans = (h) => (h.match(/<span /g) || []).length;

test('one-scene gallery: heading Scene 1 of 1, all frames, scene 1 sent', async () => {
  const { api, els, posts } = await load();
  assert.match(els.sn.textContent, /Scene 1 of 1/);
  assert.equal(spans(els.strip.innerHTML), 3);
  api.setAll('keep');
  await api.send();
  assert.equal(posts[0].body.scene, 1);
  assert.match(els.st.textContent, /All scenes sent\. Thanks!/);
  assert.equal(els.ck.disabled, true);
});

test('page shows one scene and its heading', async () => {
  const { api, els } = await load(false, FR3);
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
  const { api, posts } = await load(false, FR3);
  api.scene(1);
  api.setAll('skip');
  await api.send();
  assert.deepEqual(posts[0].body.frames, [{ t: 40, choice: 'skip', note: '', dots: [] }]);
  assert.equal(posts[0].body.scene, 2);
});

test('send moves to the next scene; a sent scene shows Sent and is locked', async () => {
  const { api, els, posts } = await load(false, FR3);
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
  const { api, els, posts } = await load(false, FR3);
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
  const plain = await load(false, FR3);
  for (let x = 0; x < 3; x++) { plain.api.scene(1); assert.equal(plain.els.sr.style.display, 'none'); }
  const { api, els, posts } = await load(true, FR3);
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

const scene6 = Array.from({ length: 6 }, (_, x) => ({ file: 's' + x + '.jpg', t: 10.0 * (x + 1),
  label: 'x', group: 'g' + x, scene: x + 1 }));
const saved5 = Object.fromEntries([1, 2, 3, 4, 5].map(n => ['answer-scene-' + n + '.json',
  { question: 'Q', scene: n, render: false,
    frames: [{ t: 10.0 * n, choice: n == 2 ? 'skip' : 'keep', note: n == 2 ? 'mine' : '',
      dots: n == 2 ? [{ x: 0.5, y: 0.5, text: 'd' }] : [] }] }]));

test('scenes the server already has are sent and restored; opens on the first unsent', async () => {
  const { api, els, posts, gets } = await load(true, scene6, saved5);
  assert.ok(gets.includes('answer-scene-1.json') && gets.includes('answer.json'));
  assert.match(els.sn.textContent, /Scene 6 of 6/);
  assert.equal(els.sr.style.display, '');          // the last unsent scene: Send & Render
  assert.equal(els.sb.disabled, false);
  api.scene(-4);
  assert.match(els.sn.textContent, /Scene 2 of 6.*Sent/);
  assert.equal(els.cs.checked, true);              // restored tick, note and dot
  assert.equal(els.note.value, 'mine');
  assert.equal(api.P()[1].length, 1);
  assert.equal(els.ck.disabled, true);
  assert.equal(posts.length, 0);
});

test('answer.json on the server: all scenes sent', async () => {
  const { els } = await load(false, FR3, { 'answer.json': { frames: [] } });
  assert.match(els.st.textContent, /All scenes sent\. Thanks!/);
  assert.equal(els.sb.disabled, true);
});

test('a double tap posts once; a failed send can be tapped again', async () => {
  const { api, els, posts } = await load(false, FR3);
  api.setAll('keep');
  const a = api.send(), b = api.send();
  assert.equal(els.sb.disabled, true);             // disabled before the fetch
  await Promise.all([a, b]);
  assert.equal(posts.length, 1);
  assert.match(els.sn.textContent, /Scene 2 of 3/);
  assert.equal(els.sb.disabled, false);            // the next scene can be sent
  api.setFail(true);
  api.setAll('keep');
  await api.send();
  assert.equal(posts.length, 2);
  assert.match(els.st.textContent, /Could not send \(500\)/);
  assert.equal(els.sb.disabled, false);            // failed: tap again
  api.setFail(false);
  await api.send();
  assert.equal(posts.length, 3);
  assert.match(els.sn.textContent, /Scene 3 of 3/);
});

test('hold to remove blur shows the raw frame only while held', async () => {
  const fr = [{ file: 'b1.jpg', raw: 'raw-b1.jpg', t: 1.0, label: '0:01.0' },
              { file: 'f2.jpg', raw: null, t: 2.0, label: '0:02.0' },
              { file: null, raw: 'raw-h3.jpg', t: 3.0, label: '0:03.0' }];
  const { api, els } = await load(false, fr);
  assert.equal(els.ub.style.display, '');
  api.peek(true);
  assert.equal(els.i._src, 'raw-b1.jpg');
  api.peek(false);
  assert.equal(els.i._src, 'b1.jpg');
  api.go(1);                                  // clean frame: no button, peek does nothing
  assert.equal(els.ub.style.display, 'none');
  api.peek(true);
  assert.equal(els.i._src, 'f2.jpg');
  api.go(1);                                  // hidden frame: hold shows it, release hides it
  assert.equal(els.ub.style.display, '');
  api.peek(true);
  assert.equal(els.i._src, 'raw-h3.jpg');
  assert.equal(els.i.style.display, 'block');
  api.peek(false);
  assert.equal(els.i.style.display, 'none');
  assert.equal(els.hid.style.display, 'block');
});
