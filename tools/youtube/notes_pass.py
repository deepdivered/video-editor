"""yt_notes: Claude works through Ed's open notes on the timeline (part C, Task 2).

pending(ed)       the notes to process: open and with thread lines Claude has not read (len(thread) > seen).
batch_item(...)   one note as Claude sees it: the thread, the item it sits on, the items made for it, the
                  words around it (and a still when Ed pointed at the picture).
check_answer(a)   shape of one answer {"id", "status", "reply", "changes": [add | change | remove]}.
apply(ed, answers, now, resolve)
                  checks and applies the answers note by note, in note order. All changes of a note apply or
                  none do; a refused note stays open with the reason as its reply. Claude may change or remove
                  only the note's own item and the items made for that note, and never one Ed moved by hand
                  (by "ed") unless it is the item the note sits on. Added items carry note, by "claude",
                  source "claude", step "yt_notes". The pass never makes an ask item, never touches options,
                  words or look, and never removes a note.
run(projdir, req) the job step: one Claude batch, files found before the edit is saved (resolve is called
                  outside steps.update), then one update. Nothing is asked of Claude when no note is pending.
"""
import copy
import datetime
import os
import re
import subprocess

from jobrun import checklist as cl
from jobrun import claude_step

from . import edit, media, mediarules, plan, ytjobs
from . import steps as S
from . import steps_continue as sc

STEP = "yt_notes"
PROMPT = os.path.join(S.HERE, "prompts", "notes")
NEAR_SECONDS = 45.0
SAID_MAX = 60
REPLY_MAX = 300
STILL_WIDTH = 960
STILL_TIMEOUT = 120
ADD_KINDS = ("cut", "mute", "text", "picture", "broll", "sound", "music")
KEYS = {"text": ("text", "place", "box"), "picture": ("file", "place", "box", "layer"),
        "broll": ("file", "query", "place", "box", "layer", "sound"),
        "sound": ("file", "query"), "music": ("file", "query")}
FOLDER = {"broll": "broll", "sound": "sounds", "music": "music"}     # where media.resolve looks
NEEDS_FILE = ("picture", "broll", "sound", "music")


class Refuse(Exception):
    """A change the code will not make; the message is the plain-words reply to Ed."""


# ---------- which notes ----------
def _seen(n):
    s = n.get("seen")
    return s if isinstance(s, int) and not isinstance(s, bool) and s > 0 else 0


def pending(ed):
    """Open notes with thread lines Claude has not read, in list order."""
    return [n for n in ed.get("notes") or []
            if isinstance(n, dict) and n.get("status") == "open"
            and isinstance(n.get("thread"), list) and len(n["thread"]) > _seen(n)]


def note_state(n):
    """"done"; "new" (Claude has not read the latest thread lines: also a note Ed never sent); "needs you" (read,
    answered, waiting for Ed); "open" (read, no answer)."""
    if n.get("status") == "done":
        return "done"
    thread = n.get("thread") if isinstance(n.get("thread"), list) else []
    if len(thread) > _seen(n):
        return "new"
    return "needs you" if isinstance(n.get("reply"), str) and n["reply"].strip() else "open"


def needing_you(ed):
    """The notes waiting for Ed's answer."""
    return [n for n in ed.get("notes") or [] if isinstance(n, dict) and note_state(n) == "needs you"]


# ---------- what Claude sees ----------
def _find(ed, iid):
    for it in ed.get("items") or []:
        if it.get("id") == iid:
            return it
    return None


def _said(ed, it):
    t0, t1 = S.item_span(ed, it)
    got = [w["w"] for w in ed.get("words") or [] if w["t0"] < t1 and w["t1"] > t0]
    return " ".join(got[:SAID_MAX]) + (" ..." if len(got) > SAID_MAX else "")


def _view(ed, it):
    t0, t1 = S.item_span(ed, it)
    out = {"id": it.get("id"), "kind": it.get("kind"), "start_word": it.get("start_word"),
           "end_word": it.get("end_word"), "t0": round(t0, 2), "t1": round(t1, 2), "said": _said(ed, it),
           "params": it.get("params") or {}}
    if it.get("status") == "ask":
        out["status"], out["question"] = "ask", it.get("question") or ""
    return out


def batch_item(ed, note, still):
    """One note for Claude: {"id", "at", "thread", "new_from", "last_reply", "target", "made", "near",
    "point", "still"} (plus "word" and "target_gone")."""
    nid = note.get("id")
    at = note.get("t") if isinstance(note.get("t"), (int, float)) and not isinstance(note.get("t"), bool) else 0.0
    tgt = _find(ed, note.get("target")) if note.get("target") else None
    made = [dict(_view(ed, it), locked=it.get("by") == "ed") for it in ed.get("items") or []
            if it.get("note") == nid and it is not tgt]
    near = [[i, w["w"], round(w["t0"], 2)] for i, w in enumerate(ed.get("words") or [])
            if abs(w["t0"] - at) <= NEAR_SECONDS]
    x, y = note.get("x"), note.get("y")
    return {"id": nid, "at": round(at, 2), "word": note.get("word"),
            "thread": [str(l.get("text")) for l in note.get("thread") or [] if isinstance(l, dict)],
            "new_from": _seen(note), "last_reply": note.get("reply") or "",
            "target": _view(ed, tgt) if tgt else None,
            "target_gone": bool(note.get("target")) and tgt is None,
            "made": made, "near": near,
            "point": {"x": x, "y": y} if x is not None and y is not None else None,
            "still": still}


def grab_still(projdir, ed, note):
    """A 960 px wide JPEG of the picture at the note's time, in the run's scratch folder, through the container
    -> its host path, or None (no pointer, no recording, ffmpeg failed or timed out)."""
    if note.get("x") is None or note.get("y") is None:
        return None
    t = note.get("t")
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return None
    out = os.path.join(os.path.abspath(projdir), "scratch", "yt-notes-%s.jpg" % re.sub(r"[^A-Za-z0-9_-]", "", str(note.get("id"))))
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        _, movie = S.source_paths(ed)
        r = S._exec(["ffmpeg", "-v", "error", "-y", "-ss", "%.3f" % max(0.0, float(t)), "-i", movie,
                     "-frames:v", "1", "-vf", "scale=%d:-2" % STILL_WIDTH, "-q:v", "3",
                     claude_step.container_path(out)], timeout=STILL_TIMEOUT)
    except (OSError, subprocess.SubprocessError, cl.Invalid):
        return None
    return out if r.returncode == 0 and os.path.isfile(out) else None


# ---------- the answer ----------
def _changes_errors(changes):
    if not isinstance(changes, list):
        return ["changes must be a list"]
    e = []
    for k, c in enumerate(changes):
        who = "change %d" % k
        if not isinstance(c, dict):
            e.append("%s must be an object" % who)
            continue
        do = c.get("do")
        if do not in ("add", "change", "remove"):
            e.append("%s: do must be add, change or remove" % who)
            continue
        if do == "add" and not isinstance(c.get("kind"), str):
            e.append("%s: add needs a kind" % who)
        if do in ("change", "remove") and not isinstance(c.get("item"), str):
            e.append("%s: %s needs the item id" % (who, do))
        if "params" in c and not isinstance(c["params"], dict):
            e.append("%s: params must be an object" % who)
    return e


def check_answer(a):
    """{"id", "status": done|open, "reply": one line, "changes": [...]}. Only the shape is checked here; a word
    index, item id, file or kind that does not fit is refused by apply, which leaves that note open."""
    e = []
    if a.get("status") not in ("done", "open"):
        e.append("status must be done or open")
    r = a.get("reply")
    if not isinstance(r, str) or not r.strip():
        e.append("reply must be a short line for Ed")
    return e + _changes_errors(a.get("changes"))


claude_step.ANSWER_CHECKS[PROMPT] = check_answer


# ---------- applying ----------
def _one_line(s):
    s = " ".join(str(s or "").split())
    return s if len(s) <= REPLY_MAX else s[:REPLY_MAX - 3].rstrip() + "..."


def _say(v):
    """A value as Ed may read it: short text, never the look of an object."""
    return " ".join(v.split())[:40] if isinstance(v, str) else "that"


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _what(ed, it):
    return "the %s at %s" % (it.get("kind"), S.mmss(S.item_span(ed, it)[0]))


def _span(ed, a, b):
    n = len(ed.get("words") or [])
    if not (_int(a) and _int(b) and 0 <= a <= b < n):
        raise Refuse("I can't place that. Tell me which words it should sit on, then reply here."
                     if n else "There are no words to place it on yet.")


TEXT_FULL = {"x": 0.05, "y": 0.05, "w": 0.9, "h": 0.9}      # "full" on a text (a picture or clip has no box for it)


def _fq(given):
    """(query, file) of a params dict, stripped one way for everyone: query "" when none, file None when none."""
    q, f = given.get("query"), given.get("file")
    return (q.strip() if isinstance(q, str) else ""), (f.strip() if isinstance(f, str) and f.strip() else None)


def _clean(kind, given):
    """Params Claude gave -> ({key: value | None to remove}, file, query). Unknown settings are refused."""
    allowed = KEYS.get(kind, ())
    out = {}
    query, file = _fq(given)
    query = query or None
    for k, v in given.items():
        if k not in allowed:
            raise Refuse("I can't set %s on a %s. Tell me what else I can change, then reply here." % (_say(k), kind) if allowed
                         else "A %s has no settings to change." % kind)
        if k == "file":
            out["file"] = file if v is not None else None
        elif k == "query":
            pass
        elif v is None:
            out[k] = None
        elif k == "text":
            try:
                out[k] = edit.item_text(v.strip() if isinstance(v, str) else v)
            except ValueError:
                raise Refuse("What should the text say?")
        elif k == "layer":
            if v not in ("front", "behind"):
                raise Refuse("Should it go in front of you or behind you? Reply here.")
            out[k] = v
        elif k == "sound":
            if not isinstance(v, bool):
                raise Refuse("Should the clip keep its own sound, yes or no? Reply here.")
            out[k] = v
    if given.get("place") is not None and not (isinstance(given["place"], str) and given["place"].strip().lower() in sc.PLACES):
        raise Refuse("I don't know that place; use left, right, top, lower third or full.")
    if given.get("box") is not None:          # a real box wins over place, whatever the key order
        try:
            out["box"] = edit.box_value(given["box"])
        except ValueError:
            raise Refuse("I couldn't place it there. Tell me where (left, right, top, lower third or full), then reply here.")
    elif given.get("place") is not None:      # place wins over a null box; "full" has no box
        place = given["place"].strip().lower() if isinstance(given["place"], str) else None
        if place not in sc.PLACES:
            raise Refuse("I don't know that place; use left, right, top, lower third or full.")
        out["box"] = dict(sc.PLACES[place]) if sc.PLACES[place] else (dict(TEXT_FULL) if kind == "text" else None)
    elif "box" in given or "place" in given:
        out["box"] = None
    return out, file, query


FILE_TYPES = {"picture": mediarules.KINDS["picture"], "broll": mediarules.KINDS["video"],      # one list of file types (mediarules)
              "sound": mediarules.KINDS["audio"], "music": mediarules.KINDS["audio"]}


def _fits(kind, c):
    """The library file c (/videos/library/<folder>/...) sits in a folder of this kind and has a fitting type."""
    rel = c[len(plan.LIBRARY) + 1:]
    return rel.split("/", 1)[0] in sc.FILE_DIRS[kind] and rel.lower().endswith(FILE_TYPES[kind])


def _file(kind, file, query, resolve):
    """The library path (/videos/library/...) for what Claude named, or Refuse with a question for Ed."""
    named = file or query
    if kind in FOLDER:
        got = resolve(query or "", file, kind=FOLDER[kind])
        c = sc.lib_file(got, sc.FILE_DIRS[kind]) if got else None
    else:
        c = sc.lib_file(file, sc.FILE_DIRS[kind])
    if c and not _fits(kind, c):
        raise Refuse("%s isn't the right kind of file for a %s. Which one should I use?" % (_say(named), kind))
    if not c:
        raise Refuse("I couldn't find %s in your library. Which file should I use?"
                     % ('"%s"' % named if named else "a file for this"))
    return c


def _params(kind, current, given, resolve):
    """The item's params after merging what Claude gave (null removes) -> params; Refuse when it would be
    incomplete (the pass never makes an ask item)."""
    cleaned, file, query = _clean(kind, given)
    p = dict(current)
    if kind in NEEDS_FILE and (file or query):
        cleaned["file"] = _file(kind, file, query, resolve)
    for k, v in cleaned.items():
        if v is None:
            p.pop(k, None)
        else:
            p[k] = v
    if "box" in cleaned:
        p.pop("pos", None)
    if kind in NEEDS_FILE and plan.item_path(p.get("file")) is None:       # a file already on the item (maybe Ed's, outside the library) stays
        raise Refuse("Which file should I use for this %s?" % ("clip" if kind == "broll" else kind))
    if kind == "text" and not (isinstance(p.get("text"), str) and p["text"].strip()):
        raise Refuse("What should the text say?")
    return p


def _allowed(ed, nid, target):
    """Items Claude may change for this note: the one it sits on and the ones made for it."""
    return {it.get("id"): it for it in ed.get("items") or [] if it.get("id") == target or it.get("note") == nid}


def _pick(ed, nid, target, iid):
    if not isinstance(iid, str) or _find(ed, iid) is None:
        raise Refuse("I can't find that any more. Tell me which one you mean, then reply here.")
    it = _allowed(ed, nid, target).get(iid)
    if it is None:
        raise Refuse("That isn't what this note is about, so I left it alone. Put a note on it if you want it changed.")
    if it.get("id") != target and it.get("by") == "ed":
        raise Refuse("You changed %s yourself, so I left it as you have it. Delete it or tell me to start over, then reply here." % _what(ed, it))
    return it


def _clear_deleted(ed, kind, a, b):
    ed["deleted"] = [d for d in ed.get("deleted") or []
                     if (d.get("kind"), d.get("start_word"), d.get("end_word")) != (kind, a, b)]


def _do_add(ed, nid, c, resolve):
    kind = c.get("kind")
    if kind not in ADD_KINDS:
        raise Refuse("I can't add a %s; I can add %s." % (_say(kind), ", ".join(ADD_KINDS)))
    a, b = c.get("start_word"), c.get("end_word")
    _span(ed, a, b)
    given = c.get("params") or {}
    if not isinstance(given, dict):
        raise Refuse("I couldn't read the settings for that. Say it again, then reply here.")
    p = _params(kind, {}, {k: v for k, v in given.items() if v is not None}, resolve)
    for it in ed["items"]:      # already made for this note, same thing: not a second copy
        if it.get("note") == nid and (it.get("kind"), it.get("start_word"), it.get("end_word"), it.get("params")) == (kind, a, b, p):
            return
    _clear_deleted(ed, kind, a, b)       # Ed asking again wins over an earlier removal
    edit.add_item(ed, kind, a, b, params=p, by="claude", source="claude", step=STEP, note=nid)


def _do_change(ed, nid, target, c, resolve):
    it = _pick(ed, nid, target, c.get("item"))
    a = c["start_word"] if "start_word" in c else it.get("start_word")
    b = c["end_word"] if "end_word" in c else it.get("end_word")
    _span(ed, a, b)
    given = c.get("params") or {}
    if not isinstance(given, dict):
        raise Refuse("I couldn't read the settings for that. Say it again, then reply here.")
    kind = it.get("kind")
    cur = dict(it.get("params") or {})
    if given:
        cur = _params(kind, cur, given, resolve)
    elif "start_word" not in c and "end_word" not in c:
        raise Refuse("I'm not sure what to change. Tell me, then reply here.")
    if "start_word" in c and a != it.get("start_word"):
        cur.pop("t0", None)
    if "end_word" in c and b != it.get("end_word"):
        cur.pop("t1", None)
    it["start_word"], it["end_word"], it["params"] = a, b, cur
    it["by"] = "claude"
    if it.get("status") == "ask" and _complete(kind, cur):      # new words or new settings answer the ask once nothing is missing
        it["status"], it["question"] = "ok", ""
        if isinstance(it.get("pick"), dict):
            it["pick"] = dict(it["pick"], applied=True)


def _complete(kind, p):
    """Nothing is missing for this item: its file (or text) is there, or it needs neither."""
    if kind in NEEDS_FILE:
        return plan.item_path(p.get("file")) is not None
    if kind == "text":
        return isinstance(p.get("text"), str) and bool(p["text"].strip())
    return True


def _do_remove(ed, nid, target, c):
    it = _pick(ed, nid, target, c.get("item"))
    ed["items"].remove(it)
    ed.setdefault("deleted", []).append({"kind": it.get("kind"), "start_word": it.get("start_word"),
                                         "end_word": it.get("end_word")})


def _flips(ed):
    """Ids of items that apply_cuts would turn into an ask (every word they sit on is cut)."""
    probe = dict(ed, items=copy.deepcopy(ed["items"]))
    now = {i.get("id") for i in probe["items"] if i.get("status") == "ask"}
    S.apply_cuts(probe)
    return {i.get("id") for i in probe["items"] if i.get("status") == "ask"} - now


def _apply_note(ed, note, a, resolve):
    """Apply one note's changes to ed (raises Refuse; the caller throws the work away then)."""
    nid, target = note.get("id"), note.get("target")
    base = _flips(ed)
    for c in a.get("changes") or []:
        do = c.get("do")
        if do == "add":
            _do_add(ed, nid, c, resolve)
        elif do == "change":
            _do_change(ed, nid, target, c, resolve)
        elif do == "remove":
            _do_remove(ed, nid, target, c)
        else:
            raise Refuse("I couldn't work out what to do. Say it another way, then reply here.")
    for iid in _flips(ed) - base:       # cuts win: nothing may end up with no words to sit on (that would ask Ed)
        raise Refuse("%s is inside that part. Delete or move it first, then reply here." % _what(ed, _find(ed, iid)).capitalize())


def _open_picks(ed):
    """{item id: gallery id} of the items that ask and have an open gallery."""
    return {it.get("id"): it["pick"]["gallery"] for it in ed.get("items") or []
            if it.get("status") == "ask" and isinstance(it.get("pick"), dict)
            and isinstance(it["pick"].get("gallery"), str) and it["pick"]["gallery"]}


def apply(ed, answers, now, resolve, read=None, picks=None):
    """Apply Claude's answers to the pending notes, in note order -> {"done": n, "open": n}.
    resolve(query, file, kind=) -> a path in videos/library or None; it is not called under a file lock.
    read {note id: thread lines Claude was shown}: seen is that, not the thread's length now. A note whose
    thread grew meanwhile gets its changes and reply but stays open, so it is pending again.
    picks: a list that gets the gallery id of every asking item the pass answered or removed (their "Pick:" needs lines go)."""
    read = read or {}
    by_id = {a.get("id"): a for a in answers if isinstance(a, dict) and isinstance(a.get("id"), str)}
    ed.setdefault("items", [])
    ed.setdefault("deleted", [])
    count = {"done": 0, "open": 0}
    changed = False
    for note in pending(ed):
        a = by_id.get(note.get("id"))
        if a is None:
            continue
        work = dict(ed, items=copy.deepcopy(ed["items"]), deleted=copy.deepcopy(ed["deleted"]),
                    last_ids=copy.deepcopy(ed.get("last_ids") or {}))
        asking = _open_picks(ed)
        status, reply = a.get("status"), _one_line(a.get("reply"))
        seen = read.get(note.get("id"), len(note["thread"]))
        try:
            if status == "done":       # "open" is a question or a reason: nothing changes, nothing is fetched
                _apply_note(work, note, a, resolve)
            ed["items"], ed["deleted"], ed["last_ids"] = work["items"], work["deleted"], work["last_ids"]
            if status == "done" and a.get("changes"):
                changed = True
                if picks is not None:
                    left = _open_picks(ed)
                    picks.extend(g for i, g in asking.items() if i not in left)
            status = "done" if status == "done" else "open"
            reply = reply or ("Done." if status == "done" else "I need a bit more from you.")
        except Refuse as e:
            status, reply = "open", _one_line(str(e))
        except Exception:
            status, reply = "open", "I couldn't make that change."
        if len(note["thread"]) > seen:
            status = "open"
        note.update(status=status, reply=reply, seen=seen, processed_at=now)
        count[status] += 1
    if changed:
        S.apply_cuts(ed)
    return count


# ---------- the step ----------
def _words_file(projdir, ed):
    path = os.path.join(projdir, "scratch", "yt-notes-words.tsv")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for i, w in enumerate(ed.get("words") or []):
            f.write("%d\t%s\t%.2f\n" % (i, " ".join(str(w.get("w")).split()), w["t0"]))
    return path


def _wanted(ed, answers):
    """[(library folder, query, file)] Claude asked for in changes that may pass, to find before saving."""
    out = []
    notes = {n.get("id"): n for n in pending(ed)}
    for a in answers:
        note = notes.get(a.get("id")) if isinstance(a.get("id"), str) else None
        if note is None or a.get("status") != "done":
            continue
        for c in a.get("changes") if isinstance(a.get("changes"), list) else []:
            if not isinstance(c, dict):
                continue
            p = c.get("params") if isinstance(c.get("params"), dict) else {}
            if c.get("do") == "add":
                kind = c.get("kind")
            elif c.get("do") == "change":
                it = _allowed(ed, note.get("id"), note.get("target")).get(c.get("item"))
                kind = it.get("kind") if it else None
            else:
                continue
            q, f = _fq(p)
            if kind in FOLDER and (q or f):
                out.append((FOLDER[kind], q, f))
    return out


def _now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def run(projdir, req):
    root, slug = req["root"], req["slug"]
    ed = edit.load(root, slug)
    todo = pending(ed)
    if not todo:
        return {"ok": True, "done": 0, "open": 0, "summary": "no new notes"}
    items = [batch_item(ed, n, grab_still(projdir, ed, n)) for n in todo]
    inputs = {"words_file": _words_file(projdir, ed),
              "library_file": sc._write(projdir, "yt-library.json", sc.library_listing())}
    read = {it["id"]: len(n["thread"]) for it, n in zip(items, todo)}
    answers = claude_step.run_batched(STEP, items, PROMPT, inputs, projdir,
                                      tools=S.batch_tools(projdir))["answers"]
    found, mnotes = {}, []
    for folder, query, file in _wanted(ed, answers):      # network and library work, before the edit is touched
        if (folder, query, file) not in found:
            found[(folder, query, file)] = media.resolve(folder, {"query": query, "file": file}, "both", mnotes)

    def resolve(query, file, kind=None):
        return found.get((kind, query or "", file))

    picks = []
    count = S.update(root, slug, lambda e: (picks.clear(), apply(e, answers, _now(), resolve, read, picks))[1])
    ytjobs.drop_pick_lines(root, slug, picks)
    if mnotes:
        S.projects.add_needs(root, slug, list(dict.fromkeys(mnotes)))
    return {"ok": True, "done": count["done"], "open": count["open"],
            "summary": "%d notes done, %d left open" % (count["done"], count["open"])}
