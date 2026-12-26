#!/usr/bin/env python3
"""scan2.py: second nudity detector (ViT NSFW classifier) over a whole film.
TIMES AND SCORES ONLY: no frames or images are written anywhere.

usage: python3 scan2.py <movie> <out.json> [fps=1] [thr=0.6] [ranges=a-b,c-d]
Runs inside the video-editor container (onnxruntime/numpy from /work/tools/pylibs).
ffmpeg decodes the film at <fps> frames/s, scaled to 384x384 RGB (bilinear),
straight into memory. Each frame: /255, (x-.5)/.5, CHW, softmax; the score is
class 1 (nsfw) of /models/nsfwcls/m.onnx, as cockpit/bench.py cls(path,384,1).
With ranges, only those spans (seconds) are read; scores keep film times and out.json
records "ranges".
Writes out.json atomically when the whole film is done:
  {"video", "fps", "thr", "model", "frames", "hits", "scores": [[t, score], ...], "done": true}
(thr is recorded and counted only; the job runner merges hits into ranges with
jobrun.steps_scene.vit_ranges). Progress goes to <out.json>.prog.
Exit 2 if ffmpeg fails or no frame was read (no out.json then); with ranges, no frame at
all is an empty result.
Env: SCAN2_MODEL (model path), SCAN2_THREADS (onnxruntime threads, default 4).
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, '/work/tools/pylibs')
import numpy as np  # noqa: E402
import onnxruntime as ort  # noqa: E402

MODEL = os.environ.get('SCAN2_MODEL', '/models/nsfwcls/m.onnx')
SIZE = 384
IDX = 1


def parse_ranges(text):
    """'a-b,c-d' -> [(a, b)] seconds, as nude_scan.py takes them."""
    out = []
    for part in text.split(','):
        a, b = part.split('-')
        out.append((float(a), float(b)))
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    movie, out = argv[0], argv[1]
    fps = float(argv[2]) if len(argv) > 2 else 1.0
    thr = float(argv[3]) if len(argv) > 3 else 0.6
    ranges = parse_ranges(argv[4]) if len(argv) > 4 and argv[4] else None
    so = ort.SessionOptions()
    so.intra_op_num_threads = int(os.environ.get('SCAN2_THREADS', '4'))
    so.inter_op_num_threads = 1
    sess = ort.InferenceSession(MODEL, so, providers=['CPUExecutionProvider'])
    name = sess.get_inputs()[0].name
    nbytes = SIZE * SIZE * 3
    scores, hits, t0 = [], 0, time.time()
    rc = 0
    for a, b in ranges or [(None, None)]:
        cmd = ['ffmpeg', '-v', 'error', '-nostdin']
        if a is not None:
            cmd += ['-ss', '%.3f' % a, '-t', '%.3f' % (b - a)]
        cmd += ['-i', movie, '-an', '-sn', '-dn',
                '-vf', 'fps=%g,scale=%d:%d:flags=bilinear' % (fps, SIZE, SIZE),
                '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
        k = 0
        try:
            while True:
                buf = proc.stdout.read(nbytes)
                if len(buf) < nbytes:
                    break
                x = np.frombuffer(buf, np.uint8).reshape(SIZE, SIZE, 3).astype(np.float32) / 255.
                x = ((x - .5) / .5).transpose(2, 0, 1)[None]
                o = sess.run(None, {name: x})[0][0].astype(np.float64)
                e = np.exp(o - o.max())
                s = float(e[IDX] / e.sum())
                scores.append([round((a or 0.0) + k / fps, 3), round(s, 4)])
                k += 1
                hits += s >= thr
                if len(scores) % 300 == 0:
                    with open(out + '.prog', 'w') as f:
                        f.write('t=%.0f frames=%d hits=%d el=%ds\n'
                                % (scores[-1][0], len(scores), hits, time.time() - t0))
        finally:
            proc.stdout.close()
        rc = proc.wait() or rc
    if rc != 0 or (not scores and not ranges):  # ranges that hold no frame: an empty result
        with open(out + '.prog', 'w') as f:
            f.write('FAILED ffmpeg exit %d frames=%d\n' % (rc, len(scores)))
        print('scan2: ffmpeg exit %d, %d frames' % (rc, len(scores)), file=sys.stderr)
        return 2
    tmp = out + '.tmp'
    with open(tmp, 'w') as f:
        json.dump({'video': movie, 'fps': fps, 'thr': thr, 'model': MODEL,
                   'frames': len(scores), 'hits': hits, 'scores': scores, 'done': True,
                   'ranges': [list(r) for r in ranges] if ranges else None}, f)
    os.chmod(tmp, 0o664)
    os.replace(tmp, out)
    with open(out + '.prog', 'w') as f:
        f.write('DONE frames=%d hits=%d el=%ds\n' % (len(scores), hits, time.time() - t0))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
