"""The videotools tools: thin wrappers over ytcli's own cmd_* functions (no new behaviour).
The movie_* tools call the same marker functions the Mark tool server (tools/marker/server.py) calls.

Every tool returns plain text (job_status: JSON text). A failure comes back as "error: ..." or
"refused: ..." (ytcli's own job refusals, e.g. render with open asks), never a traceback.
Roots default to what ytcli uses and are overridable (VT_ROOT, VT_DROP, VT_LIBRARY) so tests use a scratch dir.
"""
import argparse
import io
import json
import urllib.parse
import os
import sys
import tempfile

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.join(_TOOLS, 'marker'), _TOOLS):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import editorconf                            # noqa: E402
from youtube import edit, steps, ytcli, ytjobs   # noqa: E402
import projects                             # noqa: E402
import server as marker_server                  # noqa: E402  (the Mark tool server module: movies(), start_clean(), ...)
from jobrun import approval                     # noqa: E402

from . import deletes, more                 # noqa: E402


LOG_TAIL = 8
MARK_MODES = {'C': 'cut', 'M': 'mute', 'B': 'blur', 'P': 'pan'}


def _clock(t):
    return ytcli._mmss(t) if isinstance(t, (int, float)) and not isinstance(t, bool) else '?'


def _names(rows):
    return [os.path.basename(r.get('file') or r.get('name') or '') for r in rows or []
            if isinstance(r, dict) and (r.get('file') or r.get('name'))]


def _body_text(body):
    """A RenderRefused body {error, blockers?, rev?} as one readable line."""
    body = body if isinstance(body, dict) else {}
    out = str(body.get('error') or 'refused')
    if body.get('rev') is not None:
        out += ' (current rev %s)' % body['rev']
    for b in body.get('blockers') or []:
        out += '; %s at %s' % (b.get('why'), _clock(b.get('t')))
    return out


def _clean_marks(marks):
    """Validate Claude's new marks; returns clean dicts or raises ValueError (nothing is written)."""
    if isinstance(marks, str):
        marks = json.loads(marks)
    if not isinstance(marks, list) or not marks:
        raise ValueError('marks must be a non-empty list')
    if len(marks) > 200:
        raise ValueError('at most 200 marks at a time')
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float('inf')
    out = []
    for i, m in enumerate(marks, 1):
        if not isinstance(m, dict):
            raise ValueError('mark %d is not an object' % i)
        if m.get('mode') not in MARK_MODES:
            raise ValueError('mark %d: mode must be C (cut), M (mute), B (blur) or P (pan)' % i)
        if not (num(m.get('start')) and num(m.get('end')) and 0 <= m['start'] < m['end']):
            raise ValueError('mark %d: start and end must be numbers with 0 <= start < end' % i)
        c = {'mode': m['mode'], 'start': m['start'], 'end': m['end']}
        for k in ('reason', 'note'):
            if k in m and m[k] is not None:
                if not isinstance(m[k], str) or len(m[k]) > 300:
                    raise ValueError('mark %d: %s must be text under 300 characters' % (i, k))
                c[k] = m[k]
        if 'unsure' in m:
            if type(m['unsure']) is not bool:
                raise ValueError('mark %d: unsure must be true or false' % i)
            c['unsure'] = m['unsure']
        if m['mode'] in 'BP':
            c.update(more.shape_fields(m, 'mark %d' % i))
        out.append(c)
    return out


WATCH_BASE = editorconf.base_url(8798) + '/watch/'   # lanshow player (tailnet only)
VIDEO_EXTS = ('.mp4', '.m4v', '.webm', '.mov')                       # what lanshow streams
CONTAINER_OUT = '/videos/out'


class Config:
    def __init__(self, root, drop, library, movies=None, videos=None):
        self.root, self.drop, self.library = root, drop, library
        self.movies = movies or marker_server.VID + '/in/movies'
        # lanshow's player folders (keep in step with lanshow/serve.py VIDEOS)
        self.videos = videos or {'': marker_server.VID + '/out',
                                 'work': editorconf.WORK,
                                 'tmp': editorconf.TOOLS_CONFIG + '/tmp'}

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        return cls(env.get('VT_ROOT') or ytcli.default_root(),
                   env.get('VT_DROP') or steps.YT_IN,
                   env.get('VT_LIBRARY') or steps.LIB_HOST,
                   env.get('VT_MOVIES') or None)


def _meminfo():
    want = {'MemTotal': 'ram_total_mb', 'MemAvailable': 'ram_available_mb',
            'SwapTotal': 'swap_total_mb', 'SwapFree': 'swap_free_mb'}
    out = {}
    try:
        with open('/proc/meminfo') as f:
            for ln in f:
                k, _, v = ln.partition(':')
                if k in want:
                    out[want[k]] = int(v.split()[0]) // 1024
    except (OSError, ValueError):
        pass
    if 'swap_total_mb' in out and 'swap_free_mb' in out:
        out['swap_used_mb'] = out['swap_total_mb'] - out['swap_free_mb']
    return out


def _requests(d):
    try:
        return sorted(n for n in os.listdir(d) if n.endswith('.json') and os.path.isfile(os.path.join(d, n)))
    except OSError:
        return []


class Tools(more.More):
    def __init__(self, cfg=None):
        self.cfg = cfg or Config.from_env()

    # -- plumbing ---------------------------------------------------------------------------------------
    def _run(self, fn, **kw):
        a = argparse.Namespace(root=self.cfg.root, drop=self.cfg.drop, library=self.cfg.library, **kw)
        out = io.StringIO()
        try:
            fn(a, out)
        except ytjobs.JobRefused as e:
            return 'refused: %s' % e
        except FileNotFoundError:
            return 'error: no such project or file'
        except (ValueError, OSError, KeyError, TypeError) as e:
            return 'error: %s' % e
        except Exception as e:      # never a traceback, never a path from a stack
            return 'error: unexpected %s' % type(e).__name__
        return out.getvalue()

    @staticmethod
    def _params(p):
        if p is None or p == '':
            return None
        return p if isinstance(p, str) else json.dumps(p)

    # -- YouTube editor ---------------------------------------------------------------------------------
    def yt_list(self):
        """List YouTube projects: slug, title, state (tab separated; waiting first)."""
        return self._run(ytcli.cmd_list)

    def yt_show(self, slug: str):
        """Show a project: options, transcript lines with every word's index, items, chat notes."""
        return self._run(ytcli.cmd_show, slug=slug)

    def yt_start(self, file: str, preset: str = None, title: str = None, script: str = None):
        """Start a recording from the youtube drop folder (a file name there). Uses the preset, else the last one."""
        if not isinstance(file, str) or not file.strip():
            return 'error: file is needed'
        if not os.path.isabs(file) and ('/' in file.rstrip('/') or file.strip('/') in ('.', '..')):
            return 'error: give the recording name in the youtube drop folder'
        tmp = None
        try:
            sf = None
            if script is not None and script.strip():
                with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8') as f:
                    f.write(script)
                    tmp = sf = f.name
            return self._run(ytcli.cmd_start, file=file, preset=preset or None, title=title or None,
                             script_file=sf)
        finally:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def _timed(self, slug, params, start_time, end_time):
        """(start_word, end_word, params) for exact times: the words they touch, plus the times themselves."""
        p = json.loads(params) if isinstance(params, str) and params else dict(params or {})
        if not isinstance(p, dict):
            raise ValueError('params must be a JSON object')
        if 'file' in p:
            p['file'] = more.lib_path(p['file'])
        if start_time in (None, '') and end_time in (None, ''):
            return None, None, p or None
        if start_time in (None, '') or end_time in (None, ''):
            raise ValueError('give both start_time and end_time')
        ed = edit.load(self.cfg.root, slug)
        t0, t1 = more.seconds(start_time), more.seconds(end_time)
        if not 0 <= t0 < t1 <= steps.duration(ed) + 0.05:
            raise ValueError('the times must be in order and inside the recording')
        a, b = more.words_at(ed.get('words') or [], t0, t1)
        return a, b, dict(p, t0=t0, t1=min(t1, steps.duration(ed)))

    def yt_add(self, slug: str, kind: str, start_word: int = None, end_word: int = None, params: dict | str | None = None,
               start_time: str = None, end_time: str = None):
        """Add an item (kind: cut mute picture text broll sound music intro outro), as Ed's, on words start_word..end_word, or at exact
        times of the recording: start_time and end_time (seconds or m:ss, fractions allowed). params: text, file (a path from files),
        box {x, y, w, h} as fractions, vol."""
        def go():
            a, b, p = self._timed(slug, params, start_time, end_time)
            if a is None and (start_word is None or end_word is None):
                raise ValueError('give start_word and end_word, or start_time and end_time')
            return self._run(ytcli.cmd_add, slug=slug, kind=kind, start_word=str(start_word if a is None else a),
                             end_word=str(end_word if b is None else b), params=self._params(p))
        return self._tracked(slug, 'added %s' % kind, lambda: self._safe(go))

    def yt_notes(self, slug: str, text: str):
        """Add a line to the project's chat notes (read by the next pass)."""
        return self._tracked(slug, 'a chat note', lambda: self._run(ytcli.cmd_notes, slug=slug, text=text))

    def yt_set(self, slug: str, item: int, params: dict | str | None = None, start_word: int = None,
               end_word: int = None, file: str = None, start_time: str = None, end_time: str = None):
        """Ed's answer for item N (1-based as yt_show numbers them): merge params, move it to other words or to exact times of the
        recording (start_time and end_time, seconds or m:ss), or set a library file (a path from files)."""
        def go():
            a, b, p = self._timed(slug, params, start_time, end_time)
            a, b = (start_word, end_word) if a is None else (a, b)
            return self._run(ytcli.cmd_set, slug=slug, item=str(item), params=self._params(p),
                             start_word=None if a is None else str(a), end_word=None if b is None else str(b),
                             file=more.lib_path(file) or None)
        return self._tracked(slug, 'changed item %s' % item, lambda: self._safe(go))

    def yt_drop(self, slug: str, item: int):
        """Delete item N (1-based); never re-added."""
        return self._tracked(slug, 'dropped item %s' % item, lambda: self._run(ytcli.cmd_drop, slug=slug, item=str(item)))

    def yt_cover(self, slug: str, file: str = None, time: str = None, remove: bool = False):
        """The video's cover image, built into the mp4 by the full render (never shown while it plays) and saved as a jpg beside it.
        file: any picture in the videos folder, e.g. library/photos/a.png; it need NOT be in the video. time: a frame of the
        recording instead (seconds or m:ss). remove: no cover image. Only slug: says what is set. Ed can also upload one on the
        editor page (Cover image button)."""
        return self._tracked(slug, 'the cover image', lambda: self._run(
            ytcli.cmd_cover, slug=slug, file=file or None, time=None if time in (None, '') else str(time), none=bool(remove)))

    def yt_continue(self, slug: str):
        """After the chat: codes, media, first pass, preview."""
        return self._run(ytcli.cmd_continue, slug=slug)

    def yt_preview(self, slug: str):
        """A fresh preview after set / drop (no render)."""
        return self._run(ytcli.cmd_preview, slug=slug)

    def yt_process_notes(self, slug: str):
        """The notes pass: Claude works through Ed's new notes in the editor (changes the edit, answers on each note). Refused when no note is new."""
        return self._run(ytcli.cmd_process, slug=slug)

    def yt_retry(self, slug: str):
        """Run a stopped ('needs you') job again from where it stopped."""
        return self._run(ytcli.cmd_retry, slug=slug)

    def yt_render(self, slug: str):
        """Full render. Only when Ed said so in chat. Refused while items still ask."""
        return self._run(ytcli.cmd_render, slug=slug)

    def job_status(self):
        """Runner busy/idle, queued/waiting/failed requests, RAM and swap."""
        q = os.path.join(self.cfg.root, 'queue')
        queued = _requests(q)
        waiting = _requests(os.path.join(q, 'waiting'))
        failed = _requests(os.path.join(q, 'failed'))
        busy = []
        try:
            for n in sorted(os.listdir(self.cfg.root)):
                try:
                    P = projects.load(self.cfg.root, n)
                except (ValueError, OSError):
                    continue
                st = (P.get('job') or {}).get('state') if isinstance(P, dict) else None
                if st in projects.BUSY_STATES:
                    busy.append({'slug': n, 'state': st})
        except OSError:
            pass
        return json.dumps({'runner': 'busy' if queued else 'idle', 'queued': queued, 'waiting_for_ed': waiting,
                           'failed': failed[-10:], 'busy_projects': busy, 'memory': _meminfo()}, indent=1)

    def video_link(self, file: str):
        """Ed's Tailscale player link for a video: a file in videos/out (name, drafts/<name>, /videos/out/... or
        the host path) or in the editor work / hal9000-ops tmp folder. Give Ed this link to watch a preview or a
        finished render in his phone browser."""
        f = (file or '').strip()
        if f.startswith(CONTAINER_OUT + '/'):
            f = os.path.join(self.cfg.videos[''], f[len(CONTAINER_OUT) + 1:])
        cands = []
        if os.path.isabs(f):
            for name, base in self.cfg.videos.items():
                b = os.path.realpath(base)
                r = os.path.realpath(f)
                if r.startswith(b + os.sep):
                    cands.append((name, os.path.relpath(r, b)))
        else:
            cands.append(('', f))
        for name, rel in sorted(cands, key=lambda c: c[0] == ''):     # a named folder first ('' holds none of them)
            base = os.path.realpath(self.cfg.videos[name])
            real = os.path.realpath(os.path.join(base, rel))
            if (real.startswith(base + os.sep) and os.path.isfile(real)
                    and os.path.splitext(real)[1].lower() in VIDEO_EXTS):
                url = (name + '/' if name else '') + os.path.relpath(real, base)
                return WATCH_BASE + urllib.parse.quote(url, safe='/')
        return 'no playable video %r in videos/out, the editor work folder or hal9000-ops/tmp' % file

    # -- movie clean edits (the Mark tool's work): the same marker functions /api/* call -------------------
    def _movie(self, fn):
        """Run fn(); the Mark tool's refusals and errors come back as readable text, never a traceback."""
        try:
            return fn()
        except projects.RenderRefused as e:          # also JobRefused (same class)
            return 'refused: ' + _body_text(e.body)
        except projects.RetryRefused as e:
            return 'refused: %s' % e
        except FileNotFoundError:
            return 'error: no such project'
        except (ValueError, OSError, KeyError, TypeError) as e:
            return 'error: %s' % e
        except Exception as e:
            return 'error: unexpected %s' % type(e).__name__

    def _movie_proj(self, slug):
        if not isinstance(slug, str) or not slug:
            raise ValueError('slug is needed')
        P = projects.load(self.cfg.root, slug)
        if not isinstance(P, dict) or P.get('kind') == 'youtube':
            raise ValueError('not a movie project (YouTube videos use the yt_ tools)')
        return P

    def movie_files(self):
        """The movies in videos/in/movies that a clean job can start on (mp4, mkv, m4v), one per line."""
        names = marker_server.movies(self.cfg.movies)
        return '\n'.join(names) if names else 'no movies in videos/in/movies'

    def movie_list(self):
        """Movie projects (not YouTube): slug, title, job state, step, number of Needs lines (tab separated)."""
        def go():
            rows = []
            for r in projects.list_projects(self.cfg.root):
                job = (projects.load(self.cfg.root, r['slug']).get('job') or {})
                rows.append('%s\t%s\t%s\t%s\t%d needs' % (r['slug'], r['title'], r['state'], job.get('step') or '-',
                                                         len(job.get('needs') or [])))
            return '\n'.join(rows) if rows else 'no movie projects'
        return self._movie(go)

    def movie_show(self, slug: str):
        """A movie project: job state, step, Needs lines, log tail, marks (id, kind, start-end, label, by),
        verdict count, drafts and renders, gallery link."""
        def go():
            P = self._movie_proj(slug)
            job = projects.job_view(self.cfg.root, slug, P.get('job'))
            o = ['%s  "%s"  rev %s' % (slug, P.get('title'), P.get('rev', 0)),
                 'state: %s%s' % (job.get('state'), ' (stale: nothing queued)' if job.get('stale') else ''),
                 'step: %s' % (job.get('step') or '-')]
            needs = [n for n in job.get('needs') or [] if isinstance(n, str)]
            o.append('needs: %s' % ('none' if not needs else ''))
            o += ['  - %s' % n for n in needs]
            log = [x for x in job.get('log') or [] if isinstance(x, str)][-LOG_TAIL:]
            if log:
                o.append('log (last %d):' % len(log))
                o += ['  %s' % x for x in log]
            marks = [m for m in P.get('marks') or [] if isinstance(m, dict)]
            o.append('marks: %d' % len(marks))
            for m in marks:
                label = m.get('reason') or m.get('note') or ''
                o.append('  %s %s %s-%s %s by %s%s' % (m.get('id'), m.get('mode'), _clock(m.get('start')),
                                                       _clock(m.get('end')), label, m.get('by') or 'ed',
                                                       ' [%s]' % m['status'] if m.get('status') else ''))
            o.append('verdicts: %d' % len(projects._verdicts(P)))
            o.append('drafts: %s' % (', '.join(_names(P.get('drafts'))) or 'none'))
            o.append('renders: %s' % (', '.join(_names(P.get('renders'))) or 'none'))
            g = job.get('gallery')
            if isinstance(g, dict) and g.get('url'):
                o.append('gallery: %s (%s)' % (g['url'], g.get('kind') or 'gallery'))
            return '\n'.join(o)
        return self._movie(go)

    def movie_start(self, movie: str, mode: str = 'normal', filters: dict | str | None = None):
        """Start a clean job on a movie from movie_files. mode: normal (stops for Ed's review), quick, or lucky
        (decides and renders itself). filters: the profile (JSON); default is the saved profile."""
        def go():
            if not isinstance(movie, str) or movie not in marker_server.movies(self.cfg.movies):
                return 'refused: unknown movie'
            if filters is None or filters == '':
                prof = projects.load_profile(self.cfg.root)
            else:
                prof = json.loads(filters) if isinstance(filters, str) else filters
            prof = marker_server._profile_ok(prof, self.cfg.library)
            if type(mode) is not str or mode not in marker_server.MODES:
                return 'refused: mode must be normal, quick or lucky'
            try:
                slug = marker_server.start_clean(self.cfg.root, movie, prof, mode)
            except marker_server.QueueFailed:
                return 'error: could not queue job'
            return 'started %s (mode %s)' % (slug, mode)
        return self._movie(go)

    def movie_notes(self, slug: str):
        """Send Ed's open notes to the job (the Mark tool's Send notes)."""
        def go():
            self._movie_proj(slug)
            snap = projects.queue_notes(self.cfg.root, slug)
            return 'queued notes for %s: %d open mark(s), request %s' % (slug, len(snap['snapshot']),
                                                                        snap['request'])
        return self._movie(go)

    def movie_add_marks(self, slug: str, marks: list):
        """Add Claude's marks to a movie project (by claude; Ed's marks are never changed). Each mark:
        {mode, start, end (seconds in the film), reason?, note?, unsure?}. mode C cut, M mute; B blur with box {x, y, w, h} (left, top,
        width, height as fractions of the picture) or path [{t, x, y, w, h}, ...] when it moves, shape oval or rect; P pan with pan
        {keep: up, down, left or right (the side that stays in view), line: 0..1 (where the unwanted part begins), centre: 0..1}. You
        cannot see the film here: take positions from Ed, or let him draw them in the Mark tool. Refused while a job is running."""
        def go():
            P = self._movie_proj(slug)
            new = _clean_marks(marks)
            job = P.get('job') or {}
            if job.get('state') in projects.BUSY_STATES and not projects.stale_busy(self.cfg.root, slug, job):
                return 'refused: a job is running; try again when it is done'
            # merge_claude_marks replaces Claude's untouched open marks with the list it is given, so the
            # ones already there are passed back unchanged
            have = [m for m in P.get('marks') or [] if isinstance(m, dict) and m.get('by') == 'claude'
                    and not m.get('touched') and m.get('status', 'open') in ('open', 'missing')]
            ids = []
            rev = projects.merge_claude_marks(self.cfg.root, slug, have + new, ids)
            self._marks_changed(slug, 'added %d mark(s)' % len(new), P.get('marks') or [], P.get('rev', 0), rev)
            return 'added %d mark(s) to %s: %s' % (len(new), slug, ', '.join(ids[len(have):]))
        return self._movie(go)

    def movie_gallery(self, slug: str, mark: str = None):
        """Queue a review gallery of the cut edges (or of one cut: mark = its id). Link shows in movie_show."""
        def go():
            self._movie_proj(slug)
            name = projects.queue_gallery(self.cfg.root, slug, mark=mark or None, render_button=False)
            return 'queued gallery for %s, request %s' % (slug, name)
        return self._movie(go)

    def movie_render(self, slug: str, rev: int = None):
        """Approve and render. Only when Ed said so in chat (or the job is lucky). rev defaults to the current
        marks rev; refused with the blockers while anything stops it."""
        def go():
            P = self._movie_proj(slug)
            r = P.get('rev', 0) if rev is None else rev
            if type(r) is not int:
                return 'refused: rev must be a whole number'
            name = projects.queue_render(self.cfg.root, slug, r, approval.blockers)
            return 'queued render for %s (rev %d), request %s' % (slug, r, name)
        return self._movie(go)

    def movie_retry(self, slug: str):
        """Run a stopped ('needs you') movie job again."""
        def go():
            self._movie_proj(slug)
            return 'queued retry for %s, request %s' % (slug, projects.retry_request(self.cfg.root, slug))
        return self._movie(go)

    # -- deletes (the only thing that needs Ed's tap) ---------------------------------------------------
    def yt_delete_project(self, slug: str, request_id: str = ''):
        """Delete a YouTube project folder. First call: asks Ed to Confirm; call again with request_id."""
        return deletes.project_tool(self.cfg, slug, request_id)

    def delete_file(self, path: str, request_id: str = ''):
        """Delete one file in videos/in/youtube or library broll/music/sounds. First call: asks Ed to Confirm;
        call again with request_id."""
        return deletes.file_tool(self.cfg, path, request_id)


TOOL_NAMES = ('yt_list', 'yt_show', 'yt_start', 'yt_add', 'yt_notes', 'yt_set', 'yt_drop', 'yt_cover', 'yt_continue',
              'yt_process_notes', 'yt_preview', 'yt_retry', 'yt_render', 'job_status', 'yt_delete_project', 'delete_file',
              'movie_files', 'movie_list', 'movie_show', 'movie_start', 'movie_notes', 'movie_add_marks',
              'movie_gallery', 'movie_render', 'movie_retry', 'video_link') + more.TOOL_NAMES
