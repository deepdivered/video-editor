"""Render plan (pure): edit.json -> what the renderer draws, all times in OUTPUT seconds.

Item times: params t0/t1 override the word times (t1 None = end of video); otherwise
words[start_word].t0 .. words[end_word].t1. Every time is clamped to [0, source duration].
Kept spans are the complement of the `ok` cut items; everything else is mapped through them.
Media files are paths under /videos/library (relative ones are joined to it) or, for Ed's items, anywhere under /videos\nexcept library/editor (item_path); anything else is an ask.
An overlay, sound, music or text item whose whole time is cut is an ask too (CUT_AWAY), never dropped.
Green screen (options.green.on): plan['green'] = {background, bg_kind, key, note}; overlays keep
params.layer ("behind" goes under the keyed Ed, "front" over him). Green off: green None, every layer "front".
Backgrounds come only from broll/backgrounds/ (BG_DIR); one not picked or anywhere else is plain dark grey
plus a Needs note ("Green screen: ..."), never an ask.
"""
import os

from . import green as green_mod
from . import mediarules
from . import look as look_mod

LIBRARY = '/videos/library'
LIB_DIRS = ('broll', 'music', 'sounds', 'intro', 'outro', 'photos', 'stickers')
SPEECH_GAP = 0.5         # words closer than this are one stretch of speech (music stays dipped)
LOWER_THIRD = {'x': 0.05, 'y': 0.72, 'w': 0.6, 'h': 0.2}
PREVIEW_W = 640
MIN_SPAN = 0.02          # kept pieces shorter than this are dropped
CUT_AWAY = 'All of this is cut out. Where should it go?'   # an item whose whole time a cut removes
LABEL_MIN = 1.5          # preview item numbers stay up at least this long
BG_DIR = 'broll/backgrounds'
OVERLAY = ('broll', 'picture')
AUDIO = ('music', 'sound')
DEFAULT_VOL = {'music': -20.0, 'sound': -6.0}
VOL_RANGE = {'music': (-40.0, 0.0), 'sound': (-30.0, 6.0)}


class NothingLeft(ValueError):
    """The cuts remove the whole video."""


class AskItems(Exception):
    """A full render was asked for while items still wait for Ed's answer."""
    def __init__(self, asks):
        super().__init__('; '.join('item %d (%s): %s' % (a['n'], a['kind'], a['question']) for a in asks))
        self.asks = asks


def _num(v, d=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return d


def _r(x):
    return round(x, 6)


def _ok_index(words, i):
    return isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(words)


def item_times(words, it, dur):
    """(t0, t1) in source seconds, clamped to [0, dur]."""
    p = it.get('params') or {}
    if 't0' in p and p['t0'] is not None:
        t0 = _num(p['t0'])
    else:
        t0 = _num(words[it['start_word']]['t0']) if _ok_index(words, it.get('start_word')) else 0.0
    if 't1' in p:
        t1 = dur if p['t1'] is None else _num(p['t1'], dur)
    else:
        t1 = _num(words[it['end_word']]['t1'], dur) if _ok_index(words, it.get('end_word')) else dur
    c = lambda t: max(0.0, min(dur, t))
    return c(t0), c(t1)


def kept_spans(cuts, dur):
    """Complement of the cut ranges within [0, dur]."""
    spans = [[0.0, dur]]
    for c0, c1 in sorted(cuts):
        nxt = []
        for a, b in spans:
            if c1 <= a or c0 >= b:
                nxt.append([a, b])
                continue
            if c0 > a:
                nxt.append([a, c0])
            if c1 < b:
                nxt.append([c1, b])
        spans = nxt
    return [[_r(a), _r(b)] for a, b in spans if b - a > MIN_SPAN]


def to_out(spans, t):
    """Source time -> output time; a time inside a cut lands on the join after it."""
    off = 0.0
    for a, b in spans:
        if t < a:
            return off
        if t <= b:
            return off + t - a
        off += b - a
    return off


def media_path(f, library=LIBRARY):
    """Absolute path of a file inside one of the library folders (broll, music, ...), or None."""
    if not isinstance(f, str) or not f.strip():
        return None
    p = os.path.normpath(f if os.path.isabs(f) else os.path.join(library, f))
    lib = library.rstrip('/')
    return p if any(p.startswith('%s/%s/' % (lib, d)) for d in LIB_DIRS) else None


def item_path(f, library=LIBRARY):
    """What Ed's items may use: media_path, or an absolute path under /videos/ (normalised) that is not under
    <library>/editor (the tools' own work files). A relative name only ever means a library folder."""
    p = media_path(f, library)
    if not p:
        if not isinstance(f, str) or not f.startswith('/'):
            return None
        p = os.path.normpath(f)
        editor = library.rstrip('/') + '/editor'
        if not p.startswith('/videos/') or p == editor or p.startswith(editor + '/'):
            return None
    # the file browser's name rules (one copy: mediarules): no dotfiles, .part, .tmp, licence files, only media
    return p if mediarules.usable_path(p[len('/videos/'):].split('/')) else None


def speech_spans(words, spans, gap=SPEECH_GAP):
    """Output-time stretches of speech: kept parts of words, merged across gaps <= gap."""
    out = []
    for w in words:
        if w.get('blank'):              # the grid of an untranscribed video is no speech
            continue
        a0, b0 = _num(w.get('t0')), _num(w.get('t1'))
        for a, b in spans:
            x, y = max(a0, a), min(b0, b)
            if y > x:
                o0, o1 = to_out(spans, x), to_out(spans, y)
                if out and o0 - out[-1][1] <= gap:
                    out[-1][1] = max(out[-1][1], o1)
                else:
                    out.append([o0, o1])
    return [[_r(a), _r(b)] for a, b in out]


def label_rows(labels):
    """Give each label the lowest row free of labels showing at the same time (labels sorted by t0)."""
    for i, l in enumerate(labels):
        used = {m['row'] for m in labels[:i] if m['t0'] < l['t1'] and l['t0'] < m['t1']}
        l['row'] = min(r for r in range(len(labels) + 1) if r not in used)
    return labels


def _box(b):
    if not isinstance(b, dict):
        return None
    try:
        x, y, w, h = (float(b[k]) for k in ('x', 'y', 'w', 'h'))
    except (KeyError, TypeError, ValueError):
        return None
    x, y = max(0.0, min(1.0, x)), max(0.0, min(1.0, y))
    w, h = max(0.0, min(1.0 - x, w)), max(0.0, min(1.0 - y, h))
    return {'x': x, 'y': y, 'w': w, 'h': h} if w > 0 and h > 0 else None


def _size(src, preview):
    w, h = int(_num(src.get('width'), 1920)) or 1920, int(_num(src.get('height'), 1080)) or 1080
    if preview:
        return PREVIEW_W, max(2, int(round(PREVIEW_W * h / w / 2)) * 2)
    return w // 2 * 2, h // 2 * 2


def green_plan(g, library=LIBRARY):
    """None when green screen is off; else {background (abs path or None), bg_kind, key (None: measured at
    render time), note (Needs line or None)}."""
    if not isinstance(g, dict) or g.get('on') is not True:
        return None
    raw = g.get('background')
    f = media_path(raw, library)
    if f and not f.startswith('%s/%s/' % (library.rstrip('/'), BG_DIR)):
        f = None
    note = None
    if f is None:
        note = ('Green screen: no background picked — used plain dark grey' if not raw else
                'Green screen: background not found in %s (%s) — used plain dark grey' % (BG_DIR, raw))
    return {'background': f, 'bg_kind': ('picture' if green_mod.is_picture(f) else 'video') if f else None,
            'key': None, 'note': note}


def cover_plan(v, spans, library=LIBRARY):
    """The cover image for a full render: {"file": path}, {"t": output time, without the intro}, {"missing": name}, or None."""
    if not isinstance(v, dict):
        return None
    if 'file' in v:
        f = item_path(v['file'], library)
        if f is None or mediarules.kind_of(f) != 'picture':
            return {'missing': os.path.basename(str(v['file']))}
        return {'file': f}
    t = v.get('t')
    return {'t': _r(to_out(spans, _num(t)))} if isinstance(t, (int, float)) and not isinstance(t, bool) else None


def build(ed, preview, src=None, library=LIBRARY):
    """The render plan. src = {"path","duration","width","height","fps"} (probed); missing values fall back
    to ed["src"], then the last word's end / 1920x1080 / 30 fps. Raises AskItems for a full render with asks."""
    src = dict(ed.get('src') or {}, **(src or {}))
    words = ed.get('words') or []
    dur = _num(src.get('duration'), 0.0) or (max((_num(w.get('t1')) for w in words), default=0.0))
    path = src.get('path') or ed.get('source') or ''
    if path and not os.path.isabs(path):
        path = '/videos/in/youtube/' + path
    if ed.get('joined'):          # several recordings joined in Ed's order (steps.ensure_joined): the joined file is the recording
        path = ed['joined']
    if ed.get('graded'):          # the AutoAdjust-graded copy of the recording (grade.py): same timeline
        path = ed['graded']
    opts = ed.get('options') or {}
    W, H = _size(src, preview)
    gr = green_plan(opts.get('green'), library)
    asks, cuts, mutes_src, rest = [], [], [], []
    for n, it in enumerate(ed.get('items') or [], 1):
        kind = it.get('kind')
        if it.get('status') == 'ask':
            asks.append({'n': n, 'kind': kind, 'question': it.get('question') or ''})
            continue
        t0, t1 = item_times(words, it, dur)
        if kind == 'cut':
            if t1 > t0:
                cuts.append((t0, t1))
            rest.append((n, it, t0, t1))
        elif kind == 'mute':
            if t1 > t0:
                mutes_src.append((t0, t1))
            rest.append((n, it, t0, t1))
        else:
            rest.append((n, it, t0, t1))
    spans = kept_spans(cuts, dur)
    if not spans:
        raise NothingLeft('the cuts remove the whole video')
    total = _r(sum(b - a for a, b in spans))
    o = lambda t: _r(to_out(spans, t))

    overlays, texts, audio, labels = [], [], [], []
    intro = outro = None
    for n, it, t0, t1 in rest:
        kind, p = it.get('kind'), it.get('params') or {}
        a, b = o(t0), o(t1)
        lab_t0, lab_t1 = a, b
        if kind == 'cut':
            lab_t1 = a
        elif kind in OVERLAY + AUDIO + ('intro', 'outro'):
            f = item_path(p.get('file'), library)
            if f is None:
                asks.append({'n': n, 'kind': kind, 'question': 'File not in the videos folder: %s' % (p.get('file') or '(none)')})
                continue
            if kind in ('intro', 'outro'):
                entry = {'n': n, 'kind': kind, 'file': f}
                if kind == 'intro' and intro is None:
                    intro = entry
                elif kind == 'outro' and outro is None:
                    outro = entry
                continue
            if b - a <= MIN_SPAN:
                if t1 - t0 > MIN_SPAN:   # all of it is cut: asked, never dropped silently (final review I3)
                    asks.append({'n': n, 'kind': kind, 'question': CUT_AWAY})
                continue
            if kind in OVERLAY:
                overlays.append({'n': n, 'kind': kind, 'file': f, 'box': _box(p.get('box') or p.get('pos')),
                                 't0': a, 't1': b, 'sound': p.get('sound') is True and kind == 'broll',
                                 'layer': 'behind' if gr and p.get('layer') == 'behind' else 'front'})
            else:
                lo, hi = VOL_RANGE[kind]
                audio.append({'n': n, 'kind': kind, 'file': f, 't0': a, 't1': b,
                              'vol': max(lo, min(hi, _num(p.get('vol'), DEFAULT_VOL[kind])))})
        elif kind == 'text':
            text = str(p.get('text') or '').strip()
            if not text:
                continue
            if b - a <= MIN_SPAN:
                if t1 - t0 > MIN_SPAN:
                    asks.append({'n': n, 'kind': kind, 'question': CUT_AWAY})
                continue
            texts.append({'n': n, 'text': text, 'box': _box(p.get('box')) or dict(LOWER_THIRD), 't0': a, 't1': b})
        labels.append({'text': '%d %s' % (n, kind), 't0': lab_t0, 't1': lab_t1})
    for q in asks:
        it = (ed.get('items') or [])[q['n'] - 1]
        t0, _ = item_times(words, it, dur)
        labels.append({'text': '%d %s ?' % (q['n'], q['kind']), 't0': o(t0), 't1': o(t0)})
    asks.sort(key=lambda q: q['n'])
    if asks and not preview:
        raise AskItems(asks)
    overlays.sort(key=lambda x: (x['t0'], x['n']))   # applied in this order within each layer
    labels = [dict(l, t1=_r(min(total, max(l['t1'], l['t0'] + LABEL_MIN)))) for l in labels] if preview else []
    labels.sort(key=lambda l: l['t0'])
    label_rows(labels)

    captions = []
    if opts.get('captions'):
        for ln in ed.get('lines') or []:
            text = str(ln.get('text') or '').strip()
            if not text or text == '[no speech]':
                continue
            a = o(max(0.0, min(dur, _num(ln.get('start')))))
            b = o(max(0.0, min(dur, _num(ln.get('end')))))
            if b - a > MIN_SPAN:
                captions.append({'text': text, 't0': a, 't1': b})

    lk = ed.get('look')
    look = '' if opts.get('look') is False else (lk if isinstance(lk, str) else look_mod.filter(lk))

    return {'version': 1, 'preview': bool(preview), 'title': ed.get('title') or 'video',
            'src': {'path': path, 'duration': dur, 'width': src.get('width'), 'height': src.get('height'),
                    'fps': _num(src.get('fps'), 30.0) or 30.0},
            'W': W, 'H': H, 'spans': spans, 'duration': total, 'speech': speech_spans(words, spans),
            'mutes': [[o(a), o(b)] for a, b in sorted(mutes_src) if o(b) - o(a) > MIN_SPAN],
            'look': look, 'overlays': overlays, 'texts': texts, 'captions': captions, 'labels': labels,
            'audio': audio, 'intro': intro, 'outro': outro, 'asks': asks, 'green': gr,
            'cover': None if preview else cover_plan(ed.get('cover'), spans, library)}
