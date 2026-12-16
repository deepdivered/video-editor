"""marks -> blur -> draft steps (both jobs; the notes job's marks step is a pass-through).

Each impl is callable(projdir, req) -> output dict (see runner.py). register()
installs impls and validators (runner._load_impls). Pure parts (mapping, filter
strings, per-frame plans, naming) are tested on the host; tools/draft.py runs
in the video-editor container and only applies the plan.

marks   Clean job: review answers + word mutes -> claude marks, written with
        projects.merge_claude_marks (one rev bump; Ed's and touched marks
        kept; a re-run keeps ids, no duplicates). Answer action -> mode:
        cut C, blur B, pan P, mute M, leave no mark. The answer's reason names
        the scene type (nudity, sex scene, heavy petting, sex sounds); when
        the answer's action differs from Ed's choice for that type, the
        answer's action is kept with unsure: true. Pan answers have no edge or
        centre: P mark with no dots, unsure, note PAN_NOTE and a needs line.
        One M mark per word mute row (unchecked rows unsure). Every mark has
        by "claude", reason and conf, and no status (status "open" means a
        note for the notes job). guide_items[].found_mark_id is set from the
        answers' guide_item (projects.set_guide_found: no rev bump).
        Output {ok, ids, review_ids, word_ids, guide_found, needs}.
        Notes job: {ok: true, ids: []} (ruling R6).
blur    (heavy) Claude B marks without shapes (untouched, no keyframes):
        nude_scan.py over their ranges (one call, cached in scratch), then
        auto_blur.py's CSRT tracking with EXPORT_MARKS/EXPORT_ONLY per mark,
        whose exported keyframes become the mark's pts {t,id,x,y,w,h,a} (one
        id per tracked event; auto_blur's own blur style pad is in the box).
        So the mark tool shows and edits the same blur the draft bakes in.
        A mark with no detector hit (or nothing tracked) keeps no shapes,
        gets unsure: true and a needs line. Marks change -> one rev bump.
        Output {ok, blurs:[{id,start,end,hits,keyframes}], no_hits, needs}.
draft   (heavy) Render plan from the project's current marks (scratch/
        draft-plan.json), then tools/draft.py in the container: 640 wide,
        -preset veryfast; silent ranges (M and C marks) faded over 25 ms;
        blurs (B keyframes) and pans (P dots, cropped like the mark tool's pan
        preview inside the picture area) baked in; C ranges 85% black with a
        red "CUT m:ss" label. Output /videos/out/drafts/<Title> - draft N
        (low-res).mp4, N picked by draft.py. Valid if the file exists and its
        duration is within 1 s of the source (ffprobe in the container). A
        draft this run already made (scratch/draft-result.json) that still
        validates is reused, so a restart makes no new N. Does not touch
        project drafts[] or job state (report step).
"""
import json
import math
import os
import re
import subprocess

from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import pan
from jobrun import steps_scene as ss

projects = ss.projects

EDITOR = ss.EDITOR
VIDEOS_HOST = os.environ.get("JOB_VIDEOS", "/srv/mergerfs/storage/storage/videos")
CONTAINER_VIDEOS = "/videos"
DRAFT_DIR = CONTAINER_VIDEOS + "/out/drafts"
DRAFT_SCRIPT = os.environ.get("JOB_DRAFT", "/work/tools/draft.py")
NUDE_SCAN = os.environ.get("JOB_NUDE_SCAN", "/work/tools/nude_scan.py")
AUTO_BLUR = os.environ.get("JOB_AUTO_BLUR", "/work/tools/auto_blur.py")

DRAFT_W = 640
FADE = 0.025          # s: mute fade to and from 0 volume
DIM = 0.85            # cut overlay: 85% black
DUR_SLACK = 1.0       # s: draft duration vs source
AREA_FRAMES = 16      # frames sampled for the picture area (as the mark tool)
AREA_W = 160
SCAN_TIMEOUT = 4 * 3600
TRACK_TIMEOUT = 2 * 3600
DRAFT_TIMEOUT = 10 * 3600
PROBE_TIMEOUT = 120

MODES = {"cut": "C", "blur": "B", "pan": "P", "mute": "M"}
PAN_NOTE = "Pan: set the edge and centre"
# review.md's reason words -> filters.json scene keys
CATEGORY_WORDS = (("sex sound", "sex_heard"), ("heard", "sex_heard"), ("moan", "sex_heard"),
                  ("petting", "hot_heavy"), ("hot and heavy", "hot_heavy"),
                  ("sex", "sex_seen"), ("nud", "nudity"), ("naked", "nudity"))
WORD_CONF = {"whisper": 0.9, "subtitle-estimate": 0.5}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def mmss(t):
    t = int(max(0, t))
    return "%d:%02d" % (t // 60, t % 60)


# ---- marks: pure ----

def category_of(reason):
    """Scene key (filters.json) a review reason names, or None."""
    r = (reason or "").lower()
    for word, key in CATEGORY_WORDS:
        if word in r:
            return key
    return None


def review_marks(answers, actions):
    """(marks, guide items) for the non-leave answers, in answer order.

    guide items[i] is the answer's guide_item text (or None) for marks[i]."""
    marks, guide = [], []
    for a in answers:
        mode = MODES.get(a.get("action"))
        if mode is None:
            continue
        chosen = actions.get(category_of(a.get("reason")))
        m = {"mode": mode, "start": float(a["start"]), "end": float(a["end"]),
             "by": "claude", "reason": a["reason"], "conf": a["conf"],
             "unsure": bool(a.get("unsure")) or (chosen is not None and chosen != a["action"])}
        notes = []
        if mode in ("B", "P"):
            m["pts"] = []
        if mode == "P":
            m["unsure"] = True
            notes.append(PAN_NOTE)
        if _text(a.get("story_note")):
            notes.append(a["story_note"].strip())
        if notes:
            m["note"] = " · ".join(notes)
        marks.append(m)
        guide.append(a["guide_item"] if _text(a.get("guide_item")) else None)
    return marks, guide


def word_marks(rows):
    """One M mark per word mute row; rows heard only on the subtitle line are unsure."""
    return [{"mode": "M", "start": r["t"], "end": r["end"], "by": "claude",
             "reason": "swear word", "conf": WORD_CONF.get(r.get("source"), 0.5),
             "unsure": bool(r.get("unchecked")), "note": r.get("form") or r["word"]}
            for r in rows]


def pan_needs(marks):
    return ["pan at %s: set the edge and centre in the mark tool" % mmss(m["start"])
            for m in marks if m["mode"] == "P" and not pan._dots(m)]


# ---- draft plan: pure ----

def _span(m):
    s, e = m.get("start"), m.get("end")
    return (float(s), float(e)) if _num(s) and _num(e) and s <= e else None


def silent_ranges(marks, fade=FADE):
    """Merged [start, end] of M and C marks (cuts are silent in the draft)."""
    spans = sorted(sp for m in marks if isinstance(m, dict) and m.get("mode") in ("M", "C")
                   for sp in [_span(m)] if sp and sp[1] > sp[0])
    out = []
    for a, b in spans:
        if out and a <= out[-1][1] + 2 * fade:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def mute_filter(ranges, fade=FADE):
    """ffmpeg -af: each range faded to 0 volume over `fade` s before it and back after it.

    asetnsamples keeps audio frames at 64 samples so eval=frame follows the fade."""
    if not ranges:
        return ""
    parts = ["asetnsamples=n=64:p=0"]
    for a, b in ranges:
        parts.append("volume=volume='clip(max((%.3f-t)/%g,(t-%.3f)/%g),0,1)'"
                     ":eval=frame:enable='between(t,%.3f,%.3f)'"
                     % (a, fade, b, fade, a - fade, b + fade))
    return ",".join(parts)


def _cuts(marks):
    return [m for m in marks if isinstance(m, dict) and m.get("mode") == "C" and _span(m)]


def _cut_of(cuts, t):
    best = None
    for m in cuts:
        if m["start"] <= t <= m["end"] and (best is None or m["end"] > best["end"]):
            best = m
    return best


def cut_label(marks, t):
    """review-ui.js cutLabel: "CUT m:ss" (length of the containing cut) or None."""
    c = _cut_of(_cuts(marks), t)
    if not c:
        return None
    n = c["end"] - c["start"]
    if n < 1:
        return "CUT 0:00." + str(max(0, pan.js_round(n * 10)))
    s = pan.js_round(n)
    return "CUT %d:%02d" % (s // 60, s % 60)


def cut_overlays(marks):
    """[{t0, t1, label}]: the stretches the draft covers, each with the label shown there."""
    cuts = _cuts(marks)
    pts = sorted({float(v) for m in cuts for v in (m["start"], m["end"])})
    out = []
    for a, b in zip(pts, pts[1:]):
        label = cut_label(cuts, (a + b) / 2)
        if label is None:
            continue
        if out and out[-1]["t1"] == a and out[-1]["label"] == label:
            out[-1]["t1"] = b
        else:
            out.append({"t0": a, "t1": b, "label": label})
    return out


def _frames(start, end, fps):
    return range(max(0, pan.js_round(start * fps)), pan.js_round(end * fps) + 1)


def blur_frames(marks, fps):
    """{frame: [[x, y, w, h, a, shape, style], ...]} from B keyframes (centre, fractions).

    Same glide as the mark tool and auto_blur.py: each id holds its first/last
    keyframe outside them and is linear between."""
    out = {}
    for m in marks:
        if not isinstance(m, dict) or m.get("mode") != "B" or not _span(m):
            continue
        kf = [q for q in (m.get("pts") or []) if q.get("w")]
        for idv in sorted({q.get("id") or 0 for q in kf}):
            K = sorted((q for q in kf if (q.get("id") or 0) == idv), key=lambda q: q["t"])
            for fi in _frames(m["start"], m["end"], fps):
                t = fi / fps
                if t <= K[0]["t"]:
                    q = K[0]
                elif t >= K[-1]["t"]:
                    q = K[-1]
                else:
                    i = max(j for j in range(len(K) - 1) if K[j]["t"] <= t)
                    w = (t - K[i]["t"]) / (K[i + 1]["t"] - K[i]["t"])
                    q = {k: K[i][k] * (1 - w) + K[i + 1][k] * w for k in "xywh"}
                    q["a"] = (K[i].get("a") or 0) * (1 - w) + (K[i + 1].get("a") or 0) * w
                out.setdefault(fi, []).append([q["x"], q["y"], q["w"], q["h"], q.get("a") or 0,
                                               m.get("shape") or "oval", m.get("style") or None])
    return out


def has_pan(marks):
    return any(isinstance(m, dict) and m.get("mode") == "P" and _span(m)
               and pan.pan_size(m) is not None for m in marks)


def pan_frames(marks, fps, area):
    """{frame: [x, y, w, h]} crop window (frame fractions), like the mark tool's pan preview:
    first P mark covering the frame, one size per pan, scaled back into `area`."""
    out = {}
    for m in marks:
        if not isinstance(m, dict) or m.get("mode") != "P" or not _span(m):
            continue
        s = pan.pan_size(m, area)
        if s is None:
            continue
        for fi in range(max(0, math.ceil(m["start"] * fps)), math.floor(m["end"] * fps) + 1):
            t = fi / fps
            if fi in out or not (m["start"] <= t <= m["end"]):
                continue
            c = pan.pan_crop(pan.pan_edge(m, t), s, area)
            if c:
                out[fi] = [c["x"], c["y"], c["w"], c["h"]]
    return out


def accumulate(frames, W, H):
    """Brightest value (max of R, G, B) per row and per column over rgb24 frames."""
    rows, cols = [0] * H, [0] * W
    for data in frames:
        for y in range(H):
            o = y * W * 3
            for x in range(W):
                p = o + x * 3
                v = max(data[p], data[p + 1], data[p + 2])
                if v > rows[y]:
                    rows[y] = v
                if v > cols[x]:
                    cols[x] = v
    return rows, cols


def _ratio(s, default=1.0):
    try:
        a, b = str(s).replace(":", "/").split("/")
        a, b = float(a), float(b)
        return a / b if a > 0 and b > 0 else default
    except (ValueError, TypeError):
        return default


def draft_size(src):
    """(640, even height) for the source's display shape."""
    dar = src["w"] * _ratio(src.get("sar")) / src["h"]
    return DRAFT_W, max(2, pan.js_round(DRAFT_W / dar / 2) * 2)


# ---- container calls (patched in tests) ----

def host_path(container_path):
    """/videos/... -> host path (VIDEOS_HOST)."""
    if container_path == CONTAINER_VIDEOS or container_path.startswith(CONTAINER_VIDEOS + "/"):
        return VIDEOS_HOST + container_path[len(CONTAINER_VIDEOS):]
    return container_path


_PROBES = {}


def _stat_key(path):
    hp = host_path(path)
    try:
        st = os.stat(hp)
        return (path, st.st_size, st.st_mtime)
    except OSError:
        return None


def probe(path):
    """{dur, w, h, fps, sar} of a container path (ffprobe in the container), cached by size/mtime."""
    key = _stat_key(path)
    if key and key in _PROBES:
        return _PROBES[key]
    r = subprocess.run(["docker", "exec", EDITOR, "ffprobe", "-v", "error", "-select_streams",
                        "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,sample_aspect_ratio:format=duration",
                        "-of", "json", path], capture_output=True, text=True,
                       timeout=PROBE_TIMEOUT)
    if r.returncode != 0:
        raise cl.Invalid(["ffprobe %s: %s" % (path, r.stderr.strip()[-300:])])
    j = json.loads(r.stdout or "{}")
    st = (j.get("streams") or [{}])[0]
    out = {"dur": float((j.get("format") or {}).get("duration") or 0),
           "w": int(st.get("width") or 0), "h": int(st.get("height") or 0),
           "fps": st.get("r_frame_rate") or "25/1", "sar": st.get("sample_aspect_ratio") or "1:1"}
    if key:
        _PROBES[key] = out
    return out


def _grab_frame(movie, t, W, H):
    r = subprocess.run(["docker", "exec", EDITOR, "nice", "-n", "19", "ffmpeg", "-v", "error",
                        "-ss", "%.3f" % t, "-i", movie, "-frames:v", "1", "-vf",
                        "scale=%d:%d" % (W, H), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                       capture_output=True, timeout=PROBE_TIMEOUT)
    return r.stdout if r.returncode == 0 and len(r.stdout) == W * H * 3 else None


def picture_area(projdir, movie, src):
    """Picture inside the black bars (cached per movie in scratch)."""
    cache = ss._scratch(projdir, "draft-area.json")
    c = ss._read_json(cache)
    if isinstance(c, dict) and c.get("movie") == movie and isinstance(c.get("area"), dict):
        return c["area"]
    W = AREA_W
    H = max(1, pan.js_round(AREA_W * src["h"] / (src["w"] * _ratio(src.get("sar")))))
    frames = [f for f in (_grab_frame(movie, src["dur"] * i / (AREA_FRAMES + 1), W, H)
                          for i in range(1, AREA_FRAMES + 1)) if f]
    if len(frames) < 8:  # the mark tool also waits for 8 frames
        area = dict(pan.FULL)
    else:
        area = pan.picture_area(*accumulate(frames, W, H))
    ss._write_json(cache, {"movie": movie, "area": area, "frames": len(frames)})
    return area


def nude_scan_argv(movie, ranges, out):
    return ["docker", "exec", EDITOR, "nice", "-n", "19", "python3", NUDE_SCAN, movie,
            claude_step.container_path(out), ",".join("%.2f-%.2f" % (a, b) for a, b in ranges)]


def auto_blur_argv(movie, hits, m, out, export):
    """auto_blur.py export-only run over one B mark (hits/out/export: host paths)."""
    cp = claude_step.container_path
    return ["docker", "exec", "-e", "EXPORT_MARKS=" + cp(export), "-e", "EXPORT_ONLY=1",
            EDITOR, "nice", "-n", "19", "python3", AUTO_BLUR, movie, cp(hits),
            "%.3f" % m["start"], "%.3f" % (m["end"] - m["start"]), cp(out), "-"]


def draft_argv(plan):
    return ["docker", "exec", EDITOR, "nice", "-n", "19", "python3", DRAFT_SCRIPT,
            claude_step.container_path(plan)]


def _pkill(script, path):
    try:
        subprocess.run(["docker", "exec", EDITOR, "pkill", "-f",
                        script + " .*" + re.escape(claude_step.container_path(path))],
                       capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass


def _movie(req, proj):
    src = (proj.get("source") or {}).get("file")
    if _text(src):
        return src
    return ss.CONTAINER_IN + "/" + req["movie"]


# ---- impls ----

def marks_impl(projdir, req):
    if req.get("kind") != "clean":
        return {"ok": True, "ids": []}  # ruling R6
    root, slug = req["root"], req["slug"]
    answers = ss._step_output(projdir, "review").get("answers") or []
    rows = ss._step_output(projdir, "words").get("mutes") or []
    rmarks, guide = review_marks(answers, ss.scene_actions(req))
    wmarks = word_marks(rows)
    ids = []
    projects.merge_claude_marks(root, slug, rmarks + wmarks, ids)
    found = {}
    for g, mid in zip(guide, ids):
        if g:
            found.setdefault(g, mid)
    n = projects.set_guide_found(root, slug, found) if found else 0
    needs = pan_needs(rmarks)
    ss.add_needs(root, slug, needs)
    return {"ok": True, "ids": ids, "review_ids": ids[:len(rmarks)],
            "word_ids": ids[len(rmarks):], "guide_found": n, "needs": needs,
            "summary": "%d scene marks, %d word mutes" % (len(rmarks), len(wmarks))}


def needs_tracking(m):
    return (isinstance(m, dict) and m.get("mode") == "B" and m.get("by") == "claude"
            and not m.get("touched") and _span(m) is not None
            and not any(isinstance(q, dict) and q.get("w") for q in (m.get("pts") or [])))


def _merged(spans):
    out = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def _covers(want, done):
    """A finished scan of done["ranges"] also answers want["ranges"] if each lies inside one."""
    return (isinstance(done, dict) and done.get("movie") == want["movie"]
            and isinstance(done.get("ranges"), list)
            and all(any(r[0] <= a and b <= r[1] for r in done["ranges"])
                    for a, b in want["ranges"]))


def _cached_run(projdir, name, want, argv, timeout, script, out, check, reuse=None,
                kill_path=None):
    """Run argv unless scratch/<name>.done.json matches want (== or reuse(want, done))
    and check(out's JSON) holds; returns out's JSON. On timeout/SIGTERM the container
    process is killed by its script name and kill_path (default out), which must be in argv."""
    done = ss._scratch(projdir, name + ".done.json")
    data = ss._read_json(out)
    prev = ss._read_json(done)
    if (prev == want or (reuse and reuse(want, prev))) and check(data):
        return data
    for p in (out, done):
        try:
            os.unlink(p)
        except FileNotFoundError:
            pass
    rc, tail = ss._run(name, argv, timeout, ss._log(projdir, name),
                       on_kill=lambda: _pkill(script, kill_path or out))
    data = ss._read_json(out)
    if rc != 0 or not check(data):
        raise cl.Invalid(["%s exit %s, no result: %s" % (name, rc, tail)])
    ss._write_json(done, want)
    return data


def blur_pts(exported):
    """Mark-tool B keyframes from auto_blur's exported marks: one id per tracked event."""
    pts = []
    for k, em in enumerate(exported):
        for p in em.get("pts") or []:
            pts.append({"t": p["t"], "id": k, "x": p["x"], "y": p["y"], "w": p["w"],
                        "h": p["h"], "a": 0})
    return sorted(pts, key=lambda p: (p["t"], p["id"]))


def blur_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    proj = projects.load(root, slug)
    movie = _movie(req, proj)
    targets = [m for m in proj.get("marks") or [] if needs_tracking(m) and m.get("id")]
    if not targets:
        return {"ok": True, "blurs": [], "no_hits": [], "needs": [],
                "summary": "no blur marks to track"}
    ranges = _merged([list(_span(m)) for m in targets])
    hits_file = ss._scratch(projdir, "blur-hits.json")
    hits = _cached_run(projdir, "blur-scan", {"movie": movie, "ranges": ranges},
                       nude_scan_argv(movie, ranges, hits_file), SCAN_TIMEOUT, "nude_scan.py",
                       hits_file, lambda d: isinstance(d, dict) and isinstance(d.get("hits"), list),
                       reuse=_covers)
    patch, blurs, no_hits, needs = {}, [], [], []
    for m in targets:
        a, b = _span(m)
        n = sum(1 for h in hits["hits"] if a <= h.get("t", -1) <= b)
        pts, shape = [], None
        if n:
            stem = "blur-" + m["id"]
            export = ss._scratch(projdir, stem + "-marks.json")
            dummy = ss._scratch(projdir, stem + ".mp4")  # never written (EXPORT_ONLY)
            data = _cached_run(projdir, stem, {"movie": movie, "start": a, "end": b, "hits": n},
                               auto_blur_argv(movie, hits_file, m, dummy, export),
                               TRACK_TIMEOUT, "auto_blur.py", export,
                               lambda d: isinstance(d, dict) and isinstance(d.get("marks"), list),
                               kill_path=dummy)
            pts = blur_pts(data["marks"])
            shape = next((e.get("shape") for e in data["marks"] if e.get("shape")), None)
        if pts:
            patch[m["id"]] = dict({"pts": pts}, **({"shape": shape} if shape and not m.get("shape")
                                                   else {}))
        else:
            no_hits.append(m["id"])
            needs.append("blur at %s: %s; draw the blur in the mark tool"
                         % (mmss(a), "no detector hits" if not n else "nothing could be tracked"))
            if m.get("unsure") is not True:
                patch[m["id"]] = {"unsure": True}
        blurs.append({"id": m["id"], "start": a, "end": b, "hits": n, "keyframes": len(pts)})
    if patch:
        spans = {m["id"]: _span(m) for m in targets}

        def fn(marks):
            for x in marks:
                if x.get("id") in patch and needs_tracking(x) and _span(x) == spans[x["id"]]:
                    x.update(patch[x["id"]])
            return marks
        projects.update_marks(root, slug, fn)
    ss.add_needs(root, slug, needs)
    return {"ok": True, "blurs": blurs, "no_hits": no_hits, "needs": needs,
            "summary": "%d blurs tracked, %d without hits" % (len(blurs) - len(no_hits),
                                                             len(no_hits))}


def build_plan(proj, movie, src, area, result_file, tag):
    marks = [m for m in proj.get("marks") or [] if isinstance(m, dict)]
    fps = _ratio(src["fps"], 25.0)
    W, H = draft_size(src)
    title = proj.get("title") if _text(proj.get("title")) else projects.title_from_file(
        os.path.basename(movie))
    return {"movie": movie, "title": title, "out_dir": DRAFT_DIR, "tag": tag,
            "result": claude_step.container_path(result_file),
            "width": W, "height": H, "fps": src["fps"], "dim": DIM,
            "af": mute_filter(silent_ranges(marks)), "overlays": cut_overlays(marks),
            "blurs": {str(k): v for k, v in sorted(blur_frames(marks, fps).items())},
            "pans": {str(k): v for k, v in sorted(pan_frames(marks, fps, area).items())},
            "area": area, "rev": proj.get("rev", 0)}


def _draft_output(res, movie, rev):
    return {"ok": True, "draft": host_path(res["path"]), "name": res["name"], "n": res["n"],
            "movie": movie, "rev": rev}


def draft_impl(projdir, req):
    proj = projects.load(req["root"], req["slug"])
    movie = _movie(req, proj)
    result_file = ss._scratch(projdir, "draft-result.json")
    prev = ss._read_json(result_file)
    if isinstance(prev, dict) and _text(prev.get("path")) and _text(prev.get("name")):
        out = _draft_output(prev, movie, prev.get("rev", proj.get("rev", 0)))
        if not validate_draft(out, projdir):
            return out  # this run already made its draft: no new N
    src = probe(movie)
    if not (src["dur"] > 0 and src["w"] > 0 and src["h"] > 0):
        raise cl.Invalid(["ffprobe gave no duration/size for %s" % movie])
    marks = proj.get("marks") or []
    area = picture_area(projdir, movie, src) if has_pan(marks) else dict(pan.FULL)
    plan = build_plan(proj, movie, src, area, result_file, req.get("request_id") or "run")
    plan_file = ss._scratch(projdir, "draft-plan.json")
    ss._write_json(plan_file, plan)
    try:
        os.unlink(result_file)
    except FileNotFoundError:
        pass
    rc, tail = ss._run("draft.py", draft_argv(plan_file), DRAFT_TIMEOUT,
                       ss._log(projdir, "draft"), on_kill=lambda: _pkill("draft.py", plan_file))
    res = ss._read_json(result_file)
    if rc != 0 or not (isinstance(res, dict) and _text(res.get("path"))):
        raise cl.Invalid(["draft.py exit %s, no draft: %s" % (rc, tail)])
    res["rev"] = plan["rev"]
    ss._write_json(result_file, res)
    return _draft_output(res, movie, plan["rev"])


# ---- validators ----

def _ok(data):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    return []


def _needs_errors(data):
    if "needs" in data and not (isinstance(data["needs"], list)
                                and all(_text(n) for n in data["needs"])):
        return ["needs must be a list of strings"]
    return []


def validate_marks(data, projdir):
    e = _ok(data)
    if e:
        return e
    ids = data.get("ids")
    if not (isinstance(ids, list) and all(_text(i) for i in ids)):
        return ["ids must be a list of mark ids"]
    if len(set(ids)) != len(ids):
        e.append("ids must be unique")
    e += _needs_errors(data)
    req = ss._read_json(os.path.join(projdir, "request.json"))
    if isinstance(req, dict) and req.get("kind") == "clean":
        try:
            answers = ss._step_output(projdir, "review").get("answers") or []
            rows = ss._step_output(projdir, "words").get("mutes") or []
        except cl.Invalid as x:
            return e + x.errors
        want = sum(1 for a in answers if a.get("action") in MODES) + len(rows)
        if len(ids) != want:
            e.append("%d marks written, %d expected (every answer and every mute)"
                     % (len(ids), want))
    return e


def validate_blur(data, projdir):
    e = _ok(data)
    if e:
        return e
    blurs, no_hits = data.get("blurs"), data.get("no_hits")
    if not isinstance(blurs, list) or not isinstance(no_hits, list):
        return ["blurs and no_hits must be lists"]
    for i, b in enumerate(blurs):
        if not (isinstance(b, dict) and _text(b.get("id")) and _num(b.get("start"))
                and _num(b.get("end")) and isinstance(b.get("hits"), int)
                and isinstance(b.get("keyframes"), int)):
            e.append("blur %d needs {id, start, end, hits, keyframes}" % i)
    if not set(no_hits) <= {b.get("id") for b in blurs if isinstance(b, dict)}:
        e.append("no_hits must name blurs in the list")
    return e + _needs_errors(data)


def validate_draft(data, projdir):
    e = _ok(data)
    if e:
        return e
    path, name, movie = data.get("draft"), data.get("name"), data.get("movie")
    if not (_text(path) and _text(name) and _text(movie) and isinstance(data.get("n"), int)):
        return ["draft needs {draft, name, n, movie}"]
    if os.path.basename(path) != name or not name.endswith(" (low-res).mp4"):
        e.append("draft name must be '<Title> - draft N (low-res).mp4'")
    if not os.path.isfile(path):
        return e + ["draft file %s does not exist" % path]
    cpath = DRAFT_DIR + "/" + name
    try:
        got, want = probe(cpath)["dur"], probe(movie)["dur"]
    except (cl.Invalid, OSError, ValueError, subprocess.SubprocessError) as x:
        return e + ["cannot probe draft: %s" % x]
    if not (want > 0 and abs(got - want) <= DUR_SLACK):
        e.append("draft duration %.2f s is not within %g s of the source's %.2f s"
                 % (got, DUR_SLACK, want))
    return e


IMPLS = {"marks": marks_impl, "blur": blur_impl, "draft": draft_impl}
VALIDATORS = {"marks": validate_marks, "blur": validate_blur, "draft": validate_draft}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
    for sid, fn in VALIDATORS.items():
        cl.register(sid, fn)
