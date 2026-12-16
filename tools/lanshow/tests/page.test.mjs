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

function html(render) {
  const code = 'import json,sys;sys.path.insert(0,sys.argv[1]);import page;' +
    'print(page.build(json.loads(sys.argv[2]),"Q <b>?",sys.argv[3]=="1"))';
  return execFileSync('python3', ['-c', code, path.join(here, '..'), JSON.stringify(FR), render ? '1' : '0']).toString();
}

function load(render = false) {
  const src = html(render).match(/<script>([\s\S]*)<\/script>/)[1];
  const els = {};
  const el = (id) => els[id] ||= { id, style: {}, textContent: '', innerHTML: '', value: '', checked: false,
    clientWidth: 1000, clientHeight: 500, set src(v) { this._src = v; } };
  const document = { getElementById: el };
  const posts = []; let resp = { ok: true };
  const fetch = async (u, o) => { posts.push({ u, body: JSON.parse(o.body) }); return { ok: true, status: 200, json: async () => resp }; };
  const cur = { prompt: () => null };
  const api = new Function('document', 'fetch', 'prompt', src +
    ';return {setAll,pick,go,send,i:()=>k,addDot:(x,y,t)=>addDot(x,y,t),editDot,setNote:(v)=>setNote(v),P:()=>P};')(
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
  api.setAll('skip');
  await api.send();
  assert.deepEqual(posts[1].body.frames.map(f => f.choice), ['skip', 'skip', 'skip']);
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
  assert.match(els.st.textContent, /Already answered: this one was saved but not used\./);
});

test('fetch sends json content type', () => {
  assert.match(html(false), /'Content-Type':'application\/json'/);
});
