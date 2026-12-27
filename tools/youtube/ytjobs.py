"""Queueing YouTube jobs for the pre-run page and the chat CLI (the job runner runs them).

start           Go / `ytcli start`: a "new" project (not still copying: edit.json "copying") gets its
                title, script and options in edit.json, a
                yt_start request and job state "queued". A folder of clips (edit.json "clips") is
                refused until joining comes (Plan 3).
queue_continue  ▶ Continue without me / `ytcli continue`: a "waiting" project gets a yt_continue request,
                state "queued", and its "⏸ Waiting for you in Claude" Needs line goes.
queue_render    `ytcli render` (only on Ed's say-so in chat): a "ready" or "rendered" project gets a
                yt_render request and state "render queued". The pre-run page has no Render button.
                Refused up front while any item asks (they are listed), so a refused render never
                leaves the project in "needs you".
queue_preview   `ytcli preview` (after `ytcli set` / `drop`): a yt_apply request with no galleries, which is
                a fresh preview plus galleries for picks still open, then "ready" (never the render). From
                "ready" or "rendered", or "needs you" when what stopped was a render or a preview
                (a stopped yt_start / yt_continue is retried instead: its later steps never ran).
queue_notes     Process notes: a yt_notes request (Claude works through Ed's new notes, notes_pass.py) from
                "waiting", "ready" or "rendered"; the request's prev_state is the state the project goes back
                to. Refused when no note has anything new.
retry           ↻ Retry / `ytcli retry`: projects.retry_request (the failed request back to queue/).

A failed notes pass blocks nothing: effective_state gives the state from before it, and that is the state
queue_continue / queue_render / queue_preview / queue_notes go by (Retry still works).

Each one checks and queues under the project lock (the same .lock file edit.save uses, so edit.json is
written directly here) and is refused (JobRefused, .code 409) while a request of the project is queued,
running or parked, or when the state does not fit. A project that is not a YouTube one: ValueError.
"""
import datetime
import json
import os
import re
import sys

from . import edit, plan

try:
    import projects
except ImportError:   # the chat CLI: the mark tool's projects module sits in tools/marker
    sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'marker'))
    import projects

WAIT_PREFIX = '⏸ Waiting for you in Claude'
FOLDER_REFUSED = 'Folders of several clips come in a later update — join them into one file for now'
PREVIEW_FROM = ('ready', 'rendered')
NOTES_FROM = ('waiting', 'ready', 'rendered')
_NOTES_REQUEST = re.compile(r'-yt_notes(-\d+)?\.json$')
_PREVIEW_AFTER = re.compile(r'-yt_(render|apply)(-\d+)?\.json$')


class JobRefused(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _yt(root, slug):
    P = projects.load(root, slug)          # ValueError on a bad slug, OSError when missing
    if not isinstance(P, dict) or P.get('kind') != 'youtube':
        raise ValueError('not a YouTube project')
    return P


def _busy(root, slug):
    if projects._active_requests(root, slug):
        raise JobRefused(409, 'a job for this video is already queued or running')


def _set_job(root, slug, P, state, needs=None):
    job = dict(P.get('job') or {})
    job['state'] = state
    if needs is not None:
        job['needs'] = needs
    job['updated'] = _now()
    P['job'] = job
    projects._write(root, slug, P)


def _notes_prev_state(root, slug, name):
    """prev_state of a notes request that stopped: from failed/ (or done/, when only putting the state back
    failed), else its run folder's copy. None when there is none to trust."""
    q = os.path.join(root, 'queue')
    for path in (os.path.join(q, 'failed', name), os.path.join(q, 'done', name),
                 os.path.join(root, slug, 'runs', name[:-len('.json')], 'request.json')):
        try:
            with open(path, encoding='utf-8') as f:
                prev = json.load(f).get('prev_state')
        except (OSError, ValueError, AttributeError):
            continue
        if prev in NOTES_FROM:
            return prev
    return None


def effective_state(root, slug, job):
    """The job state, except after a failed notes pass ("needs you"): then the state from before that pass."""
    state = (job or {}).get('state')
    name = os.path.basename(str((job or {}).get('request') or ''))
    if state == 'needs you' and _NOTES_REQUEST.search(name):
        return _notes_prev_state(root, slug, name) or state
    return state


def drop_pick_lines(root, slug, gallery_ids):
    """The "Pick: ..." needs lines of these galleries go (an answer made them moot). Never fails the caller's edit."""
    gids = [g for g in gallery_ids or [] if isinstance(g, str) and g]
    if not gids:
        return
    try:
        job = projects.load(root, slug).get('job') or {}
        projects.remove_needs(root, slug, [x for x in job.get('needs') or []
                                           if isinstance(x, str) and x.startswith('Pick: ') and any(g in x for g in gids)])
    except (ValueError, OSError):
        pass


def is_notes_request(name):
    return bool(_NOTES_REQUEST.search(str(name)))


def notes_failed(job):
    """True when the job that stopped ("needs you") was a notes pass."""
    job = job or {}
    return job.get('state') == 'needs you' and is_notes_request(os.path.basename(str(job.get('request') or '')))


def notes_since(names):
    """The made_at (UTC, to the second) of the notes request among these queue file names, else None."""
    for n in names or []:
        m = _NOTES_REQUEST.search(n)
        s = re.match(r'(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)-', n)
        if m and s:
            return '%s-%s-%sT%s:%s:%s' % s.groups()
    return None


def _join_sources(root, slug, join):
    """The recordings a join takes, in order -> [source file name]. JobRefused when one cannot be joined."""
    if not isinstance(join, list) or len(join) < 2 or not all(isinstance(s, str) for s in join) \
            or len(set(join)) != len(join) or join[0] != slug:
        raise JobRefused(409, 'a join needs two or more different recordings, the first one being the one you start')
    out = []
    for s in join:
        try:
            _yt(root, s)
            P, ed = projects.load(root, s), edit.load(root, s)
        except (ValueError, OSError):
            raise JobRefused(404, 'no such recording: %s' % s)
        if (P.get('job') or {}).get('state') != 'new':
            raise JobRefused(409, 'that recording was already started or joined: %s' % s)
        if ed.get('copying') is True or isinstance(ed.get('clips'), list) or not isinstance(ed.get('source'), str):
            raise JobRefused(409, 'a recording is still copying or is a folder of clips, so it cannot be joined: %s' % s)
        _busy(root, s)
        out.append(ed['source'])
    return out


def start(root, slug, title, script, options, notes=None, join=None):
    """Store title / script / options and queue yt_start. Only from state "new". join: [slug, ...] in the order
    Ed ticked them (first = slug): the video is those recordings joined in that order; the others become "merged"."""
    _yt(root, slug)
    sources = _join_sources(root, slug, join) if join else None
    with projects._lock(root, slug):
        P = _yt(root, slug)
        _busy(root, slug)
        state = (P.get('job') or {}).get('state')
        if state != 'new':
            raise JobRefused(409, 'this video was already started (%s)' % state)
        path = os.path.join(root, slug, 'edit.json')
        ed = edit.load(root, slug)
        if ed.get('copying') is True:
            raise JobRefused(409, 'this recording is still copying into the drop folder; try again in a minute')
        if isinstance(ed.get('clips'), list):   # joining clips is Plan 3 (final review I5)
            raise JobRefused(409, FOLDER_REFUSED)
        ed.update(title=title, script=script, options=options)
        if notes:
            ed['chat_notes'] = notes
        if sources:
            ed['join'], ed['source'] = sources, sources[0]
        ed['rev'] = (ed.get('rev') if type(ed.get('rev')) is int else 0) + 1
        edit._atomic_write(path, ed)
        projects.queue_request(root, 'yt_start', slug, {})
        P['title'] = title
        _set_job(root, slug, P, 'queued')
    for other in (join or [])[1:]:
        with projects._lock(root, other):
            P2 = projects.load(root, other)
            _set_job(root, other, P2, 'merged')
    return slug


def blank_words(dur):
    """A second-by-second grid that stands in for the words of a video nobody transcribed: the editor pins everything to words."""
    n = max(1, int(-(-dur // 1)))
    return [{'w': '·', 't0': float(i), 't1': min(float(i + 1), dur), 'p': 0.0, 'blank': True} for i in range(n)]


def start_plain(root, slug, title, options, src):
    """Quick edit without the words: no job at all, the edit is ready at once. Only from state "new"."""
    if not src.get('duration'):
        raise ValueError('that recording cannot be read')
    with projects._lock(root, slug):
        P = _yt(root, slug)
        _busy(root, slug)
        if (P.get('job') or {}).get('state') != 'new':
            raise JobRefused(409, 'this video was already started')
        ed = edit.load(root, slug)
        ed.update(title=title, options=options, src=src, words=blank_words(src['duration']), lines=[])
        ed['rev'] = (ed.get('rev') if type(ed.get('rev')) is int else 0) + 1
        edit._atomic_write(os.path.join(root, slug, 'edit.json'), ed)
        P['title'] = title
        _set_job(root, slug, P, 'ready')
    return slug


def queue_continue(root, slug):
    """Queue yt_continue for a project waiting for Ed; its Waiting Needs line goes."""
    _yt(root, slug)
    with projects._lock(root, slug):
        P = _yt(root, slug)
        _busy(root, slug)
        job = P.get('job') or {}
        state = effective_state(root, slug, job)
        if state != 'waiting':
            raise JobRefused(409, 'only a video waiting for you can go on (it is %s)' % state)
        name = os.path.basename(projects.queue_request(root, 'yt_continue', slug, {}))
        needs = [n for n in job.get('needs') or [] if not (isinstance(n, str) and n.startswith(WAIT_PREFIX))]
        _set_job(root, slug, P, 'queued', needs)
    return name


def asks(ed):
    """'item N (kind): question' for every item that still asks, or that the render plan would ask about (a
    file path outside videos/library, an item all cut away); N = 1-based index in items."""
    try:
        got = plan.build(ed, True)['asks']
    except plan.NothingLeft as e:   # with no transcript and no probed length there is nothing to judge yet
        return [str(e)] if ed.get('words') or (ed.get('src') or {}).get('duration') else []
    return ['item %d (%s): %s' % (q['n'], q['kind'], q['question']) for q in got]


def _no_asks(root, slug):
    left = asks(edit.load(root, slug))
    if left:
        raise JobRefused(409, 'items still need an answer (ytcli set / drop, or a pick), then ytcli preview: %s'
                         % '; '.join(left))


def queue_render(root, slug):
    """Queue the full render (yt_render). Only on Ed's say-so; only once the preview is done and nothing asks."""
    _yt(root, slug)
    with projects._lock(root, slug):
        P = _yt(root, slug)
        _busy(root, slug)
        state = effective_state(root, slug, P.get('job'))
        if state not in ('ready', 'rendered'):
            raise JobRefused(409, 'only a video with its preview done can render (it is %s)' % state)
        _no_asks(root, slug)
        name = os.path.basename(projects.queue_request(root, 'yt_render', slug, {}))
        _set_job(root, slug, P, 'render queued')
    return name


def queue_preview(root, slug):
    """A fresh preview (yt_apply with no galleries) after Ed's chat answers; never the render."""
    _yt(root, slug)
    with projects._lock(root, slug):
        P = _yt(root, slug)
        _busy(root, slug)
        job = P.get('job') or {}
        state = effective_state(root, slug, job)
        if state == 'needs you':
            if not _PREVIEW_AFTER.search(str(job.get('request') or '')):
                raise JobRefused(409, 'the job that stopped did not finish its first pass: ytcli retry it instead')
        elif state not in PREVIEW_FROM:
            raise JobRefused(409, 'only a video past its first pass can get a new preview (it is %s)' % state)
        name = os.path.basename(projects.queue_request(root, 'yt_apply', slug, {'galleries': []}))
        _set_job(root, slug, P, 'queued')
    return name


def queue_notes(root, slug):
    """Queue the notes pass (yt_notes) for the notes Claude has not read; the project then goes back to the
    state it is in now."""
    from . import notes_pass          # here: it needs steps, which imports this module
    _yt(root, slug)
    with projects._lock(root, slug):
        P = _yt(root, slug)
        _busy(root, slug)
        state = effective_state(root, slug, P.get('job'))
        if state not in NOTES_FROM:
            raise JobRefused(409, 'notes can be processed once the first part is done and no job has stopped '
                                  '(it is %s)' % state)
        if not notes_pass.pending(edit.load(root, slug)):
            raise JobRefused(409, 'no new notes to process')
        name = os.path.basename(projects.queue_request(root, 'yt_notes', slug, {'prev_state': state}))
        _set_job(root, slug, P, 'queued')
    return name


def retry(root, slug):
    """↻ Retry: the failed request of a project that needs Ed goes back to the queue (the runner resumes it).
    A failed render is retried only once nothing asks."""
    P = _yt(root, slug)
    if re.search(r'-yt_render(-\d+)?\.json$', str((P.get('job') or {}).get('request') or '')):
        _no_asks(root, slug)
    try:
        return projects.retry_request(root, slug)
    except projects.RetryRefused as e:
        raise JobRefused(e.code, str(e))
