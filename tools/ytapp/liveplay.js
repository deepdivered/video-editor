/* Live clips and sound in the editor page. The main video is the clock: pause, seek, buffering ("waiting"), playback rate and a hidden
   page stop or follow every clip and audio element. Elements exist only near their time and are released after (src removed).
   Decisions are pure and live in boxes.js (BX.dueMedia, loopTime, fixTime, audioVolume, shouldPlay); this file only touches the DOM.
   Browser only: window.LP = {init(video, onChange), state(), sync(rec, want, onRefused), release(el)},
   window.SND = {init({video, slug, onRefused}), update(state, t), sync(), gesture(), count()}. */
window.LP = (function () {
  "use strict";
  var L = {video: null, waiting: false, onChange: null, jump: 0}, FIX_EVERY = 2000;      // a drift correction at most every 2 s while playing

  function state() {
    var v = L.video;
    return {paused: !v || v.paused || v.ended, waiting: L.waiting, hidden: !!document.hidden, seeking: !!(v && v.seeking), rate: (v && v.playbackRate) || 1};
  }
  function init(video, onChange) {
    L.video = video; L.onChange = onChange;
    function changed() { if (L.onChange) L.onChange(); }
    video.addEventListener("waiting", function () { L.waiting = true; changed(); });
    ["playing", "pause", "emptied", "ended"].forEach(function (n) { video.addEventListener(n, function () { L.waiting = false; changed(); }); });
    ["play", "seeking", "seeked", "ratechange"].forEach(function (n) {
      video.addEventListener(n, function () { if (n !== "ratechange") L.jump++; changed(); });      // a jump in the main video: followed at once
    });
    document.addEventListener("visibilitychange", changed);
  }

  function start(rec, onRefused) {
    var p;
    rec.pending = true;
    try { p = rec.el.play(); } catch (e) { p = null; }
    if (p && p.then) {
      p.then(function () { rec.pending = false; }, function (e) {
        rec.pending = false;                                   // an interrupted play (AbortError) or a bad file: nothing to say
        if (e && e.name === "NotAllowedError") { rec.refused = true; if (onRefused && !rec.el.muted) onRefused(); }
      });
    } else rec.pending = false;
  }

  // rec = {el, pending, refused}; want = {time, play, rate, volume, muted}
  function sync(rec, want, onRefused) {
    var el = rec.el;
    try { if (el.playbackRate !== want.rate) el.playbackRate = want.rate; } catch (e) { /* a rate the element cannot do */ }
    if (el.muted !== !!want.muted) el.muted = !!want.muted;
    if (!want.muted && el.volume !== want.volume) el.volume = want.volume;
    if (!el.seeking) {
      var fix = BX.fixTime(el.currentTime || 0, want.time, want.play, el.duration);
      var now = Date.now(), calm = want.play && !el.paused && rec.fixAt != null && rec.fixJump === L.jump && now - rec.fixAt < FIX_EVERY;
      if (fix !== null && !calm) {
        rec.fixAt = now; rec.fixJump = L.jump;
        try { el.currentTime = fix; } catch (e) { /* not seekable yet */ }
      }
    }
    if (want.play) { if (el.paused && !rec.pending && !rec.refused) start(rec, onRefused); }
    else if (!el.paused) el.pause();
  }

  function release(el) {
    try { el.pause(); } catch (e) { /* gone */ }
    el.removeAttribute("src");
    try { el.load(); } catch (e) { /* gone */ }
    if (el.parentNode) el.parentNode.removeChild(el);
  }

  return {init: init, state: state, sync: sync, release: release};
})();

window.SND = (function () {
  "use strict";
  var A = {o: null, recs: {}, ended: {}, lens: {}, last: null, speech: null, speechFor: null};

  function init(o) {
    A.o = o;
    if (o.video && o.video.addEventListener) o.video.addEventListener("play", function () {      // the video's own play: a refused element may try again
      Object.keys(A.recs).forEach(function (id) { A.recs[id].refused = false; });
      sync();
    });
  }
  function url(it) { return "/api/edit/media?" + new URLSearchParams({slug: A.o.slug, item: it.id, v: it.ver || it.file}).toString(); }
  function itemOf(state, id) {
    for (var i = 0; i < state.items.length; i++) if (state.items[i].id === id) return state.items[i];
    return null;
  }
  function drop(id) {
    var r = A.recs[id];
    if (r) { LP.release(r.el); delete A.recs[id]; }
  }
  function make(it) {
    var el = new Audio(), rec = {el: el, file: it.file, kind: it.kind, id: it.id, pending: false, refused: false, bad: false};
    el.preload = "auto";
    el.loop = it.kind === "music";                              // music plays again from its start when it runs out, as in the render
    el.addEventListener("ended", function () { if (rec.kind === "sound") A.ended[rec.id] = true; });
    el.addEventListener("error", function () { rec.bad = true; });
    el.src = url(it);
    A.recs[it.id] = rec;
    return rec;
  }

  function update(state, t) {
    A.last = {st: state, t: t};
    if (A.speechFor !== state) { A.speech = BX.speechOut(state.words, state.kept); A.speechFor = state; }
    var tOut = BX.outTime(state.kept, t);
    Object.keys(A.ended).forEach(function (id) {                // played again once the playhead goes back before it
      var it = itemOf(state, id);
      if (!it) { delete A.ended[id]; delete A.lens[id]; return; }
      var o0 = BX.outSpan(state.kept, it).o0, len = A.lens[id];
      // replayed from its own word or seeked into: played again (a known length: clear unless the playhead is in its last 0.35 s)
      if (len > 0 ? tOut < o0 + len - 0.35 : tOut < o0) { delete A.ended[id]; delete A.lens[id]; }
    });
    Object.keys(A.recs).forEach(function (id) {                 // the file was changed: a fresh element
      var it = itemOf(state, id);
      if (!it || it.file !== A.recs[id].file) { drop(id); delete A.ended[id]; delete A.lens[id]; }
    });
    var due = BX.dueMedia(state.items, t, {kept: state.kept, ended: A.ended, lens: A.lens}).audio, keep = {};
    due.forEach(function (id) { keep[id] = 1; });
    Object.keys(A.recs).forEach(function (id) { if (!keep[id]) drop(id); });
    var vs = LP.state(), play = BX.shouldPlay(vs);
    due.forEach(function (id) {
      var it = itemOf(state, id), rec = A.recs[id] || make(it);
      if (rec.bad) return;
      var sp = BX.outSpan(state.kept, it), off = tOut - sp.o0, dur = rec.el.duration;
      if (it.kind === "sound" && dur > 0 && isFinite(dur)) {
        A.lens[id] = dur;
        if (off >= dur) { A.ended[id] = true; drop(id); return; }       // it has played out (a seek past it, or it ran on)
      }
      LP.sync(rec, {time: it.kind === "music" ? BX.loopTime(off, dur) : Math.max(0, off), play: play && off >= 0, rate: vs.rate,
        volume: BX.audioVolume(it.kind, it.vol, Math.max(0, off), sp.len, tOut, A.speech), muted: false}, A.o.onRefused);
    });
  }
  function sync() { if (A.last) update(A.last.st, A.o.video.currentTime || 0); }
  // inside the Play tap: elements the browser refused may start now
  function gesture() {
    Object.keys(A.recs).forEach(function (id) { A.recs[id].refused = false; });
    sync();
  }
  function count() { return Object.keys(A.recs).length; }

  return {init: init, update: update, sync: sync, gesture: gesture, count: count};
})();
