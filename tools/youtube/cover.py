"""The video's cover image: one picture inside the mp4 as cover art, never shown while the video plays, plus the same picture as
"<video> - cover.jpg" beside it. Tested by Ed on YouTube 2026-12-27: it takes the embedded picture as the thumbnail. (CapCut
shows its cover as the first 3 frames instead; tried, and dropped: the flash at the start is visible.)
edit.json "cover": {"file": "/videos/..."} (his own picture) or {"t": recording seconds} (a frame), or no key.
Pure helpers only: the page, ytcli, the plan and the renderer share them."""
import math
import os

LONG = 1280                     # YouTube's own thumbnail size: 1280x720 (or 720x1280 for a tall video)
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


def picture_args(src, w, h, jpg, matrix=None):
    """src: ffmpeg input arguments (ending in -i FILE). The whole picture is kept; another shape gets black bars.
    matrix: how a video frame's colours are stored (a jpg is always bt601)."""
    W, H = size(w, h)
    m = ':in_color_matrix=%s:out_color_matrix=bt601:out_range=full' % matrix if matrix else ''
    return (['ffmpeg', '-v', 'error', '-y'] + src
            + ['-map', '0:v:0', '-frames:v', '1', '-vf',
               'scale=%d:%d:force_original_aspect_ratio=decrease:force_divisible_by=2%s,pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black,'
               'setsar=1,format=yuvj420p' % (W, H, m, W, H), '-c:v', 'mjpeg', '-q:v', '2', '-f', 'image2', '-update', '1', jpg])


def mux_args(video, jpg, out):
    """The finished video, streams copied untouched, with the picture attached as cover art."""
    return ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', video, '-i', jpg, '-map', '0:v:0', '-map', '0:a:0', '-map', '1:v:0',
            '-c', 'copy', '-disposition:v:0', 'default', '-disposition:v:1', 'attached_pic', '-movflags', '+faststart', out]
