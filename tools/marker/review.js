// Pure review logic (no DOM). Browser: window.RV. Node: module.exports.
var RV = (function () {
  var COL = {C:'#ff6b6b',P:'#6bb6ff',B:'#ffd23f',D:'#c58bff',S:'#4dd0e1',N:'#ffffff',M:'#ff9f43',music:'#3ecf6e',piece:'#666'};
  var S_CHIPS = ['music too loud','music too quiet','change track','mute this','dialog hard to hear','swear missed'];

  function blocks(marks, dur) {
    return (marks || []).map(function (m) {
      var len = m.end - m.start;
      return {
        mode: m.mode, start: m.start, end: m.end,
        left: dur > 0 ? m.start / dur * 100 : 0,
        width: len > 0 && dur > 0 ? len / dur * 100 : 0.4,
        color: COL[m.mode] || COL.piece,
        dim: m.status === 'done' || m.status === 'ok'
      };
    });
  }

  function cutAt(marks, t) {
    return (marks || []).some(function (m) { return m.mode === 'C' && m.start <= t && t <= m.end; });
  }

  // The M marks are the truth: a word is muted when an M mark matches its t/end within 0.05 s (word.muted is ignored).
  function mutes(m, word) {
    return m.mode === 'M' && Math.abs(m.start - word.t) <= 0.05 && Math.abs(m.end - word.end) <= 0.05;
  }
  function isMuted(marks, word) {
    return (marks || []).some(function (m) { return mutes(m, word); });
  }

  function wordsToggle(marks, word) {
    var out = (marks || []).slice();
    if (isMuted(out, word)) {
      return out.filter(function (m) { return !mutes(m, word); });
    }
    out.push({mode:'M', start:word.t, end:word.end, note:word.word, by:'ed', status:'open'});
    return out;
  }

  function statusLabel(m) {
    if (m.status === 'open') return 'open';
    if (m.status === 'done') return 'done ✓ ' + (m.reply || '');
    if (m.status === 'ok') return 'OK';
    return '';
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
  // the note box opens by itself only after S and N; other marks get a note from the list
  function autoNote(mode) { return mode === 'S' || mode === 'N'; }
  return {COL:COL, S_CHIPS:S_CHIPS, autoNote:autoNote, history:history, addPin:addPin, removePin:removePin, pinsAt:pinsAt, pinHit:pinHit, movePin:movePin, blocks:blocks, cutAt:cutAt, isMuted:isMuted, wordsToggle:wordsToggle, statusLabel:statusLabel, openCount:openCount};
})();
if (typeof window !== 'undefined') window.RV = RV;
if (typeof module !== 'undefined') module.exports = RV;
