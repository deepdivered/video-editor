"""Words step of the clean job: swear mutes from Whisper word times.

The matching and pairing are pure functions in words.py; this module runs
Whisper, writes the project's Words found list and validates the output.
register(register_impl) installs the impl and validator (runner._load_impls).

words   Always runs (All Leave does not skip it). Ticked words come from the
        request's filters (else the project's). No word ticked -> a valid
        empty result, project words cleared, no Whisper. Otherwise
        word_times.py runs in the video-editor container (docker exec,
        nice 19) first over the whole film (ruling R20: subtitles often leave
        out or bleep swears). Time match (ruling R34): words.subtitle_offset
        times the subs step's .srt against those words; choose_align uses it
        when the editor's align failed, or when it disagrees with the editor's
        by more than 1 s over the subtitle (both logged to job.log, once, and
        the need DISAGREE_NEED); else the editor's shift/drift. A
        self-alignment that replaced a FAILED align is written to scenefind's
        align.json cache (ruling R35) so later scans use it (an editor cache
        is never overwritten). When it replaces a failed align, the subs
        step's ALIGN_NEED is removed from job.needs (projects.remove_needs,
        no rev bump) and listed in needs_cleared (the report step leaves it
        out); if the scan step's sound-scan read the subtitle (not skipped,
        sound notes > 0) the need SCAN_OFF_NEED (off by N.N s) takes its
        place. The hits get the chosen shift/drift, and
        word_times.py then hears the hit windows (line +-1.5 s; skipped when
        there are no hits). Both results are cached in scratch/ with a .done
        marker naming movie and windows, so a resumed job does not hear them
        again; word_times.py also keeps finished 10-minute chunks in
        <out>.part.json. Pairing: words.mutes over words.merge_matches(window
        matches, film matches). Every subtitle-estimate row (Whisper did not
        hear it) adds the need "Swear at m:ss not heard: check". Writes
        project.words (projects.set_words, no rev bump) and records {ok,
        ticked:{word: cat}, srt, shift, drift (the ones used), align:
        {align_source: editor|whisper|none, shift, drift, n_pairs, spread,
        off, editor, self}, needs_cleared, hits, mutes, words, windows,
        whisper_words, unchecked, needs, notes}.
Valid   ticked equals request.json's ticked words; srt equals the subs
        output; align/shift/drift/needs_cleared equal choose_align re-run on
        the subs output and the cached whole-film words; hits equals a
        recount from that .srt; the time-match needs are there; every hit
        index has exactly one row and that row's word (and its form) is the
        hit's word; extra whisper-only rows (hit null) are allowed; every
        subtitle-estimate row has its need;
        words has the Plan 1 shape [{word, cat, t, end, muted}], one per mute.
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
ALIGN_SOURCES = ("editor", "whisper", "none")
ALIGN_DISAGREE = 1.0   # s: self-alignment overrides the editor's when they differ more
NOT_HEARD_NEED = "Swear at %s not heard: check"
SCAN_OFF_NEED = "Sound-scan used unaligned subtitles (off by %.1f s): check scene times"
DISAGREE_NEED = "Subtitle timing: editor and Whisper disagree by %.1f s; Whisper used"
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


def _at(t, shift, drift):
    return t * (1 + drift) + shift


def disagreement(a, b, lines):
    """Largest |time difference| (s) the two time matches give over the subtitle's span."""
    if not lines:
        return abs(a["shift"] - b["shift"])
    ts = (min(l["t0"] for l in lines), max(l["t1"] for l in lines))
    return max(abs(_at(t, a["shift"], a["drift"]) - _at(t, b["shift"], b["drift"])) for t in ts)


def choose_align(subs, lines, fit):
    """The time match the words step uses (ruling R34).

    subs: the subs step output; lines: parse_srt of its .srt; fit: words.subtitle_offset
    (None = no self-alignment). The editor's match is used unless it failed (then the
    self-alignment, if any) or the self-alignment disagrees by more than ALIGN_DISAGREE s.
    -> {align_source: editor|whisper|none, shift, drift, n_pairs, spread, editor, self}."""
    ed = {"shift": float(subs["shift"]), "drift": float(subs["drift"]),
          "failed": ss.ALIGN_NEED in (subs.get("needs") or [])}
    own = None if fit is None else dict(zip(("shift", "drift", "n_pairs", "spread"), fit))
    if subs.get("srt") is None:
        source = "none"
    elif ed["failed"]:
        source = "whisper" if own else "none"
    elif own and disagreement(ed, own, lines) > ALIGN_DISAGREE:
        source = "whisper"
    else:
        source = "editor"
    use = own if source == "whisper" else ed
    return {"align_source": source, "shift": use["shift"], "drift": use["drift"],
            "n_pairs": own["n_pairs"] if own else 0, "spread": own["spread"] if own else None,
            "off": round(disagreement(ed, own, lines), 3) if own else None,
            "editor": ed, "self": own}


def scan_used_subtitles(scan):
    """Did the scan step's sound-scan read the subtitle? (not skipped and > 0 sound notes;
    no recorded scan output counts as yes)."""
    if not isinstance(scan, dict):
        return True
    return "skipped" not in scan and bool(scan.get("sound_notes"))


def align_needs(align, scan):
    """(needs_cleared, needs) for the time match (ruling R35). A failed editor align that
    the self-alignment replaced clears ALIGN_NEED; if the sound-scan read the unaligned
    subtitle a narrower need says by how much. An editor match the self-alignment
    overrode gets the disagreement need."""
    if align["align_source"] != "whisper":
        return [], []
    if align["editor"]["failed"]:
        return [ss.ALIGN_NEED], ([SCAN_OFF_NEED % align["off"]]
                                 if scan_used_subtitles(scan) else [])
    return [], [DISAGREE_NEED % align["off"]]


def _scan_output(projdir):
    try:
        return ss._step_output(projdir, "scan")
    except (cl.Invalid, StopIteration):
        return None


def cache_align(movie, srt, align):
    """Write the self-alignment into scenefind's align.json (the format steps_scene.align
    and scenefind read), so later scans use it."""
    out = os.path.join(ss.FINDS_DIR, ss.finds_slug(movie))
    try:
        os.makedirs(out, exist_ok=True)
        ss._write_json(os.path.join(out, "align.json"), {
            "name": os.path.basename(srt), "shift": align["shift"], "drift": align["drift"],
            "msg": "self-aligned from Whisper (%d word pairs, spread %.2f s)"
                   % (align["n_pairs"], align["spread"])})
    except OSError:
        pass  # the cache only saves a later scan the misaligned subtitle


def align_log(a):
    ed, own = a["editor"], a["self"]
    return ("words: subtitle time match from Whisper (%d word pairs, spread %.2f s): shift "
            "%.2f s, drift %g; editor's: %s" % (
                own["n_pairs"], own["spread"], own["shift"], own["drift"],
                "failed" if ed["failed"] else "shift %.2f s, drift %g" % (ed["shift"],
                                                                         ed["drift"])))


def not_heard_needs(rows):
    """One need per mute row Whisper did not confirm (subtitle-estimate): times only."""
    return [NOT_HEARD_NEED % ss.mmss(r["wt"]) for r in rows
            if r.get("source") == "subtitle-estimate"]


def words_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    subs = ss._step_output(projdir, "subs")
    srt = subs.get("srt")
    cats = W.ticked_words(_profile(req))
    text = None
    if srt is not None:
        try:
            text = _read_srt(srt)
        except OSError as e:
            raise cl.Invalid(["cannot read subtitle %s: %s" % (srt, e)])
    lines = W.parse_srt(text) if text is not None else []
    movie = ss.CONTAINER_IN + "/" + req["movie"]
    # whole film first (ruling R20): it also times the subtitle (ruling R34)
    film = _whisper_words(projdir, movie, WHOLE_FILM, "word-times-film") if cats else []
    align = choose_align(subs, lines, W.subtitle_offset(lines, film) if cats and lines else None)
    shift, drift = align["shift"], align["drift"]
    # the lucky job times its captions with this same match (not a failed editor one)
    projects.set_subs_align(root, slug, {"shift": shift, "drift": drift,
                                         "source": align["align_source"]})
    cleared, align_need = align_needs(align, _scan_output(projdir))
    if align["align_source"] == "whisper":
        line = align_log(align)
        if line not in ((projects.load(root, slug).get("job") or {}).get("log") or []):
            projects.job_update(root, slug, log=line)  # once, also when the step resumes
        if align["editor"]["failed"]:  # never overwrite the editor's own cached match
            cache_align(req["movie"], srt, align)
        if cleared:
            projects.remove_needs(root, slug, cleared)
        ss.add_needs(root, slug, align_need)
    base = {"ok": True, "ticked": cats, "srt": srt, "shift": shift, "drift": drift,
            "align": align, "needs_cleared": cleared}
    if not cats:
        projects.set_words(root, slug, [])
        return dict(base, hits=0, mutes=[], words=[], windows=0, whisper_words=0, unchecked=0,
                    needs=align_need, notes=NO_WORDS)
    rx = W.forms_regex(list(cats))
    hits = W.subtitle_hits(text, rx, shift, drift) if text is not None else []
    windows = W.hit_windows(hits)
    near = _whisper_words(projdir, movie, windows, "word-times") if windows else []
    pool = W.merge_matches(W.whisper_hits(near, rx), W.whisper_hits(film, rx))
    rows = W.mutes(hits, pool)
    found = W.words_list(rows, cats)
    projects.set_words(root, slug, found)
    needs = not_heard_needs(rows)
    ss.add_needs(root, slug, needs)
    needs = align_need + needs
    unchecked = sum(1 for r in rows if r["unchecked"])
    extra = sum(1 for r in rows if r["hit"] is None)
    return dict(base, hits=len(hits), mutes=rows, words=found, windows=len(windows),
                whisper_words=len(near) + len(film), unchecked=unchecked, needs=needs,
                notes="%d subtitle hits, %d mutes (%d from subtitle position, unchecked; "
                      "%d heard by Whisper only); subtitle time match: %s"
                      % (len(hits), len(rows), unchecked, extra, align["align_source"]))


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


def _align_errors(data, subs, ticked, projdir):
    """srt equals the subs step's; align (and shift/drift) is what choose_align gives from
    the subs output and the cached whole-film Whisper words."""
    if data.get("srt") != subs.get("srt"):
        return ["srt differs from the subs step"]
    a = data.get("align")
    if not (isinstance(a, dict) and a.get("align_source") in ALIGN_SOURCES):
        return ["align must be {align_source: editor|whisper|none, shift, drift, n_pairs}"]
    lines, fit = [], None
    try:
        if data["srt"] is not None:
            lines = W.parse_srt(_read_srt(data["srt"]))
        if ticked and lines:
            film = ss._read_json(ss._scratch(projdir, "word-times-film.json"))
            if not isinstance(film, list):
                return ["no whole-film Whisper words to check the time match"]
            fit = W.subtitle_offset(lines, film)
        want = choose_align(subs, lines, fit)
    except (OSError, ValueError, TypeError, KeyError) as x:
        return ["cannot re-check the time match: %s" % x]
    e = []
    for k in ("align_source", "shift", "drift", "n_pairs", "off"):
        if k == "off" and k not in a:
            continue  # recorded before 73afbf9 (a resumed in-flight job)
        if a.get(k) != want[k]:
            e.append("align %s %r, expected %r" % (k, a.get(k), want[k]))
    if (data.get("shift"), data.get("drift")) != (want["shift"], want["drift"]):
        e.append("shift/drift differ from the time match used")
    should, need = align_needs(want, _scan_output(projdir))
    if data.get("needs_cleared") != should:
        e.append("needs_cleared must be %r" % should)
    if not (isinstance(data.get("needs"), list) and all(n in data["needs"] for n in need)):
        e.append("needs must have the time-match lines %r" % need)
    return e


def _align_shape_errors(data, subs):
    if data.get("srt") != subs.get("srt"):
        return ["srt differs from the subs step"]
    a = data.get("align")
    if not (isinstance(a, dict) and a.get("align_source") in ALIGN_SOURCES):
        return ["align must be {align_source: editor|whisper|none, shift, drift, n_pairs}"]
    if not (_num(data.get("shift")) and _num(data.get("drift"))):
        return ["shift and drift must be numbers"]
    return []


def validate_words_recorded(data, projdir):
    return validate_words(data, projdir, live=False)


def validate_words(data, projdir, live=True):
    """live=False (an already-recorded output): the subtitle in /videos/in is not re-read,
    so the time match and the hit count are not re-derived; the rest is checked."""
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
    a_err = (_align_errors(data, subs, ticked, projdir) if live
             else _align_shape_errors(data, subs))
    e += a_err
    if a_err or not live:
        hit_words = None  # hits cannot be recounted without the right time match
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
    needs = data.get("needs")
    if not (isinstance(needs, list) and all(_text(n) for n in needs)):
        e.append("needs must be a list of strings")
    else:
        miss = [n for n in not_heard_needs(r for r in rows if isinstance(r, dict))
                if n not in needs]
        if miss:
            e.append("every subtitle-estimate mute needs its line: missing %s" % miss)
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
    cl.register("words", validate_words, resume=validate_words_recorded)
