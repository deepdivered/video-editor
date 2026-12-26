/* Color Lab page. The maths (curves, pixel) matches lookmodel.py; tests/golden.json pins both. */
var BARS = ["brightness", "contrast", "gamma", "saturation", "warmth", "tint", "highlights", "shadows"];
var NICE = {brightness: "Brightness", contrast: "Contrast", gamma: "Gamma (midtones)", saturation: "Saturation",
  warmth: "Warmth", tint: "Tint", highlights: "Highlights", shadows: "Shadows"};
var TOOLS = [["manual", "Manual"], ["autoadjust", "AutoAdjust"], ["autolevels", "AutoLevels"]];

/* sharpness / definition: luma unsharp mask, a box blur like ffmpeg's unsharp (lookmodel.py DETAIL_SIZE mirrors these numbers) */
var DETAIL = [["sharpness", "Sharpness", 5, 1.5], ["definition", "Definition", 13, 0.8]];
function boxBlur(src, w, h, r) {
  var tmp = new Float32Array(w * h), out = new Float32Array(w * h), x, y, k, s, n = 2 * r + 1;
  for (y = 0; y < h; y++) { var row = y * w; for (x = 0; x < w; x++) { s = 0; for (k = -r; k <= r; k++) s += src[row + Math.min(w - 1, Math.max(0, x + k))]; tmp[row + x] = s / n; } }
  for (x = 0; x < w; x++) for (y = 0; y < h; y++) { s = 0; for (k = -r; k <= r; k++) s += tmp[Math.min(h - 1, Math.max(0, y + k)) * w + x]; out[y * w + x] = s / n; }
  return out;
}
function applyDetail(px, w, h, detail) {
  DETAIL.forEach(function (D) {
    var v = detail && detail[D[0]]; if (!v) return;
    var amt = v / 100 * D[3], y = new Float32Array(w * h), i;
    for (i = 0; i < w * h; i++) y[i] = 0.2126 * px[i * 4] + 0.7152 * px[i * 4 + 1] + 0.0722 * px[i * 4 + 2];
    var bl = boxBlur(y, w, h, (D[2] - 1) / 2);
    for (i = 0; i < w * h; i++) { var d = amt * (y[i] - bl[i]); for (var c = 0; c < 3; c++) px[i * 4 + c] = Math.min(255, Math.max(0, px[i * 4 + c] + d)); }
  });
}
function flat() { var o = {}; BARS.forEach(function (k) { o[k] = 0; }); return o; }
function rint(x) { var f = Math.floor(x), d = x - f; if (d < 0.5) return f; if (d > 0.5) return f + 1; return f % 2 === 0 ? f : f + 1; }
function clip01(x) { return x < 0 ? 0 : x > 1 ? 1 : x; }
function channel(b, gain) {
  var out = new Array(256), prev = 0;
  for (var i = 0; i < 256; i++) {
    var x = i / 255 + 0.25 * b.brightness / 100;
    x = 0.5 + (x - 0.5) * Math.pow(2, b.contrast / 70);
    x = Math.pow(clip01(x), 1 / Math.pow(2, b.gamma / 100));
    x = x + 0.7 * b.shadows / 100 * x * Math.pow(1 - x, 2) + 0.7 * b.highlights / 100 * x * x * (1 - x);
    var v = rint(clip01(x * gain) * 255);
    if (v < prev) v = prev;
    prev = v; out[i] = v;
  }
  return out;
}
function curves(bars) {                           /* [[B x256], [G x256], [R x256]] */
  var b = flat(), k;
  for (k in bars) b[k] = bars[k];
  var w = b.warmth / 100, t = b.tint / 100;
  return [channel(b, 1 - 0.15 * w + 0.075 * t), channel(b, 1 - 0.15 * t), channel(b, 1 + 0.15 * w + 0.075 * t)];
}
function pixel(c, sat, rgb) {                     /* rgb 0..255 in, out */
  var r = c[2][rgb[0]], g = c[1][rgb[1]], b = c[0][rgb[2]];
  if (sat === 0) return [r, g, b];
  var lum = 0.2126 * r / 255 + 0.7152 * g / 255 + 0.0722 * b / 255, s = 1 + sat / 100;
  return [r, g, b].map(function (v) { return rint(clip01(lum + (v / 255 - lum) * s) * 255); });
}

if (typeof module !== "undefined") module.exports = {flat: flat, curves: curves, pixel: pixel, BARS: BARS, applyDetail: applyDetail};

/* ---------------- page ---------------- */
if (typeof document !== "undefined") (function () {
  var Q = new URLSearchParams(location.search);
  var S = {slug: Q.get("slug") || "", t: parseFloat(Q.get("t") || "60"), mode: 0, side: 0, wins: [], orig: [], sides: [], busy: false, schema: null, speeds: {}};
  var $ = function (id) { return document.getElementById(id); };

  function say(msg, bad) { var e = $("msg"); e.textContent = msg || ""; e.className = bad ? "bad" : ""; }
  function api(path, q) { return fetch(path + "?" + new URLSearchParams(q)).then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); }); }
  function post(path, body) {
    return fetch(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || r.status); return j; }); });
  }
  function fmt(t) { var m = Math.floor(t / 60), s = t - m * 60; return m + ":" + (s < 10 ? "0" : "") + s.toFixed(1); }

  function loadImage(url) { return new Promise(function (ok, no) { var im = new Image(); im.onload = function () { ok(im); }; im.onerror = function () { no(new Error("could not load the picture")); }; im.src = url; }); }

  function loadFrame(prevT) {
    S.busy = true; say("Loading the frame…");
    var q = {slug: S.slug, t: S.t}; if (S.mode) q.mode = S.mode;
    return api("/api/lab/frame", q).then(function (f) {
      S.mode = f.mode; S.wins = f.windows;
      while (S.sides.length < f.mode) S.sides.push({tool: "manual", bars: flat()});
      S.sides.length = f.mode; if (S.side >= f.mode) S.side = 0;
      return Promise.all(f.windows.map(function (w, i) {
        return loadImage("/api/lab/img?" + new URLSearchParams({slug: S.slug, t: S.t, mode: f.mode, side: i}));
      }));
    }).then(function (ims) {
      S.orig = ims; S.busy = false; say(""); draw(); drawHead(); return refreshBases();
    }).catch(function (e) { S.busy = false; if (prevT !== undefined) S.t = prevT; say(e.message, true); });
  }

  function draw() {
    var im = S.orig[S.side]; if (!im) return;
    var b = $("res");
    b.width = im.naturalWidth; b.height = im.naturalHeight;
    $("which").classList.toggle("pk", !!S.peek);
    if (S.peek) { b.getContext("2d").drawImage(im, 0, 0); return; }          /* holding the frame shows the original */
    var sd = S.sides[S.side];
    var cb2 = b.getContext("2d"); cb2.drawImage((sd.follow || sd.autobars) && sd.base ? sd.base : im, 0, 0);   /* auto tool: its own real result on this frame is the base */
    var data = cb2.getImageData(0, 0, b.width, b.height), px = data.data;
    var c = curves(sd.bars), sat = sd.bars.saturation;
    var cr = c[2], cg = c[1], cb = c[0];
    for (var i = 0; i < px.length; i += 4) {
      var r = cr[px[i]], g = cg[px[i + 1]], bl = cb[px[i + 2]];
      if (sat !== 0) { var l = 0.2126 * r / 255 + 0.7152 * g / 255 + 0.0722 * bl / 255, s = 1 + sat / 100;
        r = clip01(l + (r / 255 - l) * s) * 255; g = clip01(l + (g / 255 - l) * s) * 255; bl = clip01(l + (bl / 255 - l) * s) * 255; }
      px[i] = r; px[i + 1] = g; px[i + 2] = bl;
    }
    applyDetail(px, b.width, b.height, sd.detail);
    cb2.putImageData(data, 0, 0);
  }

  function drawHead() {
    $("m1").className = S.mode === 1 ? "on" : ""; $("m2").className = S.mode === 2 ? "on" : "";
    $("sidebar").hidden = S.mode !== 2;
    $("sL").className = S.side === 0 ? "on" : ""; $("sR").className = S.side === 1 ? "on" : "";
    var sd = S.sides[S.side];
    $("tools").innerHTML = "";
    TOOLS.forEach(function (T) {
      var wrap = document.createElement("span"); wrap.className = "tl";
      var b = document.createElement("button"); b.textContent = T[1]; b.className = sd.tool === T[0] ? "on" : ""; b.onclick = function () { pickTool(T[0]); }; wrap.appendChild(b);
      if (INFO[T[0]]) { var q = document.createElement("button"); q.className = "q"; q.textContent = "?"; q.title = "What does " + T[1] + " adjust?"; q.onclick = function () { showInfo(T[0]); }; wrap.appendChild(q); }
      $("tools").appendChild(wrap);
    });
    $("bars").innerHTML = "";
    BARS.forEach(function (k) {
      var row = document.createElement("div"); row.className = "bar";
      row.innerHTML = '<label>' + NICE[k] + '</label><button class="rs" title="Set ' + NICE[k] + ' back to 0" aria-label="Reset ' + NICE[k] + '">&#x21bb;</button><input type="range" min="-100" max="100" step="1"><output></output>';
      var inp = row.querySelector("input"), out = row.querySelector("output");
      inp.value = sd.bars[k]; out.textContent = sd.bars[k];
      inp.oninput = function () { sd.bars[k] = parseInt(inp.value, 10); out.textContent = inp.value; draw(); markTool(); };
      row.querySelector(".rs").onclick = function () { inp.value = 0; inp.oninput(); };
      $("bars").appendChild(row);
    });
    sd.detail = sd.detail || {};
    DETAIL.forEach(function (D) {
      var k = D[0], row = document.createElement("div"); row.className = "bar";
      row.innerHTML = '<label>' + D[1] + '</label><button class="rs" title="Set ' + D[1] + ' back to 0" aria-label="Reset ' + D[1] + '">&#x21bb;</button><input type="range" min="-100" max="100" step="1"><output></output>';
      var inp = row.querySelector("input"), out = row.querySelector("output");
      inp.value = sd.detail[k] || 0; out.textContent = inp.value;
      inp.oninput = function () { sd.detail[k] = parseInt(inp.value, 10); out.textContent = inp.value; draw(); };
      row.querySelector(".rs").onclick = function () { inp.value = 0; inp.oninput(); };
      $("bars").appendChild(row);
    });
    var canFollow = sd.tool === "autoadjust" || sd.tool === "autolevels";
    $("followrow").hidden = !canFollow; $("follow").checked = !!sd.follow; $("speed").value = sd.speed || "medium";
    buildSettings(sd);
    $("which").textContent = S.mode === 2 ? (S.side === 0 ? "LEFT side" : "RIGHT side") : "Whole picture";
  }
  /* ---- the tool's own settings (every setting of AutoAdjust / AutoLevels, built from the server's list) ---- */
  var rerunTimer = null;
  function rerun() {                              /* a setting changed: run the tool again with it */
    clearTimeout(rerunTimer);
    rerunTimer = setTimeout(function () {
      var sd = S.sides[S.side];
      if (S.busy) { rerun(); return; }
      if (sd.follow) { loadBase(S.side); return; }
      S.busy = true; say("Running " + sd.tool + " with the new settings…");
      api("/api/lab/auto", {slug: S.slug, t: S.t, mode: S.mode, side: S.side, tool: sd.tool, params: JSON.stringify(sd.params || {})}).then(function (r) {
        if (sd.autobars) sd.autobars = r.bars; else sd.bars = r.bars;
        S.busy = false; say("Re-ran with these settings."); drawHead(); draw(); if (sd.autobars) loadBase(S.side);
      }).catch(function (e) { S.busy = false; say(e.message, true); });
    }, 600);
  }
  function buildSettings(sd) {
    var box = $("autoset"), list = S.schema && S.schema[sd.tool];
    box.hidden = !list; if (!list) return;
    $("autosum").textContent = "Advanced: " + (sd.tool === "autoadjust" ? "AutoAdjust" : "AutoLevels") + " plugin settings";
    var body = $("setbody"); body.innerHTML = ""; sd.params = sd.params || {};
    var grp = null;
    list.forEach(function (p) {
      if (p.group !== grp) { grp = p.group; var g = document.createElement("div"); g.className = "setgrp"; g.textContent = grp; body.appendChild(g); }
      var row = document.createElement("div"); row.className = "setrow";
      var cur = p.key in sd.params ? sd.params[p.key] : p.default;
      var lab = document.createElement("label"); lab.textContent = p.label; row.appendChild(lab);
      var set = function (v) { if (v === p.default) delete sd.params[p.key]; else sd.params[p.key] = v; rerun(); };
      var rsBtn = function (fn) { var b = document.createElement("button"); b.className = "rs"; b.innerHTML = "&#x21bb;"; b.title = "Set " + p.label + " back to its default"; b.setAttribute("aria-label", "Reset " + p.label); b.onclick = fn; return b; };
      if (p.kind === "bool") {
        var cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = !!cur; cb.onchange = function () { set(cb.checked); };
        var bw = document.createElement("span"); bw.className = "rsw"; bw.appendChild(rsBtn(function () { cb.checked = !!p.default; set(!!p.default); })); bw.appendChild(cb); row.appendChild(bw);
      } else {
        var out = document.createElement("output"), inp = document.createElement("input"); inp.type = "range"; inp.min = p.min; inp.max = p.max; inp.step = p.step;
        var show = function (v) { out.textContent = v === null ? "auto" : (p.kind === "int" ? v : Math.round(v * 1000) / 1000); };
        inp.value = cur === null ? p.min : cur; show(cur);
        inp.oninput = function () { var v = p.kind === "int" ? parseInt(inp.value, 10) : parseFloat(inp.value); show(v); set(v); };
        var sw = document.createElement("div"); sw.className = "rsw wide";
        sw.appendChild(rsBtn(function () { inp.value = p.default === null ? p.min : p.default; show(p.default); set(p.default); })); sw.appendChild(inp);
        row.appendChild(out); row.appendChild(sw);
      }
      if (p.help) { var h = document.createElement("div"); h.className = "sh"; h.textContent = p.help; row.appendChild(h); }
      body.appendChild(row);
    });
  }
  function markTool() { var bs = $("tools").querySelectorAll(".tl > button:first-child"), sd = S.sides[S.side]; for (var i = 0; i < bs.length; i++) bs[i].className = TOOLS[i][0] === sd.tool ? "on" : ""; }
  var INFO = {
    autoadjust: "<b>AutoAdjust</b> adjusts three things on its own:<br>• <b>Black and white points and contrast</b> (stretches the picture to use the full range)<br>• <b>Midtone brightness</b> (gamma), with colour strength following the contrast<br>• <b>Colour balance</b> (removes a colour cast, so the average becomes neutral grey)<br>It averages the frames around the current one and starts fresh at scene cuts.",
    autolevels: "<b>AutoLevels</b> adjusts only brightness, on its own:<br>• <b>Black and white points</b> (stretches the picture to use the full range)<br>• <b>Midtone brightness</b> (moves the average toward a target you can set in Advanced)<br>It never touches colour or saturation. It averages nearby frames and starts fresh at scene cuts. Fixed black and white points are under Advanced."
  };
  var infoOpen = null;
  function showInfo(tool) { infoOpen = infoOpen === tool ? null : tool; var box = $("toolinfo"); box.hidden = !infoOpen; if (infoOpen) box.innerHTML = INFO[infoOpen]; }

  function pickTool(tool) {
    var sd = S.sides[S.side];
    sd.follow = false; sd.base = null; sd.params = {}; sd.autobars = null;
    if (tool === "manual") { sd.tool = tool; sd.bars = flat(); drawHead(); draw(); return; }
    if (S.busy) return;
    S.busy = true; say("Running " + tool + " on this side…");
    api("/api/lab/auto", {slug: S.slug, t: S.t, mode: S.mode, side: S.side, tool: tool, params: JSON.stringify(sd.params || {})}).then(function (r) {
      sd.tool = tool; sd.autobars = r.bars; sd.bars = flat(); S.busy = false; drawHead(); draw(); return loadBase(S.side);
    }).catch(function (e) { S.busy = false; say(e.message, true); });
  }

  function loadBase(i) {                         /* the tool's own result on side i's still (follow mode) */
    var sd = S.sides[i];
    if (!sd.follow && !sd.autobars) return Promise.resolve();
    S.busy = true; say("Running " + sd.tool + " on this side…");
    return loadImage("/api/lab/toolimg?" + new URLSearchParams({slug: S.slug, t: S.t, mode: S.mode, side: i, tool: sd.tool, speed: sd.speed || "medium", params: JSON.stringify(sd.params || {})}))
      .then(function (im) { sd.base = im; S.busy = false; say(sd.follow ? "The tool will follow the video; adjust on top of its result." : "This is the tool's own result on this frame; adjust on top of it."); if (i === S.side) draw(); })
      .catch(function (e) { S.busy = false; say(e.message, true); });
  }
  function setFollow(on) {
    var sd = S.sides[S.side];
    if (S.busy) { $("follow").checked = !!sd.follow; return; }
    if (on) { sd.follow = true; sd.autobars = null; sd.bars = flat(); sd.speed = sd.speed || "medium"; loadBase(S.side).then(function () { drawHead(); }); }
    else { var t = sd.tool; sd.follow = false; sd.base = null; pickTool(t); }
  }
  function refreshBases() { return Promise.all(S.sides.map(function (s, i) { return s.follow || s.autobars ? loadBase(i) : null; })); }

  function step(d) { if (S.busy) return; var old = S.t; S.t = Math.max(0, S.t + d); loadFrame(old); }

  function save() {
    say("Saving…");
    post("/api/lab/save", {slug: S.slug, mode: S.mode, sides: S.sides.map(function (s) { var o = {tool: s.tool, bars: s.bars}; if (s.detail && (s.detail.sharpness || s.detail.definition)) o.detail = s.detail; if (s.autobars && !s.follow) o.autobars = s.autobars; if (s.params && Object.keys(s.params).length) o.params = s.params; if (s.follow) { o.follow = true; o.speed = s.speed || "medium"; } return o; })})
      .then(function (r) { say("Look saved." + (r.log ? " (" + r.log + ")" : "")); }).catch(function (e) { say(e.message, true); });
  }

  function setMode(m) { if (S.busy || m === S.mode) return; S.mode = m; S.side = 0; S.sides = []; loadFrame(); }

  window.addEventListener("DOMContentLoaded", function () {
    if (!S.slug) { say("Open this page with ?slug=<project>&t=<seconds>", true); return; }
    $("title").textContent = "Color Lab: " + S.slug;
    $("m1").onclick = function () { setMode(1); }; $("m2").onclick = function () { setMode(2); };
    $("sL").onclick = function () { S.side = 0; drawHead(); draw(); }; $("sR").onclick = function () { S.side = 1; drawHead(); draw(); };
    $("speedq").onclick = function () { var b = $("speedinfo"); b.hidden = !b.hidden; };
    $("reset").onclick = function () { var sd = S.sides[S.side]; sd.tool = "manual"; sd.bars = flat(); sd.detail = {}; sd.autobars = null; sd.params = {}; sd.drift = null; sd.follow = false; sd.base = null; drawHead(); draw(); };
    $("save").onclick = save;
    /* Original: a toggle button (a long-press on a phone gets cancelled by the browser, so hold does not work) */
    $("orig").onclick = function () { S.peek = !S.peek; $("orig").classList.toggle("on", S.peek); $("orig").textContent = S.peek ? "Showing original — tap for result" : "Show original"; draw(); };
    $("setreset").onclick = function () { S.sides[S.side].params = {}; buildSettings(S.sides[S.side]); rerun(); };
    $("follow").onchange = function () { setFollow($("follow").checked); };
    $("speed").onchange = function () { var sd = S.sides[S.side]; sd.speed = $("speed").value; if (sd.follow) loadBase(S.side); };
    api("/api/lab/params", {}).then(function (r) { S.schema = r.tools; S.speeds = r.speeds; }).catch(function () {}).then(function () {
    return api("/api/lab/look", {slug: S.slug}).then(function (r) { return r.look; }).catch(function () { return null; }).then(function (look) {
      loadFrame().then(function () { if (look && look.mode === S.mode) { S.sides = look.sides.map(function (s) { var b = flat(); for (var k in s.bars) b[k] = s.bars[k]; return {tool: TOOLS.some(function (T) { return T[0] === s.tool; }) ? s.tool : "manual", bars: b, follow: !!s.follow, speed: s.speed || "medium", params: s.params || {}, detail: s.detail || {}, autobars: s.autobars || null}; }); drawHead(); draw(); say("Loaded the saved look."); return refreshBases(); } });
    });
    });
  });
})();
