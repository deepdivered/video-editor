// Review UI for the mark tool: note panel, Note here, note/status in the marks list,
// cut overlay (dark + mute + skip), timeline strip, settings.
// Browser: window.RVUI (uses index.html globals marks, save, render, say, v, fmtc and window.RV).
// Node: module.exports (only the pure functions applyNote, cutOf, cutLabel, skipTarget, cutOpacity are meant for tests).
var RVUI = (function () {
  var TAGS = {C:'CUT', P:'PAN', B:'BLUR', D:'DELETE BLUR', S:'SOUND', N:'NOTE', M:'MUTE'};

  // Pure: put the note on the mark. S/N always become open requests; C/P/B/D only when a note is written.
  function applyNote(m, text, chip, mode) {
    mode = mode || m.mode;
    var note = [chip, text].map(function (x) { return (x || '').trim(); }).filter(Boolean).join(' — ');
    var noteMode = mode === 'S' || mode === 'N';
    if (note || noteMode) {
      if (note) m.note = note; else delete m.note;
      m.by = 'ed';
      m.status = 'open';
    } else {
      delete m.note;
      if (m.by === 'ed') { delete m.status; delete m.by; }
    }
    return m;
  }

  var pm = null, chip = null, box = null;
  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }
  function panel() {
    if (box) return box;
    box = el('div', 'rvp');
    box.id = 'npanel';
    box.hidden = true;
    box.innerHTML = '<div class="rvp-h"></div><div class="rvp-chips"></div>' +
      '<textarea rows="3" placeholder="Note (use the keyboard mic to speak)"></textarea>' +
      '<div class="rvp-b"><button class="rvp-save on">Save note</button><button class="rvp-skip">Skip</button></div>';
    box.querySelector('.rvp-save').onclick = saveNote;
    box.querySelector('.rvp-skip').onclick = close;
    // keep typing out of the page shortcuts; Esc = Skip, Ctrl/Cmd+Enter = Save
    box.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Escape') close();
      else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveNote(); }
    });
    (document.getElementById('stage') || document.body).appendChild(box);
    return box;
  }
  function open(m) {
    var b = panel(), mode = m.mode, sp = document.getElementById('setp');
    if (sp) sp.hidden = true;
    pm = m; chip = null;
    var h = b.querySelector('.rvp-h');
    h.textContent = '';
    h.appendChild(el('span', 'tag ' + mode, TAGS[mode] || mode));
    h.appendChild(document.createTextNode(' ' + fmtc(m.start) + (m.end !== m.start ? ' - ' + fmtc(m.end) : '')));
    var c = b.querySelector('.rvp-chips');
    c.textContent = '';
    if (mode === 'S') window.RV.S_CHIPS.forEach(function (name) {
      var x = el('button', 'rvp-chip', name);
      x.onclick = function () {
        chip = chip === name ? null : name;
        c.querySelectorAll('button').forEach(function (y) { y.classList.toggle('on', y.textContent === chip); });
      };
      c.appendChild(x);
    });
    c.hidden = mode !== 'S';
    var ta = b.querySelector('textarea');
    ta.value = m.note || '';
    b.hidden = false;
    if (mode === 'N') ta.focus();
  }
  function close() {
    if (box) { box.hidden = true; var ta = box.querySelector('textarea'); ta.blur(); }
    pm = null; chip = null;
  }
  function saveNote() {
    var m = pm;
    if (!m) return close();
    if (marks.indexOf(m) < 0) { close(); say('That mark is gone, note not saved'); return; }
    applyNote(m, box.querySelector('textarea').value, chip, m.mode);
    close();
    save(); render(); say(m.note ? 'Note saved' : 'Saved');
  }
  function afterEnd(m) { open(m); }
  function noteHere() {
    var t = +v.currentTime.toFixed(3), m = {mode:'N', start:t, end:t, pts:[]};
    marks.push(m);
    marks.sort(function (a, b) { return a.start - b.start; });
    save(); render(); open(m);
  }
  // Marks list row: note text, status and OK/Reopen, plus a button to write or edit the note.
  function decorate(row, m) {
    var before = row.querySelector('button');
    var add = function (n) { row.insertBefore(n, before); };
    var txt = m.note || '';
    if (m.by === 'claude' && m.reason) txt += (txt ? ' · ' : '') + 'why: ' + m.reason;
    if (txt) add(el('span', 'rv-note', txt));
    var st = window.RV.statusLabel(m);
    if (st) add(el('span', 'rv-st rv-' + m.status, st));
    var set = function (s) { return function () { m.status = s; save(); render(); }; };
    if (m.status === 'done') {
      var ok = el('button', 'rv-okbtn', 'OK'); ok.onclick = set('ok'); add(ok);
      var ro = el('button', 'rv-rebtn', 'Reopen'); ro.onclick = set('open'); add(ro);
    }
    var nb = el('button', 'rv-nb', m.note ? 'Edit note' : 'Note');
    nb.onclick = function () { open(m); };
    add(nb);
  }
  // ---- Cut overlay, skip cuts, timeline strip, settings ----
  // Pure: the C mark containing t (edges inclusive); with overlaps, the one ending last.
  function cutOf(ms, t) {
    var best = null;
    (ms || []).forEach(function (m) {
      if (m.mode === 'C' && isFinite(m.start) && isFinite(m.end) && m.start <= t && t <= m.end && (!best || m.end > best.end)) best = m;
    });
    return best;
  }
  // Pure: "CUT m:ss" (length of the containing cut) or null.
  function cutLabel(ms, t) {
    var c = cutOf(ms, t);
    if (!c) return null;
    var s = Math.round(c.end - c.start), mm = Math.floor(s / 60), ss = s - mm * 60;
    return 'CUT ' + mm + ':' + (ss < 10 ? '0' : '') + ss;
  }
  // Pure: where Skip cuts jumps to from t (a hair past the end, following cuts that start right there), or null.
  function skipTarget(ms, t) {
    var c = cutOf(ms, t);
    if (!c) return null;
    var e = c.end;
    for (var i = 0; i < 100; i++) { var n = cutOf(ms, e + 0.01); if (!n || n.end <= e) break; e = n.end; }
    return +(e + 0.01).toFixed(3);
  }
  // Pure: overlay opacity from the saved mk_cutop string; default 0.85, clamped to 0..1.
  function cutOpacity(s) {
    if (s == null || s === '') return 0.85;
    var n = parseFloat(s);
    if (!isFinite(n)) return 0.85;
    return Math.min(1, Math.max(0, n));
  }

  // Pure: overlay alpha. While a clip's marks are still loading the picture is fully covered (cuts unknown yet).
  function overlayAlpha(o) {
    if (o.loading) return 1;
    return o.inCut ? o.op : 0;
  }
  var loadingMarks = false;
  // index.html: loading(true) in pick() when v.src changes, loading(false) in load() once marks arrived.
  function loading(b) { loadingMarks = !!b; }

  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, x) { try { localStorage.setItem(k, x); } catch (e) {} }
  var op = 0.85, skip = false, muting = false, prevMuted = false, lastCut = false, lastLabel = '', skipping = false, skipT = null, raf = 0;
  function lead() { return 0.15 * Math.max(1, v.playbackRate || 1); }
  // While playing, also darken a moment before a cut starts so its first frames never show raw.
  function cutNow(t) { return cutOf(marks, t) || (!v.paused && !v.seeking ? cutOf(marks, t + lead()) : null); }

  // Called first in draw(), before shapes and dots. Darkens the whole picture, mutes, and skips (if on).
  function drawOverlay(ctx, cv, t) {
    var c = cutNow(t);
    if (c && skip && !loadingMarks && !v.paused && !skipping && cutOf(marks, t)) {
      var to = skipTarget(marks, t);
      if (to != null && v.duration) to = Math.min(to, v.duration);
      if (to != null && to > t) {
        skipping = true;
        clearTimeout(skipT); skipT = setTimeout(function () { skipping = false; draw(); }, 3000);
        v.currentTime = to;
      }
    }
    // Keep it dark while a seek away from a cut (or a skip) has not shown its new frame yet.
    var dark = !!c || skipping || (v.seeking && lastCut) || loadingMarks;
    if (dark && !muting) { prevMuted = v.muted; v.muted = true; muting = true; }
    else if (!dark && muting) { v.muted = prevMuted; muting = false; }
    lastCut = dark;
    if (!dark) return;
    if (c) lastLabel = cutLabel([c], c.start);
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = 'rgba(0,0,0,' + overlayAlpha({loading: loadingMarks, inCut: true, op: op}) + ')';
    ctx.fillRect(0, 0, cv.width, cv.height);
    if (loadingMarks) { ctx.restore(); return; }
    // label at the visible top-left, same size at any zoom (#zoom is scaled by Z and moved by PX/PY)
    var z = typeof Z === 'number' && Z > 0 ? Z : 1, x0 = typeof PX === 'number' ? -PX / z : 0, y0 = typeof PY === 'number' ? -PY / z : 0;
    ctx.font = 'bold ' + (20 / z) + 'px sans-serif';
    ctx.textBaseline = 'top';
    ctx.lineWidth = 4 / z; ctx.strokeStyle = '#000'; ctx.fillStyle = '#ff3b3b';
    ctx.strokeText(lastLabel, x0 + 8 / z, y0 + 8 / z);
    ctx.fillText(lastLabel, x0 + 8 / z, y0 + 8 / z);
    ctx.restore();
  }
  // While playing, check every frame so the overlay and mute switch on time (timeupdate is only ~4/s).
  function loop() {
    raf = 0;
    if (v.paused) return;
    if (loadingMarks || !!cutNow(v.currentTime) !== lastCut || (skip && cutOf(marks, v.currentTime) && !skipping) || skipping) draw();
    raf = requestAnimationFrame(loop);
  }

  // Timeline strip under the seek bar: one block per mark; tap = pause + go to its start (B: select it).
  function drawStrip() {
    var S = document.getElementById('strip');
    if (!S) return;
    S.textContent = '';
    var dur = v.duration;
    if (!(dur > 0)) return;
    var ms = marks.slice();
    window.RV.blocks(ms, dur).forEach(function (b, i) {
      var m = ms[i], d = el('div', 'rv-blk' + (b.dim ? ' dim' : ''));
      d.style.left = Math.max(0, Math.min(100, b.left)) + '%';
      d.style.width = Math.max(0, b.width) + '%';
      d.style.background = b.color;
      d.title = (TAGS[m.mode] || m.mode) + ' ' + fmtc(m.start) + (m.end !== m.start ? ' - ' + fmtc(m.end) : '');
      d.onclick = function () {
        v.pause();
        v.currentTime = m.start;
        if (m.mode === 'B' && marks.indexOf(m) >= 0) {
          if (!cur) setMode('B');
          var ids = (m.pts || []).filter(function (q) { return q.w; }).map(function (q) { return q.id || 0; });
          if (ids.length) sel = {m: m, id: Math.min.apply(null, ids)};
        }
        draw();
      };
      S.appendChild(d);
    });
  }

  function init() {
    op = cutOpacity(lsGet('mk_cutop'));
    skip = lsGet('mk_skipc') === '1';
    var sb = document.getElementById('skipc'), gb = document.getElementById('setb'), sp = document.getElementById('setp'),
      r = document.getElementById('cutop'), rv = document.getElementById('cutopv'), sx = document.getElementById('setx');
    var showSkip = function () { if (sb) { sb.classList.toggle('on', skip); sb.textContent = 'Skip cuts: ' + (skip ? 'on' : 'off'); } };
    var showOp = function () { if (r) r.value = op; if (rv) rv.textContent = Math.round(op * 100) + '%'; };
    showSkip(); showOp();
    if (sb) sb.onclick = function () { skip = !skip; lsSet('mk_skipc', skip ? '1' : '0'); showSkip(); say('Skip cuts ' + (skip ? 'on' : 'off')); draw(); };
    if (gb && sp) gb.onclick = function () { if (sp.hidden) close(); sp.hidden = !sp.hidden; };
    if (sx && sp) sx.onclick = function () { sp.hidden = true; };
    if (sp) sp.addEventListener('keydown', function (e) { e.stopPropagation(); if (e.key === 'Escape') sp.hidden = true; });
    if (r) r.oninput = function () { op = cutOpacity(r.value); lsSet('mk_cutop', String(op)); showOp(); draw(); };
    v.addEventListener('play', function () { if (!raf) raf = requestAnimationFrame(loop); });
    v.addEventListener('seeking', draw);
    v.addEventListener('seeked', function () { skipping = false; clearTimeout(skipT); draw(); });
    v.addEventListener('durationchange', drawStrip);
    v.addEventListener('loadedmetadata', drawStrip);
    // the page re-sizes the canvas 200 ms after a full-screen change; also do it on the next frame so the overlay covers the new size at once
    document.addEventListener('fullscreenchange', function () { if (typeof size === 'function') requestAnimationFrame(size); });
  }

  return {TAGS:TAGS, applyNote:applyNote, afterEnd:afterEnd, noteHere:noteHere, open:open, close:close, decorate:decorate,
    cutOf:cutOf, cutLabel:cutLabel, skipTarget:skipTarget, cutOpacity:cutOpacity, overlayAlpha:overlayAlpha, loading:loading, drawOverlay:drawOverlay, drawStrip:drawStrip, init:init};
})();
if (typeof window !== 'undefined') window.RVUI = RVUI;
if (typeof module !== 'undefined') module.exports = RVUI;
