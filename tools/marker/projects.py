"""Project files: one work/projects/<slug>/project.json per movie."""
import contextlib, copy, datetime, fcntl, json, os, re, shutil, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SLUG_RE = r'[a-z0-9-]{1,60}'
DIR_MODE = 0o2775


class StaleRev(Exception):
    def __init__(self, rev):
        super().__init__("stale rev; stored rev is %s" % rev)
        self.rev = rev


def slugify(title):
    s = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:60].strip('-')
    return s or 'project'


def title_from_file(name):
    t = os.path.splitext(name)[0]
    t = re.sub(r'\[[^\]]*\]', '', t)
    t = re.sub(r'\(([^)]*)\)', lambda m: m.group(0) if re.fullmatch(r'\d{4}', m.group(1).strip()) else '', t)
    return re.sub(r'\s+', ' ', t).strip()


def _path(root, slug):
    if not isinstance(slug, str) or not re.fullmatch(SLUG_RE, slug) or slug.startswith('-'):
        raise ValueError("bad slug")
    return os.path.join(root, slug, 'project.json')


def _write(root, slug, proj):
    path = _path(root, slug)
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(proj, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o664)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def _lock(root, slug):
    _path(root, slug)
    # read-only: flock needs no write access, and the runner and the mark tool are different users
    fd = os.open(os.path.join(root, slug, '.lock'), os.O_CREAT | os.O_RDONLY, 0o664)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def load(root, slug):
    with open(_path(root, slug)) as f:
        return json.load(f)


def new_project(root, movie, filters):
    title = title_from_file(movie)
    base = slugify(title)
    _mkdir(root)
    n = 1
    while True:
        suffix = '' if n == 1 else '-%d' % n
        slug = base[:60 - len(suffix)].rstrip('-') + suffix
        try:
            os.mkdir(os.path.join(root, slug))
            os.chmod(os.path.join(root, slug), DIR_MODE)
            break
        except FileExistsError:
            n += 1
    proj = {'title': title, 'kind': 'movie', 'slug': slug,
            'source': {'file': '/videos/in/movies/' + movie}, 'filters': filters,
            'marks': [], 'words': [], 'guide_items': [], 'drafts': [], 'rev': 0,
            'job': {'state': 'queued', 'step': '', 'log': []}, 'music_tools': False}
    try:
        _write(root, slug, proj)
    except BaseException:
        shutil.rmtree(os.path.join(root, slug), ignore_errors=True)
        raise
    return proj


def _mkdir(path):
    """Create path if missing, always mode 2775 (umask-proof) when we create it."""
    if not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
        os.chmod(path, DIR_MODE)


def list_projects(root):
    out = []
    for slug in os.listdir(root) if os.path.isdir(root) else []:
        if not os.path.isfile(os.path.join(root, slug, 'project.json')):
            continue
        try:
            p = load(root, slug)
        except (ValueError, OSError):
            continue
        if not isinstance(p, dict) or p.get('kind') == 'youtube':
            continue
        job = p.get('job') if isinstance(p.get('job'), dict) else {}
        title = p.get('title') if isinstance(p.get('title'), str) else slug
        state = job.get('state') if isinstance(job.get('state'), str) else ''
        out.append({'slug': slug, 'title': title, 'state': state, 'rev': p.get('rev', 0)})
    return sorted(out, key=lambda x: x['title'].lower())


def update(root, slug, **fields):
    with _lock(root, slug):
        return _update(root, slug, fields)


def _update(root, slug, fields):
    proj = load(root, slug)
    proj.update(fields)
    proj['rev'] = proj.get('rev', 0) + 1
    _write(root, slug, proj)
    return proj


def save_marks(root, slug, marks, rev):
    with _lock(root, slug):
        stored = load(root, slug).get('rev', 0)
        if rev is not None and rev != stored:
            raise StaleRev(stored)
        return _update(root, slug, {'marks': marks})['rev']


def _new_id():
    return 'm' + os.urandom(4).hex()


APPLIED_MAX = 20


def update_marks(root, slug, fn, token=None):
    """Under the project lock: give id-less marks an id, call fn(marks copy) -> new marks, write, bump rev once.

    Returns the new rev. When the result equals the stored marks nothing is written (rev unchanged).
    token: an apply token (a gallery id) added to applied_answers (the last APPLIED_MAX) in the
    SAME write as the marks, even when the marks did not change (then rev stays): a resumed step
    checks applied(token) to know its answer is already in the marks."""
    with _lock(root, slug):
        return _update_marks(root, slug, fn, token)


def applied(proj, token):
    """Did an update_marks(..., token=token) write its marks? (Never judged by rev: Ed's saves move it.)"""
    done = proj.get('applied_answers') if isinstance(proj, dict) else None
    return isinstance(done, list) and token in done


def _update_marks(root, slug, fn, token=None):
    """update_marks for a caller that already holds the project lock."""
    proj = load(root, slug)
    before = proj.get('marks') or []
    marks = copy.deepcopy(before)
    for m in marks:
        if isinstance(m, dict) and not m.get('id'):
            m['id'] = _new_id()
    after = fn(marks)
    fields = {}
    if token is not None:
        done = [t for t in proj.get('applied_answers') or [] if t != token] + [token]
        fields['applied_answers'] = done[-APPLIED_MAX:]
    if after == before:
        if fields:
            proj.update(fields)
            _write(root, slug, proj)
        return proj.get('rev', 0)
    fields['marks'] = after
    return _update(root, slug, fields)['rev']


NOTE_SNAPSHOT_KEYS = ('id', 'mode', 'start', 'end', 'status', 'note', 'gain_db', 'pts')


def notes_snapshot(root, slug):
    """Send notes: {snapshot, rev, ids, marks}. snapshot is [{id, mode, start, end, status,
    note, gain_db, pts}] of the open marks (status "open"); ids is every mark's id in order,
    marks the stored marks and rev the stored rev: the mark tool takes rev and ids only when
    its own marks equal these marks (ids aside), so a stale tab never overwrites newer marks.

    Under the lock, id-less marks get an id first (update_marks); that writes and bumps rev
    once only when some mark had no id. With every id present nothing is written."""
    with _lock(root, slug):
        return _notes_snapshot(root, slug)


def _notes_snapshot(root, slug):
    """notes_snapshot for a caller that already holds the project lock."""
    got, ids, stored = [], [], []

    def fn(marks):
        stored[:] = copy.deepcopy(marks)
        got[:] = [{k: m.get(k) for k in NOTE_SNAPSHOT_KEYS} for m in marks
                  if isinstance(m, dict) and m.get('status') == 'open']
        ids[:] = [m.get('id') if isinstance(m, dict) else None for m in marks]
        return marks
    rev = _update_marks(root, slug, fn)
    return {'snapshot': got, 'rev': rev, 'ids': ids, 'marks': stored}


def merge_claude_marks(root, slug, new_marks, ids=None):
    """Replace untouched open/missing claude marks with new_marks (forced by:"claude"); keep all else.

    A new mark matching a replaced mark on (mode, start, end) keeps that mark's id. A new mark
    matching a kept Claude mark (touched, or status ok/done) is not added again: that kept
    mark stands for it (one new mark per kept mark). Bumps rev once, and not at all when
    nothing changes. If ids is a list, it gets the id standing for each new mark, in order."""
    def fn(marks):
        kept, old, held = [], {}, {}
        for m in marks:
            key = (m.get('mode'), m.get('start'), m.get('end')) if isinstance(m, dict) else None
            if (isinstance(m, dict) and m.get('by') == 'claude' and not m.get('touched')
                    and m.get('status', 'open') in ('open', 'missing')):
                old.setdefault(key, m['id'])
            else:
                kept.append(m)
                if isinstance(m, dict) and m.get('by') == 'claude':
                    held.setdefault(key, m['id'])
        out, got = [], []
        for n in new_marks:
            n = dict(n, by='claude')
            key = (n.get('mode'), n.get('start'), n.get('end'))
            if key in held:
                got.append(held.pop(key))
                continue
            n['id'] = old.pop(key, None) or _new_id()
            out.append(n)
            got.append(n['id'])
        if ids is not None:
            del ids[:]
            ids.extend(got)
        return kept + out
    return update_marks(root, slug, fn)


SUPERSEDED_MAX = 20


def job_update(root, slug, state=None, step=None, log=None, needs=None, request=None, gallery=None):
    """Set job fields under the project lock. Never changes rev. Returns the project.

    gallery: job.gallery, the review gallery Ed can open ({id, url, kind, made_at, applied}).
    A new id puts the old gallery's id, when it was not applied, on job.superseded_galleries
    (the last SUPERSEDED_MAX).

    request: the queue file name of the job (the runner sets it when a job starts), so Retry
    takes back exactly that request."""
    with _lock(root, slug):
        proj = load(root, slug)
        job = dict(proj.get('job') or {})
        if state is not None:
            job['state'] = state
        if request is not None:
            job['request'] = request
        if gallery is not None:
            old = job.get('gallery')
            if (isinstance(old, dict) and old.get('id') and old.get('id') != gallery.get('id')
                    and old.get('applied') is not True):
                # a newer gallery replaces one Ed has not answered: an answer sent there later
                # is never applied, the runner reports it (one Needs line)
                sup = [g for g in job.get('superseded_galleries') or [] if g != old['id']]
                job['superseded_galleries'] = (sup + [old['id']])[-SUPERSEDED_MAX:]
            job['gallery'] = dict(gallery)
        if step is not None:
            job['step'] = step
        if needs is not None:
            job['needs'] = list(needs)
        if log is not None:
            lines = [log] if isinstance(log, str) else list(log)
            job['log'] = (list(job.get('log') or []) + lines)[-200:]
        job['updated'] = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        proj['job'] = job
        _write(root, slug, proj)
        return proj


def add_needs(root, slug, lines):
    """Append lines to job.needs (no duplicates) under the project lock. Never changes rev.

    job_update(needs=...) replaces the list; this keeps lines other steps added."""
    with _lock(root, slug):
        proj = load(root, slug)
        job = dict(proj.get('job') or {})
        needs = list(job.get('needs') or [])
        for line in lines:
            if line not in needs:
                needs.append(line)
        job['needs'] = needs
        proj['job'] = job
        _write(root, slug, proj)
        return proj


def remove_needs(root, slug, lines):
    """Drop these lines from job.needs under the project lock. Never changes rev.

    Returns the lines that were there (and are now gone)."""
    with _lock(root, slug):
        proj = load(root, slug)
        job = dict(proj.get('job') or {})
        needs = list(job.get('needs') or [])
        gone = [line for line in lines if line in needs]
        if gone:
            job['needs'] = [n for n in needs if n not in gone]
            proj['job'] = job
            _write(root, slug, proj)
        return gone


def set_guide_items(root, slug, items):
    """Replace guide_items under the project lock. Never changes rev. Returns the project."""
    with _lock(root, slug):
        proj = load(root, slug)
        proj['guide_items'] = list(items)
        _write(root, slug, proj)
        return proj


def set_guide_found(root, slug, found):
    """Set guide_items[].found_mark_id from found {item text: mark id} under the project lock.

    Text matches exactly or ignoring case and outer spaces. Never changes rev. Returns the count set."""
    key = lambda s: s.strip().lower() if isinstance(s, str) else None
    want = {key(k): v for k, v in found.items()}
    n = 0
    with _lock(root, slug):
        proj = load(root, slug)
        items = proj.get('guide_items') or []
        for it in items:
            if isinstance(it, dict):
                mid = found.get(it.get('text')) or want.get(key(it.get('text')))
                if mid:
                    it['found_mark_id'] = mid
                    n += 1
        if n:
            proj['guide_items'] = items
            _write(root, slug, proj)
    return n


def add_draft(root, slug, entry):
    """Append entry to drafts[] under the project lock unless a draft of that name is there.

    Never changes rev. Returns True when it was added."""
    with _lock(root, slug):
        proj = load(root, slug)
        drafts = list(proj.get('drafts') or [])
        same = [d for d in drafts if isinstance(d, dict) and d.get('name') == entry.get('name')]
        if any(not d.get('deleted') and d.get('made_at') == entry.get('made_at') for d in same):
            return False  # this very draft is already recorded
        # a number comes round again (after a delete, by Ed or by the job): the new file
        # replaces the old record, it does not inherit its flag, made_at or from_rev
        drafts = [d for d in drafts if d not in same]
        proj['drafts'] = drafts + [dict(entry)]
        _write(root, slug, proj)
        return True


def add_render(root, slug, entry):
    """Append entry {n, file, made_at, approved_rev, length, checks} to renders[] under the
    project lock. The same file with the same made_at is one render: a record of it is
    replaced by the entry (a file recorded as soon as it is made, checks null, gets its
    checks later). Never changes rev. Returns True when renders[] changed."""
    with _lock(root, slug):
        proj = load(root, slug)
        renders = list(proj.get('renders') or [])
        same = [i for i, r in enumerate(renders) if isinstance(r, dict)
                and r.get('file') == entry.get('file') and r.get('made_at') == entry.get('made_at')]
        if same:
            if renders[same[0]] == entry:
                return False
            renders[same[0]] = dict(entry)
            proj['renders'] = renders
        else:
            proj['renders'] = renders + [dict(entry)]
        _write(root, slug, proj)
        return True


def mark_drafts_deleted(root, slug, names):
    """Set deleted: true on the drafts[] entries with these names, under the project lock.

    The entries stay in drafts[]. Never changes rev. Returns the project."""
    names = set(names)
    with _lock(root, slug):
        proj = load(root, slug)
        proj['drafts'] = [dict(d, deleted=True) if isinstance(d, dict) and d.get('name') in names else d
                          for d in proj.get('drafts') or []]
        _write(root, slug, proj)
        return proj


SAME_FRAME = 0.05      # verdicts this close are the same frame: the newest wins
ANSWERED = 0.3         # a gallery frame this close to a verdict is not asked again
CLEAN_PAD = 0.25       # a Clean verdict keeps this much picture on each side


def add_verdicts(root, slug, rows):
    """Ed 2026-12-17: his Clean/Keep or Not clean/Skip on a gallery frame is final. Keep
    every answered frame {t, choice} in proj['ed_verdicts'] (film time, newest wins), so a
    later gallery never asks it again and no checker overrules it. Never changes rev."""
    new = [{'t': round(float(r['t']), 3), 'choice': r['choice']} for r in rows or []
           if isinstance(r, dict) and r.get('choice') in ('keep', 'skip')
           and isinstance(r.get('t'), (int, float)) and not isinstance(r.get('t'), bool)]
    if not new:
        return None
    with _lock(root, slug):
        proj = load(root, slug)
        have = [v for v in proj.get('ed_verdicts') or [] if isinstance(v, dict)]
        have = [v for v in have if not any(abs(v.get('t', -9) - n['t']) < SAME_FRAME for n in new)]
        proj['ed_verdicts'] = sorted(have + new, key=lambda v: v['t'])
        _write(root, slug, proj)
        return proj


def _verdicts(proj):
    return [v for v in (proj or {}).get('ed_verdicts') or []
            if isinstance(v, dict) and isinstance(v.get('t'), (int, float))]


def answered(proj, t):
    """True when Ed already gave a verdict on a frame within ANSWERED of film time t."""
    return any(abs(v['t'] - t) <= ANSWERED for v in _verdicts(proj))


def verdict(proj, t):
    """Ed's answer ('keep'/'skip') for the frame nearest film time t within ANSWERED, else None."""
    near = [v for v in _verdicts(proj) if abs(v['t'] - t) <= ANSWERED and v.get('choice') in ('keep', 'skip')]
    return min(near, key=lambda v: abs(v['t'] - t))['choice'] if near else None


def clean_spans(proj):
    """Film spans Ed marked Clean (each Keep frame +-CLEAN_PAD, touching ones joined)."""
    out = []
    for v in _verdicts(proj):
        if v.get('choice') != 'keep':
            continue
        a, b = round(v['t'] - CLEAN_PAD, 3), round(v['t'] + CLEAN_PAD, 3)
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def add_left_ranges(root, slug, ranges):
    """Remember ranges the job marked as possible nudity left in (left_ranges), so a range
    Ed deleted is not marked again. Under the project lock; never changes rev."""
    with _lock(root, slug):
        proj = load(root, slug)
        have = list(proj.get('left_ranges') or [])
        for r in ranges:
            r = {'start': r['start'], 'end': r['end']}
            if r not in have:
                have.append(r)
        proj['left_ranges'] = have
        _write(root, slug, proj)
        return proj


def set_words(root, slug, words):
    """Replace words (the Words found list) under the project lock. Never changes rev. Returns the project."""
    with _lock(root, slug):
        proj = load(root, slug)
        proj['words'] = list(words)
        _write(root, slug, proj)
        return proj


def set_subs(root, slug, subs):
    """Keep the clean job's subs result {srt, hi, shift, drift, alignment_ok} as project subs,
    so later jobs (lucky) find the captions, under the project lock. alignment_ok false: the
    editor's time match failed (shift/drift are a useless 0). Never changes rev."""
    with _lock(root, slug):
        proj = load(root, slug)
        proj['subs'] = {k: subs.get(k) for k in ('srt', 'hi', 'shift', 'drift')}
        proj['subs']['alignment_ok'] = subs.get('alignment_ok') is not False
        _write(root, slug, proj)
        return proj


def set_subs_align(root, slug, align):
    """Keep the words step's chosen subtitle time match {shift, drift, source} (ruling R34;
    source editor|whisper|none) as project subs_align, under the project lock. Never changes
    rev. Returns the project."""
    with _lock(root, slug):
        proj = load(root, slug)
        proj['subs_align'] = {k: align.get(k) for k in ('shift', 'drift', 'source')}
        _write(root, slug, proj)
        return proj


def set_source_probe(root, slug, probe):
    """Keep the job's probe of the movie as source.probe (ruling P24), other source keys kept,
    under the project lock. Never changes rev. Returns the project."""
    with _lock(root, slug):
        proj = load(root, slug)
        src = dict(proj.get('source') or {}) if isinstance(proj.get('source'), dict) else {}
        src['probe'] = dict(probe)
        proj['source'] = src
        _write(root, slug, proj)
        return proj


def set_job_state(root, slug, state):
    """Set project.job.state, keeping the rest of job; rev unchanged."""
    return job_update(root, slug, state=state)


# ---- filter profile ----

def defaults():
    with open(os.path.join(HERE, 'filters.json')) as f:
        return json.load(f)


_WORD_RE = r"[a-z][a-z' -]{0,38}[a-z]|[a-z]"


def validate_profile(prof, base=None):
    """Return a normalised copy of prof (shape of the defaults) or raise ValueError."""
    base = base or defaults()
    if not isinstance(prof, dict):
        raise ValueError('profile must be an object')
    out = {'words': {}, 'forms_note': base['forms_note'], 'scenes': {}, 'music': {}}
    words = prof.get('words')
    if not isinstance(words, dict) or set(words) != set(base['words']):
        raise ValueError('word categories must match defaults')
    for cat, bc in base['words'].items():
        c = words[cat]
        if not isinstance(c, dict) or not isinstance(c.get('words'), dict):
            raise ValueError('bad category ' + cat)
        ws = {}
        for w, v in c['words'].items():
            if not isinstance(w, str) or not re.fullmatch(_WORD_RE, w.strip().lower()):
                raise ValueError('bad word')
            if type(v) is not bool:
                raise ValueError('word value must be true/false')
            ws[w.strip().lower()] = v
        if len(ws) > 200:
            raise ValueError('too many words')
        out['words'][cat] = {'label': bc['label'], 'words': ws}
    scenes = prof.get('scenes')
    if not isinstance(scenes, dict) or set(scenes) != set(base['scenes']):
        raise ValueError('scenes must match defaults')
    for k, bs in base['scenes'].items():
        v = scenes[k].get('value') if isinstance(scenes[k], dict) else None
        if not isinstance(v, str) or v not in bs['choices']:
            raise ValueError('bad scene value for ' + k)
        out['scenes'][k] = {'label': bs['label'], 'choices': list(bs['choices']), 'value': v}
    m = prof.get('music')
    if not isinstance(m, dict) or set(m) != set(base['music']):
        raise ValueError('music must match defaults')
    for k in ('change_music', 'no_repeats'):
        if type(m[k]) is not bool:
            raise ValueError(k + ' must be true/false')
    f = m['folder']
    if not isinstance(f, str) or not re.fullmatch(r'music(/[A-Za-z0-9][A-Za-z0-9 ._-]{0,80})?', f) or '..' in f:
        raise ValueError('bad music folder')
    out['music'] = {'change_music': m['change_music'], 'no_repeats': m['no_repeats'], 'folder': f}
    return out


def _profile_path(root):
    return os.path.join(root, 'filter_profile.json')


def load_profile(root):
    try:
        with open(_profile_path(root)) as f:
            return validate_profile(json.load(f))
    except (OSError, ValueError):
        return defaults()


def _atomic_write(path, obj):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(obj, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o664)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def save_profile(root, prof):
    clean = validate_profile(prof)
    _mkdir(root)
    _atomic_write(_profile_path(root), clean)


def music_folders(library):
    out = ['music']
    d = os.path.join(library, 'music')
    try:
        names = sorted(n for n in os.listdir(d) if not n.startswith('.') and os.path.isdir(os.path.join(d, n)))
    except OSError:
        names = []
    return out + ['music/' + n for n in names]


class RetryRefused(Exception):
    """retry_request cannot go ahead; .code is the HTTP status (404 / 409)."""

    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _requests_for(folder, slug):
    """Names of the request files in folder whose body names this slug (oldest first)."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith('.json') and not n.startswith('.'))
    except OSError:
        return []
    out = []
    for n in names:
        try:
            with open(os.path.join(folder, n)) as f:
                body = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(body, dict) and body.get('slug') == slug:
            out.append(n)
    return out


def _active_requests(root, slug):
    """This film's requests that are queued, running (queue/) or waiting for Ed (queue/waiting/,
    a job paused behind an ask gallery): while there is one, no new job for the film starts."""
    qd = os.path.join(root, 'queue')
    return _requests_for(qd, slug) + _requests_for(os.path.join(qd, 'waiting'), slug)


def retry_request(root, slug):
    """Move the request of the job that needs you (job.request; the newest of this project's
    in queue/failed/ for a job that names none) back to queue/ (same name, so the runner
    resumes the same run folder) and set job state "queued". Refused (RetryRefused) when a
    request for it is already queued or running, the job does not need you, or its request
    is not in failed/ (a render that finished with failed checks: approve again). Returns
    the name."""
    qd = os.path.join(root, 'queue')
    with _lock(root, slug):
        proj = load(root, slug)
        job = dict(proj.get('job') or {})
        if _active_requests(root, slug):
            raise RetryRefused(409, 'a job for this film is already queued or running')
        if job.get('state') != 'needs you':
            raise RetryRefused(409, 'only a job that needs you can be retried')
        failed = _requests_for(os.path.join(qd, 'failed'), slug)
        mine = job.get('request')
        if isinstance(mine, str) and mine:
            if mine not in failed:
                if job.get('step') == 'render_report':
                    raise RetryRefused(404, 'this render finished; its problems are under Needs. '
                                            'Fix the marks and tap Approve & render again')
                raise RetryRefused(404, 'the job that stopped is not in the failed list; '
                                        'start it again')
            failed = [mine]
        if not failed:
            raise RetryRefused(404, 'no failed job to retry')
        name = failed[-1]
        job['state'] = 'queued'
        job['updated'] = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        proj['job'] = job
        _write(root, slug, proj)  # before the move: the runner's "running" always comes later
        os.replace(os.path.join(qd, 'failed', name), os.path.join(qd, name))
        return name


class RenderRefused(Exception):
    """queue_render will not queue; .code is the HTTP status (409), .body the JSON answer."""

    def __init__(self, code, body):
        super().__init__(body.get('error'))
        self.code, self.body = code, body


BUSY_STATES = ('running', 'queued', 'notes queued', 'render queued', 'waiting for you')
APPROVE_STATES = ('ready', 'rendered')
JobRefused = RenderRefused   # the same answer for Send notes


def stale_busy(root, slug, job):
    """A busy job state with no request of this film in queue/ (or queue/waiting/, a job paused
    for Ed's gallery answer) is left over (M3). The runner
    keeps a request in queue/ from before it sets "running" until after the job's last
    write, and every queueing writes the file before or with the state, under the project
    lock: so no file means nothing is queued or running for the film."""
    return (isinstance(job, dict) and job.get('state') in BUSY_STATES
            and not _active_requests(root, slug))


def job_view(root, slug, job):
    """The job as the page sees it: stale: true on a left-over busy state."""
    job = dict(job or {})
    if stale_busy(root, slug, job):
        job['stale'] = True
    return job


def can_approve(root, slug, job):
    """Approve & render is open after a finished job (ready, rendered), after a render
    whose checks failed (needs you at render_report), or on a left-over busy state."""
    job = job or {}
    return (job.get('state') in APPROVE_STATES
            or (job.get('state') == 'needs you' and job.get('step') == 'render_report')
            or stale_busy(root, slug, job))


def queue_notes(root, slug):
    """Send notes, under the project lock: refused (JobRefused 409) while a request of the
    film is queued or running; else the open-notes snapshot (notes_snapshot), a notes
    request and job state "notes queued". Returns dict(snapshot, rev, ids, marks, request)."""
    with _lock(root, slug):
        if load(root, slug).get('kind') == 'youtube':   # YouTube jobs have their own queue (ytjobs)
            raise JobRefused(409, {'error': 'a YouTube video: use the YouTube page or ytcli'})
        job = dict(load(root, slug).get('job') or {})
        if _active_requests(root, slug):
            raise JobRefused(409, {'error': 'a job is running' if job.get('state') == 'running'
                                   else 'a job for this film is already queued or running'})
        snap = _notes_snapshot(root, slug)
        path = queue_request(root, 'notes', slug, {'snapshot': snap['snapshot']})
        proj = load(root, slug)
        job = dict(proj.get('job') or {})
        job['state'] = 'notes queued'
        job['updated'] = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        proj['job'] = job
        _write(root, slug, proj)
        return dict(snap, request=os.path.basename(path))


def queue_render(root, slug, rev, blockers, extra=None):
    """Approve & render: under the project lock, queue a render request holding the snapshot
    Ed approved {approved_rev, marks, words, filters, title, movie} and set job state
    "render queued" (rev unchanged). Refused (RenderRefused 409) when a job for the film is
    queued or running, unless the job is ready or rendered, when rev is not the stored rev ("marks changed, look again"), or when
    blockers(project) lists anything ({error, blockers}). Never starts a render itself.
    extra: optional dict of more request fields (e.g. {'lucky': True}); never overrides the snapshot.
    Returns the request's file name."""
    with _lock(root, slug):
        proj = load(root, slug)
        if proj.get('kind') == 'youtube':   # the YouTube render goes through ytjobs.queue_render only
            raise RenderRefused(409, {'error': 'a YouTube video: use the YouTube page or ytcli'})
        job = dict(proj.get('job') or {})
        if _active_requests(root, slug):  # a busy state alone may be left over (M3)
            raise RenderRefused(409, {'error': 'a job for this film is already queued or running'})
        if not can_approve(root, slug, job):  # the page's canApprove
            raise RenderRefused(409, {'error': 'only a finished job (ready or rendered) can be approved'})
        stored = proj.get('rev', 0)
        if rev != stored:
            raise RenderRefused(409, {'error': 'marks changed, look again', 'rev': stored})
        found = blockers(proj)
        if found:
            raise RenderRefused(409, {'error': 'fix these first', 'blockers': found})
        src = proj.get('source') if isinstance(proj.get('source'), dict) else {}
        path = queue_request(root, 'render', slug, dict(extra or {}, **{
            'approved_rev': stored, 'marks': copy.deepcopy(proj.get('marks') or []),
            'words': copy.deepcopy(proj.get('words') or []), 'filters': copy.deepcopy(proj.get('filters')),
            'title': proj.get('title'), 'movie': src.get('file')}))
        job['state'] = 'render queued'
        job['updated'] = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        proj['job'] = job
        _write(root, slug, proj)
        return os.path.basename(path)


def queue_gallery(root, slug, mark=None, render_button=False):
    """Open the gallery: under the project lock, queue a gallery request {scope "edges" |
    "mark", mark?, render_button, prev_state}. prev_state is the job state now ("ready" when
    unknown or a left-over busy state); the gallery job puts it back when it publishes (R3), so
    the state is not changed here. Refused (RenderRefused) 409 when a request for the film is
    queued, running or waiting for Ed, 404 when mark names no cut. Returns the file name."""
    with _lock(root, slug):
        proj = load(root, slug)
        if proj.get('kind') == 'youtube':
            raise RenderRefused(409, {'error': 'a YouTube video: use the YouTube page or ytcli'})
        if _active_requests(root, slug):
            raise RenderRefused(409, {'error': 'a job for this film is already queued or running'})
        if mark is not None and not any(isinstance(m, dict) and m.get('id') == mark and m.get('mode') == 'C'
                                        for m in proj.get('marks') or []):
            raise RenderRefused(404, {'error': 'no such cut'})
        state = (proj.get('job') or {}).get('state') if isinstance(proj.get('job'), dict) else None
        prev = state if isinstance(state, str) and state and state not in BUSY_STATES else 'ready'
        extra = {'scope': 'mark' if mark is not None else 'edges', 'render_button': bool(render_button),
                 'prev_state': prev}
        if mark is not None:
            extra['mark'] = mark
        return os.path.basename(queue_request(root, 'gallery', slug, extra))


def queue_request(root, kind, slug, extra):
    """Write root/queue/<UTC stamp>-<slug>-<kind>.json (mode 0664, appears complete or not at all)."""
    if kind not in ('clean', 'notes', 'lucky', 'render', 'gallery', 'apply', 'yt_start', 'yt_continue',
                    'yt_render', 'yt_apply', 'yt_notes'):
        raise ValueError('bad kind')
    _path(root, slug)
    qd = os.path.join(root, 'queue')
    _mkdir(root)
    _mkdir(qd)
    now = datetime.datetime.now(datetime.timezone.utc)
    body = dict(extra or {})
    body.update({'kind': kind, 'slug': slug, 'made_at': now.strftime('%Y-%m-%dT%H:%M:%SZ')})
    fd, tmp = tempfile.mkstemp(dir=qd, prefix='.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(body, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o664)
        stamp = now.strftime('%Y%m%dT%H%M%S')
        data = json.dumps(body, indent=1).encode()
        n = 1
        while True:
            name = '%s-%s-%s%s.json' % (stamp, slug, kind, '' if n == 1 else '-%d' % n)
            path = os.path.join(qd, name)
            try:
                os.link(tmp, path)  # fails if it exists: never overwrite a request
                return path
            except FileExistsError:
                n += 1
            except OSError:
                # no hard links here (e.g. mergerfs): create the final name directly, O_EXCL.
                # A reader may briefly see it empty.
                try:
                    ffd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o664)
                except FileExistsError:
                    n += 1
                    continue
                try:
                    os.fchmod(ffd, 0o664)
                    os.write(ffd, data)
                    os.fsync(ffd)
                except BaseException:
                    os.close(ffd)
                    os.unlink(path)
                    raise
                os.close(ffd)
                return path
    finally:
        os.unlink(tmp)
