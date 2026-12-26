"""Gallery review: pure frame times and applying Ed's answer (no I/O, no Claude call).

edge_frames(marks, length, only_id=None): frames around every cut edge.
ask_frames(items, length): frames over each unsure lucky item.
cap(frames): every frame up to the MAX_GALLERY_FRAMES safety limit; over it, edge groups keep the
frames nearest the edge, spot groups are thinned evenly; frames of a thinned group get
"thinned": true (the caller adds the TOO_MANY Needs line).
apply_answer(marks, frames, answer, length): Ed's Keep/Skip moves the cuts -> (marks, lines).
apply_ask(marks, items, frames, answer, length): Ed's answer for a paused lucky step. A fully
answered item gets Ed's exact cells; a partly answered one gets only its Skip cells and comes back
as an unsure lucky answer for the caller's lucky.apply_lucky -> (marks, lines, answers).
touch_changed(before, after, decided): touched: true on the C marks Ed's cells changed or decided.

A frame dict: {"t", "group", "mark_id", "side": "start"|"end"|"spot", "edge", "scene"}; "edge"
is the cut edge (or the spot's start) the frame was made from, so a later answer can tell when
the marks moved meanwhile. "scene" (from 1) is the page scene (scene_numbers): the page shows
and sends one scene at a time.
An answer (lanshow page): {"frames": [{"t", "choice": "keep"|"skip"|None, "note",
"dots": [{"x", "y", "text"}]}]}. Each choice stands for the frame's cell: half the gap to the
gallery's previous and next frame, at most GALLERY_STEP/2 each side (no limit between two
thinned frames of the same group), within [0, length].
"""

import copy
import math

import projects
from jobrun import lucky

GALLERY_STEP = 0.5
EDGE_WINDOW = 3.0
ASK_PAD = 0.5
MAX_GALLERY_FRAMES = 2000   # a safety limit (Ed): galleries normally show every frame
SCENE_GAP = 10.0            # a gap longer than this between cuts starts a new page scene
TOO_MANY = "Gallery had too many frames: some far from cut edges were left out"
MOVED = 0.05            # an edge further than this from the gallery's edge has moved
EPS = 1e-6
NOTE_SEP = " · "        # as steps_draft joins notes
NOTE_MAX = 2000
DOTS_MAX = 50
UNSURE = {"flag": "cut", "leave_cut": "keep", "story_cut": "keep", "edges": "keep"}


# ---- numbers and times ----

def _fin(v):
    """v as a finite float, else None (bools, strings, inf, nan and overflowing ints)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except (OverflowError, ValueError, TypeError):
        return None
    return f if math.isfinite(f) else None


def ts(t, places=2):
    """m:ss.s, with a second decimal only when it is not 0 (places=2), e.g. 7:32.95, 8:37.0."""
    unit = 10 ** places
    n = int(round(max(0.0, float(t)) * unit))
    m, rest = divmod(n, 60 * unit)
    s = "%0*.*f" % (3 + places, places, rest / unit)
    if places == 2 and s.endswith("0"):
        s = s[:-1]
    return "%d:%s" % (m, s)


def _ts1(t):
    return ts(t, 1)


def _span(m):
    if not isinstance(m, dict):
        return None
    s, e = _fin(m.get("start")), _fin(m.get("end"))
    return (s, e) if s is not None and e is not None and s < e else None


def _cuts(marks):
    return [m for m in marks if isinstance(m, dict) and m.get("mode") == "C" and _span(m)]


# ---- frame times ----

def _grid(a, b, length):
    """Times a, a+step, ... up to b, kept within [0, length], rounded to 0.1."""
    out = []
    k = 0
    while a + k * GALLERY_STEP <= b + EPS:
        t = round(a + k * GALLERY_STEP, 1)
        k += 1
        if -EPS <= t <= length + EPS:
            out.append(min(max(t, 0.0), length))
    return out


def _dedupe(frames):
    """Drops a frame closer than half a step to one already kept (nearby edges); sorts by t."""
    kept = []
    for f in frames:
        if all(abs(f["t"] - k["t"]) >= GALLERY_STEP / 2 - EPS for k in kept):
            kept.append(f)
    kept.sort(key=lambda f: f["t"])
    return kept


def scene_numbers(spans):
    """Scene number (from 1) for each (start, end) span, in the order given (sorted by start):
    a new scene starts when the gap from the latest end so far to the next start is more than
    SCENE_GAP. (The fallback rule; detected scenes come later.)"""
    out, n, last = [], 0, None
    for a, b in spans:
        if last is None or a - last > SCENE_GAP:
            n += 1
        last = b if last is None else max(last, b)
        out.append(n)
    return out


def edge_frames(marks, length, only_id=None):
    frames = []
    cuts = [m for m in sorted(_cuts(marks), key=_span)
            if only_id is None or m.get("id") == only_id]
    for m, scene in zip(cuts, scene_numbers([_span(m) for m in cuts])):
        s, e = _span(m)
        label = "Cut %s–%s" % (_ts1(s), _ts1(e))
        for side, edge in (("start", s), ("end", e)):
            for t in _grid(edge - EDGE_WINDOW, edge + EDGE_WINDOW, length):
                frames.append({"t": t, "group": "%s, %s" % (label, side),
                               "mark_id": m.get("id"), "side": side, "edge": edge,
                               "scene": scene})
    return _dedupe(frames)


def ask_frames(items, length):
    frames = []
    items = sorted(items or [], key=lambda i: (i["start"], i["end"]))
    scenes = scene_numbers([(float(i["start"]), float(i["end"])) for i in items])
    for it, scene in zip(items, scenes):
        s, e = float(it["start"]), float(it["end"])
        label = "Unsure spot %s–%s" % (_ts1(s), _ts1(e))
        for t in _grid(s - ASK_PAD, e + ASK_PAD, length):
            frames.append({"t": t, "group": label, "mark_id": it.get("id"),
                           "side": "spot", "edge": s, "scene": scene})
    return _dedupe(frames)


def _pick(n, q):
    """q indices spread evenly over range(n), ends included."""
    if q >= n:
        return list(range(n))
    if q == 1:
        return [n // 2]
    return sorted({int(round(i * (n - 1) / (q - 1))) for i in range(q)})


def cap(frames):
    """At most MAX_GALLERY_FRAMES, shared out by group. A thinned edge group keeps the frames
    nearest its edge; a thinned spot group keeps frames spread evenly. Frames of a thinned
    group get thinned: true (their cells then span the real gaps, see _cells)."""
    if len(frames) <= MAX_GALLERY_FRAMES:
        return frames
    groups = {}
    for n, f in enumerate(frames):
        groups.setdefault(f.get("group"), []).append(n)
    total = len(frames)
    share = {g: len(ix) * MAX_GALLERY_FRAMES / total for g, ix in groups.items()}
    quota = {g: max(1, int(share[g])) for g in groups}
    spare = MAX_GALLERY_FRAMES - sum(quota.values())
    for g in sorted(groups, key=lambda g: share[g] - int(share[g]), reverse=True):
        if spare <= 0:
            break
        if quota[g] < len(groups[g]):
            quota[g] += 1
            spare -= 1
    keep, thin = set(), set()
    for g, ix in groups.items():
        if quota[g] >= len(ix):
            keep.update(ix)
            continue
        thin.update(ix)
        if all(frames[n].get("side") in ("start", "end") and _fin(frames[n].get("edge")) is not None
               for n in ix):
            # an edge group keeps the frames nearest its edge, still GALLERY_STEP apart
            near = sorted(ix, key=lambda n: (abs(frames[n]["t"] - frames[n]["edge"]),
                                             frames[n]["t"]))
            keep.update(near[:quota[g]])
        else:
            keep.update(ix[i] for i in _pick(len(ix), quota[g]))
    return [dict(f, thinned=True) if n in thin else f
            for n, f in enumerate(frames) if n in keep][:MAX_GALLERY_FRAMES]


# ---- intervals ----

def _union(ivs):
    out = []
    for a, b in sorted(ivs):
        if out and a <= out[-1][1] + EPS:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [tuple(x) for x in out]


def _subtract(ivs, holes):
    out = []
    for a, b in ivs:
        pieces = [(a, b)]
        for h0, h1 in holes:
            nxt = []
            for p0, p1 in pieces:
                if h1 <= p0 + EPS or h0 >= p1 - EPS:
                    nxt.append((p0, p1))
                    continue
                if h0 > p0 + EPS:
                    nxt.append((p0, h0))
                if h1 < p1 - EPS:
                    nxt.append((h1, p1))
            pieces = nxt
        out.extend(pieces)
    return out


def _close_skip_gaps(ivs, skip_cells):
    """Joins pieces whose gap is under a step when a skip cell borders the gap (Ed skipped the
    frame after the edge but not the edge frame itself)."""
    ends = [c[0] for c in skip_cells] + [c[1] for c in skip_cells]
    out = []
    for a, b in ivs:
        if out and a - out[-1][1] < GALLERY_STEP - EPS and any(
                abs(x - a) < EPS or abs(x - out[-1][1]) < EPS for x in ends):
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def _overlap(a, b):
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0]))


def _gap(a, b):
    """Distance between two intervals, 0 when they touch or overlap."""
    return max(0.0, a[0] - b[1], b[0] - a[1])


# ---- answers ----

def _times(frames):
    return sorted({round(t, 1) for t in (_fin(f.get("t")) for f in frames or []
                                         if isinstance(f, dict)) if t is not None})


def _cells(frames, length):
    """{t: (a, b)}: each frame's cell from the real spacing of the gallery's frames: half the
    gap to the previous and next frame, at most GALLERY_STEP/2 each side. A thinned frame
    (cap) has no such limit on a side where the next frame is from its own group, so a
    thinned group's cells meet with no holes."""
    info = {}
    for f in frames or []:
        t = _fin(f.get("t")) if isinstance(f, dict) else None
        if t is not None:
            info.setdefault(round(t, 1), (f.get("group"), f.get("thinned") is True))
    times = sorted(info)
    half = GALLERY_STEP / 2
    out = {}

    def side(t, n):
        if not 0 <= n < len(times):
            return half
        gap = abs(times[n] - t) / 2
        (g, thin), other = info[t], info[times[n]]
        return gap if thin and other[1] and other[0] == g else min(half, gap)
    for n, t in enumerate(times):
        lo, hi = side(t, n - 1), side(t, n + 1)
        out[t] = (max(0.0, round(t - lo, 3)), min(float(length), round(t + hi, 3)))
    return out


def _clip(v):
    return v.strip()[:NOTE_MAX] if isinstance(v, str) else ""


def _choices(frames, answer):
    """[(t, choice, note, dots)] for answer frames whose t is a gallery frame; others ignored."""
    known = set(_times(frames))
    rows = answer.get("frames") if isinstance(answer, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        t = _fin(r.get("t")) if isinstance(r, dict) else None
        if t is None or round(t, 1) not in known:
            continue
        choice = r.get("choice") if r.get("choice") in ("keep", "skip") else None
        dots = []
        for d in r.get("dots") if isinstance(r.get("dots"), list) else []:
            x = _fin(d.get("x")) if isinstance(d, dict) else None
            y = _fin(d.get("y")) if isinstance(d, dict) else None
            if x is not None and y is not None:
                dots.append((x, y, _clip(d.get("text"))))
        out.append((round(t, 1), choice, _clip(r.get("note")), dots[:DOTS_MAX]))
    return out


def _moved_lines(marks, frames):
    live = {m.get("id"): m for m in marks if isinstance(m, dict)}
    seen, lines = set(), []
    for f in sorted((f for f in frames or [] if isinstance(f, dict)),
                    key=lambda f: _fin(f.get("t")) or 0.0):
        side, edge = f.get("side"), _fin(f.get("edge"))
        if side not in ("start", "end", "spot") or edge is None:
            continue
        key = (f.get("mark_id"), side, round(edge, 3))
        if key in seen:
            continue
        seen.add(key)
        m = live.get(f.get("mark_id"))
        now = _fin(m.get("start" if side == "spot" else side)) if m else None
        if now is None or abs(now - edge) > MOVED:
            lines.append("Marks changed since the gallery was made: check %s" % ts(edge))
    return lines


def _note_text(t, note, dots):
    parts = [note] if note else []
    parts += ["dot (%.2f,%.2f)%s" % (x, y, ": " + text if text else "") for x, y, text in dots]
    return "Ed (gallery %s): %s" % (_ts1(t), "; ".join(parts)) if parts else None


def _append_note(m, text):
    old = m.get("note")
    m["note"] = old + NOTE_SEP + text if isinstance(old, str) and old.strip() else text


def _add_notes(marks, rows, length):
    """Appends each frame's note and dots to the nearest C or N mark (a new N mark when there is
    none). Changes marks in place."""
    for t, _, note, dots in rows:
        text = _note_text(t, note, dots)
        if not text:
            continue
        near = [m for m in marks if isinstance(m, dict) and m.get("mode") in ("C", "N")
                and _span(m)]
        if not near:
            marks.append({"id": projects._new_id(), "mode": "N", "by": "ed", "start": t,
                          "end": min(float(length), t + GALLERY_STEP), "note": text})
            continue
        m = min(near, key=lambda m: _gap(_span(m), (t, t)))
        _append_note(m, text)


def _pieces_text(pieces):
    return ", ".join("%s–%s" % (ts(a), ts(b)) for a, b in sorted(pieces))


def _split_cells(rows, cells):
    keep = [cells[t] for t, c, _, _ in rows if c == "keep"]
    skip = [cells[t] for t, c, _, _ in rows if c == "skip"]
    return keep, skip


def apply_answer(marks, frames, answer, length):
    marks = copy.deepcopy(list(marks or []))
    rows = _choices(frames, answer)
    lines = _moved_lines(marks, frames)
    keep, skip = _split_cells(rows, _cells(frames, length))
    if keep or skip:
        marks, more = _rebuild(marks, keep, skip)
        lines += more
    _add_notes(marks, rows, length)
    return marks, lines


def _rebuild(marks, keep, skip):
    """(C marks ∪ skip cells) − keep cells, for the C marks the cells reach; every other mark
    passes through as it is."""
    def reached(sp):
        return (any(_gap(sp, c) <= EPS for c in keep)
                or any(_gap(sp, c) < GALLERY_STEP - EPS for c in skip))

    cuts = [m for m in _cuts(marks) if reached(_span(m))]
    spans = {id(m): _span(m) for m in cuts}
    joined = _close_skip_gaps(_union(list(spans.values()) + skip), skip)
    pieces = _subtract(joined, _union(keep))
    whole = set(spans.values())
    # a sliver left from trimming a cut goes; a span Ed's Skip made or extended stays
    pieces = [p for p in pieces if p[1] - p[0] >= GALLERY_STEP - EPS or p in whole
              or any(_overlap(p, c) > EPS for c in skip)]

    owner = {}          # piece index -> mark that keeps its id there
    kids = {}           # id(mark) -> pieces given new ids copied from it
    dropped = []        # (mark, mark it joined)
    for m in sorted(cuts, key=lambda m: spans[id(m)]):
        over = sorted(((_overlap(p, spans[id(m)]), n) for n, p in enumerate(pieces)
                       if _overlap(p, spans[id(m)]) > EPS), key=lambda x: (-x[0], x[1]))
        if not over:
            continue
        best = over[0][1]
        if best in owner:
            dropped.append((m, owner[best]))
        else:
            owner[best] = m
    for n, p in enumerate(pieces):
        if n in owner:
            continue
        src = max(cuts, key=lambda m: _overlap(p, spans[id(m)]), default=None)
        if src is not None and _overlap(p, spans[id(src)]) > EPS:
            kids.setdefault(id(src), []).append(p)
    gone = {id(m) for m, _ in dropped}
    for m, into in dropped:
        if isinstance(m.get("note"), str) and m["note"].strip() and m["note"] != into.get("note"):
            _append_note(into, m["note"])

    lines, out, extra = [], [], []
    placed = {id(m): pieces[n] for n, m in owner.items()}
    for m in marks:
        if not (isinstance(m, dict) and id(m) in spans):
            out.append(m)
            continue
        old = spans[id(m)]
        mine = ([placed[id(m)]] if id(m) in placed else []) + kids.get(id(m), [])
        for p in kids.get(id(m), []):       # split pieces: new ids, same note and reason
            extra.append(dict(m, id=projects._new_id(), start=p[0], end=p[1]))
        if not mine and id(m) not in gone:
            lines.append("Gallery: kept %s–%s back in" % (ts(old[0]), ts(old[1])))
            continue
        if id(m) in placed:
            p = placed[id(m)]
            if abs(p[0] - old[0]) > EPS or abs(p[1] - old[1]) > EPS:
                m = dict(m, start=p[0], end=p[1])
            out.append(m)
        if mine and (len(mine) > 1 or abs(mine[0][0] - old[0]) > EPS
                     or abs(mine[0][1] - old[1]) > EPS):
            lines.append("Gallery: cut %s–%s now %s" % (ts(old[0]), ts(old[1]), _pieces_text(mine)))
    for m, _ in dropped:
        lines.append("Gallery: cuts joined at %s" % ts(spans[id(m)][0]))
    for n, p in enumerate(pieces):
        if n in owner or any(p in v for v in kids.values()):
            continue
        extra.append({"id": projects._new_id(), "mode": "C", "start": p[0], "end": p[1],
                      "by": "ed", "reason": "Ed: gallery"})
        lines.append("Gallery: new cut %s–%s" % (ts(p[0]), ts(p[1])))
    return out + extra, lines


def touch_changed(before, after, decided=()):
    """after with touched: true on every C mark that is new, has a new span, or whose id is in
    decided (Ed's cells settled it), so a later lucky pass leaves Ed's answer alone. Changes
    after in place and returns it."""
    old = {m.get("id"): (m.get("start"), m.get("end")) for m in before or [] if isinstance(m, dict)}
    for m in after:
        if not (isinstance(m, dict) and m.get("mode") == "C"):
            continue
        mid = m.get("id")
        if mid not in old or old[mid] != (m.get("start"), m.get("end")) or mid in decided:
            m["touched"] = True
    return after


# ---- paused lucky step ----

def _unchanged(m, item):
    s, e = _fin(item.get("start")), _fin(item.get("end"))
    sp = _span(m) if m else None
    return (sp is not None and s is not None and e is not None and lucky._touchable(m)
            and abs(sp[0] - s) <= MOVED and abs(sp[1] - e) <= MOVED)


def apply_ask(marks, items, frames, answer, length):
    """Fully answered items: Ed's cells applied exactly (Skip adds cut, Keep removes it; a flag
    becomes status "ok"). Partly answered: its Skip cells are applied and an unsure lucky answer
    is returned for the rest."""
    marks = copy.deepcopy(list(marks or []))
    rows = _choices(frames, answer)
    cells = _cells(frames, length)
    chosen = {t: c for t, c, _, _ in rows if c}
    lines = _moved_lines(marks, frames)
    answers = []
    by_id = {m.get("id"): m for m in marks if isinstance(m, dict)}
    # judged on the marks as Ed left them, before an earlier item's cells reach a neighbour
    changed = {it.get("id") for it in items or [] if not _unchanged(by_id.get(it.get("id")), it)}
    for it in items or []:
        kind = it.get("kind")
        if kind not in UNSURE:
            continue
        s, e = float(it["start"]), float(it["end"])
        if it.get("id") in changed:
            lines.append("Gallery answer for %s not applied: you changed this mark" % ts(s))
            continue
        mine = [t for t in cells if s - ASK_PAD - EPS <= t <= e + ASK_PAD + EPS]
        if not mine or any(t not in chosen for t in mine):
            skip = [cells[t] for t in mine if chosen.get(t) == "skip"]
            if skip:                      # Ed's explicit Skip cells still apply (safer)
                marks, more = _rebuild(marks, [], skip)
                lines += more
            answers.append({"id": it["id"], "decision": UNSURE[kind], "unsure": True})
            lines.append("Gallery: %s not fully answered; %s" % (
                ts(s), "Claude's unsure rule cut it" if kind == "flag"
                else "the cut stays (Claude unsure)"))
            continue
        keep = [cells[t] for t in mine if chosen[t] == "keep"]
        skip = [cells[t] for t in mine if chosen[t] == "skip"]
        marks, more = _rebuild(marks, keep, skip)
        lines += more
        flag = next((m for m in marks if isinstance(m, dict) and m.get("id") == it["id"]
                     and m.get("mode") == "N"), None)
        if flag is not None:
            flag["status"] = "ok"
    _add_notes(marks, rows, length)
    return marks, lines, answers
