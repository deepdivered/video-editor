import json, os, sys, threading, importlib, urllib.request, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

def tree(tmp):
    for d in ('work/marks', 'work/zz_music/previews', 'work/projects/queue', 'videos/in', 'videos/in/movies', 'videos/out', 'library/music'):
        os.makedirs(os.path.join(tmp, d), exist_ok=True)

def start(tmp):
    """Serve a fresh server module on 127.0.0.1:<free port> over a temp tree."""
    tree(tmp)
    os.environ['MARK_WORK'] = os.path.join(tmp, 'work')
    os.environ['MARK_VIDEOS'] = os.path.join(tmp, 'videos')
    os.environ['MARK_HOSTS'] = 'testhost'
    os.environ['MARK_LIBRARY'] = os.path.join(tmp, 'library')
    for m in ('server', 'projects'):
        if m in sys.modules:
            importlib.reload(sys.modules[m])
    import server
    importlib.reload(server)
    srv = server.make_server('127.0.0.1', 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return 'http://127.0.0.1:%d' % srv.server_address[1], srv

def req(url, data=None, headers=None, method=None):
    body = None if data is None else (data if isinstance(data, bytes) else json.dumps(data).encode())
    if headers is None:
        headers = {'Content-Type': 'application/json'} if body is not None else {}
    r = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r) as f:
            return f.status, dict(f.headers), f.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def rj(path):
    with open(path) as f: return json.load(f)

def wj(path, obj):
    with open(path, 'w') as f: json.dump(obj, f)

def wb(path, data=b'x'):
    with open(path, 'wb') as f: f.write(data)
