"""Approve & render: the plain-words approval list, its blockers and the source-to-output
time map (Plan 3, Task 4). Pure functions, stdlib and sibling modules only: the mark tool
server imports this file by path, so it also imports cleanly without the jobrun package.

An item carries a category name, a fixed note, times, and at most a
cleaned story note (reasons.clean_story; it may describe what is seen). A mark's own free text is never copied."""
import math
import re

try:
    from jobrun import pan, reasons
except ImportError:  # imported by path (the mark tool server)
    import pan
    import reasons

ACTIONS = {"C": "CUT", "M": "MUTE ONLY", "B": "BLUR", "P": "PAN"}
COUNT_KEY = {"C": "cut", "M": "mute", "B": "blur", "P": "pan"}
# texts the runner writes into a Claude mark's note: not story notes
SYSTEM_NOTES = ("Pan: set the edge and centre", reasons.STORY_LEFT_OUT,
                "swear may still be heard", "possible nudity left in, check")
SYSTEM_NOTE_PREFIX = "added by the draft check"
# job.needs lines that still ask for a check, kept with their times only
_UNCHECKED = [
    re.compile(r"^(Swear still heard at \d+:\d\d(?::\d\d)?)(?:\D|$)"),
    re.compile(r"^(Possible nudity left in (?:at )?\d+:\d\d(?::\d\d)?"
               r"(?:–\d+:\d\d(?::\d\d)?)?)(?:: check)?$"),
]


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _span(m):
    """(start, end) of a mark with numeric times, else None."""
    if isinstance(m, dict) and _num(m.get("start")) and _num(m.get("end")):
        return m["start"], m["end"]
    return None


DEFAULT_FRAME = 0.04   # s: the gap that merges two cuts when the frame rate is unknown


def _rate(fps):
    """Frames per second from a number or a "num/den" string; None when unusable."""
    if isinstance(fps, str):
        try:
            num, _, den = fps.partition("/")
            fps = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            return None
    return fps if _num(fps) and fps > 0 else None


def snap_cuts(cuts, fps, t0=0.0):
    """Cut edges moved onto the video frame grid t0 + k / fps (starts kept at 0 or later),
    then merged again: a cut that collapses is dropped, touching ones join. The one place
    this is done: the approval list and render_final.py both use it, so the list shows
    the length and join times the render has."""
    rate = _rate(fps)
    if rate is None:
        return [list(c) for c in cuts]
    out = []
    for a, b in cuts:
        a2, b2 = [max(0.0, t0 + math.floor((t - t0) * rate + 0.5) / rate) for t in (a, b)]
        if b2 <= a2:
            continue
        if out and a2 <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b2)
        else:
            out.append([a2, b2])
    return out


def merged_cuts(marks, fps=None, t0=0.0):
    """C spans sorted and merged: [[a, b]]. Starts are clamped to 0; spans that end at or
    before 0 or before they start are dropped; cuts touching, overlapping or less than one
    frame apart (1/fps, else 0.04 s) become one. With fps the edges are then snapped to the
    frame grid t0 + k / fps (snap_cuts), as the render does."""
    rate = _rate(fps)
    gap = 1.0 / rate if rate else DEFAULT_FRAME
    spans = sorted([max(0, m["start"]), m["end"]] for m in marks or []
                   if isinstance(m, dict) and m.get("mode") == "C" and _span(m)
                   and m["start"] < m["end"] and m["end"] > 0)
    out = []
    for a, b in spans:
        if out and a - out[-1][1] < gap:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return snap_cuts(out, rate, t0) if rate else out


def out_time(t, cuts):
    """Output time of source time t once the (merged, sorted) cuts are removed; None inside
    a cut [a, b): a belongs to the cut, b is kept (the rule render_final.py renders by)."""
    removed = 0.0
    for a, b in cuts:
        if t < a:
            break
        if t < b:
            return None
        removed += b - a
    return t - removed


def src_time(o, cuts):
    """Source time of output time o (the inverse of out_time): each cut that starts at or
    before the time reached so far adds its length. A join shows the kept side, b."""
    t = o
    for a, b in cuts:
        if t < a:
            break
        t += b - a
    return t


def source_t0(src):
    """Time of the first video frame: the video stream's start minus the file's, a missing
    one counted as 0.0 (exactly as steps_draft.build_plan)."""
    src = src if isinstance(src, dict) else {}
    vs = src["vstart"] if _num(src.get("vstart")) else 0.0
    st = src["start"] if _num(src.get("start")) else 0.0
    return max(0.0, vs - st)


def joins(cuts, dur, slack=0.0):
    """One join per cut end that is not the film's end: [{"src": b, "out": out_time(b)}].
    A cut ending within `slack` s of the end counts as the end. With no duration (None)
    every cut end counts."""
    return [{"src": b, "out": out_time(b, cuts)} for a, b in cuts
            if not _num(dur) or b < dur - slack]


def expected_length(dur, cuts):
    """Output length: the source length minus the cuts (a cut past the end counts to dur)."""
    return dur - sum(max(0.0, min(b, dur) - min(a, dur)) for a, b in cuts)


def _is_open_note(m):
    """Ruling P5 (amended): any mark with status "open", as the runner counts them
    (steps_scene.is_open_note). A Claude mark waiting on Ed is open too."""
    return m.get("status") == "open"


def _pan_set(m):
    try:
        return pan.pan_size(m) is not None
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return False


def blockers(proj):
    """What stops Approve: [{"t", "why"}] in time order. The why texts are "Open note",
    "Blur has no shape", "Pan not set" and "Mark ends before it starts"."""
    out = []
    for m in (proj or {}).get("marks") or []:
        if not isinstance(m, dict):
            continue
        sp = _span(m)
        t = sp[0] if sp else 0
        mode = m.get("mode")
        if _is_open_note(m):
            out.append({"t": t, "why": "Open note"})
        if mode in ("C", "B", "P") and (sp is None or sp[1] <= sp[0]):
            out.append({"t": t, "why": "Mark ends before it starts"})
        if mode == "B" and not any(isinstance(q, dict) and q.get("w")
                                   for q in m.get("pts") or []):
            out.append({"t": t, "why": "Blur has no shape"})
        if mode == "P" and not _pan_set(m):
            out.append({"t": t, "why": "Pan not set"})
    return sorted(out, key=lambda b: b["t"])


def _category_note(m):
    """(category, note) from a "<Category>: <note>" reason; each None unless it is one of
    the fixed names."""
    reason = m.get("reason")
    if not isinstance(reason, str) or ": " not in reason:
        return None, None
    cat, note = reason.split(": ", 1)
    return (cat if cat in reasons.CATEGORY.values() else None,
            note if note in reasons.REASON_NOTES else None)


def _story(m):
    """The cleaned story note of a Claude mark (its note, after the runner's own texts and a
    swear's own word are set aside), else None."""
    note = m.get("note")
    if m.get("by") != "claude" or m.get("mode") == "M" or not isinstance(note, str):
        return None
    for part in note.split(" · "):
        part = part.strip()
        if part in SYSTEM_NOTES or part.startswith(SYSTEM_NOTE_PREFIX):
            continue
        clean = reasons.clean_story(part)
        if clean:
            return clean
    return None


def _action(m):
    mode = m.get("mode")
    if mode in ACTIONS:
        return ACTIONS[mode]
    if mode in ("S", "N") and m.get("by") == "claude" and m.get("status") == "ok":
        return "KEEP"      # a Claude flag Ed OK'd as leave
    return None


def _duration(proj):
    for d in ((proj.get("source") or {}).get("duration") if isinstance(proj.get("source"), dict)
              else None, proj.get("duration")):
        if _num(d) and d > 0:
            return d
    return None


# the render's own naming (tools/draft.py safe_title, which this file cannot import: P3)
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe_title(title):
    t = _BAD_CHARS.sub("-", str(title or "")).strip(" .")
    return re.sub(r"\s+", " ", t) or "Draft"


def _clock(t):
    t = int(max(0, t))
    return "%d:%02d" % (t // 60, t % 60)


def _flag_line(m):
    """The needs wording for a Claude S or N flag mark (verify.py's lines), times only."""
    a, b = m["start"], m["end"]
    if m["mode"] == "S":
        return "Swear still heard at %s" % _clock(a)
    if b - a > 1.0:
        return "Possible nudity left in %s\u2013%s" % (_clock(a), _clock(b))
    return "Possible nudity left in at %s" % _clock(a)


def _unchecked(proj):
    """Still-open check lines, times only: from job.needs and from Claude's own S/N flag
    marks whose status is not ok or done (so they show even without job.needs)."""
    job = proj.get("job") if isinstance(proj.get("job"), dict) else {}
    out = []
    for line in job.get("needs") or []:
        for rx in _UNCHECKED:
            hit = isinstance(line, str) and rx.match(line)
            if hit:
                if hit.group(1) not in out:
                    out.append(hit.group(1))
                break
    for m in proj.get("marks") or []:
        if (isinstance(m, dict) and m.get("mode") in ("S", "N") and m.get("by") == "claude"
                and m.get("status") not in ("ok", "done") and _span(m)):
            line = _flag_line(m)
            if line not in out:
                out.append(line)
    return out


def approval_list(proj):
    """The plain-words list Ed approves: {title, out_name_hint, length, items, blockers,
    counts, unchecked}. Items are in movie order: {t0, t1, action, category, note, unsure,
    by, story}. A mute, blur or pan wholly inside a cut is left out (it is cut anyway).
    length is None when the project holds no source duration (source.duration).
    unchecked also lists Claude's own open S/N flag marks."""
    proj = proj or {}
    marks = [m for m in proj.get("marks") or [] if isinstance(m, dict)]
    src = proj.get("source") if isinstance(proj.get("source"), dict) else {}
    t0 = source_t0(src)
    cuts = merged_cuts(marks, src.get("fps"), t0)
    items, counts = [], {"cut": 0, "mute": 0, "blur": 0, "pan": 0}
    for m in marks:
        action, sp = _action(m), _span(m)
        if action is None or sp is None:
            continue
        a, b = sp
        if m["mode"] in ("M", "B", "P") and any(ca <= a and b <= cb for ca, cb in cuts):
            continue
        category, note = _category_note(m)
        items.append({"t0": a, "t1": b, "action": action, "category": category, "note": note,
                      "unsure": bool(m.get("unsure")),
                      "by": "claude" if m.get("by") == "claude" else "ed", "story": _story(m)})
        if m["mode"] in COUNT_KEY:
            counts[COUNT_KEY[m["mode"]]] += 1
    items.sort(key=lambda i: (i["t0"], i["t1"]))
    dur = _duration(proj)
    title = proj.get("title") if isinstance(proj.get("title"), str) else ""
    return {"title": title,
            "out_name_hint": "%s - Clean.mp4 (or the next free number)" % safe_title(title),
            "length": expected_length(dur, cuts) if dur else None,
            "items": items, "blockers": blockers(proj), "counts": counts,
            "unchecked": _unchecked(proj)}
