"""Green screen: the key colour measured from the frame border, and the key filter.

Tuned defaults copied from cockpit/fx.py green_stage: chromakey=<hex>:0.15:0.10,despill=type=<green|blue>:
mix=0.60:expand=0.1,format=yuva420p; type is blue when the key colour is bluer than green. The key comes
BEFORE despill (cockpit had despill first): despill moves the screen colour off the key colour, so chromakey
then matched nothing and the screen stayed opaque (container smoke); despill after the key keeps the alpha.
The colour is not picked by hand: FRAMES small frames spread over the recording (with the look applied, as the renderer keys after the look) are read as rgb24. Only saturated
screen pixels of the border count: green or blue at least KEY_MIN and KEY_LEAD above both other channels
(dark corners, walls, skin and clothes never do). The median is taken over the larger family (green or
blue). Under MIN_SHARE of the border qualifying: no screen found, the standard green is used and the
job gets the NO_SCREEN Needs line.
"""
import subprocess

DEFAULT_KEY = '0x00b140'      # chroma green; used when nothing could be measured
DARK = '0x202020'             # background when none was picked or the file is gone
SIM, BLEND, SPILL = 0.15, 0.10, 0.60
SAMPLE_W, SAMPLE_H = 64, 36
BAND = 0.1                    # border band: this share of the width/height on each side
KEY_MIN, KEY_LEAD = 60, 40    # a screen pixel: dominant g or b >= KEY_MIN and >= KEY_LEAD above r and the other
MIN_SHARE = 0.2               # of the border pixels must be screen pixels, else no screen found
NO_SCREEN = 'Green screen: no green/blue screen found at the frame edge — used standard green'
FRAMES = 5
IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.webp', '.bmp', '.tif', '.tiff')


def border_pixels(frame, w=SAMPLE_W, h=SAMPLE_H, band=BAND):
    """[(r, g, b)] of the outer band of one rgb24 frame; [] if the bytes are not a whole frame."""
    if not isinstance(frame, (bytes, bytearray)) or len(frame) < w * h * 3:
        return []
    bx, by = max(1, int(round(w * band))), max(1, int(round(h * band)))
    out = []
    for y in range(h):
        for x in range(w):
            if x < bx or x >= w - bx or y < by or y >= h - by:
                i = (y * w + x) * 3
                out.append((frame[i], frame[i + 1], frame[i + 2]))
    return out


def _median(xs):
    xs = sorted(xs)
    return xs[len(xs) // 2]


def _family(p):
    """'g' or 'b' for a saturated screen pixel, else None."""
    r, g, b = p
    if g >= KEY_MIN and g - r >= KEY_LEAD and g - b >= KEY_LEAD:
        return 'g'
    if b >= KEY_MIN and b - r >= KEY_LEAD and b - g >= KEY_LEAD:
        return 'b'
    return None


def key_colour(frames, w=SAMPLE_W, h=SAMPLE_H):
    """'0xrrggbb': per-channel median of the border's screen pixels (larger family); None when there are no
    frames or under MIN_SHARE of the border is screen."""
    px = [p for f in frames for p in border_pixels(f, w, h)]
    fam = {'g': [], 'b': []}
    for p in px:
        k = _family(p)
        if k:
            fam[k].append(p)
    use = max(fam['g'], fam['b'], key=len)
    if not px or len(fam['g']) + len(fam['b']) < MIN_SHARE * len(px):
        return None
    return '0x%02x%02x%02x' % tuple(_median(p[c] for p in use) for c in range(3))


def key_type(hexcol):
    c = hexcol[2:]
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    return 'blue' if b > g and b > r else 'green'


def key_filter(sample):
    """The key chain for Ed's picture. sample: a measured '0xrrggbb', one rgb24 frame, or a list of frames."""
    if isinstance(sample, str):
        hexcol = sample
    else:
        hexcol = key_colour([sample] if isinstance(sample, (bytes, bytearray)) else list(sample)) or DEFAULT_KEY
    return ('chromakey=%s:%.2f:%.2f,despill=type=%s:mix=%.2f:expand=0.1,format=yuva420p'
            % (hexcol, SIM, BLEND, key_type(hexcol), SPILL))


def sample_times(dur, n=FRAMES):
    return [round(dur * (i + 0.5) / n, 3) for i in range(n)]


def sample_cmd(path, t, look=''):
    vf = ','.join(x for x in (look, 'scale=%d:%d' % (SAMPLE_W, SAMPLE_H)) if x)
    return ['nice', '-n', '19', 'ffmpeg', '-v', 'error', '-nostdin', '-ss', '%.3f' % t, '-i', path, '-frames:v', '1',
            '-vf', vf, '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-']


def measure(path, dur, look='', run=subprocess.run):
    """Key colour of the recording (container ffmpeg, nice 19); None when no frame could be read or no
    screen was found at the frame edge."""
    frames = []
    for t in sample_times(dur):
        r = run(sample_cmd(path, t, look), capture_output=True)
        if r.returncode == 0 and r.stdout and len(r.stdout) >= SAMPLE_W * SAMPLE_H * 3:
            frames.append(r.stdout[:SAMPLE_W * SAMPLE_H * 3])
    return key_colour(frames)


def is_picture(path):
    return str(path).lower().endswith(IMAGE_EXT)
