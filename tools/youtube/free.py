"""Free media for the YouTube editor: search and download clips, sounds and music that need no credit.

Only licences that need no credit are ever used (ALLOWED): CC0, public domain (PDM), the Pexels licence
and the Pixabay licence. CC BY, CC BY-SA, CC BY-NC and anything unknown are dropped by search() and refused
by fetch(). Every download gets <file>.license.json {source, url, license, author, fetched} beside it in
<library>/<broll|photos|sounds|music>/free/.

Sources are queried here (self-contained: the live work/ folder has no cockpit/, final review I4): Pexels
video, Pixabay video (key from $JOB_PIXABAY_KEY_FILE, default pixabay.key; no audio API there) and Wikimedia Commons video and audio (the same queries as the cockpit's B-roll search), and the
Openverse audio API (license=cc0,pdm). The Pexels key is read at run time from SECRETS/<key file>, the file
named by $JOB_PEXELS_KEY_FILE (default pexels.key; an absolute path is used as it is). Without it Pexels is
skipped and search() adds a Needs line to `notes`: "free <kind>: no key for pexels (...)" when the file is
not there, "free <kind>: the pexels key file ... cannot be read by the job runner ..." when it is there but
not readable (how the runner may read it is Ed's call; this code never changes the folder). The key itself
is never printed or logged. Nothing here signs up for anything or pays.
"""
import hashlib
import ipaddress
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import editorconf

HERE = os.path.dirname(os.path.abspath(__file__))
ALLOWED = ("CC0", "PDM", "Pexels", "Pixabay")
MAX_BYTES = 200 * 1024 * 1024
SECRETS = os.environ.get("JOB_VIDEO_SECRETS", editorconf.CONFIG + "/video-editor/secrets")
KEY_ENV = {"pexels": ("JOB_PEXELS_KEY_FILE", "pexels.key"),
           "pixabay": ("JOB_PIXABAY_KEY_FILE", "pixabay.key")}   # source -> (env var naming the file, default)
EXTS = {"photos": (".jpg", ".jpeg", ".png", ".webp"), "broll": (".mp4", ".mov", ".webm", ".mkv"), "sounds": (".mp3", ".wav", ".ogg", ".flac", ".m4a"),
        "music": (".mp3", ".wav", ".ogg", ".flac", ".m4a")}
DEFAULT_EXT = {"photos": ".jpg", "broll": ".mp4", "sounds": ".mp3", "music": ".mp3"}
UA = "VideoCockpit/1.0 (personal video editor)"
_download = threading.Lock()      # one heavy download at a time


# hostname suffixes a download may come from, per source (fetch() accepts the union)
SOURCE_HOSTS = {"pexels": ("pexels.com",), "pixabay": ("pixabay.com", "cdn.pixabay.com"), "commons": ("wikimedia.org",),
                "openverse": ("freesound.org", "jamendo.com", "wikimedia.org")}
ALL_HOSTS = tuple(sorted({h for v in SOURCE_HOSTS.values() for h in v}))
MAX_HOPS = 3


class FreeError(Exception):
    pass


def resolver(host):
    """IP addresses a host name resolves to (tests replace this)."""
    return sorted({i[4][0] for i in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)})


def host_ok(url, suffixes=None):
    """True for an https URL whose host is on the allowlist and resolves only to public addresses.
    IP literals, localhost, *.ts.net / *.local / *.internal and private, loopback or link-local hosts fail."""
    try:
        u = urllib.parse.urlparse(url)
        host = (u.hostname or "").lower().rstrip(".")
    except (ValueError, AttributeError):
        return False
    if not isinstance(url, str) or u.scheme != "https" or not host or u.username or u.password:
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    if host == "localhost" or host.endswith((".ts.net", ".local", ".internal", ".localhost")):
        return False
    if not any(host == x or host.endswith("." + x) for x in (suffixes or ALL_HOSTS)):
        return False
    try:
        ips = resolver(host)
    except (OSError, ValueError):
        return False
    try:
        return bool(ips) and all(ipaddress.ip_address(i).is_global for i in ips)
    except ValueError:
        return False


class _Redirects(urllib.request.HTTPRedirectHandler):
    """Every redirect hop is checked again (scheme, host allowlist, public address), at most MAX_HOPS."""

    def __init__(self):
        self.hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.hops += 1
        newurl = urllib.parse.urljoin(req.full_url, newurl)
        if self.hops > MAX_HOPS or not host_ok(newurl):
            raise FreeError("redirect to a disallowed address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def normalize(lic):
    """A licence text -> "CC0" | "PDM" | "Pexels" | "Pixabay", or None when credit may be needed / unknown."""
    s = re.sub(r"\s+", " ", str(lic or "")).strip().lower()
    s = re.sub(r"\b(no|without) (attribution|credit)( (is )?(required|needed))?\b|\battribution (is )?not (required|needed)\b"
               r"|\bfor commercial use\b", " ", s)
    if not s or re.search(r"commercial|attribution|share ?alike|derivative|\bcredit required", s):
        return None
    if re.search(r"\bcc[ -]?by|\bby[- ](sa|nc|nd)\b|\bnc\b|\bnd\b", s):
        return None
    if "cc0" in s or "cc-0" in s or "cc 0" in s or s == "zero":
        return "CC0"
    if "pexels" in s:
        return "Pexels"
    if "pixabay" in s:
        return "Pixabay"
    if s in ("pdm", "pd") or "public domain" in s or "publicdomain" in s:
        return "PDM"
    return None


def key_path(source):
    """Host path of a source's key file (read at call time: $JOB_PEXELS_KEY_FILE may change it), or None."""
    env = KEY_ENV.get(source)
    if not env:
        return None
    return os.path.join(SECRETS, os.environ.get(env[0]) or env[1])


def read_key(source):
    """(key or None, why not: "missing" | "unreadable" | "empty" | None). The key is never printed or logged."""
    path = key_path(source)
    if not path:
        return None, "missing"
    try:
        with open(path, encoding="utf-8") as f:
            key = f.read().strip()
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "unreadable"
    return (key, None) if key else (None, "empty")


def key_for(source):
    """The API key of a source from the secrets folder, or None."""
    return read_key(source)[0]


def key_note(kind, source, why):
    path = key_path(source)
    if why == "unreadable":
        return ("free %s: the %s key file %s cannot be read by the job runner (Ed decides how it may read "
                "it); %s skipped" % (kind, source, path, source))
    return "free %s: no key for %s (%s %s)" % (kind, source, "empty file" if why == "empty" else "no file", path)


def _get_json(url, headers=None):
    req = urllib.request.Request(url, headers=dict({"User-Agent": UA}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()[:80]


def _pexels(query, kind, key):
    """Pexels videos (mp4 up to 1920 wide, the widest of each); the Pexels licence needs no credit."""
    d = _get_json("https://api.pexels.com/videos/search?per_page=15&query=" + urllib.parse.quote(query),
                  {"Authorization": key})
    out = []
    for x in d.get("videos", []):
        fs = [f for f in x.get("video_files", []) if f.get("file_type") == "video/mp4" and (f.get("width") or 0) <= 1920]
        if not fs:
            continue
        f = max(fs, key=lambda f: f.get("width") or 0)
        out.append({"url": f.get("link"), "license": "Pexels License (free, no credit needed)", "source": "Pexels",
                    "preview": x.get("image"), "title": "Pexels clip %s (%ss)" % (x.get("id"), x.get("duration")),
                    "author": (x.get("user") or {}).get("name", ""), "page": x.get("url"), "size": 0})
    return out


def _pixabay_pick(renditions):
    """The smallest rendition that is at least 720p high (by pixel count), else the largest one; None if no link."""
    rs = [r for r in (renditions or {}).values() if isinstance(r, dict) and isinstance(r.get("url"), str) and r["url"]]
    if not rs:
        return None
    def px(r):
        return (r.get("width") or 0) * (r.get("height") or 0)
    hd = [r for r in rs if (r.get("height") or 0) >= 720]
    return min(hd, key=px) if hd else max(rs, key=px)


def _pixabay(query, kind, key):
    """Pixabay videos (no audio API there, so only broll). One request, per_page=6. The Pixabay Content
    License is assigned here, never read from the response. The key is only in the request URL; any error
    is raised without it."""
    if kind == "photos":
        return _pixabay_photos(query, key)
    if kind != "broll":
        return []
    url = "https://pixabay.com/api/videos/?" + urllib.parse.urlencode(
        {"key": key, "q": query[:100], "per_page": 6, "safesearch": "true"})
    try:
        d = _get_json(url)
    except Exception:
        raise FreeError("pixabay request failed") from None
    out = []
    for x in (d.get("hits") or []) if isinstance(d, dict) else []:
        f = _pixabay_pick(x.get("videos")) if isinstance(x, dict) else None
        if not f:
            continue
        page = urllib.parse.urlsplit(str(x.get("pageURL") or ""))
        page = urllib.parse.urlunsplit((page.scheme, page.netloc, page.path, "", "")) \
            if page.scheme == "https" and (page.hostname or "") in ("pixabay.com", "www.pixabay.com") else f["url"]
        out.append({"url": f["url"], "license": "Pixabay Content License", "source": "Pixabay",
                    "preview": f.get("thumbnail") if isinstance(f.get("thumbnail"), str) and f["thumbnail"] else None,
                    "title": "Pixabay clip %s (%ss)" % (x.get("id"), x.get("duration")),
                    "author": _clean(str(x.get("user") or "")), "page": page, "size": 0})
    return out


def _pixabay_photos(query, key):
    """Pixabay pictures (jpg only). The Pixabay Content License is assigned here, never read from the response."""
    url = "https://pixabay.com/api/?" + urllib.parse.urlencode(
        {"key": key, "q": query[:100], "per_page": 12, "image_type": "photo", "safesearch": "true"})
    try:
        d = _get_json(url)
    except Exception:
        raise FreeError("pixabay request failed") from None
    out = []
    for x in (d.get("hits") or []) if isinstance(d, dict) else []:
        u = x.get("largeImageURL") or x.get("webformatURL") if isinstance(x, dict) else None
        if not isinstance(u, str) or not u:
            continue
        page = urllib.parse.urlsplit(str(x.get("pageURL") or ""))
        page = urllib.parse.urlunsplit((page.scheme, page.netloc, page.path, "", "")) \
            if page.scheme == "https" and (page.hostname or "") in ("pixabay.com", "www.pixabay.com") else u
        out.append({"url": u, "license": "Pixabay Content License", "source": "Pixabay",
                    "preview": x.get("previewURL") or x.get("webformatURL"),
                    "title": "Pixabay picture %s" % x.get("id"), "author": _clean(str(x.get("user") or "")),
                    "page": page, "size": 0})
    return out


def _commons(query, kind, key):
    """Wikimedia Commons files: video for broll, pictures for photos, audio for sounds / music."""
    ft = {"broll": "video", "photos": "bitmap"}.get(kind, "audio")
    p = {"action": "query", "format": "json", "generator": "search", "gsrsearch": "filetype:%s %s" % (ft, query),
         "gsrnamespace": "6", "gsrlimit": "24", "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size",
         "iiurlwidth": "320"}
    d = _get_json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(p))
    out = []
    for pg in sorted((d.get("query", {}).get("pages") or {}).values(), key=lambda x: x.get("index", 0)):
        ii = (pg.get("imageinfo") or [{}])[0]
        m = ii.get("extmetadata") or {}
        if not ii.get("url") or (kind == "photos" and
                                 os.path.splitext(urllib.parse.urlparse(ii["url"]).path)[1].lower() not in EXTS["photos"]):
            continue
        out.append({"url": ii["url"], "license": _clean((m.get("LicenseShortName") or {}).get("value")),
                    "source": "Wikimedia Commons", "preview": ii.get("thumburl"),
                    "title": re.sub(r"^File:|\.\w+$", "", pg.get("title", "")),
                    "author": _clean((m.get("Artist") or {}).get("value")),
                    "page": ii.get("descriptionurl") or ii["url"], "size": ii.get("size", 0)})
    return out


def _openverse(query, kind, key):
    u = "https://api.openverse.org/v1/audio/?" + urllib.parse.urlencode(
        {"q": query, "license": "cc0,pdm", "page_size": 20})
    with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=40) as r:
        d = json.load(r)
    return [{"url": x.get("url"), "license": x.get("license"), "source": "Openverse/%s" % (x.get("provider") or ""),
             "preview": x.get("thumbnail"), "title": x.get("title") or "", "author": x.get("creator") or "",
             "page": x.get("foreign_landing_url") or x.get("url"), "size": 0} for x in d.get("results", [])]


def default_sources(kind):
    """[(name, needs_key, fn(query, kind, key) -> raw hits)]"""
    if kind == "broll":
        return [("pexels", True, _pexels), ("pixabay", True, _pixabay), ("commons", False, _commons)]
    if kind == "photos":
        return [("pixabay", True, _pixabay), ("commons", False, _commons)]
    return [("openverse", False, _openverse), ("commons", False, _commons)]


def search(kind, query, n=6, notes=None, sources=None):
    """Free hits for kind (broll|photos|sounds|music): [{"url","license","source","preview",...}], at most n,
    only licences in ALLOWED (license is the normalised label). `notes` collects lines for Ed's Needs list."""
    if kind not in EXTS:
        raise ValueError("kind must be broll, photos, sounds or music")
    notes = notes if notes is not None else []
    out = []
    for name, needs_key, fn in (sources if sources is not None else default_sources(kind)):
        key = None
        if needs_key:
            key, why = read_key(name)
            if not key:
                notes.append(key_note(kind, name, why))
                continue
        try:
            raw = fn(query, kind, key)
        except Exception as e:      # a source being down never stops the job
            notes.append("free %s: %s failed (%s)" % (kind, name, type(e).__name__))
            continue
        for r in raw or []:
            lic = normalize(r.get("license"))
            u = r.get("url")
            if lic in ALLOWED and host_ok(u, SOURCE_HOSTS.get(name)):
                out.append(dict(r, license=lic))
    return out[:n]


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s or "").strip("-")[:40] or "clip"


def _open(url):
    op = urllib.request.build_opener(_Redirects())
    return op.open(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60)


def _write_license(final, meta):
    path = final + ".license.json"
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    os.replace(path + ".tmp", path)


def fetch(hit, kind, lib=None, opener=None, now=None):
    """Download a hit into <lib>/<kind>/free/ with its .license.json -> the file's host path.
    Refuses a licence not in ALLOWED, a non-https link and anything over MAX_BYTES (nothing is kept then)."""
    if kind not in EXTS:
        raise ValueError("kind must be broll, photos, sounds or music")
    lic = normalize(hit.get("license"))
    url = hit.get("url")
    if lic not in ALLOWED:
        raise FreeError("licence %r may need credit; not used" % (hit.get("license"),))
    if not host_ok(url):
        raise FreeError("link not allowed (https, known free source, public address only)")
    if (hit.get("size") or 0) > MAX_BYTES:
        raise FreeError("file over 200 MB")
    if lib is None:
        from . import steps
        lib = steps.LIB_HOST
    dest = os.path.join(lib, kind, "free")
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    ext = ext if ext in EXTS[kind] else DEFAULT_EXT[kind]
    final = os.path.join(dest, "%s-%s%s" % (_slug(hit.get("title")), hashlib.sha1(url.encode()).hexdigest()[:8], ext))
    if os.path.isfile(final) and os.path.isfile(final + ".license.json"):
        return final
    os.makedirs(dest, exist_ok=True)
    tmp = os.path.join(dest, "." + os.path.basename(final) + ".part")
    with _download:
        try:
            total = 0
            with (opener or _open)(url) as r, open(tmp, "wb") as f:
                while True:
                    c = r.read(1 << 20)
                    if not c:
                        break
                    total += len(c)
                    if total > MAX_BYTES:
                        raise FreeError("file over 200 MB")
                    f.write(c)
            meta = {"source": hit.get("source") or "", "url": hit.get("page") or url, "license": lic,
                    "author": hit.get("author") or "",
                    "fetched": time.strftime("%Y-%m-%dT%H:%M:%S",
                                             time.gmtime(now if now is not None else time.time()))}
            _write_license(final, meta)
            os.replace(tmp, final)      # the licence file is already there: no unlicensed free file
        except BaseException:
            for q in (final + ".license.json",):
                if not os.path.exists(final) and os.path.exists(q):
                    os.unlink(q)
            raise
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return final
