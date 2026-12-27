/* Timeline layout (pure, no DOM). Browser: window.TL. Node: module.exports. */
(function (root) {
  "use strict";
  var ROWS = ["words", "clips", "audio", "effects", "overlays", "music", "notes"];
  var ROW_OF = {cut: "clips", intro: "clips", outro: "clips", mute: "audio", sound: "audio",
    picture: "overlays", text: "overlays", broll: "overlays", music: "music"};
  var EPS = 1e-9;

  function rowOf(it) { return it.row || ROW_OF[it.kind] || "effects"; }

  // showCuts true: identity over [0,duration]. false: output time through kept spans.
  function viewMap(kept, duration, showCuts) {
    if (showCuts) {
      return {showCuts: true, length: duration,
        toView: function (t) { return t; }, toSource: function (v) { return v; },
        inKept: function () { return true; }};
    }
    var spans = [], acc = 0, i;
    for (i = 0; i < (kept || []).length; i++) {
      var a = kept[i][0], b = kept[i][1];
      if (b > a) { spans.push({a: a, b: b, o: acc}); acc += b - a; }
    }
    var length = acc;
    function toView(t) {
      for (var k = 0; k < spans.length; k++) {
        var s = spans[k];
        if (t < s.a) return s.o;
        if (t <= s.b) return s.o + (t - s.a);
      }
      return length;
    }
    function toSource(v) {
      if (!spans.length) return 0;
      if (v <= 0) return spans[0].a;
      for (var k = 0; k < spans.length; k++) {
        var s = spans[k];
        if (v < s.o + (s.b - s.a)) return s.a + (v - s.o);
      }
      return spans[spans.length - 1].b;
    }
    function inKept(t) {
      for (var k = 0; k < spans.length; k++) if (t >= spans[k].a && t <= spans[k].b) return true;
      return false;
    }
    return {showCuts: false, length: length, toView: toView, toSource: toSource, inKept: inKept};
  }

  // first index with words[i][1] >= t
  function lowerBound(words, t) {
    var lo = 0, hi = words.length;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (words[mid][1] < t) lo = mid + 1; else hi = mid;
    }
    return lo;
  }

  function visibleWords(words, map, v0, v1) {
    var out = [];
    if (!words.length || map.length <= 0 || v1 < v0) return out;
    var s0 = map.toSource(Math.max(v0, 0)), s1 = map.toSource(Math.min(v1, map.length));
    var i = lowerBound(words, s0);
    if (i > 0 && words[i - 1][2] > s0) i--;
    for (; i < words.length && words[i][1] <= s1; i++) {
      if (map.showCuts || map.inKept((words[i][1] + words[i][2]) / 2)) out.push(i);
    }
    return out;
  }

  function wordAtView(words, map, v) {
    if (!words.length) return -1;
    var s = map.toSource(v);
    var i = lowerBound(words, s);          // first word starting at/after s
    if (i < words.length && words[i][1] <= s) return i;
    if (i > 0 && words[i - 1][2] >= s) return i - 1;
    if (i === 0) return 0;
    if (i === words.length) return words.length - 1;
    return (s - words[i - 1][2]) <= (words[i][1] - s) ? i - 1 : i;
  }

  // Words row as readable text: [{x, width, words: [{i, dx, line, w}], more}] in px from view 0, left to right.
  // A phrase starts at its first word's time and wraps over `lines` lines up to the next phrase; more = text left out.
  function phrases(words, map, px, measure, lines) {
    var MIN = 70, MAX = 130, WRAP = 240, PAD = 8, SPACE = 4;
    lines = lines || 3;
    if (!map.wordsAt) {                    // view time of every shown word, once per map (zooming reuses it)
      map.wordsAt = [];
      words.forEach(function (w, i) {
        if (map.showCuts || map.inKept((w[1] + w[2]) / 2)) map.wordsAt.push([i, map.toView(w[1])]);
      });
    }
    var ws = map.wordsAt, out = [], k = 0;
    while (k < ws.length) {
      var x = ws[k][1] * px, j = k + 1;
      for (; j < ws.length; j++) {
        var d = ws[j][1] * px - x, prev = words[ws[j - 1][0]];
        if (d >= MAX) break;
        if (d >= MIN && (/[.?!]$/.test(prev[0]) || words[ws[j][0]][1] - prev[2] > 0.5)) break;
      }
      var end = (j < ws.length ? ws[j][1] : map.length) * px;
      var p = {x: x, width: Math.max(0, Math.min(WRAP, end - x - PAD)), words: [], more: false}, line = 0, dx = 0;
      for (var n = k; n < j; n++) {
        var w = measure(words[ws[n][0]][0]);
        if (dx > 0 && dx + w > p.width) { line++; dx = 0; }
        if (line >= lines) { p.more = true; break; }
        p.words.push({i: ws[n][0], dx: dx, line: line, w: Math.min(w, p.width)});
        dx += w + SPACE;
      }
      out.push(p);
      k = j;
    }
    return out;
  }

  // index of the first phrase that can reach px x (binary search on x)
  function phraseAt(ph, x) {
    var lo = 0, hi = ph.length;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (ph[mid].x <= x) lo = mid + 1; else hi = mid; }
    return Math.max(0, lo - 1);
  }

  // word under a finger at px x (from view 0) on text line `line`; the nearest word of that phrase, -1 when none
  function wordAtPoint(ph, x, line) {
    if (!ph.length) return -1;
    var p = ph[phraseAt(ph, x)], best = -1, bd = Infinity;
    p.words.forEach(function (w) {
      var a = p.x + w.dx, gap = x < a ? a - x : (x > a + w.w ? x - a - w.w : 0);
      var d = gap + Math.abs(w.line - line) * 1000;
      if (d < bd) { bd = d; best = w.i; }
    });
    return best;
  }

  // [first, last] word index touched by source times t0..t1; a silent stretch gives the word before it (twice)
  function wordsBetween(words, t0, t1) {
    var a = -1, b = -1;
    for (var i = 0; i < words.length && words[i][1] < t1 - EPS; i++) if (words[i][2] > t0 + EPS) { if (a < 0) a = i; b = i; }
    if (a < 0) a = b = Math.max(0, Math.min(words.length, lowerBound(words, t0)) - 1);
    return [a, b];
  }

  function rowsInUse(items, notes, showCuts) {
    var used = {words: true}, k;
    for (k = 0; k < (items || []).length; k++) {
      var it = items[k];
      if (it.kind === "cut" && !showCuts && it.status !== "ask") continue;
      used[rowOf(it)] = true;
    }
    if ((notes || []).length) used.notes = true;
    return ROWS.filter(function (r) { return used[r]; });
  }

  function baseName(f) { return String(f).split(/[\\/]/).pop(); }

  function blocks(items, map, showCuts) {
    var out = [];
    for (var k = 0; k < (items || []).length; k++) {
      var it = items[k];
      var hiddenAsk = it.kind === "cut" && !showCuts && it.status === "ask";   // unanswered ask stays findable as a marker
      if (it.kind === "cut" && !showCuts && !hiddenAsk) continue;
      var b = {id: it.id, row: rowOf(it), kind: it.kind, status: it.status, label: it.label, missing: it.missing === true};
      if (it.kind === "intro" || it.kind === "outro") {
        b.v0 = b.v1 = it.kind === "intro" ? 0 : map.length;
        b.slot = it.kind === "intro" ? "before" : "after";
        if (it.file) b.label = baseName(it.file);
        out.push(b);
        continue;
      }
      var t0 = it.t0 == null ? 0 : it.t0;
      var v0 = map.toView(t0);
      var v1 = it.t1 == null ? map.length : map.toView(it.t1);
      if (hiddenAsk || v1 - v0 < EPS) { v1 = v0; b.thin = true; }
      b.v0 = v0; b.v1 = v1;
      out.push(b);
    }
    return out;
  }

  function handleHit(block, x, pxPerSec, xOrigin, slop) {
    if (slop == null) slop = 22;
    var ds = Math.abs(x - (xOrigin + block.v0 * pxPerSec));
    var de = Math.abs(x - (xOrigin + block.v1 * pxPerSec));
    var s = ds <= slop, e = de <= slop;
    if (s && e) return de < ds ? "end" : "start";
    if (s) return "start";
    if (e) return "end";
    return null;
  }

  function clamp(n, lo, hi) { return Math.max(lo, Math.min(hi, n)); }

  function nudge(words, item, side, dir) {
    var last = Math.max(words.length - 1, 0);
    var a = item.start_word, b = item.end_word;
    if (side === "start") a = clamp(a + dir, 0, b);
    else b = clamp(b + dir, a, last);
    return {start_word: a, end_word: b};
  }

  function pickAxis(dx, dy) {
    var ax = Math.abs(dx), ay = Math.abs(dy);
    if (Math.max(ax, ay) < 8) return null;
    if (ax > 1.5 * ay) return "x";
    if (ay > 1.5 * ax) return "y";
    return null;
  }

  // Inverse of one edit op given its result and the state before it; null when it cannot be undone.
  // set_params, ok and put hand back the whole item as it was ({op: "put"}), so by, status, question and pick return too.
  function invertOne(op, res, pre) {
    var it, o;
    switch (op.op) {
      case "add": return {op: "delete", id: res.id};
      case "delete": return {op: "restore", item: res.item};
      case "restore": return {op: "delete", id: op.item.id};
      case "set_params": case "ok": case "put": return res.prev ? {op: "put", item: res.prev} : null;
      case "set":
        for (var i = 0; i < pre.items.length; i++) if (pre.items[i].id === op.id) it = pre.items[i];
        if (!it) return null;
        o = {op: "set", id: op.id};
        if ("start_word" in op) o.start_word = it.start_word;
        if ("end_word" in op) o.end_word = it.end_word;
        // the server drops the override on the moved side: put Claude's time override back too
        var ovr = it.ovr || {};
        if ("start_word" in op && "t0" in ovr) o.t0 = ovr.t0;
        if ("end_word" in op && "t1" in ovr) o.t1 = ovr.t1;
        return o;
      case "cover_set": return {op: "cover_set", cover: res.prev || null};
      case "note_add": return {op: "note_delete", id: res.id};
      case "note_delete": return {op: "note_restore", note: res.note};
      case "note_status": return res.prev ? {op: "note_status", id: op.id, status: res.prev} : null;
      case "note_restore": return {op: "note_delete", id: op.note.id};
      default: return null;                            // note_reply and others are not undoable
    }
  }
  function invertAll(ops, results, pre) {
    var out = [];
    for (var i = ops.length - 1; i >= 0; i--) { var inv = invertOne(ops[i], results[i] || {}, pre); if (inv) out.push(inv); }
    return out;
  }

  // ---- notes: what each one is doing (the same rule as notes_pass.note_state) ----
  // "done"; "new" (Claude has not read its latest lines: also a note Ed never sent); "needs" (Claude answered, waits for Ed); "open" (read, no answer).
  function noteState(n) {
    if (n.status === "done") return "done";
    var seen = typeof n.seen === "number" && n.seen > 0 ? n.seen : 0;
    if ((n.thread || []).length > seen) return "new";
    return typeof n.reply === "string" && n.reply.trim() ? "needs" : "open";
  }
  // new / open orange, needs you yellow with ❓, done dim with ✓
  function noteFlag(n) {
    var st = noteState(n);
    if (st === "needs") return {state: st, color: "#ffd84d", mark: "❓", alpha: 1};
    if (st === "done") return {state: st, color: "#e80", mark: "✓", alpha: 0.45};
    return {state: st, color: "#e80", mark: "", alpha: 1};
  }
  function askNotes(notes) { return (notes || []).filter(function (n) { return noteState(n) === "needs"; }); }
  function linkedItems(items, noteId) { return (items || []).filter(function (it) { return it.note === noteId; }); }
  // ids an open note draws a thin line to: its target and what it made; none once it is done
  function noteLinks(note, items) {
    if (note.status === "done") return [];
    var ids = [], have = {};
    (items || []).forEach(function (it) { have[it.id] = 1; });
    if (note.target && have[note.target]) ids.push(note.target);
    linkedItems(items, note.id).forEach(function (it) { if (ids.indexOf(it.id) < 0) ids.push(it.id); });
    return ids;
  }
  // Deleting a note: its own ops, and the ops that also remove what it made (never the item it sits on, never what Ed changed since).
  // Both are one ops call, so one undo step: the inverse brings the note and the items back with their ids and links.
  function deletePlan(items, noteId, target) {
    var made = [], kept = [];
    linkedItems(items, noteId).forEach(function (it) {
      if (it.id === target) return;
      (it.by === "ed" ? kept : made).push(it.id);
    });
    var noteOp = {op: "note_delete", id: noteId};
    return {made: made, kept: kept, noteOps: [noteOp],
      bothOps: made.map(function (id) { return {op: "delete", id: id}; }).concat([noteOp])};
  }
  // The thread in reading order: Claude's reply comes after the lines it has read (seen), before Ed's newer ones.
  function threadRows(n) {
    var th = n.thread || [], seen = typeof n.seen === "number" && n.seen > 0 ? Math.min(n.seen, th.length) : 0, rows = [], i;
    var hasReply = typeof n.reply === "string" && n.reply !== "";
    for (i = 0; i < th.length; i++) {
      if (hasReply && i === seen) rows.push({reply: n.reply});
      rows.push({line: th[i]});
    }
    if (hasReply && seen >= th.length) rows.push({reply: n.reply});
    return rows;
  }
  // "Dec 25, 1:00 PM" in the viewer's time zone; the text as it came when it is not a date
  function shortTime(iso) {
    var d = new Date(iso);
    if (!iso || isNaN(d.getTime())) return String(iso || "");
    return d.toLocaleString("en-US", {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"});
  }
  // A loaded state against the rev we hold: "drop" (older: a late answer), "same", "reset" (someone else changed it: undo no longer fits).
  function revCheck(held, loaded) {
    if (typeof held !== "number" || typeof loaded !== "number") return "same";
    return loaded < held ? "drop" : loaded > held ? "reset" : "same";
  }
  // How a notes pass went, from the notes themselves: the ones answered since `since` (UTC "YYYY-MM-DDTHH:MM:SS").
  // null when unknown or nothing was answered, so the page then says nothing.
  function noteOutcome(notes, since) {
    if (typeof since !== "string" || !since) return null;
    var got = (notes || []).filter(function (n) { return typeof n.processed_at === "string" && n.processed_at.slice(0, 19) >= since; });
    if (!got.length) return null;
    var done = got.filter(function (n) { return n.status === "done"; }).length;
    return {done: done, need: got.length - done, text: "Claude did " + done + ", " + (got.length - done) + " need you"};
  }

  var TL = {noteState: noteState, noteFlag: noteFlag, askNotes: askNotes, linkedItems: linkedItems, noteLinks: noteLinks, deletePlan: deletePlan,
    noteOutcome: noteOutcome, threadRows: threadRows, shortTime: shortTime, revCheck: revCheck, invertOne: invertOne, invertAll: invertAll, ROWS: ROWS, viewMap: viewMap, visibleWords: visibleWords, wordAtView: wordAtView, phrases: phrases, wordsBetween: wordsBetween, phraseAt: phraseAt, wordAtPoint: wordAtPoint,
    rowsInUse: rowsInUse, blocks: blocks, handleHit: handleHit, nudge: nudge, pickAxis: pickAxis};
  if (typeof module !== "undefined" && module.exports) module.exports = TL;
  else root.TL = TL;
})(typeof window !== "undefined" ? window : this);
