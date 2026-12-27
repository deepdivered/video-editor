"""YouTube renderer: plan -> ffmpeg arguments (pure), plus the container CLI.

usage (in the video-editor container):
  python3 /work/tools/youtube/yt_render.py <plan.json|edit.json> <out.mp4|out dir> [--preview]
  python3 /work/tools/youtube/yt_render.py --check <plan.json> <out.mp4>     (prints Needs lines)
An edit.json is turned into a plan here (source probed). An out dir gets the next free name
("<title> - YT.mp4", "- YT 2.mp4"... / "<title> - YT preview N (low-res).mp4"); nothing is ever overwritten.
A full render is refused while any item is `ask`.
Green screen (plan['green']): background (cover fit; a clip loops, a picture is held; none = dark grey) ->
"behind" overlays -> Ed keyed (green.key_filter, colour measured here from the recording's border) ->
"front" overlays -> text, captions, preview labels.
Cover image (plan['cover'], full render only): the first frames of the mp4 (as CapCut does), cover art in it and
"<video> - cover.jpg" beside it (cover.py). A cover image that fails never costs the video: the plain video stays and --check says so.
"""
import glob, json, os, re, shutil, subprocess, sys, tempfile

if __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from youtube import cover as cover_mod  # noqa: E402
from youtube import green as green_mod  # noqa: E402
from youtube import mediarules  # noqa: E402
from youtube import plan as plan_mod  # noqa: E402

DUCK_DB = -14.0       # music under speech (plan['speech']: words, gaps <= 0.5 s merged)
DUCK_RAMP = 0.2       # seconds; the dip is complete when speech starts and lifts after it ends
AFMT = 'aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo'
ENC = {True: ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '32', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', '-b:a', '96k', '-ar', '48000', '-ac', '2'],
       False: ['-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p',
               '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2']}
SILENT_DB = -60.0
LENGTH_TOL = 0.5


# ---------- text (font + escaping as cockpit/fx.py: text goes in a textfile, expansion=none) ----------
def find_font():
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.isfile(p):
            return p
    g = glob.glob("/usr/share/fonts/**/*.ttf", recursive=True)
    return g[0] if g else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"   # the container's font


def esc(v):
    """A filter option value inside -filter_complex: escape ' : \\ for the option, then \\ ' [ ] , ; for the graph."""
    v = re.sub(r"([\\':])", r"\\\1", str(v))
    return re.sub(r"([\\'\[\],;])", r"\\\1", v)


def _n(x):
    s = ('%.3f' % float(x)).rstrip('0').rstrip('.')
    return '0' if s in ('', '-0') else s


def _texts(plan):
    """[(kind, entry)] in the order their textfiles are numbered."""
    return ([('text', t) for t in plan['texts']] + [('caption', c) for c in plan['captions']]
            + [('label', l) for l in plan['labels']])


def text_files(plan, workdir):
    """[(path, content)] the CLI writes before running ffmpeg."""
    return [('%s/t%d.txt' % (workdir, i), e['text']) for i, (_, e) in enumerate(_texts(plan), 1)]


def _drawtext(kind, e, path, W, H, font):
    if kind == 'text':
        b = e['box']
        bx, by, bw, bh = b['x'] * W, b['y'] * H, b['w'] * W, b['h'] * H
        rows = e['text'].split('\n')
        fs = int(min(bh / (len(rows) * 1.3), bw / (0.6 * max(len(r) for r in rows))))
        x, y, col = '%s+(%s-text_w)/2' % (_n(bx), _n(bw)), '%s+(%s-text_h)/2' % (_n(by), _n(bh)), 'white'
    elif kind == 'caption':
        fs = int(H * 0.045)
        x, y, col = '(w-text_w)/2', 'h-text_h-%s' % _n(H * 0.06), 'white'
    else:
        fs = int(H * 0.05)
        x, y, col = '10', _n(10 + e.get('row', 0) * fs * 1.7), 'yellow'
    fs = max(10, fs)
    return ("drawtext=fontfile=%s:textfile=%s:expansion=none:fontsize=%d:fontcolor=%s:line_spacing=%d"
            ":box=1:boxcolor=0x000000@0.55:boxborderw=%d:x=%s:y=%s:enable='between(t,%s,%s)'"
            % (esc(font), esc(path), fs, col, int(fs * 0.2), max(2, int(fs * 0.3)), x, y, _n(e['t0']), _n(e['t1'])))


# ---------- pictures and clips: fitted inside their box, aspect kept, centred ----------
def fit(bw, bh, cw, ch):
    s = min(bw / cw, bh / ch)
    return max(2, int(round(cw * s / 2)) * 2), max(2, int(round(ch * s / 2)) * 2)


def _place(ov, W, H):
    """(scale filter, overlay x, overlay y): fitted inside the box (no box = whole frame), centred, no bars."""
    b = ov.get('box') or {'x': 0.0, 'y': 0.0, 'w': 1.0, 'h': 1.0}
    bx, by = int(round(b['x'] * W)), int(round(b['y'] * H))
    bw, bh = max(2, int(round(b['w'] * W)) // 2 * 2), max(2, int(round(b['h'] * H)) // 2 * 2)
    if ov.get('w') and ov.get('h'):
        fw, fh = fit(bw, bh, ov['w'], ov['h'])
        return 'scale=%d:%d' % (fw, fh), str(bx + (bw - fw) // 2), str(by + (bh - fh) // 2)
    return ('scale=%d:%d:force_original_aspect_ratio=decrease:force_divisible_by=2' % (bw, bh),
            '%d+(%d-w)/2' % (bx, bw), '%d+(%d-h)/2' % (by, bh))


def total(plan):
    return plan['duration'] + sum(float((plan.get(k) or {}).get('dur') or 0) for k in ('intro', 'outro'))


CHUNK = 40   # ffmpeg's expression parser fails somewhere between 80 and 100 terms (as tools/render_final.py)
FAR = 1e9    # "until the end" for the tail cut


def _chunks(xs):
    return [xs[i:i + CHUNK] for i in range(0, len(xs), CHUNK)]


def cut_ranges(spans):
    """The removed [a, b) ranges between/around the kept spans (head gap, joins, tail to FAR)."""
    out, prev = [], 0.0
    for a, b in spans:
        if a > prev:
            out.append((prev, a))
        prev = b
    out.append((prev, FAR))
    return out


def keep_filters(name, cuts):
    """Chained select/aselect, one per <= CHUNK cuts: each keeps what is not in its cuts (AND by chaining)."""
    return ','.join("%s='not(%s)'" % (name, '+'.join('gte(t,%s)*lt(t,%s)' % (_n(a), _n(b)) for a, b in c))
                    for c in _chunks(cuts))


def shift_filters(name, cuts):
    """Chained setpts/asetpts mapping source time to output time (minus the cut time before it); latest
    chunk first so a later shift never moves an earlier threshold. Mapped, not counted: no drift."""
    cuts = [(a, b) for a, b in cuts if b < FAR]
    return ','.join("%s='PTS-(%s)/TB'" % (name, '+'.join('gte(T,%s)*%s' % (_n(b), _n(b - a)) for a, b in c))
                    for c in reversed(_chunks(cuts))) or '%s=PTS' % name


def window_filters(fmt, windows):
    """One filter per <= CHUNK windows; fmt gets the enable sum (between terms)."""
    return ','.join(fmt % '+'.join('between(t,%s,%s)' % (_n(a), _n(b)) for a, b in c) for c in _chunks(windows))


def duck_expr(speech, db=DUCK_DB, ramp=DUCK_RAMP):
    """volume expression in t for <= CHUNK speech stretches: 1 in gaps, 10^(db/20) during speech,
    linear ramps of `ramp` s just outside it."""
    if not speech:
        return '1'
    depth = 1 - 10 ** (db / 20.0)
    terms = '+'.join('clip((t-(%s))/%s,0,1)*clip((%s-t)/%s,0,1)' % (_n(a - ramp), _n(ramp), _n(b + ramp), _n(ramp))
                     for a, b in speech)
    return '1-%.5f*min(1,%s)' % (depth, terms)


def duck_chunks(speech, ramp=DUCK_RAMP):
    """[(start, end, expr)]: one volume filter per <= CHUNK stretches, enabled only over its own stretch
    (ramps included); stretches are > 0.5 s apart, so the windows never overlap."""
    return [(c[0][0] - ramp, c[-1][1] + ramp, duck_expr(c, ramp=ramp)) for c in _chunks(speech)]


def duck_filters(speech):
    return ','.join("volume='%s':eval=frame:enable='between(t,%s,%s)'" % (e, _n(a), _n(b))
                    for a, b, e in duck_chunks(speech)) or 'anull'


def ffmpeg_args(plan, out, workdir='/tmp/yt_render'):
    """The whole ffmpeg command (list) for a plan; pure. The graph is read from graph_file()'s path."""
    args, _ = _command(plan, out, workdir)
    return args


def filtergraph(plan, workdir='/tmp/yt_render'):
    return _command(plan, '-', workdir)[1]


def graph_file(plan, workdir):
    """(path, graph text) the CLI writes before running ffmpeg (too long for one argv string)."""
    return '%s/graph.txt' % workdir, filtergraph(plan, workdir)


def _in(path):
    """-i arguments for one input. A picture whose name has a % is read by ffmpeg's image2 as a numbered sequence
    (x%d.png finds no file): force image2 and switch the sequence off. The option exists only for image2, so only
    pictures get it."""
    if '%' in path and green_mod.is_picture(path):
        return ['-f', 'image2', '-pattern_type', 'none', '-i', path]
    return ['-i', path]


def _command(plan, out, workdir):
    W, H, F = plan['W'], plan['H'], plan['src'].get('fps') or 30.0
    args = ['ffmpeg', '-hide_banner', '-nostdin', '-n', '-i', plan['src']['path']]
    k = 1
    g = []
    spans = plan['spans']
    cuts = cut_ranges(spans)
    v = "[0:v]setpts=PTS-STARTPTS,%s,%s" % (keep_filters('select', cuts), shift_filters('setpts', cuts))
    sw, sh = plan['src'].get('width'), plan['src'].get('height')
    if plan['preview'] or (sw, sh) != (W, H):
        v += ',scale=%d:%d' % (W, H)
    # trim: select/setpts pass the source's end time on, which would make fps pad the tail
    v += ',setsar=1,fps=%s,trim=end=%s' % (_n(F), _n(plan['duration']))
    if plan.get('look'):
        v += ',' + plan['look']
    g.append(v + '[vm]')
    cur = 'vm'
    bsounds = []
    gr = plan.get('green')
    D = _n(plan['duration'])

    def overlay(i, ov, cur, k):
        d = _n(ov['t1'] - ov['t0'])
        if ov['kind'] == 'broll':
            args.extend(['-stream_loop', '-1'] + _in(ov['file']))
            head = '[%d:v]trim=duration=%s,setpts=PTS-STARTPTS+%s/TB' % (k, d, _n(ov['t0']))
        else:
            args.extend(['-loop', '1', '-t', d] + _in(ov['file']))
            head = '[%d:v]setpts=PTS-STARTPTS+%s/TB' % (k, _n(ov['t0']))
        f, x, y = _place(ov, W, H)
        g.append('%s,%s[ov%d]' % (head, f, i))
        g.append("[%s][ov%d]overlay=x=%s:y=%s:enable='between(t,%s,%s)':eof_action=pass[vo%d]"
                 % (cur, i, x, y, _n(ov['t0']), _n(ov['t1']), i))
        if ov['kind'] == 'broll' and ov.get('sound') and ov.get('audio', True):
            g.append('[%d:a]atrim=duration=%s,asetpts=PTS-STARTPTS,aresample=48000,%s,adelay=%d:all=1[bs%d]'
                     % (k, d, AFMT, int(round(ov['t0'] * 1000)), i))
            bsounds.append('bs%d' % i)
        return 'vo%d' % i

    layers = list(enumerate(plan['overlays'], 1))
    if gr:
        bg = gr.get('background')
        if bg:
            cover = '[%d:v]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1,' % (k, W, H, W, H)
            if gr.get('bg_kind') == 'picture':   # decoded and scaled once, the one frame repeated
                args += _in(bg)
                g.append(cover + 'loop=loop=-1:size=1,setpts=N/%s/TB,fps=%s,trim=duration=%s,format=yuv420p[bg]'
                         % (_n(F), _n(F), D))
            else:
                args += ['-stream_loop', '-1'] + _in(bg)
                g.append(cover + 'fps=%s,trim=duration=%s,setpts=PTS-STARTPTS,format=yuv420p[bg]' % (_n(F), D))
            k += 1
        else:
            g.append('color=c=%s:s=%dx%d:r=%s:d=%s,format=yuv420p[bg]' % (green_mod.DARK, W, H, _n(F), D))
        cur = 'bg'
        for i, ov in layers:
            if ov.get('layer') == 'behind':
                cur = overlay(i, ov, cur, k)
                k += 1
        g.append('[vm]%s[ed]' % green_mod.key_filter(gr.get('key') or green_mod.DEFAULT_KEY))
        g.append('[%s][ed]overlay=x=0:y=0:eof_action=pass[ve]' % cur)
        cur = 've'
    for i, ov in layers:
        if not gr or ov.get('layer') != 'behind':
            cur = overlay(i, ov, cur, k)
            k += 1
    font = find_font()
    for i, (kind, e) in enumerate(_texts(plan), 1):
        g.append('[%s]%s[tx%d]' % (cur, _drawtext(kind, e, '%s/t%d.txt' % (workdir, i), W, H, font), i))
        cur = 'tx%d' % i
    g.append('[%s]format=yuv420p[mv]' % cur)

    a = ("[0:a]asetpts=PTS-STARTPTS,asetnsamples=n=256:p=0,%s,%s,aresample=48000:async=1:min_hard_comp=0.01:first_pts=0,%s,atrim=end=%s"
         % (keep_filters('aselect', cuts), shift_filters('asetpts', cuts), AFMT, _n(plan['duration']))
         if plan['src'].get('audio', True) else 'anullsrc=r=48000:cl=stereo,atrim=duration=%s' % _n(plan['duration']))
    if plan['mutes']:
        a += ',' + window_filters("volume=0:enable='%s'", plan['mutes'])
    g.append(a + '[va]')
    music, sounds = [], []
    duck = duck_filters(plan.get('speech') or [])
    for i, au in enumerate(plan['audio'], 1):
        d = au['t1'] - au['t0']
        ms = int(round(au['t0'] * 1000))
        if au['kind'] == 'music':
            args += ['-stream_loop', '-1'] + _in(au['file'])
            fi = min(1.5, d / 3)
            g.append("[%d:a]aresample=48000,%s,volume=%sdB,atrim=duration=%s,afade=t=in:st=0:d=%s,"
                     "afade=t=out:st=%s:d=%s,adelay=%d:all=1,asetnsamples=n=256:p=0,%s[mu%d]"
                     % (k, AFMT, _n(au['vol']), _n(d), _n(fi), _n(d - fi), _n(fi), ms, duck, i))
            music.append('mu%d' % i)
        else:
            args += _in(au['file'])
            g.append('[%d:a]aresample=48000,%s,volume=%sdB,adelay=%d:all=1[sn%d]' % (k, AFMT, _n(au['vol']), ms, i))
            sounds.append('sn%d' % i)
        k += 1
    mix = ['va'] + music + bsounds + sounds
    if len(mix) > 1:
        g.append('%samix=inputs=%d:normalize=0:duration=first[ma]' % (''.join('[%s]' % m for m in mix), len(mix)))
    else:
        g.append('[va]anull[ma]')

    parts = []
    for name in ('intro', 'outro'):
        e = plan.get(name)
        if not e:
            continue
        args += _in(e['file'])
        g.append('[%d:v]scale=%d:%d:force_original_aspect_ratio=decrease:force_divisible_by=2,'
                 'pad=%d:%d:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps=%s,format=yuv420p[%sv]'
                 % (k, W, H, W, H, _n(F), name))
        if e.get('audio', True):
            g.append('[%d:a]aresample=48000,%s[%sa]' % (k, AFMT, name))
        else:
            if not e.get('dur'):
                raise ValueError('%s has no sound and no known length: %s' % (name, e['file']))
            g.append('anullsrc=r=48000:cl=stereo,atrim=duration=%s,%s[%sa]' % (_n(e['dur']), AFMT, name))
        parts.append(name)
        k += 1
    if parts:
        seq = (['intro'] if 'intro' in parts else []) + ['main'] + (['outro'] if 'outro' in parts else [])
        ins = ''.join('[mv][ma]' if s == 'main' else '[%sv][%sa]' % (s, s) for s in seq)
        g.append('%sconcat=n=%d:v=1:a=1[outv][outa]' % (ins, len(seq)))
        vmap, amap = '[outv]', '[outa]'
    else:
        vmap, amap = '[mv]', '[ma]'
    if plan.get('lead'):          # the cover's frames go in front afterwards: the sound waits for them
        g.append('%sadelay=delays=%dS:all=1[leada]' % (amap, round(lead_seconds(plan) * 48000)))
        amap = '[leada]'
    args += ['-/filter_complex', '%s/graph.txt' % workdir, '-map', vmap, '-map', amap]
    return args + ENC[bool(plan['preview'])] + (STITCH if plan.get('lead') else []) + ['-movflags', '+faststart', out], ';\n'.join(g)


# ---------- output names ----------
def _clean_title(t):
    t = re.sub(r'[\x00-\x1f/\\:*?"<>|]', '', str(t or ''))
    return re.sub(r'\s+', ' ', t).strip().strip('.') or 'video'


def next_output(outdir, title, preview=False):
    t = _clean_title(title)
    n = 1
    while True:
        if preview:
            name = '%s - YT preview %d (low-res).mp4' % (t, n)
        else:
            name = '%s - YT.mp4' % t if n == 1 else '%s - YT %d.mp4' % (t, n)
        p = os.path.join(outdir, name)
        if not os.path.exists(p) and (preview or not os.path.exists(cover_mod.beside(p))):
            return p
        n += 1


def place(part, final):
    """Move the finished file to its name; FileExistsError if something is already there."""
    try:
        os.link(part, final)
    except FileExistsError:
        raise
    except OSError:
        if os.path.exists(final):
            raise FileExistsError(final)
        os.rename(part, final)
        return
    os.unlink(part)


# ---------- check (yt_check) ----------
def check_lines(info, plan):
    """Needs lines for a rendered file; [] when fine. info = {vcodec, acodec, duration, max_volume}."""
    out = []
    if info.get('vcodec') != 'h264':
        out.append('Render check: video is %s, not h264' % info.get('vcodec'))
    if info.get('acodec') != 'aac':
        out.append('Render check: sound is %s, not aac' % info.get('acodec'))
    want, got = total(plan), float(info.get('duration') or 0)
    if abs(got - want) > LENGTH_TOL:
        out.append('Render check: length %.1f s, the plan says %.1f s' % (got, want))
    mv = info.get('max_volume')
    if mv is None or mv <= SILENT_DB:
        out.append('Render check: the sound is silent')
    return out + cover_lines(info, plan) + green_notes(plan)


def cover_lines(info, plan):
    """The Needs line about the cover image; [] when none was chosen. info: cover (in the mp4), thumb (jpg name or None)."""
    c = plan.get('cover')
    if not c:
        return []
    if info.get('cover') and info.get('thumb'):
        return ['Cover image: at the start of the video, and saved beside it as %s' % info['thumb']]
    if c.get('missing') or c.get('file'):
        return ['Cover image: could not use %s; the video has no cover image' % (c.get('missing') or os.path.basename(c['file']))]
    return ['Cover image: could not be made; the video has no cover image']


def cover_time(plan, dur):
    """Where the chosen frame is in the finished video (after the intro), never past its last frames."""
    t = float(plan['cover']['t']) + float((plan.get('intro') or {}).get('dur') or 0)
    return max(0.0, min(t, dur - 0.2))


STITCH = ['-x264-params', 'stitchable=1']      # both parts get the same stream headers, so they join without a re-encode


def _go(cmd, stdin=None):
    if not stdin:
        return subprocess.run(['nice', '-n', '19'] + cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    with open(stdin, 'rb') as f:
        return subprocess.run(['nice', '-n', '19'] + cmd, capture_output=True, text=True, stdin=f)


def _made(run, cmd, made, stdin=None):
    r = run(cmd, stdin)
    if r.returncode != 0 or not os.path.isfile(made) or not os.path.getsize(made):
        raise RuntimeError((r.stderr or 'nothing was written')[-300:])


def prepare_cover(plan, workdir, run=None):
    """Before the render. His own picture is made ready now, so a bad one is known before anything depends on it. Sets
    plan['lead'] (frames the cover takes at the start; the sound is then rendered that much later) when there will be a cover."""
    c = plan.get('cover')
    if not c or 'missing' in c:
        return
    try:
        if c.get('file'):      # on stdin: its content decides, not its name (a webp saved as .png, x%d.png)
            _made(run or _go, cover_mod.full_args(['-i', 'pipe:0'], plan['W'], plan['H'], os.path.join(workdir, 'cover.png')),
                  os.path.join(workdir, 'cover.png'), c['file'])
        plan['lead'] = cover_mod.lead_frames(plan['src'].get('fps') or 30.0)
    except (OSError, RuntimeError, ValueError) as e:
        print('Cover image failed: %s' % e, file=sys.stderr)


def _headers(path):
    r = _run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=extradata_hash', '-show_data_hash', 'sha256',
              '-of', 'csv=p=0', path])
    return r.stdout.strip()


def add_cover(plan, video, workdir, run=None, probe_fn=None):
    """After the render: put the cover in front of the finished video (a temp file) -> the jpg in workdir, or None when it could not
    be made (the video is then plain, with its sound moved back in place)."""
    if not plan.get('lead'):
        return None
    run, W, H = run or _go, plan['W'], plan['H']
    n = plan['lead']
    png, jpg, lead, main, listing = (os.path.join(workdir, f) for f in ('cover.png', 'cover.jpg', 'lead.mp4', 'main.mp4', 'join.txt'))
    new = video[:-4] + '.cover.mp4'
    try:
        i = (probe_fn or probe)(video)
        matrix = {'bt709': 'bt709', 'smpte170m': 'bt601', 'bt470bg': 'bt601', 'bt2020nc': 'bt2020'}.get(
            i.get('matrix')) or ('bt709' if min(W, H) >= 720 else 'bt601')      # untagged: what players take it for
        if not plan['cover'].get('file'):
            _made(run, cover_mod.full_args(['-ss', '%.3f' % cover_time(plan, i['vdur'] or i['dur']), '-i', video], W, H, png, matrix), png)
        _made(run, cover_mod.jpg_args(png, W, H, jpg), jpg)
        enc = ENC[False]
        _made(run, cover_mod.lead_args(video, png, n, enc[:enc.index('-c:a')] + STITCH, matrix, i.get('range') == 'pc', lead), lead)
        if _headers(lead) != _headers(video):
            raise RuntimeError('the cover frames do not fit the video')
        os.symlink(os.path.abspath(video), main)
        write_files([(listing, "ffconcat version 1.0\nfile 'lead.mp4'\nfile 'main.mp4'\n")])
        _made(run, cover_mod.join_args(listing, video, jpg, new), new)
        got, want = probe(new).get('frames'), (i.get('frames') or 0) + n
        if got != want:
            raise RuntimeError('%s frames instead of %s' % (got, want))
        os.replace(new, video)
        return jpg
    except (OSError, RuntimeError, ValueError) as e:
        print('Cover image failed: %s' % e, file=sys.stderr)
        _made(run, ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', video, '-map', '0:v:0', '-map', '0:a:0', '-c:v', 'copy', '-af',
                    'atrim=start=%.6f,asetpts=PTS-STARTPTS' % lead_seconds(plan)] + ENC[False][ENC[False].index('-c:a'):]
              + ['-movflags', '+faststart', new], new)
        os.replace(new, video)
        return None
    finally:
        if os.path.exists(new):
            os.unlink(new)


def lead_seconds(plan):
    return (plan.get('lead') or 0) / float(plan['src'].get('fps') or 30.0)


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(path):
    """{w, h, fps, dur, audio, vcodec, acodec} via ffprobe."""
    r = _run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json'] + _in(path)[:-2] + [path])
    if r.returncode != 0:
        raise RuntimeError('ffprobe failed on %s: %s' % (path, r.stderr[-300:]))
    return probe_info(json.loads(r.stdout))


def _rotation(v):
    for sd in v.get('side_data_list') or []:
        if 'rotation' in sd:
            return int(float(sd['rotation']))
    try:
        return int(float((v.get('tags') or {}).get('rotate', 0)))
    except ValueError:
        return 0


def probe_info(d):
    """ffprobe JSON -> {w, h, fps, dur, audio, vcodec, acodec}; w/h as displayed (rotation applied)."""
    pics = [s for s in d.get('streams', []) if (s.get('disposition') or {}).get('attached_pic')]      # cover art is not the video
    vs = [s for s in d.get('streams', []) if s.get('codec_type') == 'video' and s not in pics]
    aus = [s for s in d.get('streams', []) if s.get('codec_type') == 'audio']
    info = {'dur': float(d.get('format', {}).get('duration') or 0), 'audio': bool(aus),
            'acodec': aus[0].get('codec_name') if aus else None, 'cover': bool(pics)}
    if vs:
        v = vs[0]
        num, _, den = (v.get('avg_frame_rate') or '0/1').partition('/')
        fps = float(num) / float(den or 1) if float(den or 1) else 0.0
        w, h = v.get('width'), v.get('height')
        if _rotation(v) % 180 == 90:      # phones store portrait as rotated landscape; ffmpeg autorotates
            w, h = h, w
        info.update(w=w, h=h, fps=fps or 30.0, vcodec=v.get('codec_name'), matrix=v.get('color_space'), range=v.get('color_range'),
                    frames=int(v['nb_frames']) if str(v.get('nb_frames') or '').isdigit() else None, vdur=float(v.get('duration') or 0))
    return info


def check(out, plan):
    fill_media(plan)
    prepare_green(plan)
    i = probe(out)
    r = _run(['ffmpeg', '-hide_banner', '-nostdin', '-i', out, '-vn', '-af', 'volumedetect', '-f', 'null', '-'])
    m = re.search(r'max_volume:\s*(-?[\d.]+|-inf) dB', r.stderr)
    mv = None if not m or m.group(1) == '-inf' else float(m.group(1))
    return check_lines({'vcodec': i.get('vcodec'), 'acodec': i.get('acodec'), 'duration': i['dur'],
                        'max_volume': mv, 'cover': i.get('cover'),
                        'thumb': os.path.basename(cover_mod.beside(out)) if os.path.isfile(cover_mod.beside(out)) else None}, plan)


def fill_media(plan, probe_fn=None):
    """Probe media entries for size, length and sound; a missing or unreadable file is dropped from the
    plan and becomes an ask ("file not found: <name>"). A missing green screen background becomes dark grey
    with a note (check_lines). Returns plan['asks']."""
    probe_fn = probe_fn or probe
    def ok(e):
        if mediarules.unlicensed_free(e['file'], e['file'].split('/')[1:]):
            plan['asks'].append({'n': e['n'], 'kind': e['kind'], 'question': 'file has no licence record: %s'
                                 % os.path.basename(e['file'])})
            return False
        if all(k in e for k in ('w', 'h', 'dur', 'audio')):
            return True
        try:
            i = probe_fn(e['file'])
        except (OSError, RuntimeError, ValueError):
            plan['asks'].append({'n': e['n'], 'kind': e['kind'], 'question': 'file not found: %s'
                                 % os.path.basename(e['file'])})
            return False
        for k in ('w', 'h', 'dur', 'audio'):
            e.setdefault(k, i.get(k))
        return True
    plan['overlays'] = [e for e in plan['overlays'] if ok(e)]
    plan['audio'] = [e for e in plan['audio'] if ok(e)]
    for name in ('intro', 'outro'):
        if plan.get(name) and not ok(plan[name]):
            plan[name] = None
    gr = plan.get('green')
    if gr and gr.get('background'):      # gone or unreadable: dark grey and a Needs note, never an ask
        try:
            if not probe_fn(gr['background']).get('w'):
                raise ValueError('no picture')
        except (OSError, RuntimeError, ValueError):
            gr['note'] = 'Green screen: background not found (%s) — used plain dark grey' % os.path.basename(gr['background'])
            gr['background'] = gr['bg_kind'] = None
    plan['asks'].sort(key=lambda q: q['n'])
    return plan['asks']


def green_notes(plan):
    """The green screen Needs lines: background note, then key note (no screen found)."""
    gr = plan.get('green') or {}
    return [n for n in (gr.get('note'), gr.get('key_note')) if n]


def report_lines(plan, out):
    """What the CLI prints on stdout: the green screen notes (the job adds them to Needs), then the file last."""
    return green_notes(plan) + [out]


def prepare_green(plan, measure_fn=None, log=None):
    """Measure the key colour from the recording (once; DEFAULT_KEY + key_note when no screen is found) and
    log it (stderr: the job log)."""
    gr = plan.get('green')
    if not gr or gr.get('key'):
        return
    measure_fn = measure_fn or green_mod.measure
    log = log or (lambda m: print(m, file=sys.stderr))
    key = measure_fn(plan['src']['path'], float(plan['src'].get('duration') or 0), plan.get('look') or '')
    gr['key'] = key or green_mod.DEFAULT_KEY
    gr['key_note'] = None if key else green_mod.NO_SCREEN
    log('Green screen key colour: %s (%s)' % (gr['key'], 'measured' if key else 'standard, no screen found'))


def write_files(files):
    for p, text in files:
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)


def main(argv):
    if argv[:1] == ['--check'] and len(argv) == 3:
        with open(argv[1]) as f:
            lines = check(argv[2], json.load(f))
        print('\n'.join(lines))
        return 0
    preview = '--preview' in argv
    pos = [a for a in argv if a != '--preview']
    if len(pos) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    with open(pos[0]) as f:
        data = json.load(f)
    try:
        if 'spans' not in data:          # an edit.json: probe the source and plan here
            path = data.get('joined') or data.get('source') or ''
            path = path if os.path.isabs(path) else '/videos/in/youtube/' + path
            try:
                i = probe(path)
            except RuntimeError as e:
                print('Refused: cannot read the recording: %s' % e, file=sys.stderr)
                return 2
            data = plan_mod.build(data, preview, {'path': path, 'duration': i['dur'], 'width': i.get('w'),
                                                  'height': i.get('h'), 'fps': i.get('fps')})
            data['src']['audio'] = i['audio']
        elif not preview and data.get('asks'):
            raise plan_mod.AskItems(data['asks'])
    except plan_mod.AskItems as e:
        print('Refused: items still need an answer: %s' % e, file=sys.stderr)
        return 3
    except plan_mod.NothingLeft as e:
        print('Refused: %s' % e, file=sys.stderr)
        return 2
    if bool(data['preview']) != preview:
        print('Refused: the plan was built %s preview' % ('for a' if data['preview'] else 'without'), file=sys.stderr)
        return 2
    out = pos[1]
    if os.path.isdir(out):
        out = next_output(out, data['title'], preview)
    if os.path.exists(out):
        print('Refused: %s already exists' % out, file=sys.stderr)
        return 2
    if fill_media(data) and not preview:
        print('Refused: items still need an answer: %s' % plan_mod.AskItems(data['asks']), file=sys.stderr)
        return 3
    prepare_green(data)
    work = tempfile.mkdtemp(prefix='yt_render_')
    part = os.path.join(os.path.dirname(os.path.abspath(out)), '.%s.partial.mp4' % os.path.basename(out)[:-4])
    try:
        if not preview:
            prepare_cover(data, work)
        write_files(text_files(data, work) + [graph_file(data, work)])
        r = subprocess.run(['nice', '-n', '19'] + ffmpeg_args(data, part, work), capture_output=True, text=True)
        if r.returncode != 0:
            print(r.stderr[-3000:], file=sys.stderr)
            return 1
        jpg = None if preview else add_cover(data, part, work)
        place(part, out)
        if jpg:
            try:
                shutil.copyfile(jpg, cover_mod.beside(out))
            except OSError as e:
                print('Cover image picture not saved: %s' % e, file=sys.stderr)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        if os.path.exists(part):
            os.unlink(part)
    print('\n'.join(report_lines(data, out)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
