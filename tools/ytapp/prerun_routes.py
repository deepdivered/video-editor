"""The YouTube pre-run page inside the YouTube app (moved from tools/marker/yt_pages.py; the page itself is
tools/youtube/prerun.py).  GET /  and /yt  the page, /yt/script-template.txt, /manifest.json, /yt-icon-192.png, /yt-icon-512.png;
POST /api/yt/quick  Quick edit {name} -> a new edit with nothing switched on, /api/yt/start  Go {slug, title, script, options, preset} -> yt_start queued, /api/yt/continue {slug},
/api/yt/retry {slug}, /api/yt/preset {name, preset} (or {name, delete: true}).  make(proj, lib) -> (GET, POST) route tables."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from youtube import prerun, presets, steps, ytjobs  # noqa: E402

HTML = "text/html; charset=utf-8"


def _file(name):
    with open(os.path.join(os.path.dirname(prerun.__file__), name), "rb") as f:
        return f.read()


def make(proj, lib, drop=None):
    drop = drop or os.environ.get("YTAPP_YT_IN") or steps.YT_IN

    def page(q):
        html = prerun.page(prerun.yt_projects(proj), presets.load(proj), prerun.last_preset(proj), prerun.library(lib), app=True,
                           recs=prerun.recordings(drop))
        return 200, (html.encode(), HTML)

    def file(name, ctype):
        return lambda q: (200, (_file(name), ctype))

    def guarded(fn):
        """The shared error mapping of the old routes: job refusals keep their code, bad input 400, disk trouble 500."""
        def run(body):
            try:
                out = fn(body)
                return 200, dict(out, ok=True)
            except ytjobs.JobRefused as e:
                return e.code, {"error": str(e)}
            except ValueError as e:
                return 400, {"error": str(e)}
            except OSError:
                return 500, {"error": "could not save"}
        return run

    def known(body, what):
        try:
            ytjobs._yt(proj, body.get("slug"))
            return None
        except (ValueError, OSError):
            return 404, {"error": what}

    def start(body):
        try:
            prerun.edit._dir(proj, body.get("slug"))
            ytjobs._yt(proj, body.get("slug"))
        except (ValueError, OSError):
            return 404, {"error": "no such recording"}
        return guarded(lambda b: {"slug": prerun.go(proj, lib, b)})(body)

    def cont(body):
        return known(body, "no such video") or guarded(lambda b: {"request": ytjobs.queue_continue(proj, b["slug"])})(body)

    def retry(body):
        return known(body, "no such video") or guarded(lambda b: {"request": ytjobs.retry(proj, b["slug"])})(body)

    get = {"/": page, "/yt": page,
           "/yt/script-template.txt": lambda q: (200, (prerun.template_text().encode(), "text/plain; charset=utf-8")),
           "/manifest.json": file("yt-manifest.json", "application/manifest+json"),
           "/yt-icon-192.png": file("yt-icon-192.png", "image/png"),
           "/yt-icon-512.png": file("yt-icon-512.png", "image/png")}
    post = {"/api/yt/quick": guarded(lambda b: {"slug": prerun.quick(proj, drop, b)}), "/api/yt/start": start, "/api/yt/continue": cont, "/api/yt/retry": retry,
            "/api/yt/preset": guarded(lambda b: {"name": prerun.save_preset(proj, lib, b)})}
    return get, post
