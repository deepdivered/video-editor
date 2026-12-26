import http.client, json, os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import server

HOST = "youtube.test.ts.net"


class Srv(unittest.TestCase):
    def setUp(self):
        self.static = tempfile.mkdtemp()
        open(os.path.join(self.static, "lab.html"), "w").write("<h1>lab</h1>")
        app = server.App(self.static, hosts=[HOST],
                         get_routes={"/api/ping": lambda q: (200, {"pong": q.get("x", [""])[0]})},
                         post_routes={"/api/echo": lambda body: (200, {"got": body})})
        self.httpd = server.make_server("127.0.0.1", 0, app)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        h = {"Host": HOST}
        h.update(headers or {})
        c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
        r = c.getresponse()
        data = r.read()
        return r.status, data

    TRUST = {"Tailscale-User-Login": "ed@example.com", "Content-Type": "application/json"}

    def test_health_is_open(self):
        self.assertEqual(self.req("GET", "/health")[0], 200)

    def test_page_is_served(self):
        st, data = self.req("GET", "/lab")
        self.assertEqual((st, data), (200, b"<h1>lab</h1>"))

    def test_unknown_path_is_404(self):
        self.assertEqual(self.req("GET", "/nope")[0], 404)

    def test_api_get_needs_trusted_login_header(self):
        self.assertEqual(self.req("GET", "/api/ping?x=1")[0], 403)
        st, data = self.req("GET", "/api/ping?x=1", headers=self.TRUST)
        self.assertEqual((st, json.loads(data)), (200, {"pong": "1"}))

    def test_post_without_trusted_header_is_403(self):
        self.assertEqual(self.req("POST", "/api/echo", {"a": 1}, {"Content-Type": "application/json"})[0], 403)

    def test_post_with_bad_host_cross_site_or_non_json_is_refused(self):
        self.assertEqual(self.req("POST", "/api/echo", {"a": 1}, dict(self.TRUST, Host="evil.example"))[0], 403)
        self.assertEqual(self.req("POST", "/api/echo", {"a": 1}, dict(self.TRUST, **{"Sec-Fetch-Site": "cross-site"}))[0], 403)
        self.assertEqual(self.req("POST", "/api/echo", {"a": 1}, dict(self.TRUST, Origin="https://evil.example"))[0], 403)
        self.assertEqual(self.req("POST", "/api/echo", {"a": 1}, dict(self.TRUST, **{"Content-Type": "text/plain"}))[0], 415)

    def test_post_trusted_runs_the_route(self):
        st, data = self.req("POST", "/api/echo", {"a": 1}, self.TRUST)
        self.assertEqual((st, json.loads(data)), (200, {"got": {"a": 1}}))

    def test_static_cannot_escape_the_folder(self):
        self.assertEqual(self.req("GET", "/../server.py")[0], 404)
        self.assertEqual(self.req("GET", "/%2e%2e/server.py")[0], 404)


class FileStream(unittest.TestCase):
    DATA = b"0123456789abcdef"
    TRUST = Srv.TRUST
    req = Srv.req

    def tearDown(self):
        self.httpd.shutdown()

    def setUp(self):
        self.static = tempfile.mkdtemp()
        open(os.path.join(self.static, "edit.html"), "w").write("<h1>edit</h1>")
        self.vid = os.path.join(self.static, "v.bin")
        open(self.vid, "wb").write(self.DATA)
        app = server.App(self.static, hosts=[HOST],
                         get_routes={"/api/vid": lambda q: (200, ("file", self.vid, "video/mp4"))})
        self.httpd = server.make_server("127.0.0.1", 0, app)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def get(self, rng=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port)
        h = dict(self.TRUST)
        if rng:
            h["Range"] = rng
        c.request("GET", "/api/vid", headers=dict(h, Host=HOST))
        r = c.getresponse()
        return r, r.read()

    def test_file_payload_full(self):
        r, body = self.get()
        self.assertEqual((r.status, body), (200, self.DATA))
        self.assertEqual(r.getheader("Accept-Ranges"), "bytes")
        self.assertEqual(r.getheader("Content-Type"), "video/mp4")

    def test_file_payload_range(self):
        r, body = self.get("bytes=2-5")
        self.assertEqual((r.status, body), (206, self.DATA[2:6]))
        self.assertEqual(r.getheader("Content-Range"), "bytes 2-5/16")
        self.assertEqual(r.getheader("Content-Length"), "4")

    def test_file_payload_is_nosniff(self):
        r, _ = self.get()
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")

    def test_file_payload_open_range(self):
        r, body = self.get("bytes=3-")
        self.assertEqual((r.status, body), (206, self.DATA[3:]))
        self.assertEqual(r.getheader("Content-Range"), "bytes 3-15/16")

    def test_suffix_range_and_end_past_size(self):
        r, body = self.get("bytes=-4")
        self.assertEqual((r.status, body), (206, self.DATA[-4:]))
        r, body = self.get("bytes=10-999")
        self.assertEqual((r.status, body), (206, self.DATA[10:]))
        self.assertEqual(r.getheader("Content-Range"), "bytes 10-15/16")

    def test_bad_range_is_416(self):
        for rng in ("bytes=99-", "bytes=5-2", "bytes=abc", "items=0-1", "bytes=0-1,3-4"):
            r, body = self.get(rng)
            self.assertEqual(r.status, 416, rng)
            self.assertEqual(r.getheader("Content-Range"), "bytes */16")

    def test_missing_file_is_404(self):
        os.unlink(self.vid)
        self.assertEqual(self.get()[0].status, 404)

    def test_edit_page_is_served(self):
        st, data = self.req("GET", "/edit")
        self.assertEqual((st, data), (200, b"<h1>edit</h1>"))

    def test_missing_editor_assets_are_404_not_a_crash(self):
        for p in ("/edit.js", "/edit.css", "/timeline.js"):
            self.assertEqual(self.req("GET", p)[0], 404, p)


class Wiring(unittest.TestCase):
    def test_app_serves_the_lab_and_the_prerun_routes(self):
        app = server.build_app(["h"])
        for p in ("/", "/yt", "/api/lab/frame", "/api/lab/auto", "/api/lab/look", "/manifest.json",
                  "/api/edit/state", "/api/edit/video", "/api/edit/media",
                  "/api/media/list", "/api/media/search", "/api/media/thumb", "/api/media/free", "/api/media/free-thumb"):
            self.assertIn(p, app.get_routes, p)
        for p in ("/api/lab/save", "/api/yt/start", "/api/yt/continue", "/api/yt/retry", "/api/yt/preset",
                  "/api/edit/ops", "/api/edit/preview", "/api/edit/render"):
            self.assertIn(p, app.post_routes, p)
        self.assertIn("/api/media/free-get", app.post_routes)
        self.assertIn("/api/media/upload", app.upload_routes)
        self.assertNotIn("/api/media/upload", app.post_routes)

    def test_overlay_js_is_a_page_file(self):
        self.assertEqual(server.PAGES.get("/overlay.js"), "overlay.js")
        self.assertTrue(os.path.isfile(os.path.join(server.HERE, "overlay.js")))

    def test_boxes_js_is_a_page_file(self):
        self.assertEqual(server.PAGES.get("/boxes.js"), "boxes.js")
        self.assertTrue(os.path.isfile(os.path.join(server.HERE, "boxes.js")))


if __name__ == "__main__":
    unittest.main()
