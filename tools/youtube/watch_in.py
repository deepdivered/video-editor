"""Drop folder watcher: recordings in videos/in/youtube become "new" YouTube projects.

scan(drop, root, state_path, now) is called by the job runner before each pick (runner.watch). An entry
of the drop folder is a recording when it is a video file, or a folder holding video files (one video
made of several clips; the clips are kept in name order in edit.json "clips"). It is listed only after
its signature (size + mtime of the file, or of every clip) has not changed for STABLE seconds: a
recording still copying in is never listed (it keeps changing). Then it gets a project (edit.new_project,
job state "new", empty options) that the pre-run page offers; no job starts by itself.

State (<root>/yt_drop_state.json, under its own lock file):
  {"seen": {name: {"sig": [...], "since": t[, "replaced": true]}},       waiting to be stable
   "done": {name: {"sig": [...], "slug": slug[, "since": t]}}}          has a project; never listed again
"done" is never forgotten (a folder listing that briefly comes back short must not re-list started
videos). A listed recording whose signature changes while its project is still "new" (a clip copied in
later, a file overwritten) is unstable again: edit.json "copying": true (the page does not offer it, Go
is refused) until it is stable for STABLE s, then "clips" is rewritten and "copying" goes. Once the
project was started, a folder's changes are ignored; a different file under a started file's name (new
size or mtime) is a new recording (seen with "replaced", so the started project is not reused).
A recording with no "done" entry (state file lost or corrupt) is matched to a project with the same
source in any state (a "new" one first), so a started video never gets a duplicate project.
claim() is the chat start's way in: it gives the recording its project now (or a new one).
The drop folder is only listed and stat'ed: nothing in it is ever moved, opened or changed.
"""
import contextlib
import fcntl
import json
import os

from . import edit

STABLE = 60.0
VIDEO_EXT = ('.mp4', '.mkv', '.m4v', '.mov', '.webm', '.avi', '.mts')


def is_video(name):
    return not name.startswith('.') and name.lower().endswith(VIDEO_EXT)


def clips(folder):
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(n for n in names if is_video(n) and os.path.isfile(os.path.join(folder, n)))


def signature(drop, name):
    """[[clip, size, mtime_ns], ...] of a recording (one row for a file), or None when it is not one."""
    p = os.path.join(drop, name)
    try:
        if os.path.isdir(p):
            rows = []
            for c in clips(p):
                st = os.stat(os.path.join(p, c))
                rows.append([c, st.st_size, st.st_mtime_ns])
            return rows or None
        if is_video(name) and os.path.isfile(p):
            st = os.stat(p)
            return [[name, st.st_size, st.st_mtime_ns]]
    except OSError:
        return None
    return None


def entries(drop):
    """{name: signature} of the recordings in the drop folder; None when it cannot be listed."""
    try:
        names = os.listdir(drop)
    except OSError:
        return None
    out = {}
    for n in names:
        if n.startswith('.'):
            continue
        sig = signature(drop, n)
        if sig:
            out[n] = sig
    return out


def title_of(name, folder):
    return name if folder else os.path.splitext(name)[0]


@contextlib.contextmanager
def _locked(state_path):
    d = os.path.dirname(state_path)
    os.makedirs(d, exist_ok=True)
    fd = os.open(state_path + '.lock', os.O_CREAT | os.O_RDONLY, 0o664)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _load(state_path):
    try:
        with open(state_path) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    if not isinstance(s, dict):
        s = {}
    for k in ('seen', 'done'):
        if not isinstance(s.get(k), dict):
            s[k] = {}
    return s


def _projects_by_source(root):
    """{source: [(slug, state)]} of the YouTube projects, "new" ones first."""
    out = {}
    try:
        slugs = sorted(os.listdir(root))
    except OSError:
        return out
    for slug in slugs:
        try:
            with open(os.path.join(root, slug, 'project.json')) as f:
                P = json.load(f)
            if not (isinstance(P, dict) and P.get('kind') == 'youtube'):
                continue
            src = edit.load(root, slug).get('source')
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(src, str):
            out.setdefault(src, []).append((slug, (P.get('job') or {}).get('state')))
    for rows in out.values():
        rows.sort(key=lambda r: r[1] != 'new')
    return out


def _find(by_source, name, any_state):
    for slug, state in by_source.get(name, []):
        if state == 'new' or any_state:
            return slug
    return None


def _state(root, slug):
    try:
        with open(os.path.join(root, slug, 'project.json')) as f:
            return (json.load(f).get('job') or {}).get('state')
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def _set_edit(root, slug, fn, tries=5):
    for _ in range(tries):
        ed = edit.load(root, slug)
        fn(ed)
        try:
            edit.save(root, slug, ed, ed['rev'])
            return
        except edit.StaleRev:
            continue


def _make(drop, root, name):
    folder = os.path.isdir(os.path.join(drop, name))
    slug = edit.new_project(root, title_of(name, folder), name, {})
    if folder:
        _set_edit(root, slug, lambda ed: ed.update(clips=clips(os.path.join(drop, name))))
    return slug


def _listed_changed(drop, root, n, sig, d, now):
    """A listed recording (done entry d). True when it must go back through "seen" as a new file."""
    folder = os.path.isdir(os.path.join(drop, n))
    if d.get('sig') == sig and 'since' not in d:
        return False
    state = _state(root, d.get('slug')) if isinstance(d.get('slug'), str) else None
    if state == 'new':
        if d.get('sig') != sig:
            first = 'since' not in d
            d.update(sig=sig, since=now)
            if first:
                _set_edit(root, d['slug'], lambda ed: ed.update(copying=True))
        elif now - d['since'] >= STABLE:
            del d['since']
            cl = clips(os.path.join(drop, n)) if folder else None

            def settle(ed):
                ed.pop('copying', None)
                if cl is not None:
                    ed['clips'] = cl
            _set_edit(root, d['slug'], settle)
        return False
    if folder and state is not None:          # started: later clips are Plan 3's business
        d['sig'] = sig
        d.pop('since', None)
        return False
    return True


def scan(drop, root, state_path, now):
    """List the drop folder; a recording stable for STABLE s gets a "new" project. -> new slugs."""
    found = entries(drop)
    if found is None:
        return []
    made = []
    with _locked(state_path):
        st = _load(state_path)
        seen, done = st['seen'], st['done']
        for n in list(seen):
            if n not in found:
                del seen[n]
        by_source = None
        for n, sig in sorted(found.items()):
            d = done.get(n)
            if isinstance(d, dict):
                if not _listed_changed(drop, root, n, sig, d, now):
                    continue
                del done[n]
                seen[n] = {'sig': sig, 'since': now, 'replaced': True}
                continue
            s = seen.get(n)
            if s is None or s.get('sig') != sig or not isinstance(s.get('since'), (int, float)):
                seen[n] = dict(s or {}, sig=sig, since=now)
                continue
            if now - s['since'] < STABLE:
                continue
            if by_source is None:
                by_source = _projects_by_source(root)
            slug = _find(by_source, n, not s.get('replaced'))
            if slug is None:
                slug = _make(drop, root, n)
                made.append(slug)
            done[n] = {'sig': sig, 'slug': slug}
            del seen[n]
        edit._atomic_write(state_path, st)
    return made


def listed_stable(state_path, drop, name):
    """True when the watcher listed this recording and it has not changed since (its "done" signature)."""
    sig = signature(drop, name)
    d = _load(state_path)['done'].get(name)
    return bool(sig) and isinstance(d, dict) and d.get('sig') == sig and 'since' not in d


def claim(drop, root, state_path, name):
    """The chat start: the project of this recording (the one it already has, in any state, else its
    "new" one, else a new one). ValueError when name is not a recording in the drop folder."""
    if not isinstance(name, str) or not name or '/' in name or name in ('.', '..') or name.startswith('.'):
        raise ValueError('not a recording name: %r' % (name,))
    sig = signature(drop, name)
    if not sig:
        raise ValueError('no recording %r in %s' % (name, drop))
    with _locked(state_path):
        st = _load(state_path)
        d = st['done'].get(name)
        slug = d.get('slug') if isinstance(d, dict) and (d.get('sig') == sig or os.path.isdir(
            os.path.join(drop, name))) else None
        if not (isinstance(slug, str) and os.path.isfile(os.path.join(root, slug, 'project.json'))):
            slug = _find(_projects_by_source(root), name, d is None) or _make(drop, root, name)
        st['seen'].pop(name, None)
        st['done'][name] = dict(d) if isinstance(d, dict) and d.get('slug') == slug else {'sig': sig, 'slug': slug}
        st['done'][name]['sig'] = sig
        edit._atomic_write(state_path, st)
    return slug
