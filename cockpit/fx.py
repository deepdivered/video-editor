"""Editing helpers for the Video Cockpit: text overlays, blur/cover/zoom spots, swear muting, whole-video settings."""
import os, re, sys, glob, subprocess

LIBPATH = "/work/pylibs"
SWEAR_BLEEP_HZ = 1000


def _cv():
    if LIBPATH not in sys.path: sys.path.insert(0, LIBPATH)
    import cv2, numpy as np
    return cv2, np


def hexcol(c, default="ffffff"):
    c = str(c or "").lstrip("#")
    return "0x" + (c if re.fullmatch(r"[0-9a-fA-F]{6}", c) else default)


def fnum(v, d=0.0):
    try: return float(v)
    except Exception: return d


def find_font():
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.isfile(p): return p
    g = glob.glob("/usr/share/fonts/**/*.ttf", recursive=True)
    return g[0] if g else ""


# ---------- time mapping (source time -> final video time) ----------
def out_spans(s, e, ranges, offs, lead):
    res = []
    for (a, b), o in zip(ranges, offs):
        x, y = max(s, a), min(e, b)
        if y - x > 0.02: res.append((o + x - a + lead, o + y - a + lead))
    return res


def subtract_ranges(ranges, cuts):
    out = []
    for a, b in ranges:
        parts = [[a, b]]
        for c0, c1 in cuts:
            nxt = []
            for x, y in parts:
                if c1 <= x or c0 >= y: nxt.append([x, y]); continue
                if c0 > x: nxt.append([x, c0])
                if c1 < y: nxt.append([c1, y])
            parts = nxt
        out += [p for p in parts if p[1] - p[0] > 0.1]
    return out


# ---------- on-screen text ----------
POSX = {"l": "{L}", "c": "(w-text_w)/2", "r": "w-text_w-{L}"}


def text_filters(items, last, W, H, ranges, offs, lead, workdir, base):
    """returns (filter parts, new last label)"""
    parts = []; font = find_font(); n = 0
    for k, it in enumerate(items):
        text = str(it.get("text", "")).strip()
        lines_ = [x.strip() for x in str(it.get("items", "")).split("\n") if x.strip()] if it.get("type") == "list" else [text]
        if not any(lines_): continue
        st = fnum(it.get("start")); du = max(0.3, fnum(it.get("dur"), 4))
        sp = out_spans(st, st + du, ranges, offs, lead)
        if not sp: continue
        s0, e0 = sp[0][0], sp[-1][1]
        fs = max(10, int(H * fnum(it.get("size"), 0.05)))
        fi = max(0.001, fnum(it.get("fin"), 0.4)); fo = max(0.001, fnum(it.get("fout"), 0.4))
        op = min(1.0, max(0.0, fnum(it.get("opacity"), 1.0)))
        pos = it.get("pos", "bc"); V, Hh = (pos[0], pos[1]) if len(pos) == 2 else ("b", "c")
        m = int(W * 0.05)
        step = max(0.1, fnum(it.get("step"), 1.0)) if it.get("reveal") == "one" else 0.0
        lh = int(fs * 1.5); cnt = len(lines_)
        is_list = it.get("type") == "list"
        bullet = it.get("bullets", True) and is_list
        for i, ln in enumerate(lines_):
            if not ln: continue
            n += 1
            tf = f"{workdir}/{base}_t{n}.txt"
            open(tf, "w").write(("• " if bullet else "") + ln)
            si = s0 + i * step
            if si >= e0 - 0.2: si = max(s0, e0 - 0.3)
            en = "(" + "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in sp) + f")*gte(t,{si:.3f})"
            al = (f"if(lt(t,{si:.3f}),0,if(lt(t,{si + fi:.3f}),(t-{si:.3f})/{fi:.3f},if(lt(t,{e0 - fo:.3f}),1,"
                  f"if(lt(t,{e0:.3f}),({e0:.3f}-t)/{fo:.3f},0))))*{op:.3f}")
            if pos == "xy":
                cx, cy = fnum(it.get("x"), 0.5) * W, fnum(it.get("y"), 0.5) * H
                x = f"{cx:.1f}-text_w/2"; y = f"{cy + i * lh:.1f}-text_h/2" if is_list else f"{cy:.1f}-text_h/2"
            else:
                x = {"l": str(m), "c": "(w-text_w)/2", "r": f"w-text_w-{m}"}[Hh]
                if is_list:
                    y0 = {"t": H * 0.05, "m": (H - cnt * lh) / 2, "b": H - cnt * lh - H * 0.06}[V]
                    y = f"{y0 + i * lh:.1f}"
                else:
                    y = {"t": f"{H * 0.05:.1f}", "m": "(h-text_h)/2", "b": f"h-text_h-{H * 0.06:.1f}"}[V]
            box = ""
            if it.get("box"):
                bo = min(1.0, max(0.0, fnum(it.get("boxop"), 0.5)))
                box = f":box=1:boxcolor={hexcol(it.get('boxcolor'), '000000')}@{bo:.2f}:boxborderw={int(fs * 0.35)}"
            lab = f"tx{n}"
            fnt = f"fontfile={font}:" if font else ""
            parts.append(f"[{last}]drawtext={fnt}textfile={tf}:expansion=none:fontsize={fs}:fontcolor={hexcol(it.get('color'))}:"
                         f"alpha='{al}':x='{x}':y='{y}'{box}:enable='{en}'[{lab}]")
            last = lab
    return parts, last


# ---------- whole video settings ----------
def video_fx_chain(o):
    f = []
    look = o.get("look")
    if o.get("auto"): f.append("normalize=smoothing=40")
    eq = {}
    if o.get("bri") not in (None, "", 0): eq["brightness"] = max(-0.5, min(0.5, fnum(o["bri"])))
    if o.get("con") not in (None, "", 1): eq["contrast"] = max(0.5, min(1.8, fnum(o["con"], 1)))
    if o.get("sat") not in (None, "", 1): eq["saturation"] = max(0.0, min(2.0, fnum(o["sat"], 1)))
    if look == "natural":
        eq["contrast"] = eq.get("contrast", 1) * 1.03; eq["saturation"] = eq.get("saturation", 1) * 1.05
    if look == "punchy":
        eq["contrast"] = eq.get("contrast", 1) * 1.10; eq["saturation"] = eq.get("saturation", 1) * 1.18
    if eq: f.append("eq=" + ":".join(f"{k}={v:.3f}" for k, v in eq.items()))
    w = max(-1.0, min(1.0, fnum(o.get("warm")))); t = max(-1.0, min(1.0, fnum(o.get("tint"))))
    if w or t:
        a = w * 0.12; g = t * 0.10
        f.append(f"colorbalance=rs={a:.3f}:rm={a:.3f}:rh={a:.3f}:bs={-a:.3f}:bm={-a:.3f}:bh={-a:.3f}:gs={g:.3f}:gm={g:.3f}:gh={g:.3f}")
    if o.get("denoise"): f.append("hqdn3d=2:1.5:3:3")
    if o.get("sharp") or look == "punchy": f.append("unsharp=5:5:0.6:5:5:0.0")
    return ",".join(f)


def audio_fx_chain(o, final=False):
    f = []
    if o.get("voice"):
        f += ["highpass=f=70", "afftdn=nr=12:nf=-30", "acompressor=threshold=-20dB:ratio=3:attack=10:release=250:makeup=3"]
    if o.get("vol") not in (None, "", 0): f.append(f"volume={max(-20, min(20, fnum(o['vol']))):.1f}dB")
    return ",".join(f)


LOUD = "loudnorm=I=-16:TP=-1.5:LRA=11"


# ---------- swear bleep / mute (source time) ----------
def swear_audio(swears, label_in, label_out, dur):
    """filter parts muting or bleeping spans of the source audio"""
    mute = [(s["start"], s["end"]) for s in swears if s.get("mode") in ("bleep", "mute", "voice")]
    bleep = [(s["start"], s["end"]) for s in swears if s.get("mode") == "bleep"]
    if not mute: return [], label_in
    ex = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in mute)
    parts = [f"[{label_in}]volume='if({ex},0,1)':eval=frame[swm]"]
    if bleep:
        eb = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in bleep)
        parts.append(f"sine=f={SWEAR_BLEEP_HZ}:r=48000:d={dur:.2f},aformat=channel_layouts=stereo,volume='if({eb},0.22,0)':eval=frame[swb]")
        parts.append(f"[swm][swb]amix=inputs=2:normalize=0:duration=first[{label_out}]")
    else:
        parts.append(f"[swm]anull[{label_out}]")
    return parts, label_out


# ---------- spots: blur / cover / zoom (frame by frame with OpenCV) ----------
def spot_pts(spot, W, H):
    p = spot.get("pts") or [[0.4, 0.4], [0.6, 0.6]]
    if spot.get("shape") == "quad" and len(p) == 4:
        return [[x * W, y * H] for x, y in p]
    (x0, y0), (x1, y1) = p[0], p[1]
    x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
    return [[x0 * W, y0 * H], [x1 * W, y0 * H], [x1 * W, y1 * H], [x0 * W, y1 * H]]


def smooth(x):
    x = max(0.0, min(1.0, x)); return x * x * (3 - 2 * x)


class Spot:
    def __init__(self, spot, W, H, F, stickers_dir):
        self.cv2, self.np = _cv()
        self.s, self.W, self.H, self.F = spot, W, H, F
        self.a = fnum(spot.get("start")); self.b = max(self.a + 0.2, fnum(spot.get("end"), self.a + 2))
        self.base = self.np.array(spot_pts(spot, W, H), self.np.float32)
        self.track = bool(spot.get("track")); self.tr = None; self.init_c = None; self.cur = (0.0, 0.0, 1.0)
        self.nud = sorted([(fnum(n[0]), fnum(n[1]), fnum(n[2])) for n in (spot.get("nudges") or []) if len(n) >= 3])
        self.img = None
        if spot.get("style") == "image" and spot.get("image"):
            p = os.path.join(stickers_dir, os.path.basename(str(spot["image"])))
            if os.path.isfile(p): self.img = self.cv2.imread(p, self.cv2.IMREAD_UNCHANGED)

    def nudge(self, t):
        if not self.nud: return 0.0, 0.0
        pts = [(self.a, 0.0, 0.0)] + self.nud
        if t <= pts[0][0]: return 0.0, 0.0
        for (t0, x0, y0), (t1, x1, y1) in zip(pts, pts[1:]):
            if t <= t1:
                u = (t - t0) / max(t1 - t0, 1e-6); return (x0 + (x1 - x0) * u) * self.W, (y0 + (y1 - y0) * u) * self.H
        return pts[-1][1] * self.W, pts[-1][2] * self.H

    def follow(self, fr, first):
        """track the shape; returns dx, dy, scale"""
        if not self.track: return 0.0, 0.0, 1.0
        cv2, np = self.cv2, self.np
        ts = min(1.0, 640.0 / self.W)
        small = cv2.resize(fr, (int(self.W * ts), int(self.H * ts))) if ts < 1 else fr
        if first or self.tr is None:
            xs, ys = self.base[:, 0], self.base[:, 1]
            bb = (int(xs.min() * ts), int(ys.min() * ts), max(8, int((xs.max() - xs.min()) * ts)), max(8, int((ys.max() - ys.min()) * ts)))
            mk = getattr(cv2, "TrackerCSRT_create", None) or cv2.TrackerCSRT.create
            self.tr = mk(); self.tr.init(small, bb); self.init_c = (bb[0] + bb[2] / 2.0, bb[1] + bb[3] / 2.0, float(bb[2]))
            return 0.0, 0.0, 1.0
        ok, bb = self.tr.update(small)
        if ok:
            cx, cy, w = bb[0] + bb[2] / 2.0, bb[1] + bb[3] / 2.0, float(bb[2])
            dx, dy = (cx - self.init_c[0]) / ts, (cy - self.init_c[1]) / ts
            sc = max(0.5, min(2.0, w / self.init_c[2]))
            k = 0.65; px, py, ps = self.cur
            self.cur = (px + (dx - px) * k, py + (dy - py) * k, ps + (sc - ps) * k)
        return self.cur

    def zoom(self, fr, t, dx, dy):
        cv2, np = self.cv2, self.np
        z = self.s.get("zoom") or {}
        amt = max(1.05, fnum(z.get("amount"), 1.6)); ease = max(0.05, fnum(z.get("ease"), 0.6))
        k = smooth((t - self.a) / ease) * smooth((self.b - t) / ease)
        zz = 1 + (amt - 1) * k
        cx = fnum(z.get("cx"), 0.5) * self.W + dx; cy = fnum(z.get("cy"), 0.5) * self.H + dy
        cw, ch = self.W / zz, self.H / zz
        x0 = int(max(0, min(self.W - cw, cx - cw / 2))); y0 = int(max(0, min(self.H - ch, cy - ch / 2)))
        crop = fr[y0:y0 + int(round(ch)), x0:x0 + int(round(cw))]
        imp = z.get("improve", "off")
        if imp in ("med", "high") and zz > 1.02: crop = cv2.bilateralFilter(crop, 5, 18 if imp == "med" else 28, 5)
        out = cv2.resize(crop, (self.W, self.H), interpolation=cv2.INTER_LANCZOS4 if imp != "off" else cv2.INTER_LINEAR)
        if imp != "off" and zz > 1.02:
            a = {"low": 0.3, "med": 0.55, "high": 0.8}.get(imp, 0.3) * min(1.0, (zz - 1) * 2)
            out = cv2.addWeighted(out, 1 + a, cv2.GaussianBlur(out, (0, 0), 1.2), -a, 0)
        return out

    def blur(self, fr, pts, idx):
        cv2, np = self.cv2, self.np
        s = self.s; W, H = self.W, self.H
        style = s.get("style", "smooth"); inten = max(0.0, min(1.0, fnum(s.get("intensity"), 60) / 100.0)); sc = H / 1080.0
        sigma = (4 + inten * 40) * sc
        xs, ys = pts[:, 0], pts[:, 1]
        minx, maxx, miny, maxy = float(xs.min()), float(xs.max()), float(ys.min()), float(ys.max())
        bw, bh = max(2.0, maxx - minx), max(2.0, maxy - miny)
        fth = s.get("feather")
        auto = style in ("smooth", "frosted", "box")
        fmin = sigma * 0.9 if auto else (0.02 * min(bw, bh) if style != "black" else 0.06 * min(bw, bh))
        fe = fmin if fth in (None, "", "auto") else max(fmin, fnum(fth) / 100.0 * 0.25 * min(bw, bh))
        if style == "image": fe = 0.0
        pad = int(3 * fe + 3 * sigma + 4)
        px0, py0 = max(0, int(minx) - pad), max(0, int(miny) - pad)
        px1, py1 = min(W, int(maxx) + pad + 1), min(H, int(maxy) + pad + 1)
        if px1 - px0 < 4 or py1 - py0 < 4: return fr
        patch = fr[py0:py1, px0:px1]; ph, pw = patch.shape[:2]
        m = np.zeros((ph, pw), np.float32)
        if style == "image":
            if self.img is None: return fr
            ix0, iy0, iw, ih = int(minx), int(miny), int(bw), int(bh)
            im = cv2.resize(self.img, (iw, ih), interpolation=cv2.INTER_AREA)
            if im.ndim == 2: im = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
            if im.shape[2] == 3: im = np.dstack([im, np.full(im.shape[:2], 255, np.uint8)])
            eff = patch.copy()
            ox, oy = ix0 - px0, iy0 - py0
            x0c, y0c = max(0, ox), max(0, oy); x1c, y1c = min(pw, ox + iw), min(ph, oy + ih)
            if x1c <= x0c or y1c <= y0c: return fr
            sub = im[y0c - oy:y1c - oy, x0c - ox:x1c - ox]
            eff[y0c:y1c, x0c:x1c] = sub[:, :, :3]
            m[y0c:y1c, x0c:x1c] = sub[:, :, 3] / 255.0
        else:
            poly = (pts - np.array([px0, py0], np.float32))
            if s.get("shape") == "oval":
                cv2.ellipse(m, (int(round((minx + maxx) / 2 - px0)), int(round((miny + maxy) / 2 - py0))), (max(1, int(bw / 2)), max(1, int(bh / 2))), 0, 0, 360, 1.0, -1, cv2.LINE_AA)
            else:
                cv2.fillPoly(m, [poly.astype(np.int32)], 1.0, cv2.LINE_AA)
            if fe > 0.5: m = cv2.GaussianBlur(m, (0, 0), fe / 2.0)
            m = m * m * (3 - 2 * m)
            if style == "black": eff = np.zeros_like(patch)
            elif style == "box":
                k = int(3 + inten * 60 * sc) | 1; eff = cv2.blur(patch, (k, k))
            elif style == "mosaic":
                blk = max(4, int((4 + inten * 60) * sc))
                sm = cv2.resize(patch, (max(1, pw // blk), max(1, ph // blk)), interpolation=cv2.INTER_AREA)
                eff = cv2.resize(sm, (pw, ph), interpolation=cv2.INTER_NEAREST)
            else:
                eff = cv2.GaussianBlur(patch, (0, 0), sigma)
                if style == "frosted":
                    rng = np.random.default_rng(idx); noise = rng.normal(0, 8 + inten * 14, eff.shape[:2]).astype(np.float32)
                    eff = np.clip(eff.astype(np.float32) + noise[..., None], 0, 255).astype(np.uint8)
        dk = max(0.0, min(1.0, fnum(s.get("darken")) / 100.0))
        if dk > 0 and style != "black": eff = (eff.astype(np.float32) * (1 - dk)).astype(np.uint8)
        op = max(0.0, min(1.0, fnum(s.get("opacity"), 100) / 100.0))
        a = (m * op)[..., None]
        fr[py0:py1, px0:px1] = (patch.astype(np.float32) * (1 - a) + eff.astype(np.float32) * a).astype(np.uint8)
        return fr

    def frame(self, fr, t, idx, first=False):
        dx, dy, sc = self.follow(fr, first)
        nx, ny = self.nudge(t); dx += nx; dy += ny
        if self.s.get("action") == "zoom": return self.zoom(fr, t, dx, dy)
        c = self.base.mean(axis=0)
        pts = (self.base - c) * sc + c + self.np.array([dx, dy], self.np.float32)
        return self.blur(fr, pts, idx)


def decode(src, a, d, W, H, F):
    return subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{d:.3f}", "-i", src, "-vf", f"fps={F},scale={W}:{H}",
                             "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)


def render_clip(src, spot, W, H, F, out, stickers_dir, tick=None):
    cv2, np = _cv()
    sp = Spot(spot, W, H, F, stickers_dir)
    dec = decode(src, sp.a, sp.b - sp.a, W, H, F)
    enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(F), "-i", "-",
                            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    fsz = W * H * 3; i = 0
    while True:
        buf = dec.stdout.read(fsz)
        if len(buf) < fsz: break
        fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
        enc.stdin.write(sp.frame(fr, sp.a + i / F, i, i == 0).tobytes()); i += 1
        if tick and i % 15 == 0: tick(i / F / max(sp.b - sp.a, 0.1))
    dec.stdout.close(); enc.stdin.close(); enc.wait(); dec.wait()
    if i == 0 or enc.returncode != 0: raise RuntimeError("could not prepare a blur or zoom spot")


def spot_preview(src, spot, t, W, H, F, stickers_dir):
    """one picture of exactly what the final video will show at time t"""
    cv2, np = _cv()
    sp = Spot(spot, W, H, F, stickers_dir)
    a = sp.a if sp.track else t
    d = max(0.1, t - a + 0.2)
    dec = decode(src, a, d, W, H, F); fsz = W * H * 3; i = 0; last = None
    while True:
        buf = dec.stdout.read(fsz)
        if len(buf) < fsz: break
        fr = np.frombuffer(buf, np.uint8).reshape(H, W, 3).copy()
        tt = a + i / F
        last = sp.frame(fr, tt, i, i == 0) if (sp.a <= tt <= sp.b or sp.track) else fr
        i += 1
        if tt >= t - 0.5 / F: break
    dec.kill()
    if last is None: raise RuntimeError("no picture at that time")
    ok, jpg = cv2.imencode(".jpg", last, [cv2.IMWRITE_JPEG_QUALITY, 88])
    return jpg.tobytes()


def frame_jpg(src, t, width=900):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.3f}", "-i", src, "-frames:v", "1", "-vf", f"scale={width}:-2",
                        "-q:v", "3", "-f", "mjpeg", "-"], capture_output=True)
    if not r.stdout: raise RuntimeError("could not read a picture there")
    return r.stdout
# ======================= batch 2: preview, music, inserts, green screen, vertical =======================
def clip_ranges(ranges, a, b):
    out = []
    for x, y in ranges:
        lo, hi = max(x, a), min(y, b)
        if hi - lo > 0.1: out.append([lo, hi])
    return out


def _is_img(name):
    return str(name).lower().endswith((".jpg", ".jpeg", ".png", ".webp"))


def _find_media(name, K, order=("broll", "sticker", "photo")):
    name = os.path.basename(str(name or ""))
    for k in order:
        p = os.path.join(K[k], name)
        if os.path.isfile(p): return p
    return None


def _boxpx(it, W, H):
    p = it.get("pts") or [[0.6, 0.1], [0.95, 0.4]]
    (x0, y0), (x1, y1) = p[0], p[1]
    x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
    bx, by = int(x0 * W) // 2 * 2, int(y0 * H) // 2 * 2
    bw, bh = max(16, int((x1 - x0) * W) // 2 * 2), max(16, int((y1 - y0) * H) // 2 * 2)
    return bx, by, bw, bh


def _media_input(path, dur, F):
    if _is_img(path): return ["-loop", "1", "-framerate", str(F), "-t", f"{max(dur, 0.5):.3f}", "-i", path]
    return ["-stream_loop", "-1", "-i", path]


def insert_stage(items, last, W, H, F, ranges, offs, lead, n_in, K):
    """pictures or clips placed in a box you drew"""
    items = [i for i in (items or []) if isinstance(i, dict) and i.get("file")]
    if not items: return None
    inputs, parts = [], []
    for j, it in enumerate(items):
        p = _find_media(it["file"], K)
        if not p: continue
        st = fnum(it.get("start")); en_ = max(st + 0.3, fnum(it.get("end"), st + 3))
        sp = out_spans(st, en_, ranges, offs, lead)
        if not sp: continue
        s0, e0 = sp[0][0], sp[-1][1]
        bx, by, bw, bh = _boxpx(it, W, H)
        fit = it.get("fit", "fit")
        inputs += _media_input(p, e0 - s0 + 0.5, F)
        if fit == "fill": sc = f"scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh}"
        elif fit == "stretch": sc = f"scale={bw}:{bh}"
        else: sc = f"scale={bw}:{bh}:force_original_aspect_ratio=decrease"
        fade = ""
        if it.get("fade", True) and e0 - s0 > 1:
            fade = f",fade=t=in:st=0:d=0.3:alpha=1,fade=t=out:st={max(e0 - s0 - 0.3, 0):.3f}:d=0.3:alpha=1"
        parts.append(f"[{n_in}:v]{sc},setsar=1,fps={F},format=yuva420p{fade},setpts=PTS-STARTPTS+{s0:.3f}/TB[ins{j}]")
        en = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in sp)
        parts.append(f"[{last}][ins{j}]overlay=x={bx}+({bw}-overlay_w)/2:y={by}+({bh}-overlay_h)/2:enable='{en}':eof_action=pass[iv{j}]")
        last = f"iv{j}"; n_in += 1
    return inputs, parts, last, n_in


def green_stage(g, last, W, H, F, ranges, offs, lead, n_in, K):
    """key out the green and put the person in front of a picture, clip or color"""
    if not g or not g.get("on"): return None
    segs = [s for s in (g.get("segs") or []) if isinstance(s, dict) and s.get("bg")]
    if not segs: return None
    key = hexcol(g.get("color"), "00ff00")
    kc = key[2:]
    r, gg, b = int(kc[0:2], 16), int(kc[2:4], 16), int(kc[4:6], 16)
    typ = "blue" if b > gg and b > r else "green"
    sim = max(0.01, min(0.6, fnum(g.get("sim"), 0.15))); bl = max(0.0, min(0.5, fnum(g.get("blend"), 0.1)))
    spill = max(0.0, min(1.0, fnum(g.get("spill"), 0.6)))
    inputs, parts = [], []
    for j, s in enumerate(segs):
        st = fnum(s.get("start")); en_ = max(st + 0.3, fnum(s.get("end"), st + 3))
        sp = out_spans(st, en_, ranges, offs, lead)
        if not sp: continue
        s0, e0 = sp[0][0], sp[-1][1]
        bg = str(s["bg"]); fit = s.get("fit", "fill")
        bgc = hexcol(s.get("bgcolor"), "000000")
        if bg.startswith("#"):
            parts.append(f"color=c={hexcol(bg)}:s={W}x{H}:r={F}:d={e0 - s0 + 0.5:.3f},format=yuv420p,setpts=PTS-STARTPTS+{s0:.3f}/TB[bg{j}]")
        else:
            p = _find_media(bg, K)
            if not p: continue
            inputs += _media_input(p, e0 - s0 + 0.5, F)
            if fit == "box":
                bx, by, bw, bh = _boxpx(s, W, H)
                fitf = (f"scale={bw}:{bh}:force_original_aspect_ratio=decrease,setsar=1,"
                        f"pad={W}:{H}:{bx}+({bw}-iw)/2:{by}+({bh}-ih)/2:color={bgc}")
            elif fit == "fit":
                fitf = f"scale={W}:{H}:force_original_aspect_ratio=decrease,setsar=1,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color={bgc}"
            else:
                fitf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
            parts.append(f"[{n_in}:v]{fitf},fps={F},format=yuv420p,setpts=PTS-STARTPTS+{s0:.3f}/TB[bg{j}]")
            n_in += 1
        en = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in sp)
        parts.append(f"[{last}]split[ga{j}][gb{j}]")
        parts.append(f"[gb{j}]despill=type={typ}:mix={spill:.2f}:expand=0.1,chromakey={key}:{sim:.3f}:{bl:.3f},format=yuva420p[fg{j}]")
        parts.append(f"[bg{j}][fg{j}]overlay=eof_action=pass[gs{j}]")
        parts.append(f"[ga{j}][gs{j}]overlay=enable='{en}':eof_action=pass[gv{j}]")
        last = f"gv{j}"
    return inputs, parts, last, n_in


def green_preview(src, t, g, seg_index, W, H, F, K):
    g = dict(g, on=True)
    segs = [dict(s) for s in (g.get("segs") or []) if isinstance(s, dict) and s.get("bg")]
    if not segs: raise RuntimeError("pick a background first")
    s = segs[min(seg_index, len(segs) - 1)]; s["start"] = 0; s["end"] = 5; g["segs"] = [s]
    gp = green_stage(g, "src", W, H, F, [[0, 10]], [0], 0, 1, K)
    if not gp: raise RuntimeError("could not build the green screen picture")
    ins, parts, last, _ = gp
    graph = "[0:v]setpts=PTS-STARTPTS,format=yuv420p[src];" + ";".join(parts)
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.3f}", "-i", src] + ins + ["-filter_complex", graph, "-map", f"[{last}]", "-frames:v", "1", "-q:v", "3", "-f", "mjpeg", "-"]
    r = subprocess.run(cmd, capture_output=True)
    if not r.stdout: raise RuntimeError((r.stderr or b"").decode()[-300:] or "preview failed")
    return r.stdout


def music_stage(m, alast, total, n_in, K):
    """background music, optionally dipping under the voice"""
    if not m or not m.get("file"): return None
    p = os.path.join(K["music"], os.path.basename(str(m["file"])))
    if not os.path.isfile(p): return None
    vol = max(-40.0, min(0.0, fnum(m.get("vol"), -20)))
    parts = [f"[{n_in}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.1f}dB,atrim=duration={total:.3f},"
             f"afade=t=in:st=0:d=1.5,afade=t=out:st={max(total - 2.5, 0):.3f}:d=2.5[mus]"]
    if m.get("duck", True):
        parts.append(f"[{alast}]asplit=2[vox][vox2]")
        parts.append(f"[mus][vox]{dip_filter()}[duck]")
        parts.append("[vox2][duck]amix=inputs=2:normalize=0:duration=first[mixed]")
    else:
        parts.append(f"[{alast}][mus]amix=inputs=2:normalize=0:duration=first[mixed]")
    return ["-stream_loop", "-1", "-i", p], parts, "mixed", n_in + 1


def vertical_stage(v, last, W, H):
    """crop to 9:16 around a point, optionally scale to 1080x1920"""
    cw = int(H * 9 / 16) // 2 * 2
    if cw >= W: return [], last, W, H
    cx = max(0.0, min(1.0, fnum(v.get("x"), 0.5))) * W
    x = int(max(0, min(W - cw, cx - cw / 2)))
    f = f"[{last}]crop={cw}:{H}:{x}:0"
    nw, nh = cw, H
    if v.get("hd", True):
        f += ",scale=1080:1920:flags=lanczos"; nw, nh = 1080, 1920
    return [f + ",setsar=1[vert]"], "vert", nw, nh


# ======================= output profiles =======================
PROFILES = {
    "source": {"codec": "h264", "crf": 20, "preset": "veryfast", "abr": "160k"},
    "youtube": {"codec": "h264", "crf": 18, "preset": "medium", "fps": 60, "gop": True, "abr": "192k"},
    "firetv": {"codec": "h264", "crf": 21, "preset": "medium", "maxh": 1080, "fps": 60, "maxrate": "12M", "buf": "24M", "level": "4.1", "abr": "192k"},
    "firetv4k": {"codec": "hevc", "crf": 24, "preset": "medium", "maxh": 2160, "fps": 60, "maxrate": "25M", "buf": "50M", "abr": "256k"},
    "phone": {"codec": "h264", "crf": 26, "preset": "veryfast", "maxh": 720, "fps": 30, "abr": "128k"},
    "tiny": {"codec": "h264", "crf": 29, "preset": "veryfast", "maxh": 480, "fps": 30, "abr": "96k"},
}


def profile_stage(name, last, F):
    p = PROFILES.get(name or "source") or PROFILES["source"]
    f = []
    mh = p.get("maxh")
    if mh: f.append(f"scale=w='if(gt(iw,ih),-2,min(iw,{mh}))':h='if(gt(iw,ih),min(ih,{mh}),-2)':flags=lanczos")
    if p.get("fps") and F > p["fps"] + 0.5: f.append(f"fps={p['fps']}")
    if not f: return None
    return [f"[{last}]" + ",".join(f) + "[pf]"], "pf"


def encode_args(name, F, preview=False):
    if preview:
        return ["-c:a", "aac", "-b:a", "96k", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-movflags", "+faststart"]
    p = PROFILES.get(name or "source") or PROFILES["source"]
    a = ["-c:a", "aac", "-ac", "2", "-b:a", p["abr"], "-pix_fmt", "yuv420p"]
    if p["codec"] == "hevc":
        a += ["-c:v", "libx265", "-preset", p["preset"], "-crf", str(p["crf"]), "-tag:v", "hvc1", "-x265-params", "log-level=error"]
    else:
        a += ["-c:v", "libx264", "-preset", p["preset"], "-crf", str(p["crf"])]
        if p.get("level"): a += ["-profile:v", "high", "-level", p["level"]]
        if p.get("gop"): a += ["-g", str(max(2, int(F / 2))), "-bf", "2"]
    if p.get("maxrate"): a += ["-maxrate", p["maxrate"], "-bufsize", p["buf"]]
    return a + ["-movflags", "+faststart"]
# ======================= batch 3: skin-tone scan =======================
def skin_scan(path, step=1.0, on_progress=None, faces=True, dur=0.0):
    """sample one small frame every `step` seconds, return [(t, skin_ratio)] with faces left out"""
    cv2, np = _cv()
    w, h = 160, 90
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps=1/{step},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    cas = None
    if faces:
        try:
            cas = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
            if cas.empty(): cas = None
        except Exception:
            cas = None
    out, i, n = [], 0, w * h * 3
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n: break
        im = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        ycc = cv2.cvtColor(im, cv2.COLOR_BGR2YCrCb)
        m = cv2.inRange(ycc, (40, 135, 85), (255, 173, 127))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        if cas is not None:
            g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
            for (x, y, fw, fh) in cas.detectMultiScale(g, 1.15, 4, minSize=(14, 14)):
                px, py = int(fw * 0.35), int(fh * 0.6)
                m[max(0, y - py // 2):y + fh + py, max(0, x - px):x + fw + px] = 0
        out.append((i * step, float(np.count_nonzero(m)) / (w * h)))
        i += 1
        if on_progress and dur: on_progress(min(0.98, i * step / dur))
    p.stdout.close(); p.wait()
    return out


def scan_ranges(samples, step, thr, min_len, pad, gap=1.5):
    """turn per-sample scores into start/end ranges"""
    segs = []
    for t, r in samples:
        if r >= thr:
            if segs and t - segs[-1][1] <= gap + step: segs[-1][1] = t + step
            else: segs.append([t, t + step, r])
            segs[-1][2] = max(segs[-1][2], r)
    res = []
    for a, b, r in segs:
        if b - a >= min_len: res.append({"start": round(max(0, a - pad), 2), "end": round(b + pad, 2), "score": round(r, 3)})
    return res

# ======================= batch 4: auto-editor silence + Blender titles =======================
def _tool(name, extra=()):
    import shutil
    for p in (shutil.which(name),) + tuple(extra):
        if p and os.path.isfile(p): return p
    return name


def silence_ranges(path, thr=4.0, margin=0.15, min_len=0.6, tmpdir="/tmp"):
    """ask auto-editor where the quiet parts are; returns [{start,end}] in seconds"""
    import json as _j, uuid as _u
    out = os.path.join(tmpdir, "sil_" + _u.uuid4().hex[:8] + ".v1")
    cmd = [_tool("auto-editor", ("/opt/venv/bin/auto-editor",)), path, "--edit", f"audio:threshold={max(0.5, min(40.0, thr)):g}%",
           "--margin", f"{max(0.0, min(1.0, margin)):g}sec", "--export", "v1", "-o", out]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if not os.path.isfile(out): raise RuntimeError((r.stderr or r.stdout or "auto-editor failed")[-300:])
    try:
        j = _j.load(open(out))
    finally:
        try: os.remove(out)
        except OSError: pass
    tb = j.get("timebase", "30/1")
    n, d = (tb.split("/") + ["1"])[:2]
    fps = float(n) / max(float(d), 1e-6)
    res = []
    for a, b, sp in j.get("chunks", []):
        if sp >= 99999:
            # trim extra off both edges so soft word endings and starts are never clipped
            pad = 0.12
            s0, e0 = a / fps + pad, b / fps - pad
            if e0 - s0 >= min_len:
                res.append({"start": round(s0, 2), "end": round(e0, 2)})
    return res


def render_title(a, out_mov, script, on_progress=None):
    """Blender draws an animated title with a see-through background; ffmpeg packs it into a .mov"""
    import tempfile, shutil, json
    wd = tempfile.mkdtemp(prefix="title_")
    try:
        a = dict(a, out=wd)
        fr = int(a["dur"] * a["fps"])
        cmd = [_tool("blender"), "-b", "-noaudio", "--python", script, "--", json.dumps(a)]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        tail = []
        for ln in p.stdout:
            tail = (tail + [ln])[-12:]
            if on_progress and ln.startswith("Fra:") is False and "Saved:" in ln:
                on_progress(min(0.9, len([x for x in os.listdir(wd) if x.endswith(".png")]) / max(fr, 1)))
        p.wait()
        pngs = sorted(x for x in os.listdir(wd) if x.endswith(".png"))
        if not pngs: raise RuntimeError("Blender made no pictures: " + "".join(tail)[-300:])
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", str(a["fps"]), "-i", os.path.join(wd, "f_%04d.png"), "-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", out_mov], capture_output=True, text=True)
        if not os.path.isfile(out_mov): raise RuntimeError(r.stderr[-300:])
    finally:
        shutil.rmtree(wd, ignore_errors=True)

# ======================= batch 5: subtitles as transcript =======================
TEXT_SUBS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text")


def parse_subs(text):
    """SRT or VTT text -> [{start,end,text}]"""
    text = (text or "").replace("\r", "").replace("﻿", "")
    out = []
    ts = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"
    pat = re.compile(ts + r"\s*-->\s*" + ts)
    def sec(h, m, s, ms): return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000.0
    for block in re.split(r"\n\s*\n", text):
        lines = [l for l in block.split("\n") if l.strip()]
        for i, l in enumerate(lines):
            m = pat.search(l)
            if not m: continue
            g = m.groups()
            body = " ".join(lines[i + 1:])
            body = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", body)
            body = re.sub(r"\s+", " ", body).strip()
            if body: out.append({"start": round(sec(*g[0:4]), 2), "end": round(sec(*g[4:8]), 2), "text": body})
            break
    out.sort(key=lambda x: x["start"])
    return out


def subs_streams(path):
    import json as _j
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries", "stream=index,codec_name:stream_tags=language,title", "-of", "json", path], capture_output=True, text=True)
    try: ss = _j.loads(r.stdout).get("streams", [])
    except Exception: ss = []
    res = []
    for i, s in enumerate(ss):
        t = s.get("tags") or {}
        res.append({"index": i, "codec": s.get("codec_name", ""), "lang": t.get("language", ""), "title": t.get("title", ""), "text": s.get("codec_name", "") in TEXT_SUBS})
    return res


def extract_sub(path, idx):
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:s:{int(idx)}", "-f", "srt", "-"], capture_output=True, text=True, timeout=300)
    if not r.stdout.strip(): raise RuntimeError("could not read those subtitles (they may be pictures, not text)")
    return r.stdout


def sidecars(path):
    d, b = os.path.split(path)
    stem = os.path.splitext(b)[0]
    return sorted(n for n in os.listdir(d) if n.startswith(stem) and n.lower().endswith((".srt", ".vtt")) and n != b)


def lines_from_subs(subs, duration=0.0):
    """transcript lines; word times are spread evenly inside each subtitle, so they are approximate"""
    lines = []
    for s in subs:
        ws = s["text"].split()
        if not ws or s["end"] <= s["start"]: continue
        tot = sum(len(w) + 1 for w in ws); t = s["start"]; words = []
        for w in ws:
            d = (s["end"] - s["start"]) * (len(w) + 1) / tot
            words.append([round(t, 2), round(t + d, 2), w]); t += d
        lines.append({"id": len(lines), "start": s["start"], "end": s["end"], "text": s["text"], "keep": True, "broll": "", "words": words})
    return lines

# ======================= batch 6: word-highlight captions =======================
def ass_color(hexc):
    h = hexcol(hexc, "ffdd00")[2:]
    return "&H00%s%s%s&" % (h[4:6], h[2:4], h[0:2])


def words_match(cw, text):
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower())
    return len(cw) > 1 and norm("".join(w[2] for w in cw)) == norm(text)


def ass_word_events(cw, hl, esc, cue_end):
    out = []
    for i, (s, e, w) in enumerate(cw):
        end = cw[i + 1][0] if i + 1 < len(cw) else cue_end
        end = max(end, s + 0.05)
        parts = []
        for j, (_, _, x) in enumerate(cw):
            if j == i: parts.append("{\\c%s\\fscx110\\fscy110}%s{\\c&H00FFFFFF&\\fscx100\\fscy100}" % (hl, esc(x)))
            else: parts.append(esc(x))
        out.append((s, end, " ".join(parts)))
    return out
# ======================= batch 7: face finder (auto blur + tall view follow) =======================
def detect_faces(path, step=0.5, on_progress=None, dur=0.0):
    """face boxes (normalized x0,y0,x1,y1) every `step` seconds"""
    cv2, np = _cv()
    w, h = 480, 270
    cas = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml"))
    if cas.empty(): raise RuntimeError("face finder is not available in this install")
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps=1/{step},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    out, i, n = [], 0, w * h
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n: break
        g = np.frombuffer(buf, np.uint8).reshape(h, w)
        g = cv2.equalizeHist(g)
        bx = cas.detectMultiScale(g, 1.1, 5, minSize=(18, 18))
        out.append((i * step, [(float(x) / w, float(y) / h, float(x + fw) / w, float(y + fh) / h) for (x, y, fw, fh) in bx]))
        i += 1
        if on_progress and dur: on_progress(min(0.97, i * step / dur))
    p.stdout.close(); p.wait()
    return out


def face_tracks(samples, step, grow=0.3, max_seg=8.0, min_len=1.0):
    """link boxes over time -> [{start,end,box}] ready to be tracked blur spots"""
    act, done = [], []
    def close(tr):
        if tr["end"] - tr["start"] + step >= min_len: done.append(tr)
    for t, boxes in samples:
        used = set()
        for tr in list(act):
            cx, cy = (tr["last"][0] + tr["last"][2]) / 2, (tr["last"][1] + tr["last"][3]) / 2
            best, bd = None, 0.12
            for j, b in enumerate(boxes):
                if j in used: continue
                d = abs((b[0] + b[2]) / 2 - cx) + abs((b[1] + b[3]) / 2 - cy)
                if d < bd: best, bd = j, d
            if best is not None:
                used.add(best); tr["last"] = boxes[best]; tr["end"] = t
            if best is None and t - tr["end"] > 1.5 or t - tr["start"] > max_seg:
                act.remove(tr); close(tr)
        for j, b in enumerate(boxes):
            if j not in used: act.append({"start": t, "end": t, "first": b, "last": b})
    for tr in act: close(tr)
    res = []
    for tr in done:
        x0, y0, x1, y1 = tr["first"]; w, h = x1 - x0, y1 - y0
        box = [max(0, x0 - w * grow), max(0, y0 - h * grow), min(1, x1 + w * grow), min(1, y1 + h * grow)]
        res.append({"start": round(max(0, tr["start"] - 0.3), 2), "end": round(tr["end"] + step + 0.3, 2), "box": [round(v, 3) for v in box]})
    return res


def face_follow(samples, step):
    """where the main (biggest) face is over time -> [[t, x_center]] with only real moves kept"""
    pts = []
    last = 0.5
    for t, boxes in samples:
        if boxes:
            b = max(boxes, key=lambda q: (q[2] - q[0]) * (q[3] - q[1])); last = (b[0] + b[2]) / 2
        pts.append((t, last))
    k = 2
    sm = [(t, sum(p[1] for p in pts[max(0, i - k):i + k + 1]) / len(pts[max(0, i - k):i + k + 1])) for i, (t, _) in enumerate(pts)]
    keys = []
    for t, x in sm:
        if not keys or abs(x - keys[-1][1]) > 0.04 or t - keys[-1][0] > 6: keys.append([round(t, 1), round(x, 3)])
    return keys


def map_follow_keys(keys, ranges, offs, lead):
    """source-time keys -> output-time keys (cut parts drop out)"""
    out = []
    for t, x in keys:
        for (a, b), o in zip(ranges, offs):
            if a <= t <= b:
                out.append([round(o + (t - a) + lead, 3), x]); break
    return out


def vertical_stage(v, last, W, H):
    """crop to 9:16 around a point or a moving point, optionally scale to 1080x1920"""
    cw = int(H * 9 / 16) // 2 * 2
    if cw >= W: return [], last, W, H
    keys = v.get("_keys") or []
    if len(keys) >= 2:
        e = f"{keys[-1][1]:.4f}"
        for i in range(len(keys) - 2, -1, -1):
            t0, x0 = keys[i]; t1, x1 = keys[i + 1]
            e = f"if(lt(t,{t1:.3f}),{x0:.4f}+({x1:.4f}-{x0:.4f})*(t-{t0:.3f})/{max(t1 - t0, 0.01):.3f},{e})"
        e = f"if(lt(t,{keys[0][0]:.3f}),{keys[0][1]:.4f},{e})"
        xe = f"'clip(({e})*iw-{cw // 2},0,iw-{cw})'"
        f = f"[{last}]crop={cw}:{H}:{xe}:0"
    else:
        cx = max(0.0, min(1.0, fnum(v.get("x"), 0.5))) * W
        x = int(max(0, min(W - cw, cx - cw / 2)))
        f = f"[{last}]crop={cw}:{H}:{x}:0"
    nw, nh = cw, H
    if v.get("hd", True):
        f += ",scale=1080:1920:flags=lanczos"; nw, nh = 1080, 1920
    return [f + ",setsar=1[vert]"], "vert", nw, nh

# ======================= batch 8: voice-only mute (centre-channel removal) =======================
def swear_audio(swears, label_in, label_out, dur):
    """mute, bleep, or 'voice only': in voice spans the centre of the stereo picture (where speech sits) is taken out
    and the sides (music, effects) stay"""
    mute = [(s["start"], s["end"]) for s in swears if s.get("mode") in ("bleep", "mute", "voice")]
    bleep = [(s["start"], s["end"]) for s in swears if s.get("mode") == "bleep"]
    voice = [(s["start"], s["end"]) for s in swears if s.get("mode") == "voice"]
    if not mute: return [], label_in
    ex = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in mute)
    parts, mix = [], []
    if voice:
        parts.append(f"[{label_in}]asplit=2[swa][swv]")
        ev = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in voice)
        parts.append(f"[swv]aformat=channel_layouts=stereo,pan=stereo|c0=0.8*c0-0.8*c1|c1=0.8*c1-0.8*c0,volume='if({ev},1,0)':eval=frame[swvv]")
        parts.append(f"[swa]volume='if({ex},0,1)':eval=frame[swm]")
        mix = ["[swm]", "[swvv]"]
    else:
        parts.append(f"[{label_in}]volume='if({ex},0,1)':eval=frame[swm]")
        mix = ["[swm]"]
    if bleep:
        eb = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in bleep)
        parts.append(f"sine=f={SWEAR_BLEEP_HZ}:r=48000:d={dur:.2f},aformat=channel_layouts=stereo,volume='if({eb},0.22,0)':eval=frame[swb]")
        mix.append("[swb]")
    if len(mix) > 1: parts.append("".join(mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first[{label_out}]")
    else: parts.append(f"[swm]anull[{label_out}]")
    return parts, label_out

# ======================= batch 9: Kokoro voice (read aloud + voice-overs) =======================
_TTS = {}
VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_sky", "am_adam", "am_michael", "bf_emma", "bm_george"]


def tts_wav(text, voice="af_heart", speed=1.0):
    import threading, io
    if "lock" not in _TTS: _TTS["lock"] = threading.Lock()
    with _TTS["lock"]:
        if "m" not in _TTS:
            p = "/work/pylibs_tts"
            if p not in sys.path: sys.path.append(p)
            from kokoro_onnx import Kokoro
            _TTS["m"] = Kokoro("/work/models/kokoro-v1.0.onnx", "/work/models/voices-v1.0.bin")
        import soundfile as sf
        v = voice if voice in VOICES else "af_heart"
        s, sr = _TTS["m"].create(str(text)[:900], voice=v, speed=max(0.6, min(1.4, fnum(speed, 1.0))), lang="en-gb" if v.startswith("b") else "en-us")
        b = io.BytesIO(); sf.write(b, s, sr, format="WAV"); return b.getvalue()


def vo_stage(items, alast, n_in, ranges, offs, lead, K):
    """voice-over clips placed at a spot of the video; the video sound can dip while they talk"""
    items = [i for i in (items or []) if isinstance(i, dict) and i.get("file")]
    inputs, parts, tags = [], [], []
    for j, it in enumerate(items):
        p = os.path.join(K["music"], os.path.basename(str(it["file"])))
        if not os.path.isfile(p): continue
        st = fnum(it.get("start"))
        sp = out_spans(st, st + 0.5, ranges, offs, lead)
        if not sp: continue
        ms = int(sp[0][0] * 1000)
        vol = max(-20.0, min(12.0, fnum(it.get("vol"), 0)))
        inputs += ["-i", p]
        parts.append(f"[{n_in}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.1f}dB,adelay={ms}|{ms}[vo{j}]")
        tags.append(f"[vo{j}]"); n_in += 1
    if not tags: return None
    if len(tags) > 1: parts.append("".join(tags) + f"amix=inputs={len(tags)}:normalize=0:duration=longest[vot]")
    else: parts.append(f"{tags[0]}anull[vot]")
    if any(i.get("duck", True) for i in items):
        parts.append("[vot]asplit=2[vk][vm]")
        parts.append(f"[{alast}][vk]{dip_filter(20, 400, 10)}[dk]")
        parts.append("[dk][vm]amix=inputs=2:normalize=0:duration=first[vomix]")
    else:
        parts.append(f"[{alast}][vot]amix=inputs=2:normalize=0:duration=first[vomix]")
    return inputs, parts, "vomix", n_in


# ======================= batch 12: MLT / melt (rough cut + project file) =======================
def mlt_xml(src, ranges, F, W, H, dur):
    from xml.sax.saxutils import escape
    if abs(F - 29.97) < 0.02: num, den = 30000, 1001
    elif abs(F - 23.976) < 0.02: num, den = 24000, 1001
    elif abs(F - 59.94) < 0.03: num, den = 60000, 1001
    else: num, den = int(round(F * 1000)), 1000
    fr = lambda t: int(round(t * num / den))
    ent = []
    for a, b in ranges:
        i, o = fr(a), fr(b) - 1
        if o > i: ent.append(f'    <entry producer="src" in="{i}" out="{o}"/>')
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<mlt LC_NUMERIC="C" version="7.0.0">\n'
            f' <profile description="cockpit" width="{W}" height="{H}" progressive="1" sample_aspect_num="1" sample_aspect_den="1" '
            f'display_aspect_num="{W}" display_aspect_den="{H}" frame_rate_num="{num}" frame_rate_den="{den}" colorspace="709"/>\n'
            f' <producer id="src" in="0" out="{fr(dur) - 1}">\n  <property name="resource">{escape(src)}</property>\n </producer>\n'
            f' <playlist id="cuts">\n' + "\n".join(ent) + '\n </playlist>\n'
            f' <tractor id="main"><track producer="cuts"/></tractor>\n</mlt>\n')


def melt_render(xml_path, out, cb):
    import subprocess, re
    melt = _tool("melt", ("/usr/bin/melt", "/usr/local/bin/melt"))
    p = subprocess.Popen([melt, xml_path, "-consumer", "avformat:" + out, "vcodec=libx264", "acodec=aac", "crf=23", "preset=veryfast", "pix_fmt=yuv420p"],
                         stderr=subprocess.PIPE, stdout=subprocess.DEVNULL)
    buf = b""
    while True:
        c = p.stderr.read(256)
        if not c: break
        buf = (buf + c)[-400:]
        m = re.findall(rb"percentage:\s*(\d+)", buf)
        if m: cb(min(0.99, int(m[-1]) / 100.0))
    if p.wait() != 0: raise RuntimeError("melt failed: " + buf.decode("ascii", "ignore")[-200:])


# ======================= batch 16: timed music tracks and audio cuts =======================
def mute_stage(items, alast, ranges, offs, lead):
    """silence the video's own sound for set stretches (music and added sounds keep going)"""
    en = []
    for it in (items or []):
        if not isinstance(it, dict): continue
        s, e = fnum(it.get("start")), fnum(it.get("end"))
        if e <= s: continue
        for a, b in out_spans(s, e, ranges, offs, lead): en.append(f"between(t,{a:.3f},{b:.3f})")
    if not en: return None
    return [f"[{alast}]volume=0:enable='{'+'.join(en)}'[muted]"], "muted"


def tracks_stage(items, alast, total, n_in, ranges, offs, lead, K):
    """music tracks that start and stop at set times, can repeat, fade, and dip under the voice"""
    items = [i for i in (items or []) if isinstance(i, dict) and i.get("file")]
    inputs, parts, tags = [], [], []
    for j, it in enumerate(items):
        p = os.path.join(K["music"], os.path.basename(str(it["file"])))
        if not os.path.isfile(p): continue
        st = max(0.0, fnum(it.get("start"))); en = fnum(it.get("end"), 0)
        if en <= st: en = st + 1e6
        sp = out_spans(st, en, ranges, offs, lead)
        if not sp: continue
        t0 = 0.0 if st <= 0 else sp[0][0]
        dur = max(0.5, min(sp[-1][1], total) - t0)
        vol = max(-40.0, min(6.0, fnum(it.get("vol"), -20))); fd = max(0.0, min(10.0, fnum(it.get("fade"), 1.5))); ms = int(t0 * 1000)
        inputs += (["-stream_loop", "-1"] if it.get("loop", True) else []) + ["-i", p]
        parts.append(f"[{n_in}:a]aresample=48000,aformat=channel_layouts=stereo,volume={vol:.1f}dB,atrim=duration={dur:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:st=0:d={fd:.2f},afade=t=out:st={max(dur - fd, 0):.3f}:d={fd:.2f},adelay={ms}|{ms}[trk{j}]")
        tags.append(f"[trk{j}]"); n_in += 1
    if not tags: return None
    if len(tags) > 1: parts.append("".join(tags) + f"amix=inputs={len(tags)}:normalize=0:duration=longest[trkt]")
    else: parts.append(f"{tags[0]}anull[trkt]")
    if any(i.get("duck", True) for i in items):
        parts.append(f"[{alast}]asplit=2[tv][tv2]")
        parts.append(f"[trkt][tv]{dip_filter()}[tdk]")
        parts.append("[tv2][tdk]amix=inputs=2:normalize=0:duration=first[trkmix]")
    else:
        parts.append(f"[{alast}][trkt]amix=inputs=2:normalize=0:duration=first[trkmix]")
    return inputs, parts, "trkmix", n_in


DIP = {}
def dip_filter(attack=30, release=600, ratio=12):
    """the 'dip under the voice' filter; the person's dip options (if any) replace the usual numbers"""
    d = DIP or {}
    r = max(1.0, min(20.0, fnum(d.get("ratio"), ratio))); a = max(1.0, min(2000.0, fnum(d.get("attack"), attack)))
    rl = max(10.0, min(9000.0, fnum(d.get("release"), release))); th = max(0.001, min(0.5, fnum(d.get("threshold"), 0.02)))
    return f"sidechaincompress=threshold={th:.4f}:ratio={r:.1f}:attack={a:.0f}:release={rl:.0f}"


_BODY = {}
def _body_load():
    if "s" not in _BODY:
        try:
            import onnxruntime as ort
            _BODY["s"] = ort.InferenceSession("/models/nn/nudenet/320n.onnx", providers=["CPUExecutionProvider"])
        except Exception:
            _BODY["s"] = None
    return _BODY["s"]


def _body_score(sess, cv2, np, im):
    """best confidence (0-1) of an exposed breast, buttocks, genital or anus box in this frame"""
    if sess is None: return 0.0, []
    hh, ww = im.shape[:2]; m = max(hh, ww)
    pad = cv2.copyMakeBorder(im, 0, m - hh, 0, m - ww, cv2.BORDER_CONSTANT)
    blob = cv2.dnn.blobFromImage(pad, 1 / 255.0, (320, 320), (0, 0, 0), swapRB=True, crop=False)
    o = np.transpose(np.squeeze(sess.run(None, {sess.get_inputs()[0].name: blob})[0]))
    sc = float(o[:, [4 + 2, 4 + 3, 4 + 4, 4 + 6, 4 + 14]].max())
    fb = []
    k = m / 320.0
    for r in o[(o[:, [5, 16]].max(axis=1) > 0.4)]:
        fb.append((int((r[0] - r[2] / 2) * k), int((r[1] - r[3] / 2) * k), int(r[2] * k), int(r[3] * k)))
    return sc, fb


_CLS = {}
def _cls_score(cv2, np, im):
    """whole-frame 'sexual content' chance (0-1) from a small vision model; 0 if the model is missing"""
    if "s" not in _CLS:
        try:
            import onnxruntime as ort
            _CLS["s"] = ort.InferenceSession("/models/nsfwcls/m.onnx", providers=["CPUExecutionProvider"])
        except Exception:
            _CLS["s"] = None
    se = _CLS["s"]
    if se is None: return 0.0
    x = cv2.resize(im, (384, 384))[:, :, ::-1].astype(np.float32) / 255.0
    x = ((x - 0.5) / 0.5).transpose(2, 0, 1)[None]
    o = se.run(None, {se.get_inputs()[0].name: x})[0][0]
    e = np.exp(o - o.max())
    return float((e / e.sum())[1])


def skin_scan2(path, step=1.0, on_progress=None, dur=0.0, vw=0, vh=0, ss=0.0, to=0.0, mode="normal"):
    """like skin_scan but keeps several numbers per frame so the page can be adjusted without rescanning:
    [t, normal_small, normal_med, normal_large, strict_small, strict_med, strict_large, face_fraction]
    small/med/large = how much room is cut around each face (front and side faces)"""
    cv2, np = _cv()
    bsess = _body_load()
    w, h = 320, 180
    sc = min(w / vw, h / vh) if vw and vh else 1.0
    iw, ih = (int(vw * sc), int(vh * sc)) if vw and vh else (w, h)
    area = float(max(1, iw * ih))
    cmd = ["ffmpeg", "-v", "error", "-i", path, "-vf", f"fps=1/{step},scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    if to > ss: cmd[3:3] = ["-ss", f"{ss:.2f}", "-t", f"{to - ss:.2f}"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    cas = []
    for nm in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
        try:
            c = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, nm))
            if not c.empty(): cas.append(c)
        except Exception:
            pass
    try:
        yn = cv2.FaceDetectorYN.create("/models/yunet/yunet.onnx", "", (w, h), 0.6, 0.3, 5000)
    except Exception:
        yn = None
    out, i, n = [], 0, w * h * 3
    while True:
        buf = p.stdout.read(n)
        if len(buf) < n: break
        im = np.frombuffer(buf, np.uint8).reshape(h, w, 3)
        ycc = cv2.cvtColor(im, cv2.COLOR_BGR2YCrCb)
        ms = []
        for lo, hi in (((40, 135, 85), (255, 173, 127)), ((60, 140, 92), (255, 165, 118))):
            m = cv2.inRange(ycc, lo, hi)
            ms.append(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)))
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        boxes = []
        for ci, c in enumerate(cas):
            for (x, y, fw, fh) in c.detectMultiScale(g, 1.15, 4, minSize=(24, 24)): boxes.append((x, y, fw, fh))
            if ci == 1:
                for (x, y, fw, fh) in c.detectMultiScale(cv2.flip(g, 1), 1.15, 4, minSize=(24, 24)): boxes.append((w - x - fw, y, fw, fh))
        if yn is not None:
            try:
                _, yf = yn.detect(im)
                for r in (yf if yf is not None else []): boxes.append((int(r[0]), int(r[1]), int(r[2]), int(r[3])))
            except Exception:
                pass
        turn = (mode == "fast" and i % 2 == 1)
        bsc, nfb = (0.0, []) if turn else _body_score(bsess, cv2, np, im)
        boxes += [(max(0, x), max(0, y), fw, fh) for (x, y, fw, fh) in nfb]
        fm = np.zeros((h, w), np.uint8)
        for (x, y, fw, fh) in boxes: fm[max(0, y):max(0, y) + fh, max(0, x):max(0, x) + fw] = 1
        row = [round(ss + i * step, 1)]
        for m0 in ms:
            for k in (1.0, 1.8, 2.8):
                m = m0.copy()
                for (x, y, fw, fh) in boxes:
                    px, py = int(fw * 0.35 * k), int(fh * 0.6 * k)
                    m[max(0, y - py // 2):y + fh + py, max(0, x - px):x + fw + px] = 0
                row.append(round(float(np.count_nonzero(m)) / area, 3))
        row.append(round(float(fm.sum()) / area, 3))
        if turn or (mode != "fast" and (mode == "sensitive" or row[1] >= 0.03 or bsc >= 0.05)): bsc = max(bsc, _cls_score(cv2, np, im))
        row.append(round(bsc, 3))
        out.append(row); i += 1
        if on_progress and dur: on_progress(min(0.98, i * step / ((to - ss) if to > ss else dur)))
    p.stdout.close(); p.wait()
    return out


def _body_boxes(sess, cv2, np, im, mn=0.3):
    """boxes (x, y, w, h) of exposed breast, buttocks, genital or anus parts"""
    if sess is None: return []
    hh, ww = im.shape[:2]; m = max(hh, ww); k = m / 320.0
    pad = cv2.copyMakeBorder(im, 0, m - hh, 0, m - ww, cv2.BORDER_CONSTANT)
    blob = cv2.dnn.blobFromImage(pad, 1 / 255.0, (320, 320), (0, 0, 0), swapRB=True, crop=False)
    o = np.transpose(np.squeeze(sess.run(None, {sess.get_inputs()[0].name: blob})[0]))
    out = []
    for r in o[(o[:, [6, 7, 8, 10, 18]].max(axis=1) > mn)]:
        out.append((int((r[0] - r[2] / 2) * k), int((r[1] - r[3] / 2) * k), int(r[2] * k), int(r[3] * k)))
    return out


def scene_box(path, start, end, vw=0, vh=0, n=8):
    """sample a few frames of a scene; return the box (0-1 of the picture) holding skin and exposed body parts
    outside faces, and where the faces are, so a blur box or zoom can be set up for it"""
    cv2, np = _cv()
    w, h = 320, 180
    sc = min(w / vw, h / vh) if vw and vh else 1.0
    iw, ih = (vw * sc, vh * sc) if vw and vh else (float(w), float(h))
    ox, oy = (w - iw) / 2.0, (h - ih) / 2.0
    start = max(0.0, start); end = max(end, start + 1.0)
    cas = []
    for nm in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
        try:
            c = cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, nm))
            if not c.empty(): cas.append(c)
        except Exception:
            pass
    try: yn = cv2.FaceDetectorYN.create("/models/yunet/yunet.onnx", "", (w, h), 0.6, 0.3, 5000)
    except Exception: yn = None
    bs = _body_load()
    X0, Y0, X1, Y1, fl = 1e9, 1e9, -1.0, -1.0, []
    frames = []
    for i in range(n):
        t = start + 0.3 + (end - start - 0.3) * i / max(1, n - 1)
        vf = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True, timeout=90).stdout
        if len(raw) != w * h * 3: continue
        im = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
        g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY)
        fb = []
        for ci, c in enumerate(cas):
            for (x, y, fw, fh) in c.detectMultiScale(g, 1.15, 4, minSize=(24, 24)): fb.append((x, y, fw, fh))
            if ci == 1:
                for (x, y, fw, fh) in c.detectMultiScale(cv2.flip(g, 1), 1.15, 4, minSize=(24, 24)): fb.append((w - x - fw, y, fw, fh))
        if yn is not None:
            try:
                _, yf = yn.detect(im)
                for r in (yf if yf is not None else []): fb.append((int(r[0]), int(r[1]), int(r[2]), int(r[3])))
            except Exception:
                pass
        fb += _body_score(bs, cv2, np, im)[1]
        frames.append((im, fb))
    pix = []
    for im, fb in frames:
        if not fb: continue
        x, y, fw, fh = max(fb, key=lambda q: q[2] * q[3])
        pt = im[max(0, y + int(fh * .3)):max(1, y + int(fh * .8)), max(0, x + int(fw * .25)):max(1, x + int(fw * .75))]
        if pt.size >= 30: pix.append(cv2.cvtColor(pt, cv2.COLOR_BGR2YCrCb).reshape(-1, 3))
    lo, hi = (60, 140, 92), (255, 165, 118)
    if pix:
        P = np.concatenate(pix).astype(np.float32); md = np.median(P, 0); sd = np.clip(P.std(0), 6, 12)
        lo = (35, int(md[1] - 2.2 * sd[1]), int(md[2] - 2.2 * sd[2])); hi = (255, int(md[1] + 2.2 * sd[1]), int(md[2] + 2.2 * sd[2]))
    for im, fb in frames:
        ycc = cv2.cvtColor(im, cv2.COLOR_BGR2YCrCb)
        m = cv2.morphologyEx(cv2.inRange(ycc, lo, hi), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        for (x, y, fw, fh) in fb:
            px, py = int(fw * 0.35), int(fh * 0.6)
            m[max(0, y - py // 2):max(0, y) + fh + py, max(0, x - px):max(0, x) + fw + px] = 0
        cs = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]
        bb = _body_boxes(bs, cv2, np, im)
        if not bb:
            big = [c for c in cs if cv2.contourArea(c) >= 0.01 * w * h]
            if big: bb = [cv2.boundingRect(max(big, key=cv2.contourArea))]
        if bb and X1 < 0:
            X0, Y0 = min(q[0] for q in bb), min(q[1] for q in bb)
            X1, Y1 = max(q[0] + q[2] for q in bb), max(q[1] + q[3] for q in bb)
        if fb:
            x, y, fw, fh = max(fb, key=lambda q: q[2] * q[3]); fl.append(((x + fw / 2 - ox) / iw, (y + fh / 2 - oy) / ih, fw / iw))
    box = None
    if X1 > 0:
        pw, ph = (X1 - X0) * 0.12, (Y1 - Y0) * 0.12
        box = [max(0.0, (X0 - pw - ox) / iw), max(0.0, (Y0 - ph - oy) / ih), min(1.0, (X1 + pw - ox) / iw), min(1.0, (Y1 + ph - oy) / ih)]
        box = [round(v, 3) for v in box]
    face = [round(float(sum(f[j] for f in fl) / len(fl)), 3) for j in range(3)] if fl else None
    return {"box": box, "face": face}
