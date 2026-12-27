"""The YouTube editor page routes. GET /api/edit/state?slug=, /api/edit/video?slug= (Range streamed by the server);
GET /api/edit/media?slug=&item= (an item's library file); GET /api/edit/cover?slug= (the cover image: the picture, or the frame as a jpg); POST /api/edit/ops {slug, rev, ops}, /api/edit/preview {slug}, /api/edit/render {slug}, /api/edit/process {slug} (the notes pass).  make(proj) -> (GET, POST).
Writes go through edit.save (rev must match, else 409 with the stored rev) and are refused while a job is queued/running."""
import datetime
import hashlib
import mimetypes
import os
import subprocess
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import editmodel  # noqa: E402
import editorconf  # noqa: E402
import mediafs  # noqa: E402
from youtube import edit, mediarules, plan, steps, ytjobs  # noqa: E402

DEFAULT_YT_IN = editorconf.VIDEOS + "/in/youtube"
DEFAULT_WORK = editorconf.WORK
DEFAULT_LIBRARY = editorconf.VIDEOS + "/library"
DEFAULT_VIDEOS = editorconf.VIDEOS
CONTAINER_YT_IN = "/videos/in/youtube/"
BUSY_MSG = "a job is running for this video; wait for it to finish"
FILE_KINDS = {"picture": ("picture",), "broll": ("video",), "sound": ("audio",), "music": ("audio",),
              "intro": ("video",), "outro": ("video",)}
FILE_WORDS = {"picture": "a picture", "broll": "a video clip", "sound": "a sound file", "music": "a music file",
              "intro": "a video", "outro": "a video"}
# Some Python versions guess no type (or text) for these; the page's audio and video elements need the right one.
MEDIA_TYPES = {".mp3": "audio/mpeg", ".wav": "audio/wav", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac",
               ".m4a": "audio/mp4", ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
               ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".mts": "video/mp2t"}


def _safe_rel(p):
    return bool(p) and not p.startswith("/") and ".." not in p.split("/")


JOINED_MISSING = object()      # joined is set but the file is gone: never fall back to the source (transcript mismatch)


def video_path(ed):
    """Host path of the recording: the joined file when set (JOINED_MISSING if gone), else the drop file; None when unsafe."""
    work = os.environ.get("YTAPP_WORK", DEFAULT_WORK)
    j = ed.get("joined")
    if j:
        if not (isinstance(j, str) and j.startswith("/work/") and ".." not in j.split("/")):
            return None
        host = work.rstrip("/") + j[len("/work"):]
        return host if os.path.isfile(host) else JOINED_MISSING
    src = ed.get("source")
    if not isinstance(src, str):
        return None
    if src.startswith(CONTAINER_YT_IN):
        src = src[len(CONTAINER_YT_IN):]
    return os.path.join(os.environ.get("YTAPP_YT_IN", DEFAULT_YT_IN), src) if _safe_rel(src) else None


def _drop_pick_lines(proj, slug, ed, before, todo):
    """An answer (ok, or set_params) that cleared an item's question also closes its open gallery: its "Pick: ..." line
    leaves the job's needs, like ytcli set does. Runs after the save; a failure here never fails the edit."""
    ids = {o.get("id") for o in todo if isinstance(o, dict) and o.get("op") in ("ok", "set_params")}
    gids = []
    for it in ed.get("items") or []:
        old = before.get(it.get("id"))
        pick = (old or {}).get("pick")
        if it.get("id") in ids and old and old.get("status") == "ask" and it.get("status") != "ask" \
                and isinstance(pick, dict) and isinstance(pick.get("gallery"), str) and pick["gallery"]:
            gids.append(pick["gallery"])
    ytjobs.drop_pick_lines(proj, slug, gids)


def item_host(f):
    """Host path of an item's file, or None: a container path from plan.item_path, mapped to YTAPP_LIBRARY (under
    /videos/library/) or YTAPP_VIDEOS (the rest), that exists and whose realpath stays inside that root and out of
    the editor's work folder (a symlink leading out is refused)."""
    c = plan.item_path(f)
    if c is None:
        return None
    lib = os.environ.get("YTAPP_LIBRARY", DEFAULT_LIBRARY).rstrip("/")
    if c.startswith(plan.LIBRARY + "/"):
        root, host = lib, lib + c[len(plan.LIBRARY):]
        editor = lib + "/editor"
    else:
        root = os.environ.get("YTAPP_VIDEOS", DEFAULT_VIDEOS).rstrip("/")
        host = root + c[len("/videos"):]
        editor = root + "/library/editor"
    if not os.path.isfile(host):
        return None
    real, rroot = os.path.realpath(host), os.path.realpath(root)
    reditor = os.path.realpath(editor)
    if not real.startswith(rroot + os.sep) or real == reditor or real.startswith(reditor + os.sep):
        return None
    # the browser's name rules (plan.item_path already applied them to the name): again on the real path, and the
    # licence record of a free/ file, which only the disk can tell
    for parts in (c[len("/videos/"):].split("/"), os.path.relpath(real, rroot).split(os.sep)):
        if not mediarules.usable_path(parts) or mediarules.unlicensed_free(real, parts):
            return None
    return host


def media_type(host):
    ext = os.path.splitext(host)[1].lower()
    return MEDIA_TYPES.get(ext) or mimetypes.guess_type(host)[0] or "application/octet-stream"


def file_ok(kind, f):
    """The check Ed's file ops pass through: the container path of a file that is there and of the right type."""
    c = plan.item_path(f)
    if c is None or item_host(f) is None:
        raise ValueError("that file is not there or not in the videos folder: %s" % (os.path.basename(f) if isinstance(f, str) else f))
    if mediarules.kind_of(c) not in FILE_KINDS.get(kind, ()):
        raise ValueError("%s needs %s: %s" % (kind, FILE_WORDS.get(kind, "another kind of file"), os.path.basename(c)))
    return c


def file_info(f):
    """For the page state: {"missing": bool, "license": {...}|None} of an item's file. One stat and a realpath."""
    host = item_host(f)
    if host is None:
        return {"missing": True, "license": None, "ver": None}
    real = os.path.realpath(host)
    try:
        st = os.stat(real)
        ver = "%d-%d" % (st.st_mtime_ns, st.st_size)       # in the media address: a changed file is fetched again
    except OSError:
        ver = None
    return {"missing": False, "license": mediafs._license(real), "ver": ver}


def frame_jpg(ed, t, run=None):
    """Host path of a jpg of the recording at t (made once, kept with the picker's thumbnails), or None."""
    host = video_path(ed)
    if not isinstance(host, str) or not os.path.isfile(host):
        return None
    src = ed.get("source") or ""
    cpath = ed.get("joined") or (src if src.startswith("/") else CONTAINER_YT_IN + src)
    st = os.stat(host)
    cache = os.path.join(os.environ.get("YTAPP_WORK", DEFAULT_WORK), "cache", "thumbs")
    out = os.path.join(cache, hashlib.sha1(("cover\0%s\0%s\0%s\0%.3f" % (host, st.st_mtime_ns, st.st_size, t)).encode()).hexdigest() + ".jpg")
    if os.path.isfile(out):
        return out
    t = max(0.0, min(t, steps.duration(ed) - 0.2))
    r = (run or mediafs.docker_run)(["timeout", "-k", "2", "25", "ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe",
                                     "-ss", "%.3f" % t, "-i", cpath, "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=640:-2",
                                     "-q:v", "4", "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1"], 30)
    if r.returncode != 0 or not r.stdout:
        return None
    tmp = "%s.%d.%d.tmp" % (out, os.getpid(), threading.get_ident())
    with open(tmp, "wb") as f:
        f.write(r.stdout)
    os.replace(tmp, out)
    return out


def make(proj):
    def known(slug):
        """The project's dict, or None for an unknown / non-YouTube slug."""
        try:
            return ytjobs._yt(proj, slug)
        except (ValueError, OSError):
            return None

    def slug_of(q):
        v = q.get("slug")
        return v[0] if isinstance(v, list) and v else None

    def state(q):
        slug = slug_of(q)
        P = known(slug)
        if P is None:
            return 404, {"error": "no such video"}
        try:
            ed = edit.load(proj, slug)
        except (ValueError, OSError):
            return 404, {"error": "no such video"}
        try:
            names = ytjobs.projects._active_requests(proj, slug)
        except OSError:
            names = []
        out = editmodel.state(ed, P.get("job"), names, file_info)
        rev = q.get("rev")
        if isinstance(rev, list) and rev and str(rev[0]) == str(ed.get("rev")):     # the poll: nothing in the edit changed
            gone = [i["id"] for i in out["items"] if i.get("missing")]       # a file can vanish without any edit: the poll says so
            out = {k: out[k] for k in ("rev", "job", "pending_notes", "notes_run")}
            out["unchanged"] = True
            out["missing_ids"] = gone
        try:                          # same check the ops route refuses on (request files), not just the job state
            ytjobs._busy(proj, slug)
            out["busy"] = False
        except ytjobs.JobRefused:
            out["busy"] = True
        if out.get("unchanged"):
            return 200, out
        out["video"] = "/api/edit/video?slug=%s" % slug
        return 200, out

    def video(q):
        slug = slug_of(q)
        if known(slug) is None:
            return 404, {"error": "no such video"}
        try:
            path = video_path(edit.load(proj, slug))
        except (ValueError, OSError):
            path = None
        if path is JOINED_MISSING:
            return 404, {"error": "joined video missing"}
        if not path or not os.path.isfile(path):
            return 404, {"error": "video file not found"}
        return 200, ("file", path, "video/mp4")

    def ops(body):
        slug, rev, todo = body.get("slug"), body.get("rev"), body.get("ops")
        if known(slug) is None:
            return 404, {"error": "no such video"}
        if not isinstance(rev, int) or isinstance(rev, bool) or not isinstance(todo, list):
            return 400, {"error": "need rev (number) and ops (list)"}
        # busy check under the project lock, released again: edit.save takes the same .lock file itself
        with ytjobs.projects._lock(proj, slug):
            try:
                ytjobs._busy(proj, slug)
            except ytjobs.JobRefused:
                return 409, {"error": BUSY_MSG}
        try:
            ed = edit.load(proj, slug)
            if ed.get("rev") != rev:
                return 409, {"error": "changed meanwhile", "rev": ed.get("rev")}
            now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
            before = {i.get("id"): i for i in ed.get("items") or []}
            results = editmodel.apply_ops(ed, todo, now, file_ok)
            new = edit.save(proj, slug, ed, rev)
        except edit.StaleRev as e:
            return 409, {"error": "changed meanwhile", "rev": e.rev}
        except ValueError as e:
            return 400, {"error": str(e)}
        except OSError:
            return 500, {"error": "could not save"}
        _drop_pick_lines(proj, slug, ed, before, todo)
        return 200, {"rev": new, "results": results}

    def missing_files(slug):
        """Plain list of the items whose file is gone ("Picture: a.png (item 3)"), '' when none."""
        try:
            ed = edit.load(proj, slug)
        except (ValueError, OSError):
            return ""
        out = []
        for n, it in enumerate(ed.get("items") or [], 1):
            f = (it.get("params") or {}).get("file")
            if it.get("status") == "ask":              # an open question is no reason to stop a preview
                continue
            if isinstance(f, str) and f and file_info(f)["missing"]:
                out.append("%s %s (item %d)" % (editmodel.kind_word(it.get("kind")), os.path.basename(f), n))
        c = ed.get("cover")
        if isinstance(c, dict) and c.get("file") and file_info(c["file"])["missing"]:
            out.append("%s (the cover image)" % os.path.basename(c["file"]))
        return ", ".join(out)

    def queue(fn, check_files=True):
        def run(body):
            slug = body.get("slug")
            if known(slug) is None:
                return 404, {"error": "no such video"}
            if check_files:        # the notes pass does not render: a missing file does not stop it
                gone = missing_files(slug)
                if gone:
                    return 409, {"error": "A file is missing: %s. Tap the item and Change file%s." % (gone, ", or choose another cover image" if gone.endswith("(the cover image)") else "")}
            try:
                return 200, {"ok": True, "request": fn(proj, slug)}
            except ytjobs.JobRefused as e:
                return e.code, {"error": str(e)}
            except ValueError as e:
                return 400, {"error": str(e)}
            except OSError:
                return 500, {"error": "could not queue"}
        return run

    def media(q):
        slug = slug_of(q)
        v = q.get("item")
        iid = v[0] if isinstance(v, list) and v else None
        if known(slug) is None or not isinstance(iid, str):
            return 404, {"error": "no such file"}
        try:
            ed = edit.load(proj, slug)
        except (ValueError, OSError):
            return 404, {"error": "no such file"}
        it = next((i for i in ed.get("items") or [] if i.get("id") == iid), None)
        f = ((it or {}).get("params") or {}).get("file")
        host = item_host(f)
        if host is None:
            return 404, {"error": "no such file"}
        return 200, ("file", host, media_type(host), {"Cache-Control": "private, max-age=86400"})      # the address carries the file's version

    def cover_pic(q):
        slug = slug_of(q)
        if known(slug) is None:
            return 404, {"error": "no such file"}
        try:
            ed = edit.load(proj, slug)
            c = ed.get("cover")
            if not isinstance(c, dict):
                return 404, {"error": "no cover image"}
            host = item_host(c["file"]) if c.get("file") else frame_jpg(ed, float(c["t"]))
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            host = None
        if not host:
            return 404, {"error": "no such file"}
        return 200, ("file", host, media_type(host), {"Cache-Control": "private, max-age=86400"})

    get = {"/api/edit/cover": cover_pic, "/api/edit/state": state, "/api/edit/video": video, "/api/edit/media": media}
    post = {"/api/edit/ops": ops,
            "/api/edit/preview": lambda b: queue(ytjobs.queue_preview)(b),
            "/api/edit/render": lambda b: queue(ytjobs.queue_render)(b),
            "/api/edit/process": lambda b: queue(ytjobs.queue_notes, False)(b)}
    return get, post
