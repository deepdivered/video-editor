#!/usr/bin/env python3
"""music_preview.py - KEPT tool (Ed Dec 14): short VIDEO previews of the replacement music over the real scene.
For each spec: A = the original film clip with its original audio, B = same picture with the original dialog + effect stems
plus the replacement track, whose level and dips follow the ORIGINAL music stem (Ed's rule). Both loudness-normalised to -23 LUFS.
Run: docker exec video-editor nice -n 19 python3 /work/tools/music_preview.py   (edit SPECS below; outputs to /work/zz_music/previews); add the word alt to run the ALT list (alternate B tracks C, D)"""
import subprocess, glob, numpy as np, os
SR = 44100; OUT = '/work/zz_music/previews'; MKV = '/videos/in/Halloween (2007) [Bluray-1080p].mkv'
FX = '/work/en/fixed/'
SPECS = [
 dict(n='Video 1 Mom Elvis scene', pic=35.0, dur=20, t0=35.0, dlg='/work/en/v7/dialog_p1.wav', eff='/work/en/v7/effect_p1.wav', mus='/work/en/fix/pout/patches_music.wav', pat='09. Trapped', rss=20, lab='H5 09 Trapped'),
 dict(n='Video 2 Bully beaten', pic=559.41, dur=20, t0=255.0, dlg=FX+'ext_dialog.wav', eff=FX+'ext_effect.wav', mus='/work/en/out/ext_music.wav', pat='06. A Stranger In The House', rss=20, lab='H5 06 A Stranger In The House'),
 dict(n='Video 3 K2 end', pic=2768.375, dur=20, t0=183.17, dlg=FX+'kall_dialog.wav', eff=FX+'kall_effect.wav', mus='/work/en/kout/kall_music.wav', pat='The Hanger', rss=15, lab='78 40 Unlock The Door Hanger'),
 dict(n='Video 4 K4 end', pic=4719.792, dur=20, t0=658.58, dlg=FX+'kall_dialog.wav', eff=FX+'kall_effect.wav', mus='/work/en/kout/kall_music.wav', pat='10. The Attic', rss=40, lab='H5 10 The Attic'),
]
ALT = [
 dict(SPECS[0], pat='The Hanger', rss=20, lab='78 40 Unlock The Door Hanger effects ducked', tag='H', skipA=1, duck=12),
]
import sys
if 'alt' in sys.argv[1:]: SPECS = ALT
def stft(x, n=2048, h=512):
    w = np.hanning(n); x = np.pad(x, (n // 2, n // 2), mode='reflect')
    idx = np.arange(n)[None, :] + h * np.arange(1 + (len(x) - n) // h)[:, None]
    return np.fft.rfft(x[idx] * w, axis=1)
def istft(X, length, n=2048, h=512):
    w = np.hanning(n); y = np.zeros(h * (X.shape[0] - 1) + n); ws = np.zeros_like(y); f = np.fft.irfft(X, axis=1) * w
    for i in range(X.shape[0]): y[i * h:i * h + n] += f[i]; ws[i * h:i * h + n] += w * w
    return (y / np.maximum(ws, 1e-8))[n // 2:n // 2 + length]
def declean(x, m):
    # remove music that leaked into a dialog/effect stem: per-frequency least-squares share of the original music stem (0..1), subtracted
    M = stft(m.mean(axis=1).astype(np.float64)); out = np.empty_like(x); cs = []
    for ch in range(2):
        X = stft(x[:, ch].astype(np.float64))
        c = np.clip(np.real((X * np.conj(M)).sum(axis=0)) / np.maximum((np.abs(M) ** 2).sum(axis=0), 1e-12), 0, 1)
        out[:, ch] = istft(X - c[None, :] * M, len(x)); cs.append(float(c.mean()))
    return out, float(np.mean(cs))
def db(x): return 20 * np.log10(max(float(np.sqrt((x.astype(np.float64) ** 2).mean())), 1e-9))
def rd(path, t0, dur):
    p = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(t0), '-t', str(dur), '-i', path, '-vn', '-ac', '2', '-ar', str(SR), '-f', 'f32le', '-'], stdout=subprocess.PIPE)
    x = np.frombuffer(p.stdout, dtype=np.float32).reshape(-1, 2); n = int(dur * SR)
    return np.vstack([x, np.zeros((max(0, n - len(x)), 2), np.float32)])[:n]
def env(x, blk=2205):
    m = x.mean(axis=1); n = len(m) // blk
    r = np.sqrt((m[:n * blk].reshape(n, blk) ** 2).mean(axis=1))
    r = np.convolve(np.pad(r, 1, mode='edge'), np.ones(3) / 3, 'valid')
    return np.interp(np.arange(len(m)), (np.arange(n) + 0.5) * blk, r)
def run(c): subprocess.run(c, check=True)
os.makedirs(OUT, exist_ok=True)
for s in SPECS:
    d = s['dur']; wav = '/work/zz_music/mix_%s%s.wav' % (s['n'][:7].replace(' ', ''), s.get('tag', 'B'))
    dlg = rd(s['dlg'] if os.path.exists(s['dlg']) else s['dlg'].replace('/fixed/', '/out/'), s['t0'], d)
    eff = rd(s['eff'] if os.path.exists(s['eff']) else s['eff'].replace('/fixed/', '/out/'), s['t0'], d)
    om = rd(s['mus'], s['t0'], d)
    if s.get('duck'):
        gate = np.convolve((env(om) > 10 ** (-55 / 20)).astype(np.float64), np.ones(13230) / 13230, 'same')
        eff = (eff * (1 - (1 - 10 ** (-s['duck'] / 20)) * gate)[:, None]).astype(np.float32)
        print('duck %s: effect stem lowered %d dB while the original music plays (%.0f%% of the clip)' % (s['n'], s['duck'], 100 * float((gate > 0.5).mean())), flush=True)
    if s.get('declean'):
        b4 = (db(dlg), db(eff)); dlg, cd = declean(dlg, om); eff, ce = declean(eff, om)
        print('declean %s %s: dialog %.1f -> %.1f dB (mean share %.2f), effect %.1f -> %.1f dB (mean share %.2f)' % (s['n'], s.get('tag'), b4[0], db(dlg), cd, b4[1], db(eff), ce), flush=True)
    f = sorted(glob.glob('/videos/library/music/*%s*.opus' % s['pat']))[0]
    rp = rd(f, s['rss'], d)
    g = env(om) / max(float(np.sqrt((rp ** 2).mean())), 1e-6)
    mix = np.clip(dlg + eff + rp * g[:, None], -1, 1).astype(np.float32)
    p = subprocess.Popen(['ffmpeg', '-v', 'error', '-y', '-f', 'f32le', '-ar', str(SR), '-ac', '2', '-i', '-', '-af', 'loudnorm=I=-23:TP=-2', wav], stdin=subprocess.PIPE)
    p.communicate(mix.tobytes())
    enc = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-vf', 'scale=1280:-2', '-c:a', 'aac', '-b:a', '128k']
    if not s.get('skipA'): run(['ffmpeg', '-v', 'error', '-y', '-ss', str(s['pic']), '-t', str(d), '-i', MKV, '-map', '0:v:0', '-map', '0:a:1', '-af', 'loudnorm=I=-23:TP=-2'] + enc + ['%s/%s - A original music.mp4' % (OUT, s['n'])])
    run(['ffmpeg', '-v', 'error', '-y', '-ss', str(s['pic']), '-t', str(d), '-i', MKV, '-i', wav, '-map', '0:v:0', '-map', '1:a'] + enc + ['-shortest', '%s/%s - %s %s.mp4' % (OUT, s['n'], s.get('tag', 'B'), s['lab'])])
    print('done', s['n'], flush=True)
print('ALL DONE')
