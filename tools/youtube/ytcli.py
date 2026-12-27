#!/usr/bin/env python3
"""YouTube editor from the chat: what Claude runs when Ed talks about his videos.

  ytcli.py list                       YouTube projects: slug, title, state (tab separated; waiting first)
  ytcli.py show <slug>                options, then the transcript lines with every word's index, then items, the editor link, open notes
  ytcli.py start <file> [--preset P] [--title T] [--script-file F]
                                      start a recording in videos/in/youtube (one file; folders of clips: later);
                                      without --preset the last used preset, else the usual defaults
  ytcli.py add <slug> <kind> <start_word> <end_word> [json params]
                                      an item from Ed's chat (by "ed", source "ed"; later passes keep it)
  ytcli.py notes <slug> <text>        add a line to edit.json chat_notes (read by the yt_codes step)
  ytcli.py continue <slug>            after the chat: codes, media, first pass, preview (yt_continue)
  ytcli.py set <slug> <item#> [json params] [--start-word N [--end-word N]] [--file F]
                                      Ed's answer for item N (1-based, as `show` numbers them): params are
                                      merged in, words move the item (picked times go), --file is a file
                                      under videos/library; the item becomes ok and Ed's (by "ed": final)
  ytcli.py drop <slug> <item#>        Ed deletes item N (recorded in edit.json deleted: never re-added)
  ytcli.py cover <slug> [--file F | --time T | --none]
                                      the cover image (cover art in the mp4, and a jpg beside it, made by the full render):
                                      --file a picture anywhere in videos (library/photos/a.png), it need not be in the video;
                                      --time a frame at that moment of the recording (seconds or m:ss); --none takes it off;
                                      nothing: says what is set
  ytcli.py preview <slug>             a fresh preview after set / drop (no render)
  ytcli.py process <slug>             the notes pass: Claude reads Ed's new notes in the editor, changes the edit, answers on each
                                      (refused when no note is new for Claude, or while a job runs). Same as the editor's Process notes.
  ytcli.py retry <slug>               a job that stopped ("needs you") runs again from where it stopped
  ytcli.py render <slug>              the full render: ONLY when Ed said so in chat; refused while items ask

Paths: --root (default $JOB_WORK/projects, else the live projects root), --drop (steps.YT_IN),
--library (steps.LIB_HOST). Exit 0 on success; 1 with the reason on stderr.
"""
import argparse
import json
import os
import sys
import time
import urllib.parse

if __package__ in (None, ''):   # run as a script: import as the youtube package, never by bare names
    _tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path[0] = _tools
    sys.path.insert(1, os.path.join(_tools, 'marker'))
    from youtube import cover, edit, mediarules, notes_pass, plan, prerun, presets, steps, watch_in, ytjobs   # noqa: E402
else:
    from . import cover, edit, mediarules, notes_pass, plan, prerun, presets, steps, watch_in, ytjobs

import editorconf   # noqa: E402
import projects   # noqa: E402  (tools/marker, on the path through ytjobs)

SETTLE = 10          # s between the two looks at a recording the watcher has not listed yet
SLEEP = time.sleep
LIVE_ROOT = editorconf.WORK + '/projects'
STATE_ORDER = {'waiting': 0, 'needs you': 1, 'ready': 2, 'new': 3}


def default_root():
    work = os.environ.get('JOB_WORK')
    return os.path.join(work, 'projects') if work else LIVE_ROOT


def _mmss(t):
    t = int(t or 0)
    return '%d:%02d' % (t // 60, t % 60)


EDITOR_BASE = editorconf.base_url(8794)


def editor_url(slug):
    base = (os.environ.get('YT_EDITOR_BASE') or EDITOR_BASE).rstrip('/')
    return '%s/edit?slug=%s' % (base, urllib.parse.quote(slug, safe=''))


def _open_notes(ed, out):
    """Every note, marked [new] (Claude has not read it: also one Ed never sent), [needs you] (Claude asked or could
    not, Ed has not answered; its reply on the next line) or [done]."""
    items = ed.get('items') or []
    ids = {it.get('id'): k for k, it in enumerate(items, 1) if isinstance(it, dict) and it.get('id')}
    for n in ed.get('notes') or []:
        if not isinstance(n, dict):
            continue
        t = n.get('t')
        thread = [x for x in (n.get('thread') or []) if isinstance(x, dict)]
        last = str(thread[-1].get('text', '')).replace('\n', ' ') if thread else ''
        on = ' on item %d' % ids[n['target']] if n.get('target') in ids else ''
        st = notes_pass.note_state(n)
        out.write('[%s] note %s at %s%s: %s\n' % ('new' if st == 'open' else st, n.get('id'),
                                                 _mmss(t if isinstance(t, (int, float)) else 0), on, last))
        if st == 'needs you':
            out.write('  Claude: %s\n' % str(n.get('reply')).replace('\n', ' '))


def cmd_list(a, out):
    rows = prerun.yt_projects(a.root)
    rows.sort(key=lambda p: (STATE_ORDER.get(p['state'], 9), p['title'].lower()))
    for p in rows:
        out.write('%s\t%s\t%s\n' % (p['slug'], p['title'], p['state']))
    if not rows:
        out.write('no YouTube projects\n')


def cmd_show(a, out):
    ed = edit.load(a.root, a.slug)
    P = projects.load(a.root, a.slug)
    job = P.get('job') or {}
    out.write('%s  (%s)  state: %s\n' % (ed.get('title'), a.slug, job.get('state')))
    out.write('source: %s%s\n' % (ed.get('source'), ('  clips: %s' % ', '.join(ed['clips'])) if ed.get('clips') else ''))
    for n in job.get('needs') or []:
        out.write('needs: %s\n' % n)
    out.write('options: %s\n' % json.dumps(steps.options(ed), sort_keys=True))
    words = ed.get('words') or []
    if words and words[0].get('blank'):
        out.write('transcript: none (quick edit); word N is just second N of the recording: use exact times\n')
    else:
        out.write('transcript (index:word):\n')
    for ln in ed.get('lines') or []:
        w0, w1 = ln.get('w0'), ln.get('w1')
        if isinstance(w0, int) and isinstance(w1, int):
            text = ' '.join('%d:%s' % (i, words[i].get('w', '').strip()) for i in range(w0, min(w1, len(words) - 1) + 1))
        else:
            text = ln.get('text', '')
        out.write('#%s %s  %s\n' % (ln.get('n'), _mmss(ln.get('start')), text))
    out.write('cover image: %s\n' % _cover_text(ed))
    items = ed.get('items') or []
    if items:
        out.write('items:\n')
    for k, it in enumerate(items, 1):
        out.write('%d. %s words %s-%s by %s %s%s\n' % (
            k, it.get('kind'), it.get('start_word'), it.get('end_word'), it.get('by'),
            json.dumps(it.get('params') or {}, sort_keys=True),
            '  ASK: %s' % it.get('question', '') if it.get('status') == 'ask' else ''))
    out.write('editor: %s\n' % editor_url(a.slug))
    _open_notes(ed, out)
    if ed.get('chat_notes'):
        out.write('chat notes:\n%s\n' % ed['chat_notes'])


def cmd_start(a, out):
    name = a.file.rstrip('/')
    drop = os.path.realpath(a.drop)
    if os.path.isabs(name):   # a full path inside the drop folder is fine too
        rel = os.path.relpath(os.path.realpath(name), drop)
        if rel.startswith('..') or '/' in rel:
            raise ValueError('%s is not in %s' % (a.file, a.drop))
        name = rel
    state = os.path.join(a.root, 'yt_drop_state.json')
    sig = watch_in.signature(a.drop, name)
    if not sig:
        raise ValueError('no recording %r in %s' % (name, a.drop))
    if not watch_in.listed_stable(state, a.drop, name):
        # not listed by the watcher (or changed since): size + mtime of every clip must hold still
        SLEEP(SETTLE)
        if watch_in.signature(a.drop, name) != sig:
            raise ValueError('%s is still copying (it changed in the last %d s); try again in a minute'
                             % (name, SETTLE))
    known = presets.load(a.root)
    pname = a.preset if a.preset is not None else prerun.last_preset(a.root)
    if pname is not None and pname not in known:
        if a.preset is not None:
            raise ValueError('no preset %r (have: %s)' % (pname, ', '.join(sorted(known)) or 'none'))
        pname = None
    libs = prerun.library(a.library)
    opts = prerun.check_trim(prerun.preset_options(known[pname], libs) if pname else prerun.base_options())
    text = None
    if a.script_file:
        with open(a.script_file, encoding='utf-8') as f:
            text = f.read()
        if len(text) > prerun.SCRIPT_MAX:
            raise ValueError('script too long')
        text = text if text.strip() else None
    slug = watch_in.claim(a.drop, a.root, state, name)
    title = (a.title or '').strip() or projects.load(a.root, slug).get('title') or name
    if len(title) > prerun.TITLE_MAX:
        raise ValueError('title too long')
    ytjobs.start(a.root, slug, title, text, opts)
    if pname:
        prerun.set_last_preset(a.root, pname)
    out.write('started %s with %s: %s\n' % (title, 'preset %s' % pname if pname else 'the usual defaults', slug))


def cmd_add(a, out):
    params = {}
    if a.params is not None:
        params = json.loads(a.params)
        if not isinstance(params, dict):
            raise ValueError('params must be a JSON object')
    if a.kind not in edit.KINDS:
        raise ValueError('kind must be one of %s' % ', '.join(edit.KINDS))
    s, e = int(a.start_word), int(a.end_word)

    def fn(ed):
        n = len(ed.get('words') or [])
        if not 0 <= s <= e < n:
            raise ValueError('words %d-%d: the transcript has words 0-%d' % (s, e, n - 1))
        return edit.add_item(ed, a.kind, s, e, params=params, by='ed', source='ed')
    it = steps.update(a.root, a.slug, fn)
    if it is None:
        raise ValueError('Ed deleted a %s on these words before; not added again' % a.kind)
    out.write('added %s %s words %d-%d\n' % (it['id'], a.kind, s, e))


def cmd_notes(a, out):
    def fn(ed):
        old = ed.get('chat_notes') if isinstance(ed.get('chat_notes'), str) else ''
        ed['chat_notes'] = (old + '\n' + a.text).strip('\n') if old else a.text
    steps.update(a.root, a.slug, fn)
    out.write('noted\n')


def cmd_process(a, out):
    out.write('queued %s\n' % ytjobs.queue_notes(a.root, a.slug))


def cmd_continue(a, out):
    out.write('queued %s\n' % ytjobs.queue_continue(a.root, a.slug))


def _nth(ed, n):
    items = ed.get('items') or []
    if not 1 <= n <= len(items):
        raise ValueError('no item %d (items 1-%d; see ytcli show)' % (n, len(items)))
    return items[n - 1]


def _library_file(f, library):
    """f as a videos/library-relative path when it is a file in a library folder, else ValueError."""
    c = plan.media_path(f.strip()) if isinstance(f, str) and f.strip() else None
    if not c or not os.path.isfile(os.path.join(library, c[len(plan.LIBRARY) + 1:])):
        raise ValueError('%s is not a file in videos/library (%s)' % (f, ', '.join(plan.LIB_DIRS)))
    return c[len(plan.LIBRARY) + 1:]


def cmd_set(a, out):
    params = {}
    if a.params is not None:
        params = json.loads(a.params)
        if not isinstance(params, dict):
            raise ValueError('params must be a JSON object')
    if a.file is not None:
        params['file'] = _library_file(a.file, a.library)
    if a.end_word is not None and a.start_word is None:
        raise ValueError('--end-word needs --start-word')
    if not params and a.start_word is None:
        raise ValueError('nothing to set: give json params, --start-word / --end-word or --file')
    n = int(a.item)

    def fn(ed):
        it = _nth(ed, n)
        p = dict(it.get('params') or {})
        if a.start_word is not None:
            s = int(a.start_word)
            e = int(a.end_word) if a.end_word is not None else s
            nw = len(ed.get('words') or [])
            if not 0 <= s <= e < nw:
                raise ValueError('words %d-%d: the transcript has words 0-%d' % (s, e, nw - 1))
            it['start_word'], it['end_word'] = s, e
            p.pop('t0', None)
            p.pop('t1', None)
        p.update(params)
        it['params'] = p
        it.update(status='ok', question='', by='ed')
        gid = None
        if isinstance(it.get('pick'), dict):      # an open gallery is never applied over Ed's chat answer
            gid = it['pick'].get('gallery')
            it['pick'] = dict(it['pick'], applied=True)
        return dict(it), gid
    it, gid = steps.update(a.root, a.slug, fn)
    ytjobs.drop_pick_lines(a.root, a.slug, [gid])
    out.write('item %d (%s) set: words %s-%s %s; run ytcli preview %s to see it\n' % (
        n, it.get('kind'), it.get('start_word'), it.get('end_word'), json.dumps(it['params'], sort_keys=True),
        a.slug))


def cmd_drop(a, out):
    n = int(a.item)

    def fn(ed):
        it = _nth(ed, n)
        ed['items'] = [x for x in ed['items'] if x is not it]
        ed.setdefault('deleted', []).append({k: it.get(k) for k in ('kind', 'start_word', 'end_word')}
                                            | {'params': dict(it.get('params') or {})})
        return it
    it = steps.update(a.root, a.slug, fn)
    out.write('dropped item %d (%s); later items move up one; run ytcli preview %s to see it\n'
              % (n, it.get('kind'), a.slug))


def _cover_text(ed):
    c = ed.get('cover')
    if not isinstance(c, dict):
        return 'none'
    return c['file'] if 'file' in c else 'the frame at %s of the recording' % _mmss(c.get('t'))


def _seconds(v):
    """"75", "75.5", "1:15" or "0:01:15" -> seconds."""
    try:
        parts = [float(x) for x in str(v).strip().split(':')]
        if not 1 <= len(parts) <= 3 or any(p < 0 for p in parts):
            raise ValueError
    except ValueError:
        raise ValueError('time must be seconds or m:ss, not %r' % (v,))
    t = 0.0
    for p in parts:
        t = t * 60 + p
    return t


def _picture_file(f, library):
    """A picture anywhere in the videos folder (not only the library) -> its container path, else ValueError."""
    f = f.strip()
    if f.startswith('library/'):
        f = '/videos/' + f
    c = plan.item_path(f)
    videos = os.path.dirname(library.rstrip('/'))
    host = None if not c else library.rstrip('/') + c[len(plan.LIBRARY):] if c.startswith(plan.LIBRARY + '/') else videos + c[len('/videos'):]
    if not host or mediarules.kind_of(c) != 'picture' or not os.path.isfile(host):
        raise ValueError('%s is not a picture in the videos folder' % f)
    if not os.path.realpath(host).startswith((os.path.realpath(videos) + os.sep, os.path.realpath(library) + os.sep)):
        raise ValueError('%s is not a picture in the videos folder' % f)
    if mediarules.unlicensed_free(os.path.realpath(host), c.split('/')[2:]):
        raise ValueError('%s has no licence record' % f)
    return c


def cmd_cover(a, out):
    given = [a.file is not None, a.time is not None, bool(a.none)]
    if sum(given) > 1:
        raise ValueError('give only one of a file, a time or none')
    if not any(given):
        out.write('cover image: %s\n' % _cover_text(edit.load(a.root, a.slug)))
        return
    v = {'file': a.file} if a.file is not None else {'t': _seconds(a.time)} if a.time is not None else None

    def fn(ed):
        cover.put(ed, cover.value(v, steps.duration(ed), lambda f: _picture_file(f, a.library)))
        return _cover_text(ed)
    out.write('cover image: %s; the next full render puts it in the video\n' % steps.update(a.root, a.slug, fn)
              if v else 'cover image: %s\n' % steps.update(a.root, a.slug, fn))


def cmd_preview(a, out):
    out.write('queued %s\n' % ytjobs.queue_preview(a.root, a.slug))


def cmd_retry(a, out):
    out.write('queued %s\n' % ytjobs.retry(a.root, a.slug))


def cmd_render(a, out):
    out.write('queued %s\n' % ytjobs.queue_render(a.root, a.slug))


def parser():
    ap = argparse.ArgumentParser(prog='ytcli.py', description=__doc__.splitlines()[0])
    ap.add_argument('--root', default=None)
    ap.add_argument('--drop', default=None)
    ap.add_argument('--library', default=None)
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list').set_defaults(fn=cmd_list)
    p = sub.add_parser('show'); p.add_argument('slug'); p.set_defaults(fn=cmd_show)
    p = sub.add_parser('start'); p.add_argument('file'); p.add_argument('--preset')
    p.add_argument('--title'); p.add_argument('--script-file'); p.set_defaults(fn=cmd_start)
    p = sub.add_parser('add')
    for n in ('slug', 'kind', 'start_word', 'end_word'):
        p.add_argument(n)
    p.add_argument('params', nargs='?'); p.set_defaults(fn=cmd_add)
    p = sub.add_parser('notes'); p.add_argument('slug'); p.add_argument('text'); p.set_defaults(fn=cmd_notes)
    p = sub.add_parser('continue'); p.add_argument('slug'); p.set_defaults(fn=cmd_continue)
    p = sub.add_parser('set'); p.add_argument('slug'); p.add_argument('item'); p.add_argument('params', nargs='?')
    p.add_argument('--start-word'); p.add_argument('--end-word'); p.add_argument('--file'); p.set_defaults(fn=cmd_set)
    p = sub.add_parser('drop'); p.add_argument('slug'); p.add_argument('item'); p.set_defaults(fn=cmd_drop)
    p = sub.add_parser('cover'); p.add_argument('slug'); p.add_argument('--file'); p.add_argument('--time')
    p.add_argument('--none', action='store_true'); p.set_defaults(fn=cmd_cover)
    p = sub.add_parser('preview'); p.add_argument('slug'); p.set_defaults(fn=cmd_preview)
    p = sub.add_parser('process'); p.add_argument('slug'); p.set_defaults(fn=cmd_process)
    p = sub.add_parser('retry'); p.add_argument('slug'); p.set_defaults(fn=cmd_retry)
    p = sub.add_parser('render'); p.add_argument('slug'); p.set_defaults(fn=cmd_render)
    return ap


def main(argv=None, out=None, err=None):
    out, err = out or sys.stdout, err or sys.stderr
    a = parser().parse_args(argv)
    a.root = a.root or default_root()
    a.drop = a.drop or steps.YT_IN
    a.library = a.library or steps.LIB_HOST
    try:
        a.fn(a, out)
    except ytjobs.JobRefused as e:
        err.write('refused: %s\n' % e)
        return 1
    except (ValueError, OSError) as e:      # json errors are ValueErrors too
        err.write('error: %s\n' % e)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
