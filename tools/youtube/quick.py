"""Single tasks on a finished video, no project (the connector's quick_* tools). Container side: python3 quick.py <spec.json>.

spec: {"do": "edit", "src", "video": the file to work on (src, or its graded copy), "name": new file's name without ending, "id",
       "cuts": [[a, b]], "mutes": [[a, b]], "intro", "outro", "cover", "volume": bool}
      {"do": "join", "files": [...], "name", "id"}   {"do": "sound", "src", "span": [a, b] | null, "name", "id"}
Only what is asked is done. Without a cut, look, intro or outro the picture is copied as it is. The editor's own renderer (plan.build,
yt_render) does the cutting. Work files are hidden (.quick-<id>-*) in videos/out; nothing is overwritten, the source is only read.
Prints one JSON line: {"file", "dur", "joins": [seconds in the new video], "picture": "copied" | "saved again"}. Exit 3: a plain line."""
import glob
import json
import math
import os
import re
import subprocess
import sys

if __package__ in (None, ''):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from youtube import embed_cover, join, plan, yt_render  # noqa: E402

OUT = os.environ.get('QUICK_OUT', '/videos/out')
Refused = embed_cover.Refused
LOUD = 'loudnorm=I=-14:TP=-1.5:LRA=11'          # YouTube's level (Ed, 2026-12-19)
AAC = ['-c:a', 'aac', '-b:a', '192k', '-ar', '48000']
HDR = ('smpte2084', 'arib-std-b67')


def cuts_from_keep(keep, dur):
    """The parts to remove when only `keep` stays."""
    out, at = [], 0.0
    for a, b in sorted(keep):
        if a > at:
            out.append([at, a])
        at = max(at, b)
    return out + ([[at, dur]] if at < dur else [])


def steady(fps):
    """The usual rate a phone's uneven one stands for (29.85 -> 29.97)."""
    best = min((24000 / 1001, 24, 25, 30000 / 1001, 30, 50, 60000 / 1001, 60), key=lambda f: abs(f - fps))
    return best if abs(best - fps) / best < 0.02 and abs(best - fps) > 1e-3 else fps


def edit_plan(spec, i):
    """The renderer's plan for the cuts, mutes, intro and outro."""
    items = [{'kind': k, 'params': {'t0': a, 't1': b}} for k, key in (('cut', 'cuts'), ('mute', 'mutes')) for a, b in spec.get(key) or []]
    items += [{'kind': k, 'params': {'file': spec[k], 't0': 0, 't1': None}} for k in ('intro', 'outro') if spec.get(k)]
    p = plan.build({'title': spec['name'], 'items': items}, False,
                   {'path': spec['video'], 'duration': i['dur'], 'width': i['w'], 'height': i['h'], 'fps': steady(i['fps'])})
    p['src']['audio'] = i['audio']
    return p


def joins(spans, intro=0.0):
    out, at = ([round(intro, 2)] if intro else []), intro
    for a, b in spans[:-1]:
        at += b - a
        out.append(round(at, 2))
    return out


def mute_filter(mutes):
    return ['volume=0:enable=\'%s\'' % '+'.join('between(t,%.3f,%.3f)' % (a, b) for a, b in mutes[k:k + 40]) for k in range(0, len(mutes), 40)]


def loud_filter(text):
    """The second loudnorm pass from the first one's report; Refused when there is no sound to measure."""
    m = re.findall(r'\{[^{}]*"input_i"[^{}]*\}', text or '')
    d = json.loads(m[-1]) if m else {}
    try:
        v = {k: float(d[k]) for k in ('input_i', 'input_tp', 'input_lra', 'input_thresh', 'target_offset')}
    except (KeyError, ValueError):
        v = {}
    if len(v) != 5 or not all(map(math.isfinite, v.values())):
        raise Refused('the sound is silent, so its volume cannot be set')
    return LOUD + ':measured_I=%(input_i)g:measured_TP=%(input_tp)g:measured_LRA=%(input_lra)g:measured_thresh=%(input_thresh)g:offset=%(target_offset)g:linear=true' % v


def _ff(args, what):
    r = subprocess.run(['nice', '-n', '19', 'ffmpeg', '-hide_banner', '-nostdin', '-y'] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise Refused('%s: %s' % (what, ' '.join(r.stderr.split())[-300:]))
    return r.stderr


def _place(part, name, ext):
    base = embed_cover.free_name(OUT, name, ext)
    yt_render.place(part, base + ext)
    return base + ext


def _probe(path):
    i = yt_render.probe_info(embed_cover._probe(path))
    if not i.get('w'):
        raise Refused('that file has no video')
    return i


def edit(spec, tmp):
    cur, i = spec['video'], _probe(spec['video'])
    again, marks = spec['video'] != spec['src'], []
    mutes = spec.get('mutes') or []
    if (mutes or spec.get('volume')) and not i['audio']:
        raise Refused('that video has no sound')
    if spec.get('cuts') or spec.get('intro') or spec.get('outro'):
        p = edit_plan(spec, i)
        with open(tmp('plan.json'), 'w') as f:
            json.dump(p, f)
        r = subprocess.run([sys.executable, yt_render.__file__, tmp('plan.json'), tmp('cut.mp4')], capture_output=True, text=True)
        if r.returncode != 0:
            raise Refused(' '.join((r.stderr or 'the render failed').split())[-300:])
        cur, mutes, again = tmp('cut.mp4'), [], True
        marks = joins(p['spans'], _probe(spec['intro'])['dur'] if spec.get('intro') else 0.0)
        if spec.get('outro'):
            marks.append(round(_probe(cur)['dur'] - _probe(spec['outro'])['dur'], 2))
    if mutes or spec.get('volume'):
        embed_cover.layout(embed_cover._probe(cur))              # the picture is copied: it must fit an mp4 as it is
        af = mute_filter(mutes)
        if spec.get('volume'):
            af += [loud_filter(_ff(['-i', cur, '-map', '0:a:0', '-vn', '-af', ','.join(af + [LOUD + ':print_format=json']), '-f', 'null', '-'],
                                   'the sound could not be measured')), 'aresample=48000']
        _ff(['-i', cur, '-map', '0:v:0', '-map', '0:a:0', '-map_metadata', '0', '-c:v', 'copy', '-af', ','.join(af)] + AAC
            + ['-movflags', '+faststart', tmp('sound.mp4')], 'the sound could not be changed')
        cur = tmp('sound.mp4')
    if spec.get('cover'):
        out = embed_cover.embed(cur, spec['cover'], OUT, spec['name'])
    elif os.path.basename(cur).startswith('.quick-'):
        out = _place(cur, spec['name'], '.mp4')
    else:
        raise Refused('nothing to change')
    return {'file': out, 'dur': round(_probe(out)['dur'], 2), 'joins': marks, 'picture': 'saved again' if again else 'copied'}


def do_join(spec, tmp):
    infos = [embed_cover._probe(f) for f in spec['files']]
    try:
        how = join.mode(infos, [os.path.basename(f) for f in spec['files']])
    except ValueError as e:
        raise Refused(str(e))
    heads = {subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=extradata_hash', '-show_data_hash', 'md5',
                             '-of', 'csv=p=0', f], capture_output=True, text=True).stdout.strip() for f in spec['files']}
    if how == 'copy' and len(heads) == 1:
        with open(tmp('list.txt'), 'w', encoding='utf-8') as f:
            f.write(join.concat_list(spec['files']))
        argv = join.copy_argv(tmp('list.txt'), tmp('join.mp4'))
    else:
        how, argv = 'encode', join.encode_argv(spec['files'], infos, tmp('join.mp4'))
    _ff(argv[argv.index('-y') + 1:], 'the videos could not be joined')
    out = _place(tmp('join.mp4'), spec['name'], '.mp4')
    starts = [round(o['start'], 2) for o in join.offsets(infos, spec['files'])][1:]
    return {'file': out, 'dur': round(_probe(out)['dur'], 2), 'joins': starts, 'picture': 'copied' if how == 'copy' else 'saved again'}


def sound(spec, tmp):
    d = embed_cover._probe(spec['src'])
    if not any(s.get('codec_type') == 'audio' for s in d.get('streams') or []):
        raise Refused('that file has no sound')
    s = spec.get('span')
    _ff((['-ss', '%.3f' % s[0], '-t', '%.3f' % (s[1] - s[0])] if s else [])
        + ['-i', spec['src'], '-map', '0:a:0', '-vn', '-c:a', 'libmp3lame', '-q:a', '2', tmp('sound.mp3')], 'the sound could not be saved')
    out = _place(tmp('sound.mp3'), spec['name'], '.mp3')
    return {'file': out, 'dur': round(float(embed_cover._probe(out)['format']['duration']), 2), 'joins': [], 'picture': 'none'}


def run(spec):
    tmp = lambda n: os.path.join(OUT, '.quick-%s-%s' % (spec['id'], n))
    try:
        return {'edit': edit, 'join': do_join, 'sound': sound}[spec['do']](spec, tmp)
    finally:
        for f in glob.glob(glob.escape(tmp('')) + '*'):
            os.unlink(f)


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf-8') as f:
        got = json.load(f)
    try:
        print(json.dumps(run(got)))
    except (Refused, plan.NothingLeft, plan.AskItems, OSError, ValueError, RuntimeError) as e:
        print(' '.join(str(e).split())[-400:], file=sys.stderr)
        sys.exit(3)
