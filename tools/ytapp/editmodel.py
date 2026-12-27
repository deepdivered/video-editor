"""YouTube editor page model (pure, no I/O): state(ed, job) builds the page state from edit.json;
apply_ops(ed, ops, now) applies Ed's edit operations (add/set/delete/restore items, note_* ops)."""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from youtube import cover, edit, notes_pass, plan, steps, ytjobs  # noqa: E402

ROWS = ("clips", "audio", "effects", "overlays", "music", "notes")
ROW_OF = {"cut": "clips", "intro": "clips", "outro": "clips", "mute": "audio", "sound": "audio",
          "picture": "overlays", "text": "overlays", "broll": "overlays", "music": "music"}
BUSY_STATES = ("queued", "running", "render queued")
LABEL_MAX = 40
KIND_WORD = {"broll": "Clip"}            # what Ed sees: a clip, never "broll"


def kind_word(kind):
    kind = str(kind or "")
    return KIND_WORD.get(kind) or kind[:1].upper() + kind[1:]


def item_label(it):
    word = kind_word(it.get("kind"))
    p = it.get("params") or {}
    f = p.get("file")
    what = os.path.splitext(os.path.basename(f))[0] if isinstance(f, str) and f else (p.get("text") or "")
    if not isinstance(what, str):
        what = ""
    what = " ".join(what.split())
    label = "%s: %s" % (word, what) if what else word
    return label[:LABEL_MAX]


def state(ed, job, requests=None, file_info=None):
    """requests: the queue file names of the project's queued / running jobs (to tell a notes pass is running).
    file_info(file) -> {"missing": bool, "license": {...}|None} or None: a cheap look at an item's file (the route stats it)."""
    words = ed.get("words") or []
    dur = steps.duration(ed)
    items = []
    cuts = []
    for it in ed.get("items") or []:
        t0, t1 = plan.item_times(words, it, dur)
        p = it.get("params") or {}
        f = p.get("file")
        kind = it.get("kind")
        info = (file_info(f) if file_info and isinstance(f, str) and f else None) or {}
        items.append({
            "id": it.get("id"), "kind": kind, "row": ROW_OF.get(kind, "effects"),
            "start_word": it.get("start_word"), "end_word": it.get("end_word"),
            "t0": t0, "t1": t1, "status": it.get("status", "ok"), "question": it.get("question", ""),
            "ovr": {k: p[k] for k in ("t0", "t1") if k in p},
            "by": it.get("by"), "note": it.get("note") if isinstance(it.get("note"), str) else None,
            "file": f if isinstance(f, str) and f else None, "label": item_label(it),
            "box": plan._box(p.get("box") if kind == "text" else p.get("box") or p.get("pos")),
            "text": p["text"] if isinstance(p.get("text"), str) else "",
            "layer": "behind" if p.get("layer") == "behind" else "front", "sound": p.get("sound") is True,
            "vol": plan._num(p.get("vol"), plan.DEFAULT_VOL[kind]) if kind in plan.VOL_RANGE else None,
            "missing": info.get("missing") is True, "license": info.get("license"), "ver": info.get("ver")})
        if kind == "cut" and it.get("status", "ok") == "ok":
            cuts.append((t0, t1))
    job = job or {}
    running = [n for n in requests or [] if ytjobs.is_notes_request(n)]
    cv = ed.get("cover") if isinstance(ed.get("cover"), dict) else None
    if cv:
        info = (file_info(cv["file"]) if file_info and cv.get("file") else None) or {}
        cv = {"file": cv.get("file"), "t": cv.get("t"), "missing": info.get("missing") is True, "ver": info.get("ver")}
    return {
        "cover": cv,
        "rev": ed.get("rev"), "title": ed.get("title"), "duration": dur,
        "fps": plan._num((ed.get("src") or {}).get("fps"), 30.0) or 30.0,
        "words": [[w.get("w"), w.get("t0"), w.get("t1")] for w in words],
        "lines": [[l.get("n"), l.get("start"), l.get("end"), l.get("w0"), l.get("w1")] for l in ed.get("lines") or []],
        "items": items, "notes": ed.get("notes") or [],
        "kept": plan.kept_spans(cuts, dur),
        "job": {"state": job.get("state"), "step": job.get("step"), "needs": job.get("needs") or [],
                "notes_failed": ytjobs.notes_failed(job), "request": job.get("request")},
        "pending_notes": len(notes_pass.pending(ed)),
        "notes_run": {"since": ytjobs.notes_since(running), "running": job.get("state") == "running"} if running else None,
        "busy": job.get("state") in BUSY_STATES,
        "green": ((ed.get("options") or {}).get("green") or {}).get("on") is True,
        "out_size": list(plan._size(ed.get("src") or {}, False)),
    }


MAX_OPS = 200
MAX_TEXT = edit.MAX_TEXT
ADD_KINDS = ("cut", "mute", "text", "picture", "broll", "sound", "music")
PARAM_KEYS = {"text": ("text", "box"), "picture": ("box", "layer", "file"), "broll": ("box", "layer", "sound", "file"),
              "sound": ("file", "vol"), "music": ("file", "vol"), "intro": ("file",), "outro": ("file",)}
NEEDS_FILE = ("picture", "broll", "sound", "music", "intro", "outro")
MIN_BOX = edit.MIN_BOX


def _int(v, what):
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError("%s must be a whole number" % what)
    return v


def _span(ed, a, b):
    n = len(ed.get("words") or [])
    a, b = _int(a, "start_word"), _int(b, "end_word")
    if not 0 <= a <= b < n:
        raise ValueError("bad word span %d..%d (0..%d)" % (a, b, n - 1))


def _find(ed, iid):
    for it in ed["items"]:
        if it.get("id") == iid:
            return it
    raise ValueError("no item %r" % (iid,))


def _text(v):
    if not isinstance(v, str) or not 1 <= len(v) <= MAX_TEXT:
        raise ValueError("text must be 1..%d characters" % MAX_TEXT)
    return v


def _frac(v, what):
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
        raise ValueError("%s must be 0..1 or null" % what)
    return float(v)


_boxval = edit.box_value
_text_item = edit.item_text


def split_span(a, b, n):
    """The words a..b shared by n files, in order and as even as possible (the first ones get the extra word)."""
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        raise ValueError("need at least one file")
    words = b - a + 1
    if words < n:
        raise ValueError("mark at least %d words" % n)
    base, extra = divmod(words, n)
    out, at = [], a
    for i in range(n):
        size = base + (1 if i < extra else 0)
        out.append((at, at + size - 1))
        at += size
    return out


def _file(file_ok, kind, v):
    if file_ok is None:
        raise ValueError("files cannot be set here")
    if not isinstance(v, str) or not v.strip():
        raise ValueError("pick a file first")
    return file_ok(kind, v)


def _vol(kind, v):
    lo, hi = plan.VOL_RANGE[kind]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ValueError("volume must be %g to %g dB" % (lo, hi))
    return float(v)


def _param(kind, key, v, file_ok=None):
    if key == "file":
        return _file(file_ok, kind, v)
    if key == "vol":
        return _vol(kind, v)
    if key == "box":
        return _boxval(v)
    if key == "text":
        return _text_item(v)
    if key == "layer":
        if v not in ("front", "behind"):
            raise ValueError("layer must be front or behind")
        return v
    if not isinstance(v, bool):
        raise ValueError("sound must be true or false")
    return v


def _time(ed, v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= steps.duration(ed):
        raise ValueError("t must be within the video")
    return float(v)


def _word(ed, v):
    if v is None:
        return None
    n = len(ed.get("words") or [])
    if _int(v, "word") >= n or v < 0:
        raise ValueError("word out of range")
    return v


def _target(ed, v):
    if v is None:
        return None
    _find(ed, v)
    return v


def _note(ed, nid):
    for n in ed["notes"]:
        if n.get("id") == nid:
            return n
    raise ValueError("no note %r" % (nid,))


def _match(d, kind, a, b):
    return (d.get("kind"), d.get("start_word"), d.get("end_word")) == (kind, a, b)


def _op(ed, op, now, file_ok=None):
    if not isinstance(op, dict):
        raise ValueError("op must be an object")
    name = op.get("op")
    if name == "add":
        kind, a, b = op.get("kind"), op.get("start_word"), op.get("end_word")
        if kind not in ADD_KINDS:
            raise ValueError("only cut, mute, text, picture, clip, sound and music can be added")
        _span(ed, a, b)
        params = {}
        if kind == "text":
            given = op.get("params")
            if not isinstance(given, dict) or set(given) - {"text", "box"}:
                raise ValueError("text needs params with text and an optional box")
            params["text"] = _text_item(given.get("text"))
            if given.get("box") is not None:
                params["box"] = _boxval(given["box"])
        elif kind in PARAM_KEYS:
            given = op.get("params")
            if not isinstance(given, dict) or set(given) - set(PARAM_KEYS[kind]) or not given.get("file"):
                raise ValueError("%s needs params with a file and only %s" % (kind, ", ".join(PARAM_KEYS[kind])))
            for k, v in given.items():
                if v is not None:
                    params[k] = _param(kind, k, v, file_ok)
        elif "params" in op:
            raise ValueError("only text, picture, clip, sound and music take params")
        if "t0" in op or "t1" in op:      # Start / Stop on exact frames: both times, in order
            params.update(t0=_time(ed, op.get("t0")), t1=_time(ed, op.get("t1")))
            if params["t1"] <= params["t0"]:
                raise ValueError("the stop must be after the start")
        ed["deleted"] = [d for d in ed.get("deleted") or [] if not _match(d, kind, a, b)]
        it = edit.add_item(ed, kind, a, b, by="ed", source="ed", params=params)
        return {"id": it["id"]}
    if name == "set":
        it = _find(ed, op.get("id"))
        a = op["start_word"] if "start_word" in op else it.get("start_word")
        b = op["end_word"] if "end_word" in op else it.get("end_word")
        _span(ed, a, b)
        it["start_word"], it["end_word"] = a, b
        p = it.setdefault("params", {})
        if "start_word" in op:
            p.pop("t0", None)
        if "end_word" in op:
            p.pop("t1", None)
        for k in ("t0", "t1"):        # explicit override (undo restores Claude's times); applied after the word handling
            if k in op:
                v = op[k]
                if v is None and k == "t1":
                    p[k] = None
                elif isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= steps.duration(ed):
                    raise ValueError("%s must be within the video%s" % (k, " or null" if k == "t1" else ""))
                else:
                    p[k] = float(v)
        it["by"] = "ed"
        return {}
    if name == "set_params":
        it = _find(ed, op.get("id"))
        given = op.get("params")
        allowed = PARAM_KEYS.get(it.get("kind"), ())
        if not isinstance(given, dict) or not given or set(given) - set(allowed):
            raise ValueError("%s items take %s" % (it.get("kind"), ", ".join(allowed) or "no settings"))
        if given.get("file") is None and "file" in given:
            raise ValueError("pick a file first")
        upd = {k: (None if v is None else _param(it["kind"], k, v, file_ok)) for k, v in given.items()}
        prev = copy.deepcopy(it)
        p = it["params"] = dict(it.get("params") or {})
        for k, v in upd.items():
            if v is None:
                p.pop(k, None)
            else:
                p[k] = v
        if "box" in upd:
            p.pop("pos", None)
        it["by"] = "ed"
        if (it["kind"] == "text" and "text" in upd and p.get("text")) or "file" in upd:     # the answer to the question
            it["status"], it["question"] = "ok", ""
            if "file" in upd and isinstance(it.get("pick"), dict):
                it["pick"] = dict(it["pick"], applied=True)
        return {"prev": prev}
    if name == "ok":
        it = _find(ed, op.get("id"))
        p = it.get("params") or {}
        if it.get("kind") in NEEDS_FILE and plan.item_path(p.get("file")) is None:
            raise ValueError("pick a file first")
        if it.get("kind") == "text" and not (isinstance(p.get("text"), str) and p["text"].strip()):
            raise ValueError("type the text first")
        prev = copy.deepcopy(it)
        it.update(status="ok", question="", by="ed")
        if isinstance(it.get("pick"), dict):
            it["pick"] = dict(it["pick"], applied=True)
        return {"prev": prev}
    if name == "put":
        new = op.get("item")
        if not isinstance(new, dict) or not isinstance(new.get("id"), str):
            raise ValueError("bad item to put back")
        it = _find(ed, new["id"])
        if new.get("kind") != it.get("kind"):
            raise ValueError("kind cannot change")
        _span(ed, new.get("start_word"), new.get("end_word"))
        if not isinstance(new.get("params", {}), dict):
            raise ValueError("params must be an object")
        if new.get("status", "ok") not in edit.STATUSES:
            raise ValueError("bad status")
        if "by" in new and new["by"] not in ("ed", "claude"):
            raise ValueError("bad by")
        prev = copy.deepcopy(it)
        ed["items"][ed["items"].index(it)] = copy.deepcopy(new)
        return {"prev": prev}
    if name == "delete":
        it = _find(ed, op.get("id"))
        ed["items"].remove(it)
        if it.get("source") != "ed":      # Ed's own creation (e.g. undo of an add) must not block Claude later
            ed.setdefault("deleted", []).append({"kind": it.get("kind"), "start_word": it.get("start_word"), "end_word": it.get("end_word")})
        return {"item": it}
    if name == "restore":
        it = op.get("item")
        if not isinstance(it, dict) or it.get("kind") not in edit.KINDS or not isinstance(it.get("id"), str):
            raise ValueError("bad item to restore")
        if any(i.get("id") == it["id"] for i in ed["items"]):
            raise ValueError("item %s already exists" % it["id"])
        _span(ed, it.get("start_word"), it.get("end_word"))
        k, a, b = it["kind"], it["start_word"], it["end_word"]
        for i, d in enumerate(ed.get("deleted") or []):
            if _match(d, k, a, b):
                del ed["deleted"][i]
                break
        edit.keep_id(ed, "i", it["id"])
        ed["items"].append(copy.deepcopy(it))
        return {}
    if name == "cover_set":         # the cover image: a picture file, a time in the recording, or null
        v = cover.value(op.get("cover"), steps.duration(ed), lambda f: _file(file_ok, "picture", f))
        return {"prev": cover.put(ed, v)}
    if name == "note_add":
        n = {"t": _time(ed, op.get("t")), "word": _word(ed, op.get("word")), "target": _target(ed, op.get("target")),
             "x": _frac(op.get("x"), "x"), "y": _frac(op.get("y"), "y")}
        text = _text(op.get("text"))
        n = dict(id=edit.next_id(ed, "n"), **n)
        n.update(thread=[{"at": now, "text": text}], status="open", reply="")
        ed["notes"].append(n)
        return {"id": n["id"]}
    if name == "note_reply":
        n = _note(ed, op.get("id"))
        n["thread"].append({"at": now, "text": _text(op.get("text"))})
        n["status"] = "open"
        return {}
    if name == "note_set":
        n = _note(ed, op.get("id"))
        upd = {}
        if "t" in op:
            upd["t"] = _time(ed, op["t"])
        if "word" in op:
            upd["word"] = _word(ed, op["word"])
        if "x" in op:
            upd["x"] = _frac(op["x"], "x")
        if "y" in op:
            upd["y"] = _frac(op["y"], "y")
        n.update(upd)
        return {}
    if name == "note_status":        # "OK, leave it": a note that waits for Ed is done (and back to open on undo)
        n = _note(ed, op.get("id"))
        if op.get("status") not in ("open", "done"):
            raise ValueError("status must be open or done")
        prev = n.get("status")
        st = notes_pass.note_state(n)
        if op["status"] == "done" and st != "needs you":
            raise ValueError("only a note waiting for you can be left as it is")
        if op["status"] == "open" and prev != "done":
            raise ValueError("only a done note can be opened again")
        n["status"] = op["status"]
        return {"prev": prev}
    if name == "note_delete":
        n = _note(ed, op.get("id"))
        ed["notes"].remove(n)
        return {"note": n}
    if name == "note_restore":
        n = op.get("note")
        if not isinstance(n, dict) or not isinstance(n.get("id"), str) or not isinstance(n.get("thread"), list):
            raise ValueError("bad note to restore")
        if any(x.get("id") == n["id"] for x in ed["notes"]):
            raise ValueError("note %s already exists" % n["id"])
        edit.keep_id(ed, "n", n["id"])
        ed["notes"].append(copy.deepcopy(n))
        return {}
    raise ValueError("unknown op %r" % (name,))


def apply_ops(ed, ops, now, file_ok=None):
    """Apply Ed's ops in order; ValueError on the first bad one and ed stays unchanged.
    file_ok(kind, path) -> the container path, or ValueError: checks a file Ed picked (exists, right type); without it
    file ops are refused."""
    if not isinstance(ops, list) or len(ops) > MAX_OPS:
        raise ValueError("ops must be a list of at most %d" % MAX_OPS)
    work = copy.deepcopy(ed)
    work.setdefault("items", [])
    work.setdefault("notes", [])
    work.setdefault("deleted", [])
    out = [_op(work, op, now, file_ok) for op in ops]
    ed.clear()
    ed.update(work)
    return out
