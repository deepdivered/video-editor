import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const CARDS = [
  { id: 'c1', file: 'c1.jpg', label: '0:10.0' },
  { id: 'c2', file: 'c2.jpg', label: '0:10.5' },
  { id: 'c3', file: null, label: 'gone.mp4' },
];

function html(cards = CARDS) {
  const code = 'import json,sys;sys.path.insert(0,sys.argv[1]);import page;' +
    'print(page.build_pick(json.loads(sys.argv[2]),"Where?",title="PICK A FRAME",help="h"))';
  return execFileSync('python3', ['-c', code, path.join(here, '..'), JSON.stringify(cards)]).toString();
}

async function load(saved = {}) {
  const src = html().match(/<script>([\s\S]*)<\/script>/)[1];
  const els = {};
  const el = (id) => els[id] ||= { id, style: {}, textContent: '', innerHTML: '', disabled: false, on: {},
    addEventListener(t, f) { this.on[t] = f; } };
  const document = { getElementById: el };
  const posts = []; let resp = { ok: true }, fail = false;
  const fetch = async (u, o) => {
    if (!o || !o.method || o.method === 'GET') {
      const has = Object.prototype.hasOwnProperty.call(saved, u);
      return { ok: has, status: has ? 200 : 404, json: async () => saved[u] };
    }
    posts.push({ u, body: JSON.parse(o.body) });
    await new Promise(r => setTimeout(r, 1));
    return { ok: !fail, status: fail ? 500 : 200, json: async () => resp };
  };
  const api = new Function('document', 'fetch', src +
    ';return {choose,send,ready:READY,picked:()=>PICKED,sent:()=>SENT};')(document, fetch);
  api.setResp = (v) => { resp = v; };
  api.setFail = (v) => { fail = v; };
  await api.ready;
  return { api, els, posts };
}

test('picking one card un-picks the others; send posts the card id', async () => {
  const { api, els, posts } = await load();
  assert.equal(els.sb.disabled, true);              // nothing picked yet
  api.choose('c1');
  api.choose('c2');
  assert.equal(api.picked(), 'c2');
  assert.match(els.cards.innerHTML, /id=k-c2[^>]*class="card on"/);
  assert.doesNotMatch(els.cards.innerHTML, /id=k-c1[^>]*class="card on"/);
  assert.equal(els.sb.disabled, false);
  await api.send();
  assert.equal(posts.length, 1);
  assert.equal(posts[0].u, 'answer');
  assert.deepEqual(posts[0].body, { question: 'Where?', pick: 'c2' });
  assert.equal(posts[0].body.scene, undefined);     // saved straight as answer.json
  assert.equal(els.sb.disabled, true);
  api.choose('c1');                                 // sent: no change
  assert.equal(api.picked(), 'c2');
  await api.send();
  assert.equal(posts.length, 1);
});

test('a double tap posts once; a failed send can be tapped again', async () => {
  const { api, els, posts } = await load();
  api.choose('c1');
  api.setFail(true);
  await Promise.all([api.send(), api.send()]);
  assert.equal(posts.length, 1);
  assert.match(els.st.textContent, /Could not send \(500\)/);
  assert.equal(els.sb.disabled, false);
  api.setFail(false);
  await api.send();
  assert.equal(posts.length, 2);
  assert.equal(api.sent(), true);
});

test('a late answer says it was not used', async () => {
  const { api, els } = await load();
  api.setResp({ ok: true, late: true });
  api.choose('c1');
  await api.send();
  assert.match(els.st.textContent, /Already answered/);
});

test('an answer already saved shows as sent', async () => {
  const { api, els } = await load({ 'answer.json': { pick: 'c3' } });
  assert.equal(api.picked(), 'c3');
  assert.equal(api.sent(), true);
  assert.equal(els.sb.disabled, true);
  assert.match(els.st.textContent, /Sent/);
});

test('a tap on a card button picks through data-id, no inline onclick', async () => {
  const { api, els } = await load();
  assert.doesNotMatch(els.cards.innerHTML, /onclick/);
  assert.match(els.cards.innerHTML, /data-id="c2"/);
  const btn = { dataset: { id: 'c2' } };
  els.cards.on.click({ target: { closest: (sel) => (sel === 'button[data-id]' ? btn : null) } });
  assert.equal(api.picked(), 'c2');
  els.cards.on.click({ target: { closest: () => null } });   // a tap beside the buttons
  assert.equal(api.picked(), 'c2');
});
