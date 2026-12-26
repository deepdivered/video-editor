/* Box geometry for the editor page (pure, no DOM). Browser: window.BX. Node: module.exports.
   A box is {x, y, w, h}, fractions 0..1 of the PICTURE (not of the video element, which may have black bars). */
(function (root) {
  "use strict";
  var MIN = 0.05;
  var PLACES = {left: {x: 0.03, y: 0.1, w: 0.44, h: 0.8}, right: {x: 0.53, y: 0.1, w: 0.44, h: 0.8},
    top: {x: 0.05, y: 0.04, w: 0.9, h: 0.2}, "lower third": {x: 0.05, y: 0.72, w: 0.6, h: 0.2}};
  var TEXT_FULL = {x: 0.05, y: 0.05, w: 0.9, h: 0.9};
  var SHOWN = {text: 1, picture: 1, broll: 1};

  function copy(b) { return b ? {x: b.x, y: b.y, w: b.w, h: b.h} : null; }
  function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
  function r6(v) { return Math.round(v * 1e6) / 1e6; }
  function norm(b) { return {x: r6(b.x), y: r6(b.y), w: r6(b.w), h: r6(b.h)}; }

  // name: left, right, full, lower, top. Full screen is no box for pictures and clips.
  function quick(kind, name) {
    if (name === "full") return kind === "text" ? copy(TEXT_FULL) : null;
    return copy(PLACES[name === "lower" ? "lower third" : name]) || null;
  }

  // Where the picture sits inside the video element (contain, centred), in element pixels.
  function contentRect(elW, elH, vidW, vidH) {
    if (!(vidW > 0) || !(vidH > 0)) return {x: 0, y: 0, w: elW, h: elH};
    var s = Math.min(elW / vidW, elH / vidH), w = vidW * s, h = vidH * s;
    return {x: (elW - w) / 2, y: (elH - h) / 2, w: w, h: h};
  }

  function toFrac(px, py, rect) {
    return {x: clamp((px - rect.x) / rect.w, 0, 1), y: clamp((py - rect.y) / rect.h, 0, 1)};
  }

  // Which part of the box a point (fractions) touches: the nearest corner within slopPx, else the inside, else null.
  function hit(box, fx, fy, rect, slopPx) {
    var cs = {nw: [box.x, box.y], ne: [box.x + box.w, box.y], sw: [box.x, box.y + box.h], se: [box.x + box.w, box.y + box.h]};
    var best = null, bestD = Infinity;
    for (var k in cs) {
      var d = Math.hypot((fx - cs[k][0]) * rect.w, (fy - cs[k][1]) * rect.h);
      if (d <= slopPx && d < bestD) { best = k; bestD = d; }
    }
    if (best) return best;
    return fx >= box.x && fx <= box.x + box.w && fy >= box.y && fy <= box.y + box.h ? "move" : null;
  }

  // Move the box, or resize it from one corner; minimum size 0.05, always inside 0..1.
  function drag(box, handle, dfx, dfy) {
    var x1 = box.x, y1 = box.y, x2 = box.x + box.w, y2 = box.y + box.h;
    if (handle === "move") {
      var nx = clamp(box.x + dfx, 0, 1 - box.w), ny = clamp(box.y + dfy, 0, 1 - box.h);
      return {x: nx, y: ny, w: box.w, h: box.h};
    }
    if (handle === "nw" || handle === "sw") x1 = clamp(x1 + dfx, 0, x2 - MIN); else x2 = clamp(x2 + dfx, x1 + MIN, 1);
    if (handle === "nw" || handle === "ne") y1 = clamp(y1 + dfy, 0, y2 - MIN); else y2 = clamp(y2 + dfy, y1 + MIN, 1);
    return {x: x1, y: y1, w: x2 - x1, h: y2 - y1};
  }

  function targets(others, axis) {
    var t = [0, 0.5, 1], p = axis === "x" ? "x" : "y", s = axis === "x" ? "w" : "h";
    (others || []).forEach(function (o) { if (o) t.push(o[p], o[p] + o[s]); });
    return t;
  }

  // The shift that brings one of the values onto the nearest target within tol (0 when none is close).
  function pull(values, ts, tol) {
    var best = 0, bestD = Infinity;
    values.forEach(function (v) {
      ts.forEach(function (t) {
        var d = Math.abs(t - v);
        if (d <= tol && d < bestD) { best = t - v; bestD = d; }
      });
    });
    return best;
  }

  // Snap while dragging: a move shifts the whole box (size kept) by its left / centre / right and top / middle / bottom;
  // a corner snaps only the two edges it moves.
  function snap(box, handle, others, tol) {
    tol = tol == null ? 0.02 : tol;
    var tx = targets(others, "x"), ty = targets(others, "y");
    var x1 = box.x, y1 = box.y, x2 = box.x + box.w, y2 = box.y + box.h;
    if (handle === "move") {
      var dx = pull([x1, (x1 + x2) / 2, x2], tx, tol), dy = pull([y1, (y1 + y2) / 2, y2], ty, tol);
      return norm({x: clamp(x1 + dx, 0, 1 - box.w), y: clamp(y1 + dy, 0, 1 - box.h), w: box.w, h: box.h});
    }
    if (handle === "nw" || handle === "sw") x1 = clamp(x1 + pull([x1], tx, tol), 0, x2 - MIN);
    else x2 = clamp(x2 + pull([x2], tx, tol), x1 + MIN, 1);
    if (handle === "nw" || handle === "ne") y1 = clamp(y1 + pull([y1], ty, tol), 0, y2 - MIN);
    else y2 = clamp(y2 + pull([y2], ty, tol), y1 + MIN, 1);
    return norm({x: x1, y: y1, w: x2 - x1, h: y2 - y1});
  }

  // The renderer's size rule (yt_render._drawtext) on the trimmed text (the plan strips it), at output size W x H; at least 10, never NaN.
  function textSize(text, box, W, H) {
    var rows = String(text).trim().split("\n"), longest = 0;
    rows.forEach(function (r) { longest = Math.max(longest, Array.from(r).length); });
    var fs = Math.floor(Math.min(box.h * H / (rows.length * 1.3), box.w * W / (0.6 * longest)));
    return isFinite(fs) ? Math.max(10, fs) : 10;
  }

  // Items shown at time t, in render order: pictures and clips set "behind" (green screen on only, as plan.py) first, then the others
  // by start (then list order), then texts in list order.
  function activeAt(items, t, green) {
    var pics = [], texts = [];
    (items || []).forEach(function (it, n) {
      if (!SHOWN[it.kind] || (it.status !== "ok" && it.status !== "ask") || !(it.t0 <= t && t < it.t1)) return;
      if (it.kind === "text") texts.push(it); else pics.push({it: it, n: n, back: green && it.layer === "behind" ? 0 : 1});
    });
    pics.sort(function (a, b) { return a.back - b.back || a.it.t0 - b.it.t0 || a.n - b.n; });
    return pics.map(function (p) { return p.it; }).concat(texts);
  }

  // Pictures that come on within the lead (not shown yet): their files are fetched ahead so they appear on time.
  function duePictures(items, t, o) {
    o = o || {};
    var lead = o.lead == null ? LEAD : o.lead, tOut = outTime(o.kept, t), out = [];
    (items || []).forEach(function (it) {
      if (it.kind !== "picture" || it.status !== "ok" || it.missing || !it.file || it.t0 == null) return;
      var sp = outSpan(o.kept, it);
      if (sp.len > MIN_SPAN && tOut >= sp.o0 - lead && tOut < sp.o1) out.push(it.id);
    });
    return out;
  }

  // The same items already stand in the edit (a reply was lost after the save went through): the add ops, matched by kind, words and file or text.
  function alreadyIn(items, ops) {
    return !!ops && ops.length > 0 && ops.every(function (op) {
      return op.op === "add" && (items || []).some(function (it) {
        var p = op.params || {};
        return it.kind === op.kind && it.start_word === op.start_word && it.end_word === op.end_word &&
          (op.kind === "text" ? it.text === p.text : it.file === p.file);
      });
    });
  }

  // The next volume (dB) for a tap of - or +, inside the range of the kind; null when it does not change.
  function stepVol(range, vol, dir) {
    var v = Math.max(range[0], Math.min(range[1], Math.round(vol + dir * 2)));
    return v === vol ? null : v;
  }

  // The box an item is drawn in: its own, else the lower third for text and the whole picture for pictures and clips.
  function itemBox(it) {
    return copy(it.box) || (it.kind === "text" ? copy(PLACES["lower third"]) : {x: 0, y: 0, w: 1, h: 1});
  }

  // A box (fractions) in element pixels inside the picture rect.
  function boxPx(box, rect) {
    return {x: rect.x + box.x * rect.w, y: rect.y + box.y * rect.h, w: box.w * rect.w, h: box.h * rect.h};
  }

  // The time to seek to so a selected item shows on the picture: null when t is already inside it (or it never shows).
  function seekFor(it, t) {
    if (!SHOWN[it.kind] || (it.status !== "ok" && it.status !== "ask") || it.t0 == null) return null;
    if (it.t0 <= t && (it.t1 == null || t < it.t1)) return null;
    return insideTime(it);
  }

  // True once a finger has travelled about 8 px: smaller moves are taps.
  function dragStarted(dxPx, dyPx) { return Math.hypot(dxPx, dyPx) >= 8; }

  function sameBox(a, b, eps) {
    eps = eps == null ? 0.0006 : eps;
    return !!a && !!b && Math.abs(a.x - b.x) < eps && Math.abs(a.y - b.y) < eps && Math.abs(a.w - b.w) < eps && Math.abs(a.h - b.h) < eps;
  }

  // How far the 44 px touch areas of the corner handles move outward, per axis, so a small box (under about 90 px on that
  // axis) can still be dragged by its middle. Only the touch area moves: the visible dot stays on the corner.
  function handleOffset(wPx, hPx) { return {x: wPx < 90 ? 22 : 0, y: hPx < 90 ? 22 : 0}; }

  // Does a drag in progress go on? Not when editing stopped, or the box it holds is not the selected one any more
  // (or is gone).
  function keepDrag(dragId, selId, selExists, busy, on, hasEl) { return !!dragId && dragId === selId && selExists && !busy && on && hasEl; }

  // A note tap at (px, py) in the video element (elW x elH, picture vidW x vidH) as fractions of the picture; null on a black bar,
  // or on the bottom 48 px while the native controls are showing.
  function noteTap(px, py, elW, elH, vidW, vidH, controls) {
    if (controls && py > elH - 48) return null;
    var r = contentRect(elW, elH, vidW, vidH);
    if (px < r.x || px > r.x + r.w || py < r.y || py > r.y + r.h) return null;
    return toFrac(px, py, r);
  }

  // A time just inside the item (so its box shows), null for kinds that are not drawn.
  function insideTime(it) {
    if (!SHOWN[it.kind] || it.t0 == null) return null;
    return it.t0 + Math.min(0.05, it.t1 == null ? 0.05 : (it.t1 - it.t0) / 2);
  }
  function inKept(kept, t) {
    if (!kept || !kept.length) return true;
    for (var i = 0; i < kept.length; i++) if (t >= kept[i][0] - 0.02 && t <= kept[i][1]) return true;
    return false;
  }

  // Tapping a block while a new text is open: no draft = fine, an empty draft is dropped, typed text is kept (refuse).
  function draftOnSelect(draft, typed) {
    if (!draft) return "ok";
    return String(typed || "").trim() === "" ? "drop" : "refuse";
  }

  // The text field is replaced by the saved value only while it still holds what was last put in it (typing stays).
  function refillField(fieldValue, lastFilled, newValue) { return fieldValue === lastFilled && newValue !== fieldValue; }

  // "Good as it is": a text with unsaved typing saves that typing (which also answers the question), else a plain ok.
  function answerOp(it, typed) {
    if (it.kind === "text" && typeof typed === "string" && typed !== it.text) return {op: "set_params", id: it.id, params: {text: typed}};
    return {op: "ok", id: it.id};
  }

  /* ---- live clips and sound: what the page plays must match what the renderer makes (youtube/plan.py, yt_render.py) ---- */
  var LEAD = 1.5, MAX_CLIPS = 2, MAX_AUDIO = 3, SOUND_MAX = 60, DUCK_DB = -14, DUCK_RAMP = 0.2, SPEECH_GAP = 0.5, MIN_SPAN = 0.02;
  var DRIFT_PLAYING = 0.3, DRIFT_PAUSED = 0.05;

  // Source time -> output time (plan.to_out): a time inside a cut lands on the join after it.
  function outTime(kept, t) {
    if (!kept || !kept.length) return t;
    var off = 0;
    for (var i = 0; i < kept.length; i++) {
      var a = kept[i][0], b = kept[i][1];
      if (t < a) return off;
      if (t <= b) return off + t - a;
      off += b - a;
    }
    return off;
  }

  // Output-time stretches of speech (plan.speech_spans): kept parts of words, merged across gaps <= 0.5 s. words = [[w, t0, t1]].
  function speechOut(words, kept) {
    var out = [];
    var spans = kept && kept.length ? kept : [[0, Infinity]];
    (words || []).forEach(function (w) {
      for (var i = 0; i < spans.length; i++) {
        var x = Math.max(w[1], spans[i][0]), y = Math.min(w[2], spans[i][1]);
        if (y > x) {
          var o0 = outTime(kept, x), o1 = outTime(kept, y);
          if (out.length && o0 - out[out.length - 1][1] <= SPEECH_GAP) out[out.length - 1][1] = Math.max(out[out.length - 1][1], o1);
          else out.push([o0, o1]);
        }
      }
    });
    return out;
  }

  function clip01(v) { return Math.max(0, Math.min(1, v)); }
  // The render's duck (yt_render.duck_expr): 1 in the gaps, 10^(-14/20) while speech is on, 0.2 s ramps just outside it.
  function duckGain(speech, tOut) {
    if (!speech || !speech.length) return 1;
    var depth = 1 - Math.pow(10, DUCK_DB / 20), sum = 0;
    speech.forEach(function (s) { sum += clip01((tOut - (s[0] - DUCK_RAMP)) / DUCK_RAMP) * clip01((s[1] + DUCK_RAMP - tOut) / DUCK_RAMP); });
    return 1 - depth * Math.min(1, sum);
  }
  // Music fades in and out over min(1.5, length / 3) seconds (the render's afade).
  function fadeGain(off, len) {
    if (!(len > 0)) return 1;
    var fi = Math.min(1.5, len / 3);
    return clip01(off / fi) * clip01((len - off) / fi);
  }
  function dbGain(db) { return Math.pow(10, db / 20); }

  // The volume (0..1, what an element can do) for a music or sound item: its own dB, music faded and ducked under speech.
  // off = seconds into the item (output time), len = the item's length (output time), tOut = now (output time).
  function audioVolume(kind, vol, off, len, tOut, speech) {
    var g = dbGain(vol);
    if (kind === "music") g *= fadeGain(off, len) * duckGain(speech, tOut);
    return clip01(g);
  }

  // An item's seconds into it and its length, both in OUTPUT time (so a cut inside it is skipped, as in the render).
  function outSpan(kept, it) {
    var o0 = outTime(kept, it.t0 == null ? 0 : it.t0), o1 = it.t1 == null ? outTime(kept, 1e12) : outTime(kept, it.t1);
    return {o0: o0, o1: o1, len: o1 - o0};
  }
  function clipOffset(kept, it, t) { return outTime(kept, t) - outSpan(kept, it).o0; }

  // A clip or music is played again from its start when it runs out (the render loops it); dur unknown = no wrap.
  function loopTime(off, dur) {
    if (!(off > 0)) return 0;
    return dur > 0 && isFinite(dur) ? off % dur : off;
  }

  // The time to set on an element that has drifted (null = leave it): more than 0.3 s off while playing, 0.05 s while paused.
  // dur given: the wrap of a looping element counts as close.
  function fixTime(cur, want, playing, dur) {
    var d = Math.abs(cur - want);
    if (dur > 0 && isFinite(dur)) d = Math.min(d, dur - d);
    return d > (playing ? DRIFT_PLAYING : DRIFT_PAUSED) ? want : null;
  }

  // Should clips and sound run right now? The main video is the clock: paused, stalled, seeking or a hidden page stop them.
  function shouldPlay(vs) { return !!vs && !vs.paused && !vs.waiting && !vs.seeking && !vs.hidden; }

  // Which clips and which sounds should have an element at time t (source seconds): near their time, started ones first,
  // at most two clips and three audio (running ones first, then ones only near, then sounds past their planned end). ok items only, not missing, not wholly cut away; a sound runs on past its end
  // until it has ended (ended = {id: true}) or, if its length is unknown, SOUND_MAX seconds.
  function dueMedia(items, t, o) {
    o = o || {};
    var kept = o.kept, lens = o.lens || {}, ended = o.ended || {}, lead = o.lead == null ? LEAD : o.lead;
    var tOut = outTime(kept, t), clips = [], audio = [];
    (items || []).forEach(function (it, n) {
      if (it.status !== "ok" || it.missing || !it.file || it.t0 == null) return;
      if (it.kind !== "broll" && it.kind !== "music" && it.kind !== "sound") return;
      var sp = outSpan(kept, it);
      if (sp.len <= MIN_SPAN) return;
      var end = sp.o1;
      if (it.kind === "sound") end = sp.o0 + (lens[it.id] > 0 ? lens[it.id] : SOUND_MAX);
      if (ended[it.id] || tOut < sp.o0 - lead || tOut >= end) return;
      var rank = tOut < sp.o0 ? 1 : tOut < sp.o1 ? 0 : 2;       // running, only near, a sound that has run past its planned end
      var rec = {id: it.id, n: n, o0: sp.o0, rank: rank};
      (it.kind === "broll" ? clips : audio).push(rec);
    });
    var pick = function (a, max) {
      a.sort(function (x, y) { return (x.rank - y.rank) || (x.o0 - y.o0) || (x.n - y.n); });
      return a.slice(0, max).map(function (r) { return r.id; });
    };
    return {clips: pick(clips, o.maxClips || MAX_CLIPS), audio: pick(audio, o.maxAudio || MAX_AUDIO)};
  }

  // The short licence line of free media (free.py only keeps licences that need no credit): "Pixabay, no credit needed", "Openverse/x, CC0, no credit needed".
  function licenseLine(l) {
    if (!l || !(l.source || l.license)) return "";
    var out = [l.source || ""];
    if (l.license === "CC0" || l.license === "PDM") out.push(l.license);
    out = out.filter(Boolean).join(", ") + ", no credit needed";
    return l.author ? out + " \u00b7 by " + l.author : out;
  }

  // n files share the words a..b in order, as even as possible (editmodel.split_span); null when there are fewer words than files.
  function splitSpan(a, b, n) {
    var words = b - a + 1;
    if (!(n >= 1) || words < n) return null;
    var base = Math.floor(words / n), extra = words % n, out = [], at = a;
    for (var i = 0; i < n; i++) {
      var size = base + (i < extra ? 1 : 0);
      out.push([at, at + size - 1]);
      at += size;
    }
    return out;
  }

  // The ops for one Insert: d = {kind: picture|broll|music|sound, a, b, t0, t1, exact, layer, box, sound}, files = container paths in
  // the order tapped, words = [[w, t0, t1]], dur = video length. Several pictures / clips share the words; music takes them all;
  // an effect sits at the first word. null when there are too few words for the files.
  function insertOps(d, files, words, dur) {
    var parts, ops = [];
    if (d.kind === "picture" || d.kind === "broll") {
      parts = splitSpan(d.a, d.b, files.length);
      if (!parts) return null;
    } else parts = [[d.a, d.kind === "sound" ? d.a : d.b]];
    var last = parts.length - 1;
    parts.forEach(function (p, i) {
      var params = {file: files[i]}, op = {op: "add", kind: d.kind, start_word: p[0], end_word: p[1], params: params};
      if (d.kind === "picture" || d.kind === "broll") {
        if (d.box) params.box = copy(d.box);
        if (d.layer === "behind") params.layer = "behind";
        if (d.kind === "broll" && d.sound) params.sound = true;
      }
      if (d.exact) {
        var t0 = i === 0 ? d.t0 : words[p[0]][1], t1 = i === last && d.kind !== "sound" ? d.t1 : words[p[1]][2];
        if (d.kind === "sound") t1 = Math.min(dur, Math.max(t0 + 0.1, words[p[1]][2]));
        if (t1 > t0) { op.t0 = t0; op.t1 = t1; }
      }
      ops.push(op);
    });
    return ops;
  }

  var BX = {dragStarted: dragStarted, sameBox: sameBox, handleOffset: handleOffset, keepDrag: keepDrag, noteTap: noteTap, insideTime: insideTime, inKept: inKept,
    draftOnSelect: draftOnSelect, refillField: refillField, answerOp: answerOp, itemBox: itemBox, boxPx: boxPx, seekFor: seekFor, PLACES: PLACES, MIN: MIN, quick: quick, contentRect: contentRect, toFrac: toFrac, hit: hit, drag: drag,
    snap: snap, textSize: textSize, activeAt: activeAt, duePictures: duePictures, alreadyIn: alreadyIn, stepVol: stepVol,
    outTime: outTime, speechOut: speechOut, duckGain: duckGain, fadeGain: fadeGain, audioVolume: audioVolume, outSpan: outSpan, clipOffset: clipOffset,
    loopTime: loopTime, fixTime: fixTime, shouldPlay: shouldPlay, dueMedia: dueMedia, splitSpan: splitSpan, insertOps: insertOps, licenseLine: licenseLine,
    LEAD: LEAD, MAX_CLIPS: MAX_CLIPS, MAX_AUDIO: MAX_AUDIO, DUCK_DB: DUCK_DB};
  if (typeof module !== "undefined" && module.exports) module.exports = BX;
  else root.BX = BX;
})(typeof window !== "undefined" ? window : this);
