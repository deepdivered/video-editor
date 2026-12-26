import io, os, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import mediafs

ODD = ["a%b.mp3", "c#d.png", "e?f.jpg", "g'h\"i.mp4", "\U0001f600 x.wav", "Track 1\uff1a Intro.mp3", "caf\u00e9 \u65e5\u672c.flac"]


def put(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "videos")
        os.makedirs(self.root)
        self.cache = os.path.join(self.tmp.name, "cache")
        self.out = os.path.join(self.tmp.name, "outside")
        os.makedirs(self.out)

    def p(self, *a):
        return os.path.join(self.root, *a)


class Paths(Base):
    def test_dotdot_symlink_and_editor_refused(self):
        put(self.p("library", "editor", "work", "x.png"))
        put(self.p("library", "photos", "ok.png"))
        put(os.path.join(self.out, "secret.png"))
        os.symlink(self.out, self.p("library", "photos", "link"))
        os.symlink(os.path.join(self.out, "secret.png"), self.p("library", "photos", "s.png"))
        os.symlink(self.p("library", "editor"), self.p("in"))
        self.assertTrue(mediafs.resolve(self.root, "library/photos/ok.png").endswith("ok.png"))
        for bad in ("..", "../outside/secret.png", "library/../../outside", "/etc/passwd", "library/editor",
                    "library/editor/work/x.png", "library/photos/link/secret.png", "library/photos/s.png",
                    "in/work/x.png", "library/photos/.hidden", "a\0b"):
            with self.assertRaises(ValueError, msg=bad):
                mediafs.resolve(self.root, bad)
        # the listing and search never show them either
        names = [d["name"] for d in mediafs.listing(self.root, "library/photos", None, "name")["folders"]]
        self.assertEqual(names, [])
        files = [f["name"] for f in mediafs.listing(self.root, "library/photos", None, "name")["files"]]
        self.assertEqual(files, ["ok.png"])
        self.assertEqual([f["path"] for f in mediafs.search(self.root, "secret")["files"]], [])
        self.assertEqual([f["path"] for f in mediafs.search(self.root, "x.png")["files"]], [])
        top = mediafs.listing(self.root, "", None, "name")
        self.assertEqual([d["name"] for d in top["folders"]], ["library"])      # "in" leads into editor: hidden
        self.assertEqual([d["name"] for d in mediafs.listing(self.root, "library", None, "name")["folders"]], ["photos"])
        with self.assertRaises(ValueError):
            mediafs.thumb(self.root, "library/photos/s.png", self.cache, run=None)

    def test_listing_hides_dotfiles_licences_and_unlicensed_free(self):
        d = ("library", "music")
        for n in ("a.mp3", ".hid.mp3", "b.mp3.license.json", "c.mp3.part", "d.png.tmp", "e.txt"):
            put(self.p(*d, n))
        put(self.p(*d, "free", "lic.mp3"))
        put(self.p(*d, "free", "lic.mp3.license.json"), b'{"source":"pexels","url":"https://x","license":"CC0","author":"Me"}')
        put(self.p(*d, "free", "nolic.mp3"))
        r = mediafs.listing(self.root, "library/music", None, "name")
        self.assertEqual([f["name"] for f in r["files"]], ["a.mp3"])
        self.assertEqual([x["name"] for x in r["folders"]], ["free"])
        r = mediafs.listing(self.root, "library/music/free", None, "name")
        self.assertEqual([(f["name"], f["license"]["license"], f["license"]["author"]) for f in r["files"]], [("lic.mp3", "CC0", "Me")])
        self.assertIsNone(mediafs.listing(self.root, "library/music", None, "name")["files"][0]["license"])
        self.assertEqual(r["parent"], "library/music")
        self.assertEqual(mediafs.listing(self.root, "", None, "name")["parent"], None)
        self.assertEqual([f["path"] for f in mediafs.search(self.root, "nolic")["files"]], [])
        with self.assertRaises(ValueError):
            mediafs.resolve(self.root, "library/music/free/nolic.mp3")

    def test_hidden_rules_apply_to_the_real_path_and_free_in_any_case(self):
        put(self.p("library", "photos", ".real.png"))
        os.symlink(self.p("library", "photos", ".real.png"), self.p("library", "photos", "shown.png"))
        put(self.p("library", "music", "Free", "x.mp3"))
        os.symlink(self.p("library", "music", "Free", "x.mp3"), self.p("library", "music", "alias.mp3"))
        self.assertEqual(mediafs.listing(self.root, "library/photos", None, "name")["files"], [])
        with self.assertRaises(ValueError):
            mediafs.resolve(self.root, "library/photos/shown.png")
        self.assertEqual(mediafs.search(self.root, "shown")["files"], [])
        self.assertEqual(mediafs.listing(self.root, "library/music", None, "name")["files"], [])    # alias of an unlicensed free file
        self.assertEqual(mediafs.search(self.root, "x.mp3")["files"], [])
        with self.assertRaises(ValueError):
            mediafs.resolve(self.root, "library/music/Free/x.mp3")

    def test_listing_kinds_sort_and_limit(self):
        for i, n in enumerate(("b.png", "a.mp4", "c.mp3")):
            put(self.p(n))
            os.utime(self.p(n), (1000 + i, 1000 + i))
        r = mediafs.listing(self.root, "", ["picture", "video"], "name")
        self.assertEqual([(f["name"], f["kind"]) for f in r["files"]], [("a.mp4", "video"), ("b.png", "picture")])
        self.assertEqual([f["name"] for f in mediafs.listing(self.root, "", None, "new")["files"]], ["c.mp3", "a.mp4", "b.png"])
        r = mediafs.listing(self.root, "", None, "name", limit=2)
        self.assertEqual((len(r["files"]), r.get("more")), (2, True))
        r = mediafs.listing(self.root, "", None, "name", seconds=-1)
        self.assertTrue(r.get("more"))
        self.assertEqual(mediafs.kind_of("X.JPG"), "picture")
        self.assertIsNone(mediafs.kind_of("x.txt"))

    def test_odd_names_round_trip(self):
        for n in ODD:
            put(self.p("library", "music", "a b", n))
        r = mediafs.listing(self.root, "library/music/a b", None, "name")
        self.assertEqual(sorted(f["name"] for f in r["files"]), sorted(ODD))
        for f in r["files"]:
            host = mediafs.resolve(self.root, f["path"])
            self.assertTrue(os.path.isfile(host))
            self.assertEqual(mediafs.container(self.root, host), "/videos/library/music/a b/" + f["name"])
        found = mediafs.search(self.root, "intro track")["files"]
        self.assertEqual([f["name"] for f in found], ["Track 1\uff1a Intro.mp3"])

    def test_search_all_words(self):
        put(self.p("library", "music", "Happy Birthday.mp3"))
        put(self.p("library", "sounds", "happy cheer.wav"))
        put(self.p("in", "birthday photo.JPG"))
        put(self.p("library", "editor", "birthday.png"))
        f = lambda q, k=None: sorted(x["path"] for x in mediafs.search(self.root, q, k)["files"])
        self.assertEqual(f("HAPPY birthday"), ["library/music/Happy Birthday.mp3"])
        self.assertEqual(f("birthday"), ["in/birthday photo.JPG", "library/music/Happy Birthday.mp3"])
        self.assertEqual(f("music birthday"), ["library/music/Happy Birthday.mp3"])      # a folder name counts
        self.assertEqual(f("birthday", ["picture"]), ["in/birthday photo.JPG"])
        self.assertEqual(f("   "), [])
        r = mediafs.search(self.root, "h", limit=1)
        self.assertEqual((len(r["files"]), r.get("more")), (1, True))
        r = mediafs.search(self.root, "h", seconds=-1)
        self.assertTrue(r.get("more"))


class FakeRun:
    def __init__(self, rc=0, out=b"\xff\xd8jpg", dur=b"100.0\n"):
        self.calls, self.rc, self.out, self.dur = [], rc, out, dur

    def __call__(self, argv, timeout, stdin=None):
        self.calls.append((list(argv), timeout))
        self.stdins = getattr(self, "stdins", []) + [stdin]
        if argv[4] == "ffprobe":
            return subprocess.CompletedProcess(argv, 0, self.dur, b"")
        return subprocess.CompletedProcess(argv, self.rc, self.out if self.rc == 0 else b"", b"err")


class Thumbs(Base):
    def test_thumb_cached_until_file_changes(self):
        put(self.p("library", "photos", "-odd #1.png"))
        run = FakeRun()
        a = mediafs.thumb(self.root, "library/photos/-odd #1.png", self.cache, run)
        self.assertTrue(os.path.isfile(a) and a.startswith(self.cache))
        self.assertEqual(open(a, "rb").read(), b"\xff\xd8jpg")
        argv, timeout = run.calls[0]
        self.assertEqual(argv[:3] + argv[4:5], ["timeout", "-k", "2", "ffmpeg"])
        self.assertEqual(argv[3], str(timeout - 5))        # the container kills ffmpeg before the docker client gives up
        self.assertEqual(argv[argv.index("-i") + 1], "pipe:0")      # the content, not the name, decides
        self.assertEqual(run.stdins[0], os.path.realpath(self.p("library", "photos", "-odd #1.png")))
        self.assertNotIn("/videos/library/photos/-odd #1.png", argv)
        self.assertIn("scale=320:-2", argv)
        self.assertTrue(timeout > 0)
        self.assertEqual(mediafs.thumb(self.root, "library/photos/-odd #1.png", self.cache, run), a)
        self.assertEqual(len(run.calls), 1)
        put(self.p("library", "photos", "-odd #1.png"), b"longer content")
        b = mediafs.thumb(self.root, "library/photos/-odd #1.png", self.cache, run)
        self.assertNotEqual(a, b)
        self.assertEqual(len(run.calls), 2)

    def test_video_thumb_at_ten_percent_capped(self):
        put(self.p("v.mp4"))
        run = FakeRun(dur=b"300.0\n")
        mediafs.thumb(self.root, "v.mp4", self.cache, run)
        probe, ff = run.calls
        self.assertEqual(probe[0][4], "ffprobe")
        self.assertEqual(probe[0][:3], ["timeout", "-k", "2"])
        wl = lambda a: a[a.index("-protocol_whitelist") + 1]
        self.assertEqual((wl(probe[0]), wl(ff[0])), ("file", "file"))
        self.assertEqual(ff[0][ff[0].index("-i") + 1], "/videos/v.mp4")
        self.assertEqual(ff[0][ff[0].index("-ss") + 1], "30.00")
        put(self.p("w.mp4"))
        run2 = FakeRun(dur=b"20.0\n")
        mediafs.thumb(self.root, "w.mp4", self.cache, run2)
        self.assertEqual(run2.calls[1][0][run2.calls[1][0].index("-ss") + 1], "2.00")
        put(self.p("z.mp4"))
        run3 = FakeRun(dur=b"1000\n")
        mediafs.thumb(self.root, "z.mp4", self.cache, run3)
        self.assertEqual(run3.calls[1][0][run3.calls[1][0].index("-ss") + 1], "60.00")

    def test_thumb_failure_not_retried_at_once(self):
        put(self.p("bad.png"))
        run = FakeRun(rc=1)
        for _ in range(3):
            with self.assertRaises(mediafs.ThumbError):
                mediafs.thumb(self.root, "bad.png", self.cache, run)
        self.assertEqual(len(run.calls), 1)
        t0 = mediafs.clock()
        with mock.patch.object(mediafs, "clock", return_value=t0 + 3601):
            with self.assertRaises(mediafs.ThumbError):
                mediafs.thumb(self.root, "bad.png", self.cache, run)
        self.assertEqual(len(run.calls), 2)
        def boom(argv, timeout, stdin=None):
            raise subprocess.TimeoutExpired(argv, timeout)
        put(self.p("slow.png"))
        with self.assertRaises(mediafs.ThumbError):
            mediafs.thumb(self.root, "slow.png", self.cache, boom)

    def test_percent_names_are_not_sequences(self):
        for n in ("x%d.png", "a%03d.jpg", "c%s.webp"):
            put(self.p(n))
            run = FakeRun()
            mediafs.thumb(self.root, n, self.cache, run)
            self.assertEqual(run.stdins[-1], os.path.realpath(self.p(n)))
            self.assertIn("pipe:0", run.calls[-1][0])

    def test_busy_thumbs_say_so_and_waiters_are_capped(self):
        put(self.p("a.png"))
        with mock.patch.object(mediafs, "THUMB_WAIT", 0.05):
            with mediafs._thumb_lock:
                with self.assertRaises(mediafs.ThumbBusy):
                    mediafs.thumb(self.root, "a.png", self.cache, FakeRun())
        run = FakeRun()
        mediafs.thumb(self.root, "a.png", self.cache, run)
        self.assertEqual(len(run.calls), 1)
        put(self.p("b.png"))
        with mock.patch.object(mediafs, "MAX_WAITING", 0), mediafs._thumb_lock:
            t0 = time.time()
            with self.assertRaises(mediafs.ThumbBusy):
                mediafs.thumb(self.root, "b.png", self.cache, FakeRun())
            self.assertLess(time.time() - t0, 1)        # no waiting at all
        self.assertEqual(mediafs._waiting, 0)

    def test_audio_and_other_files_have_no_thumb(self):
        put(self.p("a.mp3"))
        put(self.p("t.txt"))
        for n in ("a.mp3", "t.txt", "missing.png"):
            with self.assertRaises(mediafs.ThumbError):
                mediafs.thumb(self.root, n, self.cache, FakeRun())

    def test_clean_cache_removes_old_unused(self):
        put(os.path.join(self.cache, "old.jpg"))
        put(os.path.join(self.cache, "new.jpg"))
        os.utime(os.path.join(self.cache, "old.jpg"), (1000, 1000))
        self.assertEqual(mediafs.clean_cache(self.cache), 1)
        self.assertEqual(os.listdir(self.cache), ["new.jpg"])
        self.assertEqual(mediafs.clean_cache(os.path.join(self.tmp.name, "nope")), 0)


class Stream:
    def __init__(self, data, fail=None):
        self.f, self.fail = io.BytesIO(data), fail

    def read(self, n):
        if self.fail and self.f.tell() >= self.fail:
            raise ConnectionResetError("gone")
        return self.f.read(n)


class Uploads(Base):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(mediafs, "KEEP_FREE", 0)
        p.start()
        self.addCleanup(p.stop)

    def left(self, sub="photos"):
        d = self.p("library", sub)
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def test_upload_never_overwrites(self):
        r = mediafs.upload(self.root, "picture", "pic.png", io.BytesIO(b"one"), 3)
        self.assertEqual((r["name"], r["path"]), ("pic.png", "library/photos/pic.png"))
        r2 = mediafs.upload(self.root, "picture", "pic.png", io.BytesIO(b"two!"), 4)
        r3 = mediafs.upload(self.root, "picture", "pic.png", io.BytesIO(b"three"), 5)
        self.assertEqual((r2["name"], r3["name"]), ("pic 2.png", "pic 3.png"))
        self.assertEqual(self.left(), ["pic 2.png", "pic 3.png", "pic.png"])
        self.assertEqual(open(self.p("library", "photos", "pic.png"), "rb").read(), b"one")
        self.assertEqual(open(self.p("library", "photos", "pic 2.png"), "rb").read(), b"two!")

    def test_upload_cut_off_leaves_nothing(self):
        with self.assertRaises(mediafs.UploadError):
            mediafs.upload(self.root, "picture", "pic.png", io.BytesIO(b"only 9 by"), 100)     # declared more than sent
        with self.assertRaises(mediafs.UploadError):
            mediafs.upload(self.root, "picture", "pic.png", Stream(b"x" * 3000000, fail=2000000), 3000000)   # connection dropped
        self.assertEqual(self.left(), [])

    def test_upload_wrong_type_or_bad_input_refused(self):
        for kind, name in (("picture", "a.mp3"), ("music", "a.png"), ("video", "a.jpg"), ("sound", "a.mp4"),
                           ("nope", "a.png"), ("picture", ""), ("picture", "...png"), ("picture", ".png")):
            with self.assertRaises(mediafs.UploadError, msg=(kind, name)):
                mediafs.upload(self.root, kind, name, io.BytesIO(b"x"), 1)
        for n in (0, -1, None):
            with self.assertRaises(mediafs.UploadError):
                mediafs.upload(self.root, "picture", "a.png", io.BytesIO(b"x"), n)
        self.assertEqual(self.left(), [])

    def test_upload_needs_free_space_and_size_limit(self):
        with mock.patch.object(mediafs, "KEEP_FREE", 10 ** 18):
            with self.assertRaises(mediafs.UploadError) as c:
                mediafs.upload(self.root, "picture", "a.png", io.BytesIO(b"x"), 1)
            self.assertEqual(c.exception.code, 507)
        with mock.patch.object(mediafs, "MAX_UPLOAD", 10):
            with self.assertRaises(mediafs.UploadError) as c:
                mediafs.upload(self.root, "picture", "a.png", io.BytesIO(b"x" * 11), 11)
            self.assertEqual(c.exception.code, 413)
        self.assertEqual(self.left(), [])

    def test_listing_says_which_upload_folders_the_app_can_write_to(self):
        os.makedirs(self.p("library", "music"))
        os.chmod(self.p("library", "music"), 0o500)
        self.addCleanup(os.chmod, self.p("library", "music"), 0o700)
        if os.access(self.p("library", "music"), os.W_OK):
            self.skipTest("running as a user that ignores permissions")
        up = mediafs.listing(self.root, "library", None)["upload"]
        self.assertEqual(up["music"], False)
        self.assertEqual((up["picture"], up["video"], up["sound"]), (True, True, True))     # not made yet: the library folder above is writable

    def test_old_unfinished_uploads_are_cleaned_at_start_and_nothing_else(self):
        for sub in ("photos", "broll", "sounds", "music"):
            put(self.p("library", sub, ".a.png.0123abcd.part"))
            put(self.p("library", sub, ".keep.me.part"))                # not the app's own pattern
            put(self.p("library", sub, "real.png"))
        put(self.p("library", "photos", ".b.png.89abcdef.part"))
        put(self.p("library", "photos", ".c.png.0123abcd.part.bak"))
        now = time.time()
        os.utime(self.p("library", "photos", ".b.png.89abcdef.part"), (now - 100, now - 100))             # fresh: upload may still be running
        for sub in ("photos", "broll", "sounds", "music"):
            os.utime(self.p("library", sub, ".a.png.0123abcd.part"), (now - 90000, now - 90000))
            os.utime(self.p("library", sub, ".keep.me.part"), (now - 90000, now - 90000))
        self.assertEqual(mediafs.clean_parts(self.root, now=now), 4)
        self.assertEqual(sorted(os.listdir(self.p("library", "photos"))), [".b.png.89abcdef.part", ".c.png.0123abcd.part.bak", ".keep.me.part", "real.png"])
        self.assertFalse(os.path.exists(self.p("library", "music", ".a.png.0123abcd.part")))
        self.assertEqual(mediafs.clean_parts(os.path.join(self.root, "nothing"), now=now), 0)

    def test_upload_folder_not_writable(self):
        os.makedirs(self.p("library", "music"))
        os.chmod(self.p("library", "music"), 0o500)
        self.addCleanup(os.chmod, self.p("library", "music"), 0o700)
        if os.access(self.p("library", "music"), os.W_OK):
            self.skipTest("running as a user that ignores permissions")
        with self.assertRaises(mediafs.UploadError) as c:
            mediafs.upload(self.root, "music", "a.mp3", io.BytesIO(b"x"), 1)
        self.assertEqual((c.exception.code, str(c.exception)), (403, "this folder is not writable for the app"))

    def test_upload_into_symlinked_folder_out_of_root_refused(self):
        os.makedirs(self.p("library"))
        os.symlink(self.out, self.p("library", "photos"))
        with self.assertRaises(mediafs.UploadError) as c:
            mediafs.upload(self.root, "picture", "a.png", io.BytesIO(b"x"), 1)
        self.assertEqual(c.exception.code, 403)
        self.assertEqual(os.listdir(self.out), [])

    def test_at_most_two_uploads_at_once(self):
        gate, started = threading.Event(), threading.Semaphore(0)

        class Slow:
            def read(s, n):
                started.release()
                gate.wait(5)
                return b""
        errs = []

        def go(i):
            try:
                mediafs.upload(self.root, "picture", "s%d.png" % i, Slow(), 10)
            except mediafs.UploadError as e:
                errs.append(e.code)
        ts = [threading.Thread(target=go, args=(i,)) for i in range(2)]
        for t in ts:
            t.start()
        started.acquire(timeout=5)
        started.acquire(timeout=5)
        with self.assertRaises(mediafs.UploadError) as c:
            mediafs.upload(self.root, "picture", "third.png", io.BytesIO(b"x"), 1)
        self.assertEqual(c.exception.code, 503)
        gate.set()
        for t in ts:
            t.join(5)
        mediafs.upload(self.root, "picture", "third.png", io.BytesIO(b"x"), 1)       # slots are free again
        self.assertEqual(mediafs._active, {})

    def test_free_space_counts_what_running_uploads_still_need(self):
        gate, started = threading.Event(), threading.Event()

        class Slow:
            def read(s, n):
                started.set()
                gate.wait(5)
                return b""
        with mock.patch.object(mediafs.shutil, "disk_usage", lambda p: mock.Mock(free=100)):
            t = threading.Thread(target=lambda: self.assertRaises(mediafs.UploadError, mediafs.upload, self.root,
                                                                  "picture", "a.png", Slow(), 80))
            t.start()
            started.wait(5)
            with self.assertRaises(mediafs.UploadError) as c:
                mediafs.upload(self.root, "picture", "b.png", io.BytesIO(b"x" * 50), 50)    # 100 - 80 left < 50
            self.assertEqual(c.exception.code, 507)
            gate.set()
            t.join(5)
            mediafs.upload(self.root, "picture", "b.png", io.BytesIO(b"x" * 50), 50)

    def test_a_crawling_upload_is_dropped(self):
        now = [0.0]

        class Crawl:
            def read(s, n):
                now[0] += 30.0          # 30 s per chunk of 1 KB: far under 20 KB/s
                return b"x" * 1024
        with mock.patch.object(mediafs, "mono", lambda: now[0]):
            with self.assertRaises(mediafs.UploadError) as c:
                mediafs.upload(self.root, "picture", "slow.png", Crawl(), 10 ** 6)
        self.assertEqual(c.exception.code, 408)
        self.assertEqual(self.left(), [])
        now[0] = 0.0

        class Fine:
            def __init__(s):
                s.left = 5 << 20

            def read(s, n):
                now[0] += 1.0           # 1 MB a second
                n = min(n, s.left)
                s.left -= n
                return b"x" * n
        with mock.patch.object(mediafs, "mono", lambda: now[0]):
            mediafs.upload(self.root, "picture", "fast.png", Fine(), 5 << 20)

    def test_name_cleaning_keeps_letters_of_any_language(self):
        c = mediafs.clean_name
        self.assertEqual(c("caf\u00e9 \u65e5\u672c \u0431\u0443.PNG"), "caf\u00e9 \u65e5\u672c \u0431\u0443.png")
        self.assertEqual(c("../../etc/a?b#c%d.mp3"), "a_b_c_d.mp3")
        self.assertEqual(c("C:\\x\\my song\uff1a1.mp3"), "my song_1.mp3")
        self.assertEqual(c(".hidden.png"), "hidden.png")
        self.assertEqual(c("  pic.png "), "pic.png")
        self.assertEqual(c("pic .PNG. "), "pic.png")
        self.assertEqual(c("\U0001f600 hi.png"), "hi.png")
        self.assertTrue(len(c("a" * 400 + ".png").encode()) < 200)
        r = mediafs.upload(self.root, "music", "Track 1\uff1a Intro.mp3", io.BytesIO(b"x"), 1)
        self.assertEqual(r["name"], "Track 1_ Intro.mp3")


if __name__ == "__main__":
    unittest.main()
