/* Media picker: a full-screen file chooser. It knows nothing about the page that opens it.
   Picker.open({kinds:["picture","video","audio"], multi:true, start:"library/photos", free:"photos"|"broll"|"sounds"|"music"|null, title, freeLabel,
     audioFor:"music"|"sound" (what an uploaded audio file is for; default from the folder shown)})
     -> Promise<[{path, kind, name, license}] | null>   (null = closed without choosing; files come in the order tapped)
   Browser: window.Picker. Node: module.exports (pure helpers toggle and crumbs, for tests). */
(function (root) {
  "use strict";

  // ---- pure helpers ----
  function toggle(list, path) {
    var i = list.indexOf(path);
    if (i < 0) return list.concat([path]);
    return list.slice(0, i).concat(list.slice(i + 1));
  }

  // "library/music/a b" -> [{name:"Videos", dir:""}, {name:"library", dir:"library"}, ...]
  function crumbs(dir) {
    var out = [{name: "Videos", dir: ""}], acc = [];
    String(dir || "").split("/").forEach(function (p) {
      if (!p) return;
      acc.push(p);
      out.push({name: p, dir: acc.join("/")});
    });
    return out;
  }

  var START = {picture: "library/photos", video: "library/broll", audio: "library/music"};
  function startDir(opts) {
    if (opts.start) return opts.start;
    return START[(opts.kinds || [])[0]] || "library";
  }
  function memoryKey(opts) {
    var s = opts.start ? String(opts.start).split("/").filter(Boolean).pop() : (opts.kinds || [])[0];
    return "ytpicker_" + (s || "files");
  }
  // forWhat: "sound" (an effect, library/sounds) or "music" for an audio file; none = by the folder being shown
  function uploadKind(name, dir, forWhat) {
    var m = /\.([a-z0-9]+)$/i.exec(name || "");
    var e = m ? "." + m[1].toLowerCase() : "";
    if ([".png", ".jpg", ".jpeg", ".webp", ".gif"].indexOf(e) >= 0) return {kind: "picture", up: "picture"};
    if ([".mp4", ".mkv", ".m4v", ".mov", ".webm", ".avi", ".mts"].indexOf(e) >= 0) return {kind: "video", up: "video"};
    if ([".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus"].indexOf(e) >= 0)
      return {kind: "audio", up: forWhat === "sound" || forWhat === "music" ? forWhat : audioFor(dir)};
    return null;
  }
  function audioFor(dir) { return /(^|\/)sounds(\/|$)/.test(dir || "") ? "sound" : "music"; }

  // The label of the free tab fits what is looked for.
  var FREE_LABEL = {photos: "Find free picture", broll: "Find free clip", sounds: "Find free sound", music: "Find free music"};
  function freeLabel(free) { return FREE_LABEL[free] || "Find free media"; }

  // popWaitMs: how long a closing picker waits for the popstate of its own history.back() before it gives up and resolves anyway;
  // expectPop: until then, a popstate that arrives is that one (not the Back button of a picker opened since).
  var Picker = {retryMs: 1500, popWaitMs: 500, expectPop: 0, toggle: toggle, crumbs: crumbs, startDir: startDir, memoryKey: memoryKey,
    uploadKind: uploadKind, audioFor: audioFor, freeLabel: freeLabel};

  // ---- the page part ----
  if (typeof document !== "undefined") Picker.open = function (opts) {
    opts = opts || {};
    var kinds = opts.kinds && opts.kinds.length ? opts.kinds : ["picture", "video", "audio"];
    var multi = opts.multi !== false;
    var mem = memoryKey(opts);
    var dir = startDir(opts);
    try { dir = (window.localStorage && window.localStorage.getItem(mem)) || dir; } catch (e) { /* private mode */ }
    var state = {tab: "files", sort: "new", q: "", sel: [], meta: {}, busy: false, upFor: opts.audioFor === "music" || opts.audioFor === "sound" ? opts.audioFor : null};

    function el(tag, cls, text, kids) {
      var e = document.createElement(tag);
      if (cls) e.className = cls;
      if (text != null) e.textContent = text;
      (kids || []).forEach(function (k) { e.appendChild(k); });
      return e;
    }
    function clear(e) { while (e.firstChild) e.removeChild(e.firstChild); }

    var box = el("div", "pk");
    var bar = el("div", "pk-bar");
    var closeB = el("button", "pk-x", "");
    closeB.setAttribute("aria-label", "Close");
    var title = el("b", "pk-title", opts.title || "Pick files");
    var upB = el("button", "pk-up", "Upload");
    var fileIn = el("input");
    fileIn.type = "file"; fileIn.multiple = true; fileIn.hidden = true;
    var selB = el("button", "pk-go", "Select (0)");
    bar.appendChild(closeB); bar.appendChild(title); bar.appendChild(upB); bar.appendChild(selB); bar.appendChild(fileIn);
    var tabs = el("div", "pk-tabs");
    var tabFiles = el("button", "pk-tab on", "My files");
    var tabFree = el("button", "pk-tab", opts.freeLabel || freeLabel(opts.free));
    tabs.appendChild(tabFiles);
    if (opts.free) tabs.appendChild(tabFree);
    var tools = el("div", "pk-tools");
    var search = el("input", "pk-search");
    search.type = "search"; search.placeholder = "Search"; search.setAttribute("enterkeyhint", "search");
    var sortNew = el("button", "pk-sort on", "Newest");
    var sortName = el("button", "pk-sort", "Name");
    tools.appendChild(search); tools.appendChild(sortNew); tools.appendChild(sortName);
    // what an uploaded sound file is for: an effect goes to library/sounds, music to library/music
    var upFor = el("div", "pk-upfor"), upMusic = el("button", "pk-sort", "Music"), upEffect = el("button", "pk-sort", "Effect");
    upFor.appendChild(el("span", "pk-uplabel", "Upload sound as")); upFor.appendChild(upMusic); upFor.appendChild(upEffect);
    upFor.hidden = kinds.indexOf("audio") < 0;
    function upWhat() { return state.upFor || audioFor(dir); }
    function paintUpFor() {
      upMusic.className = "pk-sort" + (upWhat() === "music" ? " on" : "");
      upEffect.className = "pk-sort" + (upWhat() === "sound" ? " on" : "");
    }
    var crumbBar = el("div", "pk-crumbs");
    var status = el("div", "pk-status", "");
    var grid = el("div", "pk-grid");
    var prog = el("div", "pk-prog"); prog.hidden = true;
    var progFill = el("div", "pk-progfill"); prog.appendChild(progFill);
    [bar, tabs, tools, upFor, crumbBar, prog, status, grid].forEach(function (x) { box.appendChild(x); });

    var observer = null;
    if (typeof IntersectionObserver !== "undefined") {
      observer = new IntersectionObserver(function (es) {
        es.forEach(function (e) {
          if (e.target.dispatchEvent) { var v = new Event("pk-view"); v.on = e.isIntersecting; e.target.dispatchEvent(v); }
          if (e.isIntersecting && e.target.getAttribute("data-src")) {
            e.target.src = e.target.getAttribute("data-src");
            e.target.removeAttribute("data-src");
          }
        });
      }, {root: box, rootMargin: "200px"});
    }

    function say(t, bad) { status.textContent = t || ""; status.className = "pk-status" + (bad ? " bad" : ""); }
    function count() { selB.textContent = "Select (" + state.sel.length + ")"; selB.disabled = !state.sel.length || state.busy; upB.disabled = state.busy; }
    function getJson(url, init) {
      return window.fetch(url, init).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) {
          if (!r.ok) throw new Error(j.error || ("error " + r.status));
          return j;
        });
      });
    }

    function pickKey(key, entry) {
      if (!multi) {
        state.sel = state.sel.indexOf(key) >= 0 ? [] : [key];
      } else state.sel = toggle(state.sel, key);
      if (state.sel.indexOf(key) >= 0) state.meta[key] = entry;
      count();
      paintBadges();
    }
    var badges = {};
    function paintBadges() {
      Object.keys(badges).forEach(function (k) {
        var i = state.sel.indexOf(k), t = badges[k];
        t.tile.className = "pk-tile" + (i >= 0 ? " picked" : "");
        t.badge.textContent = i >= 0 ? "\u2713 " + (i + 1) : "";
        t.badge.hidden = i < 0;
      });
    }

    function thumbBox(icon, url) {
      var wrap = el("div", "pk-thumb");
      wrap.appendChild(el("span", "pk-icon", icon));
      if (url) {
        var img = el("img"), tries = 0, inView = !observer, waiting = false, dead = false, broken = 0;
        img.alt = ""; img.setAttribute("loading", "lazy"); img.draggable = false;
        // a busy server (503) shows as an image error: ask again, with a longer wait each time, for as long as the tile is in view;
        // only "not found" (404) gives up. A file that answers fine but still does not draw is tried three times.
        function retry() {
          if (dead) return;
          if (!inView) { waiting = true; return; }
          waiting = false; tries++;
          var n = tries, wait = Picker.retryMs * Math.min(Math.pow(2, n - 1), 8);
          setTimeout(function () {
            if (!img.parentNode || dead) return;
            window.fetch(url + "&r=" + n).then(function (r) {
              if (r.status === 404) { dead = true; img.hidden = true; return; }
              if (r.ok) { if (++broken > 3) { dead = true; img.hidden = true; return; } img.src = url + "&r=" + n; return; }
              retry();                                    // still busy
            }, function () { retry(); });
          }, wait);
        }
        img.addEventListener("error", retry);
        img.addEventListener("pk-view", function (e) { inView = !!e.on; if (inView && waiting) retry(); });
        if (observer) { img.setAttribute("data-src", url); observer.observe(img); } else img.src = url;
        wrap.appendChild(img);
      }
      return wrap;
    }
    function tile(key, name, sub, thumb, onTap) {
      var t = el("div", "pk-tile");
      t.setAttribute("role", "button");
      var badge = el("span", "pk-badge", ""); badge.hidden = true;
      thumb.appendChild(badge);
      t.appendChild(thumb);
      t.appendChild(el("div", "pk-name", name));
      if (sub) t.appendChild(el("div", "pk-sub", sub));
      t.addEventListener("click", onTap);
      if (key) badges[key] = {tile: t, badge: badge};
      return t;
    }
    var ICON = {picture: "\uD83D\uDDBC", video: "\uD83C\uDFAC", audio: "\uD83C\uDFB5"};
    function fileTile(f) {
      var url = f.kind === "audio" ? null : "/api/media/thumb?path=" + encodeURIComponent(f.path) + (f.mtime != null ? "&v=" + encodeURIComponent(f.mtime) : "");
      return tile("f:" + f.path, f.name, f.license && f.license.license ? f.license.source + " \u00b7 " + f.license.license : "",
        thumbBox(ICON[f.kind] || "", url), function () {
          pickKey("f:" + f.path, {path: f.path, kind: f.kind, name: f.name, license: f.license || null});
        });
    }

    function drawCrumbs() {
      clear(crumbBar);
      crumbs(dir).forEach(function (c, i, all) {
        var b = el("button", "pk-crumb" + (i === all.length - 1 ? " last" : ""), c.name);
        b.addEventListener("click", function () { go(c.dir); });
        crumbBar.appendChild(b);
      });
    }

    var seq = 0;
    function showFiles(r, label) {
      if (r.upload && typeof r.upload === "object") state.canUp = r.upload;      // which upload folders the app can write to
      clear(grid); badges = {};
      (r.folders || []).forEach(function (d) {
        grid.appendChild(tile(null, d.name, "", thumbBox("\uD83D\uDCC1", null), function () { go(d.dir); }));
      });
      (r.files || []).forEach(function (f) { grid.appendChild(fileTile(f)); });
      paintBadges();
      if (!(r.folders || []).length && !(r.files || []).length) say(label || "Nothing here.");
      else say(r.more ? "Showing the first ones. Search or open a folder to narrow it." : "");
      if (state.note) { say(state.note, true); state.note = null; }       // what went wrong in an upload stays on screen after the list is back
    }
    function load() {
      if (state.tab === "free") return;            // the free tab has its own search; a pending files answer must not be cancelled by this
      var my = ++seq;
      var k = encodeURIComponent(kinds.join(","));
      var q = state.q.trim();
      drawCrumbs();
      say("Loading\u2026");
      var url = q ? "/api/media/search?q=" + encodeURIComponent(q) + "&kinds=" + k
        : "/api/media/list?dir=" + encodeURIComponent(dir) + "&kinds=" + k + "&sort=" + state.sort;
      getJson(url).then(function (r) {
        if (my !== seq) return;
        try { showFiles(q ? {files: r.files, more: r.more} : r, q ? "Nothing found." : "Nothing here."); }
        catch (x) { say("Could not show the files: " + x.message, true); }      // never leave "Loading…" on the screen
      }, function (e) {
        if (my !== seq) return;
        // a remembered folder that is gone: fall back to the top
        if (!q && dir !== "") { dir = ""; load(); } else say("Could not load: " + e.message, true);
      });
    }
    function go(d) {
      dir = d; state.q = ""; search.value = ""; paintUpFor();
      try { window.localStorage && window.localStorage.setItem(mem, d); } catch (e) { /* ignore */ }
      load();
    }

    // ---- free search ----
    function dropFreeTicks() {
      state.sel = state.sel.filter(function (k) { if (k.indexOf("h:") !== 0) return true; delete state.meta[k]; return false; });
      count();
    }
    function loadFree() {
      var q = state.q.trim(), my = ++seq;
      clear(grid); badges = {};
      dropFreeTicks();                             // the tiles they were on are gone: no tick stays that cannot be seen
      if (!q) { say("Type what to look for and press search."); return; }
      say("Searching\u2026");
      getJson("/api/media/free?kind=" + encodeURIComponent(opts.free) + "&q=" + encodeURIComponent(q)).then(function (r) {
        if (my !== seq) return;
        clear(grid); badges = {};
        (r.hits || []).forEach(function (h) {
          var key = "h:" + h.token;
          var sub = h.source + " \u00b7 " + h.license + (h.author ? " \u00b7 " + h.author : "");
          grid.appendChild(tile(key, h.title, sub,
            thumbBox(ICON[opts.free === "photos" ? "picture" : opts.free === "broll" ? "video" : "audio"],
              h.has_thumb ? "/api/media/free-thumb?token=" + encodeURIComponent(h.token) : null), function () {
              pickKey(key, {free: h});
            }));
        });
        paintBadges();
        say((r.notes || []).join(" "));
      }, function (e) { if (my === seq) say("Free search did not work: " + e.message + ". My files still works.", true); });
    }

    function setTab(t) {
      seq++;                                       // an answer still on its way belongs to the tab we are leaving
      dropFreeTicks();                             // free picks are on tiles of the free tab only: none stays counted unseen
      state.tab = t; state.q = ""; search.value = "";
      tabFiles.className = "pk-tab" + (t === "files" ? " on" : "");
      tabFree.className = "pk-tab" + (t === "free" ? " on" : "");
      tools.className = "pk-tools" + (t === "free" ? " free" : "");
      crumbBar.hidden = t === "free";
      search.placeholder = t === "free" ? "Find free media, then press search" : "Search";
      if (t === "free") { clear(grid); badges = {}; say("Type what to look for and press search."); paintBadges(); } else load();
    }

    // ---- upload ----
    var NOT_WRITABLE = "This folder is not writable for the app yet";
    function writable(up) { return !state.canUp || state.canUp[up] !== false; }
    // resolves {ok: {...}} or {err: "name: why"}; nothing is said here (uploadAll says it all once, after the last one)
    function uploadOne(file) {
      return new Promise(function (resolve) {
        var k = uploadKind(file.name, dir, upWhat());
        if (finished) return resolve({err: file.name + ": cancelled"});
        if (!k || kinds.indexOf(k.kind) < 0) return resolve({err: file.name + ": this picker does not take that kind of file."});
        if (!writable(k.up)) return resolve({err: file.name + ": " + NOT_WRITABLE});
        var x = new XMLHttpRequest();
        state.xhr = x;
        x.open("POST", "/api/media/upload?kind=" + k.up + "&name=" + encodeURIComponent(file.name));
        x.setRequestHeader("Content-Type", "application/octet-stream");
        x.upload.onprogress = function (e) {
          if (e.lengthComputable) progFill.style.width = Math.round(100 * e.loaded / e.total) + "%";
        };
        x.onerror = x.ontimeout = x.onabort = function () { state.xhr = null; resolve({err: file.name + ": the upload broke off. Nothing was kept."}); };
        x.onload = function () {
          state.xhr = null;
          var j = {};
          try { j = JSON.parse(x.responseText); } catch (e) { /* not json */ }
          if (x.status !== 200) return resolve({err: file.name + ": " + (j.error || "upload failed (" + x.status + ")")});
          resolve({ok: {path: j.path, kind: k.kind, name: j.name, license: null}});
        };
        x.send(file);
      });
    }
    function uploadAll(files) {
      state.busy = true; count(); prog.hidden = false;
      var done = [], fails = [], chain = Promise.resolve();
      files.forEach(function (f, i) {
        chain = chain.then(function () {
          if (finished) return null;                     // the picker was closed: nothing more is sent
          progFill.style.width = "0%"; say("Uploading " + (i + 1) + " of " + files.length + ": " + f.name);
          return uploadOne(f).then(function (r) { if (r.ok) done.push(r.ok); else fails.push(r.err); });
        });
      });
      return chain.then(function () {
        state.busy = false; prog.hidden = true;
        if (finished) return;
        var note = fails.length ? (done.length ? done.length + " of " + files.length + " uploaded. " : "Nothing uploaded. ") + fails.join(" \u00b7 ") : null;
        state.note = note;
        if (note && !done.length) { say(note, true); state.note = null; }
        if (done.length) {
          var d = done[done.length - 1].path.split("/").slice(0, -1).join("/");
          if (state.tab !== "files") setTab("files");
          dir = d; state.q = ""; search.value = "";
          try { window.localStorage && window.localStorage.setItem(mem, d); } catch (e) { /* ignore */ }
          done.forEach(function (r) {
            var k = "f:" + r.path;
            state.meta[k] = r;
            if (!multi) state.sel = [k]; else if (state.sel.indexOf(k) < 0) state.sel = state.sel.concat([k]);
          });
          load();
        }
        count();
      });
    }

    // ---- closing ----
    var finished = false, pushed = false, resolveFn;
    var result = new Promise(function (res) { resolveFn = res; });
    function finish(v, viaBack) {
      if (finished) return;
      finished = true;
      if (state.xhr && state.xhr.abort) { try { state.xhr.abort(); } catch (e) { /* gone */ } }      // a running upload stops with the picker
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("popstate", onPop);
      document.body.style.overflow = oldOverflow;
      if (box.parentNode) box.parentNode.removeChild(box);
      if (!pushed || viaBack) return resolveFn(v);
      // our own history.back() answers with a popstate a moment later: resolve only after it, so a picker opened right
      // away is not closed by it (and if it comes late anyway, onPop ignores it)
      var done = false, timer = null;
      var over = function (e) {
        if (done) return;
        done = true; clearTimeout(timer);
        window.removeEventListener("popstate", over);
        if (e && e.type === "popstate") Picker.expectPop = 0;          // it came: nothing is left to ignore
        resolveFn(v);
      };
      window.addEventListener("popstate", over);
      Picker.expectPop = Date.now() + 3000;
      timer = setTimeout(over, Picker.popWaitMs);
      try { window.history.back(); } catch (e) { Picker.expectPop = 0; over(); }
    }
    function onKey(e) { if (e.key === "Escape") finish(null, false); }
    function onPop() {                              // the phone's Back button: closes the picker, not the page
      if (Date.now() < Picker.expectPop) { Picker.expectPop = 0; return; }       // the late answer to an earlier picker's own history.back()
      finish(null, true);
    }

    function choose() {
      if (!state.sel.length || state.busy) return;
      var picked = state.sel.map(function (k) { return state.meta[k]; });
      var todo = picked.filter(function (p) { return p.free && !p.done; });
      if (!todo.length) return finish(picked.map(out), false);
      state.busy = true; count();
      var chain = Promise.resolve(), failed = [];
      todo.forEach(function (p, i) {
        chain = chain.then(function () {
          say("Getting " + (i + 1) + " of " + todo.length + ": " + p.free.title);
          prog.hidden = false; progFill.style.width = Math.round(100 * i / todo.length) + "%";
          return getJson("/api/media/free-get", {method: "POST", headers: {"Content-Type": "application/json"},
            body: JSON.stringify({token: p.free.token})}).then(function (r) {
            p.done = {path: r.path, kind: r.kind, name: r.path.split("/").pop(),
              license: {source: p.free.source, url: "", license: r.license || p.free.license, author: p.free.author}};
          }, function (e) {
            failed.push(p.free.title + ": " + e.message);
            var key = "h:" + p.free.token;              // a pick that failed is taken off the list, so nothing unseen stays ticked
            state.sel = state.sel.filter(function (k) { return k !== key; }); delete state.meta[key];
          });
        });
      });
      chain.then(function () {
        state.busy = false; prog.hidden = true; count();
        if (failed.length) { paintBadges(); return say(failed.join(" \u00b7 ") + " Left out. Tap Select to go on with the rest.", true); }
        finish(picked.map(out), false);
      });
    }
    function out(p) { return p.done ? p.done : {path: p.path, kind: p.kind, name: p.name, license: p.license}; }

    closeB.addEventListener("click", function () { finish(null, false); });
    selB.addEventListener("click", choose);
    upB.addEventListener("click", function () {
      if (state.busy) return;
      var ups = kinds.map(function (k) { return k === "audio" ? upWhat() : k; });
      if (state.canUp && ups.every(function (u) { return !writable(u); })) return say(NOT_WRITABLE, true);   // before anything is sent
      fileIn.click();
    });
    fileIn.addEventListener("change", function () {
      var fs = Array.prototype.slice.call(fileIn.files || []);
      fileIn.value = "";
      if (fs.length) uploadAll(fs);
    });
    tabFiles.addEventListener("click", function () { if (state.tab !== "files") setTab("files"); });
    tabFree.addEventListener("click", function () { if (state.tab !== "free") setTab("free"); });
    function setSort(s) {
      state.sort = s;
      sortNew.className = "pk-sort" + (s === "new" ? " on" : "");
      sortName.className = "pk-sort" + (s === "name" ? " on" : "");
      if (state.tab === "files") load();
    }
    upMusic.addEventListener("click", function () { state.upFor = "music"; paintUpFor(); });
    upEffect.addEventListener("click", function () { state.upFor = "sound"; paintUpFor(); });
    sortNew.addEventListener("click", function () { setSort("new"); });
    sortName.addEventListener("click", function () { setSort("name"); });
    var timer = null;
    search.addEventListener("input", function () {
      state.q = search.value;
      if (state.tab === "free") return;           // free search waits for Enter: every search asks outside sources
      clearTimeout(timer);
      timer = setTimeout(load, 300);
    });
    search.addEventListener("keydown", function (e) {
      if (e.key !== "Enter") return;
      state.q = search.value;
      clearTimeout(timer);
      if (state.tab === "free") loadFree(); else load();
    });

    var oldOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    document.body.appendChild(box);
    try { window.history.pushState({pk: 1}, ""); pushed = true; } catch (e) { /* no history */ }
    window.addEventListener("popstate", onPop);
    document.addEventListener("keydown", onKey);
    count();
    paintUpFor();
    load();
    return result;
  };

  if (typeof module !== "undefined" && module.exports) module.exports = Picker;
  else root.Picker = Picker;
})(typeof window !== "undefined" ? window : this);
