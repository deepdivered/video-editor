"""LAN/Tailscale show folder (ported from hal9000-ops/tools/lan-show/serve.py).

Two listeners over the same folder:
  lan   192.168.1.111:8798  GET only (Ed's server browser); POST -> 405
  local 127.0.0.1:8796      GET and POST /<gallery>/answer (Tailscale serve https:8798 proxies here);
                            a POST without a Tailscale-User-Login header (Tailscale serve adds
                            it for tailnet users) -> 403
POST saves <root>/<gallery>/answer.json if none exists yet, else answer-late-<stamp>.json.
Usage: serve.py <root>
"""
import http.server, json, os, sys, tempfile, time

MAX_BODY = 65536


def _handler(root, allow_post):
    root_real = os.path.realpath(root)

    class H(http.server.SimpleHTTPRequestHandler):
        timeout = 30

        def __init__(self, *a, **k):
            super().__init__(*a, directory=root, **k)

        def do_POST(self):
            if not allow_post:
                return self.send_error(405)
            if not (self.headers.get('Tailscale-User-Login') or '').strip():
                return self.send_error(403)   # only through Tailscale serve (it adds the header)
            parts = self.path.strip('/').split('/')
            if len(parts) != 2 or parts[1] != 'answer' or parts[0] in ('', '.', '..') or '\\' in parts[0]:
                return self.send_error(404)
            gal = os.path.join(root, parts[0])
            if not os.path.isdir(gal) or os.path.realpath(gal) != os.path.join(root_real, parts[0]):
                return self.send_error(404)
            if (self.headers.get('Content-Type') or '').split(';')[0].strip().lower() != 'application/json':
                return self.send_error(415)
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                return self.send_error(400)
            if n <= 0 or n > MAX_BODY:
                return self.send_error(413)
            try:
                data = json.loads(self.rfile.read(n))
            except ValueError:
                return self.send_error(400)
            if not isinstance(data, dict):
                return self.send_error(400)
            data['received'] = time.strftime('%Y-%m-%d %H:%M:%S')
            fd, tmp = tempfile.mkstemp(dir=gal, prefix='.answer-')
            with os.fdopen(fd, 'w') as f:
                json.dump(data, f, indent=1)
                f.flush(); os.fsync(f.fileno())
            late = False
            try:
                os.link(tmp, os.path.join(gal, 'answer.json'))   # fails if one exists: first answer wins
            except FileExistsError:
                late = True
                stamp = time.strftime('%Y%m%dT%H%M%S') + os.path.basename(tmp)[len('.answer-'):]
                os.replace(tmp, os.path.join(gal, 'answer-late-%s.json' % stamp))
            else:
                os.remove(tmp)
            self.send_response(200); self.send_header('Content-Type', 'application/json'); self.end_headers()
            self.wfile.write(b'{"ok":true,"late":true}' if late else b'{"ok":true}')

    return H


def make_servers(root, lan=("192.168.1.111", 8798), local=("127.0.0.1", 8796)):
    """Return (lan_server, local_server), not yet serving."""
    return (http.server.ThreadingHTTPServer(lan, _handler(root, False)),
            http.server.ThreadingHTTPServer(local, _handler(root, True)))


if __name__ == '__main__':
    import threading
    lan_s, local_s = make_servers(sys.argv[1])
    threading.Thread(target=lan_s.serve_forever, daemon=True).start()
    local_s.serve_forever()
