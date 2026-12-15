"""Pure rules shared by auto_blur.py (kept free of cv2/numpy so they can be tested on the host)."""


def skip_own_tracking(doc):
    """True when detector blurs come from the marks file, so auto_blur must not track its own.
    auto_loaded means the mark tool already loaded them once; any Ed deleted stay deleted."""
    marks = doc.get('marks') or []
    return bool(doc.get('auto_loaded')) or any(m.get('auto') for m in marks)


EFFECTS = ('mb', 'b', 'm', 'k')
SHAPES = ('oval', 'rect')
RANGES = {'cell': (1, 1000), 'sigma': (0, 1000), 'darken': (0, 1), 'pad': (0, 100), 'feather': (0, 1000)}
NUM_KEYS = tuple(RANGES)
LOOK_KEYS = ('effect', 'cell', 'sigma', 'darken', 'feather')


def clean_style(d):
    """Only known keys with sane values: numbers finite and >= 0, effect/shape from the known lists."""
    if not isinstance(d, dict):
        return {}
    out = {}
    for k in NUM_KEYS:
        if k in d and not isinstance(d[k], bool):
            try:
                v = float(d[k])
            except (TypeError, ValueError):
                continue
            lo, hi = RANGES[k]
            if v == v and lo <= v <= hi:
                out[k] = v
    if d.get('effect') in EFFECTS:
        out['effect'] = d['effect']
    if d.get('shape') in SHAPES:
        out['shape'] = d['shape']
    return out


def merge_style(base, own):
    """A blur's own look (Mark tool > Blur look > This blur) over the default; only look keys apply."""
    c = clean_style(own)
    return dict(base, **{k: c[k] for k in LOOK_KEYS if k in c})
