"""yt_media: B-roll, sound and music picks from Ed's library and free use (Task 8b).

options.broll / sounds / music are off | mine | free | both:
  off   nothing is added and no network call is made (Claude is not asked either);
  mine  Ed's library only;  free  free downloads only (free.ALLOWED licences);
  both  Ed's files first, a free download only for what his library does not cover.
Claude (prompts/media.md, one batch) reads the transcript lines (in a scratch file) and proposes B-roll
lines, sound spots and one music track as a query (and optionally a library file); this module resolves
each to a library file or a free download. Items: broll (a transcript line's words, params.file, params.box
for left/right), sound (the line's first word), music (all words) with by/source "claude", step "yt_media",
file names relative to videos/library. Nothing found -> no item and no ask. A music_file Ed set is left to
yt_first_pass. `ask` broll items from yt_codes that name only a subject are resolved too (turned into
normal items when a clip is found, else left asking; a "where" ask (where_ask: an unplaced code, a note
past the end, all its words cut, any frame pick) only gets params.file and keeps asking for its time, with a file pick of up to 6 similarly named
library clips when there are any: ask_gallery.similar). Re-runs drop their own items first; Ed's items and
spans he deleted are never touched or re-added.
"""
import os
import re

from jobrun import claude_step

from . import edit, free, script
from . import steps as S

PROMPT = os.path.join(S.HERE, "prompts", "media")
KINDS = ("broll", "sounds", "music")
MODES = ("off", "mine", "free", "both")
LIST_MAX = 3000
CAPS = {"broll": 8, "sounds": 6}
ASK_MAX = 5
_STOP = {"the", "and", "for", "with", "mp3", "mp4", "wav", "mov", "free", "a", "of", "in", "on"}


# ---------- library ----------
def _tokens(s):
    out = []
    for t in re.split(r"[^a-z0-9]+", str(s or "").lower()):
        t = t[:-1] if len(t) > 3 and t.endswith("s") else t
        if len(t) >= 2 and t not in _STOP:
            out.append(t)
    return out


def library(kind):
    """Files of videos/library/<broll|sounds|music> (incl. free/) -> [{"file","name","dur","tags"}], file
    relative to videos/library, sorted. Tags come from the path below the kind folder (folder and file names)."""
    if kind not in KINDS:
        raise ValueError("kind must be broll, sounds or music")
    out, base = [], os.path.join(S.LIB_HOST, kind)
    for dirpath, dirnames, names in os.walk(base):
        dirnames[:] = sorted(n for n in dirnames if not n.startswith("."))
        for n in sorted(names):
            if n.startswith(".") or n.endswith((".license.json", ".part", ".tmp")):
                continue
            if os.path.basename(dirpath) == "free" and not os.path.isfile(os.path.join(dirpath, n + ".license.json")):
                continue        # a free download without its licence file is never used
            rel = os.path.relpath(os.path.join(dirpath, n), S.LIB_HOST)
            tags = []
            for part in os.path.splitext(os.path.relpath(rel, kind))[0].split(os.sep):
                tags += [t for t in re.split(r"[^a-z0-9]+", part.lower()) if len(t) >= 2]
            out.append({"file": rel.replace(os.sep, "/"), "name": n, "dur": None,
                        "tags": sorted(set(tags))})
            if len(out) >= LIST_MAX:
                return sorted(out, key=lambda g: g["file"])
    return sorted(out, key=lambda g: g["file"])


def match(lib, query):
    """The library file whose tags share the most words with the query (ties: first by name), or None."""
    want = set(_tokens(query))
    best, score = None, 0
    for g in lib:
        s = len(want & set(_tokens(" ".join(g["tags"]))))
        if s > score:
            best, score = g["file"], s
    return best


# ---------- answers ----------
def _pick_errors(p, line):
    if not isinstance(p, dict):
        return ["must be an object"]
    e = []
    if line and not (isinstance(p.get("line"), int) and not isinstance(p.get("line"), bool)):
        e.append("line must be a transcript line number")
    if not isinstance(p.get("query"), str) or not p["query"].strip():
        e.append("query must be text")
    if p.get("file") is not None and not isinstance(p["file"], str):
        e.append("file must be text or null")
    if p.get("place") is not None and p["place"] not in ("left", "right", "full"):
        e.append("place must be left, right or full")
    return e


def check_answer(a):
    if a.get("id") == "music":
        if "pick" not in a:
            return ["pick required (null when nothing suits)"]
        return [] if a["pick"] is None else ["pick: " + m for m in _pick_errors(a["pick"], False)]
    picks = a.get("picks")
    if not isinstance(picks, list):
        return ["picks must be a list"]
    return ["pick %d: %s" % (k, m) for k, p in enumerate(picks) for m in _pick_errors(p, True)]


claude_step.ANSWER_CHECKS[PROMPT] = check_answer


# ---------- resolving ----------
def resolve(kind, pick, mode, notes):
    """Library-relative file for a pick (library first for mine/both, then a free download), or None."""
    query = (pick.get("query") or "").strip()
    if mode in ("mine", "both"):
        lib = library(kind)
        f = pick.get("file")
        f = f[len("/videos/library/"):] if isinstance(f, str) and f.startswith("/videos/library/") else f
        if isinstance(f, str) and f in {g["file"] for g in lib}:
            return f
        got = match(lib, query)
        if got:
            return got
    if mode in ("free", "both") and query:
        try:
            hits = free.search(kind, query, notes=notes)
        except Exception as e:
            notes.append("free %s: search failed (%s)" % (kind, type(e).__name__))
            return None
        for h in hits[:3]:
            try:
                return os.path.relpath(free.fetch(h, kind), S.LIB_HOST).replace(os.sep, "/")
            except Exception as e:      # a bad download is skipped; the next hit gets its turn
                notes.append("free %s: download failed (%s)" % (kind, type(e).__name__))
    return None


def _mode(o, kind):
    return o.get(kind) if o.get(kind) in MODES else "off"


def _line_spans(ed):
    n = len(ed.get("words") or [])
    return {l["n"]: (l["w0"], l["w1"]) for l in ed.get("lines") or []
            if isinstance(l, dict) and isinstance(l.get("w0"), int) and isinstance(l.get("w1"), int)
            and 0 <= l["w0"] <= l["w1"] < n}


WHERE_ASKS = (script.ASK_TEXT, "This note points past", "Every word this was on is cut")


def where_ask(it):
    """An ask about WHERE the item goes (an unplaced code, a note past the end, all its words cut, or any
    frame pick): its time is Ed's to give, never a guess (final review I2)."""
    p = it.get("pick")
    return ((isinstance(p, dict) and p.get("type") == "frame")
            or str(it.get("question") or "").startswith(WHERE_ASKS))


def _ask_subjects(ed):
    """broll items that ask and name a subject: [(id, subject)]."""
    out = []
    for it in ed.get("items") or []:
        p = it.get("params") or {}
        subj = p.get("subject") or p.get("query")
        if (it.get("kind") == "broll" and it.get("status") == "ask" and it.get("by") != "ed"
                and isinstance(subj, str) and subj.strip() and not p.get("file")):
            out.append((it.get("id"), subj.strip()))
    return out


def _taken(ed, kind, span):
    """An item of this kind that is not yt_media's own already covers part of the span (script codes win)."""
    return any(it.get("kind") == kind and it.get("step") != "yt_media" and S._overlap(span, S.item_span(ed, it))
               for it in ed.get("items") or [])


def _box(place):
    from . import steps_continue as sc
    box = sc.PLACES.get(place) if place in ("left", "right") else None
    return dict(box) if box else None


def run(projdir, req):
    from . import steps_continue as sc
    root, slug = req["root"], req["slug"]
    ed = edit.load(root, slug)
    o = S.options(ed)
    words = ed.get("words") or []
    n = len(words)
    modes = {k: _mode(o, k) for k in KINDS}
    spans = _line_spans(ed)
    music_file = o.get("music_file")
    if isinstance(music_file, str) and music_file.strip():
        modes["music"] = "off"          # Ed's own track: yt_first_pass lays it
    if not n or not spans:
        modes = {k: "off" for k in KINDS}
    batch = []
    if modes["broll"] != "off":
        batch.append({"id": "broll", "max": CAPS["broll"]})
    if modes["sounds"] != "off":
        batch.append({"id": "sounds", "max": CAPS["sounds"]})
    if modes["music"] != "off" and any(it.get("kind") == "music" and it.get("step") != "yt_media"
                                       for it in ed.get("items") or []):
        modes["music"] = "off"          # a music item from the script or Ed already exists: it wins
    if modes["music"] != "off":
        batch.append({"id": "music", "mood": "fits the whole video"})
    notes, new, resolved = [], [], {}
    answers = {}
    if batch:
        inputs = {"library_file": sc._write(projdir, "yt-media-library.json",
                                            {k: [g["file"] for g in library(k)] for k in KINDS}),
                  "lines_file": sc._write(projdir, "yt-media-lines.json", [
                      {k: l[k] for k in ("n", "start", "end", "text", "w0", "w1")}
                      for l in ed.get("lines") or [] if isinstance(l.get("w0"), int)])}
        got = claude_step.run_batched("yt_media", batch, PROMPT, inputs, projdir,
                                      tools=S.batch_tools(projdir))["answers"]
        answers = {a["id"]: a for a in got}
    for kind, item_kind in (("broll", "broll"), ("sounds", "sound")):
        seen = set()
        for p in (answers.get(kind) or {}).get("picks") or []:
            if len(seen) >= CAPS[kind] or p["line"] in seen or p["line"] not in spans:
                continue
            seen.add(p["line"])
            s, e = spans[p["line"]]
            e = e if kind == "broll" else s
            span = S.item_span(ed, {"start_word": s, "end_word": e, "params": {}})
            if S.blocked(ed, item_kind, span) or _taken(ed, item_kind, span):
                continue
            f = resolve(kind, p, modes[kind], notes)
            if f:
                params = {"file": f}
                box = _box(p.get("place")) if kind == "broll" else None
                if box:
                    params["box"] = box
                new.append((item_kind, s, e, params))
    mp = (answers.get("music") or {}).get("pick")
    if mp and modes["music"] != "off" and not S.blocked(ed, "music", S.item_span(ed, {"start_word": 0, "end_word": n - 1, "params": {}})):
        f = resolve("music", mp, modes["music"], notes)
        if f:
            new.append(("music", 0, n - 1, {"file": f}))
    if modes["broll"] != "off":
        for iid, subj in _ask_subjects(ed)[:ASK_MAX]:
            f = resolve("broll", {"query": subj}, modes["broll"], notes)
            if f:
                resolved[iid] = f

    picks = {}       # a subject still not found: Ed picks from similarly named clips, if there are any
    if modes["broll"] != "off":
        from . import ask_gallery
        files = ["/videos/library/" + g["file"] for g in library("broll")]
        for iid, subj in _ask_subjects(ed)[:ASK_MAX]:
            if iid not in resolved:
                cands = ask_gallery.similar(files, subj)
                if cands:
                    picks[iid] = cands

    def fn(e):
        S.drop_own(e, "yt_media")
        got = [S.add(e, "yt_media", k, s, t, params=p, status="ok", question="", by="claude", source="claude")
               for k, s, t, p in new]
        n_ok = 0
        for it in e.get("items") or []:
            if it.get("id") in resolved and it.get("status") == "ask" and it.get("by") != "ed":
                if where_ask(it):   # the clip is ready; where it goes stays Ed's question
                    it["params"] = dict(it.get("params") or {}, file=resolved[it["id"]])
                    continue
                p = {k: v for k, v in (it.get("params") or {}).items() if k not in ("query", "subject")}
                p["file"] = resolved[it["id"]]
                it["params"], it["status"], it["question"] = p, "ok", ""
                n_ok += 1
            elif (it.get("id") in picks and it.get("status") == "ask" and it.get("by") != "ed"
                  and not it.get("pick") and not where_ask(it)):
                it["pick"] = {"type": "file", "files": picks[it["id"]]}
        S.apply_cuts(e)
        # a pick whose words are all cut would become an ask; nothing found means no item and no ask
        e["items"] = [it for it in e["items"] if not (it.get("step") == "yt_media" and it.get("status") == "ask")]
        return [g for g in got if g and g.get("status") == "ok"], n_ok
    added, n_resolved = S.update(root, slug, fn)
    if notes:
        S.projects.add_needs(root, slug, list(dict.fromkeys(notes)))
    return {"ok": True, "items": len(added), "resolved_asks": n_resolved,
            "summary": "%d media picks, %d asks resolved" % (len(added), n_resolved)}
