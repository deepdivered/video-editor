"""lookmodel: Ed's Color Lab bars <-> pixels. lab.js implements the same maths (tests/golden.json pins both).

Bars (each -100..100, 0 = flat): brightness, contrast, gamma, saturation, warmth, tint, highlights, shadows.
Per-channel part (curves): brightness, contrast, gamma, shadows, highlights, warmth, tint -> [B, G, R] tables of 256 ints.
Then saturation mixes channels (luma Rec.709): see apply / cube. All images are BGR uint8 (cv2 order)."""
import numpy as np

BARS = ("brightness", "contrast", "gamma", "saturation", "warmth", "tint", "highlights", "shadows")


def flat():
    return {k: 0 for k in BARS}


def _bars(bars):
    out = flat()
    for k, v in (bars or {}).items():
        if k not in out:
            raise ValueError("unknown bar %r" % (k,))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not -100 <= v <= 100:
            raise ValueError("bar %s must be a number from -100 to 100" % k)
        out[k] = float(v)
    return out


def _channel(b, gain):
    x = np.arange(256) / 255.0
    x = x + 0.25 * b["brightness"] / 100.0
    x = 0.5 + (x - 0.5) * 2.0 ** (b["contrast"] / 70.0)
    x = np.clip(x, 0.0, 1.0) ** (1.0 / 2.0 ** (b["gamma"] / 100.0))
    x = x + 0.7 * b["shadows"] / 100.0 * x * (1 - x) ** 2 + 0.7 * b["highlights"] / 100.0 * x ** 2 * (1 - x)
    x = np.clip(x * gain, 0.0, 1.0)
    return np.maximum.accumulate(np.rint(x * 255.0)).astype(int)


def curves(bars):
    """[[B x256], [G x256], [R x256]] ints 0..255 (same layout as keep/look-curves)."""
    b = _bars(bars)
    w, t = b["warmth"] / 100.0, b["tint"] / 100.0
    gains = (1 - 0.15 * w + 0.075 * t, 1 - 0.15 * t, 1 + 0.15 * w + 0.075 * t)    # B, G, R
    return [_channel(b, g).tolist() for g in gains]


def _saturate(rgbf, sat):
    """rgbf (..., 3) floats 0..1 in B,G,R order."""
    if sat == 0:
        return rgbf
    lum = 0.0722 * rgbf[..., 0] + 0.7152 * rgbf[..., 1] + 0.2126 * rgbf[..., 2]
    return np.clip(lum[..., None] + (rgbf - lum[..., None]) * (1 + sat / 100.0), 0.0, 1.0)


def apply(bars, img):
    b = _bars(bars)
    c = [np.asarray(ch, np.uint8) for ch in curves(b)]
    out = np.stack([c[i][img[..., i]] for i in range(3)], -1)
    if b["saturation"] != 0:
        out = np.rint(_saturate(out / 255.0, b["saturation"]) * 255.0).astype(np.uint8)
    return out


def cube(bars, n=33):
    """3D LUT lut[b, g, r, c] (c = r, g, b), floats 0..1, the layout grade_worker.write_cube writes.
    bars: one bars dict, or a list of them applied in order (an auto tool's fitted levels, then Ed's own bars on top)."""
    layers = bars if isinstance(bars, (list, tuple)) else [bars]
    ax = np.linspace(0, 1, n)
    b_, g_, r_ = np.meshgrid(ax, ax, ax, indexing="ij")
    bgr = np.stack([b_, g_, r_], -1)
    for layer in layers:
        b = _bars(layer)
        c = curves(b)
        bgr = np.stack([np.interp(bgr[..., i] * 255.0, np.arange(256), np.asarray(c[i], float)) / 255.0 for i in range(3)], -1)
        bgr = _saturate(bgr, b["saturation"])
    return np.clip(bgr[..., ::-1], 0.0, 1.0)


def fit_bars(before, after, samples=6000):
    """Bars whose apply() best reproduces `after` from `before` (BGR uint8 images); ints."""
    from scipy.optimize import minimize
    rs = np.random.RandomState(0)
    x = before.reshape(-1, 3)
    y = after.reshape(-1, 3).astype(float)
    if len(x) > samples:
        idx = rs.choice(len(x), samples, replace=False)
        x, y = x[idx], y[idx]
    x = x[None]

    def loss(v):
        return float(np.abs(apply(dict(zip(BARS, v)), x)[0].astype(float) - y).mean())

    v = np.zeros(len(BARS))
    for _ in range(2):
        v = minimize(loss, v, method="Powell", bounds=[(-100, 100)] * len(BARS),
                     options={"xtol": 0.5, "ftol": 1e-3}).x
    return {k: int(round(float(np.clip(a, -100, 100)))) for k, a in zip(BARS, v)}


def summary(c):
    """Numbers for the cross-video consistency log: black/white points, midtone, colour lean (B, G, R mid minus mean mid)."""
    mids = [ch[128] for ch in c]
    m = sum(mids) / 3.0
    return {"black": round(sum(ch[0] for ch in c) / 3.0, 1), "white": round(sum(ch[255] for ch in c) / 3.0, 1),
            "mid": round(m, 1), "lean": [round(v - m, 1) for v in mids]}


DETAIL = ("sharpness", "definition")
# sharpness = fine detail (small 5x5 neighbourhood, up to 1.5); definition = local contrast / clarity (large 13x13 neighbourhood, up to 0.8).
# Both work on brightness only. Negative values soften. lab.js mirrors this as a box blur so the preview matches ffmpeg's unsharp.
DETAIL_SIZE = {"sharpness": (5, 1.5), "definition": (13, 0.8)}


def clean_detail(d):
    """The detail sliders of a side: {} when both are 0, else {name: int -100..100}. ValueError on anything else."""
    if d is None:
        return {}
    if not isinstance(d, dict) or set(d) - set(DETAIL):
        raise ValueError("detail may only have sharpness and definition")
    out = {}
    for k, v in d.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not -100 <= v <= 100:
            raise ValueError("%s must be a number from -100 to 100" % k)
        if round(v):
            out[k] = int(round(v))
    return out


def unsharp_args(d):
    """ffmpeg filter text for the detail sliders ('' when both are 0): luma-only unsharp, one stage per slider."""
    stages = []
    for k in DETAIL:
        v = (d or {}).get(k, 0)
        if v:
            size, top = DETAIL_SIZE[k]
            stages.append("unsharp=lx=%d:ly=%d:la=%g:cx=%d:cy=%d:ca=0" % (size, size, round(v / 100.0 * top, 4), size, size))
    return ",".join(stages)
