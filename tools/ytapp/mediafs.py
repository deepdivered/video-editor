"""Safe file browsing under the videos folder (host root YTAPP_VIDEOS = /videos in the container): listing, search,
thumbnails and upload. Paths from the browser are relative to the root, resolved with realpath, and must stay
inside the root and outside library/editor (the tools' own work files); a symlink leading out is never followed.
Hidden: dotfiles, *.license.json, .part, .tmp, and an unlicensed file under a free/ folder.
Big trees: listing and search stop after a few seconds and say "more". Files are streamed in chunks, never read whole.
ffmpeg runs in the video-editor container: argument lists, never a shell, timeouts, nice -n 19."""
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import unicodedata

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from youtube import mediarules  # noqa: E402
from youtube.mediarules import KINDS, kind_of, hidden_name  # noqa: E402,F401

UPLOAD_DIRS = {"picture": ("photos", "picture"), "video": ("broll", "video"),
               "sound": ("sounds", "audio"), "music": ("music", "audio")}
EDITOR = ("library", "editor")          # the tools' own work files: never shown, never served
MAX_FILES = 500
LIST_SECONDS = 3.0
SEARCH_SECONDS = 4.0
MAX_UPLOAD = 4 << 30
KEEP_FREE = 5 << 30                     # this much must stay free on the disk after an upload
CHUNK = 1 << 20
MAX_UPLOADS = 2                         # at once
MIN_RATE = 20 * 1024                    # bytes a second, measured over UPLOAD_WINDOW
UPLOAD_WINDOW = 60.0
THUMB_W = 320
THUMB_FAIL_SECONDS = 3600
CACHE_DAYS = 30
CONTAINER = "video-editor"
PROBE_TIMEOUT = 20
THUMB_TIMEOUT = 60
LICENSE_MAX = 65536

clock = time.time
mono = time.monotonic
_up_lock = threading.Lock()
_active = {}                            # running upload -> bytes it still has to write


class UploadError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


class ThumbError(Exception):
    pass


def _real_root(root):
    return os.path.realpath(root)


def _inside(real, rroot):
    return real == rroot or real.startswith(rroot.rstrip(os.sep) + os.sep)


def _is_editor(real, rroot):
    ed = os.path.join(rroot, *EDITOR)
    return real == ed or real.startswith(ed + os.sep)


def _parts(rel):
    if rel is None:
        rel = ""
    if not isinstance(rel, str) or "\0" in rel or rel.startswith("/"):
        raise ValueError("bad path")
    out = []
    for c in rel.split("/"):
        if c in ("", "."):
            continue
        if c == ".." or hidden_name(c):
            raise ValueError("bad path")
        out.append(c)
    return out


def _licensed(real, parts):
    """False for an unlicensed file under a free/ folder (any case)."""
    return not mediarules.unlicensed_free(real, parts)


def _real_ok(real, rroot, isfile):
    """The name rules again on the REAL path (a link called shown.png to .hidden.png, or into an unlicensed free/ folder)."""
    parts = [x for x in os.path.relpath(real, rroot).split(os.sep) if x and x != "."]
    if any(hidden_name(x) for x in parts):
        return False
    return not isfile or _licensed(real, parts)


def resolve(root, rel):
    """Host (real) path of a root-relative path; ValueError when it is not allowed (.., dotfile names, outside the
    root through a symlink, library/editor, an unlicensed free file)."""
    parts = _parts(rel)
    rroot = _real_root(root)
    real = os.path.realpath(os.path.join(rroot, *parts))
    if not _inside(real, rroot) or _is_editor(real, rroot):
        raise ValueError("outside the videos folder")
    if not _real_ok(real, rroot, os.path.isfile(real)) or (os.path.isfile(real) and not _licensed(real, parts)):
        raise ValueError("not a file the browser shows")
    return real


def container(root, host):
    """/videos/... for a host path under root."""
    rroot = _real_root(root)
    real = os.path.realpath(host)
    if not _inside(real, rroot):
        raise ValueError("outside the videos folder")
    rel = os.path.relpath(real, rroot)
    return "/videos" if rel == "." else "/videos/" + rel.replace(os.sep, "/")


def _license(real):
    try:
        with open(real + ".license.json", "rb") as f:
            d = json.loads(f.read(LICENSE_MAX).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    return {k: (d.get(k) if isinstance(d.get(k), str) else "") for k in ("source", "url", "license", "author")}


def _want(kinds):
    if not kinds:
        return set(KINDS)
    return {k for k in kinds if k in KINDS} or set(KINDS)


def _entry(rroot, dirpath, name, rel_parts, want):
    """The file dict for a visible file, or None. dirpath/name may be a symlink: only one staying inside the root counts."""
    k = kind_of(name)
    if k is None or k not in want or hidden_name(name):
        return None
    full = os.path.join(dirpath, name)
    real = os.path.realpath(full)
    if not _inside(real, rroot) or _is_editor(real, rroot):
        return None
    parts = rel_parts + [name]
    try:
        st = os.stat(real)
    except OSError:
        return None
    if not os.path.isfile(real) or not _licensed(real, parts) or not _real_ok(real, rroot, True):
        return None
    return {"name": name, "path": "/".join(parts), "kind": k, "size": st.st_size, "mtime": st.st_mtime,
            "license": _license(real)}


def listing(root, rel, kinds=None, sort="new", seconds=LIST_SECONDS, limit=MAX_FILES):
    """{"dir", "parent", "folders": [{name, dir}], "files": [{name, path, kind, size, mtime, license|null}], "more"?}
    Sort "new" (newest first) or "name". At most `limit` files; "more": true when files were left out or the time ran out."""
    parts = _parts(rel)
    rroot = _real_root(root)
    here = resolve(root, rel)
    if not os.path.isdir(here):
        raise ValueError("no such folder")
    want = _want(kinds)
    deadline = time.monotonic() + seconds
    folders, files, more = [], [], False
    try:
        with os.scandir(here) as it:
            for e in it:
                if hidden_name(e.name):
                    continue
                if time.monotonic() > deadline:
                    more = True
                    break
                try:
                    isdir = e.is_dir()          # follows a link; the check below keeps it inside the root
                except OSError:
                    continue
                if isdir:
                    real = os.path.realpath(e.path)
                    if _inside(real, rroot) and not _is_editor(real, rroot) and _real_ok(real, rroot, False):
                        folders.append({"name": e.name, "dir": "/".join(parts + [e.name])})
                else:
                    f = _entry(rroot, here, e.name, parts, want)
                    if f:
                        files.append(f)
    except OSError:
        raise ValueError("no such folder")
    folders.sort(key=lambda d: d["name"].casefold())
    if sort == "name":
        files.sort(key=lambda f: (f["name"].casefold(), f["name"]))
    else:
        files.sort(key=lambda f: (-f["mtime"], f["name"].casefold()))
    if len(files) > limit:
        files, more = files[:limit], True
    out = {"dir": "/".join(parts), "parent": ("/".join(parts[:-1]) if parts else None), "folders": folders,
           "files": files, "upload": upload_ok(root)}
    if more:
        out["more"] = True
    return out


def search(root, q, kinds=None, limit=200, seconds=SEARCH_SECONDS):
    """{"files": [...], "more"?: true}: files whose relative path holds every word of q (any case), whole tree.
    Symlinked folders are not entered; stops after `limit` hits or `seconds`."""
    words = [w for w in (q or "").casefold().split() if w]
    if not words:
        return {"files": []}
    rroot = _real_root(root)
    want = _want(kinds)
    deadline = time.monotonic() + seconds
    hits, more = [], False
    stack = [(rroot, [])]
    while stack and not more:
        d, parts = stack.pop()
        try:
            with os.scandir(d) as it:
                ents = sorted(it, key=lambda e: e.name)
        except OSError:
            continue
        subs = []
        for e in ents:
            if hidden_name(e.name):
                continue
            if time.monotonic() > deadline:
                more = True
                break
            try:
                if e.is_dir(follow_symlinks=False):
                    real = os.path.join(d, e.name)
                    if not _is_editor(real, rroot):
                        subs.append((real, parts + [e.name]))
                    continue
            except OSError:
                continue
            if not all(w in "/".join(parts + [e.name]).casefold() for w in words):
                continue
            f = _entry(rroot, d, e.name, parts, want)
            if f:
                if len(hits) >= limit:
                    more = True
                    break
                hits.append(f)
        stack.extend(reversed(subs))
    out = {"files": hits}
    if more:
        out["more"] = True
    return out


# ---------- thumbnails ----------
THUMB_WAIT = 3.0                        # seconds a request waits for its turn before it is told to ask again
MAX_WAITING = 8                         # requests allowed to wait; more are turned away at once
_thumb_lock = threading.Lock()
_wait_lock = threading.Lock()
_waiting = 0
_fails = {}


class ThumbBusy(ThumbError):
    pass


def docker_run(argv, timeout, stdin=None):
    """argv inside the video-editor container, niced -> CompletedProcess (bytes). stdin: a host file streamed in."""
    cmd = ["docker", "exec"] + (["-i"] if stdin else []) + [CONTAINER, "nice", "-n", "19"] + list(argv)
    if stdin:
        with open(stdin, "rb") as f:
            return subprocess.run(cmd, stdin=f, capture_output=True, timeout=timeout)
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def _limit(timeout):
    """Run inside the container under timeout(1): the docker client's own timeout kills only the client."""
    return ["timeout", "-k", "2", str(timeout - 5)]


def _thumb_argv(src, ss, picture):
    """A picture comes in on stdin (pipe:0): the content decides, not a name like x%d.png that image2 would read as a
    numbered sequence. A video gets its absolute path and a protocol whitelist."""
    a = _limit(THUMB_TIMEOUT) + ["ffmpeg", "-v", "error"]
    if not picture:
        a += ["-nostdin", "-protocol_whitelist", "file"]
        if ss:
            a += ["-ss", "%.2f" % ss]
    return a + ["-i", "pipe:0" if picture else src, "-frames:v", "1", "-vf", "scale=%d:-2" % THUMB_W, "-q:v", "5",
                "-f", "mjpeg", "pipe:1"]


def _video_seconds(cpath, run):
    try:
        r = run(_limit(PROBE_TIMEOUT) + ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-show_entries",
                                         "format=duration", "-of", "csv=p=0", cpath], PROBE_TIMEOUT)
        dur = float((r.stdout or b"").decode("utf-8", "replace").strip().splitlines()[0])
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        return 0.0
    return min(60.0, max(0.0, dur) * 0.1) if dur == dur and dur < 1e9 else 0.0


def thumb(root, rel, cache, run=docker_run):
    """Host path of a 320 px wide jpg for a picture or video (ThumbError: none, or failed lately; ThumbBusy: ask again
    soon; ValueError: bad path). Video: a frame at 10 % of its length, at most 60 s in. One at a time; a failure is
    remembered for an hour."""
    global _waiting
    real = resolve(root, rel)
    k = kind_of(real)
    if k not in ("picture", "video") or not os.path.isfile(real):
        raise ThumbError("no thumbnail for this file")
    st = os.stat(real)
    key = hashlib.sha1(("%s\0%s\0%s" % (real, st.st_mtime_ns, st.st_size)).encode("utf-8", "surrogateescape")).hexdigest()
    out = os.path.join(cache, key + ".jpg")

    def cached():
        if os.path.isfile(out):
            try:
                os.utime(out)           # used: keeps it out of the 30-day clean-up
            except OSError:
                pass
            return out
        return None

    def failed():
        t = _fails.get(key)
        if t is not None and clock() - t < THUMB_FAIL_SECONDS:
            raise ThumbError("could not make a thumbnail")

    if cached():
        return out
    failed()
    with _wait_lock:
        if _waiting >= MAX_WAITING:
            raise ThumbBusy("busy")
        _waiting += 1
    try:
        got = _thumb_lock.acquire(timeout=THUMB_WAIT)
    finally:
        with _wait_lock:
            _waiting -= 1
    if not got:
        raise ThumbBusy("busy")
    try:
        if cached():
            return out
        failed()
        cpath = container(root, real)
        try:
            ss = _video_seconds(cpath, run) if k == "video" else 0.0
            if k == "picture":
                r = run(_thumb_argv(cpath, 0.0, True), THUMB_TIMEOUT, stdin=real)
            else:
                r = run(_thumb_argv(cpath, ss, False), THUMB_TIMEOUT)
            data = r.stdout or b""
            if r.returncode != 0 or not data.startswith(b"\xff\xd8"):
                raise ThumbError("ffmpeg gave no picture")
            os.makedirs(cache, exist_ok=True)
            tmp = "%s.%s.tmp" % (out, secrets.token_hex(4))
            try:
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, out)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        except (ThumbError, subprocess.SubprocessError, OSError) as e:
            for x in [x for x, t in _fails.items() if clock() - t >= THUMB_FAIL_SECONDS]:
                del _fails[x]
            _fails[key] = clock()
            raise ThumbError("could not make a thumbnail") from e
    finally:
        _thumb_lock.release()
    return out


def clean_cache(cache, days=CACHE_DAYS, now=None):
    """Remove thumbnails (and stray .tmp files) not used for `days` days."""
    now = clock() if now is None else now
    n = 0
    try:
        names = os.listdir(cache)
    except OSError:
        return 0
    for name in names:
        p = os.path.join(cache, name)
        try:
            if os.path.isfile(p) and now - os.stat(p).st_mtime > days * 86400:
                os.unlink(p)
                n += 1
        except OSError:
            pass
    return n


# ---------- upload ----------
def clean_name(name):
    """A plain file name: no folders, letters of any language kept, anything odd becomes _, no leading dot."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"^[\s.]+|[\s.]+$", "", unicodedata.normalize("NFC", base))      # the whole name, before the extension is split
    stem, ext = os.path.splitext(base)
    fix = lambda s: "".join(c if (c.isalnum() or c in " ._-()") else "_" for c in s)
    stem, ext = fix(stem).strip(" ._"), fix(ext).lower()
    while len(stem.encode("utf-8")) > 180:
        stem = stem[:-1]
    if not stem:
        raise ValueError("that name is empty")
    return stem + ext


def _place(folder, part, name):
    """Link the finished .part to folder/name (name 2, name 3 ... when taken); never overwrites -> final name."""
    stem, ext = os.path.splitext(name)
    n = 1
    while True:
        cand = name if n == 1 else "%s %d%s" % (stem, n, ext)
        final = os.path.join(folder, cand)
        try:
            os.link(part, final)
            return cand
        except FileExistsError:
            n += 1
        except OSError:                 # no hard links on this disk: rename, but only when the name is free
            if os.path.lexists(final):
                n += 1
                continue
            os.rename(part, final)
            return cand


def upload_ok(root):
    """Per upload kind: can the app write there? (the folder, or the nearest folder above it that exists)"""
    out = {}
    for kind, (sub, _e) in UPLOAD_DIRS.items():
        try:
            folder = resolve(root, "library/" + sub)
        except ValueError:
            out[kind] = False
            continue
        while folder and not os.path.isdir(folder) and os.path.dirname(folder) != folder:
            folder = os.path.dirname(folder)
        out[kind] = os.path.isdir(folder) and os.access(folder, os.W_OK | os.X_OK)
    return out


PART_RE = re.compile(r"\..+\.[0-9a-f]{8}\.part")


def clean_parts(root, days=1, now=None):
    """At start: delete unfinished uploads (the app's own `.<name>.<8 hex>.part`) older than a day in the four upload folders."""
    now = time.time() if now is None else now
    n = 0
    for sub, _e in UPLOAD_DIRS.values():
        try:
            folder = resolve(root, "library/" + sub)
            names = os.listdir(folder)
        except (ValueError, OSError):
            continue
        for name in names:
            path = os.path.join(folder, name)
            try:
                if PART_RE.fullmatch(name) and os.path.isfile(path) and not os.path.islink(path) and now - os.stat(path).st_mtime > days * 86400:
                    os.unlink(path)
                    n += 1
            except OSError:
                pass
    return n


def upload(root, kind, name, stream, length):
    """Write `length` bytes read from stream to library/<photos|broll|sounds|music>/ -> {"ok", "name", "path", "kind"}.
    UploadError(code, message) on refusal; a cut-off or failed upload leaves nothing behind."""
    if kind not in UPLOAD_DIRS:
        raise UploadError(400, "unknown kind")
    sub, ekind = UPLOAD_DIRS[kind]
    try:
        clean = clean_name(name)
    except ValueError as e:
        raise UploadError(400, str(e))
    if not clean.lower().endswith(KINDS[ekind]):
        raise UploadError(400, "that is not the right kind of file for this folder")
    if not isinstance(length, int) or length <= 0:
        raise UploadError(400, "empty upload")
    if length > MAX_UPLOAD:
        raise UploadError(413, "file is over %d GB" % (MAX_UPLOAD >> 30))
    try:
        folder = resolve(root, "library/" + sub)
    except ValueError:
        raise UploadError(403, "this folder is not writable for the app")
    try:
        os.makedirs(folder, exist_ok=True)
        free = shutil.disk_usage(folder).free
    except PermissionError:
        raise UploadError(403, "this folder is not writable for the app")
    except OSError:
        raise UploadError(500, "could not use the folder")
    if not os.access(folder, os.W_OK | os.X_OK):
        raise UploadError(403, "this folder is not writable for the app")
    me = object()
    with _up_lock:
        if len(_active) >= MAX_UPLOADS:
            raise UploadError(503, "two uploads are already running; try again when one is done")
        if free - sum(_active.values()) - length < KEEP_FREE:
            raise UploadError(507, "not enough free space on the disk")
        _active[me] = length
    part = os.path.join(folder, ".%s.%s.part" % (clean, secrets.token_hex(4)))
    try:
        left = length
        win_t, win_n = mono(), 0
        with open(part, "xb") as f:
            while left > 0:
                chunk = stream.read(min(CHUNK, left))
                if not chunk:
                    raise UploadError(400, "upload was cut off")
                f.write(chunk)
                left -= len(chunk)
                _active[me] = left
                win_n += len(chunk)
                if mono() - win_t >= UPLOAD_WINDOW:
                    if win_n < MIN_RATE * UPLOAD_WINDOW and left > 0:
                        raise UploadError(408, "the upload is too slow; it was stopped and nothing was kept")
                    win_t, win_n = mono(), 0
        final = _place(folder, part, clean)
    except PermissionError:
        raise UploadError(403, "this folder is not writable for the app")
    except UploadError:
        raise
    except OSError as e:
        raise UploadError(507 if getattr(e, "errno", None) == 28 else 500, "could not write the file")
    finally:
        with _up_lock:
            _active.pop(me, None)
        if os.path.lexists(part):
            os.unlink(part)
    return {"ok": True, "name": final, "path": "library/%s/%s" % (sub, final), "kind": kind}
