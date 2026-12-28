"""YouTube job steps for the job runner (tools/jobrun): the start job and shared helpers.

Jobs (checklist.YT_START_STEPS / YT_CONTINUE_STEPS / YT_RENDER_STEPS; register() installs the impls):
  yt_start     yt_words, yt_transcript, yt_trim, yt_cleanup (this module); then after_job() stops at
               "waiting" for Ed in Claude, or with options.lucky queues yt_continue itself.
  yt_continue  yt_codes, yt_media, yt_first_pass, yt_preview (steps_continue.py), yt_pick_galleries
               (ask_gallery.py: a pick gallery per ask item with a "pick"; nothing under lucky); then "ready", or
               with lucky the job queues yt_render (the only place a render is queued here).
  yt_render    yt_render, yt_check (steps_continue.py).
  yt_apply     yt_apply_picks (ask_gallery.py: Ed's answers to pick galleries), yt_preview, yt_pick_galleries;
               then "ready".
  yt_notes     yt_notes (notes_pass.py: Claude works through Ed's new notes); then back to the state the
               project was in (the request's prev_state). Never a render, lucky or not.

Every step reads and writes the project's edit.json (edit.load / edit.save, retried on a stale rev).
Items a step adds carry "step": <step id>; a re-run first removes that step's own items that are not
Ed's, so nothing doubles. Ed's items (by "ed") are never removed or changed. A step never adds an item
whose time span overlaps one of the same kind that Ed deleted (ed["deleted"]) or one Ed made himself.

Container work (word_times.py, ffprobe, ffmpeg silencedetect / signalstats, yt_render.py) runs in the
video-editor container through _exec() / exec_logged() / run_word_times() (docker exec, nice -n 19);
tests replace them. The Claude batches (trim, codes) get batch_tools(): the run's scratch files only.

yt_words     word_times.py on the recording, cached in <project>/cache/ by the file's size + mtime;
             ffprobe -> ed["src"]; speech-free spans (silencedetect -35 dB, 1 s) for the transcript.
             With a script: script.parse / align / place (codes -> ed["codes"]; a code that could not be
             placed keeps {"ask", "near": the word index of the last matched script word before it}),
             then script.spelling (after place).
yt_transcript transcript.lines -> ed["lines"] and <project>/<title>.en.hi.srt.
yt_trim      options.trim_ends: trim.items with Claude (prompts/trim.md) deciding 2+ candidates.
yt_cleanup   per options: cut silences (cut item pinned to the words either side, params t0/t1 = the
             gap), cut fillers (the word), mute sniffs (between words, params t0/t1), look
             (look.measure of ~20 frames' signalstats -> ed["look"]; None when off; skipped frames
             are counted in job.log; no readable frame at all stops the step with ffmpeg's error).
             Sniff bursts: silencedetect at SNIFF_NOISE / SNIFF_GAP; the sound between two silences that
             lasts 0.1-0.6 s is a burst; cleanup.sniffs keeps only those clear of words.
"""
import json
import os
import re
import shlex
import subprocess

import editorconf
from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import steps_scene as ss
from jobrun import steps_words as sw

from . import cleanup, edit, grade, look, plan, script, sounds, transcript, trim, ytjobs
from . import join as joinmod
from .yt_render import _clean_title, probe_info

projects = ss.projects

HERE = os.path.dirname(os.path.abspath(__file__))
EDITOR = "video-editor"
YT_IN = os.environ.get("JOB_YT_IN") or os.path.join(os.path.dirname(ss.IN_DIR), "youtube")   # host drop folder (videos/in/youtube, beside in/movies)
CONTAINER_YT_IN = "/videos/in/youtube"
LIB_HOST = os.environ.get("JOB_VIDEOS_LIBRARY", editorconf.VIDEOS + "/library")
TRIM_PROMPT = os.path.join(HERE, "prompts", "trim")    # claude_step.fill takes an absolute name
TRIM_FIND_PROMPT = os.path.join(HERE, "prompts", "trim_find")   # lucky: find the ends with no words to go on
SHEET_FRAMES, SHEET_COLS = 24, 6    # contact sheet for trim_find: 24 frames, 6 across, evenly over the window

WAIT_LINE = "⏸ Waiting for you in Claude — paste: YouTube project: %s"
OPTION_DEFAULTS = {"lucky": False, "trim_ends": False, "cut_silence": True, "cut_fillers": True,
                   "mute_sniffs": True, "look": True, "captions": False, "intro": None, "outro": None,
                   "broll": "off", "sounds": "off", "music": "mine",
                   "green": {"on": False, "background": None}}
GAP_NOISE, GAP_MIN = "-35dB", 1.0        # speech-free spans for [no speech] lines
SNIFF_NOISE, SNIFF_GAP = "-45dB", 0.1    # quieter than this between sounds = silence
GRADE_TIMEOUT = 4 * 3600
HOST_WORK = os.environ.get("JOB_WORK_HOST", editorconf.WORK)
EXEC_TIMEOUT = 3600
WORD_TIMES_TIMEOUT = 8 * 3600
_EPS = 1e-6

# the trim prompt lives here, not in jobrun/prompts: its answers get the same check as "trim"
claude_step.ANSWER_CHECKS.setdefault(TRIM_PROMPT, claude_step.ANSWER_CHECKS["trim"])
claude_step.ANSWER_CHECKS.setdefault(TRIM_FIND_PROMPT, claude_step.ANSWER_CHECKS["trim"])


# ---------- container ----------
def _exec(argv, timeout=EXEC_TIMEOUT):
    """docker exec video-editor nice -n 19 <argv> -> CompletedProcess (text)."""
    return subprocess.run(["docker", "exec", EDITOR, "nice", "-n", "19"] + list(argv),
                          capture_output=True, text=True, timeout=timeout)


def exec_logged(projdir, stem, argv, timeout, on_kill=None):
    """A long container run (docker exec, nice 19) through steps_scene._run: output to the run's
    scratch/<stem>-N.log, on_kill on a timeout or a runner stop. -> (exit code, whole log text)."""
    log = ss._log(projdir, stem)
    rc, _ = ss._run(stem, ["docker", "exec", EDITOR, "nice", "-n", "19"] + list(argv), timeout, log,
                    on_kill=on_kill)
    with open(log, encoding="utf-8", errors="replace") as f:
        return rc, f.read()


def kill_render(plan_path):
    """Stop yt_render.py for this plan (container path) and its ffmpeg in the container."""
    pat = shlex.quote("[y]t_render.py " + plan_path)   # [y]: never matches this shell's own command line
    try:
        subprocess.run(["docker", "exec", EDITOR, "sh", "-c",
                        'for p in $(pgrep -f %s); do pkill -P "$p"; kill "$p"; done' % pat],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def batch_tools(projdir):
    """Allow-list for the YouTube Claude batches: read and write the run's scratch files only."""
    w = os.path.join(os.path.abspath(projdir), "scratch")
    return ["Read(/%s/**)" % w, "Write(/%s/**)" % w, "Edit(/%s/**)" % w]


def run_word_times(projdir, movie, windows, out):
    """word_times.py in the container (as the movie words step) -> (exit code, log tail)."""
    return ss._run("word_times.py", sw.word_times_argv(movie, windows, out), WORD_TIMES_TIMEOUT,
                   ss._log(projdir, "yt-word-times"), on_kill=lambda: sw._kill_word_times(out))


def _probe_raw(movie):
    r = _exec(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", movie])
    if r.returncode != 0:
        raise cl.Invalid(["ffprobe failed on %s: %s" % (movie, (r.stderr or "")[-300:])])
    return json.loads(r.stdout)


def probe(movie):
    r = _exec(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", movie])
    if r.returncode != 0:
        raise cl.Invalid(["ffprobe failed on %s: %s" % (movie, (r.stderr or "")[-300:])])
    return probe_info(json.loads(r.stdout))


_SIL = re.compile(r"silence_(start|end):\s*(-?[\d.]+)")


def parse_silences(text, dur):
    """silencedetect log -> [[start, end]]; a silence still open at the end runs to dur."""
    out, start = [], None
    for kind, v in _SIL.findall(text or ""):
        v = max(0.0, float(v))
        if kind == "start":
            start = v
        elif start is not None:
            out.append([start, v])
            start = None
    if start is not None:
        out.append([start, max(start, float(dur))])
    return out


def silences(movie, noise, d, dur):
    r = _exec(["ffmpeg", "-hide_banner", "-nostdin", "-i", movie, "-vn", "-af",
               "silencedetect=n=%s:d=%s" % (noise, d), "-f", "null", "-"])
    if r.returncode != 0:
        raise cl.Invalid(["silencedetect failed: %s" % (r.stderr or "")[-300:]])
    return parse_silences(r.stderr, dur)


SOUNDS = os.environ.get("JOB_YT_SOUNDS", "/work/tools/youtube/sounds.py")
SOUNDS_TIMEOUT = 1800


def heard(movie, words, dur):
    """[music] / [laughter] ... between the words -> (labels, None) or ([], why not). Never stops the job: they are extras."""
    try:
        r = _exec(["python3", SOUNDS, movie], timeout=SOUNDS_TIMEOUT)
        if r.returncode != 0:
            return [], "sound labels failed: %s" % ((r.stderr or "").strip().splitlines() or ["?"])[-1][-200:]
        return sounds.free(sounds.spans(json.loads(r.stdout)["scores"]), words, dur), None
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        return [], "sound labels failed: %s" % type(e).__name__


def bursts(sil, dur, lo=cleanup.SNIFF_MIN, hi=cleanup.SNIFF_MAX):
    """Sound between consecutive silences lasting lo..hi s: [(t0, t1)]."""
    out = []
    for (_, a), (b, _) in zip(sil, sil[1:]):
        if lo - _EPS <= b - a <= hi + _EPS:
            out.append((round(a, 6), round(b, 6)))
    return out


def parse_signalstats(text):
    """metadata=print output -> one dict per frame holding every look.KEYS value (others skipped)."""
    frames, cur = [], None
    for line in (text or "").splitlines():
        line = line.strip()
        if line.startswith("frame:"):
            cur = {}
            frames.append(cur)
            continue
        m = re.match(r"lavfi\.signalstats\.([A-Z]+)=(-?[\d.]+)$", line)
        if m and cur is not None and m.group(1) in look.KEYS:
            cur[m.group(1)] = float(m.group(2))
    return [f for f in frames if all(k in f for k in look.KEYS)]


CROP_SAMPLES = 5


def picture_box(movie, dur, n=CROP_SAMPLES):
    """"W:H:X:Y" of the picture inside black bars (cropdetect over n moments; the box seen most), else None."""
    seen = {}
    for k in range(n):
        t = dur * (k + 0.5) / n
        r = _exec(["ffmpeg", "-hide_banner", "-nostdin", "-ss", "%.3f" % t, "-i", movie, "-frames:v", "5",
                   "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"])
        got = re.findall(r"crop=(\d+:\d+:\d+:\d+)", (r.stdout or "") + (r.stderr or ""))
        if got:
            seen[got[-1]] = seen.get(got[-1], 0) + 1
    return max(seen, key=seen.get) if seen else None


def container_path(host):
    """The video-editor container's path of a file under the editor work folder, else None."""
    h = os.path.abspath(host)
    return "/work" + h[len(HOST_WORK):] if h.startswith(HOST_WORK.rstrip("/") + "/") else None


def make_graded(root, slug, projdir, movie, dur):
    """Grade the recording's picture with AutoAdjust (grade.py) -> (container path of the graded copy, None),
    or (None, why) when it could not be made. The copy is on the recording's own timeline and lives in the
    project folder (root/slug/graded.mp4), so it survives re-runs."""
    out = container_path(os.path.join(root, slug, grade.OUT_NAME))
    if not out:
        return None, "project folder is not under the editor work folder"
    info = probe(movie)
    dur = info["dur"] or dur       # the file's own length: the graded copy must match it
    box = picture_box(movie, dur) or "%d:%d:0:0" % (info["w"], info["h"])
    look = os.path.join(root, slug, "look.json")          # the project folder, where Color Lab saves it (projdir is one run's folder)
    argv = grade.worker_argv(movie, out, box, info["fps"], int(dur * info["fps"]), look=look if os.path.exists(look) else None)
    rc, tail = ss._run("grade", argv, GRADE_TIMEOUT, ss._log(projdir, "yt-grade"))
    if rc != 0:
        return None, "grade worker failed: %s" % (tail or "")[-300:]
    try:
        got = probe(out)["dur"]
    except cl.Invalid as e:
        return None, str(e)
    if abs(got - dur) > 2.0:
        return None, "graded copy is %.1f s, recording is %.1f s" % (got, dur)
    return out, None


# ---------- edit.json ----------
def options(ed):
    o = dict(OPTION_DEFAULTS)
    o.update(ed.get("options") or {})
    return o


def source_paths(ed):
    """(host path, container path) of the recording."""
    j = ed.get("joined")
    if isinstance(j, str) and j.startswith("/work/") and ".." not in j.split("/"):
        return HOST_WORK.rstrip("/") + j[len("/work"):], j
    src = ed.get("source") or ""
    name = src[len(CONTAINER_YT_IN) + 1:] if src.startswith(CONTAINER_YT_IN + "/") else src
    if not name or name.startswith("/") or ".." in name.split("/"):
        raise cl.Invalid(["bad recording name %r" % src])
    return os.path.join(YT_IN, name), CONTAINER_YT_IN + "/" + name


JOIN_TIMEOUT = 6 * 3600


def _clip_name(n):
    if not isinstance(n, str) or not n or n.startswith("/") or ".." in n.split("/"):
        raise cl.Invalid(["bad clip name %r" % (n,)])
    return n


def ensure_joined(root, slug, projdir):
    """Several recordings joined in Ed's order (edit.json "join": [drop file names]) into <project>/joined.mp4, which then
    stands in for the recording everywhere (source_paths). Made once per set of files and order. -> the edit.json."""
    ed = edit.load(root, slug)
    names = ed.get("join")
    if not (isinstance(names, list) and len(names) >= 2):
        return ed
    sig, hosts, conts = [], [], []
    for n in names:
        _clip_name(n)
        h = os.path.join(YT_IN, n)
        try:
            st = os.stat(h)
        except OSError:
            raise cl.Invalid(["clip not found: %s" % n])
        sig.append([n, st.st_size, st.st_mtime])
        hosts.append(h)
        conts.append(CONTAINER_YT_IN + "/" + n)
    out_host = os.path.join(project_dir({"root": root, "slug": slug}), "joined.mp4")
    out = container_path(out_host)
    if out is None:
        raise cl.Invalid(["the project folder is not under the editor work folder"])
    if ed.get("joined") == out and ed.get("joined_sig") == sig and os.path.exists(out_host):
        return ed
    infos = [_probe_raw(c) for c in conts]
    try:
        how = joinmod.mode(infos, names)
    except ValueError as e:
        raise cl.Invalid([str(e)])
    if how == "copy":
        lst_host = os.path.join(project_dir({"root": root, "slug": slug}), "join.txt")
        with open(lst_host, "w", encoding="utf-8") as f:
            f.write(joinmod.concat_list(conts))
        argv = joinmod.copy_argv(container_path(lst_host), out)
    else:
        argv = joinmod.encode_argv(conts, infos, out)
    rc, log = exec_logged(projdir, "yt-join", argv, JOIN_TIMEOUT)
    if rc != 0 or not os.path.exists(out_host):
        raise cl.Invalid(["joining the recordings failed: %s" % (log or "")[-300:]])
    info = joinmod.offsets(infos, names)

    def fn(e):
        e["joined"], e["joined_sig"], e["clip_info"] = out, sig, info
    update(root, slug, fn)
    return edit.load(root, slug)


def update(root, slug, fn, tries=5):
    """Load edit.json, fn(ed) changes it, save; again on a stale rev (Ed saved meanwhile). Returns fn's value."""
    for _ in range(tries):
        ed = edit.load(root, slug)
        out = fn(ed)
        try:
            edit.save(root, slug, ed, ed["rev"])
            return out
        except edit.StaleRev:
            continue
    raise cl.Invalid(["edit.json kept changing; try again"])


def duration(ed):
    words = ed.get("words") or []
    d = max([plan._num((ed.get("src") or {}).get("duration"))] + [plan._num(w.get("t1")) for w in words])
    return d if d > 0 else 1e9


def item_span(ed, it):
    return plan.item_times(ed.get("words") or [], it, duration(ed))


def _overlap(a, b):
    return a[0] < b[1] - _EPS and b[0] < a[1] - _EPS


def blocked(ed, kind, span):
    """Ed's word is final: a span of this kind overlapping one he deleted or one he made."""
    for d in ed.get("deleted") or []:
        if isinstance(d, dict) and d.get("kind") == kind and _overlap(span, item_span(ed, d)):
            return True
    return any(it.get("by") == "ed" and it.get("kind") == kind and _overlap(span, item_span(ed, it))
               for it in ed.get("items") or [])


def drop_own(ed, step):
    """Remove this step's earlier items (never Ed's)."""
    ed["items"] = [it for it in ed.get("items") or [] if not (it.get("step") == step and it.get("by") != "ed")]


def add(ed, step, kind, start_word, end_word, **fields):
    """edit.add_item unless blocked(); the item remembers its step. Returns the item or None."""
    it = {"kind": kind, "start_word": start_word, "end_word": end_word, "params": fields.get("params") or {}}
    if blocked(ed, kind, item_span(ed, it)):
        return None
    return edit.add_item(ed, kind, start_word, end_word, step=step, **fields)


def apply_cuts(ed):
    """Cuts win (Review Focus 2): an item (not a cut, intro or outro, not Ed's, no own t0/t1) keeps only
    its words that no ok cut removes, trimmed from both ends; nothing left -> an ask item."""
    words = ed.get("words") or []
    cuts = [item_span(ed, it) for it in ed.get("items") or []
            if it.get("kind") == "cut" and it.get("status") == "ok"]
    gone = {i for i, w in enumerate(words)
            if any(a <= w["t0"] + _EPS and w["t1"] <= b + _EPS for a, b in cuts)}
    for it in ed.get("items") or []:
        p = it.get("params") or {}
        if (it.get("by") == "ed" or it.get("kind") in ("cut", "intro", "outro") or "t0" in p or "t1" in p
                or not all(plan._ok_index(words, it.get(k)) for k in ("start_word", "end_word"))):
            continue
        s, e = it["start_word"], it["end_word"]
        while s <= e and s in gone:
            s += 1
        while e >= s and e in gone:
            e -= 1
        if s > e:
            if it.get("status") != "ask":
                it["status"] = "ask"
                it["question"] = "Every word this was on is cut. Where should it go?"
        else:
            it["start_word"], it["end_word"] = s, e
    return ed


def mmss(t):
    return ss.mmss(t)


def _record(projdir, step_id, data):
    """Write a step output as the runner does (tests and resume read it with step_output)."""
    cl.record(projdir, _step(step_id), data)


def _step(step_id):
    for steps in (cl.YT_START_STEPS, cl.YT_CONTINUE_STEPS, cl.YT_RENDER_STEPS):
        for s in steps:
            if s.id == step_id:
                return s
    raise KeyError(step_id)


def step_output(projdir, step_id):
    try:
        with open(cl.out_path(projdir, _step(step_id)), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        raise cl.Invalid(["no recorded output from step %s" % step_id])
    return data


def project_dir(req):
    return os.path.join(req["root"], req["slug"])


# ---------- yt_words ----------
def _clean_words(raw):
    out = []
    for w in raw or []:
        if isinstance(w, dict) and isinstance(w.get("w"), str) and w["w"].strip():
            out.append({"w": w["w"].strip(), "t0": float(w["t0"]), "t1": float(w["t1"]),
                        "p": float(w.get("p") or 0)})
    out.sort(key=lambda w: w["t0"])
    return out


def _cached_words(projdir, req, host, movie):
    try:
        st = os.stat(host)
    except OSError:
        raise cl.Invalid(["recording not found: %s" % host])
    cache = os.path.join(project_dir(req), "cache")
    os.makedirs(cache, exist_ok=True)
    out, done = os.path.join(cache, "words.json"), os.path.join(cache, "words.done.json")
    want = {"movie": movie, "size": st.st_size, "mtime": st.st_mtime}
    prev = ss._read_json(out)
    if ss._read_json(done) == want and isinstance(prev, list):
        return prev, True
    for p in (out, done, out + ".part.json"):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    windows = os.path.join(cache, "words-windows.json")
    ss._write_json(windows, sw.WHOLE_FILM)
    rc, tail = run_word_times(projdir, movie, windows, out)
    data = ss._read_json(out)
    if rc != 0 or not isinstance(data, list):
        raise cl.Invalid(["word_times.py exit %s: %s" % (rc, tail)])
    ss._write_json(done, want)
    return data, False


def place_codes(text, words):
    """(codes, words): codes placed on the words, then the script's spelling (after place)."""
    plain, codes = script.parse(text)
    mapping = script.align(plain, words)
    placed = script.place(codes, mapping, words)
    for c, p in zip(codes, placed):
        if "ask" in p:
            before = [mapping[k] for k in mapping if k < c["after"]]
            p["near"] = max(before) if before else 0
    return placed, script.spelling(plain, mapping, words)


def words_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    ed = ensure_joined(root, slug, projdir)
    host, movie = source_paths(ed)
    raw, cached = _cached_words(projdir, req, host, movie)
    words = _clean_words(raw)
    info = probe(movie)
    dur = float(info.get("dur") or 0) or (words[-1]["t1"] if words else 0.0)
    gaps = silences(movie, GAP_NOISE, GAP_MIN, dur)
    labels, why = heard(movie, words, dur)
    codes = []
    text = ed.get("script")
    if isinstance(text, str) and text.strip():
        codes, words = place_codes(text, words)

    def fn(e):
        e["words"] = words
        e["codes"] = codes
        e["src"] = {"duration": dur, "width": info.get("w"), "height": info.get("h"), "fps": info.get("fps"),
                    "audio": info.get("audio")}
    update(root, slug, fn)
    return {"ok": True, "words": len(words), "cached": cached, "gaps": gaps, "sounds": labels, "codes": len(codes),
            "duration": dur, "summary": "%d words%s, %d codes, %s" % (
                len(words), " (cached)" if cached else "", len(codes), why or "%d sound labels" % len(labels))}


# ---------- yt_transcript ----------
def srt_path(req, title):
    return os.path.join(project_dir(req), "%s.en.hi.srt" % _clean_title(title))


def transcript_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    said = step_output(projdir, "yt_words")
    ed = edit.load(root, slug)
    lines = transcript.lines(ed.get("words") or [], said.get("gaps") or [], said.get("sounds") or [])
    path = srt_path(req, ed.get("title"))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(transcript.srt(lines))
    os.replace(tmp, path)

    def fn(e):
        e["lines"] = lines
    update(root, slug, fn)
    return {"ok": True, "lines": len(lines), "srt": path}


# ---------- yt_trim ----------
def _line_rows(lines):
    return [{"n": l["n"], "start": l["start"], "end": l["end"], "text": l["text"]} for l in lines]


def ask_trim(projdir, head, tail, cands, start_words, end_words):
    item = {"id": "trim", "head_lines": _line_rows(head), "tail_lines": _line_rows(tail),
            "start_candidates": cands["start"], "end_candidates": cands["end"],
            "start_words": start_words or "", "end_words": end_words or ""}
    a = claude_step.run_batched("yt_trim", [item], TRIM_PROMPT, {}, projdir, size=1,
                                tools=batch_tools(projdir))["answers"][0]
    return {"start": a.get("start"), "end": a.get("end")}


def trim_sheet(projdir, ed, t0, t1, name):
    """A contact sheet of the window t0..t1 (SHEET_FRAMES frames, left to right, top to bottom, evenly spaced)
    in <projdir>/scratch -> {"file", "t0", "step"}, or None when ffmpeg fails (Claude then reads lines only)."""
    span = max(1.0, t1 - t0)
    step = span / SHEET_FRAMES
    out = os.path.join(os.path.abspath(projdir), "scratch", name)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    _, movie = source_paths(ed)
    r = _exec(["ffmpeg", "-v", "error", "-y", "-ss", "%.3f" % t0, "-t", "%.3f" % span, "-i", movie,
               "-vf", "fps=1/%.3f,scale=320:-2,tile=%dx%d" % (step, SHEET_COLS, SHEET_FRAMES // SHEET_COLS),
               "-frames:v", "1", claude_step.container_path(out)])
    if r.returncode != 0:
        return None
    return {"file": out, "t0": round(t0, 3), "step": round(step, 3)}


def find_trim(projdir, ed, head, tail, need, start_words, end_words):
    """Lucky only: Claude places the open ends from the lines and contact sheets -> {"start": n|None, "end": n|None}."""
    hs = trim_sheet(projdir, ed, head[0]["start"], head[-1]["end"], "trim-head.jpg") if head else None
    ts = trim_sheet(projdir, ed, tail[0]["start"], tail[-1]["end"], "trim-tail.jpg") if tail else None
    item = {"id": "trim", "need": sorted(need), "head_lines": _line_rows(head), "tail_lines": _line_rows(tail),
            "start_words": start_words or "", "end_words": end_words or "",
            "head_sheet": hs["file"] if hs else None, "head_sheet_t0": hs["t0"] if hs else None,
            "head_sheet_step": hs["step"] if hs else None,
            "tail_sheet": ts["file"] if ts else None, "tail_sheet_t0": ts["t0"] if ts else None,
            "tail_sheet_step": ts["step"] if ts else None}
    a = claude_step.run_batched("yt_trim_find", [item], TRIM_FIND_PROMPT, {}, projdir, size=1,
                                tools=batch_tools(projdir))["answers"][0]
    return {"start": a.get("start"), "end": a.get("end")}


def trim_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    ed = edit.load(root, slug)
    o = options(ed)
    new = []
    if o.get("trim_ends"):
        sw_, ew = o.get("start_words"), o.get("end_words")
        lucky = o.get("lucky") is True     # lucky never asks Ed: trim takes its best guess
        new = trim.items(ed.get("lines") or [], ed.get("words") or [], sw_ or "", ew or "",
                         lambda h, t, c: ask_trim(projdir, h, t, c, sw_, ew), lucky=lucky,
                         find=lambda h, t, need: find_trim(projdir, ed, h, t, need, sw_, ew))
        if lucky and ed.get("words"):
            got = trim.sides(new)
            notes = [n for side, n in (("start", "Lucky: could not place the start; kept it"),
                                       ("end", "Lucky: could not place the end; kept it")) if side not in got]
            if notes:
                projects.add_needs(root, slug, notes)

    def fn(e):
        drop_own(e, "yt_trim")
        return [add(e, "yt_trim", it.pop("kind"), it.pop("start_word"), it.pop("end_word"), **it)
                for it in [dict(x) for x in new]]
    added = [a for a in update(root, slug, fn) if a]
    if not o.get("trim_ends"):
        return {"ok": True, "items": 0, "summary": "trim the ends is off"}
    return {"ok": True, "items": len(added), "asks": sum(1 for a in added if a["status"] == "ask")}


# ---------- yt_cleanup ----------
def _before(words, t):
    """Index of the last word ending at or before t (0 when none)."""
    k = 0
    for i, w in enumerate(words):
        if w["t1"] <= t + _EPS:
            k = i
        else:
            break
    return k


def cleanup_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    ed = edit.load(root, slug)
    o = options(ed)
    words = ed.get("words") or []
    new = []
    if o.get("cut_silence"):
        for a, b in cleanup.silences(words):
            i = _before(words, a)
            new.append(("cut", i, min(i + 1, len(words) - 1), {"t0": a, "t1": b}, "silence"))
    if o.get("cut_fillers"):
        new += [("cut", i, i, {}, "filler") for i in cleanup.fillers(words)]
    movie, dur = None, duration(ed)
    saved_look = os.path.exists(os.path.join(root, slug, "look.json"))     # Ed's Color Lab look counts as asking for it
    if o.get("mute_sniffs") or o.get("look") or saved_look:
        _, movie = source_paths(ed)
    if o.get("mute_sniffs") and len(words) > 1:
        found = cleanup.sniffs(words, bursts(silences(movie, SNIFF_NOISE, SNIFF_GAP, dur), dur))
        for a, b in found:
            i = _before(words, a)
            new.append(("mute", i, min(i + 1, len(words) - 1), {"t0": a, "t1": b}, "sniff"))
    graded = None
    if o.get("look") or saved_look:
        graded, why = make_graded(root, slug, projdir, movie, dur)
        if not graded:
            projects.job_update(root, slug, log="look: picture not graded, kept the original (%s)" % why)

    def fn(e):
        drop_own(e, "yt_cleanup")
        e["look"] = None
        e["graded"] = graded
        return [add(e, "yt_cleanup", k, s, t, params=p, source=src) for k, s, t, p, src in new]
    added = [a for a in update(root, slug, fn) if a]
    count = {}
    for a in added:
        count[a["source"]] = count.get(a["source"], 0) + 1
    return {"ok": True, "items": len(added), "by_source": count, "look": graded is not None,
            "summary": ", ".join("%s=%d" % kv for kv in sorted(count.items())) or "nothing to clean"}


# ---------- after a job ----------
def _after_notes(root, slug, req):
    """The project gets its state from before the notes pass back; the log says how the notes went."""
    prev = req.get("prev_state")
    since = str(req.get("made_at") or "")[:19]      # both times are UTC, to the second
    # counted from the notes, not the step's output: right too when a restarted step found them already done
    got = [n.get("status") for n in edit.load(root, slug).get("notes") or []
           if isinstance(n, dict) and n.get("processed_at") and str(n["processed_at"])[:19] >= since]
    done = got.count("done")
    projects.job_update(root, slug, state=prev if prev in ytjobs.NOTES_FROM else "ready",
                        log="notes: %d done, %d need you" % (done, len(got) - done))


def after_job(root, slug, kind, req=None):
    """What follows a finished job (runner.run_once calls it). Renders are queued only for lucky.
    req: the job's request body (only yt_notes uses it: prev_state, made_at)."""
    if kind == "yt_notes":
        _after_notes(root, slug, req or {})
        return
    lucky = options(edit.load(root, slug)).get("lucky") is True
    if kind == "yt_start":
        if lucky:
            projects.queue_request(root, "yt_continue", slug, {"lucky": True})
            projects.job_update(root, slug, state="queued", log="lucky: going on without a pause")
        elif options(edit.load(root, slug)).get("quick") is True:       # Quick edit: nothing to talk over, he edits it himself
            projects.job_update(root, slug, state="ready", log="quick edit: ready")
        else:
            projects.add_needs(root, slug, [WAIT_LINE % slug])
            projects.job_update(root, slug, state="waiting", log="waiting for Ed in Claude")
    elif kind == "yt_continue":
        if lucky:
            projects.queue_request(root, "yt_render", slug, {"lucky": True})
            projects.job_update(root, slug, state="render queued", log="lucky: full render queued")
        else:
            projects.job_update(root, slug, state="ready")
    elif kind == "yt_apply":      # Ed's picks applied, a fresh preview made; renders only on his say-so
        projects.job_update(root, slug, state="ready")


def register(register_impl):
    from . import ask_gallery, notes_pass
    from . import steps_continue as sc
    register_impl("yt_apply_picks", ask_gallery.apply_impl)
    register_impl("yt_pick_galleries", ask_gallery.pick_galleries_impl)
    for sid, fn in (("yt_words", words_impl), ("yt_transcript", transcript_impl), ("yt_trim", trim_impl),
                    ("yt_cleanup", cleanup_impl), ("yt_codes", sc.codes_impl), ("yt_media", sc.media_impl),
                    ("yt_first_pass", sc.first_pass_impl), ("yt_preview", sc.preview_impl),
                    ("yt_render", sc.render_impl), ("yt_check", sc.check_impl), ("yt_notes", notes_pass.run)):
        register_impl(sid, fn)
