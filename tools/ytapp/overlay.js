/* The layer drawn over the video in the editor page: text, pictures and clip boxes, with a draggable box for the selected one.
   Browser only: window.OV = {init(opts), update(state, t), select(id|null), editing(bool)}.
   opts = {wrap (the stage), video, slug, onChange(id, box), onSelect(id), onRefused()}. onChange fires once, on finger up (it may return a promise).
   Clips play in their box, muted unless the item has clip sound, looping, following the main video (liveplay.js, boxes.js): at most two
   clip elements, made when a clip is near its time and released after; a clip without an element (or one the browser cannot play) shows its thumbnail.
   OV.sync() re-checks play / pause after a main video event; OV.gesture() lets a refused clip sound start (inside the Play tap).
   Box maths is in boxes.js (window.BX); nothing here builds markup from data. */
window.OV = (function () {
  "use strict";
  var CORNERS = ["nw", "ne", "sw", "se"], HANDLE = 44, SNAP = 0.02;
  var O = {o: null, layer: null, els: {}, sel: null, on: true, rect: null, state: null, t: 0, drag: null, hold: null, clips: {}, pre: {}};

  function init(opts) {
    O.o = opts;
    O.layer = opts.wrap.querySelector("#layer");
    ["loadedmetadata", "resize"].forEach(function (n) { opts.video.addEventListener(n, redraw); });
    window.addEventListener("resize", redraw);
    if (window.ResizeObserver) new ResizeObserver(redraw).observe(opts.video);
    opts.video.addEventListener("play", function () {          // the video's own play: a refused clip sound may try again
      Object.keys(O.clips).forEach(function (id) { O.clips[id].refused = false; });
      syncNow();
    });
    O.layer.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  }
  function redraw() { if (O.state) update(O.state, O.t); }

  function place() {                                   // the layer sits exactly on the picture, not on the black bars
    var v = O.o.video, r = BX.contentRect(v.clientWidth || 1, v.clientHeight || 1, v.videoWidth, v.videoHeight);
    O.rect = r;
    var s = O.layer.style;
    s.left = r.x + "px"; s.top = r.y + "px"; s.width = r.w + "px"; s.height = r.h + "px";
  }

  // the item's own file, with the file name in the address so a changed file is fetched again
  function mediaUrl(it) { return "/api/edit/media?" + new URLSearchParams({slug: O.o.slug, item: it.id, v: it.ver || it.file || ""}).toString(); }
  function thumbUrl(file) {
    var rel = String(file || "");
    rel = rel.indexOf("/videos/") === 0 ? rel.slice(8) : "library/" + rel;
    return "/api/media/thumb?path=" + encodeURIComponent(rel);
  }

  // A clip shows its playing element when it has one, else its thumbnail (more than two clips at once, or a format this browser cannot play).
  function paintClip(it, rec) {
    var c = O.clips[it.id], live = !!c && !c.bad && !it.missing;
    if (live) {
      if (c.el.parentNode !== rec.inner) rec.inner.insertBefore(c.el, rec.inner.firstChild);
    } else if (c && c.el.parentNode === rec.inner) rec.inner.removeChild(c.el);
    var want = !live && !it.missing && !!it.file;
    if (want && !rec.thumb) {
      rec.thumb = document.createElement("img"); rec.thumb.alt = ""; rec.thumb.draggable = false;
      rec.thumb.addEventListener("error", function () { rec.thumb.hidden = true; });
      rec.inner.insertBefore(rec.thumb, rec.inner.firstChild);
    }
    if (rec.thumb) {
      var u = want ? thumbUrl(it.file) : "";
      if (want && rec.thumbSrc !== u) { rec.thumbSrc = u; rec.thumb.hidden = false; rec.thumb.src = u; }
      if (!want) rec.thumb.hidden = true;
    }
    rec.el.classList.toggle("live", live);
  }

  function boxed(it) { return !!it && (it.kind === "text" || it.kind === "picture" || it.kind === "broll"); }
  function selItem() {
    var a = O.state ? O.state.items : [];
    for (var i = 0; i < a.length; i++) if (a[i].id === O.sel) return a[i];
    return null;
  }
  function controls() {                                // the native strip would steal the drag, so it is off while a box is selected
    var off = boxed(selItem());
    if (O.o.video.controls === off) O.o.video.controls = !off;
  }

  function boxOf(it) {
    if (O.drag && O.drag.id === it.id) return O.drag.box;
    if (O.hold && O.hold.id === it.id) return BX.sameBox(O.hold.box, it.box) ? (O.hold = null, BX.itemBox(it)) : O.hold.box;
    return BX.itemBox(it);
  }

  function make(it) {
    var el = document.createElement("div"), inner = document.createElement("div");
    el.className = "ovitem ov" + it.kind; inner.className = "ovin";
    el.appendChild(inner);
    var tag = document.createElement("span"); tag.className = "ovtag"; el.appendChild(tag);
    var rec = {el: el, inner: inner, tag: tag, img: null, span: null, handles: null, thumb: null, miss: null};
    if (it.kind === "text") { rec.span = document.createElement("span"); inner.appendChild(rec.span); }
    else if (it.kind === "picture") { rec.img = document.createElement("img"); rec.img.alt = ""; rec.img.draggable = false; inner.appendChild(rec.img); }
    if (it.kind === "picture" || it.kind === "broll") {
      rec.miss = document.createElement("span"); rec.miss.className = "ovmiss"; rec.miss.textContent = "file missing"; rec.miss.hidden = true;
      inner.appendChild(rec.miss);
    }
    el.addEventListener("pointerdown", function (e) { down(e, it.id, "move"); });
    return rec;
  }

  function handles(rec, id, on) {
    if (on && !rec.handles) {
      rec.handles = CORNERS.map(function (c) {
        var h = document.createElement("div");
        h.className = "ovh ovh-" + c;
        h.style.width = h.style.height = HANDLE + "px"; h.dataset.c = c;
        h.addEventListener("pointerdown", function (e) { down(e, id, c); });
        rec.el.appendChild(h);
        return h;
      });
    } else if (!on && rec.handles) {
      rec.handles.forEach(function (h) { rec.el.removeChild(h); });
      rec.handles = null;
    }
  }

  function paint(it, rec, sel) {
    var b = boxOf(it), s = rec.el.style, W = (O.state.out_size || [1920, 1080])[0], H = (O.state.out_size || [1920, 1080])[1];
    s.left = b.x * 100 + "%"; s.top = b.y * 100 + "%"; s.width = b.w * 100 + "%"; s.height = b.h * 100 + "%";
    var behind = it.layer === "behind";
    s.opacity = behind ? "0.5" : "1";
    rec.el.classList.toggle("ask", it.status === "ask");
    rec.el.classList.toggle("sel", sel);
    s.pointerEvents = sel ? "auto" : "none"; s.touchAction = sel ? "none" : "";
    var tag = [];
    if (it.status === "ask") tag.push("❓");
    if (behind) tag.push("behind you");
    if (it.kind === "broll") tag.unshift(it.label || "clip");
    var tt = tag.join(" ");
    if (rec.tag.textContent !== tt) rec.tag.textContent = tt;
    if (it.kind === "text") {
      if (rec.span.textContent !== it.text) rec.span.textContent = it.text;
      rec.inner.style.fontSize = BX.textSize(it.text || " ", b, W, H) * O.rect.w / W + "px";
    } else if (rec.img) {
      var src = mediaUrl(it);
      if (rec.src !== src) { rec.src = src; rec.img.src = src; }
      rec.img.hidden = !!it.missing;
    }
    if (rec.miss) rec.miss.hidden = !it.missing;
    if (it.kind === "broll") paintClip(it, rec);
    handles(rec, it.id, sel);
    if (rec.handles) {                                  // a small side: the touch areas move outward so the middle can still be dragged; the dot stays on the corner
      var off = BX.handleOffset(b.w * O.rect.w, b.h * O.rect.h), key = off.x + "," + off.y;
      if (rec.pad !== key) {
        rec.pad = key;
        rec.handles.forEach(function (h) {
          var c = h.dataset.c, west = c === "nw" || c === "sw", north = c === "nw" || c === "ne";
          var ox = -(HANDLE / 2 + off.x) + "px", oy = -(HANDLE / 2 + off.y) + "px";
          h.style.left = west ? ox : ""; h.style.right = west ? "" : ox;
          h.style.top = north ? oy : ""; h.style.bottom = north ? "" : oy;
          h.style.setProperty("--dx", (west ? off.x : -off.x) + "px"); h.style.setProperty("--dy", (north ? off.y : -off.y) + "px");
        });
      }
    }
  }

  function update(state, t) {
    O.state = state; O.t = t;
    place();
    syncClips(state, t);                               // elements first: the boxes below pick them up
    preload(state, t);
    if (O.drag && !BX.keepDrag(O.drag.id, O.sel, !!selItem(), state.busy, O.on, !!O.els[O.drag.id])) abort();    // another box is selected, the item is gone, or editing stopped
    var act = BX.activeAt(state.items, t, state.green), keep = {}, prev = null, dragId = O.drag && O.drag.id;
    act.forEach(function (it) {
      keep[it.id] = 1;
      var rec = O.els[it.id];
      if (!rec || rec.kind !== it.kind) {
        if (rec) O.layer.removeChild(rec.el);
        rec = O.els[it.id] = make(it); rec.kind = it.kind;
      }
      paint(it, rec, it.id === O.sel && O.on && !state.busy);
      if (it.id === dragId) return;                    // the element under the finger is never moved in the DOM
      var want = prev ? prev.nextSibling : O.layer.firstChild;      // keep the render order without rebuilding
      if (rec.el !== want) O.layer.insertBefore(rec.el, want);
      prev = rec.el;
    });
    if (dragId && !keep[dragId]) {                     // its time ended while it is held: it stays until the finger lifts
      var di = selItem();
      if (di && O.els[dragId]) { keep[dragId] = 1; paint(di, O.els[dragId], true); }
    }
    Object.keys(O.els).forEach(function (id) {
      if (!keep[id]) { O.layer.removeChild(O.els[id].el); delete O.els[id]; }
    });
    controls();
  }

  /* ---- clips: made near their time, released after, following the main video ---- */
  function itemOf(state, id) {
    for (var i = 0; i < state.items.length; i++) if (state.items[i].id === id) return state.items[i];
    return null;
  }
  function dropClip(id) {
    var c = O.clips[id];
    if (c) { LP.release(c.el); delete O.clips[id]; }
  }
  function makeClip(it) {
    var el = document.createElement("video"), c = {el: el, file: it.file, bad: false, pending: false, refused: false};
    el.muted = true; el.loop = true; el.controls = false; el.draggable = false; el.preload = "auto";
    el.setAttribute("muted", ""); el.setAttribute("playsinline", ""); el.setAttribute("disablepictureinpicture", "");
    el.playsInline = true;
    el.addEventListener("error", function () { c.bad = true; redraw(); });     // a format this browser cannot play: the thumbnail stays
    el.src = mediaUrl(it);
    return c;
  }
  function syncClips(state, t) {
    var due = BX.dueMedia(state.items, t, {kept: state.kept}).clips, keep = {};
    due.forEach(function (id) { keep[id] = 1; });
    Object.keys(O.clips).forEach(function (id) {
      var it = itemOf(state, id);
      if (!keep[id] || !it || it.file !== O.clips[id].file) dropClip(id);
    });
    var vs = LP.state(), play = BX.shouldPlay(vs), tOut = BX.outTime(state.kept, t);
    due.forEach(function (id) {
      var it = itemOf(state, id), c = O.clips[id] || (O.clips[id] = makeClip(it));
      if (c.bad) return;
      var off = tOut - BX.outSpan(state.kept, it).o0;
      LP.sync(c, {time: BX.loopTime(off, c.el.duration), play: play && off >= 0, rate: vs.rate, volume: 1, muted: !it.sound}, O.o.onRefused);
    });
  }
  // Pictures that come on within the lead are fetched ahead (a still cached answer shows at once).
  function preload(state, t) {
    var due = BX.duePictures(state.items, t, {kept: state.kept}), keep = {};
    due.forEach(function (id) {
      keep[id] = 1;
      var it = itemOf(state, id), u = mediaUrl(it);
      if (O.pre[id] && O.pre[id].u === u) return;
      var img = new Image();
      img.src = u;
      O.pre[id] = {u: u, img: img};
    });
    Object.keys(O.pre).forEach(function (id) { if (!keep[id]) delete O.pre[id]; });
  }
  function syncNow() { if (O.state) update(O.state, O.o.video.currentTime || 0); }
  function gesture() {
    Object.keys(O.clips).forEach(function (id) { O.clips[id].refused = false; });
    syncNow();
  }

  function select(id) { O.sel = id; controls(); redraw(); }
  function editing(on) { O.on = !!on; redraw(); }

  /* ---- finger: move the box, or resize it from a corner ---- */
  function others(id) {
    return BX.activeAt(O.state.items, O.t, O.state.green).filter(function (i) { return i.id !== id; }).map(BX.itemBox);
  }
  function down(e, id, handle) {
    if (O.drag || !O.state || id !== O.sel || !O.on || O.state.busy) return;
    var it = selItem();
    if (!it) return;
    e.preventDefault(); e.stopPropagation();
    O.o.video.pause();                                  // the picture stands still while a box is held
    var target = e.currentTarget, b = boxOf(it);
    O.drag = {id: id, handle: handle, x0: e.clientX, y0: e.clientY, box0: b, box: b, pid: e.pointerId, moved: false, others: others(id)};
    try { target.setPointerCapture(e.pointerId); } catch (x) { /* not capturable */ }
    window.addEventListener("pointermove", move);       // on the window: the element may be removed or moved meanwhile
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", cancel);
  }
  function move(e) {
    var d = O.drag;
    if (!d || e.pointerId !== d.pid) return;
    e.preventDefault();
    if (!d.moved) {
      if (!BX.dragStarted(e.clientX - d.x0, e.clientY - d.y0)) return;
      d.moved = true; d.x0 = e.clientX; d.y0 = e.clientY;   // start from here so the box does not jump
    }
    d.box = BX.snap(BX.drag(d.box0, d.handle, (e.clientX - d.x0) / O.rect.w, (e.clientY - d.y0) / O.rect.h), d.handle, d.others, SNAP);
    redraw();
  }
  function release() {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", cancel);
    O.drag = null;
  }
  function abort() { if (O.drag) release(); }           // nothing is saved
  function cancel(e) {
    var d = O.drag;
    if (!d || e.pointerId !== d.pid) return;
    release(); redraw();
  }
  function up(e) {
    var d = O.drag;
    if (!d || e.pointerId !== d.pid) return;
    release();
    if (!d.moved) { if (O.o.onSelect) O.o.onSelect(d.id); redraw(); return; }
    var box = {x: r4(d.box.x), y: r4(d.box.y), w: r4(d.box.w), h: r4(d.box.h)};
    if (BX.sameBox(box, d.box0, 0.0005)) { redraw(); return; }       // dropped where it was: nothing to save
    var hold = O.hold = {id: d.id, box: box};          // stay where it was dropped until the saved state arrives
    var clear = function () { if (O.hold === hold) { O.hold = null; redraw(); } };
    var res = O.o.onChange ? O.o.onChange(d.id, box) : null;
    if (res && res.then) res.then(clear, clear); else clear();
    redraw();
  }
  function r4(v) { return Math.round(v * 10000) / 10000; }

  return {init: init, update: update, select: select, editing: editing, sync: syncNow, gesture: gesture};
})();
