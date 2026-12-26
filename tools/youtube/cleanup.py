"""Clean-up finders: silences, fillers, sniffs. Pure functions over word lists
(`{"w","t0","t1","p"}` sorted by t0); no ffmpeg here, bursts are passed in."""
from . import script

FILLERS = {"um", "uh", "umm", "uhh", "er", "erm", "hmm"}
SNIFF_MIN, SNIFF_MAX = 0.1, 0.6   # burst length limits, seconds
SNIFF_MARGIN = 0.05               # kept clear of the neighbouring words
_EPS = 1e-6


def _r(x):
    return round(x, 6)


def silences(words, min_gap=0.5, keep=0.15):
    """Spans to cut: gaps between words longer than min_gap, leaving keep s each side."""
    out = []
    for prev, nxt in zip(words, words[1:]):
        a, b = prev['t1'], nxt['t0']
        if b - a > min_gap + _EPS:
            out.append((_r(a + keep), _r(b - keep)))
    return out


def fillers(words):
    """Indexes (ascending) of um/uh-type words."""
    return [i for i, w in enumerate(words) if script.norm(w['w']) in FILLERS]


def sniffs(words, bursts):
    """Burst spans safe to mute: only between two words, clipped to keep
    SNIFF_MARGIN from each; dropped if nothing remains or a word overlaps."""
    out = []
    for t0, t1 in bursts:
        if not (SNIFF_MIN - _EPS <= t1 - t0 <= SNIFF_MAX + _EPS):
            continue
        if any(w['t0'] < t1 and w['t1'] > t0 for w in words):
            continue
        prev = [w for w in words if w['t1'] <= t0]
        nxt = [w for w in words if w['t0'] >= t1]
        if not prev or not nxt:
            continue
        lo = max(t0, max(w['t1'] for w in prev) + SNIFF_MARGIN)
        hi = min(t1, min(w['t0'] for w in nxt) - SNIFF_MARGIN)
        if hi - lo > _EPS:
            out.append((_r(lo), _r(hi)))
    return out
