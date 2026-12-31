"""More videotools tools (Ed, 2026-12-27: "add all missing"): what until now only worked on the pages.

files / free_find / free_get / upload_link       his pictures, clips and sounds (ytapp's own file browser rules)
yt_embed_cover                                   a cover into a finished video, nothing else (youtube/embed_cover.py)
yt_recordings / yt_presets                       what can be started, and with what
yt_undo / movie_undo                             takes back the chat's own last change (never someone else's: the rev must fit)
yt_look                                          Color Lab, through ytapp/labcli.py in the look-lab Python
movie_change_mark / movie_delete_mark            and the blur / pan shapes for movie_add_marks
quick_edit / quick_join / quick_sound / quick_clean / quick_status   single tasks on a finished video, no project (quick_job.py, youtube/quick.py)
sound_split                                      voice / music / effects of one stretch, in the background
Mixed into tools.Tools; every tool returns plain text."""
import datetime
import fcntl
import importlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time as clock
import urllib.parse

import projects
from jobrun import guard, pan
from youtube import edit, grade, presets, prerun, quick, steps, watch_in, ytcli, ytjobs

KIND_WORDS = {'picture': 'picture', 'pictures': 'picture', 'photo': 'picture', 'photos': 'picture', 'image': 'picture',
              'video': 'video', 'videos': 'video', 'clip': 'video', 'clips': 'video', 'broll': 'video',
              'audio': 'audio', 'sound': 'audio', 'sounds': 'audio', 'music': 'audio'}
FILES_MAX = 60
UNDO_FILE, UNDO_MAX = 'chat-undo.json', 20
UNDO_KEYS = ('items', 'deleted', 'cover', 'chat_notes', 'graded')
KEEP = {'up': 'u', 'above': 'u', 'down': 'd', 'below': 'd', 'left': 'l', 'right': 'r'}
SPLIT_MAX = 600                 # seconds of sound at once (about 8 minutes of work per minute)
SPLIT_DIR = 'sounds/split'
LAB_TIMEOUT = 240
QUICK_WAIT = 40                 # seconds a quick job is waited for before the chat is told to ask later
EMBED_WAIT, EMBED_TIMEOUT = 45, 1800      # answer in this chat call, else in the next one; a copy never needs half an hour


def num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def seconds(v):
    return float(v) if num(v) and v >= 0 else ytcli._seconds(v)


def lib_path(f):
    """'library/photos/a.png' (as `files` prints it) -> the container path the editor uses; anything else unchanged."""
    return '/videos/' + f if isinstance(f, str) and f.startswith('library/') else f


def words_at(words, t0, t1):
    """The first and last word touching t0..t1, else the word nearest to its middle."""
    if not words:
        raise ValueError('this video has no transcript yet')
    hit = [i for i, w in enumerate(words) if w['t0'] < t1 and w['t1'] > t0]
    if hit:
        return hit[0], hit[-1]
    mid = (t0 + t1) / 2.0
    i = min(range(len(words)), key=lambda k: abs((words[k]['t0'] + words[k]['t1']) / 2.0 - mid))
    return i, i


# ---- movie shapes: what a chat gives -> the Mark tool's own points ----
def _frac(d, k, what, lo=0.0):
    v = d.get(k)
    if not num(v) or not lo <= v <= 1:
        raise ValueError('%s: %s must be a fraction of the picture, %g to 1' % (what, k, lo))
    return round(float(v), 4)


def blur_points(m, what):
    """box {x, y, w, h} (left, top, width, height as fractions) or path [{t, x, y, w, h}, ...] when it moves."""
    path = m.get('path') if m.get('path') is not None else [dict(m['box'], t=m['start'])] if isinstance(m.get('box'), dict) else None
    if not isinstance(path, list) or not path or len(path) > 200:
        raise ValueError('%s: a blur needs box {x, y, w, h} or path [{t, x, y, w, h}, ...]' % what)
    out = []
    for q in path:
        if not isinstance(q, dict) or not num(q.get('t')) or not m['start'] - 0.05 <= q['t'] <= m['end'] + 0.05:
            raise ValueError('%s: each path point needs t inside the mark' % what)
        x, y, w, h = _frac(q, 'x', what), _frac(q, 'y', what), _frac(q, 'w', what, 0.01), _frac(q, 'h', what, 0.01)
        if x + w > 1.001 or y + h > 1.001:
            raise ValueError('%s: the box goes outside the picture' % what)
        out.append({'t': float(q['t']), 'x': round(x + w / 2, 4), 'y': round(y + h / 2, 4), 'w': w, 'h': h, 'a': 0, 'id': 0})
    return sorted(out, key=lambda q: q['t'])


def pan_points(m, what):
    """pan {keep: up|down|left|right, line: 0..1, centre?: 0..1}: the picture beyond the line is panned out of view."""
    p = m.get('pan')
    if not isinstance(p, dict) or p.get('keep') not in KEEP:
        raise ValueError('%s: a pan needs pan {keep: up, down, left or right, line: 0..1, centre: 0..1}' % what)
    d, line = KEEP[p['keep']], _frac(p, 'line', what)
    c = _frac(p, 'centre', what) if p.get('centre') is not None else None
    q = {'t': float(m['start']), 'dir': d}
    if d in 'ud':
        q.update(x=0.5, y=line, fx=c if c is not None else 0.5, fy=round(line / 2 if d == 'u' else (1 + line) / 2, 4))
    else:
        q.update(x=line, y=0.5, fx=round(line / 2 if d == 'l' else (1 + line) / 2, 4), fy=c if c is not None else 0.5)
    size = pan.pan_size({'pts': [q]})
    if size is None or (line if d in 'ul' else 1 - line) < 0.25:
        raise ValueError('%s: too little of the picture is left on that side (at least a quarter); cut it instead' % what)
    return [q]


def shape_fields(m, what):
    """The pts (and shape) of a B or P mark from a chat's box / path / pan."""
    if m['mode'] == 'P':
        return {'pts': pan_points(m, what)}
    s = m.get('shape', 'oval')
    if s not in ('oval', 'rect'):
        raise ValueError('%s: shape must be oval or rect' % what)
    return {'pts': blur_points(m, what), 'shape': s}


class More:
    # -- files ------------------------------------------------------------------------------------------
    @property
    def _videos(self):
        return os.path.dirname(self.cfg.library.rstrip('/'))

    def _media(self):
        """ytapp's media routes on this library (search tokens live in this process)."""
        if getattr(self, '_routes', None) is None:
            fs, mr = importlib.import_module('ytapp.mediafs'), importlib.import_module('ytapp.media_routes')
            self._fs, self._routes = fs, mr.make(self._videos)
        return self._fs, self._routes

    def _safe(self, fn):
        try:
            return fn()
        except ytjobs.JobRefused as e:
            return 'refused: %s' % e
        except FileNotFoundError:
            return 'error: no such project or file'
        except (ValueError, OSError, KeyError, TypeError) as e:
            return 'error: %s' % e
        except Exception as e:
            return 'error: unexpected %s' % type(e).__name__

    def files(self, kind: str = '', search: str = '', folder: str = ''):
        """Ed's own media files, newest first. kind: picture, video, music or sound (default all). search: words in the name or
        folder, looks everywhere in his videos. folder: e.g. library/photos (default: the folder for that kind). Use the printed
        path with yt_cover, yt_set or yt_add (params file)."""
        def go():
            k = (kind or '').strip().lower()
            if k and k not in KIND_WORDS:
                raise ValueError('kind must be picture, video, music or sound')
            kinds = [KIND_WORDS[k]] if k else None
            fs, _ = self._media()
            if (search or '').strip():
                got = fs.search(self._videos, search, kinds)
                got['files'].sort(key=lambda f: -f['mtime'])
            else:
                d = (folder or '').strip().strip('/') or {'picture': 'library/photos', 'video': 'library/broll', '': 'library'}.get(
                    kinds[0] if kinds else '', 'library/sounds' if k.startswith('sound') else 'library/music')
                got = fs.listing(self._videos, d, kinds)
            out = ['folder: %s' % x['dir'] for x in got.get('folders') or []]
            out += ['%s\t%s\t%s\t%s' % (f['path'], f['kind'], _size(f['size']), _day(f['mtime'])) for f in got['files'][:FILES_MAX]]
            if got.get('more') or len(got['files']) > FILES_MAX:
                out.append('(more files than shown: use search or a folder)')
            return '\n'.join(out) or ('nothing found' if (search or '').strip() else 'nothing in %s; try search' % got.get('dir'))
        return self._safe(go)

    def free_find(self, kind: str, query: str):
        """Free, no-credit media from the web. kind: photos, broll, music or sounds. Shows hits with a token; Ed sees them as pictures
        on the editor page (Find free). Then free_get saves one."""
        def go():
            code, r = self._media()[1][0]['/api/media/free']({'kind': [(kind or '').strip().lower()], 'q': [query or '']})
            if code != 200:
                return 'error: %s' % r['error']
            return '\n'.join(['%s\t%s\t%s\t%s\t%s' % (h['token'], h['title'] or '(no title)', h['source'], h['license'], h['author'])
                              for h in r['hits']] + r['notes']) or 'nothing found'
        return self._safe(go)

    def free_get(self, token: str):
        """Save one free_find hit into Ed's library (with its licence note) and print its path. Tokens last an hour."""
        def go():
            code, r = self._media()[1][1]['/api/media/free-get']({'token': token})
            return 'error: %s' % r['error'] if code != 200 else 'saved %s (%s, %s)' % (r['path'], r['kind'], r['license'])
        return self._safe(go)

    def upload_link(self, kind: str = 'picture'):
        """A link where Ed picks a file on his phone and uploads it to his library (a file attached to the chat cannot be sent from
        here). kind: picture, video, music or sound. Afterwards call files to find it."""
        k = (kind or 'picture').strip().lower()
        if k not in KIND_WORDS:
            return 'error: kind must be picture, video, music or sound'
        w = 'sound' if k.startswith('sound') else 'music' if KIND_WORDS[k] == 'audio' else KIND_WORDS[k]
        return '%s/upload?kind=%s' % ((os.environ.get('YT_EDITOR_BASE') or ytcli.EDITOR_BASE).rstrip('/'), w)

    # -- single tasks -----------------------------------------------------------------------------------------
    def _pick(self, f, kind, what):
        """The container path of a file a chat names: a name in videos/in/youtube, or a path under videos."""
        fs, _ = self._media()
        f = (f or '').strip()
        f = f[len('/videos/'):] if f.startswith('/videos/') else f
        if kind in ('video', 'video or sound') and '/' not in f:
            f = 'in/youtube/' + f
        real = fs.resolve(self._videos, f) if f else ''
        if not os.path.isfile(real) or fs.kind_of(real) not in (('video', 'audio') if kind == 'video or sound' else (kind,)):
            raise ValueError('%s is not a %s in the videos folder: %s' % (what, kind, f or '(empty)'))
        return fs.container(self._videos, real)

    @property
    def _quick(self):
        return os.path.join(os.path.dirname(self.cfg.root.rstrip('/')), 'quick')

    def _quick_free(self):
        """None, or why no quick job can start now."""
        os.makedirs(self._quick, exist_ok=True)
        with open(os.path.join(self._quick, '.lock'), 'a') as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return 'another quick job is running'
        busy = guard.heavy_busy()
        return 'a heavy job is running (%s)' % busy if busy else None if guard.ram_ok(3) else 'not enough free memory right now'

    def _quick_new(self, spec):
        jid = datetime.datetime.now().strftime('%m%d-%H%M%S') + '-' + os.urandom(2).hex()
        d = os.path.join(self._quick, jid)
        os.makedirs(d)
        return d, dict(spec, id=jid)

    def _quick_start(self, d, spec):
        edit._atomic_write(os.path.join(d, 'spec.json'), spec)
        with open(os.path.join(d, 'log.txt'), 'w') as log:
            subprocess.Popen(['nice', '-n', '19', sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'quick_job.py'), d],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        end = clock.monotonic() + QUICK_WAIT
        while clock.monotonic() < end:
            clock.sleep(0.5)
            if self._quick_state(d)[0] in ('done', 'failed'):
                break
        else:
            return 'started: "%s". It is still working; quick_status tells when it is done' % spec['name']
        return self._quick_text(d)

    def _quick_state(self, d):
        try:
            with open(os.path.join(d, 'state.json'), encoding='utf-8') as f:
                s = json.load(f)
            return s['state'], s['text']
        except (OSError, ValueError, KeyError):
            return 'starting', ''

    def _quick_text(self, d):
        state, text = self._quick_state(d)
        if state == 'failed':
            return 'refused: %s' % text
        if state != 'done':
            return state
        r = json.loads(text)
        out = 'saved %s (%s long)' % (r['file'], ytcli._mmss(r['dur']))
        if r['picture'] != 'none':
            out += '; picture %s' % r['picture']
        if r['joins']:
            out += '\ncheck the joins at %s' % ', '.join(ytcli._mmss(t) for t in r['joins'][:20])
        return out + ('\nwatch: %s' % self.video_link(r['file']) if r['file'].endswith('.mp4') else '')

    def quick_edit(self, file: str, cut: list | str | None = None, keep: list | str | None = None, mute: list | str | None = None,
                   look: dict | list | str | None = None, auto_look: str = '', look_time: str = '', volume: bool = False,
                   intro: str = '', outro: str = '', cover: str = ''):
        """Do only the named task(s) to a video: no project, no preset, nothing else changes. file: a name from yt_recordings or a path
        like out/a.mp4. cut: pieces to take out; keep: the only pieces to keep (not both); mute: pieces to silence; each "12:05-12:40" or
        a list of them, times of THIS file. look: Color Lab bars {"brightness": 10, "warmth": 5, ...} (-100..100: brightness, contrast,
        gamma, saturation, warmth, tint, highlights, shadows; also sharpness, definition), or a list with one per window, left to right.
        auto_look: autoadjust or autolevels, fitted at look_time. volume: true brings the sound to YouTube's level. intro, outro: a video
        path; cover: a picture path. All in one go saves the picture only once or not at all. The original stays; a new "<name> - edited.mp4"
        lands in videos/out. Give Ed the watch link and the join times."""
        def go():
            src = self._pick(file, 'video', 'file')
            i = self._quick_probe(src)
            if keep not in (None, '', []) and cut not in (None, '', []):
                raise ValueError('give cut or keep, not both')
            spec = {'do': 'edit', 'src': src, 'video': src, 'name': os.path.splitext(os.path.basename(src))[0] + ' - edited',
                    'cuts': spans_of(cut, i['dur'], 'cut'), 'mutes': spans_of(mute, i['dur'], 'mute'), 'volume': bool(volume)}
            kept = spans_of(keep, i['dur'], 'keep')
            if kept:
                spec['cuts'] = quick.cuts_from_keep(kept, i['dur'])
            for k, v, kind in (('intro', intro, 'video'), ('outro', outro, 'video'), ('cover', cover, 'picture')):
                if (v or '').strip():
                    spec[k] = self._pick(v, kind, k)
            looked = look not in (None, '', {}, []) or bool(auto_look)
            if not looked and not any(spec.get(k) for k in ('cuts', 'mutes', 'volume', 'intro', 'outro', 'cover')):
                raise ValueError('say what to do: cut, keep, mute, look, volume, intro, outro or cover')
            if (looked or spec['cuts'] or spec.get('intro') or spec.get('outro')) and i.get('transfer') in quick.HDR:
                raise ValueError('that is an HDR video; its colours would be lost when the picture is saved again')
            sides = look_sides(look) if looked else None
            why = self._quick_free()
            if why:
                return 'refused: %s; try again when it is done' % why
            d, spec = self._quick_new(spec)
            if looked:
                stand = 'src' + os.path.splitext(src)[1].lower()
                os.symlink(src, os.path.join(d, stand))              # Color Lab looks for its video in the project's own folder
                edit._atomic_write(os.path.join(d, 'edit.json'), {'title': spec['name'], 'source': '', 'joined': '/work/quick/%s/%s' % (spec['id'], stand),
                                                                   'options': {}, 'words': [], 'src': {'duration': i['dur']}})
                t = seconds(look_time) if str(look_time or '').strip() else min(5.0, i['dur'] / 2)
                self._labcli('save', {'slug': spec['id'], 't': t, 'sides': sides, 'auto': auto_look or None}, self._quick)
            return self._quick_start(d, spec)
        return self._safe(go)

    def quick_join(self, files: list | str):
        """Join two or more videos into one, in this order: names from yt_recordings or paths. The same kind of files are joined without a
        change; others get the first one's size. Saves "<first name> - joined.mp4" in videos/out."""
        def go():
            fs = json.loads(files) if isinstance(files, str) and files.strip().startswith('[') else files
            if not isinstance(fs, list) or not 2 <= len(fs) <= 20:
                raise ValueError('give a list of 2 to 20 videos')
            got = [self._pick(f, 'video', 'file %d' % (k + 1)) for k, f in enumerate(fs)]
            why = self._quick_free()
            if why:
                return 'refused: %s; try again when it is done' % why
            return self._quick_start(*self._quick_new({'do': 'join', 'files': got, 'name': os.path.splitext(os.path.basename(got[0]))[0] + ' - joined'}))
        return self._safe(go)

    def quick_sound(self, file: str, piece: str = ''):
        """Save a video's sound as an mp3 in videos/out; piece: only that part, like "1:00-2:30"."""
        def go():
            src = self._pick(file, 'video or sound', 'file')
            sp = spans_of(piece, self._quick_probe(src)['dur'], 'piece')
            if len(sp) > 1:
                raise ValueError('give one piece')
            why = self._quick_free()
            if why:
                return 'refused: %s; try again when it is done' % why
            return self._quick_start(*self._quick_new({'do': 'sound', 'src': src, 'span': sp[0] if sp else None,
                                                       'name': os.path.splitext(os.path.basename(src))[0] + ' - sound'}))
        return self._safe(go)

    def quick_clean(self, file: str, strength: str = 'strong', piece: str = ''):
        """Clean the voices in a video (DeepFilterNet): takes out buzz, hiss and room noise under the speech, makes voices clearer and
        brings the sound to YouTube's level; the picture is copied. strength: light, strong, or dry (also turns down the echo between
        words). For speech, not music: it removes music too. piece: only that part, like "1:00-2:30", as a short test to listen to before
        a long video is done. The original stays; saves "<name> - clean.mp4" in videos/out. Give Ed the watch link."""
        def go():
            how = (strength or 'strong').strip().lower()
            if how not in quick.CLEAN:
                raise ValueError('strength is light, strong or dry')
            src = self._pick(file, 'video', 'file')
            sp = spans_of(piece, self._quick_probe(src)['dur'], 'piece')
            if len(sp) > 1:
                raise ValueError('give one piece')
            why = self._quick_free()
            if why:
                return 'refused: %s; try again when it is done' % why
            return self._quick_start(*self._quick_new({'do': 'clean', 'src': src, 'span': sp[0] if sp else None, 'strength': how,
                                                       'name': os.path.splitext(os.path.basename(src))[0] + (' - clean test' if sp else ' - clean')}))
        return self._safe(go)

    def quick_status(self):
        """The last quick jobs (quick_edit, quick_join, quick_sound, quick_clean), newest first: working, saved where, or why not."""
        def go():
            try:
                names = sorted((n for n in os.listdir(self._quick) if not n.startswith('.')), reverse=True)[:6]
            except OSError:
                names = []
            with open(os.path.join(self._quick, '.lock'), 'a') if names else open(os.devnull) as f:
                try:
                    if names:
                        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    idle = True
                except OSError:
                    idle = False
            out = []
            for n in names:
                d = os.path.join(self._quick, n)
                try:
                    with open(os.path.join(d, 'spec.json'), encoding='utf-8') as f:
                        what = json.load(f)['name']
                except (OSError, ValueError, KeyError):
                    continue
                t = self._quick_text(d)
                out.append('%s: %s' % (what, 'stopped early (a restart?); start it again' if idle and t in ('running', 'starting') else t))
            return '\n'.join(out) or 'no quick jobs yet'
        return self._safe(go)

    def _quick_probe(self, path):
        r = _container_run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path], 70)
        if r.returncode != 0:
            raise ValueError('that file cannot be read')
        d = json.loads(r.stdout)
        v = next((s for s in d.get('streams') or [] if s.get('codec_type') == 'video'), {})
        return {'dur': float((d.get('format') or {}).get('duration') or 0), 'transfer': v.get('color_transfer')}

    # -- cover only -----------------------------------------------------------------------------------------
    def yt_embed_cover(self, file: str, cover: str):
        """Put a cover image into a video and change nothing else: no project, no editing, no intro or outro, picture and sound copied as
        they are. file: a name from yt_recordings, or a path like in/youtube/a.mp4 or out/b.mp4. cover: a picture path from files.
        Saves a new "<name> - with cover.mp4" and the cover as a jpg in videos/out; the original stays as it is. Takes seconds to a
        few minutes; if it says it is still working, call it again with the same two values for the result."""
        def go():
            v, c = self._pick(file, 'video', 'file'), self._pick(cover, 'picture', 'cover')
            jobs = self.__dict__.setdefault('_embeds', {})
            lock = self.__dict__.setdefault('_embed_lock', threading.Lock())
            with lock:
                j = jobs.get((v, c))
                if j is None:
                    if any(not x['done'].is_set() for x in jobs.values()):
                        return 'refused: another cover is being put in right now; try again in a minute'
                    j = jobs[(v, c)] = {'done': threading.Event(), 'out': 'error: it stopped'}
                    threading.Thread(target=self._embed, args=(v, c, j), daemon=True).start()
            if not j['done'].wait(EMBED_WAIT):
                return 'still working on it; call yt_embed_cover again with the same file and cover in a minute'
            with lock:
                jobs.pop((v, c), None)           # told: the next call makes a new one
            return j['out']
        return self._safe(go)

    def _embed(self, v, c, j):
        try:
            r = _container_run(['python3', '/work/tools/youtube/embed_cover.py', v, c, '/videos/out'], EMBED_TIMEOUT)
            lines = [x for x in (r.stdout or '').splitlines() if x.strip()]
            if r.returncode == 0 and lines:
                j['out'] = 'saved %s\nand the cover as %s\nwatch: %s' % (lines[-1], lines[-1][:-4] + '.jpg', self.video_link(lines[-1]))
            else:
                j['out'] = 'refused: %s' % (((r.stderr or '').strip().splitlines() or ['it did not work'])[-1])
        except subprocess.TimeoutExpired:
            j['out'] = 'error: it took too long and was stopped'
        except Exception as e:
            j['out'] = 'error: unexpected %s' % type(e).__name__
        finally:
            j['done'].set()

    # -- starting a video ---------------------------------------------------------------------------------
    def yt_recordings(self):
        """The recordings in the youtube drop folder, newest first: name, size, date, and whether a video was started from it."""
        def go():
            have = {}
            for p in prerun.yt_projects(self.cfg.root):
                try:
                    src = edit.load(self.cfg.root, p['slug']).get('source')
                except (ValueError, OSError):
                    continue
                if p['state'] != 'new':
                    have[os.path.basename(str(src))] = '%s (%s)' % (p['slug'], p['state'])
            rows = []
            for n in watch_in.entries(self.cfg.drop) or {}:
                st = os.stat(os.path.join(self.cfg.drop, n))
                rows.append((-st.st_mtime, '%s\t%s\t%s\t%s' % (n, 'folder' if os.path.isdir(os.path.join(self.cfg.drop, n)) else _size(st.st_size),
                                                               _day(st.st_mtime), 'started: ' + have[n] if n in have else 'not started')))
            return '\n'.join(r for _, r in sorted(rows)) or 'no recordings in videos/in/youtube'
        return self._safe(go)

    def yt_presets(self):
        """Ed's saved presets for yt_start (name, what is switched on) and which one was used last."""
        def go():
            last, out = prerun.last_preset(self.cfg.root), []
            for name, p in sorted(presets.load(self.cfg.root).items()):
                o = (p or {}).get('options') or {}
                on = ['%s' % k if v is True else '%s=%s' % (k, v) for k, v in sorted(o.items()) if v and v != 'off' and not isinstance(v, dict)]
                out.append('%s%s\t%s' % (name, ' (last used)' if name == last else '', ', '.join(on) or 'nothing switched on'))
            return '\n'.join(out) or 'no presets saved; yt_start uses the usual defaults'
        return self._safe(go)

    # -- undo -----------------------------------------------------------------------------------------------
    def _undo_path(self, slug):
        return os.path.join(edit._dir(self.cfg.root, slug), UNDO_FILE)

    def _undo_list(self, slug):
        try:
            with open(self._undo_path(slug), encoding='utf-8') as f:
                d = json.load(f)
            return d if isinstance(d, list) else []
        except (OSError, ValueError):
            return []

    def _look_text(self, slug):
        try:
            with open(os.path.join(edit._dir(self.cfg.root, slug), 'look.json'), encoding='utf-8') as f:
                return f.read()
        except (OSError, ValueError):
            return None

    def _push(self, slug, entry):
        edit._atomic_write(self._undo_path(slug), (self._undo_list(slug) + [entry])[-UNDO_MAX:])

    def _tracked(self, slug, what, call):
        """Run a change of a YouTube video and remember how it was, when this call alone made the change."""
        try:
            before, look = edit.load(self.cfg.root, slug), self._look_text(slug)
        except (ValueError, OSError):
            return call()
        out = call()
        try:
            rev, now = edit.load(self.cfg.root, slug).get('rev'), self._look_text(slug)
            if rev == before.get('rev', 0) + 1 or (rev == before.get('rev') and now != look):
                self._push(slug, {'what': what, 'before': before.get('rev'), 'after': rev, 'state': {k: before.get(k) for k in UNDO_KEYS}, 'look': look})
        except (ValueError, OSError):
            pass
        return out

    def yt_undo(self, slug: str):
        """Take back the last change made from a chat to this video (add, set, drop, cover, look, chat notes); again = the one before.
        Refused when the video was changed on the editor page or by a job since then: Ed uses Undo on the page."""
        def go():
            todo = self._undo_list(slug)
            ed = edit.load(self.cfg.root, slug)
            if not todo:
                return 'refused: nothing from a chat to undo here'
            with projects._lock(self.cfg.root, slug):
                ytjobs._busy(self.cfg.root, slug)
            e = todo.pop()
            if e.get('after') != ed.get('rev'):
                return 'refused: the video was changed since then, on the page or by a job; use Undo on the editor page'
            rev = ed['rev']
            if any(ed.get(k) != e['state'].get(k) for k in UNDO_KEYS):
                for k in UNDO_KEYS:
                    if e['state'].get(k) is None:
                        ed.pop(k, None)
                    else:
                        ed[k] = e['state'][k]
                rev = edit.save(self.cfg.root, slug, ed, rev)
            if self._look_text(slug) != e.get('look'):
                p = os.path.join(edit._dir(self.cfg.root, slug), 'look.json')
                if e.get('look') is None:
                    os.unlink(p)
                else:
                    edit._atomic_write(p, json.loads(e['look']))
            if todo and todo[-1].get('after') == e.get('before'):      # nothing came between the two: the one before can go too
                todo[-1]['after'] = rev
            edit._atomic_write(self._undo_path(slug), todo)
            return 'undone: %s; %d more can be undone' % (e.get('what'), len(todo))
        return self._safe(go)

    def movie_undo(self, slug: str):
        """Take back the last change to a movie's marks made from a chat; again = the one before. Refused when the marks were changed
        in the Mark tool or by a job since then."""
        def go():
            P = self._movie_proj(slug)
            todo = self._undo_list(slug)
            if not todo:
                return 'refused: nothing from a chat to undo here'
            self._movie_free(slug, P)
            e = todo.pop()
            if e.get('after') != P.get('rev', 0):
                return 'refused: the marks were changed since then; use Undo in the Mark tool'
            rev = projects.save_marks(self.cfg.root, slug, e['marks'], P.get('rev', 0))
            if todo and todo[-1].get('after') == e.get('before'):      # nothing came between the two: the one before can go too
                todo[-1]['after'] = rev
            edit._atomic_write(self._undo_path(slug), todo)
            return 'undone: %s; %d more can be undone' % (e.get('what'), len(todo))
        return self._movie(go)

    # -- movie marks ----------------------------------------------------------------------------------------
    def _movie_free(self, slug, P):
        job = P.get('job') or {}
        if job.get('state') in projects.BUSY_STATES and not projects.stale_busy(self.cfg.root, slug, job):
            raise projects.RenderRefused(409, {'error': 'a job is running; try again when it is done'})

    def _marks_changed(self, slug, what, before, rev0, rev):
        if rev == rev0 + 1:
            self._push(slug, {'what': what, 'before': rev0, 'after': rev, 'marks': before})

    def _mark_edit(self, slug, mark, eds_own, what, fn):
        P = self._movie_proj(slug)
        self._movie_free(slug, P)
        old = next((m for m in P.get('marks') or [] if isinstance(m, dict) and m.get('id') == mark), None)
        if old is None:
            raise ValueError('no mark %r (movie_show lists the ids)' % (mark,))
        if old.get('by') != 'claude' and eds_own is not True:
            return 'refused: that is Ed\'s own mark. Only when he told you in this chat to change it: call again with eds_own true'

        def go(marks):
            return fn(marks, next(i for i, m in enumerate(marks) if m.get('id') == mark))
        rev = projects.update_marks(self.cfg.root, slug, go)
        self._marks_changed(slug, what, P.get('marks') or [], P.get('rev', 0), rev)
        return '%s; movie_undo takes it back' % what

    def movie_change_mark(self, slug: str, mark: str, start: float = None, end: float = None, mode: str = None, box: dict = None,
                          path: list = None, pan: dict = None, shape: str = None, reason: str = None, eds_own: bool = False):
        """Change one mark (id from movie_show): start / end in seconds of the film, mode C cut, M mute, B blur, P pan, or its shape
        (box, path, pan: see movie_add_marks). Ed's own marks only with eds_own true, when he said so in this chat."""
        def go():
            P = self._movie_proj(slug)
            old = next((m for m in P.get('marks') or [] if isinstance(m, dict) and m.get('id') == mark), None) or {}
            given = {k: v for k, v in dict(start=start, end=end, mode=mode, box=box, path=path, pan=pan, shape=shape, reason=reason).items()
                     if v is not None}
            if not given:
                raise ValueError('nothing to change')
            n = dict(old, **{k: given[k] for k in ('start', 'end', 'mode') if k in given})
            if n.get('mode') not in ('C', 'M', 'B', 'P'):
                raise ValueError('mode must be C, M, B or P')
            if not (num(n.get('start')) and num(n.get('end')) and 0 <= n['start'] < n['end']):
                raise ValueError('start and end must be numbers with 0 <= start < end')
            if reason is not None:
                if not isinstance(reason, str) or len(reason) > 300:
                    raise ValueError('reason must be text under 300 characters')
                n['reason'] = reason
            if n['mode'] in 'BP' and (n['mode'] != old.get('mode') or any(k in given for k in ('box', 'path', 'pan'))):
                n.update(shape_fields(dict(given, mode=n['mode'], start=n['start'], end=n['end']), 'the mark'))
            elif n['mode'] == 'B' and shape is not None:
                if shape not in ('oval', 'rect'):
                    raise ValueError('shape must be oval or rect')
                n['shape'] = shape
            elif n['mode'] in 'CM' and old.get('mode') != n['mode']:
                n.pop('pts', None)
                n.pop('shape', None)
            if n.get('by') == 'claude':
                n['touched'] = True             # a later scan keeps it

            def fn(marks, i):
                return marks[:i] + [n] + marks[i + 1:]
            return self._mark_edit(slug, mark, eds_own, 'changed mark %s' % mark, fn)
        return self._movie(go)

    def movie_delete_mark(self, slug: str, mark: str, eds_own: bool = False):
        """Delete one mark (id from movie_show); movie_undo brings it back. Ed's own marks only with eds_own true, when he said so
        in this chat."""
        return self._movie(lambda: self._mark_edit(slug, mark, eds_own, 'deleted mark %s' % mark,
                                                   lambda marks, i: marks[:i] + marks[i + 1:]))

    # -- Color Lab ------------------------------------------------------------------------------------------
    def _labcli(self, cmd, body, root=None):
        env = dict(os.environ, YTAPP_PROJECTS=root or self.cfg.root)
        try:
            r = subprocess.run(['nice', '-n', '19', grade.GRADE_PY, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'ytapp', 'labcli.py'), cmd], input=json.dumps(body), capture_output=True, text=True, timeout=LAB_TIMEOUT, env=env)
        except subprocess.TimeoutExpired:
            raise ValueError('Color Lab took too long; use its page')
        try:
            d = json.loads(r.stdout)
        except ValueError:
            raise ValueError('Color Lab did not answer')
        if d.get('error'):
            raise ValueError(d['error'])
        return d

    def yt_look(self, slug: str, sides: list | str | None = None, auto: str = '', time: str = '', remove: bool = False):
        """Color Lab from the chat. Only slug: the saved look, how many windows the picture has, and the Color Lab link. sides: one
        object per window, left to right, {"bars": {brightness, contrast, gamma, saturation, warmth, tint, highlights, shadows: -100..100},
        "detail": {sharpness, definition}}. auto: autoadjust or autolevels fits the bars from the frame at time (m:ss). remove: no look.
        Only when Ed asks: his eye decides, so give him the link to judge it. The next preview or render applies it (a new copy of the
        whole recording is graded first, which takes a while)."""
        def go():
            ed = edit.load(self.cfg.root, slug)
            link = '%s/lab?slug=%s' % ((os.environ.get('YT_EDITOR_BASE') or ytcli.EDITOR_BASE).rstrip('/'), urllib.parse.quote(slug, safe=''))
            if remove or sides or auto:
                with projects._lock(self.cfg.root, slug):
                    ytjobs._busy(self.cfg.root, slug)
            if remove:
                p = os.path.join(edit._dir(self.cfg.root, slug), 'look.json')
                if not os.path.exists(p) and not ed.get('graded'):
                    return 'no look is set'
                if os.path.exists(p):
                    os.unlink(p)
                steps.update(self.cfg.root, slug, lambda e: e.update(graded=None))
                return 'look removed; the next preview or render uses the recording as it is'
            t = seconds(time) if str(time or '').strip() else min(5.0, steps.duration(ed) / 2)
            if not sides and not auto:
                d = self._labcli('show', {'slug': slug, 't': t})
                return 'windows: %d\nsaved look: %s\nColor Lab: %s' % (d['windows'], json.dumps(d['look']) if d['look'] else 'none', link)
            body = json.loads(sides) if isinstance(sides, str) and sides.strip() else sides
            d = self._labcli('save', {'slug': slug, 't': t, 'sides': body or None, 'auto': auto or None})
            return 'look saved: %s\nyt_preview shows it on the video; compare in Color Lab: %s' % (json.dumps(d['look']), link)
        return self._safe(lambda: self._tracked(slug, 'the look', lambda: self._safe(go)))

    # -- sound ----------------------------------------------------------------------------------------------
    def sound_split(self, file: str = '', start: str = '0', length: float = 60):
        """Split one stretch of a file's sound into voice, music and effects. file: a path as files prints it, or in/... / out/...;
        start m:ss, length in seconds (at most 600; about 8 minutes of work per minute of sound, one heavy job at a time). Runs in the
        background; without file it says how it is going and where the results are (they can be used as music or sound in a video)."""
        def go():
            base = os.path.join(self.cfg.library, SPLIT_DIR)
            if not (file or '').strip():
                return _split_status(base)
            fs, _ = self._media()
            rel = file.strip()
            rel = rel[len('/videos/'):] if rel.startswith('/videos/') else rel
            real = fs.resolve(self._videos, rel)
            if not os.path.isfile(real) or fs.kind_of(real) not in ('video', 'audio'):
                raise ValueError('that is not a video or sound file: %s' % file)
            t, n = seconds(start), float(length)
            if not 1 <= n <= SPLIT_MAX:
                raise ValueError('length must be 1 to %d seconds' % SPLIT_MAX)
            busy = guard.heavy_busy()
            if busy:
                return 'refused: a heavy job is running (%s); try again when it is done' % busy
            if not guard.ram_ok(7):
                return 'refused: not enough free memory right now'
            stem = re.sub(r'[^A-Za-z0-9]+', '-', os.path.splitext(os.path.basename(real))[0]).strip('-')[:50] or 'sound'
            name = '%s-%s-%s' % (stem, ytcli._mmss(t).replace(':', 'm') + 's', datetime.datetime.now().strftime('%m%d-%H%M%S'))
            out = os.path.join(base, name)
            os.makedirs(out)
            here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            with open(os.path.join(out, '.log.txt'), 'w') as log:
                subprocess.Popen(['nice', '-n', '19', 'bash', os.path.join(here, 'videotools', 'split_job.sh'), fs.container(self._videos, real),
                                  '%.3f' % t, '%.3f' % n, out, os.path.join(here, 'split_sound.sh')],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
            return 'started: library/%s/%s; about %d minutes. Call sound_split without a file to see how it goes' % (
                SPLIT_DIR, name, max(2, round(n / 60 * 8)))
        return self._safe(go)


def spans_of(v, dur, what):
    """"12:05-12:40", "0:10-0:20, 1:00-1:05", or a list of those or of [start, end] -> [[a, b]] in order; ValueError otherwise."""
    if v in (None, '', []):
        return []
    if isinstance(v, str) and v.strip().startswith('['):
        v = json.loads(v)
    parts = [p for p in re.split(r'\s*[,;]\s*', v.strip()) if p] if isinstance(v, str) else v
    if isinstance(parts, (list, tuple)) and len(parts) == 2 and all(num(p) for p in parts):
        parts = [parts]
    if not isinstance(parts, (list, tuple)) or len(parts) > 200:
        raise ValueError('%s: give pieces like "12:05-12:40"' % what)
    out = []
    for p in parts:
        ab = re.split(r'\s*(?:-|–|to)\s*', p.strip()) if isinstance(p, str) else p
        if not isinstance(ab, (list, tuple)) or len(ab) != 2:
            raise ValueError('%s: give pieces like "12:05-12:40", not %r' % (what, p))
        a, b = seconds(ab[0]), dur if ab[1] == 'end' else seconds(ab[1])
        if not a < b or a >= dur or b > dur + 1:
            raise ValueError('%s: %s to %s is not inside the video (%s long)' % (what, ab[0], ab[1], ytcli._mmss(dur)))
        out.append([round(a, 3), round(min(b, dur), 3)])
    return sorted(out)


def look_sides(v):
    """{bar: value} or one per window -> Color Lab's sides; None (all flat) when only auto_look was given."""
    v = json.loads(v) if isinstance(v, str) and v.strip() else v
    if v in (None, '', {}, []):
        return None
    out = []
    for s in v if isinstance(v, list) else [v]:
        if not isinstance(s, dict):
            raise ValueError('look: give bars like {"brightness": 10}')
        s = dict(s, **s['bars']) if isinstance(s.get('bars'), dict) else dict(s)
        s.pop('bars', None)
        det = {k: s.pop(k) for k in ('sharpness', 'definition') if k in s}
        out.append(dict({'bars': s}, **({'detail': det} if det else {})))
    return out


def _container_run(argv, timeout):
    return subprocess.run(['docker', 'exec', 'video-editor', 'timeout', '-k', '5', str(timeout - 10)] + argv, capture_output=True, text=True,
                          timeout=timeout, stdin=subprocess.DEVNULL)


def _size(n):
    return '%.1f GB' % (n / 1e9) if n >= 1e9 else '%.1f MB' % (n / 1e6) if n >= 1e5 else '%d KB' % (n // 1000 + 1)


def _day(t):
    return datetime.datetime.fromtimestamp(t).strftime('%Y-%m-%d %H:%M')


def _split_status(base):
    try:
        names = sorted((n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n))), key=lambda n: -os.stat(os.path.join(base, n)).st_mtime)
    except OSError:
        names = []
    out = []
    for n in names[:8]:
        d = os.path.join(base, n)
        have = [f for f in ('voice.wav', 'music.wav', 'effects.wav') if os.path.isfile(os.path.join(d, f))]
        try:
            with open(os.path.join(d, '.state')) as f:
                st = f.read().strip()
        except OSError:
            st = 'starting'
        if st == 'running' and not any(x.startswith('stems') for x in _containers()) and _age(os.path.join(d, '.state')) > 120:
            st = 'stopped early (a restart?); start it again'
        out.append('library/%s/%s: %s%s' % (SPLIT_DIR, n, st, ' (%s)' % ', '.join(have) if st == 'done' else ''))
    return '\n'.join(out) or 'no sound splits yet'


def _containers():
    try:
        return guard.docker_names()
    except (OSError, subprocess.SubprocessError):
        return ['stems?']           # cannot tell: say nothing wrong


def _age(p):
    try:
        return datetime.datetime.now().timestamp() - os.stat(p).st_mtime
    except OSError:
        return 0


TOOL_NAMES = ('quick_edit', 'quick_join', 'quick_sound', 'quick_clean', 'quick_status', 'files', 'free_find', 'free_get', 'upload_link', 'yt_embed_cover', 'yt_recordings', 'yt_presets', 'yt_undo', 'yt_look',
              'movie_change_mark', 'movie_delete_mark', 'movie_undo', 'sound_split')
