"""Put a cover image into a finished video and change nothing else (the connector's yt_embed_cover).

usage (in the video-editor container): python3 /work/tools/youtube/embed_cover.py <video> <picture> <out dir>
Every picture, sound and subtitle stream is copied as it is; only the cover art is new (an old one is replaced). Writes
"<name> - with cover.mp4" and "<name> - with cover.jpg" ("with cover 2" ... when taken: nothing is ever overwritten) and prints the
mp4's path last. The video given is only read. Exit 3 with one plain line on stderr when it cannot be done."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

if __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from youtube import cover, yt_render  # noqa: E402

VIDEO = ('h264', 'hevc', 'av1', 'vp9', 'mpeg4')         # what an mp4 holds as it is, and YouTube reads
AUDIO = ('aac', 'mp3', 'ac3', 'eac3', 'opus', 'alac', 'flac')


class Refused(Exception):
    pass


def layout(d):
    """ffprobe JSON -> (video, audio, subtitle) stream lists without cover art; Refused when an mp4 cannot hold them unchanged."""
    ss = [s for s in d.get('streams') or [] if not (s.get('disposition') or {}).get('attached_pic')]
    v, a = ([s for s in ss if s.get('codec_type') == k] for k in ('video', 'audio'))
    subs = [s for s in ss if s.get('codec_type') == 'subtitle' and s.get('codec_name') == 'mov_text']
    if not v:
        raise Refused('that file has no video')
    for s, ok, what in [(s, VIDEO, 'picture') for s in v] + [(s, AUDIO, 'sound') for s in a]:
        if s.get('codec_name') not in ok:
            raise Refused('its %s is %s, which cannot go into an mp4 without converting it' % (what, s.get('codec_name')))
    return v, a, subs


def mux_args(video, jpg, v, a, subs, out):
    args = ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', video, '-i', jpg]
    for s in v + a + subs:
        args += ['-map', '0:%d' % s['index']]
    args += ['-map', '1:v:0', '-map_metadata', '0', '-c', 'copy', '-disposition:v:%d' % len(v), 'attached_pic']
    if v[0].get('codec_name') == 'hevc':
        args += ['-tag:v:0', 'hvc1']                    # without it phones and Macs do not play it
    return args + ['-movflags', '+faststart', '-f', 'mp4', out]


def free_name(outdir, name, *exts):
    """outdir/name, or "name 2" ... : no file with one of these endings is there yet."""
    n = 1
    while True:
        p = os.path.join(outdir, '%s%s' % (name, '' if n == 1 else ' %d' % n))
        if not any(os.path.lexists(p + e) for e in exts):
            return p
        n += 1


def _probe(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', path], capture_output=True, text=True)
    if r.returncode != 0:
        raise Refused('that video cannot be read')
    return json.loads(r.stdout)


def _run(cmd, made, what, stdin=None):
    r = subprocess.run(['nice', '-n', '19'] + cmd, stdin=stdin or subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.isfile(made) or not os.path.getsize(made):
        raise Refused('%s: %s' % (what, ' '.join((r.stderr or 'nothing was written').split())[-300:]))


def embed(video, picture, outdir, name=None):
    d = _probe(video)
    v, a, subs = layout(d)
    i = yt_render.probe_info(d)
    base = free_name(outdir, name or os.path.splitext(os.path.basename(video))[0] + ' - with cover', '.mp4', '.jpg')
    part = os.path.join(outdir, '.%s.partial.mp4' % os.path.basename(base))
    work = tempfile.mkdtemp(prefix='embed_cover_')
    try:
        jpg = os.path.join(work, 'cover.jpg')
        with open(picture, 'rb') as f:                  # on stdin: the content decides, not the name
            _run(cover.picture_args(['-i', 'pipe:0'], i['w'], i['h'], jpg), jpg, 'that picture cannot be used', f)
        _run(mux_args(video, jpg, v, a, subs, part), part, 'the new file could not be written')
        now = _probe(part)
        v2, a2, _ = layout(now)
        same = lambda x, y: [(s['codec_name'], s.get('nb_frames') or None) for s in x] == [(s['codec_name'], s.get('nb_frames') or None) for s in y]
        frames = all(s.get('nb_frames') for s in v + a)       # an mp4 / mov counts its frames; others only by length
        if (frames and not (same(v, v2) and same(a, a2))) or len(v) != len(v2) or len(a) != len(a2) \
                or abs(float(now['format']['duration']) - float(d['format'].get('duration') or 0)) > 0.5 \
                or not any((s.get('disposition') or {}).get('attached_pic') for s in now['streams']):
            raise Refused('the copy did not match the original, so it was thrown away')
        yt_render.place(part, base + '.mp4')
        shutil.copyfile(jpg, base + '.jpg')
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if os.path.exists(part):
            os.unlink(part)
    return base + '.mp4'


if __name__ == '__main__':
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    try:
        print(embed(*sys.argv[1:]))
    except (Refused, OSError) as e:
        print(e, file=sys.stderr)
        sys.exit(3)
