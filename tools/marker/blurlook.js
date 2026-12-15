// Blur look for the mark tool: live blur preview on the picture (paused or playing), the Blur look panel
// (This blur = the picked blur's own look, Default = blur_style.json), Play this blur, Hold = original, Hide lines.
// Uses page globals from index.html: v, cv, marks, sel, navM, activeShapes, save, draw, say, fmtc.
var BLX = (function () {
  var RV = window.RV;
  var DEF = Object.assign({}, RV.LOOK_DEF, {shape: 'oval'}), defDirty = false;
  var SAVED = Object.assign({}, DEF);   // the default the render uses (last loaded or saved)
  var on = localStorage.getItem('mk_blurfx') !== '0', hold = false, hideLines = false, tab = 'this';
  var seg = null, loop = false, segRaf = 0;
  var T = document.createElement('canvas'), Sm = document.createElement('canvas'), E = document.createElement('canvas'), M = document.createElement('canvas');
  function $(i) { return document.getElementById(i); }

  // ---- drawing ----
  function fxOne(ctx, c, q, shape, st) {
    var R = RV.fxRegion(q, c.width, c.height, shape);
    if (R.w < 4 || R.h < 4 || !v.videoWidth) return;
    var kv = v.videoWidth / c.width, k = c.width / 1920, w = R.w, h = R.h;
    T.width = w; T.height = h;
    var tc = T.getContext('2d');
    tc.drawImage(v, R.x * kv, R.y * kv, w * kv, h * kv, 0, 0, w, h);
    E.width = w; E.height = h;
    var ec = E.getContext('2d'), eff = st.effect, src = T;
    if (eff === 'k') { ec.fillStyle = '#000'; ec.fillRect(0, 0, w, h); }
    else {
      if (eff === 'mb' || eff === 'm') {
        var cell = Math.max(1, st.cell * k);
        Sm.width = Math.max(1, w / cell | 0); Sm.height = Math.max(1, h / cell | 0);
        Sm.getContext('2d').drawImage(T, 0, 0, Sm.width, Sm.height);
        ec.imageSmoothingEnabled = false;
        ec.drawImage(Sm, 0, 0, w, h);
        ec.imageSmoothingEnabled = true;
        if (eff === 'mb' && st.sigma > 0) { tc.clearRect(0, 0, w, h); tc.drawImage(E, 0, 0); src = T; ec.clearRect(0, 0, w, h); }
        else src = null;
      }
      if (src) {
        ec.filter = eff !== 'm' && st.sigma > 0 ? 'blur(' + (st.sigma * k) + 'px)' : 'none';
        ec.drawImage(src, 0, 0);
        ec.filter = 'none';
      }
    }
    if (st.darken > 0) { ec.fillStyle = 'rgba(0,0,0,' + st.darken + ')'; ec.fillRect(0, 0, w, h); }
    // feathered mask of the shape (same as the render: shrink by feather, soften by feather/2)
    var fe = (st.feather || 0) * k;
    M.width = w; M.height = h;
    var mc = M.getContext('2d');
    mc.filter = fe > 0 ? 'blur(' + fe / 2 + 'px)' : 'none';
    mc.translate(R.X - R.x, R.Y - R.y); mc.rotate(R.a);
    mc.fillStyle = '#fff'; mc.beginPath();
    if (shape === 'rect') mc.rect(-R.W / 2 + fe, -R.H / 2 + fe, Math.max(1, R.W - 2 * fe), Math.max(1, R.H - 2 * fe));
    else mc.ellipse(0, 0, Math.max(1, R.W / 2 - fe), Math.max(1, R.H / 2 - fe), 0, 0, 7);
    mc.fill();
    ec.globalCompositeOperation = 'destination-in';
    ec.drawImage(M, 0, 0);
    ec.globalCompositeOperation = 'source-over';
    ctx.drawImage(E, R.x, R.y);
  }
  // the look shown for mark m: Default tab shows unsaved default edits on every default blur
  function lookFor(m) { return RV.effStyle(DEF, m); }
  function drawFx(ctx, c, t) {
    if (!on || hold || typeof activeShapes !== 'function') return;
    var A = activeShapes(t);
    if (!A.length) return;
    ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
    A.forEach(function (a) { if (a.q) fxOne(ctx, c, a.q, a.m.shape, lookFor(a.m)); });
    ctx.restore();
  }
  function showing() { return on && !hold; }

  // ---- target blur ----
  // Undo/Redo rebuild the marks list, so re-find a held blur by its start
  function live(m) {
    if (!m || m.mode !== 'B') return null;
    if (marks.indexOf(m) >= 0 || (typeof cur !== 'undefined' && m === cur)) return m;
    return marks.filter(function (x) { return RV.sameBlur(x, m); })[0] || null;
  }
  function target() {
    var t = live(sel && sel.m) || live(typeof navM !== 'undefined' ? navM : null);
    if (t) return t;
    var A = typeof activeShapes === 'function' ? activeShapes(v.currentTime) : [];
    return A.length === 1 ? A[0].m : null;
  }

  // ---- panel ----
  var P = null;
  var SL = [['cell', 'Cell', 4, 150, 1], ['sigma', 'Blur', 0, 80, 1], ['darken', 'Darken', 0, 100, 100], ['feather', 'Feather', 0, 80, 1], ['pad', 'Pad (detector boxes)', 0, 100, 100]];
  function build() {
    if (P) return P;
    P = document.createElement('div');
    P.className = 'rvp'; P.id = 'blp'; P.hidden = true;
    var h = '<div class="rvp-h">Blur look</div>' +
      '<div class="blx-tabs"><button data-tab="this">This blur</button><button data-tab="def">Default</button></div>' +
      '<div class="blx-who"></div>' +
      '<div class="blx-r"><button class="blx-on"></button><button class="blx-hold">Hold = original</button><button class="blx-lines">Hide lines</button></div>' +
      '<div class="blx-r"><button class="blx-play">Play this blur</button><button class="blx-loop">Loop: off</button><button class="blx-hit" hidden>Box from detector</button></div>' +
      '<label class="blx-s"><b>Effect</b><select class="blx-eff"><option value="mb">Mosaic + blur</option><option value="b">Blur only</option><option value="m">Mosaic only</option><option value="k">Solid black</option></select></label>';
    SL.forEach(function (s) { h += '<label class="blx-s" data-k="' + s[0] + '"><b>' + s[1] + '</b><input type="range" min="' + s[2] + '" max="' + s[3] + '"><span></span></label>'; });
    h += '<div class="rvp-b"><button class="blx-reset">Back to default</button><button class="blx-save on">Save as default</button><button class="blx-x">Close</button></div>';
    P.innerHTML = h;
    P.addEventListener('keydown', function (e) { e.stopPropagation(); if (e.key === 'Escape') close(); });
    P.querySelectorAll('[data-tab]').forEach(function (b) { b.onclick = function () { tab = b.dataset.tab; show(); draw(); }; });
    P.querySelector('.blx-on').onclick = function () { on = !on; localStorage.setItem('mk_blurfx', on ? '1' : '0'); show(); draw(); };
    var hb = P.querySelector('.blx-hold');
    hb.onpointerdown = function (e) { e.preventDefault(); hold = true; draw(); };
    ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (ev) { hb.addEventListener(ev, function () { if (hold) { hold = false; draw(); } }); });
    P.querySelector('.blx-lines').onclick = function () { hideLines = !hideLines; show(); draw(); };
    P.querySelector('.blx-play').onclick = playThis;
    P.querySelector('.blx-hit').onclick = boxFromDetector;
    P.querySelector('.blx-loop').onclick = function () { loop = !loop; show(); };
    P.querySelector('.blx-eff').onchange = function (e) { setKey('effect', e.target.value); };
    P.querySelectorAll('.blx-s[data-k]').forEach(function (l) {
      var k = l.dataset.k, s = SL.filter(function (x) { return x[0] === k; })[0];
      l.querySelector('input').oninput = function (e) { setKey(k, +e.target.value / s[4]); };
    });
    P.querySelector('.blx-reset').onclick = function () { var m = target(); if (m && m.style) { delete m.style; save(); say('Blur back to the default look'); show(); draw(); } };
    P.querySelector('.blx-save').onclick = saveDefault;
    P.querySelector('.blx-x').onclick = close;
    (document.getElementById('stage') || document.body).appendChild(P);
    return P;
  }
  function setKey(k, val) {
    if (tab === 'def') { DEF[k] = val; defDirty = true; show(); draw(); return; }
    var m = target();
    if (!m) { say('Pick a blur first (tap it, or use Mark ▶)'); show(); return; }
    var own = RV.editOwnLook(SAVED, DEF, m, k, val);
    if (own) m.style = own; else delete m.style;
    save(); show(); draw();
  }
  function saveDefault() {
    var body = {effect: DEF.effect, cell: DEF.cell, sigma: DEF.sigma, darken: DEF.darken, pad: DEF.pad, feather: DEF.feather, shape: DEF.shape || 'oval'};
    fetch('/api/style', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
      .then(function (r) { if (!r.ok) throw 0; SAVED = Object.assign({}, DEF); defDirty = false; say('Default blur look saved'); show(); })
      .catch(function () { say('Could not save the default look'); });
  }
  function show() {
    if (!P || P.hidden) return;
    var m = target(), def = tab === 'def', look = def ? RV.effStyle(DEF, null) : m ? lookFor(m) : RV.effStyle(DEF, null);
    P.querySelectorAll('[data-tab]').forEach(function (b) { b.classList.toggle('on', b.dataset.tab === tab); });
    var who = P.querySelector('.blx-who');
    if (def) who.textContent = 'Default look for every blur without its own look' + (defDirty ? ' (not saved yet)' : '');
    else if (m) {
      var L = marks.filter(function (x) { return x.mode === 'B'; }).sort(function (a, b) { return a.start - b.start; });
      who.textContent = 'Blur ' + (L.indexOf(m) + 1) + ' of ' + L.length + ' (' + fmtc(m.start) + ') · ' + (m.style ? 'own look' : 'uses the default');
    } else who.textContent = 'Pick a blur: tap it on the picture or the timeline, or use Mark ▶';
    P.querySelector('.blx-on').textContent = 'Show blur: ' + (on ? 'on' : 'off');
    P.querySelector('.blx-on').classList.toggle('on', on);
    P.querySelector('.blx-lines').classList.toggle('on', hideLines);
    P.querySelector('.blx-loop').textContent = 'Loop: ' + (loop ? 'on' : 'off');
    P.querySelector('.blx-play').disabled = !m;
    P.querySelector('.blx-hit').hidden = !hasHits || def || !/K4/.test(typeof file === 'string' ? file : '');
    P.querySelector('.blx-eff').value = look.effect;
    SL.forEach(function (s) {
      var l = P.querySelector('.blx-s[data-k="' + s[0] + '"]'), val = look[s[0]] * s[4];
      l.hidden = s[0] === 'pad' && !def;
      l.querySelector('input').value = val;
      l.querySelector('span').textContent = Math.round(val);
    });
    var dis = !def && !m;
    P.querySelectorAll('.blx-s input, .blx-eff').forEach(function (x) { x.disabled = dis; });
    P.querySelector('.blx-reset').hidden = def;
    P.querySelector('.blx-reset').disabled = !(m && m.style);
    P.querySelector('.blx-save').hidden = !def;
  }
  function open() {
    build();
    ['npanel', 'setp', 'jobp'].forEach(function (i) { var x = $(i); if (x) x.hidden = true; });
    P.hidden = false; show(); draw();
  }
  function close() { if (P) P.hidden = true; hold = false; draw(); }
  function toggle() { if (P && !P.hidden) close(); else open(); }

  // ---- Box from detector: puts the picked blur on the detector's box at this frame ----
  var hasHits = false;
  function boxFromDetector() {
    var m = target(), t = +v.currentTime.toFixed(3);
    if (!m) { say('Pick a blur first'); return; }
    if (m.end !== undefined && (t < m.start - 0.05 || t > m.end + 0.05)) { say('Go to a frame inside this blur first'); return; }
    var off = RV.clockOffset(file), tm = t + off;   // detector times are on the movie clock
    fetch('/api/hit?t=' + tm.toFixed(2)).then(function (r) { return r.json(); }).then(function (h) {
      var q = RV.hitShape(h, tm);
      if (!q) { say('No detector box near this time'); return; }
      var ids = (m.pts || []).filter(function (p) { return p.w; }).map(function (p) { return p.id || 0; });
      var id = sel && sel.m === m ? sel.id : ids.length ? Math.min.apply(null, ids) : 0;
      setKF(m, id, q, t); save(); draw(); say('Blur moved to the detector box');
    }).catch(function () { say('Detector box not available'); });
  }

  // ---- Play this blur ----
  function playThis() {
    var m = target();
    if (!m) { say('Pick a blur first'); return; }
    var s = RV.blurSegment(m);
    if (!s) { say('Press End on this blur first, then play it'); return; }
    seg = {a: s[0], b: Math.min(s[1], v.duration || s[1])};
    v.currentTime = seg.a;
    v.play();
    if (!segRaf) segRaf = requestAnimationFrame(segTick);
    say('Playing blur ' + fmtc(m.start) + ' - ' + fmtc(m.end));
  }
  function segTick() {
    segRaf = 0;
    if (!seg) return;
    if (v.paused && !v.seeking) { seg = null; return; }
    if (v.currentTime >= seg.b) {
      if (loop) v.currentTime = seg.a;
      else { v.pause(); seg = null; draw(); return; }
    }
    segRaf = requestAnimationFrame(segTick);
  }

  function init() {
    fetch('/api/style').then(function (r) { return r.json(); }).then(function (s) {
      if (s && s.effect) { DEF = Object.assign({}, RV.LOOK_DEF, s); SAVED = Object.assign({}, DEF); defDirty = false; show(); draw(); }
    }).catch(function () {});
    fetch('/api/hit?t=0').then(function (r) { return r.json(); }).then(function (h) { hasHits = !!(h && h.d); show(); }).catch(function () {});
    var b = $('blook');
    if (b) b.onclick = toggle;
    // follow the picked blur while the panel is open
    document.addEventListener('pointerup', function () { setTimeout(show, 0); });
  }
  return {drawFx: drawFx, live: showing, init: init, open: open, close: close, show: show,
    hideLines: function () { return hideLines; }};
})();
if (typeof window !== 'undefined') window.BLX = BLX;
