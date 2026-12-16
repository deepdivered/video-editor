"""I'm feeling lucky: pure decisions for the lucky review (no I/O, no Claude call).

lucky_items(marks): the marks Claude may review, one item each, in time order.
apply_lucky(marks, items, answers, recheck=False): applies Claude's answers to the marks
as they are now (the caller holds the lock) and returns (new_marks, lines).

A lucky job never changes a mark that is not by "claude", that Ed touched, or whose status is
ok/done/open.
Unsure = cut: unsure forces flag -> cut, leave_cut -> keep, story_cut -> keep, edges -> keep.
edges: a Claude nudity/sex cut gets its start and stop checked: Claude returns the real spans.
Lines name m:ss spans; a Claude note (it may say what is on screen) goes through reasons.clean_story.
"""

import copy

import projects
from jobrun import approval
from jobrun import reasons
from jobrun import verify
from jobrun.steps_draft import mmss

LEAVE_SUFFIX = ": Claude would leave"
EDGE = 0.5          # seconds added each side of a flag that becomes a cut
MIN_KEEP = 1.0      # the kept window of a split must be at least this long
EDGE_PAD = 0.5      # seconds added each side of a checked nudity/sex span
EDGE_GROW = 10.0    # a checked span may reach this far beyond the original cut's edges
KEEP_MIN = 1.0      # checked spans with a gap under this are merged
EDGE_SPANS_MAX = 4
EDGE_CATEGORIES = (reasons.CATEGORY["nudity"], reasons.CATEGORY["sex_seen"])

DECISIONS = {"flag": ("ok", "cut"), "leave_cut": ("remove", "keep"),
             "story_cut": ("keep", "split"), "edges": ("spans", "keep")}


def _touchable(m):
    # a fresh Claude mark has no status; Ed noting it sets touched and status "open"
    return (isinstance(m, dict) and m.get("by") == "claude"
            and not m.get("touched")
            and m.get("status") not in ("ok", "done", "open"))


def _kind(m):
    if not _touchable(m):
        return None
    reason = m.get("reason") or ""
    if m.get("mode") == "N" and m.get("note") == verify.LEFT_NOTE:
        return "flag"
    if m.get("mode") == "C":
        if reason.endswith(LEAVE_SUFFIX):
            return "leave_cut"
        if approval._category_note(m)[0] in EDGE_CATEGORIES:
            return "edges"       # start and stop checked (replaces story_cut for these)
        if approval._story(m):   # system notes ("story note left out") set aside
            return "story_cut"
    return None


def lucky_items(marks):
    """[{"id", "kind", "start", "end", "category"}] in time order."""
    items = []
    for m in marks:
        kind = _kind(m)
        if kind and m.get("id"):
            items.append({"id": m["id"], "kind": kind, "start": m["start"], "end": m["end"],
                          "category": (m.get("reason") or "").split(":", 1)[0]})
    items.sort(key=lambda i: (i["start"], i["end"]))
    return items


def _edge_spans(m, spans):
    """[(a, b)] floats when spans is 1-4 ascending, non-overlapping spans within EDGE_GROW of
    the cut, else None."""
    if not isinstance(spans, (list, tuple)) or not 1 <= len(spans) <= EDGE_SPANS_MAX:
        return None
    out = []
    for sp in spans:
        if not isinstance(sp, (list, tuple)) or len(sp) != 2:
            return None
        try:
            a, b = float(sp[0]), float(sp[1])
        except (TypeError, ValueError):
            return None
        if not a < b or (out and a < out[-1][1]):
            return None
        if a < m["start"] - EDGE_GROW or b > m["end"] + EDGE_GROW:
            return None
        out.append((a, b))
    return out


def _edge_pieces(spans, dur):
    pieces = []
    for a, b in spans:
        a, b = max(0.0, a - EDGE_PAD), b + EDGE_PAD
        if dur is not None:
            a, b = min(a, dur), min(b, dur)
        if pieces and a - pieces[-1][1] < KEEP_MIN:
            pieces[-1][1] = max(pieces[-1][1], b)
        else:
            pieces.append([a, b])
    return [(a, b) for a, b in pieces if b > a]


def _span(m):
    return "%s–%s" % (mmss(m["start"]), mmss(m["end"]))


def _valid_split(m, keep):
    if not isinstance(keep, (list, tuple)) or len(keep) != 2:
        return False
    try:
        a, b = float(keep[0]), float(keep[1])
    except (TypeError, ValueError):
        return False
    return m["start"] < a < b < m["end"] and b - a >= MIN_KEEP


def apply_lucky(marks, items, answers, recheck=False, dur=None):
    marks = copy.deepcopy(marks)
    out = list(marks)
    lines = []
    kinds = {i["id"]: i["kind"] for i in items}
    for a in answers or []:
        if not isinstance(a, dict):
            continue
        mid = a.get("id")
        idx = next((n for n, m in enumerate(out) if m.get("id") == mid), None)
        if idx is None or mid not in kinds or not _touchable(out[idx]):
            continue
        m = out[idx]
        kind = kinds[mid]
        decision = a.get("decision")
        if decision not in DECISIONS[kind]:
            continue
        unsure = bool(a.get("unsure"))
        note = reasons.clean_story(a.get("note"))
        tail = ": " + note if note else ""
        if kind == "flag":
            if decision == "cut" or unsure:
                cut = {"id": projects._new_id(), "mode": "C", "by": "claude",
                       "start": max(0.0, m["start"] - EDGE), "end": m["end"] + EDGE,
                       "reason": "Nudity: Claude unsure" if unsure else "Nudity: lucky check"}
                if unsure:
                    cut["unsure"] = True
                m["status"] = "done"
                out.append(cut)
                lines.append("Lucky: cut %s (%s)" % (_span(m), "unsure" if unsure else "flagged") + tail)
            else:
                m["status"] = "ok"
                lines.append("Lucky: flag at %s OK, no nudity seen" % _span(m) + tail)
        elif kind == "leave_cut":
            if decision == "remove" and not unsure:
                del out[idx]
                lines.append("Lucky: removed cut %s (none of it seen)" % _span(m) + tail)
            else:
                lines.append("Lucky: kept cut %s" % _span(m) + tail)
        elif kind == "edges":
            spans = None
            if decision == "spans" and not unsure and not recheck:
                spans = _edge_spans(m, a.get("spans"))
                pieces = _edge_pieces(spans, dur) if spans else []
                if not pieces:
                    lines.append("Lucky: cut %s kept as is (spans not usable)" % _span(m) + tail)
                    continue
                was = _span(m)
                extra = [dict(m, id=projects._new_id(), start=p0, end=p1) for p0, p1 in pieces[1:]]
                m["start"], m["end"] = pieces[0]
                out[idx + 1:idx + 1] = extra
                lines.append("Lucky: cut %s now %s (checked start and stop)"
                             % (was, ", ".join("%s–%s" % (mmss(p0), mmss(p1)) for p0, p1 in pieces))
                             + tail)
            else:
                lines.append("Lucky: cut %s checked, kept as is" % _span(m) + tail)
        else:
            if decision == "split" and not unsure:
                if not recheck and _valid_split(m, a.get("keep")):
                    k0, k1 = float(a["keep"][0]), float(a["keep"][1])
                    second = dict(m, id=projects._new_id(), start=k1)
                    first_end = m["end"]
                    m["end"] = k0
                    out.insert(idx + 1, second)
                    lines.append("Lucky: kept %s–%s inside the cut %s–%s (story moment)"
                                 % (mmss(k0), mmss(k1), mmss(m["start"]), mmss(first_end)) + tail)
                else:
                    lines.append("Lucky: split refused, cut %s kept whole" % _span(m) + tail)
            else:
                lines.append("Lucky: kept cut %s" % _span(m) + tail)
    return out, lines
