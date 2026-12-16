"""LAN/Tailscale show folder (ported from hal9000-ops/tools/lan-show/serve.py).

Two listeners over the same folder:
  lan   192.168.1.111:8798  GET only (Ed's server browser); POST -> 405
  local 127.0.0.1:8796      GET and POST /<gallery>/answer (Tailscale serve https:8798 proxies here);
                            a POST without a Tailscale-User-Login header (Tailscale serve adds
                            it for tailnet users) -> 403
POST saves <root>/<gallery>/answer.json if none exists yet, else answer-late-<stamp>.json.
A POST with "scene": n (the scene page) saves answer-scene-<n>.json the same way (n in
1..gallery.json "scenes", else 400); when the last missing scene arrives, answer.json is
written from all scenes, with that post's render flag.
Usage: serve.py <root>
"""
import http.server, json, os, sys, tempfile, threading, time

MAX_BODY = 1 << 20   # a 2000-frame answer with notes fits


def _save_first(gal, name, data):
    """Write data as gal/name if none exists yet (first wins, by os.link), else as
    answer-late-<stamp>.json. True when it was late."""
    fd, tmp = tempfile.mkstemp(dir=gal, prefix='.answer-')
    with os.fdopen(fd, 'w') as f:
        json.dump(data, f, indent=1)
        f.flush(); os.fsync(f.fileno())
    try:
        os.link(tmp, os.path.join(gal, name))   # fails if one exists: first answer wins
    except FileExistsError:
        stamp = time.strftime('%Y%m%dT%H%M%S') + os.path.basename(tmp)[len('.answer-'):]
        os.replace(tmp, os.path.join(gal, 'answer-late-%s.json' % stamp))
        return True
    os.remove(tmp)
    return False


def _read(path):
    try:
        with open(path) as f:
            v = json.load(f)
    except (OSError, ValueError):
        return None
    return v if isinstance(v, dict) else None


def _scene_count(gal):
    """N from the gallery's gallery.json "scenes" (a whole number >= 1), else None."""
    n = (_read(os.path.join(gal, 'gallery.json')) or {}).get('scenes')
    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 1 else None


_COMBINE = threading.Lock()   # one combine at a time (two last-scene posts at once)


def _combine(gal, scenes, render):
    with _COMBINE:
        _combine_locked(gal, scenes, render)


def _combine_locked(gal, scenes, render):
    """Once every answer-scene-<n>.json is there (never earlier), answer.json =
    {question, render (of the post that completed it), frames: all scenes' frames in order},
    first wins. A combine that loses to an answer.json already there is dropped quietly: it
    is not Ed's answer, so it never becomes a late file. The runner reads only answer.json."""
    if os.path.exists(os.path.join(gal, 'answer.json')):
        return
    parts = [_read(os.path.join(gal, 'answer-scene-%d.json' % n)) for n in range(1, scenes + 1)]
    if any(p is None for p in parts):
        return
    frames = []
    for p in parts:
        frames += [f for f in p.get('frames') or [] if isinstance(f, dict)]
    fd, tmp = tempfile.mkstemp(dir=gal, prefix='.answer-')
    with os.fdopen(fd, 'w') as f:
        json.dump({'question': parts[-1].get('question'), 'render': render, 'frames': frames,
                   'received': time.strftime('%Y-%m-%d %H:%M:%S')}, f, indent=1)
        f.flush(); os.fsync(f.fileno())
    try:
        os.link(tmp, os.path.join(gal, 'answer.json'))   # first wins
    except FileExistsError:
        pass                                              # lost: dropped quietly
    finally:
        os.remove(tmp)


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
            if 'scene' not in data:                    # an old page: the whole answer at once
                return self._reply(_save_first(gal, 'answer.json', data))
            n, scenes = data['scene'], _scene_count(gal)
            if isinstance(n, bool) or not isinstance(n, int) or scenes is None or not 1 <= n <= scenes:
                return self.send_error(400)
            late = _save_first(gal, 'answer-scene-%d.json' % n, data)
            _combine(gal, scenes, data.get('render') is True)
            self._reply(late)

        def _reply(self, late):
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
