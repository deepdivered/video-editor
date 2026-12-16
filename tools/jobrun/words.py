"""Swear words: forms, subtitle hits, Whisper matches and mute rows (pure, no I/O).

The words step itself (docker, files, validator) is steps_words.py.

Matching   forms_regex(ticked) matches each ticked word as a whole word or as
           one of its forms: an optional compound prefix (mother-, bull-,
           dumb-, half- ...), the word, an optional doubled last letter and
           an optional suffix (-s, -es, -ed, -er, -ing, -in', -y, -hole,
           -head, -up, -ish, -fire ...). A letter right before or after the
           match stops it, so class, assassin, pass, bass, Dickens and
           Scunthorpe never match; real words that look like forms (cocky,
           cocked, Christy, Heller, titter, godless ...) are excluded by
           name (NOT_FORMS). Ticked phrases (oh my god) match with any spaces
           or punctuation between their words, without forms. The longest
           ticked word wins where two start at the same place.
Hits       subtitle_hits gives one entry per occurrence ("fuck, fuck" is two
           hits). Subtitle times get the subs step's time match the way
           scenefind/cockpit apply it: t' = max(0, t * (1 + drift) + shift).
Windows    hit_windows: each hit's line time +-1.5 s, overlapping windows
           merged. Whisper hears those windows and, separately, the whole
           film; merge_matches pools both (a film match is dropped where a
           window match of the same word overlaps it).
Pairing    mutes(), two passes (see its docstring): first inside each line's
           own on-screen span in text order, then +-1.5 s for hits still
           unpaired. Paired -> source 'whisper', unchecked false, times from
           Whisper. Unpaired -> source 'subtitle-estimate', unchecked true,
           times estimated by character position: with the line's cleaned
           text of n characters, the hit at characters [c0, c1) and the line
           on screen t0..t1, the word is taken to run from
           t0 + (t1 - t0) * c0 / n to t0 + (t1 - t0) * c1 / n. Whisper
           matches that no hit took (words the subtitle left out or bleeped)
           are also muted: source 'whisper', hit null. Every mute gets
           pre/post margins (start clamped at 0).
Offset     subtitle_offset (rulings R34, R35) times the subtitle against the
           whole-film Whisper words by itself: distinctive subtitle words
           (>= 5 letters, else >= 4; a cue's first word >= 3; once in the
           subtitle within +-60 s and once in Whisper within +-60 s) vote
           offset = Whisper start - estimated subtitle start. A cue's first
           word starts at the cue's start and weighs 3, the rest 1 (their
           start is a character-position estimate); the first words alone are
           fitted first when there are >= 8 (that line must also keep 80 %
           of all votes and pass the piece check). The heaviest dense votes
           give a constant offset, weighted MAD rejects outliers; with
           clusters in >= 2 time pieces far apart a line (drift) is fitted and
           kept when it explains more votes or fits them tighter. Accepted
           only with >= 8 pairs kept, >= 80 % of the votes kept, a spread
           (1.4826 * weighted MAD of the kept votes) <= 0.6 s, and every
           600 s piece with >= 3 votes within 1 s (median) of the match (a
           different cut fails this); else None.
"""
import bisect
import re
import statistics

PAD = 1.5        # s each side of a subtitle line that Whisper listens to
PRE = 0.08       # mute margin before the word (s)
POST = 0.12      # mute margin after the word (s)
PHRASE_GAP = 1.5  # Whisper words further apart (s) are not one phrase
SPAN_SLACK = 0.25  # s around a line's on-screen span for first-pass pairing

PREFIXES = ("mother", "bull", "horse", "chicken", "dog", "dumb", "jack", "smart", "bad",
            "kick", "fat", "lard", "dip", "god", "cluster", "ape", "bat", "half", "hard",
            "wise", "tight", "lame")
SUFFIXES = ("s", "es", "ed", "d", "er", "ers", "ing", "ings", "in", "in'", "in’", "y",
            "ier", "iest", "ies", "hole", "holes", "head", "heads", "face", "faces", "faced",
            "bag", "bags", "wad", "wads", "hat", "hats", "wit", "wits", "less", "off", "up", "ups",
            "ish", "fire")
NOT_FORMS = ("cocky", "cockiness", "cocked", "cocking", "cocker", "cockers", "christy",
             "christies", "heller", "hellers", "dicky", "dickie", "dicker", "dickers",
             "dickered", "dickering", "titter", "titters", "tittered", "tittering", "godhead",
             "godless", "godly", "godlike", "goddess", "goddesses")
_SEP = r"[\s,.!?;:…-]+"
_TAG = re.compile(r"<[^>]*>|\{[^}]*\}")
_TIME = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})")


def _alt(items):
    return "|".join(re.escape(x) for x in sorted(items, key=lambda x: (-len(x), x)))


def _pattern(word):
    parts = word.split()
    if len(parts) > 1:
        return _SEP.join(re.escape(p) for p in parts)
    w = word
    return r"(?:(?:%s)-?)?%s%s?(?:%s)?" % (_alt(PREFIXES), re.escape(w), re.escape(w[-1]),
                                           _alt(SUFFIXES))


def forms_regex(ticked):
    """One compiled regex for the ticked words and their forms (case-insensitive).

    Each word is a named group; word_of(match) gives the ticked word."""
    words = sorted({w.strip().lower() for w in ticked if w and w.strip()},
                   key=lambda w: (-len(w), w))
    if not words:
        return re.compile(r"(?!x)x")
    alts = ["(?P<w_%s>%s)" % (w.encode().hex(), _pattern(w)) for w in words]
    return re.compile(r"(?<![a-z])(?!(?:%s)(?![a-z]))(?:%s)(?![a-z])"
                      % (_alt(NOT_FORMS), "|".join(alts)), re.I)


def word_of(m):
    """The ticked word a forms_regex match belongs to."""
    return bytes.fromhex(m.lastgroup[2:]).decode()


def _secs(h, m, s, ms):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0


def parse_srt(text):
    """SRT text -> [{i, t0, t1, text}]; tags dropped, a cue's lines joined by one space."""
    out = []
    for block in re.split(r"\n\s*\n", text.replace("﻿", "").replace("\r", "")):
        lines = block.strip("\n").split("\n")
        for k, l in enumerate(lines):
            m = _TIME.search(l)
            if m:
                t0, t1 = _secs(*m.groups()[:4]), _secs(*m.groups()[4:])
                body = " ".join(_TAG.sub("", x).replace("\\h", " ").strip() for x in lines[k + 1:])
                body = re.sub(r"\s+", " ", body).strip()
                if body:
                    out.append({"i": len(out), "t0": t0, "t1": t1, "text": body})
                break
    return out


def aligned_lines(srt, shift=0.0, drift=0.0):
    """parse_srt with each line's times time-matched: t' = max(0, t * (1 + drift) + shift)."""
    out = []
    for line in parse_srt(srt):
        t0 = max(0.0, line["t0"] * (1 + drift) + shift)
        out.append(dict(line, t0=t0, t1=max(t0, line["t1"] * (1 + drift) + shift)))
    return out


def subtitle_hits(srt, regex, shift=0.0, drift=0.0):
    """[{line_i, word, form, t0, t1, text, c0, c1}], one per occurrence in the SRT text.

    t0/t1 are the line's time-matched times; c0/c1 the match's characters in text."""
    hits = []
    for line in aligned_lines(srt, shift, drift):
        t0, t1 = line["t0"], line["t1"]
        for m in regex.finditer(line["text"]):
            hits.append({"line_i": line["i"], "word": word_of(m), "form": m.group(0),
                         "t0": t0, "t1": t1, "text": line["text"],
                         "c0": m.start(), "c1": m.end()})
    return hits


def estimate(hit):
    """(start, end) of a hit inside its line, by character position."""
    n = max(1, len(hit["text"]))
    d = hit["t1"] - hit["t0"]
    return hit["t0"] + d * hit["c0"] / n, hit["t0"] + d * hit["c1"] / n


def hit_windows(hits, pad=PAD):
    """[[start, end]] Whisper listens to: each hit's line +-pad, merged, sorted."""
    spans = sorted((max(0.0, h["t0"] - pad), h["t1"] + pad) for h in hits)
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [[round(a, 3), round(b, 3)] for a, b in out]


def whisper_hits(words, regex, gap=PHRASE_GAP):
    """Whisper words [{w, t0, t1, p}] -> matches [{word, form, t0, t1, p}].

    The words are joined into one text (a break where they are more than
    `gap` s apart) so forms and phrases are found as in subtitles; a match
    runs from its first word's start to its last word's end."""
    words = sorted((w for w in words if isinstance(w, dict)), key=lambda w: w["t0"])
    text, spans, prev = "", [], None
    for k, w in enumerate(words):
        if prev is not None:
            text += " | " if w["t0"] - prev > gap else " "
        tok = str(w.get("w", "")).strip()
        spans.append((len(text), len(text) + len(tok), k))
        text += tok
        prev = w["t1"]
    out = []
    for m in regex.finditer(text):
        ks = [k for a, b, k in spans if a < m.end() and b > m.start()]
        if not ks:
            continue
        first, last = words[ks[0]], words[ks[-1]]
        out.append({"word": word_of(m), "form": m.group(0), "t0": float(first["t0"]),
                    "t1": float(last["t1"]),
                    "p": round(min(float(words[k].get("p", 0)) for k in ks), 3)})
    return out


def _row(word, form, t0, t1, line, line_i, hit, source, pre, post):
    return {"word": word, "form": form, "t": round(max(0.0, t0 - pre), 3),
            "end": round(t1 + post, 3), "wt": round(t0, 3), "wend": round(t1, 3),
            "line": line, "line_i": line_i, "hit": hit, "source": source,
            "unchecked": source != "whisper"}


def _nearest(whisper_words, used, word, lo, hi, e0, after=None):
    """Index of the unused match of `word` starting in [lo, hi] (and not before `after`)
    nearest to e0, or None."""
    best = None
    for k, w in enumerate(whisper_words):
        if k in used or w["word"] != word or not (lo <= w["t0"] <= hi):
            continue
        if after is not None and w["t0"] < after:
            continue
        if best is None or abs(w["t0"] - e0) < abs(whisper_words[best]["t0"] - e0):
            best = k
    return best


def merge_matches(window_matches, film_matches, slack=0.1):
    """One pool of Whisper matches: the line-window matches plus the whole-film
    matches that no window match of the same word overlaps (+-slack s)."""
    out = list(window_matches)
    for f in film_matches:
        if not any(w["word"] == f["word"] and w["t0"] - slack < f["t1"]
                   and f["t0"] < w["t1"] + slack for w in window_matches):
            out.append(f)
    return sorted(out, key=lambda w: w["t0"])


def mutes(hits, whisper_words, pre=PRE, post=POST, pad=PAD, slack=SPAN_SLACK):
    """Mute rows [{word, t, end, line, source, unchecked, form, wt, wend, line_i, hit}].

    hits: subtitle_hits output. whisper_words: Whisper matches (whisper_hits /
    merge_matches output, not raw words). Pairing has two passes:
    1. Lines in time order, each line's hits in text order: a hit takes the
       nearest unused match of its word that starts inside the line's own
       on-screen span (+-slack), never earlier than the match the previous
       hit of the same line took.
    2. Hits still unpaired, in estimated-time order: nearest unused match of
       their word starting inside the line +-pad.
    So a hit cannot take a neighbouring line's word while that line's own
    hit could use it. Exactly one row per hit (row 'hit' = its index), plus
    one per match no hit took (hit null). t/end include the margins; wt/wend
    are the word's own times. Sorted by t."""
    used = set()
    pair = {}
    lines = {}
    for i, h in enumerate(hits):
        lines.setdefault(h["line_i"], []).append(i)
    for li in sorted(lines, key=lambda li: (hits[lines[li][0]]["t0"], li)):
        after = None
        for i in sorted(lines[li], key=lambda i: hits[i]["c0"]):
            h = hits[i]
            k = _nearest(whisper_words, used, h["word"], h["t0"] - slack, h["t1"] + slack,
                         estimate(h)[0], after)
            if k is not None:
                used.add(k)
                pair[i] = k
                after = whisper_words[k]["t0"]
    for i in sorted(range(len(hits)), key=lambda i: (estimate(hits[i])[0], i)):
        if i in pair:
            continue
        h = hits[i]
        k = _nearest(whisper_words, used, h["word"], h["t0"] - pad, h["t1"] + pad,
                     estimate(h)[0])
        if k is not None:
            used.add(k)
            pair[i] = k
    rows = []
    for i, h in enumerate(hits):
        if i in pair:
            w = whisper_words[pair[i]]
            rows.append(_row(h["word"], w["form"], w["t0"], w["t1"], h["text"], h["line_i"], i,
                             "whisper", pre, post))
        else:
            e0, e1 = estimate(h)
            rows.append(_row(h["word"], h["form"], e0, e1, h["text"], h["line_i"], i,
                             "subtitle-estimate", pre, post))
    for k, w in enumerate(whisper_words):
        if k not in used:
            rows.append(_row(w["word"], w["form"], w["t0"], w["t1"], None, None, None,
                             "whisper", pre, post))
    rows.sort(key=lambda r: (r["t"], r["hit"] if r["hit"] is not None else -1))
    return rows


def words_list(rows, cats):
    """Plan 1 Words found list [{word, cat, t, end, muted}] from mute rows (word's own times)."""
    return [{"word": r["word"], "cat": cats.get(r["word"], ""), "t": r["wt"], "end": r["wend"],
             "muted": True} for r in rows]


# ---- subtitle self-alignment (rulings R34, R35) ----

MIN_PAIRS = 8        # votes needed to accept a self-alignment
MAX_SPREAD = 0.6     # s: robust spread of the kept votes
MIN_KEPT = 0.8       # share of the votes the time match must keep
PIECE_MAX = 1.0      # s: largest |median residual| of any time piece
REACH = 60.0         # s: a word must be unique (and is looked for) within this
DENSE = 1.0          # s: width of the densest-votes window
REJECT_MIN = 0.3     # s: outlier cut never tighter than this
SEG = 600.0          # s: time pieces for drift clusters and the piece check
SEG_MIN = 3          # votes a piece needs to count
DRIFT_SEP = 600.0    # s: first and last cluster at least this far apart
MAX_DRIFT = 0.05     # |drift| larger than this (5 %) is not believed
FIRST_W = 3.0        # weight of a cue's first word (its start is the cue's start)
_NOTE = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|♪")
_TOKEN = re.compile(r"[A-Za-z0-9'’]+")


def norm_token(s):
    """Lower-case letters and digits only ("Don't," -> "dont")."""
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def subtitle_tokens(lines):
    """[(token, estimated start, first)] of parse_srt lines (raw times); sound notes, music
    signs and bracketed text are left out. A cue's first spoken word starts at the cue's
    start (first True); later words by character position as estimate()."""
    out = []
    for line in lines:
        text = line["text"]
        n = max(1, len(text))
        spoken = _NOTE.sub(lambda m: " " * len(m.group(0)), text)
        first = True
        for m in _TOKEN.finditer(spoken):
            tok = norm_token(m.group(0))
            if tok:
                t = line["t0"] if first else line["t0"] + (line["t1"] - line["t0"]) * m.start() / n
                out.append((tok, t, first))
                first = False
    return out


def _index(pairs):
    idx = {}
    for tok, t in pairs:
        idx.setdefault(tok, []).append(t)
    for v in idx.values():
        v.sort()
    return idx


def _near(times, t, reach):
    return times[bisect.bisect_left(times, t - reach):bisect.bisect_right(times, t + reach)]


def offset_votes(lines, whisper_words, min_len=5, reach=REACH):
    """[(subtitle time, offset, weight)]: one vote per subtitle word that occurs once in the
    subtitle and once in Whisper within +-reach s and is at least min_len characters long
    (a cue's first word: at least 3). First words weigh FIRST_W, the rest 1."""
    sub = subtitle_tokens(lines)
    sidx = _index((tok, t) for tok, t, _ in sub)
    widx = _index((norm_token(w.get("w", "")), float(w["t0"])) for w in whisper_words
                  if isinstance(w, dict) and isinstance(w.get("t0"), (int, float)))
    votes = []
    for tok, t, first in sub:
        if len(tok) < (min(3, min_len) if first else min_len):
            continue
        if len(_near(sidx[tok], t, reach)) != 1:
            continue
        cand = _near(widx.get(tok, []), t, reach)
        if len(cand) == 1:
            votes.append((t, cand[0] - t, FIRST_W if first else 1.0))
    return sorted(votes)


def _wmedian(pairs):
    """Weighted median of [(value, weight)]."""
    pairs = sorted(pairs)
    half, acc = sum(w for _, w in pairs) / 2.0, 0.0
    for v, w in pairs:
        acc += w
        if acc >= half:
            return v
    return pairs[-1][0]


def _dense(votes, width=DENSE):
    """Weighted median of the heaviest set of votes that fits in a `width` s window."""
    vs = sorted((o, w) for _, o, w in votes)
    best, j, acc, top = (0, 0), 0, 0.0, -1.0
    for i in range(len(vs)):
        acc += vs[i][1]
        while vs[i][0] - vs[j][0] > width:
            acc -= vs[j][1]
            j += 1
        if acc > top:
            top, best = acc, (j, i + 1)
    return _wmedian(vs[best[0]:best[1]])


def _res(votes, shift, drift):
    return [(o - (shift + drift * t), w) for t, o, w in votes]


def _sigma(res):
    """1.4826 * weighted median |residual| of [(residual, weight)]."""
    return 1.4826 * _wmedian([(abs(r), w) for r, w in res]) if res else 0.0


def _kept(votes, shift, drift):
    """Votes within 3 robust sigma (at least REJECT_MIN s) of the line; sigma from the
    votes within 2 s of it."""
    res = _res(votes, shift, drift)
    cut = max(REJECT_MIN, 3 * _sigma([(r, w) for r, w in res if abs(r) <= 2.0]))
    return [v for v, (r, _) in zip(votes, res) if abs(r) <= cut]


def _line(votes):
    """Weighted least-squares (shift, drift) of offset = shift + drift * t."""
    sw = sum(w for _, _, w in votes)
    mt = sum(t * w for t, _, w in votes) / sw
    mo = sum(o * w for _, o, w in votes) / sw
    var = sum(w * (t - mt) ** 2 for t, _, w in votes)
    d = sum(w * (t - mt) * (o - mo) for t, o, w in votes) / var if var else 0.0
    return mo - d * mt, d


def _spread(votes, shift, drift):
    return _sigma(_res(votes, shift, drift))


def _constant(votes):
    kept = _kept(votes, _dense(votes), 0.0)
    shift = _wmedian([(o, w) for _, o, w in kept])
    kept = _kept(votes, shift, 0.0)
    return _wmedian([(o, w) for _, o, w in kept]), 0.0, kept


def _pieces(votes):
    out = {}
    for v in votes:
        out.setdefault(int(v[0] // SEG), []).append(v)
    return out


def _drifting(votes):
    """(shift, drift, kept) from clusters in time pieces far apart, or None."""
    clusters = []
    for vs in _pieces(votes).values():
        if len(vs) >= SEG_MIN:
            c = _dense(vs)
            near = [v for v in vs if abs(v[1] - c) <= DENSE / 2]
            if len(near) >= SEG_MIN:
                clusters.append((statistics.median(v[0] for v in near), c,
                                 sum(v[2] for v in near)))
    if len(clusters) < 2 or (max(c[0] for c in clusters)
                             - min(c[0] for c in clusters)) < DRIFT_SEP:
        return None
    shift, drift = _line(clusters)
    for _ in range(2):
        kept = _kept(votes, shift, drift)
        if len(kept) < 2:
            return None
        shift, drift = _line(kept)
    if abs(drift) > MAX_DRIFT:
        return None
    return shift, drift, _kept(votes, shift, drift)


def _pieces_agree(votes, shift, drift):
    """Every time piece with >= SEG_MIN votes has |median residual| <= PIECE_MAX: one time
    match for the whole film (a different cut gives pieces that disagree)."""
    return all(abs(statistics.median(r for r, _ in _res(vs, shift, drift))) <= PIECE_MAX
               for vs in _pieces(votes).values() if len(vs) >= SEG_MIN)


def _fit(votes, min_pairs, max_spread):
    if len(votes) < min_pairs:
        return None
    shift, drift, kept = _constant(votes)
    spread = _spread(kept, shift, drift)
    d = _drifting(votes)
    if d is not None and d[2]:
        ds = _spread(d[2], d[0], d[1])
        if len(d[2]) > len(kept) or (len(d[2]) == len(kept) and ds < spread):
            shift, drift, kept = d
            spread = ds
    if (len(kept) < min_pairs or spread > max_spread or len(kept) < MIN_KEPT * len(votes)
            or not _pieces_agree(votes, shift, drift)):
        return None
    return round(shift, 3), round(drift, 7), len(kept), round(spread, 3)


def subtitle_offset(lines, whisper_words, min_pairs=MIN_PAIRS, max_spread=MAX_SPREAD):
    """(shift, drift, n_pairs, spread) that time the subtitle lines (parse_srt, raw
    times) to the whole-film Whisper words [{w, t0, t1, p}] as t' = t * (1 + drift) +
    shift, or None: fewer than min_pairs votes kept, a spread over max_spread s, less than
    MIN_KEPT of the votes kept, or a time piece that disagrees (a different cut). The cues'
    first words alone are tried first (exact starts) when they give min_pairs votes; else
    all votes, first words weighted. See the module docstring (Offset)."""
    votes = offset_votes(lines, whisper_words, 5)
    if len(votes) < min_pairs:
        votes = offset_votes(lines, whisper_words, 4)
    first = [v for v in votes if v[2] > 1]
    fit = _fit(first, min_pairs, max_spread) if len(first) >= min_pairs else None
    if fit is None:
        return _fit(votes, min_pairs, max_spread)
    # the first words' line must hold for all the votes too (a cut the first words miss);
    # all votes weigh the same here, so their own noise sets the outlier cut
    flat = [(t, o, 1.0) for t, o, _ in votes]
    if (len(_kept(flat, fit[0], fit[1])) < MIN_KEPT * len(votes)
            or not _pieces_agree(votes, fit[0], fit[1])):
        return None
    return fit


# ---- profile ----

def ticked_words(prof):
    """{word: category} for every ticked word in a filter profile (first category wins)."""
    out = {}
    words = prof.get("words") if isinstance(prof, dict) else None
    if not isinstance(words, dict):
        return out
    for cat, c in words.items():
        ws = c.get("words") if isinstance(c, dict) else None
        if isinstance(ws, dict):
            for w, on in ws.items():
                if on is True and isinstance(w, str) and w.strip():
                    out.setdefault(w.strip().lower(), cat)
    return out
