"""The file browser routes (the picker's server side). GET /api/media/list?dir=&kinds=&sort=, /api/media/search?q=&kinds=,
/api/media/thumb?path=; POST /api/media/upload?name=&kind=picture|video|sound|music with the raw file as the body.
Free media: GET /api/media/free?kind=broll|photos|sounds|music&q= (hits carry a random token, never a URL),
GET /api/media/free-thumb?token=, POST /api/media/free-get {token}. Tokens live in memory for an hour (at most 500).
make(root, cache) -> (GET, POST, UPLOAD). Paths are relative to the videos root (see mediafs)."""
import os
import re
import secrets
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mediafs  # noqa: E402
import editorconf  # noqa: E402
from youtube import free  # noqa: E402

DEFAULT_VIDEOS = editorconf.VIDEOS
DEFAULT_WORK = editorconf.WORK


def _one(q, k, d=""):
    v = q.get(k)
    return v[0] if isinstance(v, list) and v and isinstance(v[0], str) else d


def _kinds(q):
    return [k for k in _one(q, "kinds").split(",") if k] or None


TOKEN_SECONDS = 3600
TOKEN_MAX = 500
FREE_HITS = 24
PREVIEW_MAX = 2 << 20
PREVIEW_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")
FREE_FILE_KIND = {"broll": "video", "photos": "picture", "sounds": "audio", "music": "audio"}
GENERIC_UA = "VideoEditorApp/1.0"
NOTE_WORDS = {"pexels": "Pexels", "pixabay": "Pixabay", "commons": "Wikimedia Commons", "openverse": "Openverse"}


def plain_note(n):
    """A source note from free.search -> a plain line without file names or paths."""
    who = next((NOTE_WORDS[k] for k in NOTE_WORDS if k in n.lower()), "A free source")
    if "no key" in n or "key file" in n:
        return "%s is not set up here yet, so it was skipped." % who
    return "%s did not answer, so it was skipped." % who


def preview_open(url):
    """Open a preview image: same redirect rule as free.fetch (every hop on the allowlist)."""
    op = urllib.request.build_opener(free._Redirects())
    return op.open(urllib.request.Request(url, headers={"User-Agent": GENERIC_UA}), timeout=20)


def make(root=None, cache=None, run=None, free_api=free, opener=None):
    root = root or os.environ.get("YTAPP_VIDEOS", DEFAULT_VIDEOS)
    cache = cache or os.path.join(os.environ.get("YTAPP_WORK", DEFAULT_WORK), "cache", "thumbs")
    runner = run or mediafs.docker_run

    def lst(q):
        try:
            return 200, mediafs.listing(root, _one(q, "dir"), _kinds(q), "name" if _one(q, "sort") == "name" else "new")
        except ValueError:
            return 404, {"error": "no such folder"}

    def find(q):
        return 200, mediafs.search(root, _one(q, "q"), _kinds(q))

    def thumb(q):
        try:
            return 200, ("file", mediafs.thumb(root, _one(q, "path"), cache, runner), "image/jpeg",
                         {"Cache-Control": "private, max-age=86400"})
        except mediafs.ThumbBusy:
            return 503, {"error": "busy, try again"}
        except (ValueError, mediafs.ThumbError):
            return 404, {"error": "no thumbnail"}

    def up(q, stream, length):
        try:
            return 200, mediafs.upload(root, _one(q, "kind"), _one(q, "name"), stream, length)
        except mediafs.UploadError as e:
            return e.code, {"error": str(e)}

    tokens = {}                     # token -> {"hit", "kind", "t"}; memory only
    tlock = threading.Lock()
    dl = threading.Lock()           # one free download at a time

    def remember(hit, kind):
        now = time.time()
        with tlock:
            for t in [t for t, v in tokens.items() if now - v["t"] > TOKEN_SECONDS]:
                del tokens[t]
            while len(tokens) >= TOKEN_MAX:
                del tokens[min(tokens, key=lambda t: tokens[t]["t"])]
            t = secrets.token_urlsafe(16)
            tokens[t] = {"hit": hit, "kind": kind, "t": now}
            return t

    def recall(t):
        with tlock:
            v = tokens.get(t) if isinstance(t, str) else None
            if v and time.time() - v["t"] > TOKEN_SECONDS:
                del tokens[t]
                v = None
            return v

    def find_free(q):
        kind, text = _one(q, "kind"), _one(q, "q").strip()
        if kind not in FREE_FILE_KIND:
            return 400, {"error": "kind must be broll, photos, sounds or music"}
        if not text:
            return 200, {"hits": [], "notes": ["Type what to look for."]}
        raw_notes = []
        try:
            found = free_api.search(kind, text, n=FREE_HITS, notes=raw_notes)
        except Exception:
            return 200, {"hits": [], "notes": ["Free search did not work just now. My files still works."]}
        notes = [plain_note(n) for n in raw_notes]
        hits = [{"token": remember(h, kind), "title": str(h.get("title") or "")[:80], "source": str(h.get("source") or ""),
                 "license": str(h.get("license") or ""), "author": str(h.get("author") or "")[:80],
                 "has_thumb": bool(h.get("preview"))} for h in found]
        if not hits and not notes:
            notes.append("Nothing free found for that.")
        return 200, {"hits": hits, "notes": notes}

    def free_thumb(q):
        v = recall(_one(q, "token"))
        if not v:
            return 404, {"error": "that search result is too old; search again"}
        url = v["hit"].get("preview")
        if not url or not free_api.host_ok(url):
            return 404, {"error": "no preview"}
        try:
            with (opener or preview_open)(url) as r:
                ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                data = r.read(PREVIEW_MAX + 1)
        except Exception:
            return 404, {"error": "no preview"}
        if len(data) > PREVIEW_MAX or ctype not in PREVIEW_TYPES:
            return 404, {"error": "no preview"}
        return 200, (data, ctype)

    def free_get(body):
        v = recall(body.get("token"))
        if not v:
            return 404, {"error": "that search result is too old; search again"}
        if not dl.acquire(blocking=False):
            return 409, {"error": "another download is running"}
        try:
            host = free_api.fetch(v["hit"], v["kind"], lib=os.path.join(root, "library"))
        except free.FreeError as e:
            return 502, {"error": str(e)}
        except PermissionError:
            return 403, {"error": "this folder is not writable for the app"}
        except Exception:
            return 502, {"error": "the download did not work"}
        finally:
            dl.release()
        rel = os.path.relpath(os.path.realpath(host), mediafs._real_root(root)).replace(os.sep, "/")
        return 200, {"path": rel, "kind": FREE_FILE_KIND[v["kind"]], "license": v["hit"].get("license") or ""}

    get = {"/api/media/list": lst, "/api/media/search": find, "/api/media/thumb": thumb,
           "/api/media/free": find_free, "/api/media/free-thumb": free_thumb}
    return get, {"/api/media/free-get": free_get}, {"/api/media/upload": up}
