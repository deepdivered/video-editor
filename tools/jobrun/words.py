"""Words step of the clean job: swear mutes from Whisper word times.

Pure part (no I/O): forms_regex, word_of, parse_srt, subtitle_hits,
hit_windows, whisper_hits, mutes, words_list. The step impl and its
validator are at the end (register() installs them; runner._load_impls
calls it).

Matching   forms_regex(ticked) matches each ticked word as a whole word or as
           one of its forms: an optional compound prefix (mother-, bull-,
           dumb-, half- ...), the word, an optional doubled last letter and
           an optional suffix (-s, -es, -ed, -er, -ing, -in', -y, -hole,
           -head ...). A letter right before or after the match stops it, so
           class, assassin, pass, bass, Dickens and Scunthorpe never match;
           a few real words that look like forms (cocky, Christy, Heller,
           dicky) are excluded by name. Ticked phrases (oh my god) match with
           any spaces or punctuation between their words, without forms.
           The longest ticked word wins where two start at the same place.
Hits       subtitle_hits gives one entry per occurrence ("fuck, fuck" is two
           hits). Subtitle times get the subs step's time match the way
           scenefind/cockpit apply it: t' = max(0, t * (1 + drift) + shift).
Windows    hit_windows: each hit's line time +-1.5 s, overlapping windows
           merged; word_times.py transcribes only those (whole film when
           there is no subtitle).
Pairing    mutes(): hits in time order, each takes the nearest unused Whisper
           match of the same ticked word inside its window (nearest to the
           hit's estimated start). Paired -> source 'whisper', unchecked
           false, times from Whisper. Unpaired -> source 'subtitle-estimate',
           unchecked true, times estimated by character position: with the
           line's cleaned text of n characters, the hit at characters
           [c0, c1) and the line on screen t0..t1, the word is taken to run
           from t0 + (t1 - t0) * c0 / n to t0 + (t1 - t0) * c1 / n. Whisper
           matches that no hit took (words the subtitle left out, or the
           whole film with no subtitle) are also muted: source 'whisper',
           hit null. Every mute gets pre/post margins (start clamped at 0).
"""
import json
import os
import re
import subprocess

from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import steps_scene as ss

projects = ss.projects

PAD = 1.5        # s each side of a subtitle line that Whisper listens to
PRE = 0.08       # mute margin before the word (s)
POST = 0.12      # mute margin after the word (s)
PHRASE_GAP = 1.5  # Whisper words further apart (s) are not one phrase
WORD_TIMES_SCRIPT = os.environ.get("JOB_WORD_TIMES", "/work/tools/word_times.py")
WORD_TIMES_TIMEOUT = 6 * 3600
SOURCES = ("whisper", "subtitle-estimate")
NO_WORDS = "no words ticked"

PREFIXES = ("mother", "bull", "horse", "chicken", "dog", "dumb", "jack", "smart", "bad",
            "kick", "fat", "lard", "dip", "god", "cluster", "ape", "bat", "half", "hard",
            "wise", "tight", "lame")
SUFFIXES = ("s", "es", "ed", "d", "er", "ers", "ing", "ings", "in", "in'", "in’", "y",
            "ier", "iest", "ies", "hole", "holes", "head", "heads", "face", "faces", "bag",
            "bags", "wad", "wads", "hat", "hats", "wit", "wits", "less", "off")
NOT_FORMS = ("cocky", "cockiness", "christy", "heller", "dicky", "dickie")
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


def subtitle_hits(srt, regex, shift=0.0, drift=0.0):
    """[{line_i, word, form, t0, t1, text, c0, c1}], one per occurrence in the SRT text.

    t0/t1 are the line's time-matched times; c0/c1 the match's characters in text."""
    hits = []
    for line in parse_srt(srt):
        t0 = max(0.0, line["t0"] * (1 + drift) + shift)
        t1 = max(t0, line["t1"] * (1 + drift) + shift)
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


def mutes(hits, whisper_words, pre=PRE, post=POST, pad=PAD):
    """Mute rows [{word, t, end, line, source, unchecked, form, wt, wend, line_i, hit}].

    hits: subtitle_hits output. whisper_words: whisper_hits output (matches,
    not raw words). Exactly one row per hit (row 'hit' = its index), plus one
    per Whisper match no hit took (hit null). t/end include the margins;
    wt/wend are the word's own times. Sorted by t."""
    used = set()
    rows = []
    order = sorted(range(len(hits)), key=lambda i: (estimate(hits[i])[0], i))
    for i in order:
        h = hits[i]
        e0, e1 = estimate(h)
        lo, hi = h["t0"] - pad, h["t1"] + pad
        best = None
        for k, w in enumerate(whisper_words):
            if k in used or w["word"] != h["word"] or not (lo <= w["t0"] and w["t1"] <= hi):
                continue
            if best is None or abs(w["t0"] - e0) < abs(whisper_words[best]["t0"] - e0):
                best = k
        if best is None:
            rows.append(_row(h["word"], h["form"], e0, e1, h["text"], h["line_i"], i,
                             "subtitle-estimate", pre, post))
        else:
            used.add(best)
            w = whisper_words[best]
            rows.append(_row(h["word"], w["form"], w["t0"], w["t1"], h["text"], h["line_i"], i,
                             "whisper", pre, post))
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


# ---- step ----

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


def _profile(req):
    prof = req.get("filters")
    if isinstance(prof, dict):
        return prof
    try:
        return projects.load(req["root"], req["slug"]).get("filters")
    except (OSError, ValueError, KeyError):
        return None


def _read_srt(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def word_times_argv(movie, windows, out):
    """docker exec command for word_times.py (movie: container path; windows/out: host paths)."""
    return ["docker", "exec", ss.EDITOR, "nice", "-n", "19", "python3", WORD_TIMES_SCRIPT,
            movie, claude_step.container_path(windows), claude_step.container_path(out)]


def _kill_word_times(out):
    try:
        subprocess.run(["docker", "exec", ss.EDITOR, "pkill", "-f",
                        "word_times.py .* " + re.escape(claude_step.container_path(out))],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def _whisper_words(projdir, movie, windows):
    """Raw Whisper words over the windows; a finished result for the same windows is reused."""
    wpath = ss._scratch(projdir, "word-windows.json")
    out = ss._scratch(projdir, "word-times.json")
    done = ss._scratch(projdir, "word-times.done.json")
    want = {"movie": movie, "windows": windows}
    prev = ss._read_json(out)
    if ss._read_json(done) == want and isinstance(prev, list):
        return prev
    for p in (out, done):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    ss._write_json(wpath, windows)
    rc, tail = ss._run("word_times.py", word_times_argv(movie, wpath, out), WORD_TIMES_TIMEOUT,
                       ss._log(projdir, "words"), on_kill=lambda: _kill_word_times(out))
    if rc != 0:
        raise cl.Invalid(["word_times.py exit %s: %s" % (rc, tail)])
    data = ss._read_json(out)
    if not isinstance(data, list):
        raise cl.Invalid(["word_times.py wrote no word list: %s" % tail])
    ss._write_json(done, want)
    return data


def words_impl(projdir, req):
    """Always runs (All Leave does not skip words)."""
    subs = ss._step_output(projdir, "subs")
    srt, shift, drift = subs.get("srt"), float(subs["shift"]), float(subs["drift"])
    cats = ticked_words(_profile(req))
    base = {"ok": True, "ticked": cats, "srt": srt, "shift": shift, "drift": drift}
    if not cats:
        projects.set_words(req["root"], req["slug"], [])
        return dict(base, hits=0, mutes=[], words=[], windows=0, whisper_words=0, unchecked=0,
                    notes=NO_WORDS)
    rx = forms_regex(list(cats))
    if srt is not None:
        try:
            hits = subtitle_hits(_read_srt(srt), rx, shift, drift)
        except OSError as e:
            raise cl.Invalid(["cannot read subtitle %s: %s" % (srt, e)])
        windows = hit_windows(hits)
    else:
        hits, windows = [], [[0.0, None]]
    raw = _whisper_words(projdir, ss.CONTAINER_IN + "/" + req["movie"], windows) if windows else []
    rows = mutes(hits, whisper_hits(raw, rx))
    found = words_list(rows, cats)
    projects.set_words(req["root"], req["slug"], found)
    unchecked = sum(1 for r in rows if r["unchecked"])
    return dict(base, hits=len(hits), mutes=rows, words=found, windows=len(windows),
                whisper_words=len(raw), unchecked=unchecked,
                notes="%d subtitle hits, %d mutes (%d from subtitle position, unchecked)"
                      % (len(hits), len(rows), unchecked))


# ---- validator ----

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def _expected_ticked(projdir):
    """Ticked words of this run's request.json, or None when it has no filters."""
    req = ss._read_json(os.path.join(projdir, "request.json"))
    prof = req.get("filters") if isinstance(req, dict) else None
    return ticked_words(prof) if isinstance(prof, dict) else None


def validate_words(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    e = []
    ticked, hits, rows, found = (data.get(k) for k in ("ticked", "hits", "mutes", "words"))
    if not (isinstance(ticked, dict) and all(_text(k) and isinstance(v, str)
                                             for k, v in ticked.items())):
        return ["ticked must be {word: category}"]
    want = _expected_ticked(projdir)
    if want is not None and want != ticked:
        e.append("ticked words differ from the request's filters")
    if not (isinstance(hits, int) and not isinstance(hits, bool) and hits >= 0):
        return e + ["hits must be a count"]
    if not isinstance(rows, list) or not isinstance(found, list):
        return e + ["mutes and words must be lists"]
    try:
        subs = ss._step_output(projdir, "subs")
    except cl.Invalid as x:
        return e + x.errors
    if (data.get("srt"), data.get("shift"), data.get("drift")) != (
            subs.get("srt"), subs.get("shift"), subs.get("drift")):
        e.append("srt/shift/drift differ from the subs step")
    elif data["srt"] is None:
        if hits:
            e.append("no subtitle, so hits must be 0")
    elif ticked:
        try:
            n = len(subtitle_hits(_read_srt(data["srt"]), forms_regex(list(ticked)),
                                  float(data["shift"]), float(data["drift"])))
        except (OSError, ValueError, TypeError) as x:
            n = None
            e.append("cannot re-read subtitle: %s" % x)
        if n is not None and n != hits:
            e.append("subtitle has %d hits, output says %d" % (n, hits))
    seen = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            e.append("mute %d must be an object" % i)
            continue
        if r.get("word") not in ticked:
            e.append("mute %d: word must be a ticked word" % i)
        if not (_num(r.get("t")) and _num(r.get("end")) and 0 <= r["t"] < r["end"]):
            e.append("mute %d: t < end (seconds) required" % i)
        if r.get("source") not in SOURCES:
            e.append("mute %d: source must be whisper or subtitle-estimate" % i)
        if r.get("unchecked") is not (r.get("source") == "subtitle-estimate"):
            e.append("mute %d: unchecked must be true exactly for subtitle-estimate" % i)
        if r.get("line") is not None and not isinstance(r.get("line"), str):
            e.append("mute %d: line must be text or null" % i)
        h = r.get("hit")
        if h is None:
            if r.get("source") != "whisper":
                e.append("mute %d: a row without a hit must come from whisper" % i)
        elif isinstance(h, int) and not isinstance(h, bool):
            seen.append(h)
        else:
            e.append("mute %d: hit must be an index or null" % i)
    if sorted(seen) != list(range(hits)):
        e.append("every subtitle hit needs exactly one mute row (%d hits, rows for %s)"
                 % (hits, sorted(seen)))
    if len(found) != len(rows):
        e.append("words must have one entry per mute")
    for i, w in enumerate(found):
        if not (isinstance(w, dict) and _text(w.get("word")) and isinstance(w.get("cat"), str)
                and _num(w.get("t")) and _num(w.get("end")) and 0 <= w["t"] <= w["end"]
                and isinstance(w.get("muted"), bool)):
            e.append("words %d: needs {word, cat, t, end, muted}" % i)
    return e


def register(register_impl):
    register_impl("words", words_impl)
    cl.register("words", validate_words)
