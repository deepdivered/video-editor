"""Claude steps of the lucky job: lucky_review and lucky_recheck.

lucky_review  items = lucky.lucky_items(live marks) (Claude's own flags, "would leave" cuts
        and story cuts; nudity/sex cuts are "edges" items: their start and stop are checked; a story
        or edges item also carries its story text, the mark's note; an edges item also carries
        captions, the hearing-impaired cues from start-10 to end+10, time-matched with the
        shift/drift the words step chose (project subs_align, ruling R34), else the subs
        step's unless its match failed (project subs, else the newest clean run's outputs).
        [] when none or not hi; [] plus one NO_CAPTIONS_NEED line when the captions are
        misaligned, missing or unreadable. The film length clamps spans). They go to
        claude_step.run_batched("lucky_review", ..., "lucky", {movie, recheck: "no"}). The
        answers are applied in ONE projects.update_marks call on the marks read inside it:
        an item whose live mark no longer has the same (id, kind, start, end) (Ed changed marks while the
        job was queued) is dropped before lucky.apply_lucky. No items: nothing is asked and
        nothing changes. Output {ok, items, ids, lines, needs, summary}; lines are every
        "Lucky: ..." line, needs those of the unsure decisions (also added to job.needs).
        A recorded valid output is never re-asked or re-applied: the runner resumes past it.
lucky_recheck the same over only the flags whose ids lucky_review did not ask about
        (flags made since, by the marks and blur steps), recheck "yes", apply_lucky(recheck=True)
        (no split), no redraft.
In mode "normal" and "quick" an answer with unsure: true is held back, not applied: its item goes
in the output's "ask" list for the next step. Mode "lucky" applies it as before (unsure = cut).

ask_ed / ask_ed2 (after lucky_review / lucky_recheck) ask Ed about the held-back items:
        none -> {ok, asked: 0}. Else the first call builds an ask gallery
        (steps_gallery.build_gallery, kind "ask", gallery.ask_frames, no Render button), keeps
        {gallery_id} in scratch/<step>.json and raises checklist.Paused: the runner parks the
        request until Ed answers. A resume with no answer.json raises Paused again (no rebuild;
        a gallery folder that is gone is built again). With the answer: gallery.apply_ask and then
        lucky.apply_lucky on its unsure answers (the partly answered items: unsure = cut), in ONE
        projects.update_marks call. Every C mark Ed's cells changed or decided gets touched: true,
        so a later lucky pass leaves it alone. Output {ok, asked, lines, needs}. update_marks writes
        the gallery id into project.json applied_answers in the same write as the marks; a resume
        that finds it (killed before the output was recorded) never applies the answer twice.
Lines and notes may say plainly what is seen (Ed 2026-12-16); Ed is never shown unblurred nude frames.
"""
import json
import os
import re

from jobrun import approval
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import gallery
from jobrun import lucky
from jobrun import steps_scene
from jobrun import words
import projects

CONTAINER_IN = "/videos/in/movies"
CAPTION_PAD = 10.0   # s: an edges item's captions run from its start - 10 to its end + 10
NO_CAPTIONS_NEED = ("Lucky edge check had no usable captions (%s); cut edges judged from "
                    "pictures only")
MISALIGNED = "subtitles not time-matched"


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def _items(marks, captions=None):
    """lucky_items plus each story cut's story (the mark's note); each edges item also gets
    captions: the cues of `captions` from its start - CAPTION_PAD to its end + CAPTION_PAD."""
    notes = {m.get("id"): approval._story(m) for m in marks if isinstance(m, dict)}
    out = []
    for it in lucky.lucky_items(marks):
        if it["kind"] in ("story_cut", "edges"):
            it = dict(it, story=notes.get(it["id"]))
        if it["kind"] == "edges":
            a, b = float(it["start"]) - CAPTION_PAD, float(it["end"]) + CAPTION_PAD
            it["captions"] = [c for c in captions or [] if c["t1"] >= a and c["t0"] <= b]
        out.append(it)
    return out


def _clean_run(projdir):
    """(subs, words) recorded outputs of the newest clean run next to this run that has a
    subs output (words None when it has none); (None, None) when there is none."""
    steps = {s.id: s for s in cl.CLEAN_STEPS}
    runs = os.path.dirname(os.path.abspath(projdir))
    try:
        names = sorted(n for n in os.listdir(runs) if re.search(r"-clean(-\d+)?$", n))
    except OSError:
        names = []
    for name in reversed(names):
        got = [_read(cl.out_path(os.path.join(runs, name), steps[k])) for k in ("subs", "words")]
        if got[0] is not None:
            return got[0], got[1]
    return None, None


def _timing(proj, projdir):
    """(subs, shift, drift, why) for the captions: the words step's chosen time match
    (ruling R34: project subs_align, or an older clean run's words align), else the subs
    step's own one unless it failed. why is set (and the timing unusable) when the
    captions are known to be misaligned; subs None when nothing was recorded."""
    subs, align = proj.get("subs"), proj.get("subs_align")
    if not isinstance(subs, dict):   # a project cleaned before subs was kept on it
        subs, words_out = _clean_run(projdir)
        if isinstance(words_out, dict) and isinstance(words_out.get("align"), dict):
            a = words_out["align"]
            align = {"shift": a.get("shift"), "drift": a.get("drift"),
                     "source": a.get("align_source")}
        if isinstance(subs, dict):
            subs = dict(subs, alignment_ok=steps_scene.ALIGN_NEED not in (subs.get("needs")
                                                                          or []))
    if not isinstance(subs, dict):
        return None, 0.0, 0.0, None
    if isinstance(align, dict) and align.get("source") in ("editor", "whisper", "none"):
        if align["source"] == "none":
            return subs, 0.0, 0.0, MISALIGNED
        return subs, align.get("shift"), align.get("drift"), None
    if subs.get("alignment_ok") is False:
        return subs, 0.0, 0.0, MISALIGNED
    return subs, subs.get("shift"), subs.get("drift"), None


def _captions(proj, projdir):
    """([{t0, t1, text}], why): the hearing-impaired captions time-matched with the shift
    and drift the words step used (words.aligned_lines). [] when there are none (no srt, or
    hi false; why None: the subs step already says NOT DONE) or none usable (why says so:
    misaligned, file missing or unreadable)."""
    subs, shift, drift, why = _timing(proj, projdir)
    if not (isinstance(subs, dict) and subs.get("hi") is True and _text(subs.get("srt"))):
        return [], None
    if why:
        return [], why
    try:
        with open(subs["srt"], encoding="utf-8", errors="replace") as f:
            text = f.read()
    except FileNotFoundError:
        return [], "subtitle file missing"
    except OSError:
        return [], "subtitle file unreadable"
    try:
        shift, drift = float(shift or 0), float(drift or 0)
    except (TypeError, ValueError):
        return [], MISALIGNED
    return [{"t0": round(c["t0"], 3), "t1": round(c["t1"], 3), "text": c["text"]}
            for c in words.aligned_lines(text, shift, drift)], None


def _recorded(projdir, step_id):
    step = next(s for s in cl.LUCKY_STEPS if s.id == step_id)
    try:
        with open(cl.out_path(projdir, step), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("ids"), list):
        raise cl.Invalid(["no recorded output from step %s" % step_id])
    return data


def _reviewed_ids(projdir):
    return set(_recorded(projdir, "lucky_review")["ids"])


def _key(i):
    """(id, kind, start, end): an edge Ed dragged while Claude looked makes it a new question."""
    return (i["id"], i["kind"], round(float(i["start"]), 3), round(float(i["end"]), 3))


def _apply(root, slug, items, answers, recheck, dur=None, hold=False):
    """Apply every answer in one locked update_marks; (lines, needs, changed, ask).
    hold: unsure answers are not applied; their (still live) items come back in ask."""
    res = {"lines": [], "needs": [], "changed": 0, "ask": []}

    def fn(marks):
        for k in ("lines", "needs", "ask"):
            del res[k][:]
        live = {_key(i) for i in lucky.lucky_items(marks)}
        asked = [i for i in items if _key(i) in live]
        by_id = {i["id"]: i for i in asked}
        before = {m.get("id"): m for m in marks if isinstance(m, dict)}
        for a in answers:   # one at a time, so an unsure answer's own lines are known
            if hold and a.get("unsure") is True:
                if a.get("id") in by_id:
                    res["ask"].append(by_id[a["id"]])
                continue
            marks, ln = lucky.apply_lucky(marks, asked, [a], recheck=recheck, dur=dur)
            res["lines"] += ln
            if a.get("unsure") is True:
                res["needs"] += ln
        after = {m.get("id"): m for m in marks if isinstance(m, dict)}
        ids = {i["id"] for i in asked}
        res["changed"] = sum(1 for i in ids if after.get(i) != before.get(i))
        return marks
    projects.update_marks(root, slug, fn)
    return res["lines"], res["needs"], res["changed"], res["ask"]


def _movie(req, proj):
    src = (proj.get("source") or {}).get("file")
    return src if _text(src) else CONTAINER_IN + "/" + str(req.get("movie"))


def _run(step_id, projdir, req, recheck):
    root, slug = req["root"], req["slug"]
    proj = projects.load(root, slug)
    movie = _movie(req, proj)
    marks = proj.get("marks") or []
    caps, why = (_captions(proj, projdir) if any(
        i["kind"] == "edges" for i in lucky.lucky_items(marks)) else ([], None))
    items = _items(marks, caps)
    if recheck:
        seen = _reviewed_ids(projdir)
        items = [i for i in items if i["kind"] == "flag" and i["id"] not in seen]
    data = claude_step.run_batched(step_id, items, "lucky",
                                   {"movie": movie, "recheck": "yes" if recheck else "no"},
                                   projdir)
    dur = (steps_scene.film_duration(movie)
           if any(i["kind"] == "edges" for i in items) else None)
    hold = cl.mode_of(req) != "lucky"   # Normal and Quick check ask Ed instead
    lines, needs, changed, ask = _apply(root, slug, items, data["answers"], recheck, dur, hold)
    if why and any(i["kind"] == "edges" for i in items):
        needs = [NO_CAPTIONS_NEED % why] + needs
    if needs:
        projects.add_needs(root, slug, needs)
    summary = "%d checked, %d changed" % (len(items), changed)
    if ask:
        summary += ", %d for Ed" % len(ask)
    return {"ok": True, "items": len(items), "ids": [i["id"] for i in items],
            "lines": lines, "needs": needs, "ask": ask, "summary": summary}


def lucky_review_impl(projdir, req):
    return _run("lucky_review", projdir, req, False)


def lucky_recheck_impl(projdir, req):
    return _run("lucky_recheck", projdir, req, True)


# ---- ask Ed (Normal and Quick check) ----

QUESTION = "Claude is still unsure here: Keep or Skip?"
ASK_FROM = {"ask_ed": ("lucky_review", False), "ask_ed2": ("lucky_recheck", True)}


def _record_path(projdir, step_id):
    return os.path.join(projdir, "scratch", step_id + ".json")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _ask(step_id, projdir, req):
    from jobrun import steps_gallery
    root, slug = req["root"], req["slug"]
    src, recheck = ASK_FROM[step_id]
    items = [i for i in _recorded(projdir, src).get("ask") or [] if isinstance(i, dict)]
    if not items:
        return {"ok": True, "asked": 0, "lines": [], "needs": [], "summary": "nothing to ask"}
    path = _record_path(projdir, step_id)
    rec = _read(path) or {}
    if isinstance(rec.get("out"), dict):        # applied before a restart: never twice
        return rec["out"]
    gid = rec.get("gallery_id")
    gdir = os.path.join(steps_gallery.SHOW_ROOT, gid) if isinstance(gid, str) and gid else None
    if not rec.get("prior_only") and (gdir is None or not os.path.isdir(gdir)):
        proj = projects.load(root, slug)
        movie = _movie(req, proj)
        length = steps_gallery.film_length(movie)
        if not length:
            raise cl.Invalid(["could not read the film's length: %s" % movie])
        every = gallery.ask_frames(items, length)
        # Ed 12-17: a frame he already answered is never asked again; that answer counts
        prior = [{"t": f["t"], "choice": projects.verdict(proj, f["t"])} for f in every
                 if projects.verdict(proj, f["t"])]
        done_t = {p["t"] for p in prior}
        ask = [f for f in every if f["t"] not in done_t]
        if not ask:
            rec = {"gallery_id": "ask-prior-%s" % step_id, "length": length, "prior_only": True,
                   "frames": every, "prior": prior}
            _write(path, rec)
        else:
            res = steps_gallery.build_gallery(projdir, req, ask, QUESTION, False, kind="ask")
            _write(path, {"gallery_id": res["id"], "url": res["url"], "length": length,
                          "frames": every, "prior": prior})
            raise cl.Paused(res["id"])
        gid = rec["gallery_id"]
    prior = [p for p in rec.get("prior") or [] if isinstance(p, dict)]
    if rec.get("prior_only"):
        answer, frames = {"frames": []}, [f for f in rec.get("frames") or [] if isinstance(f, dict)]
    else:
        answer = _read(os.path.join(gdir, "answer.json"))
        if answer is None:
            raise cl.Paused(gid)
        shown = _read(os.path.join(gdir, "gallery.json")) or {}
        frames = [f for f in shown.get("frames") or [] if isinstance(f, dict)]
        if rec.get("frames"):   # the frames left out (answered before) are part of the question
            have = {f.get("t") for f in frames}
            frames = frames + [f for f in rec["frames"] if isinstance(f, dict) and f.get("t") not in have]
    new_rows = list(answer.get("frames") or [])
    answer = dict(answer, frames=new_rows + prior)
    proj = projects.load(root, slug)
    if projects.applied(proj, gid):   # killed after the marks write (token, never rev)
        out = {"ok": True, "asked": len(items), "gallery": gid,
               "lines": [steps_gallery.RESTART_LINE], "needs": [],
               "summary": "%d asked, answer applied before a restart" % len(items)}
        return _done(root, slug, path, rec, gid, out)
    length = rec.get("length") or steps_gallery.film_length(_movie(req, proj))
    got = {"lines": [], "needs": []}

    def fn(marks):
        # every item goes to apply_ask: one Ed changed while the job waited gets its own line
        by_id = {m.get("id"): m for m in marks if isinstance(m, dict)}
        after, lines, unsure = gallery.apply_ask(marks, items, frames, answer, length)
        left = {a["id"] for a in unsure}
        decided = {i["id"] for i in items if i["id"] not in left
                   and gallery._unchanged(by_id.get(i["id"]), i)}
        gallery.touch_changed(marks, after, decided)
        after, more = lucky.apply_lucky(after, items, unsure, recheck=recheck, dur=length)
        got["lines"] = lines + more
        # for Ed to check: moved or not-applied marks, and Claude's unsure cuts (as in lucky)
        got["needs"] = [l for l in lines if l.startswith(("Marks changed", "Gallery answer for"))
                        or "not fully answered" in l] + more
        return after
    base = {k: v for k, v in rec.items() if k != "out"}
    projects.update_marks(root, slug, fn, token=gid)   # the token is written with the marks
    projects.add_verdicts(root, slug, new_rows)   # Ed's word is final
    out = {"ok": True, "asked": len(items), "gallery": gid, "lines": got["lines"],
           "needs": got["needs"], "summary": "%d asked, answer applied" % len(items)}
    return _done(root, slug, path, base, gid, out)


def _done(root, slug, path, rec, gid, out):
    """Keep the output in the record (a resume returns it), drop the Ready line, add the
    Needs and log lines."""
    from jobrun import steps_gallery
    _write(path, dict(rec, out=out))
    projects.remove_needs(root, slug, [steps_gallery.READY + steps_gallery.url_of(gid)])
    if out["needs"]:
        projects.add_needs(root, slug, out["needs"])
    if out["lines"]:
        projects.job_update(root, slug, log=out["lines"])
    return out


def ask_ed_impl(projdir, req):
    return _ask("ask_ed", projdir, req)


def ask_ed2_impl(projdir, req):
    return _ask("ask_ed2", projdir, req)


def validate_ask(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    e = []
    if not isinstance(data.get("asked"), int) or isinstance(data.get("asked"), bool):
        e.append("asked must be a number")
    for k in ("lines", "needs"):
        v = data.get(k)
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            e.append("%s must be a list of strings" % k)
    return e


def validate_lucky(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    e = []
    if not isinstance(data.get("items"), int) or isinstance(data.get("items"), bool):
        e.append("items must be a number")
    for k in ("lines", "needs"):
        v = data.get(k)
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            e.append("%s must be a list of strings" % k)
    return e


IMPLS = {"lucky_review": lucky_review_impl, "lucky_recheck": lucky_recheck_impl,
         "ask_ed": ask_ed_impl, "ask_ed2": ask_ed2_impl}
VALIDATORS = {"lucky_review": validate_lucky, "lucky_recheck": validate_lucky,
              "ask_ed": validate_ask, "ask_ed2": validate_ask}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
        cl.register(sid, VALIDATORS[sid])
