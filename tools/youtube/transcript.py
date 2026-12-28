"""Hearing-impaired style transcript: subtitle lines from word times. Pure functions."""

MAX_ROW = 42
MAX_ROWS = 2
BREAK_GAP = 0.7       # silence between words that starts a new line
NO_SPEECH_MIN = 2.0   # speech-free spans at least this long get a [no speech] line
SENTENCE_END = ('.', '!', '?', '."', '?"', '!"', '.)', '…')


def _rows(texts):
    """Greedy wrap into rows <= MAX_ROW; returns the list of rows or None if > MAX_ROWS."""
    rows, cur = [], ''
    for t in texts:
        if not cur:
            cur = t
        elif len(cur) + 1 + len(t) <= MAX_ROW:
            cur += ' ' + t
        else:
            rows.append(cur); cur = t
    rows.append(cur)
    return rows if len(rows) <= MAX_ROWS else None


def _line(words, w0, w1, end):
    rows = _rows([words[i]['w'].strip() for i in range(w0, w1 + 1)])
    return {'start': words[w0]['t0'], 'end': end, 'text': '\n'.join(rows), 'w0': w0, 'w1': w1}


def _less(a, b, taken):
    """a..b without the taken spans -> [(a, b)]"""
    out = []
    for x, y in sorted(taken):
        if y <= a or x >= b:
            continue
        if x > a:
            out.append((a, x))
        a = max(a, y)
    return out + [(a, b)] if b > a else out


def lines(words, gaps, sounds=()):
    """words: [{"w","t0","t1","p"}] sorted by t0; gaps: speech-free spans [[a,b]]; sounds: [{"label","start","end"}] between
    the words (youtube.sounds.free), each a line of its own ("[laughter]"); the rest of a gap stays [no speech].
    Returns [{"n","start","end","text","w0","w1"}], n 1-based, w0/w1 inclusive (None for [no speech] and sounds)."""
    heard = [(s['start'], s['end']) for s in sounds or ()]
    quiet = [(a, b) for g in gaps or [] for a, b in _less(g[0], g[1], heard) if b - a >= NO_SPEECH_MIN]
    stops = quiet + heard
    # a word stretched over a sound ends where the sound starts
    ends = [min([w['t1']] + [a for a, _ in heard if w['t0'] < a < w['t1']]) for w in words]
    out = []
    i, n = 0, len(words)
    while i < n:
        j = i
        while j + 1 < n:
            cur, nxt = words[j], words[j + 1]
            if cur['w'].strip().endswith(SENTENCE_END):
                break
            if nxt['t0'] - ends[j] > BREAK_GAP:
                break
            if any(a < nxt['t0'] and b > ends[j] for a, b in stops):
                break
            if _rows([words[k]['w'].strip() for k in range(i, j + 2)]) is None:
                break
            j += 1
        out.append(_line(words, i, j, ends[j]))
        i = j + 1
    for a, b in quiet:
        out.append({'start': a, 'end': b, 'text': '[no speech]', 'w0': None, 'w1': None})
    for s in sounds or ():
        out.append({'start': s['start'], 'end': s['end'], 'text': '[%s]' % s['label'], 'w0': None, 'w1': None})
    out.sort(key=lambda l: (l['start'], l['end']))
    for k, l in enumerate(out, 1):
        l['n'] = k
    return [{'n': l['n'], 'start': l['start'], 'end': l['end'], 'text': l['text'],
             'w0': l['w0'], 'w1': l['w1']} for l in out]


def _ts(t):
    ms = int(round(max(t, 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return '%02d:%02d:%02d,%03d' % (h, m, s, ms)


def srt(lines):
    return ''.join('%d\n%s --> %s\n%s\n\n' % (l['n'], _ts(l['start']), _ts(l['end']), l['text'])
                   for l in lines).rstrip('\n') + ('\n' if lines else '')
