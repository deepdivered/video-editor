"""Teleprompter script: bracket codes, plain words, and alignment to the transcript.

Codes are free text inside brackets; this module does not interpret them (a later
Claude step does). Only `[/]` is structural: it closes the last open code.
"""
import re
from array import array

CODES = [
    ('[image NAME, left]', 'picture from photos/stickers: left / right / full'),
    ('[text "WORDS", lower third]', 'words on screen: lower third / top / left / right'),
    ('[broll SUBJECT, right]', 'a clip over you: a subject like sunrise or a file name; left / right / full'),
    ('[sound NAME]', 'a sound effect'),
    ('[music NAME]  [music stop]', 'start or stop music'),
    ('[cut] ... [/]', 'leave this part out'),
    ('[/]', 'ends the last open code'),
    (', 5s  , behind', 'after any code: how long (e.g. [image a, right, 5s]); behind = behind you on green screen'),
]

LOOKAHEAD = 8
ASK_TEXT = "couldn't find where you said this"
_CODE_RE = re.compile(r'\[([^\]]*)\]')
_LEN_RE = re.compile(r',\s*(\d+(?:\.\d+)?)\s*s\b', re.I)
_CONTRACTIONS = [("n't", ' not'), ("'m", ' am'), ("'re", ' are'), ("'s", ' is'),
                 ("'ve", ' have'), ("'ll", ' will'), ("'d", ' would')]


def _split(seg):
    return re.sub('[\u2014\u2013\u2026]', ' ', seg).split()


def parse(text):
    """-> (plain_words, [{"code", "after"[, "close"]}]). `#` lines are template comments."""
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith('#')]
    text = '\n'.join(lines)
    plain, codes, open_codes = [], [], []
    pos = 0
    for m in _CODE_RE.finditer(text):
        plain.extend(_split(text[pos:m.start()]))
        pos = m.end()
        inner = m.group(1).strip()
        if inner == '/':
            if open_codes:
                open_codes.pop()['close'] = len(plain)
            continue
        c = {'code': inner, 'after': len(plain)}
        codes.append(c)
        if (inner.split() or [''])[0].lower() not in ('sound', 'music'):
            open_codes.append(c)  # only span codes can be closed by [/]
    plain.extend(_split(text[pos:]))
    return plain, codes


def norm(word):
    s = word.lower().replace('’', "'").replace('‘', "'")
    for suf, rep in _CONTRACTIONS:
        if s.endswith(suf):
            s = s[:-len(suf)] + rep
            break
    s = ''.join(ch for ch in s if ch.isalnum() or ch == ' ')
    return ' '.join(s.split())


def _is_tag(w):
    w = w.strip()
    return len(w) > 1 and ((w[0] == '[' and w[-1] == ']') or (w[0] in '(*' and w[-1] in ')*'))


def _lis_pairs(pairs):
    """Longest strictly increasing (by j) subsequence of (i, j) pairs sorted by i."""
    import bisect
    tails, idx, prev = [], [], [-1] * len(pairs)
    for k, (_, j) in enumerate(pairs):
        p = bisect.bisect_left(tails, j)
        if p == len(tails):
            tails.append(j); idx.append(k)
        else:
            tails[p] = j; idx[p] = k
        prev[k] = idx[p - 1] if p else -1
    out, k = [], idx[-1] if idx else -1
    while k >= 0:
        out.append(pairs[k]); k = prev[k]
    return out[::-1]


def _lcs_dp(a, b, a0, a1, b0, b1, mapping):
    """Plain LCS table on a[a0:a1] x b[b0:b1]; walks from the end so the last take wins."""
    ra, rb = a[a0:a1][::-1], b[b0:b1][::-1]
    n, m = len(ra), len(rb)
    if not n or not m:
        return
    typ = 'H' if min(n, m) < 65535 else 'I'
    dp = [array(typ, bytes(array(typ).itemsize * (m + 1))) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row, nxt, ai = dp[i], dp[i + 1], ra[i]
        for j in range(m - 1, -1, -1):
            if ai and ai == rb[j]:
                row[j] = nxt[j + 1] + 1
            else:
                x, y = nxt[j], row[j + 1]
                row[j] = x if x > y else y
    i = j = 0
    while i < n and j < m:
        if ra[i] and ra[i] == rb[j] and dp[i][j] == dp[i + 1][j + 1] + 1:
            mapping[a1 - 1 - i] = b1 - 1 - j
            i += 1; j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1


DP_CELLS = 2_000_000  # gaps whose table would be bigger than this go through Hirschberg


def _lcs_row(a_seq, b_seq):
    """LCS(a_seq, b_seq[:j]) for j = 0..len(b_seq), by bit-parallel scoring (big ints)."""
    m = len(b_seq)
    masks = {}
    for j, w in enumerate(b_seq):
        if w:
            masks[w] = masks.get(w, 0) | (1 << j)
    full = (1 << m) - 1
    v = full
    for ch in a_seq:
        u = v & masks.get(ch, 0)
        v = ((v + u) | (v - u)) & full
    bits = format(v, 'b').zfill(m)[::-1]
    row, acc = [0], 0
    for c in bits:
        if c == '0':
            acc += 1
        row.append(acc)
    return row


def _lcs_range(a, b, a0, a1, b0, b1, mapping):
    """Exact LCS of a[a0:a1] x b[b0:b1]: plain table when small, else Hirschberg
    (linear space; ties split as late as possible so the last take wins)."""
    stack = [(a0, a1, b0, b1)]
    while stack:
        a0, a1, b0, b1 = stack.pop()
        n, m = a1 - a0, b1 - b0
        if n <= 0 or m <= 0:
            continue
        if n == 1 or n * m <= DP_CELLS:
            _lcs_dp(a, b, a0, a1, b0, b1, mapping)
            continue
        mid = a0 + n // 2
        f = _lcs_row(a[a0:mid], b[b0:b1])
        g = _lcs_row(a[mid:a1][::-1], b[b0:b1][::-1])
        best = max(range(m + 1), key=lambda j: (f[j] + g[m - j], j))
        stack.append((a0, mid, b0, b0 + best))
        stack.append((mid, a1, b0 + best, b1))


def align(plain_words, words):
    """Script index -> transcript index, longest common subsequence on normalized words.
    Sound tags never match; on ties the last take wins. Words unique to both a range of
    the script and of the transcript anchor it (patience-style); the gaps between anchors
    get an exact LCS, in linear space when large (Hirschberg)."""
    a = [norm(w) for w in plain_words]
    b = [('' if _is_tag(w['w']) else norm(w['w'])) for w in words]
    mapping = {}
    stack = [(0, len(a), 0, len(b))]
    while stack:
        a0, a1, b0, b1 = stack.pop()
        if a0 >= a1 or b0 >= b1:
            continue
        ca, cb = {}, {}
        for i in range(a0, a1):
            if a[i]:
                ca.setdefault(a[i], []).append(i)
        for j in range(b0, b1):
            if b[j]:
                cb.setdefault(b[j], []).append(j)
        pairs = sorted((v[0], cb[k][0]) for k, v in ca.items()
                       if len(v) == 1 and k in cb and len(cb[k]) == 1)
        anchors = _lis_pairs(pairs)
        if not anchors:
            _lcs_range(a, b, a0, a1, b0, b1, mapping)
            continue
        pi, pj = a0, b0
        for i, j in anchors:
            mapping[i] = j
            stack.append((pi, i, pj, j))
            pi, pj = i + 1, j + 1
        stack.append((pi, a1, pj, b1))
    return dict(sorted(mapping.items()))


def _sentence_end(words, start):
    for k in range(start, len(words)):
        if re.search(r'[.!?]["\')\]]*$', words[k]['w'].strip()):
            return k
    return len(words) - 1


def place(codes, mapping, words):
    out = []
    for c in codes:
        after = c['after']
        hi = min(after + LOOKAHEAD, c.get('close', after + LOOKAHEAD))
        sidx = next((k for k in range(after, hi) if k in mapping), None)
        if sidx is None:
            out.append({'code': c['code'], 'ask': ASK_TEXT})
            continue
        start = mapping[sidx]
        lm = _LEN_RE.search(c['code'])
        if 'close' in c:
            end = max(mapping[k] for k in mapping if sidx <= k < c['close'])
        elif lm:
            limit = words[start]['t0'] + float(lm.group(1))
            end = start
            while end + 1 < len(words) and words[end + 1]['t0'] < limit:
                end += 1
        else:
            end = _sentence_end(words, start)
        out.append({'code': c['code'], 'start_word': start, 'end_word': max(start, end)})
    return out


def spelling(plain_words, mapping, words):
    """Copy of words where matched ones take the script's spelling."""
    out = [dict(w) for w in words]
    for si, ti in mapping.items():
        out[ti]['w'] = plain_words[si]
    return out
