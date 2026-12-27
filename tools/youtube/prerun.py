"""Pre-run page (/yt on the mark tool server): start a YouTube edit, presets, paused projects.

page()          the whole page as HTML (every untrusted text escaped; page data as JSON in a script tag),
                with prerun.js inlined. Layout follows Ed's approved mockup (yt-prerun-mockup-20261217).
FOLDERS         the one folder list: the ❓ Help card and the small folder line under each option both
                come from it, so they never disagree.
go()            the Go button: checks the body, then ytjobs.start (queues yt_start). Presets are never
                changed by Go (only by the preset buttons: save_preset / delete through /api/yt/preset).
template_text() the script template download (codes from script.CODES in # lines, then a short sample).
last_preset     <root>/yt_prerun.json {"last_preset": name}: preselected on the page; the chat start
                (`ytcli start` without --preset) uses it. A sibling file, so presets.save never drops it.
Options stored in edit.json: steps.OPTION_DEFAULTS keys, plus start_words / end_words (trim the ends; from
the page, else the chosen preset's) and music_file (null; Task 8b picks it). intro / outro / green
background are paths relative to videos/library and must be files listed in their library folder.
"""
import copy
import html
import json
import os
import shutil
import urllib.parse

import editorconf

from . import edit, notes_pass, presets, script, steps, watch_in, ytjobs
from .steps import OPTION_DEFAULTS

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = 'yt_prerun.json'

FOLDERS = [
    {'key': 'recordings', 'path': 'videos/in/youtube', 'icon': '🎥', 'label': 'Your recording',
     'note': 'Tap several recordings in the order you want and they are joined into one video'},
    {'key': 'broll', 'path': 'videos/library/broll', 'icon': '📹', 'label': 'B-roll',
     'note': 'subfolders by subject: broll/city, broll/nature …'},
    {'key': 'backgrounds', 'path': 'videos/library/broll/backgrounds', 'icon': '🟩',
     'label': 'Green-screen backgrounds', 'note': ''},
    {'key': 'intro', 'path': 'videos/library/intro', 'icon': '🎬', 'label': 'Intros', 'note': ''},
    {'key': 'outro', 'path': 'videos/library/outro', 'icon': '🏁', 'label': 'Outros', 'note': ''},
    {'key': 'music', 'path': 'videos/library/music', 'icon': '🎵', 'label': 'Music', 'note': ''},
    {'key': 'sounds', 'path': 'videos/library/sounds', 'icon': '🔊', 'label': 'Sound effects', 'note': ''},
    {'key': 'photos', 'path': 'videos/library/photos', 'icon': '🖼️', 'label': 'Pictures', 'note': ''},
    {'key': 'scripts', 'path': 'videos/library/scripts', 'icon': '📜', 'label': 'Teleprompter scripts',
     'note': '.txt or .md files; pick one on the start page (a script typed in the box wins)'},
    {'key': 'stickers', 'path': 'videos/library/stickers', 'icon': '✨', 'label': 'Stickers / logos', 'note': ''},
]
FREE_NOTE = 'Free downloads land in a free/ folder inside each one.'
FOLDER = {f['key']: f['path'] for f in FOLDERS}

TICKS = [('lucky', "🍀 I'm feeling lucky"), ('trim_ends', '✂️ Trim the ends'), ('cut_silence', 'Cut silence'),
         ('cut_fillers', 'Cut um / uh'), ('mute_sniffs', 'Mute sniffs'), ('look', 'Picture magic (look fix)'),
         ('captions', 'Captions burned in')]
MEDIA = ('off', 'mine', 'free', 'both')
MEDIA_ROWS = [('broll', 'B-roll'), ('sounds', 'Sounds'), ('music', 'Music')]
OPTION_HELP = [
    ("I'm feeling lucky", 'no pause: Claude does everything and renders the full video by itself'),
    ('Trim the ends', 'cuts the chat before the start words and the dead air after the goodbye'),
    ('Cut silence', 'takes out the pauses'),
    ('Cut um / uh', 'takes out the ums and uhs'),
    ('Mute sniffs', 'silences sniffs and breaths between words'),
    ('Picture magic', 'fixes brightness and colour gently'),
    ('Captions', 'burns the words into the picture'),
    ('Intro / Outro', 'puts the chosen clip at the start / end'),
    ('B-roll / Sounds / Music', 'off, mine (your folders), free (no-credit clips only) or both (yours first)'),
    ('Green screen', 'swaps the green behind you for the background you pick'),
    ('Script codes', 'put [image a, right] or [broll sunrise] in your script where it should happen'),
    ('Presets', 'pick one to fill everything; Update or Save as new to keep changes'),
]
SAMPLE = [
    'Welcome to the show. [text "Your Name", lower third, 5s]',
    'Today I want to show you something. [image a, right]',
    'Look at this sunrise. [broll sunrise] It changed my morning. [/]',
    "That's the whole idea in one picture.",
    "Let's get into it.",
]
WORDS_MAX = 200
TITLE_MAX = 200
SCRIPT_MAX = 200000
NOTES_MAX = 5000
LIST_MAX = 500
E = lambda s: html.escape(str(s), quote=True)   # noqa: E731


# ---------- state ----------
def last_preset(root):
    try:
        with open(os.path.join(root, STATE_FILE)) as f:
            n = json.load(f).get('last_preset')
    except (OSError, ValueError, AttributeError):
        return None
    return n if isinstance(n, str) and n else None


def set_last_preset(root, name):
    os.makedirs(root, exist_ok=True)
    edit._atomic_write(os.path.join(root, STATE_FILE), {'last_preset': name})


# ---------- library / projects ----------
def _files(lib, sub):
    base = os.path.join(lib, sub)
    out = []
    for d, dirs, names in os.walk(base):
        dirs[:] = sorted(x for x in dirs if not x.startswith('.'))
        for n in sorted(names):
            if n.startswith('.') or n.endswith('.license.json'):
                continue
            out.append(os.path.relpath(os.path.join(d, n), lib).replace(os.sep, '/'))
            if len(out) >= LIST_MAX:
                return sorted(out)
    return sorted(out)


def library(lib):
    """Files the selects offer: {intro, outro, backgrounds: [path relative to videos/library]}."""
    return {'intro': _files(lib, 'intro'), 'outro': _files(lib, 'outro'),
            'backgrounds': _files(lib, 'broll/backgrounds'),
            'scripts': [f for f in _files(lib, 'scripts') if f.lower().endswith(('.txt', '.md'))]}


def yt_projects(root):
    """[{slug, title, state, source, clips, copying}] of the YouTube projects, by title."""
    out = []
    try:
        slugs = os.listdir(root)
    except OSError:
        return out
    for slug in slugs:
        try:
            with open(os.path.join(root, slug, 'project.json')) as f:
                P = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(P, dict) or P.get('kind') != 'youtube':
            continue
        try:
            ed = edit.load(root, slug)
        except (OSError, ValueError):
            ed = {}
        job = P.get('job') if isinstance(P.get('job'), dict) else {}
        clips = ed.get('clips') if isinstance(ed, dict) and isinstance(ed.get('clips'), list) else []
        state = job.get('state') if isinstance(job.get('state'), str) else ''
        eff = ytjobs.effective_state(root, slug, job) if state == 'needs you' else state
        out.append({'slug': slug, 'title': P.get('title') if isinstance(P.get('title'), str) else slug,
                    'state': state, 'eff': eff if isinstance(eff, str) else state,
                    'note_asks': len(notes_pass.needing_you(ed)) if isinstance(ed, dict) else 0,
                    'source': ed.get('source') if isinstance(ed, dict) and isinstance(ed.get('source'), str) else '',
                    'clips': [c for c in clips if isinstance(c, str)],
                    'copying': isinstance(ed, dict) and ed.get('copying') is True})
    return sorted(out, key=lambda x: (x['title'].lower(), x['slug']))


# ---------- checks ----------
def _words(v, what):
    if v is None:
        return None
    if not isinstance(v, str) or len(v) > WORDS_MAX:
        raise ValueError('%s must be text' % what)
    return v.strip() or None


def _lib_pick(v, allowed, what):
    if v is None or v == '':
        return None
    if not isinstance(v, str) or v not in allowed:
        raise ValueError('%s: no such file in videos/library: %r' % (what, v))
    return v


def base_options():
    o = copy.deepcopy(OPTION_DEFAULTS)
    o.update(start_words=None, end_words=None, music_file=None)
    return o


def clean_options(o, libs, base=None):
    """Checked options over base (default: OPTION_DEFAULTS + start/end words + music_file). ValueError."""
    if not isinstance(o, dict):
        raise ValueError('options must be an object')
    out = copy.deepcopy(base) if base is not None else base_options()
    unknown = set(o) - set(out)
    if unknown:
        raise ValueError('unknown options: %s' % ', '.join(sorted(map(str, unknown))))
    for k, v in o.items():
        if k in ('start_words', 'end_words'):
            out[k] = _words(v, k)
        elif k == 'music_file':
            out[k] = None                       # picked by the media step, never by the page
        elif k in ('intro', 'outro'):
            out[k] = _lib_pick(v, libs.get(k, []), k)
        elif k in ('broll', 'sounds', 'music'):
            if v not in MEDIA:
                raise ValueError('%s must be one of %s' % (k, ', '.join(MEDIA)))
            out[k] = v
        elif k == 'green':
            if not isinstance(v, dict) or set(v) - {'on', 'background'} or type(v.get('on', False)) is not bool:
                raise ValueError('green must be {on, background}')
            out[k] = {'on': v.get('on', False),
                      'background': _lib_pick(v.get('background'), libs.get('backgrounds', []), 'background')}
        else:
            if type(v) is not bool:
                raise ValueError('%s must be true or false' % k)
            out[k] = v
    return out


def check_trim(o):
    """Trim the ends needs words to look for (ValueError)."""
    if o.get('trim_ends') and not (o.get('start_words') or o.get('end_words')):
        raise ValueError('Trim the ends needs start or end words')
    return o


def preset_base(p):
    """Defaults with a preset's start / end words (the page sends everything else itself)."""
    o = base_options()
    if p:
        o['start_words'], o['end_words'] = p.get('start_words'), p.get('end_words')
    return o


def preset_options(p, libs):
    """All options of a preset (for the chat start): its options over the defaults, plus its words."""
    po = {k: v for k, v in (p.get('options') or {}).items() if k in base_options()}
    return clean_options(po, libs, preset_base(p))


def go(root, lib, body):
    """The Go button: check {slug, title, script, options, preset} and queue yt_start. -> slug."""
    if not isinstance(body, dict):
        raise ValueError('bad body')
    slug = body.get('slug')
    edit._dir(root, slug)                      # slug rules (ValueError)
    title = body.get('title')
    if not isinstance(title, str) or not title.strip() or len(title) > TITLE_MAX:
        raise ValueError('the video needs a title')
    text = body.get('script')
    if text is not None and (not isinstance(text, str) or len(text) > SCRIPT_MAX):
        raise ValueError('script must be text')
    text = text if text and text.strip() else None
    sf = body.get('script_file')
    if sf not in (None, ''):
        if not isinstance(sf, str) or sf not in library(lib)['scripts']:
            raise ValueError('script file: no such file in videos/library/scripts: %r' % (sf,))
        if text is None:
            try:
                with open(os.path.join(lib, sf), encoding='utf-8', errors='replace') as f:
                    text = f.read(SCRIPT_MAX + 1)
            except OSError:
                raise ValueError('script file could not be read')
            if len(text) > SCRIPT_MAX:
                raise ValueError('the script file is too long')
            text = text.strip() or None
    notes = body.get('notes')
    if notes is not None and (not isinstance(notes, str) or len(notes) > NOTES_MAX):
        raise ValueError('notes must be text (up to %d characters)' % NOTES_MAX)
    notes = notes.strip() if notes and notes.strip() else None
    name = body.get('preset') or None
    known = presets.load(root)
    if name is not None and (not isinstance(name, str) or name not in known):
        raise ValueError('unknown preset')
    opts = check_trim(clean_options(body.get('options'), library(lib), preset_base(known.get(name))))
    join = body.get('join')
    ytjobs.start(root, slug, title.strip(), text, opts, notes, join if join not in (None, []) else None)
    set_last_preset(root, name)              # Go with no preset: none is preselected next time
    return slug


def recordings(drop):
    """The single recordings in the drop folder, newest first (for Quick edit: started ones too)."""
    out = []
    for n in watch_in.entries(drop) or {}:
        p = os.path.join(drop, n)
        if os.path.isfile(p):
            out.append((-os.path.getmtime(p), n))
    return [n for _, n in sorted(out)]


def quick_options():
    """Everything off: the video as it is. "quick" makes steps.after_job stop at "ready", with no pause for the chat."""
    o = base_options()
    o.update({k: False for k, v in o.items() if type(v) is bool}, broll='off', sounds='off', music='off', quick=True)
    return o


def quick(root, drop, body):
    """The Quick edit button: {name: a recording, words: bool}. A fresh edit of it with nothing switched on, open at once. words: the
    words are written out first (copied when an earlier edit of the same file has them), and the finished video gets hearing-impaired
    subtitles. -> slug."""
    name = body.get('name') if isinstance(body, dict) else None
    if not isinstance(name, str) or name not in recordings(drop):
        raise ValueError('pick a recording first')
    same = [p for p in yt_projects(root) if p['source'] == name]
    slug = next((p['slug'] for p in same if p['state'] == 'new' and not p['clips']), None)
    if slug is None and not watch_in.listed_stable(os.path.join(root, 'yt_drop_state.json'), drop, name):
        raise ValueError('that recording is still copying; try again in a minute')
    title = os.path.splitext(name)[0][:TITLE_MAX - 20] + ' - quick edit'
    if slug is None:
        slug = edit.new_project(root, title, name, {})
    for p in same:
        old = os.path.join(root, p['slug'], 'cache')
        if p['slug'] != slug and os.path.isdir(old):          # named after the file's size and date: only a match is used
            shutil.copytree(old, os.path.join(root, slug, 'cache'), dirs_exist_ok=True)
    if body.get('words') is True:
        ytjobs.start(root, slug, title, None, dict(quick_options(), subtitles=True))
        return slug
    try:
        info = steps.probe(steps.CONTAINER_YT_IN + '/' + name)
    except steps.cl.Invalid:
        raise ValueError('that recording cannot be read')
    ytjobs.start_plain(root, slug, title, quick_options(), {'duration': info['dur'], 'width': info.get('w'), 'height': info.get('h'),
                                                            'fps': info.get('fps'), 'audio': info.get('audio')})
    return slug


def save_preset(root, lib, body):
    """/api/yt/preset: {name, preset: {options, start_words, end_words}} saves; {name, delete: true} deletes."""
    if not isinstance(body, dict):
        raise ValueError('bad body')
    name = body.get('name')
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError('the preset needs a name')
    name = name.strip()
    if body.get('delete') is True:
        presets.delete(root, name)
        if last_preset(root) == name:
            set_last_preset(root, None)
        return name
    p = body.get('preset')
    if not isinstance(p, dict) or set(p) - {'options', 'start_words', 'end_words'}:
        raise ValueError('bad preset')
    o = clean_options(p.get('options'), library(lib))
    for k in ('start_words', 'end_words', 'music_file'):
        o.pop(k, None)
    presets.save(root, name, {'options': o, 'start_words': _words(p.get('start_words'), 'start_words'),
                              'end_words': _words(p.get('end_words'), 'end_words')})
    set_last_preset(root, name)
    return name


# ---------- template ----------
def template_text():
    w = max(len(c) for c, _ in script.CODES) + 2
    head = ['# SCRIPT CODES - put them in your script where it should happen']
    head += ['# %s%s' % (c.ljust(w), what) for c, what in script.CODES]
    head += ['# Plain words work too. Anything unclear comes back as a question.',
             '# Lines starting with # are ignored.', '']
    return '\n'.join(head + SAMPLE) + '\n'


# ---------- page ----------
def _folder_line(key, before='', after=''):
    return '<div class=f data-folder=%s>%s%s%s</div>' % (key, E(before), E(FOLDER[key]), E(after))


def _select(el_id, files):
    return '<select id=%s><option value="">none</option>%s</select>' % (
        el_id, ''.join('<option value="%s">%s</option>' % (E(f), E(f)) for f in files))


def _json(obj):
    return json.dumps(obj).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


def _help():
    rows = []
    for f in FOLDERS:
        rows.append('<div>%s <b>%s</b> → %s%s</div>' % (
            E(f['icon']), E(f['label']), E(f['path']),
            ' <span class=dim>(%s)</span>' % E(f['note']) if f['note'] else ''))
    opts = ''.join('<div><b>%s</b> — %s</div>' % (E(a), E(b)) for a, b in OPTION_HELP)
    return ('<div id=help class=pop><div class=ph>Where things go</div>%s<div class=dim>%s</div><br>'
            '<div class=ph>What the options do</div>%s'
            '<div class=c><button data-close=help>Close</button></div></div><!--/help-->') % (
        ''.join(rows), E(FREE_NOTE), opts)


def _codes():
    rows = ''.join('<div><code>%s</code> — %s</div>' % (E(c), E(w)) for c, w in script.CODES)
    return ('<div id=codes class=inl>%s<div class=dim>Plain words work too. Anything unclear comes back as a '
            'question.</div><div class=c><button data-close=codes>Close</button></div></div><!--/codes-->') % rows


YTCLI = editorconf.WORK + '/tools/youtube/ytcli.py'
CHAT_HOWTO = ('How: through the ops connector (run_command), python3 %s --help lists the commands; start with show <slug> '
              '(word numbers), then notes / add / set / drop / continue / preview; render only when Ed says so.' % YTCLI)


def copy_text(slug):
    """📋 Copy for Claude: the project line plus a one-line how-to, so any chat knows what to do (I6)."""
    return 'YouTube project: %s\n%s' % (slug, CHAT_HOWTO)


def _editor_link(slug, app):
    """The ✏️ Open editor link (same origin as the app page, so relative); only in the YouTube app."""
    if not app:
        return ''
    return ' <a class=ed href="/edit?slug=%s">✏️ Open editor</a>' % E(urllib.parse.quote(slug, safe=''))


def _note_asks(p, app=False):
    """The card line for notes Claude asked about and Ed has not answered (counted from edit.json when the page is made)."""
    n = p.get('note_asks') or 0
    if not n:
        return ''
    text = '❓ %d note%s %s your answer' % (n, '' if n == 1 else 's', 'needs' if n == 1 else 'need')
    if app:
        return '<div class=noteasks><a href="/edit?slug=%s">%s</a></div>' % (E(urllib.parse.quote(p['slug'], safe='')), E(text))
    return '<div class=noteasks>%s</div>' % E(text)


def _paused(items, app=False):
    if not items:
        rows = '<div class=dim>Nothing is waiting for you.</div>'
    else:
        rows = ''.join(
            '<div class=pz><div><b>%s</b> <span class=dim>%s</span></div><div>⏸ Waiting for you in Claude</div>'
            '<div class=btns><button class=copy data-copy="%s">📋 Copy for Claude</button>'
            '<button class=cont data-slug="%s">▶ Continue without me</button>%s%s</div>%s</div>' % (
                E(p['title']), E(p['source']), E(copy_text(p['slug'])).replace('\n', '&#10;'), E(p['slug']),
                ' <button class=retry data-slug="%s">↻ Retry</button>' % E(p['slug']) if p['state'] == 'needs you' else '',
                _editor_link(p['slug'], app), _note_asks(p, app))
            for p in items)
    return '<div id=paused class=card><h3>Waiting for you</h3>%s</div><!--/paused-->' % rows


def _newrec(items, copying=()):
    if items:
        opts = ''.join('<label class=rec><input type=checkbox data-slug="%s"><span class=ord></span>%s</label>' % (
            E(p['slug']), E('%s (%s)' % (p['title'], ('%d clips' % len(p['clips'])) if p['clips'] else p['source'])))
            for p in items)
        body = ('<div class=dim>Tap the recordings in the order you want them joined. One tap = one recording.</div>'
                '<div id=recs>%s</div>'
                '<div class=row><span>Title</span><input type=text id=title maxlength=%d></div>') % (opts, TITLE_MAX)
    else:
        body = ('<div class=dim>Nothing new in videos/in/youtube. Drop a recording there; it shows here about a '
                'minute after it has finished copying.</div>')
    body += ''.join('<div class=dim>Still copying: %s (shows here a minute after it stops changing)</div>'
                    % E(p['title']) for p in copying)
    return ('<div id=newrec class=card><h3>Recording</h3>%s%s</div><!--/newrec-->' % (
        _folder_line('recordings', 'New recordings come from '), body))


def _others(items, app=False):
    if not items:
        return ''
    rows = ''.join('<div><b>%s</b> <span class=dim>— %s</span>%s%s%s</div>' % (
        E(p['title']), E(p['state'] or '?'),
        ' <button class=retry data-slug="%s">↻ Retry</button>' % E(p['slug']) if p['state'] == 'needs you' else '',
        _editor_link(p['slug'], app), _note_asks(p, app))
        for p in items)
    return '<div class=card><h3>Your other YouTube videos</h3>%s</div>' % rows


def _tick(k, label, extra=''):
    return '<label class=t><input type=checkbox id=o_%s class=tick data-k=%s%s> %s</label>' % (k, k, extra, E(label))


def _quick_card(names, app):
    if not app:
        return ''
    if not names:
        return ('<div id=quick class=card><h3>✂️ Quick edit</h3><div class=dim>No recordings in videos/in/youtube yet.</div></div>')
    return ('<div id=quick class=card style="border-color:#06c"><h3>✂️ Quick edit</h3><div class=row><span>Video</span><select id=q_name>%s</select></div>'
            '<label class=t><input type=checkbox id=q_words> Write out the words + hearing-impaired subtitles</label>'
            '<div class=btns><button id=q_go>✂️ Quick edit</button></div><div class=dim>Opens the editor with nothing switched on: no preset, intro, '
            'clean-up or colour change; only what you do yourself. Without the tick it opens at once and you cut with Start and Stop. With it, the '
            'words are written out first (this takes a while), you can cut by them, and Render saves subtitles beside the video.'
            '</div></div>') % ''.join('<option value="%s">%s</option>' % (E(n), E(n)) for n in names)


def page(projs, known_presets, last, libs, app=False, recs=()):
    """app: served as the YouTube app (its own Tailscale name): links its manifest, icon and service worker."""
    new = [p for p in projs if p['state'] == 'new' and not p.get('copying')]
    copying = [p for p in projs if p['state'] == 'new' and p.get('copying')]
    paused = [p for p in projs if p.get('eff', p['state']) == 'waiting']      # also a waiting one whose notes pass failed
    others = [p for p in projs if p not in paused and p['state'] not in ('new', 'waiting', 'merged')]
    data = {'presets': known_presets, 'last': last if last in known_presets else None,
            'defaults': OPTION_DEFAULTS, 'recs': {p['slug']: {'title': p['title'], 'source': p['source']} for p in new}}
    pre = ''.join('<option%s value="%s">%s</option>' % (' selected' if n == data['last'] else '', E(n), E(n))
                  for n in sorted(known_presets, key=str.lower))
    ticks = dict(TICKS)
    segs = ''.join('<div class=row><span>%s</span><span class=seg data-k=%s>%s</span></div>%s' % (
        E(label), k, ''.join('<button data-v=%s>%s</button>' % (v, v.capitalize()) for v in MEDIA),
        _folder_line(k, 'mine = ')) for k, label in MEDIA_ROWS)
    with open(os.path.join(HERE, 'prerun.js'), encoding='utf-8') as f:
        js = f.read()
    return PAGE % {
        'quick': _quick_card(recs, app), 'help': _help(), 'paused': _paused(paused, app), 'newrec': _newrec(new, copying), 'others': _others(others, app),
        'presets': pre, 'lucky': _tick('lucky', ticks['lucky']),
        'trim': _tick('trim_ends', ticks['trim_ends'] + ' (chat before the start, dead air after goodbye)'),
        'clean': ''.join(_tick(k, ticks[k]) for k in ('cut_silence', 'cut_fillers', 'mute_sniffs', 'look', 'captions')),
        'segs': segs, 'photos': _folder_line('photos', 'pictures for [image …] codes: '),
        'stickers': _folder_line('stickers', 'stickers and logos: '),
        'intro_f': _folder_line('intro', 'from '), 'outro_f': _folder_line('outro', 'from '),
        'intro': _select('intro', libs.get('intro', [])), 'outro': _select('outro', libs.get('outro', [])),
        'green': _tick('green', 'Green screen in this recording'),
        'bg_f': _folder_line('backgrounds', 'backgrounds from '),
        'scriptfile': '<div class=row><span>Script file</span>%s</div>%s' % (
            _select('scriptfile', libs.get('scripts', [])), _folder_line('scripts', 'from ', ' (a script typed below wins)')),
        'bg': _select('green_bg', libs.get('backgrounds', [])),
        'codes': _codes(), 'words_max': WORDS_MAX, 'data': _json(data), 'js': js,
        'go_off': '' if new else ' disabled', 'app_head': APP_HEAD if app else '', 'app_sw': APP_SW if app else ''}


APP_HEAD = ('<link rel="manifest" href="/manifest.json"><meta name="theme-color" content="#14161a">'
            '<link rel="icon" href="/yt-icon-192.png">')
APP_SW = "<script>if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js');</script>"
PAGE = '''<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Start a YouTube edit</title>%(app_head)s<style>
html,body{touch-action:pan-y}
body{margin:0;background:#000;color:#eee;font:16px sans-serif}
#tt{font-size:22px;font-weight:bold;color:#0ff;padding:12px 110px 0 10px;text-align:center}
#helpbtn{position:absolute;top:8px;right:8px;font-size:16px;padding:8px 12px}
#hl{padding:4px 12px 10px;color:#ccc;font-size:15px;text-align:center}
.card{max-width:640px;margin:10px auto;background:#111;border:1px solid #333;border-radius:8px;padding:10px 12px}
h3{margin:4px 0 8px;font-size:16px;color:#fc0}
label.t{display:flex;align-items:center;gap:12px;margin:4px 0;min-height:40px}
input[type=checkbox]{transform:scale(1.5);margin:0 4px}
select,input[type=text],textarea{font-size:16px;background:#222;color:#eee;border:1px solid #555;border-radius:4px;padding:6px;max-width:100%%}
select{min-height:40px}
textarea{width:97%%;height:130px}
.row{display:flex;align-items:center;gap:8px;margin:7px 0;flex-wrap:wrap}.row>span:first-child{width:90px;color:#bbb}
.row select,.row input[type=text]{flex:1}
.rec{display:flex;gap:10px;align-items:center;padding:10px 0;min-height:44px;border-bottom:1px solid #333;-webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}.rec input{width:26px;height:26px;margin:0}.ord{display:inline-flex;min-width:28px;height:28px;border-radius:14px;background:#fc0;color:#000;font-weight:700;align-items:center;justify-content:center}.ord:empty{background:transparent}
.seg button{font-size:15px;padding:9px 12px;margin:0;border:1px solid #555;background:#222;color:#eee}.seg button.on{background:#fc0;color:#000}
.sub{margin-left:38px;display:none}.sub.on{display:block}
button{-webkit-user-select:none;user-select:none;-webkit-touch-callout:none;-webkit-tap-highlight-color:transparent;touch-action:manipulation}
button{font-size:15px;padding:8px 12px;margin:3px;min-height:40px}
.btns{display:flex;flex-wrap:wrap}
#go{display:block;margin:20px auto 10px;font-size:20px;padding:12px 48px;background:#060;color:#fff;border:0;border-radius:6px}
#go:disabled{background:#333;color:#888}
#msg{text-align:center;min-height:24px;margin-bottom:40px;padding:0 10px}
.f{color:#8a8;font-size:13px;margin:-2px 0 6px 98px}
.dim{color:#999;font-size:13px}
.pop{display:none;position:fixed;left:4%%;right:4%%;top:5%%;max-width:560px;margin:0 auto;background:#1a1a1a;border:2px solid #06c;border-radius:10px;padding:12px 14px;z-index:20;max-height:86vh;overflow:auto;font-size:15px;touch-action:pan-y}
.inl{display:none;background:#1a1a1a;border:1px solid #06c;border-radius:8px;padding:8px 10px;margin:6px 0;font-size:14px}
.pop.on,.inl.on{display:block}
.ph{font-weight:bold;color:#0ff;margin-bottom:6px}
code{color:#fc0}
.c{text-align:center;margin-top:8px}
.pz{border-top:1px solid #333;padding:6px 0}
a{color:#8cf}
</style></head><body>
<button id=helpbtn data-open=help>❓ Help</button>
<div id=tt>START A YOUTUBE EDIT</div>
%(help)s
<div id=hl>Pick a preset, change anything for this video, then Go. Or just tell Claude "start it with &lt;preset&gt;".</div>
%(quick)s
%(paused)s
%(newrec)s
<div class=card><h3>Preset</h3>
<div class=row><select id=preset><option value="">(none: the usual defaults)</option>%(presets)s</select></div>
<div class=btns><button id=p_update>Update this preset</button><button id=p_new>Save as new preset</button><button id=p_del>🗑 Delete preset</button></div>
<div class=dim>Changes below only affect this video until you tap one of these.</div></div>
<div class=card style="border-color:#0a0">%(lucky)s<div class=dim style="margin-left:38px">On: no pause — Claude does everything below and makes the full video by itself. Off: it stops and waits for you in Claude after the transcript.</div></div>
<div class=card><h3>Clean-up</h3>%(trim)s
<div class=sub id=trims><div class=row><span>Start words</span><input type=text id=start_words maxlength=%(words_max)d placeholder="welcome … to the show"></div>
<div class=row><span>End words</span><input type=text id=end_words maxlength=%(words_max)d placeholder="bye"></div></div>
%(clean)s</div>
<div class=card><h3>Media — Claude picks by what you're saying</h3>%(segs)s
<div class=dim>Free = no-credit clips only, saved into a free/ folder inside the same library folder. Both = yours first.</div>
%(photos)s%(stickers)s
%(intro_f)s<div class=row><span>Intro</span>%(intro)s</div>
%(outro_f)s<div class=row><span>Outro</span>%(outro)s</div></div>
<div class=card><h3>Green screen</h3>%(green)s%(bg_f)s
<div class=sub id=gss><div class=row><span>Background</span>%(bg)s</div></div></div>
<div class=card><h3>Notes for Claude (optional)</h3>
<div class=dim>Anything Claude should know for this video: the order of the files, what to keep or skip, who is speaking.</div>
<textarea id=notes placeholder="e.g. Part 2 comes first. Cut the long pause near the start. The man on the left is a guest."></textarea></div>
<div class=card><h3>Teleprompter script (optional) <button data-open=codes>❓ Codes</button> <a href="/yt/script-template.txt" download="script-template.txt">⬇ Template</a></h3>
%(codes)s
%(scriptfile)s<textarea id=script placeholder="Paste your script. Put codes where things happen, e.g.  Look here to my right [image a, right] show me the money"></textarea></div>
<button id=go%(go_off)s>Go</button><div id=msg></div>
%(others)s
<script id=data type="application/json">%(data)s</script>
<script>%(js)s</script>%(app_sw)s</body></html>
'''
