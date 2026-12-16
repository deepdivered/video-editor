"""Words step of the clean job: swear mutes from Whisper word times.

The matching and pairing are pure functions in words.py; this module runs
Whisper, writes the project's Words found list and validates the output.
register(register_impl) installs the impl and validator (runner._load_impls).

words   Always runs (All Leave does not skip it). Ticked words come from the
        request's filters (else the project's). No word ticked -> a valid
        empty result, project words cleared, no Whisper. Otherwise the subs
        step's .srt (if any) gives the subtitle hits (time-matched with its
        shift/drift). word_times.py runs in the video-editor container
        (docker exec, nice 19) twice: over the hit windows (line +-1.5 s;
        skipped when there are no hits) and over the whole film (ruling R20:
        subtitles often leave out or bleep swears). Both results are cached
        in scratch/ with a .done marker naming movie and windows, so a
        resumed job does not hear the film again; word_times.py also keeps
        finished 10-minute chunks in <out>.part.json. Pairing:
        words.mutes over words.merge_matches(window matches, film matches).
        Writes project.words (projects.set_words, no rev bump) and records
        {ok, ticked:{word: cat}, srt, shift, drift, hits, mutes, words,
        windows, whisper_words, unchecked, notes}.
Valid   ticked equals request.json's ticked words; srt/shift/drift equal the
        subs output; hits equals a recount from that .srt; every hit index
        has exactly one row and that row's word (and its form) is the hit's
        word; extra whisper-only rows (hit null) are allowed; words has the
        Plan 1 shape [{word, cat, t, end, muted}], one per mute.
"""
import os
import re
import subprocess

from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import steps_scene as ss
from jobrun import words as W

projects = ss.projects

WORD_TIMES_SCRIPT = os.environ.get("JOB_WORD_TIMES", "/work/tools/word_times.py")
WORD_TIMES_TIMEOUT = 8 * 3600
SOURCES = ("whisper", "subtitle-estimate")
NO_WORDS = "no words ticked"
WHOLE_FILM = [[0.0, None]]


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


def _whisper_words(projdir, movie, windows, name):
    """Raw Whisper words over the windows; a finished result for the same windows is reused."""
    wpath = ss._scratch(projdir, name + "-windows.json")
    out = ss._scratch(projdir, name + ".json")
    done = ss._scratch(projdir, name + ".done.json")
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
                       ss._log(projdir, name), on_kill=lambda: _kill_word_times(out))
    if rc != 0:
        raise cl.Invalid(["word_times.py exit %s: %s" % (rc, tail)])
    data = ss._read_json(out)
    if not isinstance(data, list):
        raise cl.Invalid(["word_times.py wrote no word list: %s" % tail])
    ss._write_json(done, want)
    return data


def words_impl(projdir, req):
    subs = ss._step_output(projdir, "subs")
    srt, shift, drift = subs.get("srt"), float(subs["shift"]), float(subs["drift"])
    cats = W.ticked_words(_profile(req))
    base = {"ok": True, "ticked": cats, "srt": srt, "shift": shift, "drift": drift}
    if not cats:
        projects.set_words(req["root"], req["slug"], [])
        return dict(base, hits=0, mutes=[], words=[], windows=0, whisper_words=0, unchecked=0,
                    notes=NO_WORDS)
    rx = W.forms_regex(list(cats))
    hits = []
    if srt is not None:
        try:
            hits = W.subtitle_hits(_read_srt(srt), rx, shift, drift)
        except OSError as e:
            raise cl.Invalid(["cannot read subtitle %s: %s" % (srt, e)])
    windows = W.hit_windows(hits)
    movie = ss.CONTAINER_IN + "/" + req["movie"]
    near = _whisper_words(projdir, movie, windows, "word-times") if windows else []
    film = _whisper_words(projdir, movie, WHOLE_FILM, "word-times-film")
    pool = W.merge_matches(W.whisper_hits(near, rx), W.whisper_hits(film, rx))
    rows = W.mutes(hits, pool)
    found = W.words_list(rows, cats)
    projects.set_words(req["root"], req["slug"], found)
    unchecked = sum(1 for r in rows if r["unchecked"])
    extra = sum(1 for r in rows if r["hit"] is None)
    return dict(base, hits=len(hits), mutes=rows, words=found, windows=len(windows),
                whisper_words=len(near) + len(film), unchecked=unchecked,
                notes="%d subtitle hits, %d mutes (%d from subtitle position, unchecked; "
                      "%d heard by Whisper only)" % (len(hits), len(rows), unchecked, extra))


# ---- validator ----

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def _expected_ticked(projdir):
    """Ticked words of this run's request.json, or None when it has no filters."""
    req = ss._read_json(os.path.join(projdir, "request.json"))
    prof = req.get("filters") if isinstance(req, dict) else None
    return W.ticked_words(prof) if isinstance(prof, dict) else None


def _row_errors(i, r, ticked, hit_words):
    e = []
    word = r.get("word")
    if word not in ticked:
        e.append("mute %d: word must be a ticked word" % i)
    elif not (isinstance(r.get("form"), str)
              and W.forms_regex([word]).fullmatch(r["form"].strip())):
        e.append("mute %d: form %r is not a form of %r" % (i, r.get("form"), word))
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
    elif not (isinstance(h, int) and not isinstance(h, bool)):
        e.append("mute %d: hit must be an index or null" % i)
    elif hit_words is not None and 0 <= h < len(hit_words) and hit_words[h] != word:
        e.append("mute %d: word %r is not its hit's word %r" % (i, word, hit_words[h]))
    return e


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
    hit_words = None
    if (data.get("srt"), data.get("shift"), data.get("drift")) != (
            subs.get("srt"), subs.get("shift"), subs.get("drift")):
        e.append("srt/shift/drift differ from the subs step")
    elif data["srt"] is None or not ticked:
        hit_words = []
    else:
        try:
            hit_words = [h["word"] for h in W.subtitle_hits(
                _read_srt(data["srt"]), W.forms_regex(list(ticked)),
                float(data["shift"]), float(data["drift"]))]
        except (OSError, ValueError, TypeError) as x:
            e.append("cannot re-read subtitle: %s" % x)
    if hit_words is not None and len(hit_words) != hits:
        e.append("subtitle has %d hits, output says %d" % (len(hit_words), hits))
    seen = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            e.append("mute %d must be an object" % i)
            continue
        e += _row_errors(i, r, ticked, hit_words)
        if isinstance(r.get("hit"), int) and not isinstance(r.get("hit"), bool):
            seen.append(r["hit"])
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
