#!/usr/bin/env python3
"""audio_measure.py - Ed's KEPT audio measuring tool (numpy + ffmpeg only, no installs). Do not delete.
Run (in the video-editor container; one file at a time = one heavy job, use nice):
  docker exec video-editor nice -n 19 python3 /work/tools/audio_measure.py <file-or-folder>
      [--json out.json] [--match "text1|text2"] [--limit N] [--recursive] [--no-curve]
Per track: length, tempo BPM (+pulse strength), key + major/minor (+confidence), brightness (spectral
centroid Hz), bass share (% energy under 200 Hz), onsets (count, per minute, % on the beat grid;
about 30 percent = chance), loudness (LUFS, LRA, true peak via ffmpeg ebur128) and a loudness curve
(short-term LUFS averaged per 10 s). 'feel' is a rough rule-based hint from the numbers, NOT a listen.
Key can be off by relative major/minor; tempo can be double/half (check pulse)."""
import sys, os, re, json, subprocess, argparse
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view as swv
SR, NFFT, HOP = 22050, 2048, 512
EXT = ('.opus', '.mp3', '.wav', '.flac', '.m4a', '.ogg', '.aac', '.wma')
NOTES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
KMAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KMIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

def decode(path):
    p = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-vn', '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    x = np.frombuffer(p.stdout, dtype=np.float32)
    if x.size < NFFT * 4:
        raise RuntimeError('cannot decode: ' + p.stderr.decode(errors='ignore')[:200])
    return x

def spectral(x):
    win = np.hanning(NFFT).astype(np.float32)
    n = 1 + (len(x) - NFFT) // HOP
    fr = np.fft.rfftfreq(NFFT, 1.0 / SR)
    sel = (fr >= 55) & (fr <= 2000)
    pc = np.round(69 + 12 * np.log2(fr[sel] / 440.0)).astype(int) % 12
    C = np.zeros((int(sel.sum()), 12)); C[np.arange(int(sel.sum())), pc] = 1
    bass = fr < 200
    flux = []; prev = None; cs = ws = be = te = 0.0; chroma = np.zeros(12)
    for s in range(0, n, 256):
        e = min(n, s + 256)
        idx = (np.arange(s, e)[:, None] * HOP) + np.arange(NFFT)[None, :]
        M = np.abs(np.fft.rfft(x[idx] * win, axis=1)).astype(np.float32)
        L = np.log1p(M)
        L2 = np.vstack([L[:1] if prev is None else prev, L])
        flux.append(np.maximum(L2[1:] - L2[:-1], 0).sum(axis=1))
        prev = L[-1:]
        cs += float((M * fr).sum()); ws += float(M.sum())
        P = M * M
        be += float(P[:, bass].sum()); te += float(P.sum())
        chroma += np.sqrt(M[:, sel]).sum(axis=0) @ C
    return np.concatenate(flux), cs / max(ws, 1e-9), 100.0 * be / max(te, 1e-9), chroma

def key_of(chroma):
    r = []
    for mode, prof in (('major', KMAJ), ('minor', KMIN)):
        for k in range(12):
            r.append((float(np.corrcoef(np.roll(prof, k), chroma)[0, 1]), NOTES[k] + ' ' + mode))
    r.sort(reverse=True)
    return r[0][1], r[0][0], r[0][0] - r[1][0], r[1][1]

def tempo(flux):
    fps = SR / HOP
    env = np.maximum(flux - np.convolve(flux, np.ones(43) / 43, 'same'), 0)
    n = len(env)
    lo, hi = int(60 * fps / 200), int(60 * fps / 50)
    if n < hi + 4 or env.std() == 0:
        return 0.0, 0.0, env, 0.0
    f = np.fft.rfft(env - env.mean(), 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[:n]
    ac = ac / ac[0]
    lags = np.arange(lo, hi)
    w = np.exp(-0.5 * (np.log2((60 * fps / lags) / 110.0)) ** 2)
    k = int(np.argmax(ac[lo:hi] * w)) + lo
    a, b, c = ac[k - 1], ac[k], ac[k + 1]
    d = a - 2 * b + c
    lag = k + (0.5 * (a - c) / d if d != 0 else 0.0)
    return 60 * fps / lag, float(ac[k]), env, lag

def onsets(env, lag):
    if len(env) < 20 or lag <= 0:
        return 0, 0.0
    thr = env.mean() + 0.8 * env.std()
    pk = np.where((env[3:-3] > thr) & (env[3:-3] == swv(env, 7).max(axis=1)))[0] + 3
    if len(pk) == 0:
        return 0, 0.0
    best = 0.0
    for ph in np.arange(0, lag, 1.0):
        dd = ((pk - ph + lag / 2) % lag) - lag / 2
        best = max(best, float(np.mean(np.abs(dd) <= 3)))
    return int(len(pk)), 100 * best

def loudness(path):
    p = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', path, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-'],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    err = p.stderr; i = err.rfind('Summary:')
    sm = err[i:]; body = err[:i]
    g = lambda pat: (lambda m: float(m.group(1)) if m else None)(re.search(pat, sm))
    pts = [(float(t), float(s)) for t, s in re.findall(r't:\s*([\d.]+)\s.*?S:\s*(-?[\d.]+)', body)]
    curve = []
    for b in range(0, int(pts[-1][0] // 10) + 1 if pts else 0):
        v = [s for t, s in pts if b * 10 <= t < b * 10 + 10 and s > -70]
        curve.append(round(float(np.mean(v)), 1) if v else None)
    return g(r'I:\s*(-?[\d.]+) LUFS'), g(r'LRA:\s*([\d.]+) LU'), g(r'Peak:\s*(-?[\d.]+) dBFS'), curve

def feel(bpm, pulse, key, bright, bass, lufs, lra):
    t = 'slow' if bpm < 80 else 'moderate' if bpm < 110 else 'fast' if bpm < 140 else 'very fast'
    if pulse < 0.12: t = 'no clear pulse'
    m = 'minor' if 'minor' in key else 'major'
    br = 'dark' if bright < 1500 else 'mid' if bright < 2500 else 'bright'
    lv = 'quiet' if lufs is not None and lufs < -20 else 'loud' if lufs is not None and lufs > -16 else 'medium'
    sw = 'big swells' if lra is not None and lra > 15 else 'steady' if lra is not None and lra < 8 else 'some swells'
    return ', '.join([t, m, br, lv, sw])

def short(path):
    n = os.path.splitext(os.path.basename(path))[0]
    n = re.sub(r'\s*\[[^\]]{8,}\]', '', n)
    n = re.sub(r'OST Halloween (\d)\W+The .*?\(\d{4}\)\W+', r'H\1 ', n)
    return n.replace('Halloween (1978) ', '78 ')[:30]

def spark(curve):
    ch = '_.:-=+*#'
    return ''.join(' ' if v is None else ch[max(0, min(7, int((v + 40) / 30 * 8)))] for v in curve)

def measure(path, curve=True):
    x = decode(path)
    flux, bright, bass, chroma = spectral(x)
    bpm, pulse, env, lag = tempo(flux)
    key, kc, km, alt = key_of(chroma)
    on, beatpct = onsets(env, lag)
    lufs, lra, tp, cv = loudness(path)
    sec = len(x) / SR
    return {'file': path, 'name': short(path), 'length_s': round(sec, 1), 'tempo_bpm': round(bpm, 1), 'pulse': round(pulse, 2),
            'key': key, 'key_corr': round(kc, 2), 'key_margin': round(km, 2), 'key_alt': alt, 'brightness_hz': round(bright),
            'bass_pct': round(bass, 1), 'onsets': on, 'onsets_per_min': round(on / sec * 60, 1), 'beat_grid_pct': round(beatpct),
            'lufs': lufs, 'lra': lra, 'true_peak_dbfs': tp, 'curve_10s_lufs': cv if curve else [],
            'feel': feel(bpm, pulse, key, bright, bass, lufs, lra)}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path'); ap.add_argument('--json', default='/work/tools/audio_measure_results.json')
    ap.add_argument('--match'); ap.add_argument('--limit', type=int)
    ap.add_argument('--recursive', action='store_true'); ap.add_argument('--no-curve', action='store_true')
    a = ap.parse_args()
    files = []
    if os.path.isdir(a.path):
        for r, d, fs in os.walk(a.path):
            files += [os.path.join(r, f) for f in fs if f.lower().endswith(EXT)]
            if not a.recursive: break
        files.sort()
    else:
        files = [a.path]
    if a.match: files = [f for f in files if any(m.lower() in f.lower() for m in a.match.split('|'))]
    if a.limit: files = files[:a.limit]
    print('%-30s %6s %5s %5s %-9s %5s %5s %4s %5s %6s %5s %6s  %s' % ('track', 'len s', 'BPM', 'pulse', 'key', 'kcorr', 'brHz', 'bass', 'on/m', 'beat%', 'LUFS', 'LRA', 'feel (hint)'))
    res = []
    for f in files:
        try:
            r = measure(f, not a.no_curve)
        except Exception as e:
            print('ERROR', f, e); continue
        res.append(r)
        print('%-30s %6.0f %5.1f %5.2f %-9s %5.2f %5d %3.0f%% %5.1f %5d%% %6.1f %5.1f  %s' % (r['name'], r['length_s'], r['tempo_bpm'], r['pulse'], r['key'], r['key_corr'], r['brightness_hz'], r['bass_pct'], r['onsets_per_min'], r['beat_grid_pct'], r['lufs'] or 0, r['lra'] or 0, r['feel']))
        if not a.no_curve: print('   loudness per 10 s (-40..-10 LUFS, low to high): [' + spark(r['curve_10s_lufs']) + ']')
        sys.stdout.flush()
        json.dump(res, open(a.json, 'w'), indent=1)
    print('JSON:', a.json)

if __name__ == '__main__':
    main()
