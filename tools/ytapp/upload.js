/* The page behind the connector's upload_link: the editor's own picker, and the picked file's path to tell the chat. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); }, text = "";
  var KIND = {picture: {kinds: ["picture"], start: "library/photos"}, video: {kinds: ["video"], start: "library/broll"},
    music: {kinds: ["audio"], start: "library/music", audioFor: "music"}, sound: {kinds: ["audio"], start: "library/sounds", audioFor: "sound"}};
  var o = KIND[new URLSearchParams(location.search).get("kind")] || KIND.picture;
  function open() {
    Picker.open(Object.assign({title: "Upload or pick a file", multi: false}, o)).then(function (r) {
      if (!r || !r.length) { $("said").textContent = "Tap Open to upload or pick a file."; return; }
      text = "Use this file: " + r[0].path;
      $("said").textContent = "Ready. Tell Claude: " + text; $("copy").hidden = false;
    });
  }
  $("open").onclick = open;
  $("copy").onclick = function () {
    navigator.clipboard.writeText(text).then(function () { $("said").textContent = "Copied. Paste it in your Claude chat."; },
      function () { $("said").textContent = "Could not copy. Tell Claude: " + text; });
  };
  open();
})();
