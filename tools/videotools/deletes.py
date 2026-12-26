"""Deletes: the only videotools action that needs Ed's tap, through his existing approval app.

A delete tool called without a request id checks the guard, files a request with the approver
(POST /api/requests; command "videotools delete project <slug>" / "videotools delete file <path>") and says
"waiting for Ed's tap, request id X". Called again with that id it polls the approver; only "approved" (or
"executed") deletes, once. The item is MOVED into videotools-trash/ next to the projects root (the undo text
says where), not erased. denied / expired / unknown ids are refused.

Allowed: one regular file under the youtube drop folder (videos/in/youtube) or under library broll / music /
sounds; or a whole YouTube project folder projects/<slug>. Everything is checked on the realpath (so ".." and
symlinks cannot escape) and again right before deleting. A root itself, a directory, or anything else: refused.
The approver URL (VT_APPROVER_URL) and token file (VT_APPROVER_TOKEN_FILE) are read only here; the token is
never printed or logged.
"""
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

import editorconf      # tools/ is on the path (tools.py, server.py)

TTL = 15 * 60
NOW = time.time
CONTAINER_MAP = (('/videos/library', 'library'), ('/videos/in/youtube', 'drop'))
LIB_DIRS = ('broll', 'music', 'sounds')
ID_RE = re.compile(r'[a-f0-9]{12}')
SLUG_RE = re.compile(r'[a-z0-9-]{1,60}')
APPROVER_URL = 'http://172.31.0.2:8080'     # approver container on docker network hal9000-ops_approve
TOKEN_FILE = editorconf.CONFIG + '/video-editor/secrets/approver.token'
GOOD = ('approved', 'executed')
BAD = ('denied', 'expired')


class DeleteRefused(Exception):
    pass


# -- guards -----------------------------------------------------------------------------------------------
def _roots(cfg):
    return [os.path.realpath(cfg.drop)] + [os.path.realpath(os.path.join(cfg.library, d)) for d in LIB_DIRS]


def _map_container(cfg, path):
    for prefix, which in CONTAINER_MAP:
        if path == prefix or path.startswith(prefix + '/'):
            base = cfg.library if which == 'library' else cfg.drop
            return base + path[len(prefix):]
    return path


def check_file(cfg, path):
    """The realpath of a deletable file, or DeleteRefused."""
    if not isinstance(path, str) or not path.strip() or '\0' in path:
        raise DeleteRefused('give the full path of one file')
    path = _map_container(cfg, path.strip())
    if not os.path.isabs(path):
        raise DeleteRefused('give the full path of one file')
    rp = os.path.realpath(path)
    roots = _roots(cfg)
    if rp in roots:
        raise DeleteRefused('that is a protected folder itself')
    if not any(rp.startswith(r + os.sep) for r in roots):
        raise DeleteRefused('not in a deletable place (only videos/in/youtube and library broll, music, sounds)')
    if not os.path.isfile(rp):
        raise DeleteRefused('no such file (folders are not deleted this way)')
    return rp


def check_project(cfg, slug):
    """The realpath of a deletable YouTube project folder, or DeleteRefused."""
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug) or slug.startswith('-'):
        raise DeleteRefused('bad project name')
    p = os.path.join(cfg.root, slug)
    root_rp = os.path.realpath(cfg.root)
    if os.path.islink(p) or not os.path.isdir(p) or os.path.realpath(p) != os.path.join(root_rp, slug):
        raise DeleteRefused('no such project')
    try:
        with open(os.path.join(p, 'project.json'), encoding='utf-8') as f:
            if json.load(f).get('kind') != 'youtube':
                raise DeleteRefused('not a YouTube project')
    except (OSError, ValueError, AttributeError):
        raise DeleteRefused('no such project')
    return os.path.realpath(p)


# -- local records (bind an approver request id to what it was filed for; one use) --------------------------
def pending_dir(cfg):
    return os.path.join(os.path.dirname(cfg.root.rstrip('/')), 'videotools-pending')


def trash_dir(cfg):
    return os.path.join(os.path.dirname(cfg.root.rstrip('/')), 'videotools-trash')


def _rec_file(pdir, rid):
    if not isinstance(rid, str) or not ID_RE.fullmatch(rid):
        raise DeleteRefused('bad request id')
    return os.path.join(pdir, rid + '.json')


def _save(pdir, rec):
    os.makedirs(pdir, mode=0o700, exist_ok=True)
    f = _rec_file(pdir, rec['id'])
    with open(f + '.tmp', 'w', encoding='utf-8') as fh:
        json.dump(rec, fh)
    os.replace(f + '.tmp', f)


def _load(pdir, rid):
    try:
        with open(_rec_file(pdir, rid), encoding='utf-8') as f:
            rec = json.load(f)
    except (OSError, ValueError):
        raise DeleteRefused('no such request (it may have been used already)')
    if not isinstance(rec, dict) or rec.get('id') != rid:
        raise DeleteRefused('no such request')
    return rec


# -- the approval app ---------------------------------------------------------------------------------------
class ApproverError(Exception):
    pass


def _token():
    path = os.environ.get('VT_APPROVER_TOKEN_FILE') or TOKEN_FILE
    try:
        with open(path, encoding='utf-8') as f:
            t = f.read().strip()
    except (OSError, UnicodeDecodeError):
        raise ApproverError('the approval app token file cannot be read')
    if not t:
        raise ApproverError('the approval app token file is empty')
    return t


def _docker_ip():
    """The approver's IP on hal9000-ops_approve (it changes when the container is recreated), or ''."""
    try:
        r = subprocess.run(['docker', 'inspect', '-f',
                            '{{(index .NetworkSettings.Networks "hal9000-ops_approve").IPAddress}}',
                            'hal9000-ops-approver-1'], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ''
    ip = r.stdout.strip() if r.returncode == 0 else ''
    return ip if re.fullmatch(r'\d{1,3}(\.\d{1,3}){3}', ip) else ''


def _base_url():
    env = os.environ.get('VT_APPROVER_URL')
    if env:
        return env.rstrip('/')
    ip = _docker_ip()
    return 'http://%s:8080' % ip if ip else APPROVER_URL


def _call(method, path, body=None):
    url = _base_url() + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        'Authorization': 'Bearer ' + _token(), 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ApproverError('the approval app refused the token (HTTP %d)' % e.code)
        if e.code == 404:
            raise ApproverError('the approval app does not know that request')
        raise ApproverError('the approval app answered HTTP %d' % e.code)
    except (urllib.error.URLError, OSError, ValueError):
        raise ApproverError('the approval app is not reachable')


def _rel(cfg, target):
    """target as a path under videos/ for the approval text."""
    for base in (os.path.dirname(os.path.realpath(cfg.library)), os.path.dirname(os.path.dirname(os.path.realpath(cfg.drop)))):
        if target.startswith(base + os.sep):
            return os.path.relpath(target, base)
    return os.path.basename(target)


# -- the tools --------------------------------------------------------------------------------------------
def _perform(cfg, kind, check, arg, rid, again):
    pdir = pending_dir(cfg)
    try:
        target = check(cfg, arg)
        if not rid:
            if kind == 'project':
                _not_active(cfg, arg)
            name = arg if kind == 'project' else _rel(cfg, target)
            if re.search(r'[\x00-\x1f\x7f]', name):
                raise DeleteRefused('that name has control characters')
            tag = secrets.token_hex(6)
            dest = os.path.join(trash_dir(cfg), '%s-%s' % (tag, os.path.basename(target)))
            r = _call('POST', '/api/requests', {
                'command': 'videotools delete %s %s' % (kind, name),
                'reason': 'Chat Claude wants to delete the %s %s (via the videotools connector). It is moved to '
                          'the trash folder, not erased.' % ('YouTube project' if kind == 'project' else 'file', name),
                'undo': 'mv %s %s' % (shlex.quote(dest), shlex.quote(target))})
            if not isinstance(r, dict) or not r.get('id'):
                raise ApproverError('the approval app gave no request id')
            aid = secrets.token_hex(6)      # our handle for it; the approver's own id stays in the record
            _save(pdir, {'id': aid, 'approver_id': r['id'], 'kind': kind, 'target': target, 'dest': dest,
                         'created': NOW()})
            return ("waiting for Ed's tap in the approval app, request id %s. When he has tapped, call %s again "
                    "with request_id=%s (valid 15 minutes)" % (aid, again, aid))
        rec = _load(pdir, rid)
        if NOW() > rec['created'] + TTL:
            _drop(pdir, rid)
            raise DeleteRefused('request expired (15 minutes); ask again')
        if rec['kind'] != kind or rec['target'] != target:
            raise DeleteRefused('that request id is for something else')
        st = _call('GET', '/api/requests/%s' % urllib.parse.quote(str(rec['approver_id']), safe=''))
        status = st.get('status') if isinstance(st, dict) else None
        if status in BAD:
            _drop(pdir, rid)
            raise DeleteRefused('Ed %s it; nothing deleted' % ('denied' if status == 'denied' else 'let it expire'))
        if status not in GOOD:
            return "still waiting for Ed's tap (status: %s); nothing deleted yet" % status
        _drop(pdir, rid)                                   # one use: gone before the delete runs
        if kind == 'project':
            _not_active(cfg, arg)
        os.makedirs(trash_dir(cfg), mode=0o700, exist_ok=True)
        shutil.move(target, rec['dest'])
        return 'deleted %s (moved to %s; undo: move it back)' % (arg if kind == 'project' else target, rec['dest'])
    except DeleteRefused as e:
        return 'error: %s' % e
    except ApproverError as e:
        return 'error: %s; nothing deleted' % e
    except OSError as e:
        return 'error: could not delete (%s)' % type(e).__name__


def _drop(pdir, rid):
    try:
        os.unlink(_rec_file(pdir, rid))
    except OSError:
        pass


def _not_active(cfg, slug):
    import projects
    if projects._active_requests(cfg.root, slug):
        raise DeleteRefused('a job for this project is queued or running; wait for it first')


def file_tool(cfg, path, request_id=''):
    return _perform(cfg, 'file', check_file, path, request_id, 'delete_file')


def project_tool(cfg, slug, request_id=''):
    return _perform(cfg, 'project', check_project, slug, request_id, 'yt_delete_project')
