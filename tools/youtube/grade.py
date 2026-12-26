"""Picture grade with the ai-photo-enhancer model (zakaria-narjis: Lightroom-style slider values predicted by a
network trained on pro retouches, "Auto Enhance", the phone-gallery kind of auto adjust). Ed picked it by eye from a
side-by-side test of 10+ tools (Dec 18 2026: AutoAdjust first, then "that time ape looked best" once the gentler
AutoAdjust variants were on the page); the old signalstats look (look.py) "made it worse".

The recording's picture area (inside the black bars) is graded window by window: a Zoom two-up (two 16:9
windows side by side) is split in two so each person's exposure and white balance is fixed on its own. The
result is a graded copy of the whole recording on the same timeline (bars, audio untouched), so word times,
cuts and the preview all stay valid; the plan reads it instead of the recording (plan.build: ed["graded"]).
Each window gets ONE fixed setting for the whole recording: the model reads ~12 frames spread over the recording,
the median of its slider values is applied to those frames, and the before/after pairs are baked into a 33-point
3D LUT (.cube) per window; one ffmpeg pass then applies the LUTs (lut3d) to the windows, so there is no flicker
and it is fast. grade_worker.py does that with the look-lab venv (torch is not in the job runner's Python).
This module is the pure part: window layout, the worker's command line and the ffmpeg graph.
"""
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # tools/, when run from grade_worker.py
import editorconf  # noqa: E402

GRADE_PY = os.environ.get("JOB_GRADE_PY") or editorconf.TOOLS_CONFIG + "/tools/look-lab/venv/bin/python"
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "grade_worker.py")
TWO_UP = (3.2, 3.9)     # box width/height of two 16:9 windows side by side (32:9 = 3.56)
OUT_NAME = "graded.mp4"


def parse_box(box):
    """"W:H:X:Y" -> (w, h, x, y) ints."""
    w, h, x, y = (int(v) for v in box.split(":"))
    return w, h, x, y


def windows(box, mode=None):
    """[(w, h, x, y)] windows inside a picture box "W:H:X:Y" (x is relative to the box). A box about as wide as
    two 16:9 pictures is split in two, even coordinates (4:2:0 chroma); anything else is one window. mode 1 (Ed's
    Color Lab "1 video") makes the whole box one window."""
    w, h, _, _ = parse_box(box)
    if mode != 1 and h > 0 and TWO_UP[0] <= w / h <= TWO_UP[1]:
        half = (w // 2) // 2 * 2
        return [(half, h, 0, 0), (w - half, h, half, 0)]
    return [(w, h, 0, 0)]


def evenize(box):
    """Box with even width/height/offsets (yuv420p needs them)."""
    w, h, x, y = parse_box(box)
    return "%d:%d:%d:%d" % (w // 2 * 2, h // 2 * 2, x // 2 * 2, y // 2 * 2)


def worker_argv(src, out, box, fps, frames, py=None, look=None):
    """Host command that grades container file src into container file out. box "W:H:X:Y" is the picture area.
    look: host path of the project's look.json (Ed's Color Lab look); without it the worker grades with the photo enhancer."""
    argv = [py or GRADE_PY, WORKER, "--src", src, "--out", out, "--box", evenize(box), "--fps", "%g" % fps,
            "--frames", str(int(frames))]
    return argv + ["--look", look] if look else argv


def graded_path(projdir_container):
    return projdir_container.rstrip("/") + "/" + OUT_NAME


def lut_graph(box, cubes, fps, mode=None, follow=None, detail=None):
    """filter_complex for ffmpeg: the recording [0:v] at fps, each window of box "W:H:X:Y" through its LUT file
    (cubes: container paths, one per grade.windows(box) window), laid back over the untouched frame -> [v].
    follow {window index: input number}: that window is taken from another input (the tool's own clip of that window,
    made by grade_worker, same size and fps) instead of being cut from the recording; its cube is applied on top."""
    follow = follow or {}
    detail = detail or {}                # {window index: ffmpeg unsharp text}: sharpness / definition, applied after the look
    bw, bh, bx, by = parse_box(box)
    wins = windows(box, mode)
    n = len(wins)
    cut = [i for i in range(n) if i not in follow]            # windows cut from the recording
    parts = ["[0:v]fps=%g,split=%d%s" % (fps, len(cut) + 1, "".join("[s%d]" % i for i in range(len(cut) + 1)))]
    post = lambda i: (",format=yuv444p," + detail[i]) if detail.get(i) else ""
    cur = "s0"
    for i, ((w, h, x, y), cube) in enumerate(zip(wins, cubes)):
        if i in follow:
            parts.append("[%d:v]lut3d=file=%s:interp=trilinear%s[w%d]" % (follow[i], cube, post(i), i))
        else:
            parts.append("[s%d]crop=%d:%d:%d:%d,lut3d=file=%s:interp=trilinear%s[w%d]" % (cut.index(i) + 1, w, h, bx + x, by + y, cube, post(i), i))
        last = i == n - 1
        parts.append("[%s][w%d]overlay=%d:%d%s" % (cur, i, bx + x, by + y, ",format=yuv420p[v]" if last else "[o%d]" % i))
        cur = "o%d" % i
    return ";".join(parts)
