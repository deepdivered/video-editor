/* YouTube editor page. Layout maths lives in timeline.js (window.TL); edits go to /api/edit/ops with the stored rev. */
(function () {
  "use strict";

  /* ================= state / load ================= */
  var SLUG = new URLSearchParams(location.search).get("slug") || "";
  var $ = function (id) { return document.getElementById(id); };
  var cv = $("tl"), ctx = cv.getContext("2d"), ov = $("overview"), octx = ov.getContext("2d"), video = $("video");
  var OV_H = 48, KNOB = 11, RULER_H = 15, LINE_H = 18, WORDS_H = RULER_H + 3 * LINE_H + 5, WORD_FONT = "14px system-ui";
  var ROW_H = 34, SLOT = 100, PX_MIN = 2, PX_MAX = 200;
  var COLORS = {cut: "#d33", mute: "#888", sound: "#888", picture: "#36c", text: "#36c", broll: "#36c",
    music: "#2a7", intro: "#85c", outro: "#85c"};
  var MODE_WORD = {cut: "Cut", mute: "Mute", text: "Text", picture: "Picture", broll: "Clip", sound: "Sound"};
  var ROW_NAMES = {words: "Words", clips: "Clips", audio: "Audio", effects: "Effects", overlays: "Overlays", music: "Music", notes: "Notes"};

  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }

  var S = {
    st: null, rev: null, px: 80, view0: 0, scrub: null, fling: 0, lastTick: 0, opened: false, showCuts: lsGet("ytedit_showcuts") === "1", map: null, rows: ["words"], blocks: [],
    sel: null, mode: null, drag: null, g: null, pinch: null, undo: [], redo: [], chain: Promise.resolve(),
    noteDraft: null, mark: null, range: null, openNote: null, muted: false, dirty: true, lastCur: -1,
    textDraft: null, insDraft: null, picking: false, soundSaid: false, panelKey: null, filled: "", saving: false, polled: 0, flight: 0, seq: 0, jobTap: false, loadBad: false, notesWatch: null, failSaid: null, needFull: false, changePick: null
  };

  function say(msg, bad) { var e = $("status"); e.textContent = msg || ""; e.className = bad ? "bad" : ""; }
  function parse(r) {
    return r.json().catch(function () { return {}; }).then(function (j) {
      if (!r.ok) { var er = new Error(j.error || ("error " + r.status)); er.status = r.status; er.body = j; throw er; }
      return j;
    });
  }
  function api(path, q) { return fetch(path + "?" + new URLSearchParams(q)).then(parse); }
  function post(path, body) {
    return fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}).then(parse);
  }

  function load(poll) {                                  // poll: say which rev we hold; the server then answers small when nothing changed
    S.polled = Date.now();
    var q = {slug: SLUG};
    if (poll && S.rev != null && !S.needFull) q.rev = S.rev;       // after a failed reload the next one asks for everything
    var seq = S.seq;
    return api("/api/edit/state", q).then(function (st) {
      if (poll && (S.flight > 0 || seq !== S.seq)) return;   // a save started meanwhile: this answer is older than it
      S.needFull = false;
      adopt(st);
    }, function (e) { S.loadBad = true; S.needFull = true; say("Could not load: " + e.message, true); });
  }
  function adopt(st) {
    if (S.loadBad) { S.loadBad = false; if ($("status").textContent.indexOf("Could not load") === 0) say(""); }       // a later load worked: the old complaint goes
    if (st.unchanged) {                                  // only the job part moved: no rebuild of the timeline
      if (!S.st || TL.revCheck(S.rev, st.rev) !== "same") return;
      S.st = Object.assign({}, S.st, {job: st.job, busy: st.busy, notes_run: st.notes_run, pending_notes: st.pending_notes});
      var moved = false;                                 // a file moved or came back without any edit: the poll tells
      (st.missing_ids ? S.st.items : []).forEach(function (it) {
        var gone = st.missing_ids.indexOf(it.id) >= 0;
        if (gone !== !!it.missing) { it.missing = gone; moved = true; }
      });
      if (moved) rebuild();
      showJob(); refreshUI(); watchNotes(S.st);
      return;
    }
    var rc = S.st ? TL.revCheck(S.rev, st.rev) : "same";
    if (rc === "drop") return;                           // a late answer older than what we hold
    if (rc === "reset") { S.undo = []; S.redo = []; }    // changed by someone else: Undo / Redo no longer fit
    S.st = st; S.rev = st.rev;
    if (video.getAttribute("data-src") !== st.video) { video.setAttribute("data-src", st.video); video.src = st.video; }
    if (S.sel && !itemById(S.sel)) S.sel = null;
    if (S.openNote && !noteById(S.openNote)) { S.openNote = null; $("thread").hidden = true; }
    rebuild();
    if (!S.opened) {                                     // start on the first moment that is kept, not inside a trimmed start
      S.opened = true;
      if (!S.showCuts && st.kept.length && !(video.currentTime > 0)) seek(st.kept[0][0]);
    }
    if (S.openNote) renderThread();
    watchNotes(st);
  }
  // A notes pass is queued or running: remember since when. When it is over: clear Undo / Redo (the edit changed under them)
  // and say how it went, counted from the notes themselves, so it is right after a reload in the middle of it too.
  function watchNotes(st) {
    if (st.notes_run) { S.notesWatch = {since: st.notes_run.since || null}; S.failSaid = false; return; }
    var w = S.notesWatch, failed = !!(st.job && st.job.notes_failed);
    if (w) {
      S.notesWatch = null; S.undo = []; S.redo = [];
      var o = failed ? null : TL.noteOutcome(st.notes, w.since);
      if (!failed) say(o ? o.text : "");
      refreshUI();
    }
    if (failed && !S.failSaid && (st.pending_notes || 0) > 0) {   // once per failed run (a retry that fails again says it again); not when nothing is left to process
      S.failSaid = true;
      say("Claude could not finish your notes. Tap Process notes again.", true);
    }
  }
  function itemById(id) { var a = S.st ? S.st.items : []; for (var i = 0; i < a.length; i++) if (a[i].id === id) return a[i]; return null; }
  function noteById(id) { var a = S.st ? S.st.notes : []; for (var i = 0; i < a.length; i++) if (a[i].id === id) return a[i]; return null; }
  function nudgeable(it) { return !!it && it.start_word != null && it.end_word != null && it.kind !== "intro" && it.kind !== "outro"; }

  function ghostItems() {
    var items = S.st.items, d = S.drag;
    if (!d) return items;
    var w = S.st.words;
    return items.map(function (it) {
      if (it.id !== d.id) return it;
      var g = Object.assign({}, it);
      g.start_word = d.a; g.end_word = d.b;
      if (d.side === "start") g.t0 = w[d.a][1]; else g.t1 = w[d.b][2];
      return g;
    });
  }
  function rebuild() {
    var st = S.st;
    S.map = TL.viewMap(st.kept, st.duration, S.showCuts);
    S.rows = TL.rowsInUse(st.items, st.notes, S.showCuts);
    S.blocks = TL.blocks(ghostItems(), S.map, S.showCuts);
    sizeCanvas();
    $("title").textContent = st.title || SLUG || "Edit";
    showJob();
    renderAsk();
    refreshUI();
    S.view0 = clampView(S.view0);
    S.dirty = true;
  }
  function showJob() {
    var j = (S.st && S.st.job) || {};
    $("jobline").textContent = j.state ? ("job: " + j.state + (j.step ? " (" + j.step + ")" : "")) : "";
  }
  function renderAsk() {
    var el = $("askline"), asks = S.st.items.filter(function (i) { return i.status === "ask"; }), nasks = TL.askNotes(S.st.notes);
    el.hidden = !asks.length && !nasks.length;
    el.textContent = "";
    el.style.whiteSpace = "pre-line";
    asks.forEach(function (i, n) {      // each entry is tappable: select the item and scroll the view to it
      var d = document.createElement("div");
      d.textContent = "❓ " + (n + 1) + ". " + i.label + ": " + (i.question || "");
      d.style.cursor = "pointer";
      d.onclick = function () { gotoItem(i.id); };
      el.appendChild(d);
    });
    nasks.forEach(function (n) {          // Claude's question on a note: a tap opens it with the reply box ready; it goes once Ed replies or deletes it
      var d = document.createElement("div");
      d.textContent = "❓ Note at " + viewClock(n.t) + ": " + n.reply;
      d.className = "noteask"; d.style.cursor = "pointer";
      d.onclick = function () { openThread(n.id); seek(n.t); $("replytext").focus(); };
      el.appendChild(d);
    });
  }
  function canSelect() {                                 // a new text is open: an empty one is dropped, typed words stay
    var act = BX.draftOnSelect(S.textDraft, $("itemtext").value);
    if (act === "refuse") { say("Add or cancel the new text first", true); return false; }
    if (act === "drop") { S.textDraft = null; S.panelKey = null; S.dirty = true; }
    var d = S.insDraft;                                  // one kind of draft at a time: an insert that holds files (not saved yet) stays
    if (d) {
      if (d.busy || d.files) { say(d.busy ? "Wait, it is being saved" : "Insert or cancel the new " + INS_WORD[d.kind] + " first", true); return false; }
      S.insDraft = null; S.dirty = true;
    }
    return true;
  }
  function gotoItem(id) {
    var b = S.blocks.filter(function (x) { return x.id === id; })[0];
    if (!b || !canSelect()) return;
    S.sel = id;
    var it = itemById(id), t = it ? BX.insideTime(it) : null;    // text, pictures and clips: just inside, so the box shows
    if (t != null && BX.inKept(S.st.kept, t)) seek(t); else seek(S.map.toSource(b.v0));
    refreshUI();
  }
  function showSel() {                                   // a selected text / picture / clip is shown on the video: move to it if the playhead is elsewhere
    var it = S.sel && itemById(S.sel), t = it ? BX.seekFor(it, video.currentTime || 0) : null;
    if (t != null) seek(t);
  }
  function clearSel() { if (S.sel) { S.sel = null; refreshUI(); S.dirty = true; } }
  setInterval(function () {                             // every 4 s while a notes pass runs, else every 10 s (Claude may change the edit from the chat)
    var gap = S.st && S.st.notes_run ? 4000 : 10000;
    if (S.st && !document.hidden && !S.g && !S.drag && Date.now() - S.polled >= gap && !S.flight) load(true);
  }, 1000);

  /* ================= drawing ================= */
  var dpr = window.devicePixelRatio || 1;
  function rowTop(i) { return i === 0 ? 0 : WORDS_H + ROW_H * (i - 1); }
  function rowHeight(i) { return i === 0 ? WORDS_H : ROW_H; }
  function X(v) { return (v - S.view0) * S.px; }
  function viewAt(x) { return S.view0 + x / S.px; }
  function sizeCanvas() {
    var w = cv.clientWidth || 300, h = WORDS_H + ROW_H * (S.rows.length - 1);
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
    }
    cv.style.height = h + "px";
    var ow = ov.clientWidth || 300;
    if (ov.width !== Math.round(ow * dpr)) { ov.width = Math.round(ow * dpr); ov.height = Math.round(OV_H * dpr); }
  }
  window.addEventListener("resize", function () { if (S.st) { sizeCanvas(); S.view0 = clampView(S.view0); S.dirty = true; } });

  // The playhead is a fixed line in the middle; the timeline moves under it. view0 = the time at the left edge.
  function half() { return (cv.clientWidth || 300) / S.px / 2; }
  function clampView(v) { return Math.max(-half(), Math.min((S.map ? S.map.length : 0) - half(), v)); }
  function now() { return S.scrub != null ? S.scrub : (video.currentTime || 0); }
  function seek(t) { S.scrub = null; S.fling = 0; video.currentTime = t; S.dirty = true; }
  function scrubTo(v0) {                                 // move the view, the video follows (tick sends the seek)
    S.view0 = clampView(v0); S.scrub = S.map.toSource(S.view0 + half()); S.dirty = true;
  }
  function follow() {                                    // not being dragged: the view sits on the video's time
    if (S.scrub != null || S.fling || S.pinch || (S.g && (S.g.axis === "x" || S.g.hl != null))) return;
    var v = clampView(S.map.toView(video.currentTime || 0) - half());
    if (Math.abs(v - S.view0) * S.px > 0.2) { S.view0 = v; S.dirty = true; }
  }
  function blockRect(b) {
    if (b.slot === "before") { var e = X(0); return {x0: e - SLOT, x1: e}; }
    if (b.slot === "after") { var s = X(S.map.length); return {x0: s, x1: s + SLOT}; }
    var x0 = X(b.v0), x1 = X(b.v1);
    if (b.thin || x1 - x0 < 6) x1 = x0 + 6;
    return {x0: x0, x1: x1};
  }
  function trimText(t, max) { return t && t.length > max ? t.slice(0, Math.max(1, max - 1)) + "…" : t; }

  function draw() {
    S.dirty = false;
    if (!S.st) return;
    var w = cv.clientWidth || 300, i;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#0b0c0f"; ctx.fillRect(0, 0, w, cv.clientHeight);
    for (i = 0; i < S.rows.length; i++) {
      ctx.fillStyle = i % 2 ? "#14171c" : "#101318"; ctx.fillRect(0, rowTop(i), w, rowHeight(i));
    }
    var map = S.map, k;
    ctx.font = "11px system-ui"; ctx.textBaseline = "middle";
    drawWords(w);
    // row names (dim, left edge)
    ctx.fillStyle = "#5d6673"; ctx.font = "9px system-ui";
    for (i = 1; i < S.rows.length; i++) ctx.fillText(ROW_NAMES[S.rows[i]] || S.rows[i], 3, rowTop(i) + 7);
    ctx.font = "11px system-ui";
    // blocks
    for (k = 0; k < S.blocks.length; k++) drawBlock(S.blocks[k], w);
    // notes
    var ni = S.rows.indexOf("notes");
    if (ni >= 0) {
      S.st.notes.forEach(function (n) {
        var x = X(map.toView(n.t));
        if (x < -10 || x > w + 10) return;
        var y = rowTop(ni) + 6, f = TL.noteFlag(n);
        ctx.globalAlpha = f.alpha;
        ctx.fillStyle = f.color; ctx.fillRect(x, y, 2, ROW_H - 12);
        ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + 13, y + 5); ctx.lineTo(x, y + 10); ctx.fill();
        if (f.mark) { ctx.font = "12px system-ui"; ctx.fillStyle = f.state === "done" ? "#9fe0b0" : f.color; ctx.fillText(f.mark, x + 15, y + 6); ctx.font = "11px system-ui"; }
        ctx.globalAlpha = 1;
        drawLinks(n, x, y + 5);
        if (n.id === S.openNote) { ctx.strokeStyle = "#fff"; ctx.strokeRect(x - 3, y - 2, 20, 16); }
      });
    }
    // selection (highlighted words or Start / Stop) and a Start still waiting for its Stop
    var R = S.range || S.textDraft || S.insDraft;        // a new text or insert keeps its words tinted while it is open
    if (R) {
      var r0 = X(map.toView(R.t0)), r1 = X(map.toView(R.t1));
      ctx.fillStyle = "rgba(79,140,255,.18)"; ctx.fillRect(r0, 0, Math.max(r1 - r0, 2), cv.clientHeight);
      ctx.fillStyle = "#3ddc84"; ctx.fillRect(r0 - 1, 0, 2, cv.clientHeight);
      ctx.fillStyle = "#ff5a5a"; ctx.fillRect(r1 - 1, 0, 2, cv.clientHeight);
    } else if (S.mark != null) { ctx.fillStyle = "#3ddc84"; ctx.fillRect(X(map.toView(S.mark)) - 1, 0, 2, cv.clientHeight); }
    // playhead
    ctx.fillStyle = "#ff3b3b"; ctx.fillRect(w / 2 - 1, 0, 2, cv.clientHeight);
    ctx.beginPath(); ctx.moveTo(w / 2 - 6, 0); ctx.lineTo(w / 2 + 6, 0); ctx.lineTo(w / 2, 8); ctx.fill();
    drawOverview();
  }

  var widths = {};
  function wordWidth(t) {
    if (!(t in widths)) { ctx.font = WORD_FONT; widths[t] = ctx.measureText(t).width; }
    return widths[t];
  }
  function phraseLayout() {              // whole-video layout, rebuilt only when the map or the zoom changes
    if (!S.ph || S.ph.map !== S.map || S.ph.px !== S.px) S.ph = {map: S.map, px: S.px, list: TL.phrases(S.st.words, S.map, S.px, wordWidth, 3)};
    return S.ph.list;
  }
  function viewClock(t) { return clock(S.map.toView(t)); }     // the m:ss the timeline shows (cuts closed up unless Show cuts is on)
  function clock(t) { t = Math.floor(t); var m = Math.floor(t / 60), s = t % 60; return m + ":" + (s < 10 ? "0" : "") + s; }
  // time ruler + the transcript as wrapped text; spoken word white on blue, words of the selected block tinted
  function drawWords(w) {
    var words = S.st.words, off = S.view0 * S.px, ph = phraseLayout(), k;
    var steps = [1, 2, 5, 10, 15, 30, 60, 120, 300, 600], step = 600;
    for (k = steps.length - 1; k >= 0; k--) if (steps[k] * S.px >= 60) step = steps[k];
    ctx.font = "10px system-ui"; ctx.fillStyle = "#8a94a3";
    for (var t = Math.max(0, Math.floor(S.view0 / step) * step); t <= S.map.length && X(t) < w; t += step) {
      ctx.fillRect(X(t), 0, 1, 5); ctx.fillText(clock(t), X(t) + 3, 8);
    }
    var cur = now(), it = S.sel ? itemById(S.sel) : null, a = it && nudgeable(it) ? it.start_word : -1, b = a >= 0 ? it.end_word : -2;
    if (S.drag) { a = S.drag.a; b = S.drag.b; }
    var R = S.range || S.textDraft || S.insDraft;
    if (R) { a = R.a; b = R.b; }
    ctx.font = WORD_FONT;
    for (k = TL.phraseAt(ph, off - 240); k < ph.length && ph[k].x - off < w; k++) {
      var p = ph[k], x = p.x - off, last = null;
      ctx.fillStyle = "#39414f"; ctx.fillRect(x - 4, RULER_H + 2, 1, 3 * LINE_H);
      ctx.save(); ctx.beginPath(); ctx.rect(x - 2, RULER_H, p.width + 8, WORDS_H - RULER_H); ctx.clip();
      p.words.forEach(function (q) {
        var wd = words[q.i], y = RULER_H + 2 + q.line * LINE_H, now = cur >= wd[1] && cur < wd[2];
        if (now || (q.i >= a && q.i <= b)) {
          ctx.fillStyle = now ? "#2f6fe0" : "#3b4660"; ctx.fillRect(x + q.dx - 2, y, q.w + 4, LINE_H);
        }
        ctx.fillStyle = now ? "#fff" : "#e8eaed"; ctx.fillText(wd[0], x + q.dx, y + LINE_H / 2);
        last = q;
      });
      if (p.more && last) {                // zoomed out: the rest does not fit
        var ex = Math.min(last.dx + last.w + 2, p.width - 10);
        ctx.fillStyle = "#101318"; ctx.fillRect(x + ex, RULER_H + 2 + last.line * LINE_H, 20, LINE_H);
        ctx.fillStyle = "#8a94a3"; ctx.fillText("…", x + ex, RULER_H + 2 + last.line * LINE_H + LINE_H / 2);
      }
      ctx.restore();
    }
  }

  // an open note: a thin line from its flag to its target and to what it made
  function drawLinks(n, x, y) {
    var ids = TL.noteLinks(n, S.st.items);
    if (!ids.length) return;
    ctx.save(); ctx.strokeStyle = TL.noteFlag(n).color; ctx.globalAlpha = 0.55; ctx.lineWidth = 1;
    S.blocks.forEach(function (b) {
      if (ids.indexOf(b.id) < 0) return;
      var ri = S.rows.indexOf(b.row);
      if (ri < 0 || b.slot) return;
      var r = blockRect(b);
      ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(r.x0, rowTop(ri) + ROW_H / 2); ctx.stroke();
    });
    ctx.restore();
  }

  function drawBlock(b, w) {
    var ri = S.rows.indexOf(b.row);
    if (ri < 0) return;
    var r = blockRect(b);
    if (r.x1 < -SLOT || r.x0 > w + SLOT) return;
    var y = rowTop(ri) + 4, h = ROW_H - 8, sel = b.id === S.sel;
    ctx.globalAlpha = (b.status === "ok" || b.status === "ask" || !b.status) ? 1 : 0.5;
    ctx.fillStyle = b.missing ? "#7a1f1f" : COLORS[b.kind] || "#567";
    ctx.fillRect(r.x0, y, r.x1 - r.x0, h);
    ctx.globalAlpha = 1;
    if (b.missing) { ctx.strokeStyle = "#ff5a5a"; ctx.setLineDash([4, 3]); ctx.strokeRect(r.x0 + 0.5, y + 0.5, r.x1 - r.x0 - 1, h - 1); ctx.setLineDash([]); }
    var shown = b.missing ? "file missing" : b.label;
    if (shown && r.x1 - r.x0 > 30) {
      ctx.save(); ctx.beginPath(); ctx.rect(r.x0, y, r.x1 - r.x0, h); ctx.clip();
      ctx.fillStyle = b.missing ? "#ffb3b3" : "#fff"; ctx.fillText(shown, r.x0 + 4, y + h / 2); ctx.restore();
    }
    if (b.status === "ask" || b.thin) {
      ctx.font = "13px system-ui"; ctx.fillStyle = "#ffd84d"; ctx.fillText("❓", r.x0 - (b.thin ? 6 : -1), y + 5); ctx.font = "11px system-ui";
    }
    if (sel) {
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.strokeRect(r.x0, y, r.x1 - r.x0, h); ctx.lineWidth = 1;
      if (nudgeable(itemById(b.id))) {
        ctx.fillStyle = "#fff";
        ctx.fillRect(r.x0 - 4, y - 2, 8, h + 4); ctx.fillRect(r.x1 - 4, y - 2, 8, h + 4);
      }
    }
  }

  // the slider: whole video on one track (marks and notes on it), round knob = where you are
  function ovX(v) { return KNOB + 3 + v / (S.map.length || 1) * ((ov.clientWidth || 300) - 2 * KNOB - 6); }
  function drawOverview() {
    var w = ov.clientWidth || 300, y = 32, cur = S.map.toView(now()), x = ovX(cur), x0 = ovX(0), x1 = ovX(S.map.length);
    octx.setTransform(dpr, 0, 0, dpr, 0, 0);
    octx.fillStyle = "#14161a"; octx.fillRect(0, 0, w, OV_H);
    octx.fillStyle = "#39414f"; octx.fillRect(x0, y - 3, x1 - x0, 6);
    octx.fillStyle = "#4f8cff"; octx.fillRect(x0, y - 3, x - x0, 6);
    S.blocks.forEach(function (b) {
      if (b.slot) return;
      octx.fillStyle = COLORS[b.kind] || "#567";
      octx.fillRect(ovX(b.v0), y - 6, Math.max(ovX(b.v1) - ovX(b.v0), 2), 12);
    });
    S.st.notes.forEach(function (n) { octx.fillStyle = TL.noteFlag(n).color; octx.fillRect(ovX(S.map.toView(n.t)) - 1, y - 9, 2, 18); });
    octx.beginPath(); octx.arc(x, y, KNOB, 0, 2 * Math.PI); octx.fillStyle = S.og ? "#4f8cff" : "#fff"; octx.fill();
    octx.font = "13px system-ui"; octx.textBaseline = "middle"; octx.fillStyle = "#e8eaed";
    var t = clock(cur), tw = octx.measureText(t).width;
    octx.fillText(t, Math.max(2, Math.min(w - tw - 2, x - tw / 2)), 9);
    var total = clock(S.map.length), ew = octx.measureText(total).width;
    if (x + tw / 2 < w - ew - 12) { octx.fillStyle = "#8a94a3"; octx.fillText(total, w - ew - 2, 9); }
  }

  /* ================= pointer input ================= */
  function pos(e) { var r = cv.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top}; }
  var ptrs = {};
  function rowAt(y) {
    var i = y < WORDS_H ? 0 : 1 + Math.floor((y - WORDS_H) / ROW_H);
    return i < S.rows.length ? i : -1;
  }
  function selBlock() {
    for (var i = 0; i < S.blocks.length; i++) if (S.blocks[i].id === S.sel && !S.blocks[i].slot) return S.blocks[i];
    return null;
  }

  cv.addEventListener("pointerdown", function (e) {
    if (!S.st) return;
    var p = pos(e); ptrs[e.pointerId] = p;
    S.fling = 0;                                         // a touch stops a glide
    var n = Object.keys(ptrs).length;
    if (n === 2) { if (S.g) clearTimeout(S.g.hold); startPinch(); S.g = null; return; }
    if (n > 2) return;
    var g = {id: e.pointerId, x0: p.x, y0: p.y, view0: S.view0, axis: null, handle: null};
    var b = selBlock();
    if (b && !S.st.busy && nudgeable(itemById(b.id))) {
      var ri = S.rows.indexOf(b.row);
      if (ri >= 0 && p.y >= rowTop(ri) - 6 && p.y <= rowTop(ri) + ROW_H + 6) g.handle = TL.handleHit(b, p.x, S.px, -S.view0 * S.px, 22);
    }
    S.g = g;
    if (!g.handle && p.y >= RULER_H && p.y < WORDS_H) g.hold = setTimeout(function () { startHighlight(g, p); }, 400);
    try { cv.setPointerCapture(e.pointerId); } catch (x) { /* not capturable */ }
  });
  cv.addEventListener("pointermove", function (e) {
    var p = pos(e);
    if (ptrs[e.pointerId]) ptrs[e.pointerId] = p;
    if (S.pinch) { updatePinch(); return; }
    var g = S.g;
    if (!g || g.id !== e.pointerId) return;
    if (g.hl != null) { g.x = p.x; g.y = p.y; moveHighlight(g); return; }
    var dx = p.x - g.x0, dy = p.y - g.y0;
    if (!g.axis) {
      var a = TL.pickAxis(dx, dy);
      if (!a) return;                                  // not decided yet: do not scroll time
      g.axis = a; clearTimeout(g.hold);
      if (a === "x" && !g.handle) { g.view0 = S.view0; g.x0 = p.x; g.play = !video.paused; video.pause(); dx = 0; }
      if (a === "y") { S.g = null; return; }           // the page scrolls
    }
    if (g.handle) dragHandle(p.x);
    else {
      var tm = performance.now();                        // finger speed, for the glide after letting go
      if (g.tm && tm > g.tm) g.v = 0.6 * (g.v || 0) + 0.4 * (g.lx - p.x) / S.px / (tm - g.tm);
      g.tm = tm; g.lx = p.x;
      scrubTo(g.view0 - dx / S.px);
    }
  });
  cv.addEventListener("pointerup", function (e) {
    var p = pos(e), g = S.g;
    delete ptrs[e.pointerId];
    if (S.pinch) { if (Object.keys(ptrs).length < 2) S.pinch = null; return; }
    if (!g || g.id !== e.pointerId) return;
    S.g = null; clearTimeout(g.hold);
    if (g.hl != null) { if (g.slid) scrubTo(S.view0); if (S.range) finishRange(); return; }
    if (g.axis === "x" && g.handle) commitDrag();
    else if (g.axis === "x") {
      if (g.tm && performance.now() - g.tm < 80 && Math.abs(g.v || 0) * S.px > 0.3) S.fling = g.v;
      if (g.play) { S.resume = true; }
    }
    else if (!g.axis && Math.abs(p.x - g.x0) < 10 && Math.abs(p.y - g.y0) < 10) onTap(p.x, p.y);
  });
  cv.addEventListener("pointercancel", function (e) {
    delete ptrs[e.pointerId];
    if (S.pinch && Object.keys(ptrs).length < 2) S.pinch = null;
    if (S.g) clearTimeout(S.g.hold);
    S.g = null;
    if (S.drag) { S.drag = null; S.blocks = TL.blocks(ghostItems(), S.map, S.showCuts); S.dirty = true; }
  });

  /* selecting: hold a word and drag, like text on a phone */
  function wordUnder(x, y) {
    var v = viewAt(x);
    if (v < 0 || v > S.map.length) return -1;
    return TL.wordAtPoint(phraseLayout(), v * S.px, Math.max(0, Math.min(2, Math.floor((y - RULER_H - 2) / LINE_H))));
  }
  function startHighlight(g, p) {
    if (S.g !== g || g.axis) return;
    var i = wordUnder(p.x, p.y);
    if (i < 0) return;
    g.hl = i; g.x = p.x; g.y = p.y; S.mark = null;
    if (navigator.vibrate) navigator.vibrate(15);
    moveHighlight(g);
  }
  function moveHighlight(g) {
    var i = wordUnder(g.x, g.y), w = S.st.words;
    if (i < 0) return;
    var a = Math.min(g.hl, i), b = Math.max(g.hl, i);
    S.range = {a: a, b: b, t0: w[a][1], t1: w[b][2], exact: false};
    showRange(); S.dirty = true;
  }
  function edgeScroll() {                                // finger held at either end while highlighting: keep going
    var g = S.g, w = cv.clientWidth || 300;
    if (!g || g.hl == null) return;
    var d = g.x < 28 ? -6 : g.x > w - 28 ? 6 : 0;
    if (d) { g.slid = true; S.view0 = clampView(S.view0 + d / S.px); moveHighlight(g); }
  }
  cv.addEventListener("touchmove", function (e) { if (S.g && S.g.hl != null && e.cancelable) e.preventDefault(); }, {passive: false});
  cv.addEventListener("contextmenu", function (e) { e.preventDefault(); });

  /* selecting: Start / Stop on the frame being shown; tapping either again moves that end */
  function stamp(which) {
    if (!S.st || !S.st.words.length) return;
    video.pause();
    S.fling = 0; S.resume = false;
    var t = Math.max(0, Math.min(S.st.duration, now())), r = S.range, t0, t1;
    if (which === "start") {
      if (!r || t >= r.t1) { S.range = null; S.mark = t; showRange(); S.dirty = true; return; }
      t0 = t; t1 = r.t1;
    } else {
      if (!r && S.mark == null) { say("Tap Start on the first frame, then Stop on the last one", true); return; }
      t0 = r ? r.t0 : S.mark; t1 = t;
      if (t1 <= t0) { say("Stop has to be after Start", true); return; }
    }
    var ab = TL.wordsBetween(S.st.words, t0, t1);
    S.range = {a: ab[0], b: ab[1], t0: t0, t1: t1, exact: true}; S.mark = null;
    showRange(); S.dirty = true;
    if (which === "stop") finishRange();
  }
  function finishRange() {                               // the task was picked first: do it now
    if ((S.mode === "cut" || S.mode === "mute") && !S.st.busy) useRange(S.mode);
    else if (S.mode === "text" && !S.st.busy) startText();
    else if ((S.mode === "picture" || S.mode === "broll" || S.mode === "sound") && !S.st.busy) startInsert(S.mode);
  }
  function fine(t) { t = Math.floor(t * 100 + 0.5) / 100; return clock(t) + "." + ("0" + Math.round((t % 1) * 100) % 100).slice(-2); }
  function showRange() {
    hint();
    var r = S.range, bar = $("rangebar"), w = S.st.words;
    bar.hidden = !r && S.mark == null;
    if (r) {
      var said = w.slice(r.a, r.b + 1).map(function (x) { return x[0]; });
      if (said.length > 9) said = said.slice(0, 4).concat("…", said.slice(-4));
      $("rangetext").textContent = fine(r.t0) + " to " + fine(r.t1) + " (" + (r.t1 - r.t0).toFixed(1) + " s): " + said.join(" ");
    } else if (S.mark != null) $("rangetext").textContent = "Start " + fine(S.mark) + ". Go to the last frame and tap Stop.";
  }
  function clearRange() { S.range = null; S.mark = null; showRange(); S.dirty = true; }
  function useRange(kind) {                              // Cut / Mute with a selection: apply it at once
    var r = S.range, op = {op: "add", kind: kind, start_word: r.a, end_word: r.b};
    if (r.exact) { op.t0 = r.t0; op.t1 = r.t1; }
    clearRange(); S.mode = null; hint(); refreshUI();
    run(function () { return {ops: [op], dest: "new"}; });
  }

  function startPinch() {
    var k = Object.keys(ptrs), a = ptrs[k[0]], b = ptrs[k[1]];
    S.pinch = {d0: Math.hypot(a.x - b.x, a.y - b.y) || 1, px0: S.px, mid: S.view0 + half()};
    if (S.drag) { S.drag = null; rebuild(); }
  }
  function updatePinch() {
    var k = Object.keys(ptrs), a = ptrs[k[0]], b = ptrs[k[1]], P = S.pinch;
    if (!a || !b || !P) return;
    S.px = Math.max(PX_MIN, Math.min(PX_MAX, P.px0 * (Math.hypot(a.x - b.x, a.y - b.y) / P.d0)));
    S.view0 = clampView(P.mid - half()); S.dirty = true;
  }
  function zoomBy(f) {
    var mid = S.view0 + half();
    S.px = Math.max(PX_MIN, Math.min(PX_MAX, S.px * f));
    S.view0 = clampView(mid - half()); S.dirty = true;
  }

  function dragHandle(x) {
    var it = itemById(S.sel), g = S.g, side = g.handle;
    var w = TL.wordAtView(S.st.words, S.map, viewAt(x));
    if (w < 0 || !it) return;
    var a = it.start_word, b = it.end_word;
    if (side === "start") a = Math.min(w, b); else b = Math.max(w, a);
    S.drag = {id: it.id, side: side, a: a, b: b};
    S.blocks = TL.blocks(ghostItems(), S.map, S.showCuts); S.dirty = true;
  }
  function commitDrag() {
    var d = S.drag; S.drag = null;
    var it = d && itemById(d.id);
    if (!it) { rebuild(); return; }
    var key = d.side === "start" ? "start_word" : "end_word", val = d.side === "start" ? d.a : d.b;
    S.blocks = TL.blocks(ghostItems(), S.map, S.showCuts); S.dirty = true;
    var ovr = it.ovr || {};
    if (val === it[key] && ovr[d.side === "start" ? "t0" : "t1"] == null) return;   // same word, but an override snaps back to the word
    var id = it.id;
    run(function () { var op = {op: "set", id: id}; op[key] = val; return {ops: [op], dest: "new"}; });
  }

  function onTap(x, y) {
    if (S.range) clearRange();                           // a tap anywhere drops the highlight
    var ri = rowAt(y);
    if (ri < 0) { clearSel(); return; }
    var row = S.rows[ri], v = viewAt(x), words = S.st.words;
    if (row === "words") {
      if (v < 0 || v > S.map.length) { clearSel(); return; }
      var line = Math.max(0, Math.min(2, Math.floor((y - RULER_H - 2) / LINE_H)));
      var wi = y < RULER_H ? TL.wordAtView(words, S.map, v) : TL.wordAtPoint(phraseLayout(), v * S.px, line);
      if (wi < 0) { clearSel(); return; }
      if (S.mode === "note") {
        if (!S.st.busy) startNote({t: words[wi][1], word: wi, target: null, x: null, y: null});
      } else {
        seek(words[wi][1]);
      }
      return;
    }
    if (row === "notes") {
      var best = null, bd = 18;
      S.st.notes.forEach(function (n) { var d = Math.abs(X(S.map.toView(n.t)) + 6 - x); if (d < bd) { bd = d; best = n; } });
      if (best) { openThread(best.id); seek(best.t); } else clearSel();
      return;
    }
    var cand = S.blocks.filter(function (b) {
      if (b.row !== row) return false;
      var r = blockRect(b); return x >= r.x0 - 6 && x <= r.x1 + 6;
    });
    if (!cand.length) { clearSel(); return; }
    var cur = -1;
    cand.forEach(function (b, i) { if (b.id === S.sel) cur = i; });
    if (!canSelect()) return;
    S.sel = cand[(cur + 1) % cand.length].id;
    showSel();
    refreshUI(); S.dirty = true;
  }

  /* overview: tap or drag = move far */
  function overviewTo(e) {
    var r = ov.getBoundingClientRect(), v = Math.max(0, Math.min(1, (e.clientX - r.left - KNOB - 3) / (r.width - 2 * KNOB - 6))) * S.map.length;
    scrubTo(v - half());
  }
  ov.addEventListener("pointerdown", function (e) {
    if (!S.st) return;
    S.og = {id: e.pointerId, x: e.clientX, y: e.clientY, on: false}; S.fling = 0;
    try { ov.setPointerCapture(e.pointerId); } catch (x) { /* not capturable */ }
  });
  ov.addEventListener("pointermove", function (e) {
    var g = S.og;
    if (!g || g.id !== e.pointerId) return;
    if (!g.on && TL.pickAxis(e.clientX - g.x, e.clientY - g.y) === "x") g.on = true;
    if (g.on) { video.pause(); overviewTo(e); }
  });
  ov.addEventListener("pointerup", function (e) { if (S.og && S.og.id === e.pointerId) { S.og = null; overviewTo(e); } });
  ov.addEventListener("pointercancel", function () { S.og = null; });

  /* ================= playback rules ================= */
  function policy(cur) {
    var st = S.st, k = st.kept || [], i;
    if (k.length && !video.seeking) {
      var inK = false, next = null;
      for (i = 0; i < k.length; i++) {
        if (cur >= k[i][0] - 0.02 && cur <= k[i][1]) { inK = true; break; }
        if (k[i][0] > cur && next === null) next = k[i][0];
      }
      if (!inK) { if (next !== null) video.currentTime = next; else video.pause(); }
    }
    var inMute = false;
    for (i = 0; i < st.items.length; i++) {
      var it = st.items[i];
      if (it.kind === "mute" && it.status === "ok" && cur >= (it.t0 == null ? 0 : it.t0) && cur < (it.t1 == null ? 1e12 : it.t1)) { inMute = true; break; }
    }
    if (inMute !== S.muted) { S.muted = inMute; video.muted = inMute; }
  }
  function glide(ms) {
    if (!S.fling) return;
    var v = S.view0;
    scrubTo(v + S.fling * ms);
    S.fling *= Math.pow(0.996, ms);
    if (S.view0 === v || Math.abs(S.fling) * S.px < 0.03) S.fling = 0;
  }
  function tick() {
    var ms = Math.min(50, performance.now() - S.lastTick); S.lastTick = performance.now();
    if (S.st) {
      glide(ms);
      if (S.scrub != null && !video.seeking) { video.currentTime = S.scrub; if (!S.fling && !S.g && !S.og) S.scrub = null; }
      if (S.resume && !S.g && !S.fling && S.scrub == null) { S.resume = false; video.play().catch(function () { /* gone */ }); }
      follow();
      var cur = video.currentTime || 0;
      if (!video.paused) policy(cur);
      edgeScroll();
      if (cur !== S.lastCur || S.dirty) { S.lastCur = cur; draw(); OV.update(S.st, cur); SND.update(S.st, cur); }
    }
    requestAnimationFrame(tick);
  }

  /* ================= ops + undo ================= */
  // serialised: thunk() runs when its turn comes (state is fresh) and returns {ops, dest: "new"|"undo"|"redo", from?: stack name} or null
  function run(thunk) {
    S.flight++; S.seq++;                                  // a save is on its way: the poll keeps out of the way
    S.chain = S.chain.then(function () {
      var job = thunk();
      if (!job || !job.ops.length) return null;
      var pre = S.st;
      return post("/api/edit/ops", {slug: SLUG, rev: S.rev, ops: job.ops}).then(function (r) {
        S.rev = r.rev;
        var inv = TL.invertAll(job.ops, r.results || [], pre);
        if (job.dest === "new") { if (inv.length) { S.undo.push(inv); S.redo = []; } }
        else if (job.dest === "undo") { if (inv.length) S.redo.push(inv); }      // ran an undo -> redo entry
        else if (inv.length) S.undo.push(inv);
        say("Saved");
        return load().then(function () { if (job.after) job.after(r); });
      }, function (e) {
        if (job.failed) job.failed(e);                    // e.g. put the typed note text back
        if (e.status === 409 && e.body && e.body.error === "changed meanwhile") {
          S.undo = []; S.redo = [];
          say("Changed by Claude meanwhile; reloaded - your last change was not saved, do it again", true);
        } else {
          // nothing was applied: keep the entry unless the server rejected it (400)
          if (job.from && e.status !== 400) S[job.from].push(job.ops);
          say(e.message, true);
        }
        return load();
      });
    }).catch(function (e) { say(e.message, true); }).then(function () { S.flight--; });
    return S.chain;
  }

  /* ================= modes + buttons ================= */
  function hint() {
    var t = "";
    if (MODE_WORD[S.mode]) t = MODE_WORD[S.mode] + (S.mark == null ? ": go to the first frame and tap 🟢 Start (or hold and drag over words)" : ": now go to the last frame and tap 🔴 Stop");
    else if (S.mode === "note") t = "Note: tap a word or the picture";
    $("modehint").textContent = t;
  }
  function setMode(m) {
    S.mode = S.mode === m ? null : m; hint(); refreshUI(); S.dirty = true;
  }
  function refreshUI() {
    var busy = !!(S.st && S.st.busy), it = S.sel && S.st ? itemById(S.sel) : null;
    $("busyline").hidden = !busy;
    var nr = S.st && S.st.notes_run;
    $("busyline").textContent = nr ? (nr.running ? "Claude is working on your notes; editing is paused"
      : "Your notes are in line; editing is paused") : /^yt_(words|transcript)$/.test((S.st && S.st.job || {}).step || "") || (busy && S.st && !S.st.words.length)
        ? "Writing out the words so you can cut by them. Editing opens when that is done; Color Lab works now" : "A job is running; editing is paused";
    var pending = S.st ? S.st.pending_notes || 0 : 0;
    $("process").lastChild.textContent = "Process notes (" + pending + ")";
    var all = document.querySelectorAll("button.ed"), i;
    for (i = 0; i < all.length; i++) all[i].disabled = busy;
    refreshInsert(busy); refreshCover(busy);
    if (!busy) {
      $("undo").disabled = !S.undo.length; $("redo").disabled = !S.redo.length;
      $("del").disabled = !it; $("noteitem").disabled = !it; $("process").disabled = !pending;
      var nz = nudgeable(it);
      ["nsm", "nsp", "nem", "nep"].forEach(function (id) { $(id).disabled = !nz; });
    }
    $("mcut").classList.toggle("on", S.mode === "cut");
    $("mmute").classList.toggle("on", S.mode === "mute");
    $("mtext").classList.toggle("on", S.mode === "text");
    $("mnote").classList.toggle("on", S.mode === "note");
    $("mpicture").classList.toggle("on", S.mode === "picture");
    $("mclip").classList.toggle("on", S.mode === "broll");
    $("msound").classList.toggle("on", S.mode === "sound");
    $("showcuts").classList.toggle("on", S.showCuts);
    OV.select(S.sel); OV.editing(!busy && S.mode !== "note");
    refreshPanel(it, busy);
    $("selname").textContent = it ? ("Selected: " + it.label + (it.start_word != null ? " · words " + it.start_word + "–" + it.end_word : "") +
      (it.status === "ask" ? " · ❓ " + (it.question || "") : "")) : "";
  }

  $("mcut").onclick = function () { if (S.range) useRange("cut"); else setMode("cut"); };
  $("mmute").onclick = function () { if (S.range) useRange("mute"); else setMode("mute"); };
  $("mtext").onclick = function () { if (S.range) startText(); else setMode("text"); };
  $("mpicture").onclick = function () { if (S.range) startInsert("picture"); else setMode("picture"); };
  $("mclip").onclick = function () { if (S.range) startInsert("broll"); else setMode("broll"); };
  $("msound").onclick = function () { if (S.range) startInsert("sound"); else setMode("sound"); };
  $("mnote").onclick = function () {
    var r = S.range;
    if (!r) { setMode("note"); return; }
    clearRange(); startNote({t: r.t0, word: r.a, target: null, x: null, y: null});
  };
  $("markstart").onclick = function () { stamp("start"); };
  $("markstop").onclick = function () { stamp("stop"); };
  $("rangeclear").onclick = clearRange;
  document.addEventListener("click", function (e) {      // so does a tap on an empty part of the page
    if (S.range && !e.target.closest("button,canvas,video,textarea,.dlg,#rangebar,#helpbox,#itempanel,#insbar,#stage")) clearRange();
  });
  function step(d) { S.resume = false; video.pause(); seek(Math.max(0, Math.min(S.st ? S.st.duration : 0, now() + d))); }
  function frame() { return 1 / ((S.st && S.st.fps) || 30); }
  $("pback").onclick = function () { step(-1); };
  $("pfwd").onclick = function () { step(1); };
  $("pfb").onclick = function () { step(-frame()); };
  $("pff").onclick = function () { step(frame()); };
  $("pplay").onclick = function () {
    if (video.paused) {
      video.play().catch(function () { /* not loaded yet */ });
      S.soundSaid = false;
      SND.gesture(); OV.gesture();                       // inside the tap: a phone lets music and clip sound start now
    } else video.pause();
  };
  ["play", "pause"].forEach(function (n) {
    video.addEventListener(n, function () { $("pplay").firstChild.textContent = video.paused ? "▶" : "⏸"; $("pplay").lastChild.textContent = video.paused ? "Play" : "Pause"; });
  });
  $("undo").onclick = function () { run(function () { var e = S.undo.pop(); return e ? {ops: e, dest: "undo", from: "undo"} : null; }); };
  $("redo").onclick = function () { run(function () { var e = S.redo.pop(); return e ? {ops: e, dest: "redo", from: "redo"} : null; }); };
  $("del").onclick = function () {
    var id = S.sel; if (!id) return;
    S.sel = null; refreshUI(); S.dirty = true;
    run(function () { return itemById(id) ? {ops: [{op: "delete", id: id}], dest: "new"} : null; });
  };
  $("showcuts").onclick = function () {
    if (!S.st) return;
    S.showCuts = !S.showCuts; lsSet("ytedit_showcuts", S.showCuts ? "1" : "0");
    var it = S.sel && itemById(S.sel);
    if (it && it.kind === "cut" && !S.showCuts && it.status !== "ask") S.sel = null;
    rebuild(); S.view0 = clampView(S.map.toView(now()) - half()); S.dirty = true;
  };
  $("zout").onclick = function () { zoomBy(1 / 1.4); };
  $("zin").onclick = function () { zoomBy(1.4); };
  $("lab").onclick = function () { location.href = "/lab?slug=" + encodeURIComponent(SLUG) + "&t=" + (video.currentTime || 0).toFixed(1); };
  $("help").onclick = function () { var b = $("helpbox"); b.hidden = !b.hidden; };
  $("process").onclick = function () { queueJob("/api/edit/process", "Notes sent to Claude"); };
  $("preview").onclick = function () { queueJob("/api/edit/preview", "Preview queued"); };
  $("render").onclick = function () {
    if (!window.confirm("Render the full video now?")) return;
    queueJob("/api/edit/render", "Render queued");
  };
  function queueJob(path, okMsg) {                       // after the saves still on their way, so the job sees them
    if (S.jobTap) return;                                // a second tap while the first waits is ignored
    S.jobTap = true; S.flight++; S.seq++;
    S.chain = S.chain.then(function () {
      return post(path, {slug: SLUG}).then(function () { say(okMsg); return load(); }, function (e) { say(e.message, true); return load(); });
    }).then(function () { S.jobTap = false; S.flight--; }, function () { S.jobTap = false; S.flight--; });
  }
  [["nsm", "start", -1], ["nsp", "start", 1], ["nem", "end", -1], ["nep", "end", 1]].forEach(function (d) {
    $(d[0]).onclick = function () {
      var id = S.sel;
      run(function () {
        var it = itemById(id);
        if (!nudgeable(it)) return null;
        var n = TL.nudge(S.st.words, it, d[1], d[2]), key = d[1] === "start" ? "start_word" : "end_word";
        if (n[key] === it[key]) return null;
        var op = {op: "set", id: id}; op[key] = n[key];
        return {ops: [op], dest: "new"};
      });
    };
  });

  /* ================= notes UI ================= */
  video.addEventListener("click", function (e) {
    if (S.mode !== "note" || !S.st || S.st.busy) return;
    var r = video.getBoundingClientRect();
    var f = BX.noteTap(e.clientX - r.left, e.clientY - r.top, r.width, r.height, video.videoWidth, video.videoHeight, video.controls);
    if (!f) return;                                    // a black bar, or the native controls strip
    startNote({t: video.currentTime || 0, word: null, target: null, x: f.x, y: f.y});
  });
  $("noteitem").onclick = function () {
    var it = S.sel && itemById(S.sel);
    if (!it) return;
    var w = S.st.words, t = it.t0 != null ? it.t0 : (it.start_word != null && w[it.start_word] ? w[it.start_word][1] : 0);
    startNote({t: t, word: it.start_word == null ? null : it.start_word, target: it.id, x: null, y: null});
  };
  function startNote(d) {
    S.noteDraft = d; $("notehead").textContent = d.target ? "Note on " + (itemById(d.target) || {}).label : "New note";
    $("notetext").value = ""; $("notebox").hidden = false; $("notetext").focus();
  }
  $("notecancel").onclick = function () { S.noteDraft = null; $("notebox").hidden = true; };
  $("noteok").onclick = function () {
    var d = S.noteDraft, text = $("notetext").value.trim();
    if (!d || !text) return;
    S.noteDraft = null; $("notebox").hidden = true;
    run(function () {
      return {ops: [{op: "note_add", t: d.t, word: d.word, target: d.target, x: d.x, y: d.y, text: text}], dest: "new",
        failed: function () { if (!S.noteDraft) { startNote(d); $("notetext").value = text; } }};   // not saved: the words go back in the box
    });
  };
  function openThread(id) { S.openNote = id; $("replytext").value = ""; $("thread").hidden = false; renderThread(); S.dirty = true; }
  function renderThread() {
    var n = noteById(S.openNote);
    if (!n) { $("thread").hidden = true; return; }
    var fl = TL.noteFlag(n), head = "Note at " + viewClock(n.t) + (n.status === "done" ? " (done)" : fl.state === "needs" ? " (waiting for you)" : fl.state === "new" ? " (Claude has not read it yet)" : "");
    if (n.target) head += " · " + (itemById(n.target) ? itemById(n.target).label : "(item removed)");
    $("threadhead").textContent = head;
    var box = $("threadlines"); box.textContent = "";
    $("leaveit").hidden = fl.state !== "needs";
    TL.threadRows(n).forEach(function (row) {            // Claude's answer sits after the lines it read, before Ed's newer ones
      var d = document.createElement("div");
      if (row.reply !== undefined) { d.className = "claude"; d.textContent = "Claude: " + row.reply; }
      else {
        var sm = document.createElement("small");
        sm.textContent = TL.shortTime(row.line.at) + " "; d.appendChild(sm); d.appendChild(document.createTextNode(row.line.text || ""));
      }
      box.appendChild(d);
    });
    TL.linkedItems(S.st.items, n.id).forEach(function (it) {   // what it made: a tap goes to it
      var d = document.createElement("div");
      d.className = "linkto"; d.textContent = "→ " + it.label;
      d.onclick = function () {
        S.openNote = null; $("thread").hidden = true; S.dirty = true;
        if (it.kind === "cut" && it.status !== "ask" && !S.showCuts) { say("That part is cut; turn on Show cuts", true); return; }
        gotoItem(it.id);
      };
      box.appendChild(d);
    });
  }
  $("threadclose").onclick = function () { S.openNote = null; $("thread").hidden = true; S.dirty = true; };
  $("replyok").onclick = function () {
    var id = S.openNote, text = $("replytext").value.trim();
    if (!id || !text) return;
    $("replytext").value = "";
    run(function () {
      return noteById(id) ? {ops: [{op: "note_reply", id: id, text: text}], dest: "new", failed: function () {
        if (S.openNote !== id) openThread(id);
        if (!$("replytext").value) $("replytext").value = text;
      }} : null;
    });
  };
  $("leaveit").onclick = function () {                   // Claude asked, Ed says leave it: the note is done (one undoable op)
    var id = S.openNote; if (!id) return;
    S.openNote = null; $("thread").hidden = true; S.dirty = true;
    run(function () { return noteById(id) ? {ops: [{op: "note_status", id: id, status: "done"}], dest: "new"} : null; });
  };
  $("notedel").onclick = function () {
    var id = S.openNote; if (!id) return;
    var n = noteById(id), plan = n ? TL.deletePlan(S.st.items, id, n.target) : null;
    var both = !!plan && plan.made.length > 0 && window.confirm("Also remove what it made?\nOK = the note and what it made. Cancel = only the note.");   // OK = both in one undoable step, Cancel = only the note
    S.openNote = null; $("thread").hidden = true; S.dirty = true;
    run(function () { return noteById(id) ? {ops: both ? plan.bothOps : [{op: "note_delete", id: id}], dest: "new"} : null; });
  };

  /* ================= text mode + item panel ================= */
  var BOXED = {text: 1, picture: 1, broll: 1};
  var FILE_KINDS = {picture: 1, broll: 1, sound: 1, music: 1, intro: 1, outro: 1};
  var VOL = {music: [-40, 0], sound: [-30, 6]};          // plan.VOL_RANGE
  var INS_WORD = {picture: "picture", broll: "clip", sound: "sound"};
  var PICK = {
    picture: {kinds: ["picture"], free: "photos", title: "Insert picture", freeLabel: "Find free picture", start: "library/photos"},
    broll: {kinds: ["video"], free: "broll", title: "Insert video", freeLabel: "Find free clip", start: "library/broll"},
    music: {kinds: ["audio"], free: "music", title: "Insert music", freeLabel: "Find free music", start: "library/music", audioFor: "music"},
    sound: {kinds: ["audio"], free: "sounds", title: "Insert effect", freeLabel: "Find free sound", start: "library/sounds", audioFor: "sound"},
    cover: {kinds: ["picture"], free: "photos", title: "Choose cover image", freeLabel: "Find free picture", start: "library/photos"},
    intro: {kinds: ["video"], title: "Change file", start: "library/intro"},
    outro: {kinds: ["video"], title: "Change file", start: "library/outro"}};
  function startText() {                                 // the words are chosen: open the panel with an empty text box
    var r = S.range;
    if (!r || S.st.busy) return;
    if (S.insDraft && (S.insDraft.busy || S.insDraft.files)) { say("Insert or cancel the new " + INS_WORD[S.insDraft.kind] + " first", true); return; }
    S.insDraft = null;
    var had = S.textDraft;                               // choosing the span again keeps what was typed; only the span changes
    S.textDraft = {a: r.a, b: r.b, t0: r.t0, t1: r.t1, exact: r.exact};
    clearRange(); S.mode = null; hint(); S.sel = null;
    if (!had) S.panelKey = null;
    refreshUI(); S.dirty = true;
    $("itemtext").focus();
  }
  function refreshPanel(it, busy) {
    var d = S.textDraft, boxed = !!it && !!BOXED[it.kind], asked = !!it && it.status === "ask" && !d, filed = !!it && !!FILE_KINDS[it.kind] && !d;
    $("itempanel").hidden = !(d || boxed || asked || filed);
    $("askq").hidden = !asked;
    if (asked) $("askqtext").textContent = "❓ " + (it.question || "Is this good?");
    var tr = d || (it && it.kind === "text");
    $("textrow").hidden = !tr;
    $("drafthead").hidden = !d;
    if (d) $("drafthead").textContent = "New text, " + fine(d.t0) + " to " + fine(d.t1);
    $("itemcancel").hidden = !d;
    $("itemsave").lastChild.textContent = d ? "Add" : "Save";
    $("itemsave").disabled = busy || S.saving; $("askok").disabled = busy || S.saving;
    var key = d ? "draft" : (it && it.kind === "text" ? it.id : null), field = $("itemtext"), val = d || !it ? "" : it.text;
    if (key !== S.panelKey) { S.panelKey = key; field.value = val; S.filled = val; }
    else if (key && BX.refillField(field.value, S.filled, val)) { field.value = val; S.filled = val; }   // typing stays unless it is untouched
    var place = boxed && !d;
    $("placerow").hidden = !place;
    $("behind").hidden = !(place && S.st.green && it.kind !== "text");
    $("behind").classList.toggle("on", !!it && it.layer === "behind");
    $("clipsound").hidden = !(place && it.kind === "broll");
    $("clipsound").classList.toggle("on", !!it && it.sound);
    $("itemfile").textContent = filed && it.file ? it.file.split("/").pop() : "";
    $("filerow").hidden = !filed;
    $("changefile").disabled = busy || S.saving || S.picking;
    var retry = filed && !!S.changePick && S.changePick.id === it.id;
    $("retryfile").hidden = !retry; $("retryfile").disabled = busy || S.saving;
    if (retry) $("itemfile").textContent = "Not saved: " + S.changePick.file.split("/").pop() + " (now " + (it.file || "").split("/").pop() + ")";
    var gone = filed && it.missing;
    $("filemiss").hidden = !gone;
    if (gone) $("filemiss").textContent = "file missing: " + it.file.split("/").pop();
    var lic = filed && it.license ? BX.licenseLine(it.license) : "";
    $("itemlicense").hidden = !lic; $("itemlicense").textContent = lic;
    var vol = filed && (it.kind === "music" || it.kind === "sound");
    $("volrow").hidden = !vol;
    if (vol) {
      $("voltext").textContent = it.vol + " dB";
      $("voldown").disabled = busy || it.vol <= VOL[it.kind][0]; $("volup").disabled = busy || it.vol >= VOL[it.kind][1];
    }
  }
  /* ================= insert: pictures, clips, music, effects ================= */
  function refreshInsert(busy) {
    var d = S.insDraft;
    $("insbar").hidden = !d;
    if (!d) return;
    var words = d.kind === "sound" ? "sound" : INS_WORD[d.kind];
    $("inshead").textContent = d.files && d.needWords ? "Too few words for " + d.files.length + " files. Mark more words, then tap " + MODE_WORD[d.kind]
      : d.files ? (d.busy ? "Saving…" : "Not saved. Tap Insert to try again (" + d.files.length + (d.files.length === 1 ? " file)" : " files)"))
      : "New " + words + ", " + fine(d.t0) + " to " + fine(d.t1) + (d.kind === "sound" ? ". Music or effect?" : ". Where?");
    var ask = !d.files, still = busy || d.busy || S.saving;
    ["ifront", "ibox"].forEach(function (id) { $(id).hidden = !(ask && d.kind !== "sound"); $(id).disabled = still; });
    $("ibehind").hidden = !(ask && d.kind !== "sound" && S.st.green); $("ibehind").disabled = still;
    ["imusic", "ieffect"].forEach(function (id) { $(id).hidden = !(ask && d.kind === "sound"); $(id).disabled = still; });
    $("iinsert").hidden = ask; $("iinsert").disabled = still;
    $("icancel").disabled = d.busy;
  }
  function startInsert(kind) {                           // the words are chosen: ask where (or music / effect), then the picker
    var r = S.range, old = S.insDraft;
    if (!r || S.st.busy) return;
    if (old && old.needWords && !old.busy && old.files && old.kind === kind) {      // too few words last time: the files stay, new words are marked
      old.a = r.a; old.b = r.b; old.t0 = r.t0; old.t1 = r.t1; old.exact = r.exact; old.needWords = false;
      clearRange(); S.mode = null; hint(); S.sel = null;
      refreshUI(); S.dirty = true;
      saveInsert(old);
      return;
    }
    if (old && (old.busy || old.files)) { say("Insert or cancel the new " + INS_WORD[old.kind] + " first", true); return; }
    var act = BX.draftOnSelect(S.textDraft, $("itemtext").value);
    if (act === "refuse") { say("Add or cancel the new text first", true); return; }
    S.textDraft = null; S.panelKey = null;
    S.insDraft = {kind: kind, opKind: kind, a: r.a, b: r.b, t0: r.t0, t1: r.t1, exact: r.exact, how: null, files: null, busy: false};
    clearRange(); S.mode = null; hint(); S.sel = null;
    refreshUI(); S.dirty = true;
  }
  function chooseWhere(how) {
    var d = S.insDraft;
    if (!d || d.busy || d.files || S.saving || S.picking || S.st.busy) return;
    if (d.kind === "sound") d.opKind = how === "music" ? "music" : "sound"; else d.how = how;
    d.busy = true; refreshUI();
    pickFiles(d.opKind).then(function (files) {
      d.busy = false;
      if (S.insDraft !== d) return;
      if (!files.length) { refreshUI(); return; }          // closed without choosing: the draft stays, tap again
      d.files = files;
      saveInsert(d);
    });
  }
  // The picker for one kind of item; always resolves with a list of container paths (empty when closed without choosing).
  function pickFiles(kind, change) {
    var o = Object.assign({}, PICK[kind], {multi: !change && (kind === "picture" || kind === "broll")});
    if (change) o.title = "Change file";
    try { video.pause(); } catch (e) { /* gone */ }             // the picker covers the page: the video does not play on behind it
    S.picking = true;
    return Picker.open(o).then(function (r) { S.picking = false; return (r || []).map(function (f) { return "/videos/" + f.path; }); },
      function () { S.picking = false; return []; });
  }
  function saveInsert(d) {
    if (d.busy || S.saving) return;
    if (d.needWords) { say("Mark at least " + d.files.length + " words, then tap " + MODE_WORD[d.kind] + " again", true); return; }
    var how = d.how;
    var ops = BX.insertOps({kind: d.opKind, a: d.a, b: d.b, t0: d.t0, t1: d.t1, exact: d.exact, box: how === "box" ? BX.quick(d.opKind, "right") : null,
      layer: how === "behind" ? "behind" : "front"}, d.files, S.st.words, S.st.duration);
    if (!ops) {                                          // too few words: the picked files stay on the draft, new words can be marked
      d.needWords = true;
      say("Mark at least " + d.files.length + " words for " + d.files.length + " files, then tap " + MODE_WORD[d.kind] + " again", true);
      refreshUI(); return;
    }
    d.busy = true;
    saving(run(function () {
      if (d.tried && BX.alreadyIn(S.st.items, ops)) {    // the reply of an earlier try was lost, but the save went through: not inserted twice
        d.busy = false; S.insDraft = null; say("Saved"); refreshUI(); S.dirty = true;
        return null;
      }
      return {ops: ops, dest: "new", failed: function (e) { d.busy = false; d.tried = !e || !e.status || e.status >= 500; refreshUI(); },     // not saved: the files stay for another try
        after: function (r) {
          d.busy = false;
          if (S.insDraft !== d) return;
          S.insDraft = null;
          S.sel = (r.results[0] || {}).id || null;        // in a box: its handles show at once
          showSel(); refreshUI(); S.dirty = true;
        }};
    }));
  }
  [["ifront", "front"], ["ibox", "box"], ["ibehind", "behind"], ["imusic", "music"], ["ieffect", "effect"]].forEach(function (b) {
    $(b[0]).onclick = function () { chooseWhere(b[1]); };
  });
  $("iinsert").onclick = function () { var d = S.insDraft; if (d && d.files && !d.busy) saveInsert(d); };
  $("icancel").onclick = function () { if (S.insDraft && !S.insDraft.busy) { S.insDraft = null; refreshUI(); S.dirty = true; } };
  $("changefile").onclick = function () {
    var it = S.sel && itemById(S.sel);
    if (!it || !FILE_KINDS[it.kind] || S.saving || S.picking || S.st.busy) return;
    var id = it.id;
    refreshUI();
    pickFiles(it.kind, true).then(function (files) {
      if (files.length) { S.changePick = {id: id, file: files[0]}; saveChange(); }
      refreshUI();
    });
  };
  // The picked file stays until it is saved: a failed save leaves "Save file again" on the panel.
  function saveChange() {
    var c = S.changePick;
    if (!c || S.saving) return;
    saving(run(function () {
      var it = itemById(c.id);
      if (!it || it.file === c.file) { if (S.changePick === c) S.changePick = null; return null; }     // gone, or saved already (a lost reply)
      return {ops: [{op: "set_params", id: c.id, params: {file: c.file}}], dest: "new",
        after: function () { if (S.changePick === c) S.changePick = null; refreshUI(); },
        failed: function () { refreshUI(); }};
    }));
  }
  $("retryfile").onclick = saveChange;
  function stepVol(dir) {                                // worked out when its turn comes, from the volume then (quick taps add up)
    var id = S.sel;
    if (!id) return;
    run(function () {
      var it = itemById(id), v = it && VOL[it.kind] ? BX.stepVol(VOL[it.kind], it.vol, dir) : null;
      return v === null ? null : {ops: [{op: "set_params", id: id, params: {vol: v}}], dest: "new"};
    });
  }
  $("voldown").onclick = function () { stepVol(-1); };
  $("volup").onclick = function () { stepVol(1); };
  function saving(p) {                                   // one save at a time: a second tap waits for the first to settle
    S.saving = true; refreshUI();
    return p.then(function () { S.saving = false; refreshUI(); });
  }
  function setParams(params) { setParamsFor(S.sel, params); }
  function setParamsFor(id, params) {
    run(function () { return itemById(id) ? {ops: [{op: "set_params", id: id, params: params}], dest: "new"} : null; });
  }
  $("itemsave").onclick = function () {
    if (S.saving) return;
    var text = $("itemtext").value, d = S.textDraft, id = S.sel;
    if (d) {
      var op = {op: "add", kind: "text", start_word: d.a, end_word: d.b, params: {text: text}};
      if (d.exact) { op.t0 = d.t0; op.t1 = d.t1; }
      saving(run(function () {
        if (d.tried && BX.alreadyIn(S.st.items, [op])) {   // a lost reply after a good save: the text is there already
          if (S.textDraft === d) { S.textDraft = null; S.panelKey = null; say("Saved"); refreshUI(); S.dirty = true; }
          return null;
        }
        return {ops: [op], dest: "new", failed: function (e) { d.tried = !e || !e.status || e.status >= 500; }, after: function (r) {
          if (S.textDraft !== d) return;                 // cancelled or changed meanwhile
          S.textDraft = null; S.panelKey = null;
          S.sel = (r.results[0] || {}).id || null;
          showSel(); refreshUI(); S.dirty = true;
        }};
      }));
    } else if (id) {
      saving(run(function () {
        return itemById(id) ? {ops: [{op: "set_params", id: id, params: {text: text}}], dest: "new", after: function () {
          if (S.panelKey === id && $("itemtext").value === text) S.filled = text;   // what was typed meanwhile is never overwritten
          refreshUI();
        }} : null;
      }));
    }
  };
  $("itemcancel").onclick = function () { S.textDraft = null; S.panelKey = null; refreshUI(); };
  [["qleft", "left"], ["qright", "right"], ["qfull", "full"], ["qlower", "lower"], ["qtop", "top"]].forEach(function (q) {
    $(q[0]).onclick = function () { var it = S.sel && itemById(S.sel); if (it) setParams({box: BX.quick(it.kind, q[1])}); };
  });
  $("behind").onclick = function () { var it = S.sel && itemById(S.sel); if (it) setParams({layer: it.layer === "behind" ? "front" : "behind"}); };
  $("clipsound").onclick = function () { var it = S.sel && itemById(S.sel); if (it) setParams({sound: !it.sound}); };
  $("askok").onclick = function () {
    if (S.saving) return;
    var id = S.sel, typed = $("itemtext").value;
    saving(run(function () {
      var it = itemById(id);
      return it ? {ops: [BX.answerOp(it, S.panelKey === id ? typed : null)], dest: "new", after: function () {
        if (S.panelKey === id && $("itemtext").value === typed) S.filled = typed;
        refreshUI();
      }} : null;
    }));
  };
  /* ================= cover image: cover art for the finished file ================= */
  function refreshCover(busy) {
    var c = S.st && S.st.cover, pic = $("coverpic"), src = "";
    $("cover").classList.toggle("on", !$("coverbox").hidden);
    $("covertext").className = c && c.missing ? "bad" : "";
    $("covertext").textContent = !c ? "None yet. It goes into the video file when you Render and never shows while the video plays."
      : c.missing ? "file missing: " + c.file.split("/").pop() + ". Choose another picture."
      : c.file ? c.file.split("/").pop() : "The frame at " + viewClock(c.t) + ". Your text and pictures on it are added when you Render.";
    if (c && !c.missing) src = "/api/edit/cover?" + new URLSearchParams({slug: SLUG, v: c.file ? c.file + "|" + (c.ver || "") : "t" + c.t});
    if (pic.getAttribute("data-src") !== src) {
      pic.setAttribute("data-src", src); pic.hidden = true;
      if (src) pic.src = src; else pic.removeAttribute("src");
    }
    var still = busy || S.saving || S.picking;
    $("coverframe").disabled = $("coverfile").disabled = still; $("coveroff").disabled = still || !c;
  }
  $("coverpic").onload = function () { this.hidden = false; };
  $("coverpic").onerror = function () { this.hidden = true; };
  function setCover(v) {
    saving(run(function () { return {ops: [{op: "cover_set", cover: v}], dest: "new"}; }));
  }
  $("cover").onclick = function () {
    var b = $("coverbox"); b.hidden = !b.hidden; refreshUI();
    if (!b.hidden) b.scrollIntoView({block: "nearest"});
  };
  $("coverclose").onclick = function () { $("coverbox").hidden = true; refreshUI(); };
  $("coverframe").onclick = function () { if (!S.saving && S.st) setCover({t: Math.max(0, Math.min(S.st.duration, now()))}); };
  $("coverfile").onclick = function () {
    if (S.saving || S.picking || !S.st || S.st.busy) return;
    var p = pickFiles("cover"); refreshUI();
    p.then(function (files) { if (files.length) setCover({file: files[0]}); refreshUI(); });
  };
  $("coveroff").onclick = function () { if (!S.saving) setCover(null); };
  function soundRefused() {                              // a phone allows sound only after a tap
    if (!S.soundSaid) { S.soundSaid = true; say("Tap Play again to hear the music"); }
  }
  SND.init({video: video, slug: SLUG, onRefused: soundRefused});
  OV.init({wrap: $("stage"), video: video, slug: SLUG, onRefused: soundRefused, onSelect: function () { /* a tap on the selected box keeps it selected */ },
    onChange: function (id, box) {
      return run(function () { return itemById(id) ? {ops: [{op: "set_params", id: id, params: {box: box}}], dest: "new"} : null; });
    }});

  LP.init(video, function () { OV.sync(); SND.sync(); });

  /* ================= start ================= */
  ["seeked", "play", "pause", "timeupdate", "loadedmetadata"].forEach(function (n) { video.addEventListener(n, function () { S.dirty = true; }); });
  if (!SLUG) say("No video chosen (missing ?slug=)", true);
  else load();
  requestAnimationFrame(tick);
})();
