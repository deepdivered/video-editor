"""Trim the ends: find the show's start line and the last goodbye line; cut the chat before / after.

candidates() is pure text matching. items() turns the chosen lines into cut items pinned to words
(head cut: words 0 .. S-1, params t0 0.0, t1 = start line's first word t0 - 0.3 (not below 0); tail cut:
words L+1 .. last, or L..L when the goodbye line is the last line, params t0 = goodbye line's last word t1
+ 1.0, t1 null = end of video). An item's params t0/t1, when present, override the word-derived times.
If the end line is not after the start line, the head cut is kept and a "Where does it end?" ask item replaces the tail cut. `decide` is injected (Task 6 passes a
function that asks Claude with prompts/trim.md); it is only called when a side has 2+ candidates.
Each ask carries a frame pick (Ed picks the moment in a gallery, youtube.ask_gallery): over the
candidate lines Claude could not choose between, else the head / tail window; "side" start|end
(start pick -> cut 0..t, end pick -> cut t..end) and "no_lucky". Under lucky items() makes no asks at all
(Ed, Dec 18: lucky = never involve Ed): an undecided side takes its last candidate, an unfound side stays uncut.
"""
import re

from .script import norm

START_PAD = 0.3    # the head cut ends this many seconds before the start line's first word
END_PAD = 1.0      # the end cut begins this many seconds after the goodbye line's last word
_GOODBYE = re.compile(r'\b(bye|goodbye|see you|thanks for (coming|joining))\b')
Q_START = 'Where does the show start?'
Q_END = 'Where does it end?'


def _has_in_order(line_words, phrase):
    want = norm(phrase).split()
    if not want:
        return False
    it = iter(line_words)
    return all(any(w == x for w in it) for x in want)


def _norm_words(line):
    return norm(line['text'].replace('\n', ' ')).split()


def _head_tail(lines, head, tail):
    speech = [l for l in lines if l.get('w0') is not None]
    if not speech:
        return [], []
    total = lines[-1]['end']
    return ([l for l in speech if l['start'] < head],
            [l for l in speech if l['end'] > total - tail])


def candidates(lines, start_words, end_words, head=300, tail=300):
    """{"start": [line n...], "end": [line n...]}: head lines holding all start_words in order;
    tail lines with a goodbye (bye, goodbye, see you, thanks for coming|joining) or the end_words."""
    h, t = _head_tail(lines, head, tail)
    start = [l['n'] for l in h if start_words and _has_in_order(_norm_words(l), start_words)]
    end = []
    for l in t:
        text = ' '.join(_norm_words(l))
        if _GOODBYE.search(text) or (end_words and _has_in_order(text.split(), end_words)):
            end.append(l['n'])
    return {'start': start, 'end': end}


def _item(start_word, end_word, t0, t1):
    return {'kind': 'cut', 'start_word': start_word, 'end_word': end_word, 'params': {'t0': t0, 't1': t1},
            'status': 'ok', 'question': '', 'by': 'claude', 'source': 'trim'}


def _ask(word, question, pick=None):
    it = {'kind': 'cut', 'start_word': word, 'end_word': word, 'params': {},
          'status': 'ask', 'question': question, 'by': 'claude', 'source': 'trim'}
    if pick:
        it['pick'] = pick
    return it


def _pick(side, lines, cand_ns, t0, t1):
    by_n = {l['n']: l for l in lines}
    got = [by_n[n] for n in cand_ns if n in by_n]
    if len(got) > 1:
        t0, t1 = min(l['start'] for l in got), max(l['end'] for l in got)
    return {'type': 'frame', 't0': round(max(0.0, t0), 3), 't1': round(max(0.0, t1), 3), 'side': side,
            'no_lucky': True}


def items(lines, words, start_words, end_words, decide, head=300, tail=300, lucky=False, find=None):
    """Item dicts (for edit.add_item) for the start and end cuts, or an `ask` item per side Claude can't settle.
    decide(head_lines, tail_lines, cands) -> {"start": n|None, "end": n|None}.
    lucky: never an ask (Ed is not involved): an undecided side takes its last candidate (the kept take /
    the last goodbye); a side still open goes to find(head_lines, tail_lines, need) -> {"start": n|None,
    "end": n|None} (Claude reads the lines and frames with no words to go on; lucky only); what find cannot
    place (null, or a line outside its window, or an end not after the start) is left uncut."""
    if not words:
        return []
    by_n = {l['n']: l for l in lines}
    cands = candidates(lines, start_words, end_words, head, tail)
    start_n = cands['start'][0] if len(cands['start']) == 1 else None
    end_n = cands['end'][0] if len(cands['end']) == 1 else None
    if (len(cands['start']) > 1) or (len(cands['end']) > 1):
        h, t = _head_tail(lines, head, tail)
        got = decide(h, t, cands) or {}
        if len(cands['start']) > 1:
            start_n = got.get('start') if got.get('start') in cands['start'] else None
        if len(cands['end']) > 1:
            end_n = got.get('end') if got.get('end') in cands['end'] else None
    if lucky:
        if start_n is None and cands['start']:
            start_n = cands['start'][-1]
        if end_n is None and cands['end']:
            end_n = cands['end'][-1]
    if start_n is not None and end_n is not None and by_n[end_n]['w0'] <= by_n[start_n]['w1']:
        end_n = None   # keep the head cut, ask only about the end
    if lucky and find is not None and (start_n is None or end_n is None):
        h, t = _head_tail(lines, head, tail)
        need = {s for s, n in (('start', start_n), ('end', end_n)) if n is None}
        got = find(h, t, need) or {}
        if start_n is None and got.get('start') in {l['n'] for l in h}:
            start_n = got['start']
        if end_n is None and got.get('end') in {l['n'] for l in t}:
            end_n = got['end']
        if start_n is not None and end_n is not None and by_n[end_n]['w0'] <= by_n[start_n]['w1']:
            end_n = None
    out = []
    total = lines[-1]['end'] if lines else words[-1]['t1']
    if start_n is None:
        if not lucky:
            out.append(_ask(0, Q_START, _pick('start', lines, cands['start'], 0.0, min(head, total))))
    elif by_n[start_n]['w0'] > 0:
        w0 = by_n[start_n]['w0']
        out.append(_item(0, w0 - 1, 0.0, round(max(0.0, words[w0]['t0'] - START_PAD), 6)))
    if end_n is None:
        if not lucky:
            out.append(_ask(len(words) - 1, Q_END, _pick('end', lines, cands['end'], total - tail, total)))
    else:
        w1 = by_n[end_n]['w1']
        last = len(words) - 1
        out.append(_item(min(w1 + 1, last), last if w1 < last else w1, round(words[w1]['t1'] + END_PAD, 6), None))
    return out


def sides(its):
    """{'start', 'end'}: which ends these trim items cut (a head cut starts at 0.0, a tail cut runs to the end)."""
    got = set()
    for it in its:
        p = it.get('params') or {}
        if it.get('status') == 'ok' and p.get('t0') == 0.0:
            got.add('start')
        elif it.get('status') == 'ok' and 't1' in p and p['t1'] is None:
            got.add('end')
    return got
