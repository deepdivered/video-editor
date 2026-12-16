"""Gallery review: pure frame times and applying Ed's answer (no I/O, no Claude call).

edge_frames(marks, length, only_id=None): frames around every cut edge.
ask_frames(items, length): frames over each unsure lucky item.
cap(frames): at most MAX_GALLERY_FRAMES, thinned evenly per group.
apply_answer(marks, frames, answer, length): Ed's Keep/Skip moves the cuts -> (marks, lines).
apply_ask(marks, items, frames, answer, length): Ed's answer for a paused lucky step, turned
into lucky answers and applied with lucky.apply_lucky -> (marks, lines, answers).

A frame dict: {"t", "group", "mark_id", "side": "start"|"end"|"spot", "edge"}; "edge" is the
cut edge (or the spot's start) the frame was made from, so a later answer can tell when the
marks moved meanwhile.
An answer (lanshow page): {"frames": [{"t", "choice": "keep"|"skip"|None, "note",
"dots": [{"x", "y", "text"}]}]}. Each choice stands for the cell t ± GALLERY_STEP/2.
"""

import copy

import projects
from jobrun import lucky

GALLERY_STEP = 0.5
EDGE_WINDOW = 3.0
ASK_PAD = 0.5
MAX_GALLERY_FRAMES = 400
MOVED = 0.05            # an edge further than this from the gallery's edge has moved
EPS = 1e-6
NOTE_SEP = " · "        # as steps_draft joins notes
UNSURE = {"flag": "cut", "leave_cut": "keep", "story_cut": "keep", "edges": "keep"}


# ---- times ----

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


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _span(m):
    if not isinstance(m, dict):
        return None
    s, e = m.get("start"), m.get("end")
    return (float(s), float(e)) if _num(s) and _num(e) and s < e else None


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


def edge_frames(marks, length, only_id=None):
    frames = []
    for m in sorted(_cuts(marks), key=lambda m: (m["start"], m["end"])):
        if only_id is not None and m.get("id") != only_id:
            continue
        label = "Cut %s–%s" % (_ts1(m["start"]), _ts1(m["end"]))
        for side in ("start", "end"):
            edge = float(m[side])
            for t in _grid(edge - EDGE_WINDOW, edge + EDGE_WINDOW, length):
                frames.append({"t": t, "group": "%s, %s" % (label, side),
                               "mark_id": m.get("id"), "side": side, "edge": edge})
    return _dedupe(frames)


def ask_frames(items, length):
    frames = []
    for it in sorted(items or [], key=lambda i: (i["start"], i["end"])):
        s, e = float(it["start"]), float(it["end"])
        label = "Unsure spot %s–%s" % (_ts1(s), _ts1(e))
        for t in _grid(s - ASK_PAD, e + ASK_PAD, length):
            frames.append({"t": t, "group": label, "mark_id": it.get("id"),
                           "side": "spot", "edge": s})
    return _dedupe(frames)


def _pick(n, q):
    """q indices spread evenly over range(n), ends included."""
    if q >= n:
        return list(range(n))
    if q == 1:
        return [n // 2]
    return sorted({int(round(i * (n - 1) / (q - 1))) for i in range(q)})


def cap(frames):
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
    keep = set()
    for g, ix in groups.items():
        keep.update(ix[i] for i in _pick(len(ix), quota[g]))
    return [f for n, f in enumerate(frames) if n in keep][:MAX_GALLERY_FRAMES]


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


# ---- answers ----

def _choices(frames, answer):
    """[(t, choice, note, dots)] for answer frames whose t is a gallery frame; others ignored."""
    known = {round(float(f["t"]), 1) for f in frames or [] if _num(f.get("t"))}
    rows = answer.get("frames") if isinstance(answer, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not _num(r.get("t")):
            continue
        t = round(float(r["t"]), 1)
        if t not in known:
            continue
        choice = r.get("choice") if r.get("choice") in ("keep", "skip") else None
        note = r.get("note").strip() if isinstance(r.get("note"), str) else ""
        dots = [d for d in r.get("dots") or [] if isinstance(d, dict)
                and _num(d.get("x")) and _num(d.get("y"))] if isinstance(r.get("dots"), list) else []
        out.append((t, choice, note, dots))
    return out


def _cell(t, length):
    return (max(0.0, round(t - GALLERY_STEP / 2, 3)), min(length, round(t + GALLERY_STEP / 2, 3)))


def _moved_lines(marks, frames):
    live = {m.get("id"): m for m in marks if isinstance(m, dict)}
    seen, lines = set(), []
    for f in sorted(frames or [], key=lambda f: f.get("t", 0)):
        side, edge = f.get("side"), f.get("edge")
        if side not in ("start", "end", "spot") or not _num(edge):
            continue
        key = (f.get("mark_id"), side, round(float(edge), 3))
        if key in seen:
            continue
        seen.add(key)
        m = live.get(f.get("mark_id"))
        now = m.get("start" if side == "spot" else side) if m else None
        if not _num(now) or abs(float(now) - float(edge)) > MOVED:
            lines.append("Marks changed since the gallery was made: check %s" % ts(edge))
    return lines


def _note_text(t, note, dots):
    parts = [note] if note else []
    for d in dots:
        text = d.get("text").strip() if isinstance(d.get("text"), str) else ""
        parts.append("dot (%.2f,%.2f)%s" % (d["x"], d["y"], ": " + text if text else ""))
    return "Ed (gallery %s): %s" % (_ts1(t), "; ".join(parts)) if parts else None


def _add_notes(marks, rows):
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
                          "end": t + GALLERY_STEP, "note": text})
            continue
        m = min(near, key=lambda m: max(m["start"] - t, t - m["end"], 0.0))
        old = m.get("note")
        m["note"] = old + NOTE_SEP + text if isinstance(old, str) and old.strip() else text


def _pieces_text(pieces):
    return ", ".join("%s–%s" % (ts(a), ts(b)) for a, b in sorted(pieces))


def apply_answer(marks, frames, answer, length):
    marks = copy.deepcopy(list(marks or []))
    rows = _choices(frames, answer)
    lines = _moved_lines(marks, frames)
    keep = [_cell(t, length) for t, c, _, _ in rows if c == "keep"]
    skip = [_cell(t, length) for t, c, _, _ in rows if c == "skip"]
    if keep or skip:
        marks, more = _rebuild(marks, keep, skip)
        lines += more
    _add_notes(marks, rows)
    return marks, lines


def _rebuild(marks, keep, skip):
    cuts = _cuts(marks)
    spans = {id(m): _span(m) for m in cuts}
    joined = _close_skip_gaps(_union(list(spans.values()) + skip), skip)
    pieces = _subtract(joined, _union(keep))
    whole = set(spans.values())
    pieces = [p for p in pieces if p[1] - p[0] >= GALLERY_STEP - EPS or p in whole]

    owner = {}          # piece index -> mark that keeps its id there
    kids = {}           # id(mark) -> pieces given new ids copied from it
    dropped = []        # (mark, mark it joined)
    lines = []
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

    out, extra = [], []
    placed = {id(m): (n, pieces[n]) for n, m in owner.items()}
    for m in marks:
        if not (isinstance(m, dict) and id(m) in spans):
            out.append(m)
            continue
        old = spans[id(m)]
        mine = ([placed[id(m)][1]] if id(m) in placed else []) + kids.get(id(m), [])
        for p in kids.get(id(m), []):       # split pieces: new ids, same note and reason
            extra.append(dict(m, id=projects._new_id(), start=p[0], end=p[1]))
        if not mine and id(m) not in gone:
            lines.append("Gallery: kept %s–%s back in" % (ts(old[0]), ts(old[1])))
            continue
        if id(m) in placed:
            p = placed[id(m)][1]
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


# ---- paused lucky step ----

def _runs(cells):
    return [list(x) for x in _union(cells)]


def _limit(spans, most):
    """Merges the closest neighbours until at most `most` spans are left (cuts more, never less)."""
    spans = [list(s) for s in spans]
    while len(spans) > most:
        n = min(range(len(spans) - 1), key=lambda i: spans[i + 1][0] - spans[i][1])
        spans[n:n + 2] = [[spans[n][0], spans[n + 1][1]]]
    return spans


def _ask_answer(item, frames, rows, length):
    """The lucky answer for one item from the gallery frames over it (a frame with no choice,
    or missing from the answer, counts as unanswered)."""
    s, e = float(item["start"]), float(item["end"])
    chosen = {t: c for t, c, _, _ in rows if c}
    times = sorted({round(float(f["t"]), 1) for f in frames or [] if _num(f.get("t"))})
    mine = [(t, chosen.get(t)) for t in times if s - ASK_PAD - EPS <= t <= e + ASK_PAD + EPS]
    picked = [c for _, c in mine if c]
    full = bool(mine) and len(picked) == len(mine)
    kind, mid = item["kind"], item["id"]
    decision = None
    if kind == "flag":
        decision = "cut" if "skip" in picked else ("ok" if full else None)
    elif kind == "leave_cut":
        decision = "keep" if "keep" in picked else ("remove" if full else None)
    elif kind == "edges" and full:
        cells = [_cell(t, length) for t, c in mine if c == "skip"]
        if cells:
            spans = _limit(_runs(cells), lucky.EDGE_SPANS_MAX)
            return {"id": mid, "decision": "spans", "spans": [[round(a, 3), round(b, 3)]
                                                                for a, b in spans]}
        decision = "keep"       # Ed kept every frame: lucky cannot remove an edges cut
    elif kind == "story_cut":
        runs = [r for r in _runs([_cell(t, length) for t, c in mine if c == "keep"])
                if s < r[0] and r[1] < e and r[1] - r[0] >= lucky.MIN_KEEP]
        if runs:
            k = max(runs, key=lambda r: r[1] - r[0])
            return {"id": mid, "decision": "split", "keep": [round(k[0], 3), round(k[1], 3)]}
        decision = "keep" if picked and (full or "skip" in picked) else None
    if decision is None:
        return {"id": mid, "decision": UNSURE[kind], "unsure": True}
    return {"id": mid, "decision": decision}


def apply_ask(marks, items, frames, answer, length):
    rows = _choices(frames, answer)
    answers = [_ask_answer(it, frames, rows, length) for it in items or [] if it.get("kind") in UNSURE]
    lines = _moved_lines(marks or [], frames)
    for it, a in zip([i for i in items or [] if i.get("kind") in UNSURE], answers):
        if it["kind"] == "edges" and a == {"id": it["id"], "decision": "keep"}:
            lines.append("Gallery: Ed kept every frame of cut %s–%s; it stays: check it"
                         % (ts(it["start"]), ts(it["end"])))
    new, more = lucky.apply_lucky(marks, items, answers, dur=length)
    _add_notes(new, rows)
    return new, lines + more, answers
