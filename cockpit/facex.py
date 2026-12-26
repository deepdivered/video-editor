import base64, bisect, hashlib, json, os, subprocess, threading, time, urllib.request
import fx

MODELS = "/work/models"
DET = "face_detection_yunet_2023mar.onnx"; REC = "face_recognition_sface_2021dec.onnx"
BASE = "https://github.com/opencv/opencv_zoo/raw/main/models/"
JOBS = {}

def _models():
    os.makedirs(MODELS, exist_ok=True)
    for n, sub in ((DET, "face_detection_yunet/"), (REC, "face_recognition_sface/")):
        p = os.path.join(MODELS, n)
        if not os.path.isfile(p) or os.path.getsize(p) < 100000:
            r = urllib.request.urlopen(urllib.request.Request(BASE + sub + n, headers={"User-Agent": "VideoCockpit/1.0"}), timeout=180)
            with open(p + ".part", "wb") as f: f.write(r.read())
            os.replace(p + ".part", p)
    return os.path.join(MODELS, DET), os.path.join(MODELS, REC)

def _iou(a, b):
    x0, y0 = max(a[0], b[0]), max(a[1], b[1]); x1, y1 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    i = max(0, x1 - x0) * max(0, y1 - y0); u = a[2] * a[3] + b[2] * b[3] - i
    return i / u if u > 0 else 0.0

def _scan_path(work, name): return os.path.join(work, "facex_" + os.path.splitext(os.path.basename(name))[0] + ".json")

def finish(people, dets, W, H, F, dur, work, name):
    """drop one-off false hits, merge look-alike groups, renumber, save"""
    keep = [p for p in people if p["n"] >= 3]; remap = {}
    for p in keep:
        for q in keep:
            if q["id"] < p["id"] and p["id"] not in remap and float(p["c"] @ q["c"]) >= 0.5: remap[p["id"]] = q["id"]
    def rid(x):
        while x in remap: x = remap[x]
        return x
    ids = sorted({rid(p["id"]) for p in keep}); new = {o: n for n, o in enumerate(ids)}; out = []
    for o in ids:
        ms = [p for p in keep if rid(p["id"]) == o]; b = max(ms, key=lambda p: p["area"])
        out.append({"id": new[o], "n": sum(p["n"] for p in ms), "first": round(min(p["first"] for p in ms), 1),
                    "last": round(max(p["last"] for p in ms), 1), "thumb": b["thumb"]})
    kid = {p["id"] for p in keep}
    dd = [[d[0], new[rid(d[1])]] + d[2:] for d in dets if d[1] in kid]
    res = {"W": W, "H": H, "F": F, "dur": dur, "people": out, "dets": dd, "made": time.time()}
    json.dump(res, open(_scan_path(work, name), "w"))
    return out

def scan(key, src, name, dur, W, H, F, work, step):
    try:
        cv2, np = fx._cv(); det_p, rec_p = _models()
        sc = min(1.0, 1280.0 / W); w2, h2 = int(W * sc), int(H * sc)
        D = cv2.FaceDetectorYN.create(det_p, "", (w2, h2), 0.7, 0.3, 50); R = cv2.FaceRecognizerSF.create(rec_p, "")
        k = max(1, int(round(F * step))); people = []; dets = []; prev = []
        dec = fx.decode(src, 0, dur, W, H, F); fsz = W * H * 3; i = 0
        while True:
            buf = dec.stdout.read(fsz)
            if len(buf) < fsz: break
            if i % k == 0:
                fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3); sm = cv2.resize(fr, (w2, h2)) if sc < 1 else fr
                _, fs = D.detect(sm); t = i / F; cur = []; used = set()
                for row in (fs if fs is not None else []):
                    bx = [float(v) / sc for v in row[:4]]
                    if bx[2] < 12 or bx[3] < 12: continue
                    f = R.feature(R.alignCrop(sm, row)).reshape(-1).astype(np.float64); f /= (np.linalg.norm(f) + 1e-9)
                    link = None; bi = 0.3
                    for pid, pb in prev:
                        v = _iou(bx, pb)
                        if v > bi and pid not in used: bi = v; link = pid
                    sims = sorted(((float(f @ p["c"]), p["id"]) for p in people if p["id"] not in used), reverse=True)
                    top = sims[0] if sims else (-1.0, None)
                    if link is not None and (float(f @ people[link]["c"]) >= 0.2 or bx[2] < 48): pid = link
                    elif top[0] >= 0.363: pid = top[1]
                    else:
                        pid = len(people); people.append({"id": pid, "c": f.copy(), "n": 0, "first": t, "last": t, "area": 0, "thumb": ""})
                    used.add(pid); p = people[pid]; p["n"] += 1; p["last"] = t
                    if bx[2] >= 48 and p["n"] < 60:
                        c = p["c"] * min(p["n"], 30) + f; p["c"] = c / (np.linalg.norm(c) + 1e-9)
                    if bx[2] * bx[3] > p["area"] * 1.3:
                        p["area"] = bx[2] * bx[3]; x, y, w, h = bx; m = 0.3
                        cr = fr[max(0, int(y - h * m)):int(y + h * (1 + m)), max(0, int(x - w * m)):int(x + w * (1 + m))]
                        if cr.size: p["thumb"] = "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", cv2.resize(cr, (96, 96)))[1].tobytes()).decode()
                    cur.append((pid, bx)); dets.append([round(t, 2), pid] + [round(v, 1) for v in bx])
                prev = cur; JOBS[key] = {"state": "running", "progress": min(0.99, t / max(dur, 1))}
            i += 1
        dec.stdout.close(); dec.wait()
        JOBS[key] = {"state": "done", "people": finish(people, dets, W, H, F, dur, work, name)}
    except Exception as e:
        JOBS[key] = {"state": "failed", "error": str(e)[:300]}

def _load(work, name):
    p = _scan_path(work, name)
    if not os.path.isfile(p): raise ValueError("Find the faces first (tap Find the faces)")
    return json.load(open(p))

def _tracks(sc, blur_ids):
    tr = {}
    for d in sc["dets"]:
        if d[1] in blur_ids: tr.setdefault(d[1], []).append(d)
    return {k: ([d[0] for d in v], [d[2:6] for d in v]) for k, v in tr.items()}

def _boxes_at(tracks, t, hold=0.6):
    out = []
    for T, B in tracks.values():
        j = bisect.bisect_left(T, t)
        if j < len(T) and abs(T[j] - t) < 1e-6: out.append(B[j])
        elif j == 0:
            if T[0] - t <= hold: out.append(B[0])
        elif j == len(T):
            if t - T[-1] <= hold: out.append(B[-1])
        else:
            t0, t1 = T[j - 1], T[j]
            if t1 - t0 <= 1.5:
                u = (t - t0) / (t1 - t0); out.append([B[j - 1][c] + (B[j][c] - B[j - 1][c]) * u for c in range(4)])
            elif min(t - t0, t1 - t) <= hold: out.append(B[j - 1] if t - t0 <= t1 - t else B[j])
    return out

def _blur_box(fr, box, style, inten, pad, cv2, np):
    H, W = fr.shape[:2]; x, y, w, h = box; px, py = w * pad, h * pad
    x0, y0, x1, y1 = int(max(0, x - px)), int(max(0, y - py)), int(min(W, x + w + px)), int(min(H, y + h + py))
    if x1 - x0 < 4 or y1 - y0 < 4: return
    patch = fr[y0:y1, x0:x1]; ph, pw = patch.shape[:2]; big = max(w, h)
    if style == "black": eff = np.zeros_like(patch)
    elif style == "mosaic":
        blk = max(4, int(big / max(3, int(12 - inten / 12))))
        eff = cv2.resize(cv2.resize(patch, (max(1, pw // blk), max(1, ph // blk)), interpolation=cv2.INTER_AREA), (pw, ph), interpolation=cv2.INTER_NEAREST)
    else: eff = cv2.GaussianBlur(patch, (0, 0), max(6.0, big * 0.28 * inten / 60.0))
    m = np.zeros((ph, pw), np.float32); cv2.ellipse(m, (pw // 2, ph // 2), (max(1, pw // 2 - 1), max(1, ph // 2 - 1)), 0, 0, 360, 1.0, -1, cv2.LINE_AA)
    m = cv2.GaussianBlur(m, (0, 0), max(1.0, big * 0.04))[..., None]
    fr[y0:y1, x0:x1] = (patch * (1 - m) + eff * m).astype(np.uint8)

def _opts(fbo, sc):
    ex = {int(i) for i in (fbo.get("exclude") or [])}
    return {p["id"] for p in sc["people"]} - ex, str(fbo.get("style", "smooth")), max(10.0, min(100.0, fx.fnum(fbo.get("intensity"), 60))), max(0.0, min(1.0, fx.fnum(fbo.get("pad"), 0.35)))

def blurred_source(src, name, dur, W, H, F, fbo, work, tick=None):
    cv2, np = fx._cv(); sc = _load(work, name); ids, style, inten, pad = _opts(fbo, sc)
    if not ids: return src
    key = hashlib.md5(json.dumps([name, os.path.getmtime(src), sc["made"], sorted(ids), style, inten, pad]).encode()).hexdigest()[:12]
    out = os.path.join(work, "faceblur_" + key + ".mp4")
    if os.path.isfile(out): return out
    tracks = _tracks(sc, ids); dec = fx.decode(src, 0, dur, W, H, F); fsz = W * H * 3; i = 0
    enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(F), "-i", "-", "-i", src,
                            "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "copy", "-shortest", out + ".tmp.mp4"], stdin=subprocess.PIPE)
    while True:
        buf = dec.stdout.read(fsz)
        if len(buf) < fsz: break
        fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
        for b in _boxes_at(tracks, i / F): _blur_box(fr, b, style, inten, pad, cv2, np)
        enc.stdin.write(fr.tobytes()); i += 1
        if tick and i % 30 == 0: tick(i / F / max(dur, 0.1))
    dec.stdout.close(); enc.stdin.close(); enc.wait(); dec.wait()
    if i == 0 or enc.returncode != 0: raise RuntimeError("could not blur the faces")
    os.replace(out + ".tmp.mp4", out); return out

def still(src, name, t, W, H, F, fbo, work):
    cv2, np = fx._cv(); sc = _load(work, name); ids, style, inten, pad = _opts(fbo, sc)
    dec = fx.decode(src, max(0.0, t), 0.3, W, H, F); buf = dec.stdout.read(W * H * 3); dec.kill()
    if len(buf) < W * H * 3: raise ValueError("no picture at that time")
    fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
    for b in _boxes_at(_tracks(sc, ids), t): _blur_box(fr, b, style, inten, pad, cv2, np)
    s = min(1.0, 720.0 / W); fr = cv2.resize(fr, (int(W * s), int(H * s)))
    return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", fr)[1].tobytes()).decode()

def handle(path, a, probe, IN, WORK):
    name = os.path.basename(str(a.get("file") or "")); src = os.path.join(IN, name)
    if path == "/api/fb_stat": return JOBS.get(str(a.get("key")), {"state": "unknown"})
    if not name or not os.path.isfile(src): raise ValueError("open a video first")
    if path == "/api/fb_load":
        p = _scan_path(WORK, name)
        if not os.path.isfile(p): return {"people": None}
        return {"people": json.load(open(p))["people"]}
    dur, W, H, ha, F = probe(src); W, H = W - W % 2, H - H % 2
    if path == "/api/fb_scan":
        key = str(int(time.time() * 1000)); JOBS[key] = {"state": "running", "progress": 0}
        threading.Thread(target=scan, args=(key, src, name, dur, W, H, F, WORK, max(0.1, min(1.0, fx.fnum(a.get("step"), 0.25)))), daemon=True).start()
        return {"key": key}
    if path == "/api/fb_still": return {"img": still(src, name, fx.fnum(a.get("t")), W, H, F, a.get("opts") or {}, WORK)}
    raise ValueError("unknown")
