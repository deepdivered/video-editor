import json, os, re, subprocess, threading, time, urllib.request, urllib.parse
UA = "VideoCockpit/1.0 (personal video editor; ed@theheiserteam.com)"
STATUS = {}

def _open(url, headers=None, timeout=30):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})}), timeout=timeout)

def _json(url, headers=None):
    return json.loads(_open(url, headers).read().decode("utf-8", "replace"))

def _clean(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()[:80]

def _keys(lib):
    try:
        return json.load(open(os.path.join(os.path.dirname(lib), "broll_keys.json")))
    except Exception:
        return {}

def commons(q, kind):
    ft = "bitmap" if kind == "image" else "video"
    p = {"action": "query", "format": "json", "generator": "search", "gsrsearch": "filetype:%s %s" % (ft, q), "gsrnamespace": "6",
         "gsrlimit": "24", "prop": "imageinfo", "iiprop": "url|extmetadata|mime|size", "iiurlwidth": "320"}
    d = _json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(p))
    out = []
    for pg in sorted((d.get("query", {}).get("pages") or {}).values(), key=lambda x: x.get("index", 0)):
        ii = (pg.get("imageinfo") or [{}])[0]; m = ii.get("extmetadata") or {}
        if not ii.get("thumburl"): continue
        out.append({"src": "Wikimedia Commons", "kind": kind, "title": re.sub(r"^File:|\.\w+$", "", pg.get("title", "")),
                    "thumb": ii["thumburl"], "url": ii.get("url"), "page": ii.get("descriptionurl"), "size": ii.get("size", 0),
                    "license": _clean((m.get("LicenseShortName") or {}).get("value")), "author": _clean((m.get("Artist") or {}).get("value"))})
    return out

def pexels(q, kind, key):
    h = {"Authorization": key}
    if kind == "image":
        d = _json("https://api.pexels.com/v1/search?per_page=24&query=" + urllib.parse.quote(q), h)
        return [{"src": "Pexels", "kind": "image", "title": x.get("alt") or "Pexels photo", "thumb": x["src"]["medium"], "url": x["src"]["large2x"],
                 "page": x["url"], "size": 0, "license": "Pexels License (free, no credit needed)", "author": x.get("photographer", "")} for x in d.get("photos", [])]
    d = _json("https://api.pexels.com/videos/search?per_page=15&query=" + urllib.parse.quote(q), h)
    out = []
    for x in d.get("videos", []):
        fs = [f for f in x.get("video_files", []) if f.get("file_type") == "video/mp4" and (f.get("width") or 0) <= 1920]
        if not fs: continue
        f = max(fs, key=lambda f: f.get("width") or 0)
        out.append({"src": "Pexels", "kind": "video", "title": "Pexels clip %s (%ss)" % (x["id"], x.get("duration")), "thumb": x.get("image"), "url": f["link"],
                    "page": x["url"], "size": 0, "license": "Pexels License (free, no credit needed)", "author": (x.get("user") or {}).get("name", "")})
    return out

def search(a, lib):
    q = str(a.get("q", "")).strip()[:100]; kind = "video" if a.get("kind") == "video" else "image"
    if not q: raise ValueError("type something to search for")
    res = []; note = ""
    k = _keys(lib).get("pexels")
    if k:
        try: res += pexels(q, kind, k)
        except Exception as e: note = "Pexels failed: %s. " % e
    try: res += commons(q, kind)
    except Exception as e: note += "Wikimedia failed: %s" % e
    return {"results": res, "note": note, "pexels": bool(k)}

def _safe(s):
    return re.sub(r"[^A-Za-z0-9 _-]", "", s).strip()[:50] or "clip"

def _job(a, dest, key):
    try:
        url = a["url"]; kind = a["kind"]; base = _safe(a.get("title", "")) + "-" + str(int(time.time()) % 10000)
        if not url.startswith("https://"): raise ValueError("bad link")
        if a.get("size", 0) > 400 * 1024 * 1024: raise ValueError("that file is over 400 MB")
        os.makedirs(dest, exist_ok=True)
        tmp = os.path.join(dest, "." + base + ".part")
        if kind == "image":
            u2 = url
            if a.get("src") == "Wikimedia Commons" and "/thumb/" in (a.get("thumb") or ""):
                u2 = re.sub(r"/\d+px-", "/1920px-", a["thumb"])
            try: r = _open(u2)
            except Exception: r = _open(url)
            ext = os.path.splitext(urllib.parse.urlparse(r.geturl()).path)[1].lower()
            if ext == ".jpeg": ext = ".jpg"
            if ext not in (".jpg", ".png", ".webp"): raise ValueError("picture type %s not supported" % ext)
            with open(tmp, "wb") as f: f.write(r.read())
            final = os.path.join(dest, base + ext); os.replace(tmp, final)
        else:
            r = _open(url, timeout=60)
            with open(tmp, "wb") as f:
                while True:
                    c = r.read(1 << 20)
                    if not c: break
                    f.write(c)
            final = os.path.join(dest, base + ".mp4")
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-vf", "scale='min(1920,iw)':-2", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", final + ".tmp.mp4"], check=True, timeout=1500)
            os.replace(final + ".tmp.mp4", final); os.remove(tmp)
        with open(os.path.join(os.path.dirname(dest), "broll_credits.txt"), "a") as f:
            f.write("%s | %s | by %s | %s | %s | %s\n" % (os.path.basename(final), a.get("title", ""), a.get("author", ""), a.get("license", ""), a.get("src", ""), a.get("page", "")))
        STATUS[key] = {"state": "done", "file": os.path.basename(final)}
    except Exception as e:
        STATUS[key] = {"state": "failed", "error": str(e)[:200]}

def handle(path, a, dest):
    lib = dest
    if path == "/api/bsearch": return search(a, lib)
    if path == "/api/bget":
        key = str(int(time.time() * 1000)); STATUS[key] = {"state": "running"}
        threading.Thread(target=_job, args=(a, dest, key), daemon=True).start()
        return {"key": key}
    if path == "/api/bstat": return STATUS.get(str(a.get("key")), {"state": "unknown"})
    raise ValueError("unknown")

# ---- audio (music and sound effects) ----
def commons_audio(q):
    p = {"action": "query", "format": "json", "generator": "search", "gsrsearch": "filetype:audio " + q, "gsrnamespace": "6", "gsrlimit": "20",
         "prop": "imageinfo", "iiprop": "url|extmetadata|size"}
    d = _json("https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(p)); out = []
    for pg in sorted((d.get("query", {}).get("pages") or {}).values(), key=lambda x: x.get("index", 0)):
        ii = (pg.get("imageinfo") or [{}])[0]; m = ii.get("extmetadata") or {}
        if not ii.get("url"): continue
        out.append({"src": "Wikimedia Commons", "kind": "audio", "title": re.sub(r"^File:|\.\w+$", "", pg.get("title", "")), "url": ii["url"],
                    "page": ii.get("descriptionurl"), "size": ii.get("size", 0), "license": _clean((m.get("LicenseShortName") or {}).get("value")),
                    "author": _clean((m.get("Artist") or {}).get("value"))})
    return out

def openverse_audio(q):
    d = _json("https://api.openverse.org/v1/audio/?page_size=20&q=" + urllib.parse.quote(q)); out = []
    for x in d.get("results", []):
        if not x.get("url"): continue
        lic = "CC0" if x.get("license") == "cc0" else ("CC %s %s" % (str(x.get("license", "")).upper(), x.get("license_version") or "")).strip()
        out.append({"src": "Openverse/" + str(x.get("provider", "")), "kind": "audio", "title": x.get("title") or "Untitled", "url": x["url"], "page": x.get("foreign_landing_url"),
                    "size": 0, "license": lic, "nc": "NC" in lic, "author": x.get("creator") or "", "dur": (x.get("duration") or 0) / 1000.0})
    return out

_search_old = search
def search(a, lib):
    if a.get("kind") != "audio": return _search_old(a, lib)
    q = str(a.get("q", "")).strip()[:100]
    if not q: raise ValueError("type something to search for")
    res = []; note = ""
    for fn in (openverse_audio, commons_audio):
        try: res += fn(q)
        except Exception as e: note += "%s failed: %s. " % (fn.__name__, e)
    return {"results": res, "note": note, "pexels": True}

def _job_audio(a, dest, key):
    try:
        url = a["url"]
        if not url.startswith("https://"): raise ValueError("bad link")
        if a.get("size", 0) > 100 * 1024 * 1024: raise ValueError("that file is over 100 MB")
        os.makedirs(dest, exist_ok=True)
        base = ("sfx-" if a.get("as") == "sfx" else "") + _safe(a.get("title", "")) + "-" + str(int(time.time()) % 10000)
        tmp = os.path.join(dest, "." + base + ".part"); final = os.path.join(dest, base + ".mp3")
        with open(tmp, "wb") as f: f.write(_open(url, timeout=60).read(120 * 1024 * 1024))
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp, "-vn", "-c:a", "libmp3lame", "-q:a", "3", final + ".tmp.mp3"], check=True, timeout=600)
        os.replace(final + ".tmp.mp3", final); os.remove(tmp)
        with open(os.path.join(os.path.dirname(dest), "broll_credits.txt"), "a") as f:
            f.write("%s | %s | by %s | %s | %s | %s\n" % (os.path.basename(final), a.get("title", ""), a.get("author", ""), a.get("license", ""), a.get("src", ""), a.get("page", "")))
        STATUS[key] = {"state": "done", "file": os.path.basename(final)}
    except Exception as e:
        STATUS[key] = {"state": "failed", "error": str(e)[:200]}

_handle_old = handle
def handle(path, a, dest):
    if path == "/api/bget" and a.get("kind") == "audio":
        key = str(int(time.time() * 1000)); STATUS[key] = {"state": "running"}
        threading.Thread(target=_job_audio, args=(a, os.path.join(os.path.dirname(dest), "music"), key), daemon=True).start()
        return {"key": key}
    return _handle_old(path, a, dest)
