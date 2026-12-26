"""autotool.py <photo|autoadjust|autolevels|normalize> in.png out.png: run one of Ed's picture tools on a single still (BGR png).
Runs under the look-lab venv (torch, VapourSynth with the AutoAdjust / AutoLevels plugins). The same settings the comparison
pages used: photo = the ai-photo-enhancer's Auto Enhance; autoadjust = auto_gain + auto_balance; autolevels = levels + gamma
(midpoint 0.5); normalize = per-channel stretch."""
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def photo(img):
    sys.path.insert(0, os.path.join(HERE, "..", "youtube"))
    import grade_worker as gw
    torch, agent, editor = gw.load_model()
    rgb = np.ascontiguousarray(img[..., ::-1]).astype(np.float32) / 255.0
    params = agent.auto_enhance(rgb)
    pt = torch.tensor([v / 100.0 for v in params]).unsqueeze(0)
    out = editor(torch.from_numpy(rgb).float().unsqueeze(0), pt).squeeze(0).numpy()
    return np.ascontiguousarray((np.clip(out, 0, 1) * 255.0).round().astype(np.uint8)[..., ::-1])


def _vs(img, fn):
    """One BGR still through a VapourSynth filter chain (fn(core, clip) -> clip) in 8-bit 4:2:0."""
    import vapoursynth as vs
    core = vs.core
    h, w = img.shape[:2]
    if w % 2 or h % 2:
        raise SystemExit("autotool: the still must have even width and height")
    yuv = cv2.cvtColor(img, cv2.COLOR_BGR2YUV_I420).reshape(-1)
    base = core.std.BlankClip(width=w, height=h, format=vs.YUV420P8, length=1)

    def fill(n, f):
        o = f.copy()
        ofs = 0
        for p in range(3):
            pw, ph = (w, h) if p == 0 else (w // 2, h // 2)
            np.asarray(o[p])[:] = yuv[ofs:ofs + pw * ph].reshape(ph, pw)
            ofs += pw * ph
        return o
    clip = fn(core, core.std.ModifyFrame(base, base, fill))
    fr = clip.get_frame(0)
    planes = [np.asarray(fr[p]) for p in range(3)]
    flat = np.concatenate([p.reshape(-1) for p in planes])
    return cv2.cvtColor(flat.reshape(h * 3 // 2, w), cv2.COLOR_YUV2BGR_I420)


def _vs_clip(frames, idx, fn):
    """Several BGR frames (n, h, w, 3) as one clip through fn(core, clip); the result on frame idx (4:2:0 8-bit, like the render)."""
    import vapoursynth as vs
    core = vs.core
    n, h, w = frames.shape[:3]
    if w % 2 or h % 2:
        raise SystemExit("autotool: the frames must have even width and height")
    yuv = [cv2.cvtColor(np.ascontiguousarray(f), cv2.COLOR_BGR2YUV_I420).reshape(-1) for f in frames]
    base = core.std.BlankClip(width=w, height=h, format=vs.YUV420P8, length=n)

    def fill(k, f):
        o = f.copy()
        ofs = 0
        for p in range(3):
            pw, ph = (w, h) if p == 0 else (w // 2, h // 2)
            np.asarray(o[p])[:] = yuv[k][ofs:ofs + pw * ph].reshape(ph, pw)
            ofs += pw * ph
        return o
    clip = fn(core, core.std.ModifyFrame(base, base, lambda n, f: fill(n, f)))
    fr = clip.get_frame(idx)
    flat = np.concatenate([np.asarray(fr[p]).reshape(-1) for p in range(3)])
    return cv2.cvtColor(flat.reshape(h * 3 // 2, w), cv2.COLOR_YUV2BGR_I420)


def _tool(name):
    def run(img, speed=None, params=None):
        import autoparams
        return _vs(img, lambda core, c: autoparams.apply(core, c, name, params, speed))
    return run


autoadjust, autolevels = _tool("autoadjust"), _tool("autolevels")


def normalize(img):
    out = img.astype(np.float32)
    for c in range(3):
        lo, hi = np.percentile(out[..., c], (0.5, 99.5))
        out[..., c] = (out[..., c] - lo) * 255.0 / max(hi - lo, 1.0)
    return np.clip(out, 0, 255).round().astype(np.uint8)


TOOLS = {"photo": photo, "autoadjust": autoadjust, "autolevels": autolevels, "normalize": normalize}


def main(argv):
    speed, params, index = None, None, None
    for flag in ("--speed", "--params", "--index"):
        if flag in argv:
            i = argv.index(flag)
            val = argv[i + 1] if i + 1 < len(argv) else None
            argv = argv[:i] + argv[i + 2:]
            if flag == "--speed":
                speed = val
            elif flag == "--index":
                index = int(val)
            else:
                import json
                params = json.loads(val)
    sys.path.insert(0, HERE)
    import autoparams
    if len(argv) != 3 or argv[0] not in TOOLS or (speed is not None and speed not in autoparams.SPEEDS):
        raise SystemExit("usage: autotool.py <%s> in.png out.png [--speed slow|medium|fast] [--params json]" % "|".join(TOOLS))
    if index is not None:                                 # frames.npy: the real frames around the moment; the result on frame `index`
        import autoparams as ap2
        frames = np.load(argv[1])
        kept = ap2.clean(argv[0], params)
        cv2.imwrite(argv[2], _vs_clip(frames, index, lambda core, c: ap2.apply(core, c, argv[0], kept, speed)))
        return
    img = cv2.imread(argv[1])
    if img is None:
        raise SystemExit("autotool: cannot read %s" % argv[1])
    if argv[0] in autoparams.SCHEMA:
        out = TOOLS[argv[0]](img, speed, autoparams.clean(argv[0], params))
    else:
        out = TOOLS[argv[0]](img)
    cv2.imwrite(argv[2], out)


if __name__ == "__main__":
    main(sys.argv[1:])
