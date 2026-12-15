// Review UI for the mark tool: note panel, Note here, note/status in the marks list.
// Browser: window.RVUI (uses index.html globals marks, save, render, say, v, fmtc and window.RV).
// Node: module.exports (only applyNote is meant for tests).
var RVUI = (function () {
  var TAGS = {C:'CUT', P:'PAN', B:'BLUR', D:'DELETE BLUR', S:'SOUND', N:'NOTE', M:'MUTE'};

  // Pure: put the note on the mark. S/N always become open requests; C/P/B/D only when a note is written.
  function applyNote(m, text, chip, mode) {
    mode = mode || m.mode;
    var note = [chip, text].map(function (x) { return (x || '').trim(); }).filter(Boolean).join(' — ');
    var noteMode = mode === 'S' || mode === 'N';
    if (note || noteMode) {
      if (note) m.note = note; else delete m.note;
      m.by = 'ed';
      m.status = 'open';
    } else {
      delete m.note;
      if (m.by === 'ed') { delete m.status; delete m.by; }
    }
    return m;
  }

  var pm = null, chip = null, box = null;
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
      '<textarea rows="3" placeholder="Note (use the keyboard mic to speak)"></textarea>' +
      '<div class="rvp-b"><button class="rvp-save on">Save note</button><button class="rvp-skip">Skip</button></div>';
    box.querySelector('.rvp-save').onclick = saveNote;
    box.querySelector('.rvp-skip').onclick = close;
    // keep typing out of the page shortcuts; Esc = Skip, Ctrl/Cmd+Enter = Save
    box.addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Escape') close();
      else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveNote(); }
    });
    (document.getElementById('stage') || document.body).appendChild(box);
    return box;
  }
  function open(m) {
    var b = panel(), mode = m.mode;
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
    var ta = b.querySelector('textarea');
    ta.value = m.note || '';
    b.hidden = false;
    if (mode === 'N') ta.focus();
  }
  function close() {
    if (box) { box.hidden = true; var ta = box.querySelector('textarea'); ta.blur(); }
    pm = null; chip = null;
  }
  function saveNote() {
    var m = pm;
    if (!m) return close();
    if (marks.indexOf(m) < 0) { close(); say('That mark is gone, note not saved'); return; }
    applyNote(m, box.querySelector('textarea').value, chip, m.mode);
    close();
    save(); render(); say(m.note ? 'Note saved' : 'Saved');
  }
  function afterEnd(m) { open(m); }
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
    var nb = el('button', 'rv-nb', m.note ? 'Edit note' : 'Note');
    nb.onclick = function () { open(m); };
    add(nb);
  }
  return {TAGS:TAGS, applyNote:applyNote, afterEnd:afterEnd, noteHere:noteHere, open:open, close:close, decorate:decorate};
})();
if (typeof window !== 'undefined') window.RVUI = RVUI;
if (typeof module !== 'undefined') module.exports = RVUI;
