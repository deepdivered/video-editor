"""Pan maths of the mark tool, ported from tools/marker/review.js (pure, no I/O).

RV.pictureArea -> picture_area, RV.panEdge -> pan_edge, RV.panSize -> pan_size,
RV.panCrop -> pan_crop. Same operations in the same order, JS rounding
(Math.round: halves go up), so the draft crops each P frame exactly like the
mark tool's pan preview. tests/test_pan.py runs the JS on the same cases.

A P mark keeps its dots in m["pts"] (entries without "w"; entries with "w"
are blur keyframes): {t, x, y, dir?, fx?, fy?}, x/y fractions of the frame.
"""
import math


def js_round(v):
    """JS Math.round: nearest integer, halves toward +infinity."""
    r = math.floor(v)
    return r + 1 if v - r >= 0.5 else r


def _r6(v):
    return js_round(v * 1e6) / 1e6


def _dots(m):
    return [p for p in ((m or {}).get("pts") or []) if not p.get("w")]


def _glide(K, t):
    """K sorted by t, each {t, x, y}: position at t, held before the first and after the last."""
    if t <= K[0]["t"]:
        return K[0]
    for i in range(len(K) - 1):
        if K[i]["t"] <= t < K[i + 1]["t"]:
            w = (t - K[i]["t"]) / (K[i + 1]["t"] - K[i]["t"])
            return {"x": K[i]["x"] * (1 - w) + K[i + 1]["x"] * w,
                    "y": K[i]["y"] * (1 - w) + K[i + 1]["y"] * w}
    return K[-1]


def pan_edge(m, t):
    """The edge at time t: {x, y, dir, fx, fy}, or None until a direction is set."""
    K = sorted(_dots(m), key=lambda p: p["t"])
    if not K:
        return None
    d, first = None, None
    for p in K:
        if p.get("dir"):
            if not first:
                first = p["dir"]
            if p["t"] <= t:
                d = p["dir"]
    d = d or first
    if not d:
        return None
    q = _glide(K, t)
    F = [{"t": p["t"], "x": p["fx"], "y": p.get("fy")} for p in K if p.get("fx") is not None]
    f = _glide(F, t) if F else q
    return {"x": _r6(q["x"]), "y": _r6(q["y"]), "dir": d, "fx": _r6(f["x"]), "fy": _r6(f["y"])}


def picture_area(rows, cols, thr=30):
    """The picture inside black bars, from the brightest value per row / column."""
    def span(A):
        a = b = -1
        for i, v in enumerate(A):
            if v > thr:
                if a < 0:
                    a = i
                b = i
        return [0, 1] if a < 0 else [a / len(A), (b + 1) / len(A)]

    def q(v):
        return js_round(v * 1e4) / 1e4
    r, c = span(rows), span(cols)
    return {"x": q(c[0]), "y": q(r[0]), "w": q(c[1] - c[0]), "h": q(r[1] - r[0])}


FULL = {"x": 0, "y": 0, "w": 1, "h": 1}


def _in_area(e, area):
    return {"x": (e["x"] - area["x"]) / area["w"], "y": (e["y"] - area["y"]) / area["h"],
            "dir": e.get("dir")}


def _room(a):
    d = a["dir"]
    return a["y"] if d == "u" else 1 - a["y"] if d == "d" else a["x"] if d == "l" else 1 - a["x"]


def pan_size(m, area=None, max_zoom=None):
    """One window size for the whole pan (fraction of the picture), or None until an arrow is set."""
    area = area or FULL
    best = None
    for p in _dots(m):
        e = pan_edge(m, p["t"])
        if not e:
            continue
        r = _room(_in_area(e, area))
        if best is None or r < best:
            best = r
    if best is None:
        return None
    return min(1, max(1 / (max_zoom or 4), js_round(best * 1e6) / 1e6))


def pan_crop(e, s, area=None):
    """The window at one moment, in frame fractions {x, y, w, h}; None without edge or size."""
    if not e or not s:
        return None
    area = area or FULL
    a = _in_area(e, area)
    f = _in_area({"x": e["fx"] if e.get("fx") is not None else e["x"],
                  "y": e["fy"] if e.get("fy") is not None else e["y"]}, area)
    x, y = f["x"] - s / 2, f["y"] - s / 2
    if a["dir"] == "u":
        y = min(y, a["y"] - s)
    elif a["dir"] == "d":
        y = max(y, a["y"])
    elif a["dir"] == "l":
        x = min(x, a["x"] - s)
    else:
        x = max(x, a["x"])

    def cl(v):
        return min(1 - s, max(0, v))
    x, y = cl(x), cl(y)
    return {"x": area["x"] + x * area["w"], "y": area["y"] + y * area["h"],
            "w": s * area["w"], "h": s * area["h"]}
