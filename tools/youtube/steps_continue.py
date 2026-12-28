"""YouTube job steps after Ed's talk in Claude (yt_continue) and the full render (yt_render).

yt_codes       Claude batch (prompts/codes.md, claude_step.run_batched): each script code placed by
               yt_words becomes one item (kind + params) by "script", source "code"; a code that could
               not be placed stays an ask ("couldn't find where you said this") at the word it was near.
               edit.json "chat_notes" (free text from the chat) is one more batch item, id "notes",
               answered with items pinned to word indexes (by "claude", source "claude").
               Files must exist under videos/library (host LIB_HOST): else the item asks. `place`
               (left/right/full/top/lower third) becomes params.box; "behind" in a code sets
               params.layer = "behind". [music NAME] runs to the next [music stop] (or the end) unless the
               code gives a length; a placed [music stop] adds no item, one that could not be placed
               asks (at its near word). A notes item past the last word asks at the last word.
               Claude may only read and write the run's scratch files (steps.batch_tools).
yt_media       media.py: B-roll, sound and music picks (Claude batch prompts/media.md) resolved to Ed's library
               and/or free no-credit downloads per options.broll/sounds/music (off|mine|free|both); items by
               "claude" with step yt_media; `ask` broll items from yt_codes naming a subject are resolved too.
               A music_file Ed set is left to yt_first_pass. Needs lines for missing keys ("free <kind>: ...").
yt_first_pass  options.intro at the first word, options.outro at the last, options.music_file under all
               words when options.music is not "off" (Task 8b may set music_file); a missing file asks.
yt_codes and yt_first_pass end with steps.apply_cuts (cuts win; an item left with no words asks).
yt_preview     options.lucky: an ask item with a "pick" gets Claude's pick (ask_gallery.lucky_picks: middle
               frame / first file, Needs "Lucky: picked ..."); then every item the plan would ask about is
               removed, one Needs line each ("Lucky: left out <kind> at <m:ss>: <question>").
               Then the low-res preview (plan built here, saved as <project>/plan-preview.json, rendered by yt_render.py in the container into
               /videos/out/drafts); Needs "Preview ready: <file>" plus "Ask: item N (<kind>) at <m:ss>:
               <question>" per ask (times are recording times). The renderer's "Green screen: ..." lines
               (no background / not found in broll/backgrounds: dark grey) replace older ones in Needs.
yt_render      full render (only from a yt_render request): refused (checklist.Stop) while anything asks;
               plan in <project>/plan-full.json; output in /videos/out (next free "- YT N.mp4").
               Preview and render run through steps.exec_logged: a timeout or a runner stop kills
               yt_render.py (and its ffmpeg) in the container too, so a retry never runs beside it.
yt_check       yt_render.py --check: the "Preview ready:", "Ask:" and "Green screen:" lines go, then Needs
               "Rendered: <file>" plus any check lines ("Lucky: left out" lines stay); state "rendered".
"""
import json
import os
import re

from jobrun import checklist as cl
from jobrun import claude_step

from . import ask_gallery, edit, media, plan, script, transcript
from . import steps as S

CODES_PROMPT = os.path.join(S.HERE, "prompts", "codes")
MEDIA_PROMPT = media.PROMPT
RENDER = os.environ.get("JOB_YT_RENDER", "/work/tools/youtube/yt_render.py")
OUT_DIR, DRAFTS = "/videos/out", "/videos/out/drafts"
PREVIEW_TIMEOUT = 4 * 3600
RENDER_TIMEOUT = 12 * 3600
LIST_MAX = 3000          # library files listed per folder for Claude
PLACES = {"left": {"x": 0.03, "y": 0.1, "w": 0.44, "h": 0.8},
          "right": {"x": 0.53, "y": 0.1, "w": 0.44, "h": 0.8},
          "top": {"x": 0.05, "y": 0.04, "w": 0.9, "h": 0.2},
          "lower third": dict(plan.LOWER_THIRD),
          "full": None}
BOXED = ("picture", "broll", "text")
FILE_DIRS = {"picture": ("photos", "stickers"), "broll": ("broll",), "sound": ("sounds",),
             "music": ("music",), "intro": ("intro",), "outro": ("outro",)}
NOT_FOUND = "File not found in videos/library: %s"
GREEN_NOTE = "Green screen: "                      # yt_render.py prints these before the file line
STALE_AFTER_RENDER = ("Preview ready: ", "Ask: ", "Cover image: ", "Subtitles: ", GREEN_NOTE)   # the render answers these; "Lucky: left out" stay
_LEN_RE = re.compile(r",\s*(\d+(?:\.\d+)?)\s*s\b", re.I)


# ---------- library ----------
def library_listing():
    """{folder: [paths relative to videos/library]} of Ed's library (licence notes and dotfiles left out)."""
    out = {}
    for d in plan.LIB_DIRS:
        files, base = [], os.path.join(S.LIB_HOST, d)
        for dirpath, dirnames, names in os.walk(base):
            dirnames[:] = sorted(n for n in dirnames if not n.startswith("."))
            for n in sorted(names):
                if n.startswith(".") or n.endswith(".license.json"):
                    continue
                files.append(os.path.relpath(os.path.join(dirpath, n), S.LIB_HOST))
                if len(files) >= LIST_MAX:
                    break
            if len(files) >= LIST_MAX:
                break
        out[d] = files
    return out


def lib_file(f, dirs=()):
    """Container path (/videos/library/...) of an existing library file, else None. A bare name is looked
    for in `dirs`."""
    if not isinstance(f, str) or not f.strip():
        return None
    f = f.strip()
    tries = [f] if "/" in f.strip("/") else [d + "/" + f for d in dirs] or [f]
    for t in tries:
        c = plan.media_path(t)
        if c and os.path.isfile(S.LIB_HOST + c[len(plan.LIBRARY):]):
            return c
    return None


# ---------- answers ----------
def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _item_errors(a, words=False):
    e = []
    if a.get("kind") not in edit.KINDS:
        e.append("kind must be one of %s" % ", ".join(edit.KINDS))
    if not isinstance(a.get("params"), dict):
        e.append("params must be an object")
    if a.get("status") not in edit.STATUSES:
        e.append("status must be ok or ask")
    q = a.get("question")
    if not isinstance(q, str) or (a.get("status") == "ask" and not q.strip()):
        e.append("question must be text (not empty for an ask)")
    if words and not (_int(a.get("start_word")) and _int(a.get("end_word"))
                      and 0 <= a["start_word"] <= a["end_word"]):
        e.append("start_word <= end_word (word indexes) required")
    return e


def check_code_answer(a):
    """A code answer {id, kind, params, status, question}; the notes answer {id: "notes", items: [...]}."""
    if a.get("id") == "notes":
        items = a.get("items")
        if not isinstance(items, list):
            return ["items must be a list"]
        return ["item %d: %s" % (k, m) for k, it in enumerate(items)
                for m in (_item_errors(it, True) if isinstance(it, dict) else ["must be an object"])]
    return _item_errors(a)


claude_step.ANSWER_CHECKS[CODES_PROMPT] = check_code_answer


def convert(kind, params, status, question, code=""):
    """(params, status, question) ready for an item: place -> box, behind -> layer, library files checked."""
    p = dict(params or {})
    place = p.pop("place", None)
    if kind in BOXED and isinstance(place, str) and place.strip().lower() in PLACES:
        box = PLACES[place.strip().lower()]
        if box:
            p["box"] = dict(box)
    if kind in ("picture", "broll") and re.search(r"\bbehind\b", code or "", re.I):
        p["layer"] = "behind"
    if status == "ok" and kind in FILE_DIRS:
        c = lib_file(p.get("file"), FILE_DIRS[kind])
        if c:
            p["file"] = c
        else:
            status, question = "ask", NOT_FOUND % (p.get("file") or p.get("query") or code or kind)
    if status == "ok" and kind == "text" and not str(p.get("text") or "").strip():
        status, question = "ask", "What should the text say?"
    return p, status, question if status == "ask" else ""


def codes_text():
    return "\n".join("- `%s`: %s" % (c, what) for c, what in script.CODES)


def _span(c, n):
    if "ask" in c:
        k = c.get("near") if _int(c.get("near")) else 0
        k = max(0, min(k, n - 1))
        return k, k, False
    return c["start_word"], c["end_word"], True


def code_items(ed, answers):
    """Item tuples (kind, s, e, params, status, question, by, source, extra fields) from the codes and their
    answers. An unplaced code's ask gets a frame pick (CODE_WINDOW s around the words it was near; not a
    music stop), a note past the last word one over the last LATE_WINDOW s (ask_gallery)."""
    words = ed.get("words") or []
    n = len(words)
    codes = ed.get("codes") or []
    by_id = {a["id"]: a for a in answers}
    stops = []
    for k, c in enumerate(codes, 1):
        a = by_id.get("c%d" % k) or {}
        if a.get("kind") == "music" and (a.get("params") or {}).get("stop") and "ask" not in c:
            stops.append(c["start_word"])
    out = []
    for k, c in enumerate(codes, 1):
        a = by_id.get("c%d" % k)
        if not a:
            continue
        s, e, placed = _span(c, n)
        if a.get("kind") == "music" and (a.get("params") or {}).get("stop"):
            if not placed:   # where the music stops is not known: Ed says, the job never guesses
                out.append(("music", s, s, {"stop": True}, "ask", "%s: [%s]" % (script.ASK_TEXT, c["code"]),
                            "script", "code"))
            continue
        kind = a["kind"]
        p, status, q = convert(kind, a.get("params"), a.get("status"), a.get("question") or "", c["code"])
        extra = {}
        if not placed:   # Ed picks the moment from frames around the words it was near
            status, q = "ask", "%s: [%s]" % (script.ASK_TEXT, c["code"])
            if n:
                nxt = min(s + 1, n - 1)
                extra["pick"] = ask_gallery.frame_pick(words[s]["t0"] - ask_gallery.CODE_WINDOW,
                                                      words[nxt]["t1"] + ask_gallery.CODE_WINDOW)
                # how long it runs from the picked time (ask_gallery.set_time): the code's ", Ns", music to
                # the next placed [music stop] (or the end), else to the end of the line (final review I3)
                lm = _LEN_RE.search(c["code"])
                if lm:
                    extra["pick"]["len"] = float(lm.group(1))
                elif kind == "music":
                    extra["pick"].update(until="stop", stops=[words[x]["t0"] for x in sorted(stops)])
                else:
                    extra["pick"]["len"] = "line"
        elif kind == "music" and not _LEN_RE.search(c["code"]):
            later = [x for x in stops if x > s]
            e = max(s, min(later) - 1 if later else n - 1)
        out.append((kind, s, e, p, status, q, "script", "code", extra))
    for it in (by_id.get("notes") or {}).get("items") or []:
        s, e = it["start_word"], it["end_word"]
        p, status, q = convert(it["kind"], it.get("params"), it["status"], it.get("question") or "")
        extra = {}
        if e >= n:   # past the last word: asked at the last word, never dropped; Ed picks from the last 20 s
            s = e = n - 1
            status, q = "ask", "This note points past the last word. Where should it go?"
            end = S.duration(ed)
            extra["pick"] = dict(ask_gallery.frame_pick(end - ask_gallery.LATE_WINDOW, end), len="line")
        out.append((it["kind"], s, e, p, status, q, "claude", "claude", extra))
    return out


def _put(root, slug, step, new):
    def fn(e):
        S.drop_own(e, step)
        got = [S.add(e, step, kind, s, t, params=p, status=st, question=q, by=by, source=src,
                     **(extra[0] if extra else {}))
               for kind, s, t, p, st, q, by, src, *extra in new]
        S.apply_cuts(e)
        return [g for g in got if g]
    return S.update(root, slug, fn)


def _write(projdir, name, obj):
    path = os.path.join(projdir, "scratch", name)
    claude_step._write_json(path, obj)
    return path


def codes_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    ed = edit.load(root, slug)
    words = ed.get("words") or []
    notes = ed.get("chat_notes") if isinstance(ed.get("chat_notes"), str) else ""
    batch = []
    for k, c in enumerate(ed.get("codes") or [], 1):
        if not words:
            break
        s, e, placed = _span(c, len(words))
        batch.append({"id": "c%d" % k, "code": c["code"], "placed": placed,
                      "said": " ".join(w["w"] for w in words[s:e + 1])})
    if notes.strip() and words:
        batch.append({"id": "notes", "notes": notes.strip()})
    answers = []
    if batch:
        inputs = {"library_file": _write(projdir, "yt-library.json", library_listing()),
                  "lines_file": _write(projdir, "yt-lines.json", [
                      {k: l[k] for k in ("n", "start", "end", "text", "w0", "w1")} for l in ed.get("lines") or []]),
                  "words_file": _write(projdir, "yt-words.json", [[i, w["w"], w["t0"]] for i, w in enumerate(words)]),
                  "codes_list": codes_text()}
        answers = claude_step.run_batched("yt_codes", batch, CODES_PROMPT, inputs, projdir,
                                          tools=S.batch_tools(projdir))["answers"]
    added = _put(root, slug, "yt_codes", code_items(ed, answers))
    return {"ok": True, "answers": answers, "items": len(added),
            "asks": sum(1 for a in added if a["status"] == "ask")}


def media_impl(projdir, req):
    return media.run(projdir, req)


def first_pass_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    ed = edit.load(root, slug)
    o = S.options(ed)
    n = len(ed.get("words") or [])
    new = []

    def media(kind, f, dirs, s, e):
        c = lib_file(f, dirs)
        if c:
            new.append((kind, s, e, {"file": c}, "ok", "", "claude", "claude"))
        else:
            new.append((kind, s, e, {"file": f}, "ask", NOT_FOUND % f, "claude", "claude"))
    if n:
        for kind in ("intro", "outro"):
            f = o.get(kind)
            if isinstance(f, str) and f.strip() and f.strip().lower() != "none":
                at = 0 if kind == "intro" else n - 1
                media(kind, f.strip(), FILE_DIRS[kind], at, at)
        mf = o.get("music_file")
        if o.get("music") not in (None, "off") and isinstance(mf, str) and mf.strip():
            media("music", mf.strip(), FILE_DIRS["music"], 0, n - 1)
    added = _put(root, slug, "yt_first_pass", new)
    return {"ok": True, "items": len(added), "asks": sum(1 for a in added if a["status"] == "ask")}


# ---------- renders ----------
def _src(ed):
    _, movie = S.source_paths(ed)
    info = S.probe(movie)
    return {"path": movie, "duration": info.get("dur"), "width": info.get("w"), "height": info.get("h"),
            "fps": info.get("fps")}, info


def _plan(ed, preview, src, info):
    try:
        p = plan.build(ed, preview, src)
    except plan.AskItems as e:
        raise cl.Stop(["items still need an answer: %s" % e])
    except plan.NothingLeft as e:
        raise cl.Stop([str(e)])
    p["src"]["audio"] = info.get("audio")
    return p


def _save_plan(req, name, p):
    path = os.path.join(S.project_dir(req), name)
    claude_step._write_json(path, p)
    return path


def _render(projdir, stem, path, args, timeout, what):
    """yt_render.py on the plan in the container (a timeout or runner stop kills it there too)
    -> (the file it wrote (its last output line), its "Green screen: " notes, de-duplicated)."""
    c = claude_step.container_path(path)
    rc, text = S.exec_logged(projdir, stem, ["python3", RENDER, c] + args, timeout,
                             on_kill=lambda: S.kill_render(c))
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if rc == 3:
        raise cl.Stop(["%s refused: %s" % (what, " | ".join(lines[-3:])[-400:])])
    if rc != 0 or not lines:
        raise cl.Invalid(["yt_render.py exit %s: %s" % (rc, " | ".join(lines[-3:])[-400:])])
    return lines[-1], list(dict.fromkeys(l for l in lines[:-1] if l.startswith(GREEN_NOTE)))


def _set_green_notes(root, slug, notes):
    """Old "Green screen: " Needs lines go (Ed may have picked a background since), the current ones come."""
    job = S.projects.load(root, slug).get("job") or {}
    S.projects.remove_needs(root, slug, [n for n in job.get("needs") or []
                                         if isinstance(n, str) and n.startswith(GREEN_NOTE)])
    if notes:
        S.projects.add_needs(root, slug, notes)


def lucky_drop(ed, src):
    """Remove every item the plan asks about; Needs lines for them."""
    p = plan.build(ed, True, src)
    drop = {q["n"] for q in p["asks"]}
    lines = []
    for q in p["asks"]:
        t0 = S.item_span(ed, ed["items"][q["n"] - 1])[0]
        lines.append("Lucky: left out %s at %s: %s" % (q["kind"], S.mmss(t0), q["question"]))
    ed["items"] = [it for k, it in enumerate(ed["items"], 1) if k not in drop]
    return lines


def refresh_look(root, slug):
    """A Color Lab look saved after the last graded copy was made (or with none yet): grade the recording again, so the preview and
    the render show it. The first job only looks at it once, at the start. A failed grade keeps the original picture and says so."""
    d = os.path.join(root, slug)
    try:
        saved = os.path.getmtime(os.path.join(d, "look.json"))
    except OSError:
        return
    ed = edit.load(root, slug)
    try:
        if ed.get("graded") and os.path.getmtime(os.path.join(d, S.grade.OUT_NAME)) >= saved:
            return
    except OSError:
        pass
    _, movie = S.source_paths(ed)
    graded, why = S.make_graded(root, slug, d, movie, S.duration(ed))
    S.projects.job_update(root, slug, log="look: the saved look was put on the recording" if graded
                          else "look: picture not graded, kept the original (%s)" % why)
    S.update(root, slug, lambda e: e.update(graded=graded))


def preview_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    refresh_look(root, slug)
    S.update(root, slug, ask_gallery.file_picks)   # a missing file: Ed (or lucky) picks a similar one
    ed = edit.load(root, slug)
    src, info = _src(ed)
    left = []
    if S.options(ed).get("lucky") is True:
        try:   # picks first (Claude's choice, no gallery), then what still asks is left out
            left = S.update(root, slug, lambda e: ask_gallery.lucky_picks(e) + lucky_drop(e, src))
        except plan.NothingLeft as e:
            raise cl.Stop([str(e)])
        if left:
            S.projects.add_needs(root, slug, left)
        ed = edit.load(root, slug)
    p = _plan(ed, True, src, info)
    path = _save_plan(req, "plan-preview.json", p)
    f, notes = _render(projdir, "yt-preview", path, [DRAFTS, "--preview"], PREVIEW_TIMEOUT, "preview")
    _set_green_notes(root, slug, notes)
    asks = ["Ask: item %d (%s) at %s: %s" % (q["n"], q["kind"], S.mmss(S.item_span(ed, ed["items"][q["n"] - 1])[0]),
                                             q["question"]) for q in p["asks"]]
    job = S.projects.load(root, slug).get("job") or {}   # an older preview's lines: this one restates them
    S.projects.remove_needs(root, slug, [n for n in job.get("needs") or []
                                         if isinstance(n, str) and n.startswith(("Preview ready: ", "Ask: "))])
    S.projects.add_needs(root, slug, ["Preview ready: " + f] + asks)
    return {"ok": True, "file": f, "plan": path, "asks": len(asks), "left_out": left}


def render_impl(projdir, req):
    refresh_look(req["root"], req["slug"])
    ed = edit.load(req["root"], req["slug"])
    src, info = _src(ed)
    p = _plan(ed, False, src, info)
    path = _save_plan(req, "plan-full.json", p)
    f, _ = _render(projdir, "yt-render", path, [OUT_DIR], RENDER_TIMEOUT, "render")   # notes: yt_check
    return {"ok": True, "file": f, "plan": path}


def subtitle_lines(ed, p, intro=0.0):
    """The hearing-impaired lines on the finished video's own times: cut ones go, the rest move with the cuts and the intro."""
    out = []
    for ln in ed.get("lines") or []:
        a, b = (plan.to_out(p["spans"], max(0.0, float(ln[k]))) + intro for k in ("start", "end"))
        if b - a > 0.2:
            out.append(dict(ln, n=len(out) + 1, start=a, end=b))
    return out


def save_subtitles(ed, plan_path, video):
    """"<video>.en.hi.srt" beside the finished video (option subtitles) -> its Needs line, or None."""
    if S.options(ed).get("subtitles") is not True or not ed.get("lines"):
        return None
    with open(plan_path, encoding="utf-8") as f:
        p = json.load(f)
    intro = (S.probe(p["intro"]["file"]).get("dur") or 0.0) if p.get("intro") else 0.0
    name = os.path.splitext(os.path.basename(video))[0] + ".en.hi.srt"
    here = os.path.join(os.path.dirname(plan_path), "subtitles.srt")
    with open(here, "w", encoding="utf-8") as f:
        f.write(transcript.srt(subtitle_lines(ed, p, intro)))
    r = S._exec(["cp", claude_step.container_path(here), OUT_DIR + "/" + name])     # only the container may write in videos/out
    if r.returncode != 0:
        raise OSError((r.stderr or "cp failed").strip()[-200:])
    return "Subtitles: saved beside the video as %s" % name


def check_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    out = S.step_output(projdir, "yt_render")
    r = S._exec(["python3", RENDER, "--check", claude_step.container_path(out["plan"]), out["file"]])
    if r.returncode != 0:
        raise cl.Invalid(["yt_render.py --check exit %s: %s" % (r.returncode, (r.stderr or "").strip()[-400:])])
    problems = [l.strip() for l in (r.stdout or "").splitlines() if l.strip()]
    try:
        said = save_subtitles(edit.load(root, slug), out["plan"], out["file"])
    except (OSError, ValueError, KeyError, cl.Invalid) as e:      # the video is fine: only say it
        said = "Subtitles: could not be saved (%s)" % type(e).__name__
    if said:
        problems.append(said)
    job = S.projects.load(root, slug).get("job") or {}
    S.projects.remove_needs(root, slug, [n for n in job.get("needs") or []
                                         if isinstance(n, str) and n.startswith(STALE_AFTER_RENDER)])
    S.projects.add_needs(root, slug, ["Rendered: " + out["file"]] + problems)
    S.projects.job_update(root, slug, state="rendered", log="rendered: %s" % out["file"])
    return {"ok": True, "file": out["file"], "problems": problems}
