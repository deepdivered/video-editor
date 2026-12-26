// Pure review logic (no DOM). Browser: window.RV. Node: module.exports.
var RV = (function () {
  var COL = {C:'#ff6b6b',P:'#6bb6ff',B:'#ffd23f',D:'#c58bff',S:'#4dd0e1',N:'#ffffff',M:'#ff9f43',music:'#3ecf6e',piece:'#666'};
  var S_CHIPS = ['music too loud','music too quiet','change track','mute this','dialog hard to hear','swear missed'];

  // strip blocks as % of a window [w0, w0+dur] (w0 defaults to 0 = whole clip)
  function blocks(marks, dur, w0) {
    w0 = w0 || 0;
    return (marks || []).map(function (m) {
      var len = m.end - m.start;
      return {
        mode: m.mode, start: m.start, end: m.end,
        left: dur > 0 ? (m.start - w0) / dur * 100 : 0,
        width: len > 0 && dur > 0 ? len / dur * 100 : 0.4,
        color: COL[m.mode] || COL.piece,
        dim: m.status === 'done' || m.status === 'ok'
      };
    });
  }

  function cutAt(marks, t) {
    return (marks || []).some(function (m) { return m.mode === 'C' && m.start <= t && t <= m.end; });
  }

  // The M marks are the truth (word.muted is ignored).
  // A word is muted when an M mark covers it (0.05 s slack each side), so job margins and longer hand-made mutes count.
  function mutes(m, word) {
    return m.mode === 'M' && m.start <= word.t + 0.05 && m.end >= word.end - 0.05;
  }
  function isMuted(marks, word) {
    return (marks || []).some(function (m) { return mutes(m, word); });
  }

  function wordsToggle(marks, word) {
    var out = (marks || []).slice();
    if (isMuted(out, word)) {
      // remove only the tightest mute covering this word, so mutes of nearby words stay
      var best = null;
      out.forEach(function (m) { if (mutes(m, word) && (!best || m.end - m.start < best.end - best.start)) best = m; });
      return out.filter(function (m) { return m !== best; });
    }
    out.push({mode:'M', start:word.t, end:word.end, note:word.word, by:'ed', status:'open'});
    return out;
  }

  function statusLabel(m) {
    if (!m) return '';
    if (m.status === 'open') return 'open';
    if (m.status === 'done') return 'done ✓ ' + (m.reply || '');
    if (m.status === 'ok') return 'OK';
    return '';
  }

  // Send notes reply: the server gave id-less marks an id. Take the ids only when our marks
  // are the server's marks with ids aside (same order, same content; an id we already have
  // must be the same). Anything else (a job or another tab changed the marks, Ed added one)
  // changes nothing and returns false: the next save gets the normal 409 and reloads.
  function canon(v) {
    if (Array.isArray(v)) return '[' + v.map(canon).join(',') + ']';
    if (v && typeof v === 'object') {
      return '{' + Object.keys(v).sort().filter(function (k) { return v[k] !== undefined; })
        .map(function (k) { return JSON.stringify(k) + ':' + canon(v[k]); }).join(',') + '}';
    }
    return JSON.stringify(v);
  }
  function noId(m) {
    var o = {};
    Object.keys(m || {}).forEach(function (k) { if (k !== 'id') o[k] = m[k]; });
    return canon(o);
  }
  function adoptIds(marks, server) {
    if (!Array.isArray(marks) || !Array.isArray(server) || marks.length !== server.length) return false;
    for (var i = 0; i < marks.length; i++) {
      var m = marks[i], s = server[i];
      if (!m || !s || typeof s.id !== 'string' || !s.id) return false;
      if (m.id && m.id !== s.id) return false;
      if (noId(m) !== noId(s)) return false;
    }
    marks.forEach(function (m, i) { if (!m.id) m.id = server[i].id; });
    return true;
  }

  // ---- a job writing the marks while a tab is open (I2) ----
  // A busy state the server marks stale (no request of the film in the queue: left over) is not busy (M3).
  function jobBusy(j) { return !!(j && j.state && !j.stale && j.state !== 'ready' && j.state !== 'done' && j.state !== 'rendered'); }
  // What a poll result means. local {rev, dirty (a save is pending), busy (the job ran at the
  // last look)}, server {rev, job}: 'reload' the marks when they changed (newer rev) or the job
  // just finished, and nothing is unsaved; else only 'status' (an unsaved change gets the 409).
  function pollAction(local, server) {
    var newer = typeof server.rev === 'number' && server.rev > local.rev;
    var older = typeof server.rev === 'number' && server.rev < local.rev;  // a stale read: never go back
    var finished = !!local.busy && !jobBusy(server.job);
    return (newer || finished) && !older && !local.dirty ? 'reload' : 'status';
  }
  // Make gallery / per-cut Gallery: only once a job has finished (the server makes the final call).
  function canGallery(j) { return !!(j && (j.state === 'ready' || j.state === 'rendered') && !jobBusy(j)); }
  // The mark tool's job line offers Retry only for a job stopped with "needs you" (I5).
  function canRetry(j) { return !!(j && j.state === 'needs you'); }
  // ---- Approve & render (Plan 3) ----
  // The Approve & render button shows once a job has finished: a ready draft, after a render, after a render
  // whose checks failed ("needs you" set by render_report), or on a left-over busy state (projects.can_approve).
  function canApprove(j) {
    return !!(j && (j.state === 'ready' || j.state === 'rendered' || (j.state === 'needs you' && j.step === 'render_report') ||
      (j.stale && j.state !== 'needs you')));
  }
  // m:ss, or h:mm:ss from one hour (whole seconds, rounded down).
  function clock(t) {
    t = Math.max(0, Math.floor(+t || 0));
    var h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60, p = function (x) { return (x < 10 ? '0' : '') + x; };
    return h ? h + ':' + p(m) + ':' + p(s) : m + ':' + p(s);
  }
  function hms(t) {
    t = Math.max(0, Math.floor(+t || 0));
    var p = function (x) { return (x < 10 ? '0' : '') + x; };
    return Math.floor(t / 3600) + ':' + p(Math.floor(t % 3600 / 60)) + ':' + p(t % 60);
  }
  // First line of the approval panel: the new file's name and its length (approval_list's out_name_hint, length).
  function approvalHead(list) {
    list = list || {};
    var len = typeof list.length === 'number' && isFinite(list.length) ? 'about ' + hms(list.length) : 'length unknown';
    return 'New file: ' + (list.out_name_hint || '') + ', ' + len;
  }
  // approval_list items -> rows {time, text, action, unsure} in movie order. Items that start in the same second
  // form a group: its unsure items come first. The text is fixed words only: Unsure, category, action, note, and
  // a story note the server already cleaned; an item with no category that Ed made reads "Your mark".
  function approvalRows(list) {
    var items = list && Array.isArray(list.items) ? list.items : [];
    var rows = items.filter(function (i) { return i && isFinite(i.t0); }).map(function (i, n) {
      var t1 = isFinite(i.t1) ? i.t1 : i.t0, a = clock(i.t0), b = clock(t1);
      var parts = [i.unsure ? 'Unsure' : null, i.category || (i.by === 'ed' ? 'Your mark' : null), i.action, i.note,
        i.story ? 'Story: ' + i.story : null];
      return {k: [Math.floor(i.t0), i.unsure ? 0 : 1, n],
        row: {time: a === b ? a : a + '\u2013' + b, text: parts.filter(Boolean).join(' \u00b7 '), action: i.action, unsure: !!i.unsure}};
    });
    rows.sort(function (x, y) { return x.k[0] - y.k[0] || x.k[1] - y.k[1] || x.k[2] - y.k[2]; });
    return rows.map(function (x) { return x.row; });
  }
  // The mark in `marks` with m's id (a selection kept across a reload), or null.
  function sameMark(m, marks) {
    if (!m || !m.id) return null;
    for (var i = 0; i < (marks || []).length; i++) if (marks[i] && marks[i].id === m.id) return marks[i];
    return null;
  }
  // After a 409: redo Ed's change (base -> mine) on the server's marks. Pure adds, deletes and
  // edits of marks the server still has unchanged are kept: {ok: true, marks}. An edit of a mark
  // the server removed or changed too gives {ok: false, why} (the caller keeps the server's).
  // An id-less mark is matched by its content (the job may have given it an id since).
  function reapply(base, mine, server) {
    base = base || []; mine = mine || []; server = server || [];
    var used = {}, pair = [];
    mine.forEach(function (l) {
      var j = -1;
      for (var i = 0; i < base.length && j < 0; i++) {
        if (used[i]) continue;
        if (l.id ? base[i].id === l.id : (!base[i].id && noId(base[i]) === noId(l))) j = i;
      }
      if (j >= 0) used[j] = true;
      pair.push(j);
    });
    var out = server.slice();
    var find = function (b) {
      for (var i = 0; i < out.length; i++) {
        if (b.id ? out[i].id === b.id : noId(out[i]) === noId(b)) return i;
      }
      return -1;
    };
    for (var i = 0; i < base.length; i++) {         // deletes (an id'd one already gone is fine)
      if (used[i]) continue;
      var k = find(base[i]);
      if (k >= 0) out.splice(k, 1);
      else if (!base[i].id) return {ok: false, why: 'the job changed the same mark'};  // can't tell it apart
    }
    for (var n = 0; n < mine.length; n++) {
      var l = mine[n], b = pair[n] >= 0 ? base[pair[n]] : null;
      if (!b) { out.push(l); continue; }           // an add
      if (canon(b) === canon(l)) continue;         // unchanged by Ed
      var at = find(b);
      if (at < 0) return {ok: false, why: 'a mark you changed was removed by the job'};
      if (canon(out[at]) !== canon(b)) return {ok: false, why: 'the job changed the same mark'};
      out[at] = l;
    }
    out = out.map(function (m, i) { return [m, i]; });
    out.sort(function (a, c) { return (a[0].start - c[0].start) || (a[1] - c[1]); });
    return {ok: true, marks: out.map(function (x) { return x[0]; })};
  }

  function openCount(marks) {
    return (marks || []).filter(function (m) { return m.status === 'open'; }).length;
  }

  // Note pins: numbered points on the picture, each on its own frame. x,y are 0..1 of the picture.
  var PIN_WIN = 0.25;
  function clamp01(v) { return Math.round(Math.min(1, Math.max(0, +v || 0)) * 1e4) / 1e4; }
  function addPin(pins, t, x, y) {
    var n = pins.reduce(function (a, p) { return Math.max(a, p.n || 0); }, 0) + 1;
    var p = {n: n, t: Math.round(t * 1000) / 1000, x: clamp01(x), y: clamp01(y)};
    pins.push(p);
    return p;
  }
  function removePin(pins, n) { return (pins || []).filter(function (p) { return p.n !== n; }); }
  function pinsAt(pins, t) { return (pins || []).filter(function (p) { return Math.abs(p.t - t) <= PIN_WIN; }); }
  // nearest visible pin to canvas point (px,py) on a WxH canvas, within tol pixels
  function pinHit(pins, t, px, py, W, H, tol) {
    var best = null, bd = tol;
    pinsAt(pins, t).forEach(function (p) {
      var d = Math.hypot(p.x * W - px, p.y * H - py);
      if (d <= bd) { bd = d; best = p; }
    });
    return best;
  }
  function movePin(p, x, y) { p.x = clamp01(x); p.y = clamp01(y); return p; }
  // Cut edge handles. The next frame boundary from t in direction dir (+1/-1) on the grid k/fps;
  // a t already on the grid (within float noise) moves a whole frame.
  function edgeStep(t, dir, fps) {
    if (!dir) return t;
    var q = t * fps, k = Math.round(q);
    if (Math.abs(q - k) < 1e-3) k += dir > 0 ? 1 : -1;
    else k = dir > 0 ? Math.ceil(q) : Math.floor(q);
    return k / fps;
  }
  // Keep a dragged edge in 0..dur and at least one frame from the other edge. side: 'start' or 'end'.
  function edgeClamp(mark, side, t, fps, dur) {
    var f = 1 / fps;
    return side === 'start' ? Math.max(0, Math.min(t, mark.end - f)) : Math.min(dur, Math.max(t, mark.start + f));
  }
  // Where to seek for a dragged edge so Ed never sees inside the cut: the kept frame before the start edge, the end edge itself.
  function edgeSeek(side, t, fps) {
    return side === 'start' ? Math.max(0, Math.round((t - 1 / fps) * 1e6) / 1e6) : t;
  }
  // Direction of a pull of dx px from the press point: -1, 0 (inside the dead zone) or 1.
  function pullDir(dx, dead) {
    if (dead == null) dead = 6;
    return dx > dead ? 1 : dx < -dead ? -1 : 0;
  }
  // Undo history of whole-marks snapshots (JSON strings). Changes less than 1 s apart
  // (a held nudge, a drag) are one step. reset() on clip load.
  function history(limit) {
    var stack = [], redos = [], last = null, lastAt = 0;
    return {
      reset: function (j) { stack = []; redos = []; last = j; lastAt = 0; },
      record: function (j, now) {
        if (last === null) { last = j; return; }
        if (j === last) return;
        redos = [];
        if (!lastAt || now - lastAt > 1000) { stack.push(last); if (stack.length > limit) stack.shift(); }
        lastAt = now; last = j;
      },
      undo: function () {
        if (!stack.length) return null;
        redos.push(last);
        last = stack.pop(); lastAt = 0;
        return last;
      },
      redo: function () {
        if (!redos.length) return null;
        stack.push(last);
        last = redos.pop(); lastAt = 0;
        return last;
      },
      size: function () { return stack.length; }
    };
  }
  // ◀ Mark / Mark ▶: next (dir 1) or previous (dir -1) mark start from t; `last` = mark jumped to before,
  // so marks sharing a start time are visited one by one
  function nextMark(ms, t, dir, last) {
    var L = (ms || []).filter(function (m) { return isFinite(m.start); })
      .map(function (m, i) { return {m: m, i: i}; })
      .sort(function (a, b) { return a.m.start - b.m.start || a.i - b.i; })
      .map(function (x) { return x.m; });
    var k = last ? L.indexOf(last) : -1;
    if (k >= 0 && Math.abs(t - last.start) < 0.05) return L[k + dir] || null;
    if (dir > 0) { for (var i = 0; i < L.length; i++) if (L[i].start > t + 0.05) return L[i]; return null; }
    for (var j = L.length - 1; j >= 0; j--) if (L[j].start < t - 0.05) return L[j];
    return null;
  }
  // timeline zoom: seconds shown (0 = whole clip)
  var SPANS = [0, 3600, 1800, 600, 300, 120, 60, 30, 10, 5];
  function spanLabel(s) { return !s ? 'Full' : s >= 3600 ? (s / 3600) + ' h' : s >= 60 ? (s / 60) + ' min' : s + ' s'; }
  // window start for a zoom centred on the playhead
  function centerWindow(dur, span, t) {
    if (!(span > 0) || !(dur > span)) return 0;
    return Math.round(Math.min(dur - span, Math.max(0, t - span / 2)) * 1000) / 1000;
  }
  // ruler labels: round times, at most 7 steps across the view
  var TICK_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
  function rulerTicks(w0, span) {
    if (!(span > 0)) return [];
    var st = TICK_STEPS[TICK_STEPS.length - 1];
    for (var i = 0; i < TICK_STEPS.length; i++) if (span / TICK_STEPS[i] <= 7) { st = TICK_STEPS[i]; break; }
    var out = [];
    for (var t = Math.ceil(w0 / st - 1e-9) * st; t <= w0 + span + 1e-9; t += st) out.push(t + 0);
    return out;
  }
  // start of the visible window: keep w0 while t is in view, else page so t sits at 10%
  function viewWindow(dur, span, t, w0) {
    if (!(span > 0) || !(dur > span)) return 0;
    var max = dur - span;
    if (!(t >= w0 && t <= w0 + 0.98 * span)) w0 = t - 0.1 * span;
    return Math.round(Math.min(max, Math.max(0, w0)) * 1000) / 1000;
  }
  // preview clips cut from Halloween v10: show v10 movie time (same table the mark tool always used)
  function clockOffset(file) { file = String(file || ''); return /K4/.test(file) ? 2769.29 : /K3/.test(file) ? 3542.31 : 0; }
  function bigTime(t) {
    t = Math.max(0, +t || 0);
    var h = Math.floor(t / 3600), m = Math.floor((t - h * 3600) / 60), s = t - h * 3600 - m * 60;
    if (h) return h + ':' + (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s.toFixed(1);
    return m + ':' + (s < 10 ? '0' : '') + s.toFixed(2);
  }
  // ---- blur look (preview matches tools/auto_blur.py for hand-drawn shapes: no pad, sizes in 1080p pixels) ----
  var LOOK_KEYS = ['effect', 'cell', 'sigma', 'darken', 'pad', 'feather'];
  var LOOK_DEF = {effect:'mb', cell:28, sigma:15, darken:0, pad:0.5, feather:20};
  function effStyle(def, m) {
    var o = {}, own = (m && m.style) || {};
    LOOK_KEYS.forEach(function (k) { o[k] = own[k] != null ? own[k] : def && def[k] != null ? def[k] : LOOK_DEF[k]; });
    return o;
  }
  // the keys of look that differ from def (null if none) - stored as m.style
  function ownLook(def, look) {
    var o = {}, n = 0, d = effStyle(def, null);
    LOOK_KEYS.forEach(function (k) { if (look[k] != null && look[k] !== d[k]) { o[k] = look[k]; n++; } });
    return n ? o : null;
  }
  function r6(v) { return Math.round(v * 1e6) / 1e6; }
  // canvas-pixel box covered by shape q (centre x,y, size w,h as fractions, angle a), clamped to the picture
  function fxRegion(q, cw, ch, shape) {
    var X = q.x * cw, Y = q.y * ch, W = q.w * cw, H = q.h * ch, a = q.a || 0, c = Math.cos(a), s = Math.sin(a), hx, hy;
    if (shape === 'rect') { hx = Math.abs(W / 2 * c) + Math.abs(H / 2 * s); hy = Math.abs(W / 2 * s) + Math.abs(H / 2 * c); }
    else { hx = Math.hypot(W / 2 * c, H / 2 * s); hy = Math.hypot(W / 2 * s, H / 2 * c); }
    hx = r6(hx); hy = r6(hy);
    var x = Math.max(0, Math.floor(r6(X - hx))), y = Math.max(0, Math.floor(r6(Y - hy)));
    var x1 = Math.min(cw, Math.ceil(r6(X + hx))), y1 = Math.min(ch, Math.ceil(r6(Y + hy)));
    return {x: x, y: y, w: x1 - x, h: y1 - y, X: X, Y: Y, W: W, H: H, a: a};
  }
  function blurSegment(m, lead) {
    lead = lead == null ? 1 : lead;
    if (!m || !isFinite(m.start) || !isFinite(m.end)) return null;   // still being recorded
    return [Math.max(0, m.start - lead), m.end + lead];
  }
  // Box from detector: /api/hit answer -> shape {x,y,w,h,a} (fractions, centre), or null if no box within 1 s
  function hitShape(h, t) {
    if (!h || !h.d || !h.d.length || !(Math.abs(h.t - t) < 1)) return null;
    var b = h.d[0].b, r4 = function (v) { return Math.round(v * 1e4) / 1e4; };
    return {x: r4((b[0] + b[2] / 2) / 1920), y: r4((b[1] + b[3] / 2) / 1080), w: r4(Math.max(0.01, b[2] / 1920)), h: r4(Math.max(0.01, b[3] / 1080)), a: 0};
  }
  // Detector blurs load by themselves the first time a clip is opened; after that they live in the
  // marks file (done flag), so a blur Ed deleted does not come back.
  // legacy: a clip marked in the old tool (no flag): Ed may have deleted its detector blurs there, so leave it.
  function autoFirstOpen(ms, det, done, legacy) {
    ms = ms || [];
    if (done || ms.some(function (m) { return m.auto; })) return {marks: ms, added: 0, done: true};
    if (legacy) return {marks: ms, added: 0, done: true, skipped: true};
    if (!det || !det.length) return {marks: ms, added: 0, done: false};
    var out = ms.concat(det).sort(function (a, b) { return a.start - b.start; });
    return {marks: out, added: det.length, done: true};
  }
  // the note box opens by itself only after S and N; other marks get a note from the list
  function autoNote(mode) { return mode === 'S' || mode === 'N'; }
  // Undo/Redo rebuild marks from JSON: re-find the same blur by start, end and first keyframe
  function sameBlur(a, b) {
    if (!a || !b || a.mode !== 'B' || b.mode !== 'B' || a.start !== b.start || a.end !== b.end) return false;
    var p = (a.pts || [])[0], q = (b.pts || [])[0];
    if (!p || !q) return !p && !q;
    return p.t === q.t && p.x === q.x && p.y === q.y && (p.id || 0) === (q.id || 0);
  }
  // Blur look > This blur: what the edited blur's own look should be. Diffed against the SAVED default,
  // because the render only knows the saved one; unsaved Default-tab values the preview shows get stored too.
  function editOwnLook(saved, live, m, k, val) {
    var look = effStyle(live, m);
    look[k] = val;
    return ownLook(saved, look);
  }
  // ---- Pan (P marks) ----
  // A pan dot marks an edge; its arrow (dir u/d/l/r) points to the side that stays on screen.
  // aspect = frame width / height, so a tap's distance is judged in real picture units.
  function panDir(dot, tap, aspect) {
    var dx = (tap.x - dot.x) * (aspect || 16 / 9), dy = tap.y - dot.y;
    return Math.abs(dx) >= Math.abs(dy) ? (dx < 0 ? 'l' : 'r') : (dy < 0 ? 'u' : 'd');
  }
  // The edge at time t: dot position glides between dots; the direction is the latest one set at or before t
  // (or the first one set, before it). null until a direction is set.
  function glide(K, t) {   // K sorted by t, each {t, x, y}: position at t, held before the first and after the last
    if (t <= K[0].t) return K[0];
    for (var i = 0; i < K.length - 1; i++) if (t >= K[i].t && t < K[i + 1].t) {
      var w = (t - K[i].t) / (K[i + 1].t - K[i].t);
      return {x: K[i].x * (1 - w) + K[i + 1].x * w, y: K[i].y * (1 - w) + K[i + 1].y * w};
    }
    return K[K.length - 1];
  }
  var r6 = function (v) { return Math.round(v * 1e6) / 1e6; };
  // The edge at time t: dot position glides between dots; the direction is the latest one set at or before t
  // (or the first one set, before it); the centre (fx, fy) glides between dots that have one, else it is the edge dot.
  // null until a direction is set.
  function panEdge(m, t) {
    var K = ((m && m.pts) || []).filter(function (p) { return !p.w; }).sort(function (a, b) { return a.t - b.t; });
    if (!K.length) return null;
    var dir = null, firstDir = null;
    K.forEach(function (p) { if (p.dir) { if (!firstDir) firstDir = p.dir; if (p.t <= t) dir = p.dir; } });
    dir = dir || firstDir;
    if (!dir) return null;
    var q = glide(K, t);
    var F = K.filter(function (p) { return p.fx != null; }).map(function (p) { return {t: p.t, x: p.fx, y: p.fy}; });
    var f = F.length ? glide(F, t) : q;
    return {x: r6(q.x), y: r6(q.y), dir: dir, fx: r6(f.x), fy: r6(f.y)};
  }
  // The picture inside black bars: rows/cols = brightest value seen in each row/column over many frames.
  function pictureArea(rows, cols, thr) {
    thr = thr == null ? 30 : thr;
    var span = function (A) {
      var a = -1, b = -1;
      for (var i = 0; i < A.length; i++) if (A[i] > thr) { if (a < 0) a = i; b = i; }
      return a < 0 ? [0, 1] : [a / A.length, (b + 1) / A.length];
    };
    var r = span(rows), c = span(cols), q = function (v) { return Math.round(v * 1e4) / 1e4; };
    return {x: q(c[0]), y: q(r[0]), w: q(c[1] - c[0]), h: q(r[1] - r[0])};
  }
  // Pans keep the picture's black bars: everything happens inside area (the picture part of the frame, fractions).
  function inArea(e, area) { return {x: (e.x - area.x) / area.w, y: (e.y - area.y) / area.h, dir: e.dir}; }
  function room(a) { return a.dir === 'u' ? a.y : a.dir === 'd' ? 1 - a.y : a.dir === 'l' ? a.x : 1 - a.x; }
  // One window size for the whole pan (fraction of the picture, same shape as it), so the zoom never changes:
  // small enough for the tightest edge, zoom at most maxZoom (4x). null until an arrow is set.
  function panSize(m, area, maxZoom) {
    area = area || {x: 0, y: 0, w: 1, h: 1};
    var K = ((m && m.pts) || []).filter(function (p) { return !p.w; }), best = null;
    K.forEach(function (p) {
      var e = panEdge(m, p.t);
      if (!e) return;
      var r = room(inArea(e, area));
      if (best == null || r < best) best = r;
    });
    if (best == null) return null;
    return Math.min(1, Math.max(1 / (maxZoom || 4), Math.round(best * 1e6) / 1e6));
  }
  // The window at one moment: size s, centred on the centre dot as far as it can be without crossing the edge
  // (it stays on the arrow's side) or leaving the picture. Returned in frame fractions; it is scaled back up
  // into the picture area.
  function panCrop(e, s, area) {
    if (!e || !s) return null;
    area = area || {x: 0, y: 0, w: 1, h: 1};
    var a = inArea(e, area), f = inArea({x: e.fx != null ? e.fx : e.x, y: e.fy != null ? e.fy : e.y}, area);
    var x = f.x - s / 2, y = f.y - s / 2;
    if (a.dir === 'u') y = Math.min(y, a.y - s); else if (a.dir === 'd') y = Math.max(y, a.y);
    else if (a.dir === 'l') x = Math.min(x, a.x - s); else x = Math.max(x, a.x);
    var cl = function (v) { return Math.min(1 - s, Math.max(0, v)); };
    x = cl(x); y = cl(y);
    return {x: area.x + x * area.w, y: area.y + y * area.h, w: s * area.w, h: s * area.h};
  }
  var TAG = {C:'CUT', P:'PAN', D:'DELETE BLUR', S:'SOUND', N:'NOTE', M:'MUTE', B:'BLUR'};
  // A mark's mode comes from a file anyone on the LAN can save: only known modes reach a class name.
  function modeTag(mode) {
    return Object.prototype.hasOwnProperty.call(TAG, mode) ? {cls: mode, label: TAG[mode]} : {cls: 'B', label: 'BLUR'};
  }
  var MODES = [['normal', 'Normal'], ['quick', 'Quick check'], ['lucky', "I'm feeling lucky"]];
  function modeLabel(mode) {
    for (var i = 0; i < MODES.length; i++) if (MODES[i][0] === mode) return MODES[i][1];
    return MODES[0][1];
  }
  function modeRow(mode) { return ['Mode', modeLabel(mode)]; }
  // Body for POST /api/job. A missing or unknown mode is Normal.
  function jobBody(movie, prof, mode) {
    return {movie: movie, filters: prof, mode: MODES.some(function (m) { return m[0] === mode; }) ? mode : 'normal'};
  }
  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) { return {'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]; });
  }
  // The server's own name, where the galleries are (port 8798): server.py puts it in the page's gallery-host tag,
  // because the page may be open on the mark tool's own Tailscale name. Without the tag: the page's hostname.
  function galleryHost() {
    var m = typeof document !== 'undefined' && document.querySelector && document.querySelector('meta[name="gallery-host"]');
    return (m && m.content) || (typeof location !== 'undefined' && location.hostname) || '';
  }
  // Escape first; then link only https URLs on the gallery host (the characters after it are plain path ones).
  function linkify(text, host) {
    if (text == null) return '';
    var out = esc(text);
    host = String(host || galleryHost());
    if (!host) return out;
    var url = new RegExp('(^|[^A-Za-z0-9])https:\\/\\/' + host.replace(/[^A-Za-z0-9]/g, '\\$&') +
      ':8798\\/(?:[A-Za-z0-9._~%\\/-]*[A-Za-z0-9_~%\\/-])?', 'g');
    return out.replace(url, function (all, pre) { var u = all.slice(pre.length); return pre + '<a href="' + u + '" target="_blank" rel="noopener">' + u + '</a>'; });
  }
  return {linkify:linkify, canGallery:canGallery, pictureArea:pictureArea, panDir:panDir, panEdge:panEdge, panSize:panSize, panCrop:panCrop, sameBlur:sameBlur, editOwnLook:editOwnLook, modeTag:modeTag, esc:esc, COL:COL, S_CHIPS:S_CHIPS, autoNote:autoNote, autoFirstOpen:autoFirstOpen, hitShape:hitShape, LOOK_DEF:LOOK_DEF, effStyle:effStyle, ownLook:ownLook, fxRegion:fxRegion, blurSegment:blurSegment, clockOffset:clockOffset, bigTime:bigTime, nextMark:nextMark, SPANS:SPANS, spanLabel:spanLabel, centerWindow:centerWindow, rulerTicks:rulerTicks, viewWindow:viewWindow, history:history, edgeStep:edgeStep, edgeClamp:edgeClamp, edgeSeek:edgeSeek, pullDir:pullDir, addPin:addPin, removePin:removePin, pinsAt:pinsAt, pinHit:pinHit, movePin:movePin, blocks:blocks, cutAt:cutAt, isMuted:isMuted, wordsToggle:wordsToggle, statusLabel:statusLabel, openCount:openCount, adoptIds:adoptIds, jobBusy:jobBusy, pollAction:pollAction, sameMark:sameMark, reapply:reapply, canRetry:canRetry, canApprove:canApprove, clock:clock, approvalHead:approvalHead, approvalRows:approvalRows, jobBody:jobBody, MODES:MODES, modeLabel:modeLabel, modeRow:modeRow};
})();
if (typeof window !== 'undefined') window.RV = RV;
if (typeof module !== 'undefined') module.exports = RV;
