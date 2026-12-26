# YouTube pre-run page routes for the mark tool server (server.py keeps only the routing).
#   GET  /yt                        the pre-run page (read-only)
#   GET  /yt/script-template.txt    the script template download (read-only)
#   GET  /yt-icon-192.png, -512     the YouTube app's icons
#   On the host youtube.<tailnet>.ts.net (the YouTube app's own Tailscale name) "/" is the pre-run page and
#   /manifest.json the YouTube app's; every other host keeps the mark tool there. /yt works on all hosts.
#   POST /api/yt/start              Go: {slug, title, script, options, preset} -> yt_start queued
#   POST /api/yt/continue           Continue without me: {slug} -> yt_continue queued
#   POST /api/yt/retry              ↻ Retry (a "needs you" video): {slug} -> its failed request queued again
#   POST /api/yt/preset             Update / Save as new: {name, preset} ; Delete: {name, delete: true}
# server.py routes these paths (YT_GET / YT_POST) and checks trusted() and csrf_error() before any POST
# reaches post().
import json
import os
from youtube import prerun, presets, ytjobs


APP_PATHS = ('/', '/manifest.json')   # on the YouTube app's own host these are the YouTube app's
FILES = {'/yt-icon-192.png': 'image/png', '/yt-icon-512.png': 'image/png'}


def app_host(h):
    """The request came in on the YouTube app's Tailscale name (youtube.<tailnet>.ts.net)."""
    return (h.headers.get('Host') or '').strip().lower().startswith('youtube.')


def _file(name):
    with open(os.path.join(os.path.dirname(prerun.__file__), name), 'rb') as f:
        return f.read()


def get(h, path, proj, lib):
    app = app_host(h)
    if path in ('/yt', '/'):
        page = prerun.page(prerun.yt_projects(proj), presets.load(proj), prerun.last_preset(proj),
                           prerun.library(lib), app=app)
        return h.send(200, page.encode(), 'text/html; charset=utf-8', {'Cache-Control': 'no-store'})
    if path == '/manifest.json':
        return h.send(200, _file('yt-manifest.json'), 'application/manifest+json')
    if path in FILES:
        return h.send(200, _file(path[1:]), FILES[path])
    return h.send(200, prerun.template_text().encode(), 'text/plain; charset=utf-8',
                  {'Content-Disposition': 'attachment; filename="script-template.txt"'})


def post(h, path, body, proj, lib):
    ok = lambda o: h.send(200, json.dumps(dict(o, ok=True)).encode())   # noqa: E731
    err = lambda code, m: h.send(code, json.dumps({'error': m}).encode())   # noqa: E731
    if not isinstance(body, dict):
        return err(400, 'bad body')
    try:
        if path == '/api/yt/start':
            try:
                prerun.edit._dir(proj, body.get('slug'))
                ytjobs._yt(proj, body.get('slug'))
            except (ValueError, OSError):
                return err(404, 'no such recording')
            return ok({'slug': prerun.go(proj, lib, body)})
        if path == '/api/yt/continue':
            try:
                ytjobs._yt(proj, body.get('slug'))
            except (ValueError, OSError):
                return err(404, 'no such video')
            return ok({'request': ytjobs.queue_continue(proj, body['slug'])})
        if path == '/api/yt/retry':
            try:
                ytjobs._yt(proj, body.get('slug'))
            except (ValueError, OSError):
                return err(404, 'no such video')
            return ok({'request': ytjobs.retry(proj, body['slug'])})
        return ok({'name': prerun.save_preset(proj, lib, body)})
    except ytjobs.JobRefused as e:
        return err(e.code, str(e))
    except ValueError as e:
        return err(400, str(e))
    except OSError:
        return err(500, 'could not save')
