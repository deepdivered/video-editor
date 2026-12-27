"""ytapp server: the YouTube app (Color Lab now; pre-run and editor pages later). Stdlib only.

Same trust rules as the mark tool (tools/marker/server.py): /api/* needs the Tailscale-Serve login header on a connection
from 127.0.0.1; POSTs also pass the CSRF checks (known Host, same-origin, JSON only). Pages and /health are open.
Routes are plain functions: GET fn(query dict) -> (code, payload); POST fn(body dict) -> (code, payload); payload is a
dict (JSON), (bytes, content-type), or ("file", host_path, content-type) to stream a big file with Range support. Binds 127.0.0.1 only (Tailscale serve is the way in)."""
import json
import os
import re
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(1, os.path.dirname(HERE))
import editorconf  # noqa: E402

DEFAULT_HOSTS = ",".join(editorconf.allowed_hosts(8794, "youtube"))
PAGES = {"/lab": "lab.html", "/lab.js": "lab.js", "/lab.css": "lab.css",
         "/edit": "edit.html", "/edit.js": "edit.js", "/edit.css": "edit.css", "/timeline.js": "timeline.js",
         "/boxes.js": "boxes.js", "/overlay.js": "overlay.js", "/liveplay.js": "liveplay.js",
         "/upload": "upload.html", "/upload.js": "upload.js",
         "/picker.js": "picker.js", "/picker.css": "picker.css"}
CHUNK = 1 << 20
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}


class App:
    def __init__(self, static=HERE, hosts=None, get_routes=None, post_routes=None, upload_routes=None):
        self.static = static
        self.hosts = [h.strip().lower() for h in (hosts or []) if h.strip()]
        self.get_routes = dict(get_routes or {})
        self.post_routes = dict(post_routes or {})
        self.upload_routes = dict(upload_routes or {})     # fn(query, stream, length) -> (code, payload); raw body


def trusted(h):
    try:
        local = h.connection.getsockname()[0] == "127.0.0.1"
    except Exception:
        return False
    return local and bool((h.headers.get("Tailscale-User-Login") or "").strip())


def csrf_error(h, hosts, ctype="application/json"):
    host = (h.headers.get("Host") or "").strip().lower()
    if host not in hosts:
        return 403, "bad host"
    sf = h.headers.get("Sec-Fetch-Site")
    if sf is not None and sf != "same-origin":
        return 403, "cross-site request refused"
    o = h.headers.get("Origin")
    if o is not None and o.strip().lower() != "https://" + host:
        return 403, "bad origin"
    if (h.headers.get("Content-Type") or "").split(";")[0].strip().lower() != ctype:
        return 415, "json only" if ctype == "application/json" else "send the file as application/octet-stream"
    return None


def parse_range(header, size):
    """Range header -> (first, last) inclusive; None when it is not a single satisfiable bytes range."""
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", (header or "").strip())
    if not m or (not m.group(1) and not m.group(2)):
        return None
    if not m.group(1):                      # suffix: the last N bytes
        n = int(m.group(2))
        if n == 0 or size == 0:
            return None
        return max(size - n, 0), size - 1
    a = int(m.group(1))
    b = int(m.group(2)) if m.group(2) else size - 1
    if a >= size or b < a:
        return None
    return a, min(b, size - 1)


UPLOAD_IDLE = 60        # seconds a client may stay silent while sending a file


class Body:
    """The request body as a stream: never reads past Content-Length, counts what was read."""
    def __init__(self, rfile, length):
        self.rfile, self.left = rfile, length

    def read(self, n):
        n = min(n, self.left)
        if n <= 0:
            return b""
        b = self.rfile.read(n)
        self.left -= len(b)
        return b


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ct="application/json", close=False):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def send_file(self, path, ctype, extra=None):
            """Stream a file in 1 MiB chunks, honouring a single Range (206), a bad one is 416."""
            try:
                fh = open(path, "rb")
                size = os.fstat(fh.fileno()).st_size
            except OSError:
                return self.send(404, {"error": "not found"})
            with fh:
                rng = self.headers.get("Range")
                first, last, code = 0, size - 1, 200
                if rng:
                    r = parse_range(rng, size)
                    if r is None:
                        self.send_response(416)
                        self.send_header("Content-Range", "bytes */%d" % size)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    first, last = r
                    code = 206
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Length", str(max(last - first + 1, 0)))
                if code == 206:
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (first, last, size))
                for k, v in dict({"Cache-Control": "no-store"}, **(extra or {})).items():
                    self.send_header(k, v)
                self.end_headers()
                left = last - first + 1
                fh.seek(first)
                try:
                    while left > 0:
                        chunk = fh.read(min(CHUNK, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass                    # the player seeked away; normal for video

        def reply(self, code, payload):
            if isinstance(payload, tuple) and payload[0] == "file":
                self.send_file(payload[1], payload[2], payload[3] if len(payload) > 3 else None)
            elif isinstance(payload, tuple):
                self.send(code, payload[0], payload[1])
            else:
                self.send(code, payload)

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path)
            p = u.path
            if p == "/health":
                return self.send(200, {"ok": True})
            if p in PAGES:
                f = os.path.join(app.static, PAGES[p])
                if not os.path.isfile(f):
                    return self.send(404, {"error": "not found"})
                with open(f, "rb") as fh:
                    return self.send(200, fh.read(), TYPES[os.path.splitext(f)[1]])
            fn = app.get_routes.get(p)
            if fn is None:
                return self.send(404, {"error": "not found"})
            if not trusted(self):
                return self.send(403, {"error": "not signed in through Tailscale"})
            try:
                code, payload = fn(urllib.parse.parse_qs(u.query))
            except Exception as e:     # a route bug is a 500, never a dead connection
                return self.send(500, {"error": "%s: %s" % (type(e).__name__, e)})
            self.reply(code, payload)

        def do_upload(self, u, fn):
            """A raw-body upload. An error reply while the body is unread closes the connection."""
            no = lambda code, msg: self.send(code, {"error": msg}, close=True)
            if not trusted(self):
                return no(403, "not signed in through Tailscale")
            bad = csrf_error(self, app.hosts, "application/octet-stream")
            if bad:
                return no(bad[0], bad[1])
            cl = (self.headers.get("Content-Length") or "").strip()
            if not cl.isascii() or not cl.isdigit():
                return no(411, "Content-Length is needed")
            body = Body(self.rfile, int(cl))
            try:
                self.connection.settimeout(UPLOAD_IDLE)
                code, payload = fn(urllib.parse.parse_qs(u.query), body, int(cl))
            except Exception as e:
                return no(500, "%s: %s" % (type(e).__name__, e))
            try:
                self.send(code, payload, close=body.left > 0 or code >= 400)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True          # the client left before the reply

        def do_POST(self):
            u = urllib.parse.urlsplit(self.path)
            p = u.path
            if p in app.upload_routes:
                return self.do_upload(u, app.upload_routes[p])
            fn = app.post_routes.get(p)
            if fn is None:
                return self.send(404, {"error": "not found"})
            if not trusted(self):
                return self.send(403, {"error": "not signed in through Tailscale"})
            bad = csrf_error(self, app.hosts)
            if bad:
                return self.send(bad[0], {"error": bad[1]})
            try:
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}") if 0 <= n <= 1_000_000 else None
            except ValueError:
                body = None
            if not isinstance(body, dict):
                return self.send(400, {"error": "bad json"})
            try:
                code, payload = fn(body)
            except Exception as e:
                return self.send(500, {"error": "%s: %s" % (type(e).__name__, e)})
            self.reply(code, payload)
    return H


def make_server(host, port, app):
    return ThreadingHTTPServer((host, port), make_handler(app))


def build_app(hosts):
    sys.path.insert(0, os.path.join(HERE, ".."))
    import lab
    import prerun_routes
    import edit_routes
    import media_routes
    lib = os.environ.get("YTAPP_LIBRARY", editorconf.VIDEOS + "/library")
    pre_get, pre_post = prerun_routes.make(lab.PROJECTS, lib)
    edit_get, edit_post = edit_routes.make(lab.PROJECTS)
    media_get, media_post, media_up = media_routes.make()
    return App(hosts=hosts, get_routes=dict(pre_get, **lab.GET, **edit_get, **media_get),
                post_routes=dict(pre_post, **lab.POST, **edit_post, **media_post), upload_routes=media_up)


def main():
    port = int(os.environ.get("YTAPP_PORT", "8794"))
    hosts = os.environ.get("YTAPP_HOSTS", DEFAULT_HOSTS).split(",")
    import mediafs
    import media_routes
    mediafs.clean_cache(os.path.join(os.environ.get("YTAPP_WORK", media_routes.DEFAULT_WORK), "cache", "thumbs"))
    mediafs.clean_parts(os.environ.get("YTAPP_VIDEOS", media_routes.DEFAULT_VIDEOS))
    make_server("127.0.0.1", port, build_app(hosts)).serve_forever()


if __name__ == "__main__":
    main()
