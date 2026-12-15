#!/usr/bin/env python3
"""music_match.py - KEPT tool (Ed Dec 13): find replacement music from Ed's folder that matches the ORIGINAL film music.
Uses /work/tools/audio_measure.py (numpy + ffmpeg only).
  python3 music_match.py blocks <spec.json> <out_blocks.json>   # cut each original-music block out of its stem (to /work/zz_music) and measure it
  python3 music_match.py match <blocks.json> <library.json> [out_match.json]   # library.json = audio_measure.py output for the music folder
spec.json = list of {id,label,stem,start,end,plan}. match = one track per block; by default never reused (Hungarian assignment), with --reuse the closest track per block (repeats allowed, as in the original film; Ed Dec 13),
cost = mode + key + tempo (octave-tolerant) + brightness + bass + onset rate + dynamics + length fit. Lower cost = closer.
Original stems are leaky (dialog/effects bleed), so brightness/onsets of short blocks are approximate."""
import sys, os, json, math, subprocess
sys.path.insert(0, '/work/tools')
import audio_measure as am

def blocks(spec, out):
    os.makedirs('/work/zz_music', exist_ok=True)
    res = []
    for b in json.load(open(spec)):
        p = '/work/zz_music/%s.wav' % b['id']
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(b['start']), '-t', str(b['end'] - b['start']), '-i', b['stem'],
                        '-ac', '1', '-ar', str(am.SR), '-c:a', 'pcm_s16le', p], check=True)
        try:
            r = am.measure(p)
        except Exception as e:
            print('ERROR', b['id'], e); continue
        r.update({'id': b['id'], 'label': b.get('label', ''), 'plan': b.get('plan', ''), 'stem': b['stem'], 'start': b['start'], 'end': b['end']})
        res.append(r)
        print('%-5s %5.1fs %5.1f BPM pulse %.2f %-9s br %5d bass %3.0f%% %6.1f LUFS  %s' % (b['id'], r['length_s'], r['tempo_bpm'], r['pulse'], r['key'], r['brightness_hz'], r['bass_pct'], r['lufs'] or 0, b.get('label', '')))
        sys.stdout.flush()
        json.dump(res, open(out, 'w'), indent=1)

def ok(r): return r['tempo_bpm'] > 0 and r['pulse'] >= 0.12
def mode(r): return 'minor' if 'minor' in r['key'] else 'major'

def cost(b, t):
    c = 0.0
    if mode(b) != mode(t): c += 0.6
    c += 0.3 * (0 if b['key'] == t['key'] else 1)
    if ok(b) and ok(t):
        c += 1.5 * min(abs(math.log2(b['tempo_bpm'] / t['tempo_bpm'] * s)) + (0.2 if s != 1 else 0) for s in (0.5, 1, 2))
    else:
        c += 0.4
    c += 1.0 * abs(math.log2(max(b['brightness_hz'], 100) / max(t['brightness_hz'], 100)))
    c += 1.5 * abs(b['bass_pct'] - t['bass_pct']) / 100
    c += 0.5 * abs(math.log2((b['onsets_per_min'] + 5) / (t['onsets_per_min'] + 5)))
    c += 0.5 * abs((b['lra'] or 0) - (t['lra'] or 0)) / 20
    bl, tl = b['length_s'], t['length_s']
    if tl < 0.7 * bl: c += 1.0 * (1 - tl / bl)
    if tl > 4 * bl: c += 0.3 * math.log2(tl / (4 * bl))
    return c

def hungarian(a):
    n, m, INF = len(a), len(a[0]), 1e18
    u = [0] * (n + 1); v = [0] * (m + 1); p = [0] * (m + 1); way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i; j0 = 0; minv = [INF] * (m + 1); used = [False] * (m + 1)
        while True:
            used[j0] = True; i0 = p[j0]; delta = INF; j1 = 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = a[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]: minv[j] = cur; way[j] = j0
                    if minv[j] < delta: delta = minv[j]; j1 = j
            for j in range(m + 1):
                if used[j]: u[p[j]] += delta; v[j] -= delta
                else: minv[j] -= delta
            j0 = j1
            if p[j0] == 0: break
        while True:
            j1 = way[j0]; p[j0] = p[j1]; j0 = j1
            if j0 == 0: break
    res = [-1] * n
    for j in range(1, m + 1):
        if p[j]: res[p[j] - 1] = j - 1
    return res

REUSE = '--reuse' in sys.argv

def match(bj, lj, out):
    B = json.load(open(bj)); T = json.load(open(lj))
    C = [[cost(b, t) for t in T] for b in B]
    asg = [min(range(len(T)), key=lambda j: C[i][j]) for i in range(len(B))] if REUSE else hungarian(C)
    rows = []
    print('%-5s %-26s %5s %-9s | %-30s %-9s %5s | alternatives (cost)' % ('block', 'original (what it is)', 'BPM', 'key', 'ASSIGNED track', 'key', 'cost'))
    for i, b in enumerate(B):
        t = T[asg[i]]
        alts = sorted(range(len(T)), key=lambda j: C[i][j])[:4]
        alt = ', '.join('%s (%.1f)' % (T[j]['name'], C[i][j]) for j in alts if j != asg[i])[:150]
        print('%-5s %-26s %5.0f %-9s | %-30s %-9s %5.2f | %s' % (b['id'], b.get('label', '')[:26], b['tempo_bpm'], b['key'], t['name'], t['key'], C[i][asg[i]], alt))
        rows.append({'block': b['id'], 'label': b.get('label', ''), 'span': [b['stem'], b['start'], b['end']], 'assigned': t['name'], 'file': t['file'], 'cost': round(C[i][asg[i]], 2), 'plan_guess': b.get('plan', ''), 'alts': [T[j]['name'] for j in alts if j != asg[i]]})
    if out: json.dump(rows, open(out, 'w'), indent=1)

if __name__ == '__main__':
    a = [x for x in sys.argv[1:] if x != '--reuse']
    if a and a[0] == 'blocks': blocks(a[1], a[2])
    elif a and a[0] == 'match': match(a[1], a[2], a[3] if len(a) > 3 else None)
    else: print(__doc__)
