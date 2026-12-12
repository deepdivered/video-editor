"""Find where the bodies are in a frame (for the blur box), and follow them over time.
parts boxes (NudeNet 320n + 640m, low threshold) + people region (segformer) x skin colour, cleaned to the main blobs."""
import sys, subprocess
sys.path.insert(0, "/work")
import fx
cv2, np = fx._cv()
import onnxruntime as ort

_S = {}
_HEAD = None
NN = {"320": ("/models/nn/nudenet/320n.onnx", 320), "640": ("/models/nn/nudenet/640m.onnx", 640)}
MEAN = np.array([.485, .456, .406], np.float32); STD = np.array([.229, .224, .225], np.float32)


def _sess(p):
    if p not in _S:
        _S[p] = ort.InferenceSession(p, providers=["CPUExecutionProvider"])
    return _S[p]


def part_boxes(im, thr=0.08):
    """exposed breast / buttocks / genital / anus boxes from both NudeNet sizes -> [(x0,y0,x1,y1,score)] in pixels"""
    h, w = im.shape[:2]; m = max(h, w)
    pad = cv2.copyMakeBorder(im, 0, m - h, 0, m - w, cv2.BORDER_CONSTANT)
    out = []; faces = []
    for key in ("320", "640"):
        path, size = NN[key]
        s = _sess(path)
        blob = cv2.dnn.blobFromImage(pad, 1 / 255.0, (size, size), (0, 0, 0), swapRB=True, crop=False)
        o = np.transpose(np.squeeze(s.run(None, {s.get_inputs()[0].name: blob})[0]))
        k0 = m / float(size)
        fs = o[:, [5, 16]].max(axis=1)
        for r in o[fs >= 0.4]:
            faces.append((int((r[0] - r[2] / 2) * k0), int((r[1] - r[3] / 2) * k0), int((r[0] + r[2] / 2) * k0), int((r[1] + r[3] / 2) * k0)))
        sc = o[:, [6, 7, 8, 10, 18]].max(axis=1)
        o, sc = o[sc >= thr], sc[sc >= thr]
        k = m / float(size)
        bx = [[int((r[0] - r[2] / 2) * k), int((r[1] - r[3] / 2) * k), int(r[2] * k), int(r[3] * k)] for r in o]
        if bx:
            keep = cv2.dnn.NMSBoxes(bx, [float(x) for x in sc], thr, 0.5)
            for i in np.array(keep).flatten():
                x, y, bw, bh = bx[i]
                out.append((max(0, x), max(0, y), min(w, x + bw), min(h, y + bh), float(sc[i])))
    return out, faces


def people_mask(im):
    """255 where the clothes model sees a person (clothes, hair, skin, anything but background)"""
    h, w = im.shape[:2]
    s = _sess("/models/seg/m.onnx")
    x = (cv2.resize(im, (512, 512))[:, :, ::-1].astype(np.float32) / 255. - MEAN) / STD
    lab = s.run(None, {s.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0].argmax(0).astype(np.uint8)
    global _HEAD
    hd = np.isin(lab, (1, 2, 3, 11)).astype(np.uint8) * 255
    hd = cv2.dilate(hd, np.ones((9, 9), np.uint8))
    _HEAD = cv2.resize(hd, (w, h), interpolation=cv2.INTER_NEAREST)
    return cv2.resize(((lab > 0) * 255).astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST)


def skin_colour(im):
    yc = cv2.cvtColor(im, cv2.COLOR_BGR2YCrCb)
    return cv2.inRange(yc, (35, 133, 77), (255, 180, 135))


def find(im, thr=0.08):
    """main body box for one frame: {"box":[x0,y0,x1,y1] fractions or None, "src":"parts|skin|none", "parts":n, "mask":uint8}"""
    h, w = im.shape[:2]
    parts, faces = part_boxes(im, thr)
    mask = np.zeros((h, w), np.uint8)
    for x0, y0, x1, y1, _ in parts:
        px, py = int((x1 - x0) * .12), int((y1 - y0) * .12)
        mask[max(0, y0 - py):y1 + py, max(0, x0 - px):x1 + px] = 255
    sk = cv2.bitwise_and(skin_colour(im), people_mask(im))
    sk[_HEAD > 0] = 0
    for x0, y0, x1, y1 in faces:
        fx_, fy_ = int((x1 - x0) * .35), int((y1 - y0) * .35)
        sk[max(0, y0 - fy_):y1 + fy_, max(0, x0 - fx_):x1 + fx_] = 0
    mask |= sk
    mask[_HEAD > 0] = 0
    for x0, y0, x1, y1 in faces:
        mask[max(0, y0):y1, max(0, x0):x1] = 0
    k = max(3, int(w / 90)) | 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k * 2 + 1, k * 2 + 1)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, 8)
    big = max([st[i, cv2.CC_STAT_AREA] for i in range(1, n)] or [0])
    keep = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] >= max(0.004 * h * w, 0.10 * big)]
    clean = np.isin(lab, keep).astype(np.uint8) * 255 if keep else np.zeros((h, w), np.uint8)
    if not keep:
        return {"box": None, "src": "none", "parts": len(parts), "mask": clean}
    if not parts and sum(st[i, cv2.CC_STAT_AREA] for i in keep) < 0.015 * h * w:
        return {"box": None, "src": "none", "parts": 0, "mask": clean}
    x0 = min(st[i, 0] for i in keep); y0 = min(st[i, 1] for i in keep)
    x1 = max(st[i, 0] + st[i, 2] for i in keep); y1 = max(st[i, 1] + st[i, 3] for i in keep)
    px, py = (x1 - x0) * .08, (y1 - y0) * .08
    box = [max(0, (x0 - px) / w), max(0, (y0 - py) / h), min(1, (x1 + px) / w), min(1, (y1 + py) / h)]
    if (box[2] - box[0]) * (box[3] - box[1]) > 0.85:
        return {"box": None, "src": "none", "parts": len(parts), "mask": clean}
    comps = sorted([(st[i, 0], st[i, 1], st[i, 0] + st[i, 2], st[i, 1] + st[i, 3]) for i in keep])
    groups = [list(comps[0])]
    for c in comps[1:]:
        g = groups[-1]
        if c[0] - g[2] < 0.04 * w:
            g[0] = min(g[0], c[0]); g[1] = min(g[1], c[1]); g[2] = max(g[2], c[2]); g[3] = max(g[3], c[3])
        else:
            groups.append(list(c))
    boxes = []
    for gx0, gy0, gx1, gy1 in groups:
        qx, qy = (gx1 - gx0) * .08, (gy1 - gy0) * .08
        boxes.append([round(v, 4) for v in (max(0, (gx0 - qx) / w), max(0, (gy0 - qy) / h), min(1, (gx1 + qx) / w), min(1, (gy1 + qy) / h))])
    return {"box": [round(v, 4) for v in box], "boxes": boxes, "src": "parts" if parts else "skin", "parts": len(parts), "mask": clean}


def draw(im, res):
    out = im.copy(); h, w = out.shape[:2]
    tint = out.copy(); tint[res["mask"] > 0] = (0, 0, 255)
    out = cv2.addWeighted(out, 0.65, tint, 0.35, 0)
    for b in (res.get("boxes") or ([res["box"]] if res["box"] else [])):
        cv2.rectangle(out, (int(b[0] * w), int(b[1] * h)), (int(b[2] * w), int(b[3] * h)), (0, 255, 0), 3)
    cv2.putText(out, "%s parts=%d" % (res["src"], res["parts"]), (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 0), 2)
    return out


def track(path, start, end, vw, vh, step=1.0, width=640, gap=8, hold=2):
    """one box per step over start..end. Gaps of up to `gap` steps between two detections (with no cut between) are
    glided from one box to the other; `hold` steps before the first and after the last detection keep the nearest box."""
    height = max(2, int(width * vh / float(vw)) // 2 * 2)
    cmd = ["ffmpeg", "-v", "error", "-ss", "%.2f" % start, "-t", "%.2f" % (end - start), "-i", path,
           "-vf", "fps=1/%s,scale=%d:%d" % (step, width, height), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = width * height * 3; rows = []; prev = None; i = 0
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n: break
        im = np.frombuffer(buf, np.uint8).reshape(height, width, 3)
        g = cv2.calcHist([cv2.resize(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (64, 36))], [0], None, [32], [0, 256])
        cut = prev is not None and cv2.compareHist(prev, g, cv2.HISTCMP_CORREL) < 0.6
        prev = g
        r = find(im)
        rows.append({"t": round(start + i * step, 1), "box": r["box"], "src": r["src"], "parts": r["parts"], "cut": bool(cut), "boxes": r.get("boxes") or ([r["box"]] if r["box"] else [])})
        i += 1
    p.wait()
    det = [k for k, r in enumerate(rows) if r["box"]]
    def nocut(a, b):  # no cut between frame a (exclusive) and frame b (inclusive)
        return not any(rows[k]["cut"] for k in range(a + 1, b + 1))
    for a, b in zip(det, det[1:]):
        if 1 < b - a <= gap + 1 and nocut(a, b):
            for k in range(a + 1, b):
                f = (k - a) / float(b - a); e = f * f * (3 - 2 * f)
                rows[k]["box"] = [round(rows[a]["box"][z] + (rows[b]["box"][z] - rows[a]["box"][z]) * e, 4) for z in range(4)]
                rows[k]["src"] = "filled"; rows[k]["boxes"] = [rows[k]["box"]]
    if det:
        for k in range(det[0] - 1, max(det[0] - hold - 1, -1), -1):
            if rows[k]["box"] is None and nocut(k, det[0]): rows[k]["box"] = rows[det[0]]["box"]; rows[k]["src"] = "hold"
        for k in range(det[-1] + 1, min(det[-1] + hold + 1, len(rows))):
            if rows[k]["box"] is None and nocut(det[-1], k): rows[k]["box"] = rows[det[-1]]["box"]; rows[k]["src"] = "hold"
    for k in range(1, len(rows)):  # nothing found: keep the box the last frame had, until the picture cuts to another shot
        if rows[k]["box"] is None and rows[k - 1]["box"] and not rows[k]["cut"]:
            rows[k]["box"] = rows[k - 1]["box"]; rows[k]["boxes"] = rows[k - 1]["boxes"]; rows[k]["src"] = "hold"
    return {"start": start, "step": step, "frames": rows}


def scene(path, start, end, vw, vh, maxn=12):
    """one box per person for a whole scene (union of that person's boxes over sampled frames), left to right"""
    step = max(1.0, (end - start) / float(maxn))
    rows = track(path, start, end, vw, vh, step=step)["frames"]
    fr = [sorted(r["boxes"]) for r in rows if r["src"] in ("parts", "skin") and r.get("boxes")]
    if not fr: return []
    n = min(3, max(len(f) for f in fr))
    slots = [list(b) for b in [f for f in fr if len(f) >= n][0][:n]]
    for f in fr:
        for b in f:
            cx = (b[0] + b[2]) / 2.0
            g = min(slots, key=lambda q: abs((q[0] + q[2]) / 2.0 - cx))
            g[0] = min(g[0], b[0]); g[1] = min(g[1], b[1]); g[2] = max(g[2], b[2]); g[3] = max(g[3], b[3])
    slots.sort(); out = []
    for g in slots:
        for o in out:
            ov = min(g[2], o[2]) - max(g[0], o[0])
            if ov > 0.5 * min(g[2] - g[0], o[2] - o[0]):
                o[0] = min(o[0], g[0]); o[1] = min(o[1], g[1]); o[2] = max(o[2], g[2]); o[3] = max(o[3], g[3]); break
        else:
            out.append(list(g))
    return [[round(v, 4) for v in g] for g in sorted(out)]
