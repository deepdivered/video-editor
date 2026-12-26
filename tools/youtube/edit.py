"""YouTube edit model: project.json + edit.json per project folder (items pinned to word indexes)."""
import contextlib, fcntl, json, math, os, re, shutil, tempfile

DIR_MODE = 0o2775
KINDS = ("cut", "mute", "picture", "text", "broll", "sound", "music", "intro", "outro")
STATUSES = ("ok", "ask")
BYS = ("claude", "ed", "script")
SOURCES = ("silence", "filler", "sniff", "code", "claude", "ed", "trim")


MAX_TEXT = 2000
MIN_BOX = 0.05


class StaleRev(Exception):
    def __init__(self, rev):
        super().__init__("stale rev; stored rev is %s" % rev)
        self.rev = rev


def _slugify(title):
    s = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:60].strip('-')
    return s or 'project'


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


def _dir(root, slug):
    if not isinstance(slug, str) or not re.fullmatch(r'[a-z0-9-]{1,60}', slug) or slug.startswith('-'):
        raise ValueError("bad slug")
    return os.path.join(root, slug)


def new_project(root, title, source, options):
    """Create <root>/<slug>/{project.json,edit.json}; slug gets -2, -3... when taken."""
    base = _slugify(title)
    os.makedirs(root, exist_ok=True)
    n = 1
    while True:
        suffix = '' if n == 1 else '-%d' % n
        slug = base[:60 - len(suffix)].rstrip('-') + suffix
        d = os.path.join(root, slug)
        try:
            os.mkdir(d)
            break
        except FileExistsError:
            n += 1
    os.chmod(d, DIR_MODE)
    try:
        _atomic_write(os.path.join(d, 'edit.json'), {
            'title': title, 'source': source, 'options': options, 'script': None, 'rev': 1,
            'words': [], 'lines': [], 'items': [], 'deleted': [], 'look': None})
        _atomic_write(os.path.join(d, 'project.json'), {
            'kind': 'youtube', 'title': title, 'slug': slug, 'rev': 1, 'marks': [],
            'source': {'file': '/videos/in/youtube/' + source},
            'job': {'state': 'new', 'step': '', 'log': [], 'needs': []}})
    except BaseException:
        shutil.rmtree(d, ignore_errors=True)
        raise
    return slug


def load(root, slug):
    with open(os.path.join(_dir(root, slug), 'edit.json')) as f:
        return json.load(f)


@contextlib.contextmanager
def _lock(root, slug):
    fd = os.open(os.path.join(_dir(root, slug), '.lock'), os.O_CREAT | os.O_RDONLY, 0o664)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def save(root, slug, ed, rev):
    """Write ed if the stored rev is still `rev`; returns the new rev, else raises StaleRev."""
    path = os.path.join(_dir(root, slug), 'edit.json')
    with _lock(root, slug):
        with open(path) as f:
            stored = json.load(f).get('rev')
        if stored != rev:
            raise StaleRev(stored)
        ed['rev'] = rev + 1
        _atomic_write(path, ed)
    return rev + 1


def add_item(ed, kind, start_word, end_word, **fields):
    """Append an item; None when the same kind+span is in ed['deleted'] (Ed removed it, it stays gone)."""
    if kind not in KINDS:
        raise ValueError("bad kind %r" % (kind,))
    for d in ed.get('deleted', []):
        if (d.get('kind'), d.get('start_word'), d.get('end_word')) == (kind, start_word, end_word):
            return None
    item = {'kind': kind, 'start_word': start_word, 'end_word': end_word, 'params': {},
            'status': 'ok', 'question': '', 'by': 'claude', 'source': 'claude'}
    item.update(fields)
    if item['status'] not in STATUSES:
        raise ValueError("bad status %r" % (item['status'],))
    if 'id' not in item:
        item['id'] = next_id(ed, 'i')
    else:
        keep_id(ed, 'i', item['id'])
    ed['items'].append(item)
    return item


_LISTS = {'i': 'items', 'n': 'notes'}


def _num(prefix, v):
    m = re.fullmatch(prefix + r'(\d+)', str(v))
    return int(m.group(1)) if m else 0


def next_id(ed, prefix):
    """A new id 'i<N>' (items) or 'n<N>' (notes): above every existing id and above every id ever handed out
    (ed['last_ids'][prefix]), so a deleted item's or note's id is never given to another one."""
    if prefix not in _LISTS:
        raise ValueError("bad id prefix %r" % (prefix,))
    last = ed.get('last_ids')
    if not isinstance(last, dict):
        last = ed['last_ids'] = {}
    old = last.get(prefix)
    top = max([_num(prefix, x.get('id')) for x in ed.get(_LISTS[prefix]) or []]
              + [old if isinstance(old, int) and not isinstance(old, bool) else 0])
    last[prefix] = top + 1
    return '%s%d' % (prefix, top + 1)


def keep_id(ed, prefix, iid):
    """Raise the high-water mark to cover an id that comes back (undo of a delete); it never falls."""
    n = _num(prefix, iid)
    last = ed.get('last_ids')
    if not isinstance(last, dict):
        last = ed['last_ids'] = {}
    old = last.get(prefix)
    old = old if isinstance(old, int) and not isinstance(old, bool) else 0
    if n > old:
        last[prefix] = n


def box_value(v):
    """A box {x, y, w, h} of fractions of the picture, rounded to 4 places; ValueError when it is not one."""
    bad = ValueError("box must be x, y, w, h as fractions of the picture, at least %g wide and high, inside it" % MIN_BOX)
    if not isinstance(v, dict) or any(k not in v for k in ("x", "y", "w", "h")):
        raise bad
    n = {}
    for k in ("x", "y", "w", "h"):
        f = v[k]
        try:
            ok = not isinstance(f, bool) and isinstance(f, (int, float)) and math.isfinite(f)
            n[k] = round(float(f), 4) if ok else None
        except OverflowError:
            ok = False
        if not ok:
            raise bad
    if n["x"] < 0 or n["y"] < 0 or n["w"] < MIN_BOX or n["h"] < MIN_BOX or n["x"] + n["w"] > 1.001 or n["y"] + n["h"] > 1.001:
        raise bad
    return n


def item_text(v):
    """Text for an on-screen text item: 1..MAX_TEXT characters and not only spaces; ValueError otherwise."""
    if not isinstance(v, str) or not 1 <= len(v) <= MAX_TEXT:
        raise ValueError("text must be 1..%d characters" % MAX_TEXT)
    if not v.strip():
        raise ValueError("type the text first")
    return v
