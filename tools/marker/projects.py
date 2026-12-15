"""Project files: one work/projects/<slug>/project.json per movie."""
import contextlib, fcntl, json, os, re, shutil, tempfile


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
    if not re.fullmatch(r'[a-z0-9-]{1,60}', slug) or slug.startswith('-'):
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
    fd = os.open(os.path.join(root, slug, '.lock'), os.O_CREAT | os.O_RDWR, 0o664)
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
    os.makedirs(root, exist_ok=True)
    n = 1
    while True:
        suffix = '' if n == 1 else '-%d' % n
        slug = base[:60 - len(suffix)].rstrip('-') + suffix
        try:
            os.mkdir(os.path.join(root, slug))
            break
        except FileExistsError:
            n += 1
    proj = {'title': title, 'kind': 'movie', 'slug': slug,
            'source': {'file': '/videos/in/' + movie}, 'filters': filters,
            'marks': [], 'words': [], 'guide_items': [], 'drafts': [], 'rev': 0,
            'job': {'state': 'queued', 'step': '', 'log': []}, 'music_tools': False}
    try:
        _write(root, slug, proj)
    except BaseException:
        shutil.rmtree(os.path.join(root, slug), ignore_errors=True)
        raise
    return proj


def list_projects(root):
    out = []
    for slug in os.listdir(root) if os.path.isdir(root) else []:
        if not os.path.isfile(os.path.join(root, slug, 'project.json')):
            continue
        try:
            p = load(root, slug)
        except (ValueError, OSError):
            continue
        out.append({'slug': slug, 'title': p.get('title', slug),
                    'state': p.get('job', {}).get('state', ''), 'rev': p.get('rev', 0)})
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
