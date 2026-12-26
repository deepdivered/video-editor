"""Picture look: bounded auto fix from measured signalstats (pure; no ffmpeg here).

Ed, Dec 18 2026: the first version (eq brightness added over the whole frame, measured with black bars in it)
"made it worse": bars went grey-green and a white wall blew out. So: the step measures only the picture
(steps crops black bars first), brightness moves by gamma only (black stays black, white stays white),
footage within OK_Y of the target is left alone, and the colour shift is small.
"""
import math

KEYS = ('YAVG', 'YMIN', 'YMAX', 'UAVG', 'VAVG')
TARGET_Y = 110.0
OK_Y = 30.0          # |YAVG - TARGET_Y| below this: no brightness change
MAX_GAMMA = 1.2      # gamma in 1/MAX_GAMMA .. MAX_GAMMA
TARGET_RANGE = 200.0
MAX_CONTRAST = 1.1
SATURATION = 1.05   # fixed; never above the 1.15 cap
MAX_SAT = 1.15
MAX_BALANCE = 0.05
OK_UV = 4.0          # |UAVG/VAVG - 128| below this: no colour shift


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _n(x):
    s = f"{x:.3f}".rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def measure(samples):
    """Average each signalstats key over per-frame dicts; None when empty."""
    if not samples:
        return None
    return {k: sum(float(s[k]) for s in samples) / len(samples) for k in KEYS}


def _gamma(y):
    if abs(y - TARGET_Y) < OK_Y:
        return 1.0
    y = _clamp(y, 1.0, 254.0)
    g = math.log(y / 255.0) / math.log(TARGET_Y / 255.0)
    return round(_clamp(g, 1.0 / MAX_GAMMA, MAX_GAMMA), 3)


def _balance(avg):
    d = avg - 128.0
    return 0.0 if abs(d) < OK_UV else _clamp(-d / 255.0, -MAX_BALANCE, MAX_BALANCE)


def filter(m):
    """One ffmpeg filter chain (eq gamma/contrast/saturation, colorbalance, hqdn3d, unsharp); "" when m is None."""
    if not m:
        return ""
    rng = max(m['YMAX'] - m['YMIN'], 1.0)
    contrast = _clamp(TARGET_RANGE / rng, 1.0, MAX_CONTRAST)
    sat = min(SATURATION, MAX_SAT)
    return ",".join([
        f"eq=gamma={_n(_gamma(m['YAVG']))}:contrast={_n(contrast)}:saturation={_n(sat)}",
        f"colorbalance=rm={_n(_balance(m['VAVG']))}:bm={_n(_balance(m['UAVG']))}",
        "hqdn3d=1.5:1.5:6:6",
        "unsharp=5:5:0.4",
    ])
