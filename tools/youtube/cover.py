"""The video's cover image (Ed: like CapCut). CapCut's own export (looked at 2026-12-27) shows the cover as the first 3 frames
(0.12 s) of the video and nothing else, so that is what a file picker, gallery or upload page shows; ours does the same, and also
carries it as cover art in the mp4 and as "<video> - cover.jpg" beside it (YouTube takes a thumbnail as its own file).
edit.json "cover": {"file": "/videos/..."} (his own picture) or {"t": recording seconds} (a frame), or no key.
Pure helpers only: the page, ytcli, the plan and the renderer share them."""
import math
import os

LONG = 1280                     # YouTube's own thumbnail size: 1280x720 (or 720x1280 for a tall video)
LEAD = 0.12                     # seconds the cover is shown at the start
SUFFIX = ' - cover.jpg'


def value(v, dur, file_check):
    """A cover as stored: {"file": ...} through file_check(path) -> container path, {"t": 0..dur}, or None (no cover)."""
    if v is None:
        return None
    if not isinstance(v, dict) or len(v) != 1 or not set(v) <= {'file', 't'}:
        raise ValueError('a cover image is one picture file or one time in the video')
    if 'file' in v:
        if not isinstance(v['file'], str) or not v['file'].strip():
            raise ValueError('pick a picture first')
        return {'file': file_check(v['file'])}
    t = v['t']
    if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t) or not 0 <= t <= dur:
        raise ValueError('the cover image time must be within the video')
    return {'t': round(float(t), 3)}


def put(ed, v):
    """Store a checked cover (None removes it) -> the old one or None."""
    prev = ed.get('cover')
    if v is None:
        ed.pop('cover', None)
    else:
        ed['cover'] = v
    return prev if isinstance(prev, dict) else None


def size(w, h):
    k = LONG / float(max(w, h))
    return max(2, int(round(w * k / 2)) * 2), max(2, int(round(h * k / 2)) * 2)


def beside(out):
    """The jpg's name for a rendered mp4."""
    return os.path.splitext(out)[0] + SUFFIX


def lead_frames(fps):
    """How many frames the cover is shown at the very start: 0.12 s, at least 3 (what CapCut writes)."""
    return max(3, int(round(LEAD * fps)))


def full_args(src, w, h, png, matrix=None):
    """The cover at the video's own size, as an rgb png. src: ffmpeg input arguments (ending in -i FILE). The whole picture is
    kept; another shape (or a see-through part) gets black. matrix: how a video frame's colours are stored."""
    m = ':in_color_matrix=%s' % matrix if matrix else ''
    return (['ffmpeg', '-v', 'error', '-y'] + src
            + ['-filter_complex', 'color=black:s=%dx%d,format=rgb24[b];[0:v:0]setpts=PTS-STARTPTS,scale=%d:%d:force_original_aspect_ratio=decrease%s,format=rgba[p];'
               '[b][p]overlay=(W-w)/2:(H-h)/2:format=rgb,format=rgb24[o]' % (w, h, w, h, m), '-map', '[o]', '-frames:v', '1',
               '-f', 'image2', '-update', '1', png])


def jpg_args(png, w, h, jpg):
    W, H = size(w, h)
    return ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', png, '-vf',
            'scale=%d:%d:out_color_matrix=bt601:out_range=full,setsar=1,format=yuvj420p' % (W, H),
            '-frames:v', '1', '-c:v', 'mjpeg', '-q:v', '2', '-f', 'image2', '-update', '1', jpg]


def lead_args(video, png, n, enc, matrix, full, out):
    """The cover as n frames of video, laid over the finished video's own first frames so its colour tags and rate are the same."""
    return (['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', video, '-loop', '1', '-i', png, '-filter_complex',
             '[0:v:0]trim=end_frame=%d[v];[1:v]scale=out_color_matrix=%s:out_range=%s,format=yuv420p[c];[v][c]overlay=shortest=1:format=yuv420[o]'
             % (n, matrix, 'full' if full else 'tv'), '-map', '[o]', '-frames:v', str(n), '-an'] + enc + [out])


def join_args(listing, video, jpg, out):
    """cover frames + the finished video (picture copied untouched), the finished sound (already starts later), the cover art."""
    return ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'concat', '-safe', '0', '-i', listing, '-i', video, '-i', jpg,
            '-map', '0:v:0', '-map', '1:a:0', '-map', '2:v:0', '-c', 'copy', '-disposition:v:0', 'default',
            '-disposition:v:1', 'attached_pic', '-movflags', '+faststart', out]
