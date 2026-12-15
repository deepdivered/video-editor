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

  // the note box opens by itself only after S and N; other marks get a note from the list
  function autoNote(mode) { return mode === 'S' || mode === 'N'; }
  return {COL:COL, S_CHIPS:S_CHIPS, autoNote:autoNote, blocks:blocks, cutAt:cutAt, isMuted:isMuted, wordsToggle:wordsToggle, statusLabel:statusLabel, openCount:openCount};
})();
if (typeof window !== 'undefined') window.RV = RV;
if (typeof module !== 'undefined') module.exports = RV;
