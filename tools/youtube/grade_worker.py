"""Grade the picture area of a recording with the ai-photo-enhancer model (see grade.py). Runs under the look-lab
venv (torch, numpy, scipy):
  1. ~12 frames spread over the recording are read per window (container ffmpeg, raw rgb);
  2. the model's Auto Enhance gives slider values per frame; the median is the window's one setting; its own
     PhotoEditor applies them to the frames;
  3. the before/after pairs are baked into a 33-point 3D LUT per window (.cube);
  4. one container ffmpeg pass applies the LUTs to the windows over the untouched recording (bars, audio):
     graded.mp4, x264 crf 17.
Model code follows the repo's demo (src/sac, src/envs/new_edit_photo.py); its pretrained weights, unchanged.
Progress lines go to stderr."""
import argparse
import importlib.util
import json
import os
import pickle
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grade   # noqa: E402
import editorconf   # noqa: E402  (grade puts tools/ on the path)

CONTAINER = "video-editor"
REPO = os.environ.get("JOB_APE_REPO") or editorconf.TOOLS_CONFIG + "/tools/look-lab/src/ai-photo-enhancer/"
RUN = REPO + "experiments/runs/ResNet_10_sliders__224_128_aug__2024-07-23_21-23-35/models/"
SLIDERS = ["temp", "tint", "exposure", "contrast", "highlights", "shadows", "whites", "blacks", "vibrance", "saturation"]
SAMPLES = 12
LUT_N = 33


def dx(args, **kw):
    return subprocess.Popen(["docker", "exec"] + (["-i"] if kw.get("stdin") else []) + [CONTAINER, "nice", "-n", "19"]
                            + args, **kw)


# ---- old-format (pre-1.6) weight files: plain tensors only, everything else refused ----
_OK = {("collections", "OrderedDict"), ("torch._utils", "_rebuild_tensor_v2"), ("torch._utils", "_rebuild_tensor"),
       ("torch", "FloatStorage"), ("torch", "HalfStorage"), ("torch", "LongStorage"), ("torch", "DoubleStorage"),
       ("torch", "IntStorage"), ("torch", "BoolStorage"), ("torch", "Size")}


class _Unpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in _OK:
            return super().find_class(module, name)
        raise pickle.UnpicklingError("blocked: %s.%s" % (module, name))


class _Safe:
    Unpickler = _Unpickler
    Pickler = pickle.Pickler
    load = staticmethod(lambda f, **kw: _Unpickler(f, **kw).load())
    HIGHEST_PROTOCOL = pickle.HIGHEST_PROTOCOL
    DEFAULT_PROTOCOL = pickle.DEFAULT_PROTOCOL


def safeload(torch, path):
    try:
        return torch.load(path, map_location="cpu", weights_only=True)
    except pickle.UnpicklingError:
        return torch.load(path, map_location="cpu", weights_only=False, pickle_module=_Safe)


def load_model():
    import torch
    import torch.nn.functional as F
    from torch import nn
    from torchvision import models, transforms
    import torchvision.transforms.v2.functional as TF

    class Agent(nn.Module):
        def __init__(self):
            super().__init__()
            self.backbone = nn.Sequential(*list(models.resnet18(weights=None).children())[:-1])
            self.backbone.load_state_dict({k[len("model."):]: v for k, v in safeload(torch, RUN + "backbone.pth").items()})
            self.norm = transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
            self.fc1, self.fc2, self.fc_mean = nn.Linear(512, 256), nn.Linear(256, 256), nn.Linear(256, 10)
            h = safeload(torch, RUN + "actor_head.pth")
            self.fc1.load_state_dict(h["fc1"])
            self.fc2.load_state_dict(h["fc2"])
            self.fc_mean.load_state_dict(h["fc_mean"])
            self.eval()

        @torch.no_grad()
        def auto_enhance(self, img):          # HxWx3 float 0..1 -> slider units (the action vector's own order)
            x = torch.from_numpy(img).permute(2, 0, 1).unsqueeze(0)
            x = TF.resize(x, (224, 224), interpolation=TF.InterpolationMode.BICUBIC)
            f = torch.flatten(self.backbone(self.norm(x)), 1)
            a = torch.tanh(self.fc_mean(F.relu(self.fc2(F.relu(self.fc1(f)))))).squeeze(0)
            a = torch.round((a + 1) / 0.01) * 0.01 - 1
            return torch.round(a * 100.0).tolist()

    spec = importlib.util.spec_from_file_location("new_edit_photo", REPO + "src/envs/new_edit_photo.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return torch, Agent(), m.PhotoEditor(SLIDERS)


FOLLOW_CHUNK, FOLLOW_OVERLAP = 900, 60     # frames per piece; extra frames either side so a piece's edges match its neighbours


def follow_clip(np, src, out, win, fps, frames, tool, speed, params=None):
    """Run VapourSynth AutoAdjust / AutoLevels through one window of the recording (win = (w, h, x, y) in recording coordinates)
    and write the result as a clip (container file out, same size and fps, near-lossless) that the final pass lays over the
    recording. Pieces of FOLLOW_CHUNK frames are processed with FOLLOW_OVERLAP frames of context, then joined, so the hour never
    sits in memory at once."""
    import vapoursynth as vs
    w, h, x, y = win
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ytapp"))
    import autoparams
    params = autoparams.clean(tool, params)
    fsz = w * h * 3 // 2
    enc = dx(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", "%dx%d" % (w, h), "-r", "%g" % fps,
              "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "8", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    core = vs.core
    done = 0
    while done < frames:
        c1 = min(frames, done + FOLLOW_CHUNK)
        s0, s1 = max(0, done - FOLLOW_OVERLAP), min(frames, c1 + FOLLOW_OVERLAP)
        p = dx(["ffmpeg", "-v", "error", "-nostdin", "-ss", "%.5f" % (s0 / fps), "-i", src, "-an", "-vf",
                "crop=%d:%d:%d:%d,fps=%g" % (w, h, x, y, fps), "-frames:v", str(s1 - s0), "-f", "rawvideo", "-pix_fmt", "yuv420p", "-"],
               stdout=subprocess.PIPE)
        raw = p.stdout.read()
        p.wait()
        n = len(raw) // fsz
        c1 = min(c1, s0 + n)
        if c1 <= done:
            break
        buf = np.frombuffer(raw, np.uint8)
        base = core.std.BlankClip(width=w, height=h, format=vs.YUV420P8, length=n)

        def fill(n, f, buf=buf):                 # VapourSynth calls ModifyFrame's function with n= and f= by name
            o = f.copy()
            ofs = n * fsz
            for pl in range(3):
                pw, ph = (w, h) if pl == 0 else (w // 2, h // 2)
                np.asarray(o[pl])[:] = buf[ofs:ofs + pw * ph].reshape(ph, pw)
                ofs += pw * ph
            return o
        clip = core.std.ModifyFrame(base, base, fill)
        if tool not in ("autoadjust", "autolevels"):
            raise SystemExit("grade: %s cannot follow the video" % tool)
        clip = autoparams.apply(core, clip, tool, params, speed)
        for k in range(done - s0, c1 - s0):
            fr = clip.get_frame(k)
            for pl in range(3):
                enc.stdin.write(np.asarray(fr[pl]).tobytes())
        print("grade: %s followed %d / %d frames" % (tool, c1, frames), file=sys.stderr, flush=True)
        done = c1
    enc.stdin.close()
    if enc.wait() != 0 or done < frames - 2:
        raise SystemExit("grade: the %s clip came out short (%d of %d frames)" % (tool, done, frames))


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def fit_lut(np, before, after, n=LUT_N, prior=0.02, sigma=1.0):
    """3D LUT lut[b, g, r, c] from pixel pairs: per-bin mean of the output, gaussian-smoothed with the counts so empty
    bins follow their neighbours, plus a tiny identity prior."""
    from scipy.ndimage import gaussian_filter
    ax = np.linspace(0, 1, n)
    b_, g_, r_ = np.meshgrid(ax, ax, ax, indexing="ij")
    idn = np.stack([r_, g_, b_], -1)
    num, cnt = np.zeros((n, n, n, 3)), np.zeros((n, n, n))
    for b, a in zip(before, after):
        px = (np.clip(b.reshape(-1, 3), 0, 1) * (n - 1)).round().astype(int)
        out = a.reshape(-1, 3).astype(np.float64)
        flat = px[:, 2] * n * n + px[:, 1] * n + px[:, 0]
        cnt += np.bincount(flat, minlength=n ** 3).reshape(n, n, n)
        for c in range(3):
            num[..., c] += np.bincount(flat, weights=out[:, c], minlength=n ** 3).reshape(n, n, n)
    cs = gaussian_filter(cnt, sigma)
    lut = np.stack([(gaussian_filter(num[..., c], sigma) + prior * idn[..., c]) / (cs + prior) for c in range(3)], -1)
    return np.clip(lut, 0, 1)


def write_cube(np, path, lut):
    with open(path, "w") as f:
        f.write('TITLE "yt grade"\nLUT_3D_SIZE %d\n' % lut.shape[0])
        for row in lut.reshape(-1, 3):
            f.write("%.6f %.6f %.6f\n" % tuple(row))


def curve_lut(np, curves, n=LUT_N):
    """3D LUT lut[b, g, r, c] (c = r, g, b) from per-channel 1D curves [[B x256], [G x256], [R x256]] (0..255 out per 0..255 in):
    Ed's own edit of a still, fitted (keep/look-curves)."""
    ax = np.linspace(0, 1, n)
    out = [np.interp(ax * 255.0, np.arange(256), np.asarray(curves[2 - c], float)) / 255.0 for c in range(3)]   # r, g, b
    b_, g_, r_ = np.meshgrid(ax, ax, ax, indexing="ij")
    lut = np.stack([np.interp(r_ * 255.0, ax * 255.0, out[0]), np.interp(g_ * 255.0, ax * 255.0, out[1]),
                    np.interp(b_ * 255.0, ax * 255.0, out[2])], -1)
    return np.clip(lut, 0, 1)


def sample_boxes(np, src, box, dur):
    """SAMPLES frames of the picture box (rgb float 0..1, HxWx3), evenly over the recording."""
    bw, bh, _, _ = grade.parse_box(box)
    out = []
    for k in range(SAMPLES):
        t = dur * (k + 0.5) / SAMPLES
        p = dx(["ffmpeg", "-v", "error", "-nostdin", "-ss", "%.3f" % t, "-i", src, "-frames:v", "1", "-vf", "crop=%s" % box,
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
        raw = p.stdout.read()
        p.wait()
        if len(raw) == bw * bh * 3:
            out.append(np.frombuffer(raw, np.uint8).reshape(bh, bw, 3).astype(np.float32) / 255.0)
    if not out:
        raise SystemExit("grade: could not read any sample frame")
    return out


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--box", required=True)
    ap.add_argument("--fps", type=float, required=True)
    ap.add_argument("--frames", type=int, required=True)
    ap.add_argument("--look", help="the project's look.json (Ed's Color Lab look): per-window bars, no model")
    ap.add_argument("--curves", help="left.json,right.json: fixed per-window curves (Ed's edit); no model, no samples")
    a = ap.parse_args(argv)
    import numpy as np
    dur = a.frames / a.fps
    look = json.load(open(a.look)) if a.look else None
    wins = grade.windows(a.box, look["mode"] if look else None)
    if look is not None and len(look["sides"]) != len(wins):
        raise SystemExit("grade: look.json has %d sides, the picture has %d windows" % (len(look["sides"]), len(wins)))
    fixed = [json.load(open(f)) for f in a.curves.split(",")] if a.curves else None
    if fixed is not None and len(fixed) != len(wins):
        raise SystemExit("grade: %d curve files for %d windows" % (len(fixed), len(wins)))
    if fixed is None and look is None:
        boxes = sample_boxes(np, a.src, a.box, dur)
        torch, agent, editor = load_model()
    tmp = tempfile.mkdtemp(prefix="yt_grade_")
    cname = "/tmp/yt_grade_%d" % os.getpid()
    cubes, follow_paths = [], []
    try:
        for i, (w, h, x, _) in enumerate(wins):
            if look is not None:
                sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "ytapp"))
                import lookmodel
                write_cube(np, "%s/w%d.cube" % (tmp, i), lookmodel.cube([look["sides"][i]["autobars"], look["sides"][i]["bars"]] if look["sides"][i].get("autobars") else look["sides"][i]["bars"]))
                cubes.append("%s/w%d.cube" % (cname, i))
                continue
            if fixed is not None:
                write_cube(np, "%s/w%d.cube" % (tmp, i), curve_lut(np, fixed[i]))
                cubes.append("%s/w%d.cube" % (cname, i))
                continue
            before = [np.ascontiguousarray(b[:, x:x + w]) for b in boxes]
            per = [agent.auto_enhance(im) for im in before]
            params = [median([p[j] for p in per]) for j in range(10)]
            print("grade: window %d sliders %s" % (i, dict(zip(["contrast", "exposure", "temp", "tint", "whites", "blacks",
                                                                "highlights", "shadows", "vibrance", "saturation"], params))),
                  file=sys.stderr, flush=True)
            pt = torch.tensor([v / 100.0 for v in params]).unsqueeze(0)
            after = [np.clip(editor(torch.from_numpy(im).float().unsqueeze(0), pt).squeeze(0).numpy(), 0, 1) for im in before]
            write_cube(np, "%s/w%d.cube" % (tmp, i), fit_lut(np, before, after))
            cubes.append("%s/w%d.cube" % (cname, i))
        subprocess.run(["docker", "exec", CONTAINER, "mkdir", "-p", cname], check=True)
        subprocess.run(["docker", "cp", tmp + "/.", "%s:%s" % (CONTAINER, cname)], check=True)
        follow, extra = {}, []
        if look is not None:
            bx, by = grade.parse_box(a.box)[2:]
            for i, side in enumerate(look["sides"]):
                if side.get("follow"):
                    path = os.path.dirname(a.out) + "/follow_w%d.mp4" % i
                    w, h, x, y = wins[i]
                    follow_clip(np, a.src, path, (w, h, bx + x, by + y), a.fps, a.frames, side["tool"], side.get("speed", "medium"), side.get("params"))
                    follow_paths.append(path)
                    follow[i] = 1 + len(extra) // 2
                    extra += ["-i", path]
        detail = {}
        if look is not None:
            import lookmodel
            detail = {i: lookmodel.unsharp_args(s.get("detail")) for i, s in enumerate(look["sides"])}
        graph = grade.lut_graph(a.box, cubes, a.fps, look["mode"] if look else None, follow, detail)
        enc = dx(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", a.src] + extra + ["-filter_complex", graph, "-map", "[v]",
                  "-map", "0:a:0?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "copy",
                  "-t", "%.3f" % dur, "-movflags", "+faststart", a.out])
        rc = enc.wait()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        subprocess.run(["docker", "exec", CONTAINER, "rm", "-rf", cname] + follow_paths, capture_output=True)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
