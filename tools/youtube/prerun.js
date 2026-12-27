// Pre-run page (inlined by prerun.page): presets fill the page; Go / Continue / Retry / preset buttons post JSON.
(function () {
  const D = JSON.parse(document.getElementById('data').textContent);
  const $ = id => document.getElementById(id);
  const TICKS = ['lucky', 'trim_ends', 'cut_silence', 'cut_fillers', 'mute_sniffs', 'look', 'captions'];
  const msg = (t, bad) => { const m = $('msg'); m.textContent = t; m.style.color = bad ? '#f66' : '#8f8'; };

  document.querySelectorAll('[data-open]').forEach(b => b.onclick = () => $(b.dataset.open).classList.add('on'));
  document.querySelectorAll('[data-close]').forEach(b => b.onclick = () => $(b.dataset.close).classList.remove('on'));

  function seg(k, v) {
    const s = document.querySelector('.seg[data-k=' + k + ']');
    s.querySelectorAll('button').forEach(b => b.classList.toggle('on', b.dataset.v === v));
  }
  function segVal(k) {
    const b = document.querySelector('.seg[data-k=' + k + '] button.on');
    return b ? b.dataset.v : D.defaults[k];
  }
  document.querySelectorAll('.seg').forEach(s => s.onclick = e => { if (e.target.dataset.v) seg(s.dataset.k, e.target.dataset.v); });
  function subs() {
    $('trims').classList.toggle('on', $('o_trim_ends').checked);
    $('gss').classList.toggle('on', $('o_green').checked);
  }
  $('o_trim_ends').onchange = subs; $('o_green').onchange = subs;
  function pick(sel, v) {  // a file no longer in the library falls back to none
    const el = $(sel);
    el.value = [...el.options].some(o => o.value === v) ? v : '';
  }

  function fill() {
    const p = D.presets[$('preset').value] || {options: {}};
    const o = Object.assign({}, D.defaults, p.options || {});
    TICKS.forEach(k => $('o_' + k).checked = o[k] === true);
    $('start_words').value = p.start_words || '';
    $('end_words').value = p.end_words || '';
    ['broll', 'sounds', 'music'].forEach(k => seg(k, o[k]));
    pick('intro', o.intro || ''); pick('outro', o.outro || '');
    const g = o.green || {};
    $('o_green').checked = g.on === true;
    pick('green_bg', g.background || '');
    subs();
  }
  $('preset').onchange = fill;

  function options() {
    const o = {};
    TICKS.forEach(k => o[k] = $('o_' + k).checked);
    ['broll', 'sounds', 'music'].forEach(k => o[k] = segVal(k));
    o.intro = $('intro').value || null; o.outro = $('outro').value || null;
    o.green = {on: $('o_green').checked, background: $('green_bg').value || null};
    o.start_words = $('start_words').value.trim() || null;
    o.end_words = $('end_words').value.trim() || null;
    return o;
  }

  async function post(path, body) {
    let r, j = {};
    try {
      r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
      j = await r.json().catch(() => ({}));
    } catch (e) { msg('Could not reach the server: ' + e, true); return null; }
    if (!r.ok) { msg(j.error || ('Refused (' + r.status + ')'), true); return null; }
    return j;
  }

  const order = [];                                   // slugs in the order Ed tapped them
  function rec() {
    document.querySelectorAll('#recs .rec').forEach(l => {
      const cb = l.querySelector('input'), n = order.indexOf(cb.dataset.slug);
      cb.checked = n >= 0; l.querySelector('.ord').textContent = n >= 0 ? (n + 1) : '';
    });
    if (order.length && D.recs[order[0]] && !$('title').dataset.edited) $('title').value = D.recs[order[0]].title;
    if (order.length && D.recs[order[0]] && $('q_name')) $('q_name').value = D.recs[order[0]].source;
  }
  document.querySelectorAll('#recs input').forEach(cb => cb.onchange = () => {
    const s = cb.dataset.slug, i = order.indexOf(s);
    if (i >= 0) order.splice(i, 1); else order.push(s);
    rec();
  });
  if ($('title')) $('title').oninput = () => { $('title').dataset.edited = '1'; };

  function presetBody() {
    const o = options(), sw = o.start_words, ew = o.end_words;
    delete o.start_words; delete o.end_words;
    return {options: o, start_words: sw, end_words: ew};
  }
  async function savePreset(name) {
    if (await post('/api/yt/preset', {name: name, preset: presetBody()})) {
      msg('Preset "' + name + '" saved.'); setTimeout(() => location.reload(), 900);
    }
  }
  $('p_update').onclick = () => {
    const n = $('preset').value;
    if (!n) { msg('Pick a preset first, or tap Save as new preset.', true); return; }
    savePreset(n);
  };
  $('p_new').onclick = () => {
    const n = (prompt('Name for the new preset:') || '').trim();
    if (n) savePreset(n);
  };
  $('p_del').onclick = async () => {
    const n = $('preset').value;
    if (!n) { msg('Pick a preset to delete.', true); return; }
    if (!confirm('Delete the preset "' + n + '"?')) return;
    if (await post('/api/yt/preset', {name: n, delete: true})) { msg('Preset deleted.'); setTimeout(() => location.reload(), 900); }
  };

  const sf = $('scriptfile'), st = $('script');          // either a script file or pasted text, never both
  if (sf && st) {
    const keep = st.placeholder;
    sf.onchange = () => { st.disabled = !!sf.value; st.placeholder = sf.value ? 'Using the file ' + sf.value + '. Choose "none" to paste text instead.' : keep; };
    st.oninput = () => { if (st.value && sf.value) { sf.value = ''; } };
  }
  $('go').onclick = async () => {
    if (!order.length) { msg('Tap the recording to use first.', true); return; }
    const title = $('title').value.trim();
    if (!title) { msg('The video needs a title.', true); return; }
    $('go').disabled = true;
    const j = await post('/api/yt/start', {slug: order[0], join: order.length > 1 ? order : null, title: title, script: $('script').value, notes: $('notes').value, script_file: $('scriptfile') ? $('scriptfile').value : null,
                                          options: options(), preset: $('preset').value || null});
    if (!j) { $('go').disabled = false; return; }
    msg($('o_lucky').checked ? 'Started. Lucky: Claude does it all and makes the full video.'
                             : 'Started. Claude makes the transcript, then waits for you in Claude.');
    setTimeout(() => location.reload(), 2500);
  };

  function copyText(t, btn) {
    const done = () => { btn.textContent = '✔ Copied: ' + t.split('\n')[0]; };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(t).then(done, () => fallback());
    } else fallback();
    function fallback() {
      const a = document.createElement('textarea');
      a.value = t; document.body.appendChild(a); a.select();
      try { document.execCommand('copy'); done(); } catch (e) { prompt('Copy this:', t); }
      a.remove();
    }
  }
  if ($('q_go')) $('q_go').onclick = async () => {
    $('q_go').disabled = true;
    const j = await post('/api/yt/quick', {name: $('q_name').value, words: $('q_words').checked});
    if (j) location.href = '/edit' + '?slug=' + encodeURIComponent(j.slug);
    else { $('q_go').disabled = false; $('msg').scrollIntoView({block: 'center'}); }
  };

  document.querySelectorAll('button.copy').forEach(b => b.onclick = () => copyText(b.dataset.copy, b));
  document.querySelectorAll('button.cont').forEach(b => b.onclick = async () => {
    b.disabled = true;
    if (await post('/api/yt/continue', {slug: b.dataset.slug})) {
      msg('Going on without you: Claude finishes the first pass and makes the preview.');
      setTimeout(() => location.reload(), 2500);
    } else b.disabled = false;
  });

  document.querySelectorAll('button.retry').forEach(b => b.onclick = async () => {
    b.disabled = true;
    if (await post('/api/yt/retry', {slug: b.dataset.slug})) {
      msg('Trying again from where it stopped.');
      setTimeout(() => location.reload(), 2500);
    } else b.disabled = false;
  });

  rec();
  fill();
})();
