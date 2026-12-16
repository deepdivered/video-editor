// Review UI for the mark tool: note panel, Note here, note/status in the marks list,
// cut overlay (dark + mute + skip), timeline strip, settings.
// Browser: window.RVUI (uses index.html globals marks, file, save, saving, saveSnap, render, say, v, fmtc, openId and window.RV, window.PROJ).
// Node: module.exports (only the pure functions applyNote, cutOf, cutLabel, skipTarget, cutOpacity, overlayAlpha, catState, groupWords are meant for tests).
var RVUI = (function () {
  var TAGS = {C:'CUT', P:'PAN', B:'BLUR', D:'DELETE BLUR', S:'SOUND', N:'NOTE', M:'MUTE'};

  // Pure: put the note on the mark. S/N always become open requests; C/P/B/D only when a note is written.
  function applyNote(m, text, chip, mode) {
    mode = mode || m.mode;
    var note = [chip, text].map(function (x) { return (x || '').trim(); }).filter(Boolean).join(' — ');
    var noteMode = mode === 'S' || mode === 'N';
    if (note || noteMode) {
      if (note) m.note = note; else delete m.note;
      // a Claude mark stays Claude's (its reason still shows); touched tells the job Ed has weighed in
      if (m.by === 'claude') m.touched = true; else m.by = 'ed';
      m.status = 'open';
    } else {
      delete m.note;
      if (m.by === 'ed') { delete m.status; delete m.by; }
    }
    return m;
  }

  var pm = null, chip = null, box = null, pinSel = null, pinDrag = null, pinSnap = null;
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
      '<div class="rvp-pins"><span class="rvp-ph">Tap the picture to add a pin. Tap a pin to pick it, then drag or nudge it.</span>' +
      '<div class="rvp-pl"></div><div class="rvp-pn"><button data-pn="-1,0">&#9664;</button><button data-pn="0,-1">&#9650;</button>' +
      '<button data-pn="0,1">&#9660;</button><button data-pn="1,0">&#9654;</button><button class="rvp-undo">Undo pin</button></div></div>' +
      '<textarea rows="3" placeholder="Note (use the keyboard mic to speak). Say pin 1, pin 2 to point at them."></textarea>' +
      '<div class="rvp-b"><button class="rvp-save on">Save note</button><button class="rvp-skip">Skip</button></div>';
    box.querySelector('.rvp-save').onclick = saveNote;
    box.querySelector('.rvp-skip').onclick = skipNote;
    box.querySelector('.rvp-undo').onclick = undoPin;
    box.querySelectorAll('[data-pn]').forEach(function (b) {
      var a = b.dataset.pn.split(',').map(Number), iv = null;
      var stop = function () { clearInterval(iv); iv = null; };
      b.onpointerdown = function (e) { e.preventDefault(); stop(); nudgePin(a); iv = setInterval(function () { nudgePin(a); }, 140); };
      ['pointerup', 'pointerleave', 'pointercancel'].forEach(function (ev) { b.addEventListener(ev, stop); });
    });
    // keep typing out of the page shortcuts; Esc = Skip, Ctrl/Cmd+Enter = Save
    box.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Escape') skipNote();
      else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveNote(); }
    });
    (document.getElementById('stage') || document.body).appendChild(box);
    return box;
  }
  function open(m) {
    var b = panel(), mode = m.mode, sp = document.getElementById('setp');
    if (sp) sp.hidden = true;
    if (J.box && !J.box.hidden) closeJob();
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
    pinSnap = m.pins ? JSON.stringify(m.pins) : null; pinSel = null; pinDrag = null;
    renderPins();
    var ta = b.querySelector('textarea');
    ta.value = m.note || '';
    b.hidden = false;
    if (mode === 'N') ta.focus();
  }
  function close() {
    if (box) { box.hidden = true; var ta = box.querySelector('textarea'); ta.blur(); }
    pm = null; chip = null; pinSel = null; pinDrag = null; pinSnap = null;
    if (typeof draw === 'function') draw();
  }
  // Skip: leave the note as it was, pins included
  function skipNote() {
    if (pm) { if (pinSnap) pm.pins = JSON.parse(pinSnap); else delete pm.pins; }
    close();
  }
  // ---- Note pins ----
  function pinOpen() { return !!(pm && box && !box.hidden); }
  function renderPins() {
    if (!box || !pm) return;
    var l = box.querySelector('.rvp-pl');
    l.textContent = '';
    (pm.pins || []).forEach(function (p) {
      var b = el('button', 'rvp-pin' + (p === pinSel ? ' on' : ''), 'Pin ' + p.n + ' ' + fmtc(p.t));
      b.onclick = function () { v.pause(); v.currentTime = p.t; pinSel = p; renderPins(); draw(); };
      l.appendChild(b);
    });
    box.querySelector('.rvp-undo').disabled = !(pm.pins && pm.pins.length);
  }
  function tol() { return 30 / (typeof Z === 'number' && Z > 0 ? Z : 1); }
  // canvas pointer hooks, called first by the page; true = handled here
  function pinDown(e, xy) {
    if (!pinOpen()) return false;
    var c = document.getElementById('c'), t = +v.currentTime.toFixed(3);
    var p = window.RV.pinHit(pm.pins, t, xy[0], xy[1], c.width, c.height, tol());
    try { c.setPointerCapture(e.pointerId); } catch (err) {}
    if (p) {
      pinSel = p;
      pinDrag = {p: p, dx: p.x * c.width - xy[0], dy: p.y * c.height - xy[1]};
      renderPins(); draw();
    } else {
      // new pin is added on lift, so a pinch or a slide does not leave a stray pin
      pinDrag = {add: true, x: xy[0], y: xy[1], cx: e.clientX, cy: e.clientY};
    }
    return true;
  }
  function pinMove(e, xy) {
    if (!pinDrag) return false;
    var c = document.getElementById('c');
    if (pinDrag.add) {
      if (Math.hypot(e.clientX - pinDrag.cx, e.clientY - pinDrag.cy) > 8) pinDrag.add = false;
      return true;
    }
    if (pinDrag.p) {
      window.RV.movePin(pinDrag.p, (xy[0] + pinDrag.dx) / c.width, (xy[1] + pinDrag.dy) / c.height);
      draw();
    }
    return true;
  }
  function pinUp() {
    if (!pinDrag) return false;
    var d = pinDrag;
    pinDrag = null;
    if (d.add && pinOpen()) {
      var c = document.getElementById('c');
      v.pause();
      pm.pins = pm.pins || [];
      pinSel = window.RV.addPin(pm.pins, +v.currentTime.toFixed(3), d.x / c.width, d.y / c.height);
      say('Pin ' + pinSel.n + ' added');
    }
    renderPins(); draw();
    return true;
  }
  // a second finger (pinch zoom) cancels a pin about to be added or moved
  function pinCancel() { pinDrag = null; }
  function nudgePin(a) {
    if (!pinOpen()) return;
    if (!pinSel) { say('Tap a pin first'); return; }
    if (Math.abs(v.currentTime - pinSel.t) > 0.25) { v.pause(); v.currentTime = pinSel.t; }
    var S = 0.003;
    window.RV.movePin(pinSel, pinSel.x + a[0] * S, pinSel.y + a[1] * S * 1.78);
    draw();
  }
  // removes the picked pin, or else the last one added
  function undoPin() {
    if (!pm || !pm.pins || !pm.pins.length) return;
    var n = pinSel ? pinSel.n : pm.pins.reduce(function (a, p) { return Math.max(a, p.n); }, 0);
    pm.pins = window.RV.removePin(pm.pins, n);
    if (!pm.pins.length) delete pm.pins;
    pinSel = null; say('Pin ' + n + ' removed'); renderPins(); draw();
  }
  // numbered pins of every mark on the frame shown
  function drawPins(ctx, cv, t) {
    var z = typeof Z === 'number' && Z > 0 ? Z : 1, all = marks.slice();
    if (pm && all.indexOf(pm) < 0) all.push(pm);
    ctx.save();
    all.forEach(function (m) {
      window.RV.pinsAt(m.pins, t).forEach(function (p) {
        var X = p.x * cv.width, Y = p.y * cv.height, r = 13 / z, on = p === pinSel;
        ctx.beginPath(); ctx.arc(X, Y, r, 0, 7);
        ctx.fillStyle = (window.RV.COL[m.mode] || '#fff'); ctx.globalAlpha = m === pm ? 0.95 : 0.6; ctx.fill(); ctx.globalAlpha = 1;
        ctx.lineWidth = (on ? 4 : 2) / z; ctx.strokeStyle = on ? '#ffd400' : '#000'; ctx.stroke();
        ctx.fillStyle = '#000'; ctx.font = 'bold ' + (14 / z) + 'px sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
        ctx.fillText(String(p.n), X, Y + 1 / z);
      });
    });
    ctx.restore();
  }
  function saveNote() {
    var m = pm;
    if (!m) return close();
    if (marks.indexOf(m) < 0) { close(); say('That mark is gone, note not saved'); return; }
    applyNote(m, box.querySelector('textarea').value, chip, m.mode);
    if (m.pins && m.pins.length && !m.status) { if (m.by !== 'claude') m.by = 'ed'; m.status = 'open'; }
    close();
    save(); render(); say(m.note ? 'Note saved' : 'Saved');
  }
  function afterEnd(m) { if (window.RV.autoNote(m.mode)) open(m); }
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
    (m.pins || []).forEach(function (p) {
      var pb = el('button', 'rv-pinb', 'pin ' + p.n);
      pb.onclick = function () { v.pause(); v.currentTime = p.t; draw(); };
      add(pb);
    });
    var nb = el('button', 'rv-nb', 'Note');
    nb.onclick = function () { open(m); };
    add(nb);
    if (m.mode === 'C' && m.id != null && isProj() && window.RV.canGallery(PROJ.job)) {
      var gb = el('button', 'rv-gal', 'Gallery');
      gb.disabled = galBusy;
      gb.onclick = function () { makeGallery(m.id); };
      add(gb);
    }
    if (txt || st) add(el('span', 'rv-br'));   // second line: status, OK / Reopen, note text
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
    if (c.end - c.start < 1) return 'CUT 0:00.' + Math.max(0, Math.round((c.end - c.start) * 10));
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
  // Pure: a cut still being recorded (Start pressed, no End yet) darkens from its start to the playhead.
  function recCut(c, t) {
    if (!c || c.mode !== 'C' || !isFinite(c.start) || !(t >= c.start)) return null;
    return {mode: 'C', start: c.start, end: t, rec: true};
  }
  function cutNow(t) {
    var r = recCut(typeof cur !== 'undefined' ? cur : null, t);
    return cutOf(marks, t) || r || (!v.paused && !v.seeking ? cutOf(marks, t + lead()) : null);
  }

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
    if (c) lastLabel = c.rec ? 'CUT (recording)' : cutLabel([c], c.start);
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
    if ((window.BLX && BLX.live()) || (typeof panView === 'function' && panView(v.currentTime)) || loadingMarks || !!cutNow(v.currentTime) !== lastCut || (skip && cutOf(marks, v.currentTime) && !skipping) || skipping) draw();
    raf = requestAnimationFrame(loop);
  }

  // Timeline strip under the seek bar: one block per mark; tap = pause + go to its start (B: select it).
  function tickLabel(t) { return fmtc(t).replace(/\.00$/, ''); }
  function drawStrip() {
    var S = document.getElementById('strip');
    if (!S) return;
    // Mid-drag the handle being held must stay in the page (rebuilding it would drop the pointer capture): only re-place.
    if (drag) { edgeEls.forEach(layoutEdge); stripHead(v.currentTime); return; }
    S.textContent = '';
    edgeEls = [];
    var dur = v.duration;
    if (!(dur > 0)) return;
    var V = window.TVIEW || {}, span = V.span > 0 ? V.span : dur, w0 = V.span > 0 ? V.w0 || 0 : 0;
    var off = typeof clkOff === 'function' ? clkOff() : 0;
    window.RV.rulerTicks(w0 + off, span).forEach(function (tc) {
      var t = tc - off, k = el('div', 'rv-tk', tickLabel(t));
      k.style.left = ((t - w0) / span * 100) + '%';
      S.appendChild(k);
    });
    var ms = marks.slice();
    window.RV.blocks(ms, span, w0).forEach(function (b, i) {
      var l = Math.max(0, b.left), rr = Math.min(100, b.left + b.width);
      if (rr < 0 || l > 100) return;
      var m = ms[i], d = el('div', 'rv-blk' + (b.dim ? ' dim' : ''));
      d.style.left = l + '%';
      d.style.width = Math.max(0, rr - l) + '%';
      d.style.background = b.color;
      d.title = (TAGS[m.mode] || m.mode) + ' ' + fmtc(m.start) + (m.end !== m.start ? ' - ' + fmtc(m.end) : '');
      d.onpointerdown = function (e) { e.stopPropagation(); };
      d.onclick = function (e) { e.stopPropagation(); if (window.pickMark) window.pickMark(m); };
      S.appendChild(d);
      if (m.mode === 'C') {
        var ent = {m: m, blk: d, hs: edgeHandle(m, 'start'), he: edgeHandle(m, 'end')};
        edgeEls.push(ent);
        [ent.hs, ent.he].forEach(function (h) { S.appendChild(h._stick); S.appendChild(h); });
        layoutEdge(ent);
      }
    });
    S.appendChild(el('div', 'rv-ph'));
    stripHead(v.currentTime);
  }
  // playhead line on the strip (hidden when out of view)
  function stripHead(t) {
    var S = document.getElementById('strip'), h = S && S.querySelector('.rv-ph'), V = window.TVIEW || {};
    if (!h || !(V.span > 0)) return;
    var x = (t - (V.w0 || 0)) / V.span * 100;
    h.style.display = x < 0 || x > 100 ? 'none' : '';
    h.style.left = x + '%';
  }

  // ---- Cut edge handles: every C mark gets a stick + dot at each edge (start: up, end: down). Press a dot and pull
  // left or right past a 6 px dead zone: the edge steps one frame at a time, 3 per second, while the pull holds.
  var drag = null, edgeEls = [], STEP_MS = 333;
  function edgeFps() { return typeof FPS === 'number' && FPS > 0 ? FPS : 25; }
  function edgeHandle(m, side) {
    var h = el('div', 'rv-eh ' + (side === 'start' ? 'rv-ehs' : 'rv-ehe'));
    h.title = (side === 'start' ? 'Start' : 'End') + ' of the cut: press and pull left or right to step frame by frame';
    var stick = el('div', 'rv-est ' + (side === 'start' ? 'rv-ess' : 'rv-ese'));
    var dot = el('div', 'rv-edot');
    h.appendChild(dot);
    h._stick = stick; h._side = side;
    h.addEventListener('pointerdown', function (e) { edgeDown(e, m, side, h); });
    h.addEventListener('pointermove', edgeMove);
    h.addEventListener('pointerup', function (e) { e.stopPropagation(); if (drag && e.pointerId === drag.pid) endDrag(); });
    h.addEventListener('pointercancel', function (e) { e.stopPropagation(); if (drag && e.pointerId === drag.pid) endDrag(); });
    h.addEventListener('lostpointercapture', function (e) { if (drag && e.pointerId === drag.pid) endDrag(); });
    h.addEventListener('click', function (e) { e.stopPropagation(); });
    return h;
  }
  function edgeX(t) {
    var V = window.TVIEW || {}, dur = v.duration, span = V.span > 0 ? V.span : dur, w0 = V.span > 0 ? V.w0 || 0 : 0;
    return (t - w0) / span * 100;
  }
  function layoutEdge(ent) {
    var m = ent.m, l = edgeX(m.start), r = edgeX(m.end);
    ent.blk.style.left = Math.max(0, l) + '%';
    ent.blk.style.width = Math.max(0, Math.min(100, r) - Math.max(0, l)) + '%';
    [[ent.hs, l], [ent.he, r]].forEach(function (p) {
      var h = p[0]; if (!h) return;
      var vis = p[1] >= 0 && p[1] <= 100;
      h.style.display = vis ? '' : 'none';
      h.style.left = 'clamp(12px, ' + p[1] + '%, calc(100% - 12px))';   // the 24 px box stays inside the strip
      if (h._stick) { h._stick.style.display = vis ? '' : 'none'; h._stick.style.left = p[1] + '%'; }
    });
  }
  function edgeDown(e, m, side, h) {
    e.stopPropagation();
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    if (drag) return;   // a second finger does not take over a drag in progress
    try { h.setPointerCapture(e.pointerId); } catch (err) {}
    v.pause();
    drag = {m: m, side: side, pid: e.pointerId, x0: e.clientX, dir: 0, timer: null, changed: false, h: h};
    h.classList.add('on');
  }
  function edgeMove(e) {
    if (!drag || e.pointerId !== drag.pid) return;
    e.stopPropagation();
    if (marks.indexOf(drag.m) < 0) { endDrag(); return; }   // the marks were replaced under us
    var d = window.RV.pullDir(e.clientX - drag.x0);
    if (d === drag.dir) return;
    drag.dir = d;
    clearInterval(drag.timer); drag.timer = null;
    if (!d) return;
    edgeStep1();   // the first step comes at once, so a short pull still moves one frame
    drag.timer = setInterval(edgeStep1, STEP_MS);
  }
  function edgeStep1() {
    var d = drag; if (!d || !d.dir) return;
    if (marks.indexOf(d.m) < 0) { endDrag(); return; }
    var m = d.m, fps = edgeFps(), t = m[d.side], RVh = window.RV;
    var n = RVh.edgeClamp(m, d.side, RVh.edgeStep(t, d.dir, fps), fps, v.duration);
    n = Math.round(n * 1e6) / 1e6;
    if (n === t) return;
    m[d.side] = n; d.changed = true;
    marks.sort(function (a, b) { return a.start - b.start; });
    save();            // same path as the Start/End keys: one drag is one Undo step (changes <1 s apart merge)
    v.pause(); v.currentTime = window.RV.edgeSeek(d.side, n, fps);
    edgeEls.forEach(layoutEdge); stripHead(v.currentTime);
    say((d.side === 'start' ? 'Start' : 'End') + ' ' + fmtc(n));
    draw();
  }
  function endDrag() {
    var d = drag; if (!d) return;
    clearInterval(d.timer); d.timer = null;
    drag = null;
    d.h.classList.remove('on');
    if (d.changed) render();
  }
  function edgeDragging() { return !!drag; }
  // press or drag on an empty part of the strip: move the playhead there
  var scrub = false;
  function stripAt(e) {
    var S = document.getElementById('strip'), V = window.TVIEW || {};
    if (!(V.span > 0)) return;
    var r = S.getBoundingClientRect(), f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    v.pause();
    v.currentTime = (V.w0 || 0) + V.span * f;
    draw();
  }
  function stripDown(e) {
    scrub = true;
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch (err) {}
    stripAt(e);
  }
  function stripMove(e) { if (scrub) stripAt(e); }
  function stripUp() { scrub = false; }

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
    var stp = document.getElementById('strip');
    if (stp) { stp.addEventListener('pointerdown', stripDown); stp.addEventListener('pointermove', stripMove); ['pointerup', 'pointercancel'].forEach(function (ev) { stp.addEventListener(ev, stripUp); }); }
    document.addEventListener('visibilitychange', function () { if (document.hidden) endDrag(); });
    v.addEventListener('durationchange', drawStrip);
    v.addEventListener('loadedmetadata', drawStrip);
    // the page re-sizes the canvas 200 ms after a full-screen change; also do it on the next frame so the overlay covers the new size at once
    document.addEventListener('fullscreenchange', function () { if (typeof size === 'function') requestAnimationFrame(size); });
    initJobs();
  }

  // ---- Start job panel, Send notes, job status, Needs you, Words found ----
  // Pure: state of a word category's checkbox.
  function catState(words) {
    var k = Object.keys(words || {}), on = k.filter(function (w) { return words[w]; }).length;
    return on === 0 ? 'off' : on === k.length ? 'on' : 'some';
  }
  // Pure: Words found rows, most found first (ties by word), each with its items by time.
  function groupWords(words) {
    var by = {};
    (words || []).forEach(function (x) { (by[x.word] = by[x.word] || []).push(x); });
    return Object.keys(by).map(function (w) {
      return {word: w, count: by[w].length, items: by[w].slice().sort(function (a, b) { return a.t - b.t; })};
    }).sort(function (a, b) { return b.count - a.count || (a.word < b.word ? -1 : a.word > b.word ? 1 : 0); });
  }

  function $id(i) { return document.getElementById(i); }
  function isProj() { return !!(window.PROJ && window.PROJ.file === file); }
  // POST JSON (the server needs Content-Type: application/json); returns {ok, status, j}; the error text is j.error.
  function postJSON(url, body) {
    return fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
      .then(function (r) { return r.json().catch(function () { return {}; }).then(function (j) { return {ok: r.ok && j.ok !== false, status: r.status, j: j}; }); })
      .catch(function () { return {ok: false, status: 0, j: {error: 'Network error'}}; });
  }
  function errText(r) { return (r.j && r.j.error) || ('Error ' + r.status); }

  // Start job: full-screen, 3 steps (Movie -> What to do -> Go).
  var J = {box: null, step: 1, data: null, prof: null, movie: null, open: {}, busy: false};
  function jobPanel() {
    if (J.box) return J.box;
    var b = el('div', 'rvj');
    b.id = 'jobp';
    b.hidden = true;
    b.innerHTML = '<div class="rvj-h"><b class="rvj-t"></b><button class="rvj-x">Cancel</button></div>' +
      '<div class="rvj-body"></div><div class="rvj-err"></div>' +
      '<div class="rvj-f"><button class="rvj-back">Back</button><button class="rvj-next on">Next</button></div>';
    b.querySelector('.rvj-x').onclick = closeJob;
    b.querySelector('.rvj-back').onclick = function () { if (J.step > 1) { J.step--; drawJob(); } else closeJob(); };
    b.querySelector('.rvj-next').onclick = function () {
      if (J.step === 1) { if (!J.movie) return jobErr('Pick a movie'); J.step = 2; drawJob(); }
      else if (J.step === 2) { J.step = 3; drawJob(); }
      else go();
    };
    b.addEventListener('keydown', function (e) { e.stopPropagation(); if (e.key === 'Escape') closeJob(); });
    document.body.appendChild(b);
    J.box = b;
    return b;
  }
  function jobErr(t) { var e = J.box && J.box.querySelector('.rvj-err'); if (e) e.textContent = t || ''; }
  function openJob() {
    var b = jobPanel(), sp = $id('setp');
    close(); if (sp) sp.hidden = true;
    J.drawnStep = 0; J.step = 1; J.movie = null; J.data = null; J.prof = null; J.open = {}; J.busy = false; J.mode = 'normal';
    b.hidden = false;
    document.body.classList.add('rvj-on');
    drawJob();
    fetch('/api/filters').then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (d) {
      if (b.hidden) return;
      J.data = d;
      J.prof = JSON.parse(JSON.stringify(d.profile || d.defaults));
      fixFolder();
      drawJob();
    }).catch(function () { jobErr('Could not load the movie list'); });
  }
  // Pure: the music folder to use, and the saved one if it no longer exists (shown to Ed, never swapped silently).
  function pickFolder(saved, list) {
    list = list || [];
    if (!list.length || list.indexOf(saved) >= 0) return {folder: saved, missing: null};
    return {folder: list[0], missing: saved};
  }
  function fixFolder() {
    var r = pickFolder(J.prof.music.folder, J.data && J.data.music_folders);
    J.prof.music.folder = r.folder; J.missing = r.missing;
  }
  function closeJob() {
    if (J.box) J.box.hidden = true;
    document.body.classList.remove('rvj-on');
    J.busy = false;
  }
  function drawJob() {
    var b = J.box, body = b.querySelector('.rvj-body'), next = b.querySelector('.rvj-next'), back = b.querySelector('.rvj-back');
    // Redrawing on the same step (a tick, a choice) keeps where Ed had scrolled to; a new step starts at the top.
    var keep = J.drawnStep === J.step ? body.scrollTop : 0;
    J.drawnStep = J.step;
    jobErr('');
    body.textContent = '';
    b.querySelector('.rvj-t').textContent = 'Start job · ' + ['', '1 Movie', '2 What to do', '3 Go'][J.step];
    back.textContent = J.step === 1 ? 'Cancel' : 'Back';
    next.textContent = J.step === 3 ? 'Go' : 'Next';
    next.disabled = J.busy || !J.data || (J.step === 1 && !J.movie);
    if (!J.data) { body.appendChild(el('div', 'rvj-note', 'Loading…')); return; }
    if (J.step === 1) drawMovies(body);
    else if (J.step === 2) drawFilters(body);
    else drawGo(body);
    body.scrollTop = keep;
  }
  function drawMovies(body) {
    var M = J.data.movies || [];
    if (!M.length) { body.appendChild(el('div', 'rvj-note', 'No movies in /videos/in')); return; }
    var find = el('input', 'rvj-find');
    find.type = 'search'; find.placeholder = 'Find a movie';
    var list = el('div', 'rvj-list');
    var fill = function () {
      var q = find.value.trim().toLowerCase();
      list.textContent = '';
      M.forEach(function (n) {
        if (q && n.toLowerCase().indexOf(q) < 0) return;
        var x = el('button', 'rvj-movie' + (n === J.movie ? ' on' : ''), n);
        x.onclick = function () { J.movie = n; J.step = 2; drawJob(); };
        list.appendChild(x);
      });
    };
    find.oninput = fill;
    if (M.length > 8) body.appendChild(find);
    body.appendChild(list);
    fill();
  }
  function sec(body, title, note) {
    var s = el('div', 'rvj-sec');
    s.appendChild(el('div', 'rvj-st', title));
    if (note) s.appendChild(el('div', 'rvj-note', note));
    body.appendChild(s);
    return s;
  }
  function tick(label, checked, onchange, cls) {
    var l = el('label', 'rvj-tick' + (cls ? ' ' + cls : '')), c = el('input');
    c.type = 'checkbox'; c.checked = !!checked;
    c.onchange = function () { onchange(c.checked, c); };
    l.appendChild(c); l.appendChild(el('span', null, label));
    return {label: l, box: c};
  }
  function drawFilters(body) {
    var P = J.prof;
    body.appendChild(el('div', 'rvj-movie-name', J.movie));
    var ws = sec(body, 'Words to mute', P.forms_note);
    Object.keys(P.words).forEach(function (cat) {
      var C = P.words[cat], st = catState(C.words), n = Object.keys(C.words).filter(function (w) { return C.words[w]; }).length;
      var row = el('div', 'rvj-cat');
      var t = tick(C.label + ' (' + n + '/' + Object.keys(C.words).length + ')', st === 'on', function () {
        var all = catState(C.words) !== 'on';
        Object.keys(C.words).forEach(function (w) { C.words[w] = all; });
        drawJob();
      });
      t.box.indeterminate = st === 'some';
      row.appendChild(t.label);
      var ex = el('button', 'rvj-ex', J.open[cat] ? 'Hide words' : 'Words');
      ex.onclick = function () { J.open[cat] = !J.open[cat]; drawJob(); };
      row.appendChild(ex);
      ws.appendChild(row);
      if (J.open[cat]) {
        var wl = el('div', 'rvj-words');
        Object.keys(C.words).forEach(function (w) {
          wl.appendChild(tick(w, C.words[w], function (on) { C.words[w] = on; drawJob(); }).label);
        });
        ws.appendChild(wl);
      }
    });
    var ss = sec(body, 'Scenes');
    Object.keys(P.scenes).forEach(function (k) {
      var S = P.scenes[k], row = el('div', 'rvj-scene');
      row.appendChild(el('span', 'rvj-sl', S.label));
      var bs = el('span', 'rvj-ch');
      S.choices.forEach(function (c) {
        var x = el('button', c === S.value ? 'on' : null, c[0].toUpperCase() + c.slice(1));
        x.onclick = function () { S.value = c; drawJob(); };
        bs.appendChild(x);
      });
      row.appendChild(bs);
      ss.appendChild(row);
    });
    var ms = sec(body, 'Music');
    ms.appendChild(tick('Change music', P.music.change_music, function (on) { P.music.change_music = on; drawJob(); }).label);
    if (P.music.change_music) {
      ms.appendChild(tick('No repeats', P.music.no_repeats, function (on) { P.music.no_repeats = on; }).label);
      var fl = el('label', 'rvj-tick'), s = el('select');
      var F = (J.data.music_folders || []).slice();
      if (F.indexOf(P.music.folder) < 0) F.unshift(P.music.folder);
      F.forEach(function (f) { var o = el('option', null, f); o.value = f; s.appendChild(o); });
      s.value = P.music.folder;
      s.onchange = function () { P.music.folder = s.value; };
      fl.appendChild(el('span', null, 'Folder')); fl.appendChild(s);
      ms.appendChild(fl);
      if (J.missing && P.music.folder !== J.missing) ms.appendChild(el('div', 'rvj-warn', 'Your saved folder "' + J.missing + '" is gone, so this uses "' + P.music.folder + '". Pick one and Save as default to keep it.'));
    }
    var hs = sec(body, 'Mode');
    var mr = el('div', 'rvj-row');
    window.RV.MODES.forEach(function (m) {
      var lb = el('label', 'rvj-mode'), rb = document.createElement('input');
      rb.type = 'radio'; rb.name = 'rvj-mode'; rb.value = m[0]; rb.checked = J.mode === m[0];
      rb.onchange = function () { J.mode = m[0]; drawJob(); };
      lb.appendChild(rb); lb.appendChild(el('div', null, m[1]));   // the words under the button
      mr.appendChild(lb);
    });
    hs.appendChild(mr);
    var bb = el('div', 'rvj-row');
    var rs = el('button', null, "Reset to Ed's rule");
    rs.onclick = function () { J.prof = JSON.parse(JSON.stringify(J.data.defaults)); fixFolder(); drawJob(); };
    var sv = el('button', null, 'Save as default');
    sv.onclick = function () {
      sv.disabled = true;
      postJSON('/api/filters', J.prof).then(function (r) {
        sv.disabled = false;
        if (r.ok) { J.data.profile = JSON.parse(JSON.stringify(J.prof)); say('Filters saved'); jobErr(''); }
        else { jobErr(errText(r)); say(errText(r)); }
      });
    };
    bb.appendChild(rs); bb.appendChild(sv);
    body.appendChild(bb);
  }
  function summary(P) {
    var on = [];
    Object.keys(P.words).forEach(function (c) { Object.keys(P.words[c].words).forEach(function (w) { if (P.words[c].words[w]) on.push(w); }); });
    var sc = Object.keys(P.scenes).map(function (k) { return P.scenes[k].label + ': ' + P.scenes[k].value; });
    return [['Movie', J.movie], ['Mute', on.length ? on.join(', ') : 'nothing'], ['Scenes', sc.join(' · ')],
      ['Music', P.music.change_music ? 'change, folder ' + P.music.folder + (P.music.no_repeats ? ', no repeats' : '') : 'keep'],
      window.RV.modeRow(J.mode)];
  }
  function drawGo(body) {
    var s = sec(body, 'Ready to start');
    summary(J.prof).forEach(function (r) {
      var d = el('div', 'rvj-sum');
      d.appendChild(el('b', null, r[0] + ': ')); d.appendChild(document.createTextNode(r[1]));
      s.appendChild(d);
    });
    s.appendChild(el('div', 'rvj-note', 'Go queues the job; this page shows its status.'));
  }
  function go() {
    if (J.busy) return;
    J.busy = true; drawJob(); jobErr('Starting…');
    postJSON('/api/job', window.RV.jobBody(J.movie, J.prof, J.mode)).then(function (r) {
      J.busy = false;
      if (!r.ok) { drawJob(); jobErr(errText(r)); say(errText(r)); return; }
      closeJob();
      say('Job queued');
      if (typeof openId === 'function') openId('proj/' + r.j.slug);
    });
  }

  // #jobst: job state · step — last log line (project ids only).
  function renderJob() {
    var s = $id('jobst');
    if (!s) return;
    var j = isProj() && PROJ.job;
    if (!j) { s.textContent = ''; return; }
    var log = j.log && j.log.length ? j.log[j.log.length - 1] : '';
    if (log && typeof log !== 'string') log = log.msg || log.text || JSON.stringify(log);
    s.textContent = j.state === 'rendered' && PROJ.last_render ? 'Rendered: ' + PROJ.last_render
      : 'Job: ' + (j.state || '?') + (j.step ? ' · ' + j.step : '') + (log ? ' — ' + log : '');
    s.className = 'rv-js-' + String(j.state || '').replace(/[^a-z]/g, '');
    if (window.RV.canRetry(j)) {
      var b = el('button', 'rv-retry', retrying ? 'Retrying…' : 'Retry');
      b.disabled = retrying;
      b.onclick = retryJob;
      s.appendChild(document.createTextNode(' '));
      s.appendChild(b);
    }
    if (window.RV.canApprove(j)) {
      var ab = el('button', 'rv-approve', 'Approve & render');
      ab.onclick = openApproval;
      s.appendChild(document.createTextNode(' '));
      s.appendChild(ab);
    }
    if (window.RV.canGallery(j)) {
      s.appendChild(document.createTextNode(' Review the cuts in a gallery? '));
      var gb = el('button', 'rv-gal', galBusy ? 'Making…' : 'Make gallery');
      gb.disabled = galBusy;
      gb.onclick = function () { makeGallery(null); };
      s.appendChild(gb);
    }
  }
  // Gallery: the server makes the page (a job step); the link comes back as a Needs line.
  var galBusy = false;
  function makeGallery(markId) {
    if (!isProj() || galBusy || !window.RV.canGallery(PROJ.job)) return;
    var f = PROJ.file;
    galBusy = true; window.render();
    var flush = function () { return saving ? saving.then(flush) : Promise.resolve(); };
    flush().then(function () {
      return postJSON('/api/gallery?slug=' + encodeURIComponent(f.slice(5)) + (markId != null ? '&mark=' + encodeURIComponent(markId) : ''), {});
    }).then(function (r) {
      if (!r.ok) { say(errText(r)); return; }
      say('Making gallery… the link appears under Needs in a minute or two');
      if (isProj() && PROJ.file === f) PROJ.job = Object.assign({}, PROJ.job, {state: 'queued'});
      return fetch('/api/marks?file=' + encodeURIComponent(f.replace('/', '_'))).then(function (x) { return x.json(); }).then(function (d) {
        if (!isProj() || PROJ.file !== f) return;
        PROJ.job = d.job; PROJ.words = d.words; PROJ.guide_items = d.guide_items; PROJ.last_render = d.last_render;
      }).catch(function () {});
    }).then(function () { galBusy = false; renderReview(); });
  }

  // Approve & render: full screen. The server's plain-words list (categories, actions, fixed notes and times only),
  // the blockers (tap = go to that time) and the Not checked lines. Approve posts the rev the list was made from.
  var A = {box: null, list: null, busy: false, file: null, note: ''};
  function approvalPanel() {
    if (A.box) return A.box;
    var b = el('div', 'rvj');
    b.id = 'aprp';
    b.hidden = true;
    b.innerHTML = '<div class="rvj-h"><b class="rvj-t">Approve &amp; render</b><button class="rvj-x">Close</button></div>' +
      '<div class="rvj-body"></div><div class="rvj-err"></div>' +
      '<div class="rvj-f"><button class="rva-go on">Approve and render</button></div>';
    b.querySelector('.rvj-x').onclick = closeApproval;
    b.querySelector('.rva-go').onclick = approve;
    b.addEventListener('keydown', function (e) { e.stopPropagation(); if (e.key === 'Escape') closeApproval(); });
    document.body.appendChild(b);
    A.box = b;
    return b;
  }
  function aprErr(t) { var e = A.box && A.box.querySelector('.rvj-err'); if (e) e.textContent = t || ''; }
  function closeApproval() {
    if (A.box) A.box.hidden = true;
    document.body.classList.remove('rvj-on');
  }
  function openApproval() {
    if (!isProj()) return;
    var b = approvalPanel(), sp = $id('setp'), f = PROJ.file;
    close(); closeJob(); if (sp) sp.hidden = true;
    A.list = null; A.file = f;
    A.note = '';
    b.hidden = false;
    document.body.classList.add('rvj-on');
    drawApproval();
    b.querySelector('.rvj-x').focus();  // keys go to the panel, not to the mark shortcuts behind it
    loadApproval(f);
  }
  // Saves are flushed first, so the list is made from the marks on screen.
  function loadApproval(f) {
    var flush = function () { return saving ? saving.then(flush) : Promise.resolve(); };
    return flush().then(function () {
      return fetch('/api/approval?slug=' + encodeURIComponent(f.slice(5)));
    }).then(function (r) { if (!r.ok) throw 0; return r.json(); }).then(function (d) {
      if (A.file !== f) return;
      A.list = d; drawApproval();
    }).catch(function () { if (A.file === f) aprErr('Could not load the list'); });
  }
  function jumpTo(t) {
    closeApproval();
    v.pause(); v.currentTime = t;
    var m = (marks || []).filter(function (x) { return x.start === t; })[0];
    if (m && window.pickMark) window.pickMark(m); else draw();
  }
  function drawApproval() {
    var b = A.box, body = b.querySelector('.rvj-body'), go = b.querySelector('.rva-go'), L = A.list;
    body.textContent = '';
    aprErr('');
    var blk = L && Array.isArray(L.blockers) ? L.blockers : [];
    go.disabled = A.busy || !L || blk.length > 0;
    go.textContent = A.busy ? 'Queueing…' : 'Approve and render';
    if (!L) { body.appendChild(el('div', 'rvj-note', 'Loading…')); return; }
    if (A.note) body.appendChild(el('div', 'rva-note', A.note));
    body.appendChild(el('div', 'rva-head', window.RV.approvalHead(L)));
    var c = L.counts || {};
    body.appendChild(el('div', 'rvj-note', (c.cut || 0) + ' cuts, ' + (c.mute || 0) + ' mutes, ' + (c.blur || 0) + ' blurs, ' + (c.pan || 0) + ' pans'));
    var rows = window.RV.approvalRows(L);
    var ol = el('ol', 'rva-list');
    rows.forEach(function (r) {
      var li = el('li', r.unsure ? 'rva-unsure' : null);
      li.appendChild(el('span', 'rva-t', r.time));
      li.appendChild(document.createTextNode(' ' + r.text));
      ol.appendChild(li);
    });
    if (!rows.length) body.appendChild(el('div', 'rvj-note', 'No changes: the file would be the whole movie.'));
    else body.appendChild(ol);
    if (blk.length) {
      var bs = sec(body, 'Fix these first (' + blk.length + ')', 'Approve stays off until they are done. Tap one to go to it.');
      bs.classList.add('rva-blk');
      blk.forEach(function (x) {
        var bb = el('button', 'rva-bi', window.RV.clock(x.t) + ' \u2014 ' + x.why);
        bb.onclick = function () { jumpTo(x.t); };
        bs.appendChild(bb);
      });
    }
    var un = Array.isArray(L.unchecked) ? L.unchecked : [];
    if (un.length) {
      var us = sec(body, 'Not checked', null);
      un.forEach(function (t) { us.appendChild(el('div', 'rv-needs-i', t)); });
    }
  }
  // Fetch job / words / guide items again (the job line after a refused render).
  function refreshJob(f) {
    return fetch('/api/marks?file=' + encodeURIComponent(f.replace('/', '_'))).then(function (x) { return x.json(); }).then(function (d) {
      if (!isProj() || PROJ.file !== f) return;
      PROJ.job = d.job; PROJ.words = d.words; PROJ.guide_items = d.guide_items; PROJ.last_render = d.last_render;
      renderReview();
    }).catch(function () {});
  }
  function approve() {
    if (!isProj() || A.busy || !A.list || (A.list.blockers || []).length) return;
    var f = A.file;
    A.busy = true; drawApproval();
    postJSON('/api/render?slug=' + encodeURIComponent(f.slice(5)), {rev: A.list.rev}).then(function (r) {
      A.busy = false;
      if (A.file !== f) return;
      if (!r.ok) {
        if (r.j && Array.isArray(r.j.blockers)) A.list.blockers = r.j.blockers;
        drawApproval(); aprErr(errText(r)); say(errText(r));
        if (r.status === 409 && r.j && typeof r.j.rev === 'number') {  // marks changed: show the new list
          A.list = null; drawApproval();
          loadApproval(f).then(function () { if (A.file === f && A.list) { A.note = 'Marks changed: here is the new list'; drawApproval(); } });
        } else if (r.status === 409 && !(r.j && r.j.blockers)) refreshJob(f);  // a job is busy: show its state
        return;
      }
      closeApproval();
      if (isProj() && PROJ.file === f) PROJ.job = Object.assign({}, PROJ.job, {state: 'render queued'});
      say('Render queued: the job line shows its progress');
      renderReview();
    });
  }
  // Retry: the server moves this film's newest failed request back to the queue (same run folder: it resumes).
  var retrying = false;
  function retryJob() {
    if (!isProj() || retrying) return;
    var f = PROJ.file;
    retrying = true; renderJob();
    postJSON('/api/job-retry?slug=' + encodeURIComponent(f.slice(5)), {}).then(function (r) {
      retrying = false;
      if (!r.ok) { say(errText(r)); renderJob(); return; }
      if (isProj() && PROJ.file === f) PROJ.job = Object.assign({}, PROJ.job, {state: 'queued'});
      say('Job queued again: it carries on from the step that stopped');
      renderReview();
    });
  }
  function busyState(j) { return window.RV.jobBusy(j); }
  // Every 10 s while the job runs: refresh job / words / guide_items; when the job wrote marks (newer rev) or just
  // finished, and nothing is unsaved, take the server's marks and rev too (takeServer keeps the playhead and selection).
  // With a save pending, that save gets the 409 and redoes Ed's change on top.
  function poll() {
    if (!isProj() || !busyState(PROJ.job) || saving || saveSnap || document.hidden) return;
    var f = PROJ.file;
    fetch('/api/marks?file=' + encodeURIComponent(f.replace('/', '_'))).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (!d || !isProj() || PROJ.file !== f) return;
      // a drag on the picture or an open note panel holds a mark object: never swap it out
      var mid = pinOpen() || (typeof window.midEdit === 'function' && window.midEdit());
      var act = window.RV.pollAction({rev: PROJ.rev, dirty: !!(saving || saveSnap || mid), busy: busyState(PROJ.job)}, d);
      if (act === 'reload' && typeof window.takeServer === 'function') { window.takeServer(d); return; }
      PROJ.job = d.job; PROJ.words = d.words; PROJ.guide_items = d.guide_items; PROJ.last_render = d.last_render;
      renderReview();
    }).catch(function () {});
  }

  // Needs you: job needs + guide items not found. Hidden when both are empty.
  function renderNeeds() {
    var b = $id('needs');
    if (!b) return;
    b.textContent = '';
    var L = [];
    if (isProj()) {
      ((PROJ.job && PROJ.job.needs) || []).forEach(function (n) { L.push(String(n)); });
      // the server sends each guide item as a Needs line (reasons.guide_need): category and time, never the guide's text
      (PROJ.guide_items || []).forEach(function (g) {
        if (g && g.found_mark_id === null && typeof g.need === 'string') L.push(g.need);
      });
    }
    b.hidden = !L.length;
    if (!L.length) return;
    b.appendChild(el('div', 'rv-needs-h', 'Needs you'));
    L.forEach(function (t) { var d = el('div', 'rv-needs-i'); d.innerHTML = window.RV.linkify(t); b.appendChild(d); });
  }

  // Send notes to Claude: project ids only; enabled when there are open notes. Saves are flushed first.
  function renderSend() {
    var b = $id('sendn');
    if (!b) return;
    b.hidden = !isProj();
    var n = window.RV.openCount(marks);
    b.disabled = !n || sending;
    b.textContent = 'Send notes to Claude' + (n ? ' (' + n + ')' : '');
  }
  var sending = false;
  function sendNotes() {
    if (!isProj() || sending) return;
    var f = PROJ.file, slug = f.slice(5);
    sending = true; renderSend();
    var flush = function () { return saving ? saving.then(flush) : Promise.resolve(); };
    flush().then(function () {
      return postJSON('/api/notes-job?slug=' + encodeURIComponent(slug), {});
    }).then(function (r) {
      if (!r.ok) { say(errText(r)); return; }
      say('Notes sent to Claude');
      // the server may have given id-less marks an id (one rev bump): take the ids and its rev
      // only when our marks are its marks (ids aside); else the next save gets 409 and reloads
      if (isProj() && PROJ.file === f && !saving && !saveSnap && typeof r.j.rev === 'number'
          && window.RV.adoptIds(marks, r.j.marks)) {
        PROJ.rev = r.j.rev;
        if (typeof window.setBase === 'function') window.setBase(r.j.marks);
      }
      return fetch('/api/marks?file=' + encodeURIComponent(f.replace('/', '_'))).then(function (x) { return x.json(); }).then(function (d) {
        if (!isProj() || PROJ.file !== f) return;
        PROJ.job = d.job; PROJ.words = d.words; PROJ.guide_items = d.guide_items; PROJ.last_render = d.last_render;
      }).catch(function () {});
    }).then(function () { sending = false; renderReview(); });
  }

  // Words found: word (count) rows that open to times; tap time = play 3 s from t-1; Mute/Unmute = M mark on or off.
  var wOpen = {}, wStop = null;
  // Plays a found word for 3 s. Ed seeking elsewhere or pausing cancels the stop, so it never pauses later playback.
  var wAt = null, wHooked = false;
  function playAt(t) {
    clearTimeout(wStop);
    if (!wHooked) {
      wHooked = true;
      v.addEventListener('seeking', function () { if (wAt != null && Math.abs(v.currentTime - wAt) > 0.05) { clearTimeout(wStop); wAt = null; } });
      v.addEventListener('pause', function () { clearTimeout(wStop); wAt = null; });
    }
    wAt = Math.max(0, t - 1);
    v.currentTime = wAt;
    var p = v.play(); if (p && p.catch) p.catch(function () {});
    wStop = setTimeout(function () { wAt = null; if (!v.paused) v.pause(); }, 3000);
  }
  function renderWords() {
    var b = $id('words');
    if (!b) return;
    b.textContent = '';
    var W = isProj() ? PROJ.words || [] : [];
    b.hidden = !W.length;
    if (!W.length) return;
    // muted comes from the marks (M mark at the word's time), never from the stored words[].muted flag
    var mu = function (x) { return window.RV.isMuted(marks, x); };
    var G = groupWords(W), muted = W.filter(mu).length;
    b.appendChild(el('div', 'rv-w-h', 'Words found: ' + W.length + ' (' + muted + ' muted)'));
    G.forEach(function (g) {
      var mc = g.items.filter(mu).length;
      var r = el('button', 'rv-w-row' + (wOpen[g.word] ? ' on' : ''), (wOpen[g.word] ? '▾ ' : '▸ ') + g.word + ' (' + g.count + ')' + (mc ? ' · ' + mc + ' muted' : ''));
      r.onclick = function () { wOpen[g.word] = !wOpen[g.word]; renderWords(); };
      b.appendChild(r);
      if (!wOpen[g.word]) return;
      g.items.forEach(function (it) {
        var d = el('div', 'rv-w-it');
        var tb = el('button', 'rv-w-t', fmtc(it.t));
        tb.onclick = function () { playAt(it.t); };
        var on = mu(it), mb = el('button', 'rv-w-m' + (on ? ' on' : ''), on ? 'Muted' : 'Not muted');
        mb.onclick = function () {
          marks = window.RV.wordsToggle(marks, it);
          marks.sort(function (a, c) { return a.start - c.start; });
          var now = mu(it);
          save(); render(); say(now ? 'Muted' : 'Unmuted');
        };
        d.appendChild(tb); d.appendChild(mb);
        b.appendChild(d);
      });
    });
  }
  // Called from index.html render() after the marks list is drawn.
  var lastCanGal = false;
  function renderReview() {
    var g = isProj() && window.RV.canGallery(PROJ.job);
    if (g !== lastCanGal) { lastCanGal = g; window.render(); return; }  // row buttons appear or hide; render() comes back here
    renderJob(); renderNeeds(); renderSend(); renderWords();
  }
  function initJobs() {
    var sj = $id('startjob'), sn = $id('sendn');
    if (sj) sj.onclick = openJob;
    if (sn) sn.onclick = sendNotes;
    setInterval(poll, 10000);
  }

  return {edgeDragging:edgeDragging, pickFolder:pickFolder, recCut:recCut, TAGS:TAGS, applyNote:applyNote, catState:catState, groupWords:groupWords, renderReview:renderReview, openJob:openJob, closeJob:closeJob, openApproval:openApproval, closeApproval:closeApproval, afterEnd:afterEnd, noteHere:noteHere, pinDown:pinDown, pinMove:pinMove, pinUp:pinUp, pinCancel:pinCancel, pinOpen:pinOpen, hasPins:function(){return !!(pm&&pm.pins&&pm.pins.length);}, pinPicked:function(){return !!pinSel;}, drawPins:drawPins, undoPin:undoPin, open:open, close:close, decorate:decorate,
    cutOf:cutOf, cutLabel:cutLabel, skipTarget:skipTarget, cutOpacity:cutOpacity, overlayAlpha:overlayAlpha, loading:loading, drawOverlay:drawOverlay, drawStrip:drawStrip, stripHead:stripHead, init:init};
})();
if (typeof window !== 'undefined') window.RVUI = RVUI;
if (typeof module !== 'undefined') module.exports = RVUI;
