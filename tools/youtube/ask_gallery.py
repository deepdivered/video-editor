"""Ask Ed with a frame gallery (Task 8d): when an ask item needs a time or a file, Ed picks one in a
lanshow "pick one" page (lanshow.page.build_pick) instead of Claude guessing.

An ask item may carry
  "pick": {"type": "frame", "t0": s, "t1": s}      choose a time (recording seconds); trim asks add
                                                    "side": start|end and "no_lucky": true
  "pick": {"type": "file", "files": [...]}           choose one library file (paths under videos/library)
Producers: trim (where does the show start / end: candidate lines or the head / tail window), yt_codes (a
code whose words could not be placed: CODE_WINDOW s around the words it was near; a note past the last
word: the last LATE_WINDOW s), yt_media (a b-roll subject not found: up to SIMILAR_MAX similarly named
clips) and file_picks, run by yt_preview (a file not in videos/library, the item's own ask or the one
the plan would make, never Ed's own items: up to SIMILAR_MAX similarly named files of its kind's folders;
none -> a plain ask).

build(root, slug, item) for a trim pick (side start|end) offers one card per transcript line in the window
(the frame at its first word / its last word's end, labelled "m:ss <line text>"; up to MAX_FRAMES, spread);
otherwise it grabs frames every 0.5 s across t0..t1 (at most MAX_FRAMES; a span longer than
SPREAD s gets MAX_FRAMES spread evenly), or the middle frame of each file that exists in the library,
in the video-editor container (steps_gallery._grab_one: nice 19 ffmpeg, timestamp stamp, no blur: these
are not movie frames) and publishes them to the lanshow show folder as gallery <slug>-pick-<stamp>:
gallery.json {id, kind "pick", slug, item, item_kind, type, question, cards: [{id, t, label, file, src}]}
and index.html (heading PICK A FRAME / PICK A CLIP, the item's question, one "Pick this" per card).

Step yt_pick_galleries (last step of yt_continue and yt_apply; heavy; nothing under lucky): build_all
gives each ask item with a valid pick and no gallery one gallery; item.pick gets gallery and line, Needs
"Pick: <question> → <link>". An item a re-run made anew first gets back an earlier gallery of the same
question (item kind, pick type, question) that no item uses and that was neither applied nor reported, so
an answer Ed sent there still counts. A gallery that cannot be made: Needs "Pick gallery not made:
<question>: <why>"; the item stays an ask.
answered(root, slug): galleries of not-applied picks whose answer.json is there (the runner then queues
one yt_apply request). orphans(root, slug): answered galleries no item uses (the runner, while the
project is idle: one Needs line "Pick answer not used (the question was asked again): <q>", .orphan-seen).
apply_impl (step yt_apply_picks): Ed's pick -> frame: the item starts at the picked time (params.t0; params.t1 from the pick's
intended length: "len" s, "len": "line", music "until": "stop", else the item's old length; a time inside
a cut moves out of it with a Needs line; start/end words = the words nearest those times);
a trim ask snaps to line edges like trim.items: start -> cut 0 .. START_PAD
before the first word of the line at / after t; end -> cut from END_PAD after the last word of the line at /
before t to the end (no line there: t itself); file: params.file; status ok, by "ed" (final: later re-runs never change it),
pick.applied. Applied once only (pick.applied is written with the change); an answer for an item no
longer an ask, Ed's own, or naming no card of the gallery changes nothing: one Needs line "Pick answer
not used: ...". A second send is lanshow's late file (the runner's late-answer line). The gallery's
"Pick:" line goes; the fresh preview that follows replaces the "Ask:" and "Preview ready:" lines.
lucky_picks (yt_preview with options.lucky): never a gallery: frame -> the middle time (within the
recording), file -> the first file that exists; status ok (by unchanged: Claude's choice), Needs
"Lucky: picked <what> for: <q>". no_lucky picks (trim) stay asks, so the lucky pass leaves them out.
"""
import datetime
import difflib
import json
import os
import re
import shutil

from jobrun import checklist as cl
from jobrun import gallery as jgallery
from jobrun import steps_gallery as sg
from lanshow import page

from . import edit, plan, trim
from . import steps as S

KIND = "pick"
EVERY = 0.5
MAX_FRAMES = 40
SPREAD = 20.0
END_PAD = 0.05            # a frame asked for at the very end of the recording may not decode
TITLES = {"frame": ("PICK A FRAME", "Tap ✅ Pick this under the frame you want, then Send my pick."),
          "file": ("PICK A CLIP", "Tap ✅ Pick this under the one you want, then Send my pick.")}
NEEDS = "Pick: %s → %s"
NOT_MADE = "Pick gallery not made: %s: %s"
NOT_USED = "Pick answer not used (%s): %s"
LUCKY = "Lucky: picked %s for: %s"
ORPHAN = "Pick answer not used (the question was asked again): %s"
ORPHAN_SEEN = ".orphan-seen"
MOVED = "Picked time %s for %s is inside a cut: moved to %s"
DEFAULT_LEN = 4.0         # a picked item with no length of its own and no line left to run to
MIN_LINE_LEFT = 1.0
LINE_LABEL = 80           # characters of a line shown under a trim card
NOT_FOUND = ("File not found in videos/library", "File not in videos/library", "File not in the videos folder")
SIMILAR_MAX = 6
SIMILAR_CUT = 0.7         # difflib ratio of two name words that makes a file "similarly named"
CODE_WINDOW = 10.0        # an unplaced code: frames this far either side of the words it was near
LATE_WINDOW = 20.0        # a note past the last word: the last 20 s
FILE_DIRS = {"picture": ("photos", "stickers"), "broll": ("broll",), "sound": ("sounds",),
             "music": ("music",), "intro": ("intro",), "outro": ("outro",)}


def _grab(movie, t, path):
    return sg._grab_one(movie, t, path)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float("inf"), float("-inf")) else None


def frame_times(t0, t1, dur=None):
    """Every EVERY s from t0 to t1 (both ends), clamped to the recording; over SPREAD s: MAX_FRAMES evenly."""
    hi = max(0.0, dur - END_PAD) if dur else None
    a, b = max(0.0, min(t0, t1)), max(t0, t1)
    if hi is not None:
        a, b = min(a, hi), min(b, hi)
    n = int((b - a) / EVERY + 1e-6)
    out = [round(a + EVERY * k, 3) for k in range(n + 1)]
    if b - out[-1] > 1e-6:
        out.append(round(b, 3))
    if b - a > SPREAD + 1e-6 or len(out) > MAX_FRAMES:
        return [round(a + (b - a) * k / (MAX_FRAMES - 1), 3) for k in range(MAX_FRAMES)]
    return out


def lib_files(files):
    """[(container path, host path)] of the listed files that are in a library folder and exist."""
    out = []
    for f in files if isinstance(files, list) else []:
        c = plan.media_path(f.strip()) if isinstance(f, str) and f.strip() else None
        if c and os.path.isfile(S.LIB_HOST + c[len(plan.LIBRARY):]) and c not in [x for x, _ in out]:
            out.append((c, S.LIB_HOST + c[len(plan.LIBRARY):]))
    return out


def pick_of(it):
    """The item's pick when it is a usable one, else None."""
    p = it.get("pick")
    if not isinstance(p, dict):
        return None
    if p.get("type") == "frame" and _num(p.get("t0")) is not None and _num(p.get("t1")) is not None:
        return p
    if p.get("type") == "file" and isinstance(p.get("files"), list) and p["files"]:
        return p
    return None


def _length(cpath):
    """Seconds of a library file (0 for a picture or anything ffprobe cannot read)."""
    try:
        return float(S.probe(cpath).get("dur") or 0)
    except (cl.Invalid, ValueError, TypeError, OSError):
        return 0.0


def _line_edges(ed):
    """[(line, first word t0, last word t1)] of the transcript lines with words."""
    words, out = ed.get("words") or [], []
    for ln in ed.get("lines") or []:
        w0, w1 = ln.get("w0"), ln.get("w1")
        if (isinstance(w0, int) and isinstance(w1, int) and not isinstance(w0, bool)
                and 0 <= w0 <= w1 < len(words)):
            out.append((ln, words[w0]["t0"], words[w1]["t1"]))
    return out


def _trim_cards(ed, p):
    """A trim pick (final review I7): one card per transcript line in the window, at the line's first word
    (start side) or its last word's end (end side), labelled with the line; over MAX_FRAMES lines: spread."""
    lo, hi = sorted((_num(p["t0"]), _num(p["t1"])))
    dur = S.duration(ed)
    side = p.get("side")
    got = [(ln, a if side == "start" else b) for ln, a, b in _line_edges(ed)]
    got = [(ln, t) for ln, t in got if lo - 1e-6 <= t <= hi + 1e-6]
    if len(got) > MAX_FRAMES:
        got = [got[round(k * (len(got) - 1) / (MAX_FRAMES - 1))] for k in range(MAX_FRAMES)]
    _, movie = S.source_paths(ed)
    return [{"t": round(min(t, max(0.0, dur - END_PAD)), 3),
             "label": "%s %s" % (S.mmss(t), " ".join(str(ln.get("text") or "").split())[:LINE_LABEL]),
             "movie": movie, "src": None} for ln, t in got]


def _cards(ed, p):
    if p["type"] == "frame" and p.get("side") in ("start", "end"):
        cards = _trim_cards(ed, p)
        if cards:
            return cards
    if p["type"] == "frame":
        _, movie = S.source_paths(ed)
        return [{"t": t, "label": jgallery.ts(t, 1), "movie": movie, "src": None}
                for t in frame_times(_num(p["t0"]), _num(p["t1"]), S.duration(ed))]
    out = []
    for c, _ in lib_files(p["files"]):
        t = round(_length(c) / 2.0, 3)
        out.append({"t": t, "label": os.path.basename(c), "movie": c, "src": c})
    if not out:
        raise cl.Invalid(["none of the files is in videos/library"])
    return out


def _publish(gid, slug, it, p, cards):
    d = os.path.join(sg.SHOW_ROOT, gid)
    os.makedirs(d, exist_ok=True)
    os.chmod(d, 0o2775)
    rows = []
    for c in cards:
        name = None
        if c.get("path"):
            name = c["id"] + ".jpg"
            shutil.copyfile(c["path"], os.path.join(d, name))
            os.chmod(os.path.join(d, name), 0o664)
        rows.append({"id": c["id"], "t": c["t"], "label": c["label"], "file": name, "src": c["src"]})
    title, help_ = TITLES[p["type"]]
    q = it.get("question") or ""
    made_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sg._write_atomic(os.path.join(d, "gallery.json"), json.dumps(
        {"id": gid, "kind": KIND, "slug": slug, "item": it.get("id"), "item_kind": it.get("kind"),
         "type": p["type"], "question": q,
         "cards": rows, "scenes": 1, "made_at": made_at}, ensure_ascii=False, indent=1))
    sg._write_atomic(os.path.join(d, "index.html"), page.build_pick(rows, q, title=title, help=help_))


def build(root, slug, item):
    """Grab and publish the pick gallery for one ask item (no edit.json change) -> gallery id."""
    p = pick_of(item)
    if p is None:
        raise cl.Invalid(["the item has no usable pick"])
    ed = edit.load(root, slug)
    cards = _cards(ed, p)
    base = os.path.join(root, slug)
    gid = sg._gid(slug, base, KIND)
    scratch = os.path.join(base, "scratch", sg.FOLDER, gid)
    os.makedirs(scratch, exist_ok=True)
    try:
        for k, c in enumerate(cards, 1):
            c["id"] = "c%d" % k
            path = os.path.join(scratch, c["id"] + ".jpg")
            c["path"] = path if _grab(c["movie"], c["t"], path) else None
        if p["type"] == "frame":
            cards = [c for c in cards if c["path"]]
            for k, c in enumerate(cards, 1):   # ids stay c1..cN, the file names follow them
                c["id"] = "c%d" % k
        if not any(c["path"] for c in cards):
            raise cl.Invalid(["no frame could be grabbed"])
        _publish(gid, slug, item, p, cards)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return gid


def build_all(root, slug):
    """A gallery for each ask item with a pick and none yet; Needs lines. -> [gallery ids]."""
    ed = edit.load(root, slug)
    todo = [it for it in ed.get("items") or [] if it.get("status") == "ask" and pick_of(it)
            and not it["pick"].get("gallery")]
    made, needs = [], []
    taken = _referenced(ed)
    for it in todo:
        q = it.get("question") or ""
        gid = _earlier(slug, it, taken)   # the same question asked again (a re-run made the item anew)
        if gid is None:
            try:
                gid = build(root, slug, it)
            except Exception as e:   # one item's gallery never stops the others
                why = "; ".join(e.errors) if isinstance(e, cl.Invalid) else "%s: %s" % (type(e).__name__, e)
                needs.append(NOT_MADE % (q, why[:300]))
                continue
        taken.add(gid)
        line = NEEDS % (q, sg.url_of(gid))

        def fn(e, iid=it.get("id"), gid=gid, line=line):
            for x in e.get("items") or []:
                if x.get("id") == iid and isinstance(x.get("pick"), dict) and not x["pick"].get("gallery"):
                    x["pick"] = dict(x["pick"], gallery=gid, line=line)
                    return True
            return False
        if S.update(root, slug, fn):
            made.append(gid)
            needs.append(line)
    if needs:
        S.projects.add_needs(root, slug, needs)
    return made


def _referenced(ed):
    return {it["pick"]["gallery"] for it in ed.get("items") or []
            if isinstance(it.get("pick"), dict) and isinstance(it["pick"].get("gallery"), str)}


def _pick_dirs(slug):
    """[(gid, gallery.json)] of this project's pick galleries, newest first."""
    try:
        names = sorted((n for n in os.listdir(sg.SHOW_ROOT) if n.startswith(slug + "-" + KIND + "-")), reverse=True)
    except OSError:
        return []
    out = []
    for gid in names:
        g = sg._read_dict(os.path.join(sg.SHOW_ROOT, gid, "gallery.json"))
        if g and g.get("kind") == KIND and g.get("slug") == slug:
            out.append((gid, g))
    return out


def _spent(gid):
    """Applied before, or already reported as not used: never linked or reported again."""
    d = os.path.join(sg.SHOW_ROOT, gid)
    try:
        names = os.listdir(d)
    except OSError:
        return True
    return ORPHAN_SEEN in names or any(n.startswith("answer-applied-") for n in names)


def _earlier(slug, it, taken):
    """An unapplied gallery made for the same question (item kind, pick type, question) that no item uses."""
    p = it.get("pick") or {}
    for gid, g in _pick_dirs(slug):
        if (gid not in taken and g.get("item_kind") == it.get("kind") and g.get("type") == p.get("type")
                and g.get("question") == (it.get("question") or "") and not _spent(gid)):
            return gid
    return None


def orphans(root, slug):
    """[(gid, question)]: answered pick galleries no item uses, not applied and not reported yet."""
    try:
        taken = _referenced(edit.load(root, slug))
    except (OSError, ValueError):
        return []
    return [(gid, g.get("question") or "") for gid, g in _pick_dirs(slug)
            if gid not in taken and os.path.isfile(os.path.join(sg.SHOW_ROOT, gid, "answer.json"))
            and not _spent(gid)]


def mark_orphan(gid):
    with open(os.path.join(sg.SHOW_ROOT, gid, ORPHAN_SEEN), "w", encoding="utf-8") as f:
        f.write("answer.json\n")


# ---------- the yt_pick_galleries step ----------
def pick_galleries_impl(projdir, req):
    """After yt_preview (yt_continue, yt_apply): a pick gallery for each ask item with a pick (never lucky)."""
    root, slug = req["root"], req["slug"]
    if S.options(edit.load(root, slug)).get("lucky") is True:
        return {"ok": True, "galleries": [], "summary": "lucky: Claude picks, no gallery"}
    made = build_all(root, slug)
    if made:
        S.projects.job_update(root, slug, log="pick galleries for Ed: %s" % ", ".join(made))
    return {"ok": True, "galleries": made, "summary": "%d pick galler%s" % (len(made), "y" if len(made) == 1 else "ies")}


# ---------- similar files (file picks for a file that is not there) ----------
def _toks(s):
    out = []
    for t in re.split(r"[^a-z0-9]+", str(s or "").lower()):
        if len(t) >= 2 and not t.isdigit():
            out.append(t)
    return out


def library_files(dirs):
    """Container paths of the files in these library folders (dotfiles, licence notes, partial downloads
    and free downloads without their licence file left out)."""
    out = []
    for d in dirs:
        for dirpath, dirnames, names in os.walk(os.path.join(S.LIB_HOST, d)):
            dirnames[:] = sorted(n for n in dirnames if not n.startswith("."))
            for n in sorted(names):
                if n.startswith(".") or n.endswith((".license.json", ".part", ".tmp")):
                    continue
                if os.path.basename(dirpath) == "free" and not os.path.isfile(os.path.join(dirpath, n + ".license.json")):
                    continue
                rel = os.path.relpath(os.path.join(dirpath, n), S.LIB_HOST).replace(os.sep, "/")
                out.append(plan.LIBRARY + "/" + rel)
    return out


def similar(files, query, limit=SIMILAR_MAX):
    """Up to `limit` of `files` whose name words come close to the query's (best first)."""
    want = _toks(os.path.splitext(os.path.basename(str(query or "")))[0]) or _toks(query)
    scored = []
    for f in files:
        rel = f[len(plan.LIBRARY) + 1:] if f.startswith(plan.LIBRARY + "/") else f
        have = _toks(os.path.splitext(rel.split("/", 1)[-1])[0])
        s = max((difflib.SequenceMatcher(None, a, b).ratio() for a in want for b in have), default=0.0)
        if s >= SIMILAR_CUT:
            scored.append((-s, f))
    return [f for _, f in sorted(scored)[:limit]]


def file_picks(ed):
    """Items whose file is not in videos/library get a file pick of similarly named library files, if any:
    an ask "File not found ..." gets the pick; an ok item whose file is missing (the plan would ask) becomes
    that ask with the pick. Nothing similar: unchanged (a plain ask). Mutates ed; returns the count."""
    n = 0
    for it in ed.get("items") or []:
        kind, p = it.get("kind"), it.get("params") or {}
        if kind not in FILE_DIRS or pick_of(it) or p.get("stop") or it.get("by") == "ed":   # Ed's: the plan asks
            continue
        name = p.get("file") or p.get("query")
        if not isinstance(name, str) or not name.strip():
            continue
        if it.get("status") == "ask":
            if not str(it.get("question") or "").startswith(NOT_FOUND):
                continue
        elif it.get("status") != "ok" or lib_files([name]):
            continue
        elif plan.item_path(name) is not None and plan.media_path(name) is None:   # a file outside the library folders that the plan accepts
            continue
        cands = similar(library_files(FILE_DIRS[kind]), name)
        if not cands:
            continue
        if it.get("status") == "ok":
            it.update(status="ask", question="File not in videos/library: %s" % name)
        it["pick"] = {"type": "file", "files": cands}
        n += 1
    return n


def frame_pick(t0, t1):
    return {"type": "frame", "t0": round(max(0.0, t0), 3), "t1": round(max(0.0, t1), 3)}


# ---------- answers ----------
def answered(root, slug):
    """Gallery ids of not-applied picks whose answer.json is there."""
    try:
        ed = edit.load(root, slug)
    except (OSError, ValueError):
        return []
    out = []
    for it in ed.get("items") or []:
        p = it.get("pick")
        gid = p.get("gallery") if isinstance(p, dict) else None
        if (isinstance(gid, str) and gid and "/" not in gid and gid not in (".", "..") and not p.get("applied")
                and os.path.isfile(os.path.join(sg.SHOW_ROOT, gid, "answer.json"))):
            out.append(gid)
    return out


def nearest_word(words, t):
    best, k = None, 0
    for i, w in enumerate(words):
        d = 0.0 if w["t0"] <= t <= w["t1"] else min(abs(w["t0"] - t), abs(w["t1"] - t))
        if best is None or d < best:
            best, k = d, i
    return k


def _length_end(ed, p, t, a, b):
    """Where an item picked to start at t ends (None: the end of the video), from its pick (final review I3):
    "len" seconds; "len": "line" -> the end of the transcript line holding t (DEFAULT_LEN when under
    MIN_LINE_LEFT of it is left); "until": "stop" -> the first of "stops" after t, else the end; otherwise
    the item's previous length b - a."""
    L = p.get("len")
    if _num(L) is not None and not isinstance(L, bool) and _num(L) > 0:
        return t + _num(L)
    if p.get("until") == "stop":
        later = [x for x in (_num(v) for v in p.get("stops") or []) if x is not None and x > t + 1e-6]
        return min(later) if later else None
    if L == "line":
        line = next((ln for ln in ed.get("lines") or [] if _num(ln.get("start")) is not None
                     and _num(ln.get("end")) is not None and _num(ln["start"]) <= t < _num(ln["end"])), None)
        if line is not None and _num(line["end"]) - t >= MIN_LINE_LEFT:
            return _num(line["end"])
        return t + DEFAULT_LEN
    return t + max(0.0, b - a)


def _cuts(ed, it):
    """Sorted, merged (t0, t1) of the ok cuts other than it."""
    spans = sorted(S.item_span(ed, x) for x in ed.get("items") or []
                   if x is not it and x.get("kind") == "cut" and x.get("status") == "ok")
    out = []
    for a, b in spans:
        if b <= a:
            continue
        if out and a <= out[-1][1] + 1e-6:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def set_time(ed, it, t):
    """The item starts at t (recording seconds) and runs its intended length (_length_end); pinned to the
    nearest word. A t inside an ok cut moves to the first kept moment after it (a cut that runs to the end:
    the item ends where it starts) -> a Needs line saying so, else None (final review I3).
    A trim ask (a cut whose pick has a side) snaps to transcript line edges (final review I7): start -> cut
    0 .. START_PAD before the first word of the line at / after t; end -> cut from END_PAD after the last word
    of the line at / before t to the end; no such line: t itself."""
    words = ed.get("words") or []
    side = (it.get("pick") or {}).get("side")
    if it.get("kind") == "cut" and side in ("start", "end"):
        p = dict(it.get("params") or {})
        edges = _line_edges(ed)
        if side == "start":   # the cut ends START_PAD before the first word of the line at / after t
            nxt = next(((ln, a) for ln, a, _ in edges if a >= t - 1e-3), None)
            if nxt:
                w0 = nxt[0]["w0"]
                p["t0"], p["t1"] = 0.0, round(max(0.0, nxt[1] - trim.START_PAD), 6)
                it["start_word"], it["end_word"] = 0, max(0, w0 - 1)
            else:
                p["t0"], p["t1"] = 0.0, round(t, 3)
                if words:
                    it["start_word"], it["end_word"] = 0, S._before(words, t)
        else:                 # it starts END_PAD after the last word of the line at / before t
            prev = [(ln, b) for ln, _, b in edges if b <= t + 1e-3]
            if prev:
                w1 = prev[-1][0]["w1"]
                p["t0"], p["t1"] = round(prev[-1][1] + trim.END_PAD, 6), None
                it["start_word"], it["end_word"] = min(w1 + 1, len(words) - 1), len(words) - 1
            else:
                p["t0"], p["t1"] = round(t, 3), None
                if words:
                    it["start_word"], it["end_word"] = min(nearest_word(words, t), len(words) - 1), len(words) - 1
        it["params"] = p
        return None
    a, b = S.item_span(ed, it)
    dur = S.duration(ed)
    pk = it.get("pick") if isinstance(it.get("pick"), dict) else {}
    t0, note, before = t, None, None
    for c0, c1 in _cuts(ed, it):
        if c0 - 1e-6 <= t0 < c1 - 1e-6:
            if c1 < dur - END_PAD:
                t0 = c1
            else:
                before = c0
            break
    t1 = _length_end(ed, pk, t0, a, b)
    if before is not None:      # nothing is kept after this cut: the item ends where the cut starts
        span = (dur if t1 is None else t1) - t0
        t0, t1 = max(0.0, before - span), before
    if t0 != t:
        note = MOVED % (S.mmss(t), it.get("kind"), S.mmss(t0))
    p = dict(it.get("params") or {})
    p["t0"] = round(t0, 3)
    p["t1"] = None if t1 is None else round(min(dur, t1), 3)
    if words:
        it["start_word"] = nearest_word(words, t0)
        it["end_word"] = (len(words) - 1 if t1 is None
                          else max(it["start_word"], nearest_word(words, max(t0, min(dur, t1) - 1e-3))))
    it["params"] = p
    return note


def _resolve(it, card, shown):
    """Apply one card to the item (status ok). False when the card does not fit the item's pick."""
    p = it.get("pick") or {}
    if p.get("type") != shown.get("type"):
        return False
    if p.get("type") == "frame":
        return _num(card.get("t")) is not None
    src = card.get("src")
    return bool(src) and src in [c for c, _ in lib_files([src])]


def _apply_one(e, gid, shown, answer, done):
    """In edit.json e: the item of gallery gid gets Ed's pick. -> (Needs lines to add, item or None)."""
    it = next((x for x in e.get("items") or [] if isinstance(x.get("pick"), dict)
               and x["pick"].get("gallery") == gid), None)
    if it is None:
        return [], None
    if it["pick"].get("applied"):
        done.append(gid)
        return [], None
    q = it.get("question") or ""
    cards = {c.get("id"): c for c in shown.get("cards") or [] if isinstance(c, dict)}
    card = cards.get(answer.get("pick")) if isinstance(answer.get("pick"), str) else None
    why = None
    if it.get("status") != "ask" or it.get("by") == "ed":
        why = "the item was already answered"
    elif card is None or not _resolve(it, card, shown):
        why = "the pick names nothing in the gallery"
    it["pick"] = dict(it["pick"], applied=True)
    done.append(gid)
    if why:
        return [NOT_USED % (why, q)], None
    moved = None
    if it["pick"]["type"] == "frame":
        moved = set_time(e, it, _num(card["t"]))
    else:
        it["params"] = dict(it.get("params") or {}, file=card["src"])
    it.update(status="ok", question="", by="ed")
    it["pick"]["answer"] = card["id"]
    return [moved] if moved else [], it


def _keep_copy(gid):
    d = os.path.join(sg.SHOW_ROOT, gid)
    try:
        if any(n.startswith("answer-applied-") for n in os.listdir(d)):
            return
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        shutil.copyfile(os.path.join(d, "answer.json"), os.path.join(d, "answer-applied-%s.json" % stamp))
    except OSError:
        pass


def apply_impl(projdir, req):
    """Step yt_apply_picks: Ed's answers to req["galleries"] applied to edit.json in one update."""
    root, slug = req["root"], req["slug"]
    gids = [g for g in req.get("galleries") or [] if isinstance(g, str) and g and "/" not in g
            and g not in (".", "..")]
    got = {}
    for gid in gids:   # an unreadable or foreign gallery still marks its pick applied (never queued again)
        d = os.path.join(sg.SHOW_ROOT, gid)
        shown, answer = sg._read_dict(os.path.join(d, "gallery.json")), sg._read_dict(os.path.join(d, "answer.json"))
        if not (shown and shown.get("slug") == slug and shown.get("kind") == KIND):
            shown = {}
        got[gid] = (shown, answer or {})

    def fn(e):
        needs, items, done = [], [], []
        for gid, (shown, answer) in got.items():
            n, it = _apply_one(e, gid, shown, answer, done)
            needs += n
            if it is not None:
                items.append(it)
        return needs, [dict(i) for i in items], done
    needs, items, done = S.update(root, slug, fn)
    for gid in done:
        _keep_copy(gid)
    job = S.projects.load(root, slug).get("job") or {}
    S.projects.remove_needs(root, slug, [n for n in job.get("needs") or []   # Ask:/Preview: the next preview
                                         if isinstance(n, str) and n.startswith("Pick: ") and any(g in n for g in done)])
    if needs:
        S.projects.add_needs(root, slug, needs)
    lines = ["picked %s for item %s" % (S.mmss(i["params"]["t0"] or 0) if i["pick"]["type"] == "frame"
                                        else os.path.basename(i["params"]["file"]), i.get("id")) for i in items]
    if lines:
        S.projects.job_update(root, slug, log=lines)
    return {"ok": True, "applied": len(items), "not_used": len(needs), "galleries": done,
            "summary": "; ".join(lines + needs) or "nothing to apply"}


# ---------- lucky ----------
def lucky_picks(ed):
    """Claude's choice for every ask item with a pick (no gallery). Mutates ed; returns Needs lines."""
    lines = []
    for it in ed.get("items") or []:
        p = pick_of(it)
        if it.get("status") != "ask" or p is None or it.get("by") == "ed" or p.get("no_lucky"):
            continue   # no_lucky (trim): a guessed cut could lose part of the show; lucky leaves it out
        q = it.get("question") or ""
        if p["type"] == "frame":
            t = (_num(p["t0"]) + _num(p["t1"])) / 2.0
            t = max(0.0, min(t, S.duration(ed) - END_PAD))
            moved = set_time(ed, it, t)
            if moved:
                lines.append(moved)
            what = "the frame at %s" % S.mmss(t)
        else:
            found = lib_files(p["files"])
            if not found:
                continue        # nothing to pick: the lucky pass leaves it out with its own line
            it["params"] = dict(it.get("params") or {}, file=found[0][0])
            what = os.path.basename(found[0][0])
        it.update(status="ok", question="")
        it["pick"] = dict(it["pick"], lucky=True)
        lines.append(LUCKY % (what, q))
    return lines
