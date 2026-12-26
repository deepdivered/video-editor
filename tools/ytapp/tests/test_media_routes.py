import http.client, json, shutil, os, socket, subprocess, sys, tempfile, threading, time, unittest, urllib.parse
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mediafs, media_routes, server
import types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from youtube import free

HOST = "youtube.test.ts.net"
TRUST = {"Tailscale-User-Login": "ed@example.com"}


def put(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def hit(name, lic="CC0", **kw):
    h = {"url": "https://upload.wikimedia.org/a/%s.jpg" % name, "license": lic, "source": "Wikimedia Commons", "title": name,
         "author": "Ann", "page": "https://commons.wikimedia.org/x", "preview": "https://upload.wikimedia.org/t/%s.jpg" % name, "size": 0}
    h.update(kw)
    return h


class Free(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "videos")
        os.makedirs(self.root)
        self.fetched, self.opened = [], []
        self.gate = None
        self.fail_with = None
        self.sources = None
        p = mock.patch.object(free, "resolver", lambda h: ["93.184.216.34"])
        p.start()
        self.addCleanup(p.stop)

        def search(kind, q, n=6, notes=None):
            return free.search(kind, q, n=n, notes=notes, sources=self.sources)

        def fetch(h, kind, lib=None, opener=None, now=None):
            self.fetched.append((h["url"], kind, lib))
            if self.fail_with:
                raise self.fail_with
            if self.gate:
                self.gate.wait(5)
            d = os.path.join(lib, kind, "free")
            os.makedirs(d, exist_ok=True)
            f = os.path.join(d, "got.jpg")
            open(f, "wb").write(b"x")
            return f

        self.preview = b"\xff\xd8prev"

        class Op:
            def __init__(o, url):
                self.opened.append(url)

            def __enter__(o):
                return types.SimpleNamespace(headers={"Content-Type": "image/jpeg"}, read=lambda n: self.preview[:n])

            def __exit__(o, *a):
                return False
        api = types.SimpleNamespace(search=search, fetch=fetch, host_ok=free.host_ok)
        self.GET, self.POST, _ = media_routes.make(self.root, os.path.join(self.tmp.name, "c"), None, api, Op)

    def find(self, kind="photos", q="cat"):
        code, out = self.GET["/api/media/free"]({"kind": [kind], "q": [q]})
        self.assertEqual(code, 200)
        return out

    def test_photos_only_no_credit_licences(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("a"), hit("b", "CC BY 4.0"), hit("c", "Public domain"),
                                                          hit("d", "unknown"), hit("e", preview=None)])]
        out = self.find()
        self.assertEqual([h["title"] for h in out["hits"]], ["a", "c", "e"])
        self.assertEqual(sorted(out["hits"][0]), ["author", "has_thumb", "license", "source", "title", "token"])
        self.assertEqual([h["has_thumb"] for h in out["hits"]], [True, True, False])
        self.assertNotIn("http", json.dumps(out))              # no URL ever goes to the browser
        self.assertEqual(self.GET["/api/media/free"]({"kind": ["video"], "q": ["x"]})[0], 400)
        self.sources = [("commons", False, lambda q, k, key: [hit("n%d" % i) for i in range(40)])]
        self.assertEqual(len(self.find()["hits"]), 24)

    def test_client_url_is_ignored_only_token_works(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("a")])]
        t = self.find("broll")["hits"][0]["token"]
        code, out = self.POST["/api/media/free-get"]({"token": t, "url": "https://evil.example/x.mp4", "kind": "music"})
        self.assertEqual(code, 200)
        self.assertEqual(self.fetched, [("https://upload.wikimedia.org/a/a.jpg", "broll", os.path.join(self.root, "library"))])
        self.assertEqual(out, {"path": "library/broll/free/got.jpg", "kind": "video", "license": "CC0"})
        for body in ({"url": "https://upload.wikimedia.org/a/a.jpg"}, {"token": "nope"}, {"token": 5}, {}):
            self.assertEqual(self.POST["/api/media/free-get"](body)[0], 404)
        self.assertEqual(len(self.fetched), 1)
        code, out = self.GET["/api/media/free-thumb"]({"token": [t]})
        self.assertEqual((code, out), (200, (b"\xff\xd8prev", "image/jpeg")))
        self.assertEqual(self.opened, ["https://upload.wikimedia.org/t/a.jpg"])

    def test_expired_token_is_404_with_plain_text(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("a")])]
        t = self.find()["hits"][0]["token"]
        with mock.patch.object(media_routes.time, "time", return_value=time.time() + 3601):
            code, out = self.POST["/api/media/free-get"]({"token": t})
            self.assertEqual((code, out), (404, {"error": "that search result is too old; search again"}))
            self.assertEqual(self.GET["/api/media/free-thumb"]({"token": [t]})[0], 404)
        self.assertEqual(self.fetched, [])

    def test_tokens_capped_at_500(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("n%d" % i) for i in range(24)])]
        first = self.find()["hits"][0]["token"]
        for _ in range(22):
            self.find()
        self.assertEqual(self.POST["/api/media/free-get"]({"token": first})[0], 404)     # oldest dropped

    def test_source_down_gives_note_and_other_hits(self):
        def boom(q, k, key):
            raise OSError("connection refused to secret.host")
        self.sources = [("openverse", False, boom), ("commons", False, lambda q, k, key: [hit("a")])]
        out = self.find()
        self.assertEqual(len(out["hits"]), 1)
        self.assertEqual(out["notes"], ["Openverse did not answer, so it was skipped."])
        self.sources = [("commons", False, boom)]
        out = self.find()
        self.assertEqual(out["hits"], [])
        self.assertEqual(out["notes"], ["Wikimedia Commons did not answer, so it was skipped."])
        self.sources = [("commons", False, lambda q, k, key: [])]
        self.assertEqual(self.find()["notes"], ["Nothing free found for that."])
        self.assertEqual(self.find(q="  ")["notes"], ["Type what to look for."])

    def test_no_key_text_never_in_the_answer(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        with mock.patch.object(free, "SECRETS", d):
            self.sources = [("pexels", True, free._pexels), ("commons", False, lambda q, k, key: [hit("a")])]
            out = self.find("broll")
            self.assertEqual(len(out["hits"]), 1)
            text = json.dumps(out)
            self.assertNotIn(d, text)
            self.assertNotIn("pexels.key", text)
            self.assertNotIn("/portainer", text)
            self.assertEqual(out["notes"], ["Pexels is not set up here yet, so it was skipped."])

    def test_preview_checks(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("a"), hit("b", preview="https://evil.example/p.jpg")])]
        hs = self.find()["hits"]
        self.preview = b"x" * (media_routes.PREVIEW_MAX + 5)
        self.assertEqual(self.GET["/api/media/free-thumb"]({"token": [hs[0]["token"]]})[0], 404)
        self.preview = b"ok"
        self.assertEqual(self.GET["/api/media/free-thumb"]({"token": [hs[1]["token"]]})[0], 404)   # host not allowed
        self.assertEqual(self.opened, ["https://upload.wikimedia.org/t/a.jpg"])      # the evil host was never opened

    def test_second_download_waits_for_none(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("a"), hit("b")])]
        hs = self.find()["hits"]
        self.gate = threading.Event()
        res = []
        th = threading.Thread(target=lambda: res.append(self.POST["/api/media/free-get"]({"token": hs[0]["token"]})))
        th.start()
        for _ in range(100):
            if self.fetched:
                break
            time.sleep(0.02)
        self.assertEqual(self.POST["/api/media/free-get"]({"token": hs[1]["token"]}),
                         (409, {"error": "another download is running"}))
        self.gate.set()
        th.join(5)
        self.assertEqual(res[0][0], 200)
        self.assertEqual(self.POST["/api/media/free-get"]({"token": hs[1]["token"]})[0], 200)

    def test_download_failure_is_plain(self):
        self.sources = [("commons", False, lambda q, k, key: [hit("a")])]
        t = self.find()["hits"][0]["token"]
        self.fail_with = free.FreeError("file over 200 MB")
        self.assertEqual(self.POST["/api/media/free-get"]({"token": t}), (502, {"error": "file over 200 MB"}))
        self.fail_with = RuntimeError("/secret/path exploded")
        self.assertEqual(self.POST["/api/media/free-get"]({"token": t}), (502, {"error": "the download did not work"}))
        self.fail_with = None
        self.assertEqual(self.POST["/api/media/free-get"]({"token": t})[0], 200)       # the lock was released


class Media(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "videos")
        self.cache = os.path.join(self.tmp.name, "cache")
        os.makedirs(self.root)
        self.calls = []

        def run(argv, timeout, stdin=None):
            self.calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, b"\xff\xd8jpg", b"")
        get, post, up = media_routes.make(self.root, self.cache, run)
        app = server.App(tempfile.mkdtemp(), hosts=[HOST], get_routes=get,
                         post_routes=dict(post, **{"/api/echo": lambda b: (200, {"got": b})}), upload_routes=up)
        self.httpd = server.make_server("127.0.0.1", 0, app)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        p = mock.patch.object(mediafs, "KEEP_FREE", 0)
        p.start()
        self.addCleanup(p.stop)

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        h = {"Host": HOST}
        h.update(headers or {})
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        return r.status, r.read(), r

    def get(self, path):
        st, data, r = self.req("GET", path, headers=TRUST)
        return st, data

    UP = dict(TRUST, **{"Content-Type": "application/octet-stream"})

    def test_list_search_need_login(self):
        self.assertEqual(self.req("GET", "/api/media/list")[0], 403)
        self.assertEqual(self.req("GET", "/api/media/thumb?path=a.png")[0], 403)

    def test_thumb_is_cached_by_the_browser_and_busy_is_503(self):
        put(os.path.join(self.root, "a.png"))
        st, data, r = self.req("GET", "/api/media/thumb?path=a.png&v=123", headers=TRUST)
        self.assertEqual((st, r.getheader("Cache-Control")), (200, "private, max-age=86400"))
        self.assertEqual(self.req("GET", "/api/media/list", headers=TRUST)[2].getheader("Cache-Control"), "no-store")
        put(os.path.join(self.root, "b.png"))
        with mock.patch.object(mediafs, "THUMB_WAIT", 0.05), mediafs._thumb_lock:
            st, data, r = self.req("GET", "/api/media/thumb?path=b.png", headers=TRUST)
        self.assertEqual(st, 503)
        self.assertNotIn("max-age", r.getheader("Cache-Control"))
        self.assertEqual(json.loads(data), {"error": "busy, try again"})

    def test_odd_names_through_http(self):
        names = ["a%b #1.png", "c?d.png", "e'f\"g.png", "\U0001f600\uff1ax.png"]
        for n in names:
            put(os.path.join(self.root, "library", "photos", n))
        st, data = self.get("/api/media/list?dir=library/photos&kinds=picture&sort=name")
        self.assertEqual(st, 200)
        files = json.loads(data)["files"]
        self.assertEqual(sorted(f["name"] for f in files), sorted(names))
        for f in files:
            q = urllib.parse.quote(f["path"], safe="")
            st, data = self.get("/api/media/thumb?path=" + q)
            self.assertEqual((st, data), (200, b"\xff\xd8jpg"))
        st, data = self.get("/api/media/search?q=" + urllib.parse.quote("c?d"))
        self.assertEqual([f["name"] for f in json.loads(data)["files"]], ["c?d.png"])
        self.assertEqual(self.get("/api/media/list?dir=..")[0], 404)
        self.assertEqual(self.get("/api/media/list?dir=nope")[0], 404)
        self.assertEqual(self.get("/api/media/thumb?path=..%2Fx.png")[0], 404)

    def test_upload_round_trip_and_name_taken(self):
        name = urllib.parse.quote("Track 1\uff1a Intro.mp3")
        st, data, _ = self.req("POST", "/api/media/upload?kind=music&name=" + name, b"audio!", self.UP)
        self.assertEqual((st, json.loads(data)["path"]), (200, "library/music/Track 1_ Intro.mp3"))
        st, data, _ = self.req("POST", "/api/media/upload?kind=music&name=" + name, b"more", self.UP)
        self.assertEqual(json.loads(data)["name"], "Track 1_ Intro 2.mp3")
        st, data = self.get("/api/media/list?dir=library/music&kinds=audio")
        self.assertEqual(len(json.loads(data)["files"]), 2)

    def test_upload_wrong_type_or_cross_site_refused(self):
        d = os.path.join(self.root, "library", "photos")
        st, data, _ = self.req("POST", "/api/media/upload?kind=picture&name=a.mp3", b"x", self.UP)
        self.assertEqual(st, 400)
        self.assertEqual(self.req("POST", "/api/media/upload?kind=picture&name=a.png", b"x", {"Content-Type": "application/octet-stream"})[0], 403)
        for extra, code in (({"Sec-Fetch-Site": "cross-site"}, 403), ({"Origin": "https://evil.example"}, 403),
                            ({"Host": "evil.example"}, 403), ({"Content-Type": "application/json"}, 415),
                            ({"Content-Type": "text/plain"}, 415)):
            st, data, r = self.req("POST", "/api/media/upload?kind=picture&name=a.png", b"x", dict(self.UP, **extra))
            self.assertEqual(st, code, extra)
            self.assertEqual(r.getheader("Connection"), "close")
        self.assertFalse(os.path.exists(d) and os.listdir(d))

    def test_upload_needs_free_space(self):
        with mock.patch.object(mediafs, "KEEP_FREE", 10 ** 18):
            st, data, r = self.req("POST", "/api/media/upload?kind=picture&name=a.png", b"x" * 100, self.UP)
        self.assertEqual(st, 507)
        self.assertEqual(r.getheader("Connection"), "close")        # the body was not read
        self.assertFalse(os.path.exists(os.path.join(self.root, "library", "photos", "a.png")))

    def raw(self, head, body=b"", then=None):
        s = socket.create_connection(("127.0.0.1", self.port))
        s.settimeout(5)
        s.sendall(head.encode() + body)
        if then:
            then(s)
        chunks = b""
        try:
            while True:
                c = s.recv(65536)
                if not c:
                    break
                chunks += c
        except socket.timeout:
            pass
        s.close()
        return chunks

    def head(self, qs, extra="", cl=None):
        return ("POST /api/media/upload?%s HTTP/1.1\r\nHost: %s\r\nTailscale-User-Login: ed@example.com\r\n"
                "Content-Type: application/octet-stream\r\n%s%s\r\n" % (qs, HOST, ("Content-Length: %s\r\n" % cl) if cl is not None else "", extra))

    def test_upload_missing_or_bad_length_refused(self):
        for cl in (None, "abc", "-5", "1e3", "\u0661\u0662"):
            out = self.raw(self.head("kind=picture&name=a.png", cl=cl))
            self.assertTrue(out.startswith(b"HTTP/1.0 411") or out.startswith(b"HTTP/1.1 411"), (cl, out[:40]))
            self.assertIn(b"Connection: close", out)
        d = os.path.join(self.root, "library", "photos")
        self.assertFalse(os.path.exists(d) and os.listdir(d))

    def test_upload_cut_off_leaves_nothing(self):
        d = os.path.join(self.root, "library", "photos")
        # declares 1000 bytes, sends 10, closes its sending side
        out = self.raw(self.head("kind=picture&name=a.png", cl=1000), b"0123456789", lambda s: s.shutdown(socket.SHUT_WR))
        self.assertIn(b" 400 ", out.split(b"\r\n")[0])
        self.assertEqual(os.listdir(d) if os.path.isdir(d) else [], [])
        # the connection just drops (no reply read)
        s = socket.create_connection(("127.0.0.1", self.port))
        s.sendall(self.head("kind=picture&name=b.png", cl=5000000).encode() + b"x" * 100000)
        time.sleep(0.2)
        s.close()
        for _ in range(50):
            time.sleep(0.1)
            if not os.path.isdir(d) or not [n for n in os.listdir(d)]:
                break
        self.assertEqual(os.listdir(d) if os.path.isdir(d) else [], [])

    def test_json_routes_keep_their_limit(self):
        h = dict(TRUST, **{"Content-Type": "application/json"})
        st, data, _ = self.req("POST", "/api/echo", json.dumps({"a": "x" * 2000000}), h)
        self.assertEqual(st, 400)
        st, data, _ = self.req("POST", "/api/echo", json.dumps({"a": 1}), h)
        self.assertEqual(st, 200)


if __name__ == "__main__":
    unittest.main()
