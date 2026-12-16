"""Claude steps of the lucky job: lucky_review and lucky_recheck.

lucky_review  items = lucky.lucky_items(live marks) (Claude's own flags, "would leave" cuts
        and story cuts; nudity/sex cuts are "edges" items: their start and stop are checked; a story
        or edges item also carries its story text, the mark's note; the film length clamps spans). They go to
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
Lines and notes may say plainly what is seen (Ed 2026-12-16); Ed is never shown unblurred nude frames.
"""
import json
import os

from jobrun import approval
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import lucky
from jobrun import steps_scene
import projects

CONTAINER_IN = "/videos/in"


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def _items(marks):
    """lucky_items plus each story cut's story (the mark's note)."""
    notes = {m.get("id"): approval._story(m) for m in marks if isinstance(m, dict)}
    out = []
    for it in lucky.lucky_items(marks):
        if it["kind"] in ("story_cut", "edges"):
            it = dict(it, story=notes.get(it["id"]))
        out.append(it)
    return out


def _reviewed_ids(projdir):
    step = next(s for s in cl.LUCKY_STEPS if s.id == "lucky_review")
    try:
        with open(cl.out_path(projdir, step), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("ids"), list):
        raise cl.Invalid(["no recorded output from step lucky_review"])
    return set(data["ids"])


def _key(i):
    """(id, kind, start, end): an edge Ed dragged while Claude looked makes it a new question."""
    return (i["id"], i["kind"], round(float(i["start"]), 3), round(float(i["end"]), 3))


def _apply(root, slug, items, answers, recheck, dur=None):
    """Apply every answer in one locked update_marks; (lines, needs, changed)."""
    res = {"lines": [], "needs": [], "changed": 0}

    def fn(marks):
        for k in ("lines", "needs"):
            del res[k][:]
        live = {_key(i) for i in lucky.lucky_items(marks)}
        asked = [i for i in items if _key(i) in live]
        before = {m.get("id"): m for m in marks if isinstance(m, dict)}
        for a in answers:   # one at a time, so an unsure answer's own lines are known
            marks, ln = lucky.apply_lucky(marks, asked, [a], recheck=recheck, dur=dur)
            res["lines"] += ln
            if a.get("unsure") is True:
                res["needs"] += ln
        after = {m.get("id"): m for m in marks if isinstance(m, dict)}
        ids = {i["id"] for i in asked}
        res["changed"] = sum(1 for i in ids if after.get(i) != before.get(i))
        return marks
    projects.update_marks(root, slug, fn)
    return res["lines"], res["needs"], res["changed"]


def _run(step_id, projdir, req, recheck):
    root, slug = req["root"], req["slug"]
    proj = projects.load(root, slug)
    src = (proj.get("source") or {}).get("file")
    movie = src if _text(src) else CONTAINER_IN + "/" + str(req.get("movie"))
    items = _items(proj.get("marks") or [])
    if recheck:
        seen = _reviewed_ids(projdir)
        items = [i for i in items if i["kind"] == "flag" and i["id"] not in seen]
    data = claude_step.run_batched(step_id, items, "lucky",
                                   {"movie": movie, "recheck": "yes" if recheck else "no"},
                                   projdir)
    dur = (steps_scene.film_duration(movie)
           if any(i["kind"] == "edges" for i in items) else None)
    lines, needs, changed = _apply(root, slug, items, data["answers"], recheck, dur)
    if needs:
        projects.add_needs(root, slug, needs)
    return {"ok": True, "items": len(items), "ids": [i["id"] for i in items],
            "lines": lines, "needs": needs,
            "summary": "%d checked, %d changed" % (len(items), changed)}


def lucky_review_impl(projdir, req):
    return _run("lucky_review", projdir, req, False)


def lucky_recheck_impl(projdir, req):
    return _run("lucky_recheck", projdir, req, True)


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


IMPLS = {"lucky_review": lucky_review_impl, "lucky_recheck": lucky_recheck_impl}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
        cl.register(sid, validate_lucky)
