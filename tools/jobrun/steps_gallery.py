"""Gallery job: grab frames around cut edges, have Claude blur and re-check them, publish.

gallery_frames  (heavy) frames from gallery.edge_frames (scope "edges", or "mark" with
        req["mark"]): every frame, cut by gallery.cap only over its safety limit (then one
        Needs line, gallery.TOO_MANY), grabbed from the film (the project's source file:
        edge times are FILM times) at FRAME_W px with a 64 px yellow m:ss.s stamp, into
        scratch/gallery/raw/. A frame's id is its file name. Also picks the gallery id
        <slug>-review-<UTC stamp>.
gallery_blur    Claude (prompts/blur_check.md, run_batched) looks at every frame: boxes over
        any breast, butt, penis or vagina it sees or only MIGHT see, and safe. Boxes are padded
        by PAD of their size on every side and pixelated; the blurred frame gets another look.
        At most BLUR_ROUNDS blur rounds: a frame still unsafe after them (or unsafe with no box
        to blur, or whose blur failed) is hidden (file None), never shown or copied.
gallery_publish copies the shown frames to SHOW_ROOT/<id>/, writes gallery.json (frames with
        their page "scene", and "scenes": N; the page sends one scene at a time) and index.html
        (lanshow.page.build), sets job.gallery {id, url, kind "review", made_at, applied false},
        adds "Gallery ready: <url>" and puts job.state back to req["prev_state"] (ruling R3: a
        review gallery never changes the job state). No frames (no cuts): no gallery, one
        Needs line.

build_gallery(projdir, req, frames, question, render_button) does grab, blur and publish of the
files in one call (no project change) for callers outside the gallery job.
gallery_apply   (the apply job, ruling R3) applies Ed's answer.json to a review gallery with
        gallery.apply_answer in one update_marks, sets job.gallery.applied, keeps a copy of the
        answer as answer-applied-<stamp>.json (answer.json stays: later sends become late files)
        and drops the Ready line. render: Ed's Render click on a review gallery with the button
        (gallery.json render_button and kind), never a forged render: true.
Ed never sees an unblurred breast, butt, penis or vagina; only claude -p reads raw frames.
"""
import datetime
import json
import math
import os
import shutil
import subprocess
import tempfile

from jobrun import checklist as cl
from jobrun import claude_step
from jobrun import gallery
from lanshow import page
import projects

SHOW_ROOT = "/portainer/Files/AppData/Config/hal9000-ops/tmp/show"
URL_BASE = "https://hal9000-admin.tailf9328.ts.net:8798"
EDITOR = "video-editor"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FRAME_W = 1280
STAMP_PX = 64
BLUR_ROUNDS = 2
PAD = 0.15            # each box grows by this share of its size on every side
BIG_PAD = 0.10        # one big blur (still unsure after the last look): this share of the
                      # frame's width/height added on every side of all boxes joined
BLOCKS = 6            # pixelate: at most this many blocks across a box's longer side
MAX_BOXES = 20
NOTE_MAX = 200
BATCH = 10            # frames per Claude call
FFMPEG_TIMEOUT = 120
CLAUDE_TIMEOUT = 1800
FOLDER = "gallery"    # scratch/gallery
KIND = "review"
BUSY = projects.BUSY_STATES
UNREAD = "hidden: frame could not be read"
READY = "Gallery ready: "


# ---- container calls (tests stub these) ----

def _ffmpeg(args):
    try:
        r = subprocess.run(["docker", "exec", EDITOR, "nice", "-n", "19", "ffmpeg", "-v", "error",
                            "-nostdin"] + args, capture_output=True, timeout=FFMPEG_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False
    return r.returncode == 0


def stamp_text(t):
    """The drawtext text for film time t: m:ss.s with ffmpeg's colon escaped."""
    return gallery.ts(t, 1).replace(":", "\\:")


def _grab_one(movie, t, path):
    """One JPEG of the film at t, FRAME_W wide, with the yellow timestamp. True if written."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    vf = ("scale=%d:-2,drawtext=fontfile=%s:text='%s':fontsize=%d:fontcolor=yellow:"
          "box=1:boxcolor=black@0.7:boxborderw=12:x=24:y=24"
          % (FRAME_W, FONT, stamp_text(t), STAMP_PX))
    ok = _ffmpeg(["-ss", "%.3f" % t, "-i", movie, "-frames:v", "1", "-vf", vf, "-q:v", "3",
                  "-y", claude_step.container_path(path)])
    return ok and os.path.isfile(path)


def _frame_size(path):
    """(width, height) of a grabbed frame (ffprobe in the container)."""
    r = subprocess.run(["docker", "exec", EDITOR, "ffprobe", "-v", "error", "-select_streams",
                        "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                        claude_step.container_path(path)],
                       capture_output=True, text=True, timeout=FFMPEG_TIMEOUT)
    if r.returncode != 0:
        raise cl.Invalid(["ffprobe of a gallery frame failed: %s" % r.stderr.strip()[-200:]])
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def _pixelate(src, dst, boxes):
    """dst = src with each pixel box (x, y, w, h) pixelated. True if written."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    n = len(boxes)
    ok = _ffmpeg(["-i", claude_step.container_path(src), "-filter_complex",
                  pixelate_filter(boxes), "-map", "[o%d]" % n, "-q:v", "3", "-y",
                  claude_step.container_path(dst)])
    return ok and os.path.isfile(dst)


def film_length(movie):
    from jobrun import steps_scene
    return steps_scene.film_duration(movie)


# ---- pure parts ----

def check_answer(a):
    """Problems in one blur_check answer {id, boxes: [[x0,y0,x1,y1]], safe, note?}."""
    e = []
    boxes = a.get("boxes")
    if not isinstance(boxes, list):
        e.append("boxes must be a list")
    elif len(boxes) > MAX_BOXES:
        e.append("at most %d boxes" % MAX_BOXES)
    else:
        for i, b in enumerate(boxes):
            if not (isinstance(b, list) and len(b) == 4 and all(gallery._fin(v) is not None for v in b)):
                e.append("box %d must be 4 numbers [x0, y0, x1, y1]" % i)
                continue
            if not all(0 <= v <= 1 for v in b):
                e.append("box %d: numbers must be fractions 0..1" % i)
            elif not (b[0] < b[2] and b[1] < b[3]):
                e.append("box %d: needs x0 < x1 and y0 < y1" % i)
    if not isinstance(a.get("safe"), bool):
        e.append("safe must be true or false")
    if "note" in a and not (isinstance(a["note"], str) and len(a["note"]) <= NOTE_MAX):
        e.append("note must be a string of at most %d characters" % NOTE_MAX)
    return e


claude_step.ANSWER_CHECKS["blur_check"] = check_answer


def pad_box(box, W, H):
    """Fraction box [x0,y0,x1,y1] -> pixel (x, y, w, h): PAD of its size added on every
    side, clamped to the frame, even numbers (yuv420), at least 2 px."""
    x0, y0, x1, y1 = (float(v) for v in box)
    bw, bh = (x1 - x0) * W, (y1 - y0) * H
    px0 = max(0.0, x0 * W - PAD * bw)
    py0 = max(0.0, y0 * H - PAD * bh)
    px1 = min(float(W), x1 * W + PAD * bw)
    py1 = min(float(H), y1 * H + PAD * bh)

    def lo(v):
        return int(math.floor(v)) // 2 * 2

    def hi(v, top):
        n = int(math.ceil(v))
        return min(n + n % 2, top - top % 2)
    ix0, iy0 = lo(px0), lo(py0)
    ix1, iy1 = max(hi(px1, W), ix0 + 2), max(hi(py1, H), iy0 + 2)
    return ix0, iy0, ix1 - ix0, iy1 - iy0


def pixelate_filter(boxes):
    """filter_complex pixelating each (x, y, w, h) box: at most BLOCKS blocks across its
    longer side, then a blur; the last output is [o<n>]."""
    parts = []
    prev = "[0:v]"
    for i, (x, y, w, h) in enumerate(boxes, 1):
        block = max(1, int(math.ceil(max(w, h) / float(BLOCKS))))
        sw, sh = max(1, int(math.ceil(w / float(block)))), max(1, int(math.ceil(h / float(block))))
        parts.append("%ssplit[a%d][b%d];[b%d]crop=%d:%d:%d:%d,scale=%d:%d:flags=area,"
                     "scale=%d:%d:flags=neighbor,gblur=sigma=4[p%d];[a%d][p%d]overlay=%d:%d[o%d]"
                     % (prev, i, i, i, w, h, x, y, sw, sh, w, h, i, i, i, x, y, i))
        prev = "[o%d]" % i
    return ";".join(parts)


def _gid(slug, projdir, kind=KIND):
    """<slug>-<kind>-<UTC stamp>, a second later while that id is already taken (in the show
    folder or by an earlier build in this run folder)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    while True:
        gid = "%s-%s-%s" % (slug, kind, now.strftime("%Y%m%dT%H%M%SZ"))
        if not (os.path.exists(os.path.join(SHOW_ROOT, gid))
                or os.path.exists(_folder(projdir, gid))):
            return gid
        now += datetime.timedelta(seconds=1)


def url_of(gid):
    return "%s/%s/index.html" % (URL_BASE, gid)


def _folder(projdir, *parts):
    return os.path.join(projdir, "scratch", FOLDER, *parts)


# ---- the three phases ----

def grab(projdir, gid, movie, frames):
    """frames (gallery dicts) -> (frames with id and raw file or None, [W, H]). Files go in
    scratch/gallery/<gid>/raw/ (each build its own folder: no answer or file is reused)."""
    out, used = [], set()
    for f in frames:
        fid = "f%08.2f.jpg" % f["t"]
        n = 2
        while fid in used:
            fid = "f%08.2f-%d.jpg" % (f["t"], n)
            n += 1
        used.add(fid)
        path = _folder(projdir, gid, "raw", fid)
        ok = _grab_one(movie, f["t"], path)
        out.append(dict(f, id=fid, file=path) if ok else dict(f, id=fid, file=None, hidden=UNREAD))
    os.makedirs(_folder(projdir, gid), exist_ok=True)   # claims the id even with no frames
    got = [f["file"] for f in out if f["file"]]
    if out and not got:
        raise cl.Invalid(["no gallery frame could be grabbed from %s" % movie])
    size = list(_frame_size(got[0])) if got else None
    return out, size


def blur(projdir, gid, frames, size, step_id="gallery_blur"):
    """Claude's looks and the pixelate rounds. Returns frames with file = the frame to show
    (raw or blurred) or None (hidden), boxes (pixel boxes applied) and notes."""
    W, H = size or (FRAME_W, FRAME_W * 9 // 16)
    state = {f["id"]: dict(f, boxes=[], notes=[], raw=f["file"] or None) for f in frames}
    for f in state.values():
        if not f["file"]:
            f["file"] = None
    todo = [fid for fid in state if state[fid]["file"]]
    big = []
    for look in range(BLUR_ROUNDS + 1):
        if not todo:
            break
        items = [{"id": fid, "t": state[fid]["t"], "file": state[fid]["file"]} for fid in todo]
        answers = claude_step.run_batched("%s_%d" % (step_id, look), items, "blur_check",
                                          {"look": "first" if look == 0 else "recheck"},
                                          projdir, size=BATCH, timeout=CLAUDE_TIMEOUT)["answers"]
        nxt = []
        for a in answers:
            f = state[a["id"]]
            if a.get("note"):
                f["notes"].append(a["note"])
            boxes = a["boxes"]
            if a["safe"] is True and not boxes:
                continue                      # shown as it is
            if look == BLUR_ROUNDS and (boxes or f["boxes"]):
                f["file"] = None              # still unsure: one big blur, below
                big.append((a["id"], [pad_box(b, W, H) for b in boxes]))
                continue
            if not boxes or look == BLUR_ROUNDS:
                f["file"] = None              # unsafe and nothing more to try: hidden
                continue
            px = [pad_box(b, W, H) for b in boxes]
            dst = _folder(projdir, gid, "blur%d" % (look + 1), a["id"])
            if _pixelate(f["file"], dst, px):
                f["file"] = dst
                f["boxes"].append([list(b) for b in px])
                nxt.append(a["id"])           # every blurred frame is looked at again
            else:
                f["file"] = None
        todo = nxt
    _one_big_blur(projdir, gid, state, big, W, H, step_id)
    _whole_frame_blur(projdir, gid, state, W, H)
    return [state[f["id"]] for f in frames]


def _whole_frame_blur(projdir, gid, state, W, H):
    """Ed: never a grey "could not blur safely" box. A frame still unsafe after every look
    is shown with the whole picture pixelated (a few blocks: shapes and colours only); Hold
    to remove blur shows the real one. Only an unreadable grab stays hidden."""
    box = (0, 0, int(W) // 2 * 2, int(H) // 2 * 2)
    for f in state.values():
        if f["file"] or not f.get("raw"):
            continue
        dst = _folder(projdir, gid, "blurall", f["id"])
        if _pixelate(f["raw"], dst, [box]):
            f["file"] = dst
            f["boxes"].append([list(box)])


def big_box(boxes, W, H):
    """Pixel boxes (x, y, w, h) -> one box around all of them, BIG_PAD of the frame added
    on every side, clamped, even numbers."""
    x0 = min(b[0] for b in boxes) - BIG_PAD * W
    y0 = min(b[1] for b in boxes) - BIG_PAD * H
    x1 = max(b[0] + b[2] for b in boxes) + BIG_PAD * W
    y1 = max(b[1] + b[3] for b in boxes) + BIG_PAD * H
    x0, y0 = int(max(0.0, x0)) // 2 * 2, int(max(0.0, y0)) // 2 * 2
    x1 = min(W, int(math.ceil(x1) + 1) // 2 * 2)
    y1 = min(H, int(math.ceil(y1) + 1) // 2 * 2)
    return (x0, y0, max(2, x1 - x0), max(2, y1 - y0))


def _one_big_blur(projdir, gid, state, big, W, H, step_id):
    """Ed: still unsure after the last look -> every box joined into one big blurred area
    (made from the raw frame) and looked at once more; hidden only if that isn't safe."""
    todo = []
    for fid, last in big:
        f = state[fid]
        allb = [tuple(b) for rnd in f["boxes"] for b in rnd] + list(last)
        if not allb or not f.get("raw"):
            continue
        box = big_box(allb, W, H)
        dst = _folder(projdir, gid, "blurbig", fid)
        if _pixelate(f["raw"], dst, [box]):
            f["big"] = (dst, box)
            todo.append(fid)
    if not todo:
        return
    items = [{"id": fid, "t": state[fid]["t"], "file": state[fid]["big"][0]} for fid in todo]
    answers = claude_step.run_batched("%s_big" % step_id, items, "blur_check",
                                      {"look": "recheck"}, projdir, size=BATCH,
                                      timeout=CLAUDE_TIMEOUT)["answers"]
    for a in answers:
        f = state[a["id"]]
        if a.get("note"):
            f["notes"].append(a["note"])
        if a["safe"] is True and not a["boxes"]:
            f["file"], box = f["big"]
            f["boxes"].append([list(box)])
        f.pop("big", None)


def _write_atomic(path, text):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o664)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def publish_files(gid, slug, rev, frames, question, render_button, kind=KIND):
    """Copy shown frames, write gallery.json then index.html into SHOW_ROOT/<gid>/."""
    d = os.path.join(SHOW_ROOT, gid)
    os.makedirs(d, exist_ok=True)
    os.chmod(d, 0o2775)
    made_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    shown = []
    # page scenes numbered 1..N in film order (a frame without one is in scene 1)
    nums = sorted({f.get("scene") if isinstance(f.get("scene"), int) else 1 for f in frames})
    renum = {n: i + 1 for i, n in enumerate(nums)}
    for f in frames:
        name = None
        if f.get("file"):
            name = f["id"]
            shutil.copyfile(f["file"], os.path.join(d, name))
            os.chmod(os.path.join(d, name), 0o664)
        raw = None    # Ed's "Hold to remove blur": the unblurred frame, for blurred or hidden ones
        if f.get("raw") and (f.get("boxes") or not f.get("file")) and os.path.isfile(f["raw"]):
            raw = "raw-" + f["id"]
            shutil.copyfile(f["raw"], os.path.join(d, raw))
            os.chmod(os.path.join(d, raw), 0o664)
        row = {"t": f["t"], "label": gallery.ts(f["t"], 1), "group": f.get("group", ""),
               "mark_id": f.get("mark_id"), "side": f.get("side"), "edge": f.get("edge"),
               "file": name, "raw": raw, "hidden": None if name else f.get("hidden")}
        row["scene"] = renum[f.get("scene") if isinstance(f.get("scene"), int) else 1]
        if f.get("thinned") is True:       # gallery.cap thinned its group: wider cells
            row["thinned"] = True
        shown.append(row)
    _write_atomic(os.path.join(d, "gallery.json"), json.dumps(
        {"id": gid, "kind": kind, "slug": slug, "rev": rev, "frames": shown,
         "scenes": max(len(nums), 1),
         "render_button": render_button is True, "made_at": made_at},
        ensure_ascii=False, indent=1))
    _write_atomic(os.path.join(d, "index.html"), page.build(shown, question, render_button,
                                                                  clean=kind == KIND,
                                                                  title=heading(kind)[0],
                                                                  help=heading(kind)[1]))
    n = sum(1 for f in shown if f["file"])
    return {"id": gid, "url": url_of(gid), "dir": d, "shown": n, "hidden": len(shown) - n,
            "made_at": made_at}


def capped(req, frames):
    """gallery.cap; when the safety limit thinned frames, one Needs line says so."""
    out = gallery.cap(frames)
    if any(f.get("thinned") for f in out):
        projects.add_needs(req["root"], req["slug"], [gallery.TOO_MANY])
    return out


def build_gallery(projdir, req, frames, question, render_button, kind=KIND):
    """Grab, blur and publish one gallery's files (no project change)."""
    proj = projects.load(req["root"], req["slug"])
    movie = _movie(req, proj)
    gid = _gid(req["slug"], projdir, kind)
    got, size = grab(projdir, gid, movie, capped(req, frames))
    final = blur(projdir, gid, got, size, step_id="gallery_%s_blur" % kind)
    res = publish_files(gid, req["slug"], proj.get("rev", 0), final,
                        question, render_button, kind=kind)
    return {k: res[k] for k in ("id", "url", "dir", "shown", "hidden")}


# ---- the gallery job's steps ----

CONTAINER_IN = "/videos/in"


def _movie(req, proj):
    """The film as steps_lucky._movie finds it: source.file, else /videos/in/<req movie>."""
    src = (proj.get("source") or {}).get("file") if isinstance(proj.get("source"), dict) else None
    if isinstance(src, str) and src.strip():
        return src
    name = req.get("movie")
    if isinstance(name, str) and name.strip():
        return CONTAINER_IN + "/" + name
    raise cl.Stop(["the project has no source film"])


def _recorded(projdir, step_id):
    step = next(s for s in cl.GALLERY_STEPS if s.id == step_id)
    try:
        with open(cl.out_path(projdir, step), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict):
        raise cl.Invalid(["no recorded output from step %s" % step_id])
    return data


_HEADINGS = {
    KIND: ("EDGE CHECK",
           "These frames are just before and after a cut. Look for where the bad part starts and stops. "
           "Clean = the frame can stay in the film. Not clean = the cut should cover it."),
    "ask": ("NUDITY CHECK",
            "Claude could not tell if these spots show nudity. Keep = no nudity, it stays. "
            "Skip = nudity, it gets cut."),
}


def heading(kind):
    """(title, what Ed is looking for) shown on top of a gallery of this kind (Ed 12-17)."""
    return _HEADINGS.get(kind, ("", ""))


def _question(req, frames):
    if req.get("scope") == "mark" and frames:
        g = frames[0].get("group", "").rsplit(",", 1)[0]
        head = "Check the edges of this cut (%s)." % g
    else:
        head = "Check the cut edges."
    tail = " Is each frame clean? Clean = stays in the film, Not clean = cut."
    if req.get("render_button") is True:
        tail += " On the last scene, tap Send & Render when it looks right."
    return head + tail


def gallery_frames_impl(projdir, req):
    proj = projects.load(req["root"], req["slug"])
    movie = _movie(req, proj)
    length = film_length(movie)
    if not length:
        raise cl.Invalid(["could not read the film's length: %s" % movie])
    only = req.get("mark") if req.get("scope") == "mark" else None
    if req.get("scope") == "mark" and not only:
        raise cl.Stop(["a mark gallery needs a mark id"])
    # Ed 2026-12-17: a frame he already answered is never asked again
    frames = capped(req, [f for f in gallery.edge_frames(proj.get("marks") or [], length,
                                                          only_id=only)
                          if not projects.answered(proj, f["t"])])
    gid = _gid(req["slug"], projdir)
    got, size = grab(projdir, gid, movie, frames)
    return {"ok": True, "id": gid, "movie": movie, "length": length,
            "rev": proj.get("rev", 0), "size": size, "frames": got,
            "question": _question(req, got),
            "summary": "%d frames, %d grabbed" % (len(got), sum(1 for f in got if f["file"]))}


def gallery_blur_impl(projdir, req):
    fr = _recorded(projdir, "gallery_frames")
    final = blur(projdir, fr["id"], fr["frames"], fr.get("size"))
    hidden = sum(1 for f in final if not f["file"])
    return {"ok": True, "frames": final, "shown": len(final) - hidden, "hidden": hidden,
            "summary": "%d frames, %d blurred, %d hidden"
            % (len(final), sum(1 for f in final if f["boxes"]), hidden)}


def prev_state(req):
    s = req.get("prev_state")
    return s if isinstance(s, str) and s and s not in BUSY else "ready"


def gallery_publish_impl(projdir, req):
    root, slug = req["root"], req["slug"]
    fr = _recorded(projdir, "gallery_frames")
    bl = _recorded(projdir, "gallery_blur")
    prev = prev_state(req)
    if not bl["frames"]:
        projects.add_needs(root, slug, ["Gallery not made: no cut edges to show"])
        projects.job_update(root, slug, state=prev)
        return {"ok": True, "id": None, "url": None, "dir": None, "shown": 0, "hidden": 0,
                "summary": "no frames: no gallery"}
    res = publish_files(fr["id"], slug, fr.get("rev", 0), bl["frames"], fr["question"],
                        req.get("render_button") is True)
    old = [n for n in (projects.load(root, slug).get("job") or {}).get("needs") or []
           if isinstance(n, str) and n.startswith(READY)]
    if old:
        projects.remove_needs(root, slug, old)
    projects.add_needs(root, slug, [READY + res["url"]])
    projects.job_update(root, slug, state=prev, gallery={
        "id": res["id"], "url": res["url"], "kind": KIND, "made_at": res["made_at"],
        "applied": False})
    return {"ok": True, "id": res["id"], "url": res["url"], "dir": res["dir"],
            "shown": res["shown"], "hidden": res["hidden"],
            "summary": "%d shown, %d hidden: %s" % (res["shown"], res["hidden"], res["url"])}


# ---- Ed's answer to a review gallery (the apply job's first step) ----

LATE = "A later gallery answer was saved but not used"
SUPERSEDED = ("An answer was sent on an older gallery and was not used: "
              "open the newest gallery link and send again")
SUPERSEDED_RENDER = " (your Render tap was not used)"


def superseded(proj, gid):
    """True when a newer review gallery replaced gid before it was applied: never apply it."""
    sup = (proj.get("job") or {}).get("superseded_galleries")
    return isinstance(sup, list) and gid in sup


def _read_dict(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _finish_apply(root, slug, gid, out):
    """job.gallery applied (the guard against applying again), a copy of answer.json kept as
    answer-applied-<stamp>.json, Ready line gone. answer.json itself stays, so lanshow's
    first-wins rule turns a later send into a late file (one Needs line). Safe to run again."""
    g = (projects.load(root, slug).get("job") or {}).get("gallery")
    if isinstance(g, dict) and g.get("id") == gid and g.get("applied") is not True:
        projects.job_update(root, slug, gallery=dict(g, applied=True))
    d = os.path.join(SHOW_ROOT, gid)
    ans = os.path.join(d, "answer.json")
    try:
        copied = any(n.startswith("answer-applied-") for n in os.listdir(d))
    except OSError:
        copied = True
    if not copied and os.path.exists(ans):
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        shutil.copyfile(ans, os.path.join(d, "answer-applied-%s.json" % stamp))
    projects.remove_needs(root, slug, [READY + url_of(gid)])
    return out


RESTART_LINE = "Gallery answer was applied before a restart"


def past_last_frame(frames, answer):
    """Film times of the outermost frame shown on an edge (earliest before a start, latest
    after an end) that Ed answered Not clean: the bad part may go on past it."""
    chosen = {round(float(r["t"]), 3): r.get("choice") for r in (answer or {}).get("frames") or []
              if isinstance(r, dict) and isinstance(r.get("t"), (int, float))}
    outer = {}
    for f in frames:
        side, t = f.get("side"), f.get("t")
        if side not in ("start", "end") or not isinstance(t, (int, float)):
            continue
        k = (f.get("mark_id"), side)
        if k not in outer or (t < outer[k] if side == "start" else t > outer[k]):
            outer[k] = t
    return sorted(t for t in outer.values() if chosen.get(round(float(t), 3)) == "skip")


def gallery_apply_impl(projdir, req):
    """apply_answer on the live marks in one update_marks; Ed-changed C marks get touched.
    Output {ok, gallery, lines, needs, render}; kept in scratch/gallery/apply.json first, so a
    resume never applies the answer twice."""
    root, slug = req["root"], req["slug"]
    gid = req.get("gallery")
    if not (isinstance(gid, str) and gid and "/" not in gid and gid not in (".", "..")):
        raise cl.Stop(["an apply request needs a gallery id"])
    recp = _folder(projdir, "apply.json")
    rec = _read_dict(recp)
    if rec and isinstance(rec.get("out"), dict):
        return _finish_apply(root, slug, gid, rec["out"])
    gdir = os.path.join(SHOW_ROOT, gid)
    shown = _read_dict(os.path.join(gdir, "gallery.json"))
    answer = _read_dict(os.path.join(gdir, "answer.json"))
    if shown is None or answer is None:
        raise cl.Stop(["gallery %s or its answer is gone" % gid])
    # only Ed's Render click on a review gallery that has the button renders (no forged render)
    render = (answer.get("render") is True and shown.get("render_button") is True
              and shown.get("kind") == KIND)
    proj = projects.load(root, slug)
    os.makedirs(os.path.dirname(recp), exist_ok=True)
    if superseded(proj, gid) and not projects.applied(proj, gid):
        # a newer gallery replaced this one: nothing applied or rendered (the runner's
        # superseded check gives Ed one Needs line)
        out = {"ok": True, "gallery": gid, "lines": [], "needs": [], "render": False,
               "summary": "gallery %s was replaced by a newer one: answer not used" % gid}
        _write_atomic(recp, json.dumps({"out": out}, ensure_ascii=False))
        return out
    if projects.applied(proj, gid):   # killed after the marks write: never apply again
        out = {"ok": True, "gallery": gid, "lines": [RESTART_LINE], "needs": [],
               "render": render, "summary": RESTART_LINE}
        _write_atomic(recp, json.dumps({"out": out}, ensure_ascii=False))
        return _finish_apply(root, slug, gid, out)
    movie = _movie(req, proj)
    length = film_length(movie)
    if not length:
        raise cl.Invalid(["could not read the film's length: %s" % movie])
    frames = [f for f in shown.get("frames") or [] if isinstance(f, dict)]
    got = {"lines": []}

    def fn(marks):
        after, lines = gallery.apply_answer(marks, frames, answer, length)
        got["lines"] = lines
        return gallery.touch_changed(marks, after)
    projects.update_marks(root, slug, fn, token=gid)   # the token is written with the marks
    projects.add_verdicts(root, slug, answer.get("frames"))   # final: never asked again
    lines = got["lines"]
    needs = [l for l in lines if l.startswith("Marks changed")]
    past = past_last_frame(frames, answer) if shown.get("kind") == KIND else []
    follow = None
    if past:
        # Ed 12-17: Not clean on the last frame he saw: the edge is not found yet, so one more
        # edge gallery (only frames he has not answered); a render waits for that one's Send
        follow = {"render_button": render or shown.get("render_button") is True}
        render = False
        lines = lines + ["Gallery: the cut goes on past the last frame you saw at %s; "
                         "one more edge gallery queued" % ", ".join(gallery.ts(t) for t in past)]
    out = {"ok": True, "gallery": gid, "lines": lines, "needs": needs,
           "render": render, "follow_up": follow,
           "summary": "%d change%s from the gallery" % (len(lines), "" if len(lines) == 1 else "s")}
    _write_atomic(recp, json.dumps({"out": out}, ensure_ascii=False))
    if needs:
        projects.add_needs(root, slug, needs)
    if lines:
        projects.job_update(root, slug, log=lines)
    return _finish_apply(root, slug, gid, out)


def validate_apply(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    e = []
    for k in ("lines", "needs"):
        v = data.get(k)
        if not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            e.append("%s must be a list of strings" % k)
    if not isinstance(data.get("render"), bool):
        e.append("render must be true or false")
    return e


# ---- validators ----

def _frames_ok(frames):
    return isinstance(frames, list) and all(
        isinstance(f, dict) and isinstance(f.get("id"), str) and gallery._fin(f.get("t")) is not None
        and (f.get("file") is None or isinstance(f.get("file"), str)) for f in frames)


def validate_frames(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    e = []
    if not (isinstance(data.get("id"), str) and data["id"]):
        e.append("id must be the gallery id")
    if not _frames_ok(data.get("frames")):
        e.append("frames must be a list of {id, t, file}")
    if not isinstance(data.get("question"), str):
        e.append("question must be text")
    return e


def validate_blur(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    return [] if _frames_ok(data.get("frames")) else ["frames must be a list of {id, t, file}"]


def validate_publish(data, projdir):
    if not isinstance(data, dict) or data.get("ok") is not True:
        return ["output must have ok: true"]
    if data.get("id") is None:
        return []
    if not (isinstance(data.get("id"), str) and isinstance(data.get("url"), str)):
        return ["id and url must be text"]
    return []


IMPLS = {"gallery_frames": gallery_frames_impl, "gallery_blur": gallery_blur_impl,
         "gallery_publish": gallery_publish_impl, "gallery_apply": gallery_apply_impl}
VALIDATORS = {"gallery_frames": validate_frames, "gallery_blur": validate_blur,
              "gallery_publish": validate_publish, "gallery_apply": validate_apply}


def register(register_impl):
    for sid, fn in IMPLS.items():
        register_impl(sid, fn)
        cl.register(sid, VALIDATORS[sid])
