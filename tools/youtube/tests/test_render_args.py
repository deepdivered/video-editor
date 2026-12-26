import os, re, tempfile, unittest
import helpers
from youtube import plan, yt_render
from test_plan import SRC, ed_with, item

WD = '/tmp/ytw'


LAST = {}


def args_for(items, preview=False, src=SRC, options=None, lines=None, media=None):
    p = plan.build(ed_with(items, options, lines), preview, src)
    for o in p['overlays'] + ([p['intro']] if p['intro'] else []) + ([p['outro']] if p['outro'] else []):
        o.update((media or {}).get(o['file'], {}))
    LAST['graph'] = yt_render.filtergraph(p, WD)
    return p, yt_render.ffmpeg_args(p, '/videos/out/x.mp4', WD)


def graph(args):
    """The graph goes in a file (argv limit); the args point at it."""
    i = args.index('-/filter_complex')
    path, text = args[i + 1], LAST['graph']
    assert path == WD + '/graph.txt'
    return text


def gain(expr, t):
    """Evaluate a duck volume expression (ffmpeg syntax) at time t."""
    clip = lambda x, a, b: max(a, min(b, x))
    return eval(expr, {'clip': clip, 'min': min, 't': t})


def input_index(args, path):
    ins = [args[i + 1] for i, a in enumerate(args) if a == '-i']
    return ins.index(path)


class RenderArgsTests(unittest.TestCase):
    def test_cuts_select_and_shift(self):
        p, a = args_for([item('cut', 5, 9)])
        g = graph(a)
        keep = "select='not(gte(t,5)*lt(t,9.8)+gte(t,20)*lt(t,1000000000))'"
        self.assertIn('[0:v]setpts=PTS-STARTPTS,' + keep + ",setpts='PTS-(gte(T,9.8)*4.8)/TB'", g)
        self.assertIn("a" + keep + ",asetpts='PTS-(gte(T,9.8)*4.8)/TB'", g)
        # the source's end time leaks through select/setpts: both streams are trimmed to the plan length
        self.assertIn('fps=30,trim=end=15.2[vm]', g)
        self.assertIn('atrim=end=15.2', g)

    def test_mute_windows(self):
        p, a = args_for([item('cut', 5, 9), item('mute', 12, 12)])
        self.assertIn("volume=0:enable='between(t,7.2,8)'", graph(a))

    def test_broll_loops_and_trims(self):
        f = '/videos/library/broll/city.mp4'
        p, a = args_for([item('cut', 5, 9), item('broll', 12, 13, file='broll/city.mp4')])
        k = input_index(a, f)
        i = a.index(f)
        self.assertEqual(a[i - 3:i], ['-stream_loop', '-1', '-i'])
        g = graph(a)
        self.assertIn('[%d:v]trim=duration=1.8,setpts=PTS-STARTPTS+7.2/TB' % k, g)
        self.assertIn("enable='between(t,7.2,9)'", g)
        self.assertIn('eof_action=pass', g)

    def test_broll_in_box_scaled_and_placed(self):
        f = '/videos/library/broll/city.mp4'
        p, a = args_for([item('broll', 2, 3, file='broll/city.mp4', box={'x': 0.5, 'y': 0, 'w': 0.5, 'h': 0.5})],
                        media={f: {'w': 1280, 'h': 720}})
        g = graph(a)
        self.assertIn('scale=640:360', g)
        self.assertIn('overlay=x=640:y=0', g)

    def test_wrong_shape_box_keeps_aspect_and_centres(self):
        box = {'x': 0.25, 'y': 0.0, 'w': 0.5, 'h': 640 / 720}   # a 640x640 square on a 1280x720 frame
        for kind, f, dims in (('broll', 'broll/city.mp4', (1920, 1080)), ('picture', 'photos/p.jpg', (4000, 2250))):
            path = '/videos/library/' + f
            p, a = args_for([item(kind, 2, 3, file=f, box=box)], media={path: {'w': dims[0], 'h': dims[1]}})
            g = graph(a)
            self.assertIn('scale=640:360', g, kind)                  # width = box width, height = width*9/16
            self.assertIn('overlay=x=320:y=140', g, kind)            # centred vertically: (640-360)/2
            self.assertNotIn('pad=', g, kind)                        # no bars in a box
        # size unknown: ffmpeg still fits inside (never stretched) and centres
        p, a = args_for([item('broll', 2, 3, file='broll/city.mp4', box=box)])
        g = graph(a)
        self.assertIn('scale=640:640:force_original_aspect_ratio=decrease', g)
        self.assertIn('overlay=x=320+(640-w)/2:y=0+(640-h)/2', g)

    def test_full_frame_fits_without_bars(self):
        f = '/videos/library/photos/tall.jpg'
        p, a = args_for([item('picture', 2, 3, file='photos/tall.jpg')], media={f: {'w': 1000, 'h': 2000}})
        g = graph(a)
        self.assertIn('scale=360:720', g)
        self.assertIn('overlay=x=460:y=0', g)      # centred, Ed's video either side
        self.assertNotIn('pad=', g.split('[mv]')[0])
        k = input_index(a, f)
        i = a.index(f)
        self.assertEqual(a[i - 5:i], ['-loop', '1', '-t', '1.8', '-i'])

    def test_percent_picture_names_are_not_a_sequence(self):
        for name in ('x%d.png', 'a%03d.jpg', 'c%s.png', '100%.png'):
            f = '/videos/library/photos/' + name
            p, a = args_for([item('picture', 2, 3, file='photos/' + name)], media={f: {'w': 1000, 'h': 500}})
            i = a.index(f)
            self.assertEqual(a[i - 9:i + 1], ['-loop', '1', '-t', '1.8', '-f', 'image2', '-pattern_type', 'none', '-i', f], name)
        f = '/videos/library/photos/plain.png'
        p, a = args_for([item('picture', 2, 3, file='photos/plain.png')], media={f: {'w': 10, 'h': 10}})
        self.assertNotIn('-pattern_type', a)

    def test_probe_of_percent_picture_names_is_not_a_sequence(self):
        from unittest import mock
        seen = []
        def fake(cmd):
            seen.append(cmd)
            return mock.Mock(returncode=0, stdout='{"streams": [{"codec_type": "video", "width": 4, "height": 4}], "format": {}}')
        with mock.patch.object(yt_render, '_run', fake):
            yt_render.probe('/videos/library/photos/a%03d.jpg')
            yt_render.probe('/videos/library/photos/plain.jpg')
        self.assertEqual(seen[0][-5:], ['-f', 'image2', '-pattern_type', 'none', '/videos/library/photos/a%03d.jpg'])
        self.assertEqual(seen[1][-1], '/videos/library/photos/plain.jpg')
        self.assertNotIn('-pattern_type', seen[1])

    def test_broll_sound_off_by_default(self):
        f = '/videos/library/broll/city.mp4'
        p, a = args_for([item('broll', 2, 3, file='broll/city.mp4')])
        k = input_index(a, f)
        self.assertNotIn('[%d:a]' % k, graph(a))
        p, a = args_for([item('broll', 2, 3, file='broll/city.mp4', sound=True)])
        g = graph(a)
        self.assertIn('[%d:a]atrim=duration=1.8' % k, g)
        self.assertIn('adelay=2000:all=1', g)

    def test_text_escaped(self):
        text = "It's 50%: a, b; [c] \\ d"
        p, a = args_for([item('text', 2, 3, text=text)])
        files = dict(yt_render.text_files(p, WD))
        self.assertIn(text, files.values())
        g = graph(a)
        self.assertNotIn("It's", g)
        self.assertIn('expansion=none', g)
        self.assertRegex(g, r"drawtext=fontfile=[^:]+:textfile=/tmp/ytw/t\d+\.txt:expansion=none")
        # filter-option escaping (two levels, as ffmpeg's docs): ' : \ then [ ] , ;
        self.assertEqual(yt_render.esc("a:b"), "a\\\\:b")
        self.assertEqual(yt_render.esc("it's"), "it\\\\\\'s")
        self.assertEqual(yt_render.esc("a,b[c];d"), "a\\,b\\[c\\]\\;d")
        # default box = lower third
        self.assertEqual(p['texts'][0]['box'], plan.LOWER_THIRD)

    def test_preview_small_with_numbers(self):
        src = dict(SRC, width=1920, height=1080)
        p, a = args_for([item('cut', 5, 9), item('broll', 12, 13, file='broll/city.mp4')], True, src)
        g = graph(a)
        self.assertIn('scale=640:360', g)
        self.assertEqual(a[a.index('-crf') + 1], '32')
        self.assertEqual(a[a.index('-preset') + 1], 'veryfast')
        labels = [c for _, c in yt_render.text_files(p, WD)]
        self.assertIn('1 cut', labels)
        self.assertIn('2 broll', labels)
        p, a = args_for([item('cut', 5, 9)], False, src)
        g = graph(a)
        self.assertNotIn('scale=640', g)
        self.assertEqual(a[a.index('-crf') + 1], '20')
        self.assertEqual(a[a.index('-preset') + 1], 'medium')
        for x in (['-c:v', 'libx264'], ['-c:a', 'aac'], ['-ar', '48000']):
            i = a.index(x[0])
            self.assertEqual(a[i:i + 2], x)
        self.assertEqual([c for _, c in yt_render.text_files(p, WD)], [])

    def test_music_ducks_under_speech(self):
        f = '/videos/library/music/calm.mp3'
        p, a = args_for([item('music', 0, 19, file='music/calm.mp3')])
        g = graph(a)
        k = input_index(a, f)
        self.assertEqual(a[a.index(f) - 3:a.index(f)], ['-stream_loop', '-1', '-i'])
        self.assertIn('[%d:a]' % k, g)
        self.assertNotIn('sidechaincompress', g)
        expr = yt_render.duck_expr(p['speech'])
        self.assertIn("volume='%s':eval=frame:enable='between(t,-0.2,20)'" % expr, g)

    def test_long_talk_chunks(self):
        """Many cuts / mutes / speech stretches: chained filters of <= 40 terms each, same result."""
        spans = [[i * 3.0, i * 3.0 + 2.0] for i in range(400)]          # 400 joins
        cuts = yt_render.cut_ranges(spans)
        self.assertEqual(len(cuts), 400)
        sel = yt_render.keep_filters('select', cuts)
        self.assertEqual(sel.count("select='"), 10)
        def keep(t):   # chained = AND of each chunk's not(...)
            return all(not any(a <= t < b for a, b in c) for c in yt_render._chunks(cuts))
        self.assertTrue(keep(1.0) and keep(3.5) and not keep(2.5) and not keep(1300.0))
        sh = yt_render.shift_filters('setpts', cuts)
        self.assertEqual(sh.count("setpts='"), 10)
        # apply the chain (latest chunk first) to a source time and compare with the plan mapping
        exprs = re.findall(r"setpts='PTS-\((.*?)\)/TB'", sh)
        def mapped(t):
            for e in exprs:
                t = t - eval(e.replace('gte(T,', 'gte(t,'), {'gte': lambda x, y: 1 if x >= y else 0, 't': t})
            return t
        for t in (0.5, 3.5, 600.2, 1198.9):
            self.assertAlmostEqual(mapped(t), plan.to_out(spans, t), places=6)
        mutes = [[i * 2.0, i * 2.0 + 0.5] for i in range(100)]
        mf = yt_render.window_filters("volume=0:enable='%s'", mutes)
        self.assertEqual(mf.count('volume=0'), 3)
        speech = [[i * 1.0, i * 1.0 + 0.4] for i in range(1500)]
        ch = yt_render.duck_chunks(speech)
        self.assertEqual(len(ch), 38)
        def g_at(t):
            v = 1.0
            for a, b, e in ch:
                if a <= t <= b:
                    v *= gain(e, t)
            return v
        self.assertAlmostEqual(g_at(700.2), 10 ** (-14 / 20), places=4)
        self.assertAlmostEqual(g_at(39.75), 1.0, places=4)     # gap between chunk 1 and 2
        self.assertAlmostEqual(g_at(40.2), 10 ** (-14 / 20), places=4)

    def test_no_expression_over_40_terms(self):
        ws = []
        for i in range(3000):                       # 3000 words, a > 0.5 s gap after every other one
            t = i * 0.8 + (i // 2) * 0.6
            ws.append({'w': 'w%d' % i, 't0': t, 't1': t + 0.5, 'p': 0.9})
        dur = ws[-1]['t1'] + 1
        items = [item('cut', i, i) for i in range(5, 3000, 7)][:400]
        items += [item('mute', i, i) for i in range(3, 3000, 29)][:100]
        items.append(item('music', 0, 2999, file='music/m.mp3'))
        lines = [{'n': j + 1, 'start': ws[j * 8]['t0'], 'end': ws[j * 8 + 7]['t1'], 'text': 'line %d' % j,
                  'w0': j * 8, 'w1': j * 8 + 7} for j in range(370)]
        ed = ed_with(items, {'captions': True}, lines)
        ed['words'] = ws
        p = plan.build(ed, True, dict(SRC, duration=dur))
        self.assertGreater(len(p['speech']), 1000)
        self.assertEqual(len(p['spans']), 401)
        g = yt_render.filtergraph(p, WD)
        quoted = re.findall(r"'([^']*)'", g)
        self.assertGreater(len(quoted), 50)
        worst = max(q.count('+') + 1 for q in quoted)
        self.assertLessEqual(worst, 40)

    def test_duck_expression(self):
        import math
        expr = yt_render.duck_expr([[1.0, 3.0], [5.0, 6.0]])
        db = lambda t: 20 * math.log10(gain(expr, t))
        self.assertAlmostEqual(db(2.0), -14, delta=0.05)       # while speaking
        self.assertAlmostEqual(db(1.0), -14, delta=0.05)       # ramp is done when speech starts
        self.assertAlmostEqual(gain(expr, 0.0), 1.0)            # gap: full level
        self.assertAlmostEqual(gain(expr, 4.0), 1.0)
        self.assertTrue(0.2 < gain(expr, 0.9) < 1.0)            # 0.2 s ramp
        self.assertAlmostEqual(gain(expr, 3.2), 1.0)
        self.assertEqual(yt_render.duck_expr([]), '1')

    def test_graph_in_file_args_small(self):
        ws = [{'w': 'w%d' % i, 't0': i * 1.0, 't1': i + 0.8, 'p': 0.9} for i in range(1200)]
        items = [item('cut', i, i) for i in range(1, 1200, 3)]
        items += [item('mute', i, i) for i in range(2, 600, 6)]
        lines = [{'n': j + 1, 'start': j * 4.0, 'end': j * 4.0 + 3.8, 'text': 'some caption text %d' % j,
                  'w0': j * 4, 'w1': j * 4 + 3} for j in range(300)]
        ed = ed_with(items, {'captions': True}, lines)
        ed['words'] = ws
        for preview in (True, False):
            p = plan.build(ed, preview, dict(SRC, duration=1200.0))
            a = yt_render.ffmpeg_args(p, '/videos/out/x.mp4', WD)
            self.assertLess(max(len(x) for x in a), 100000)
            path, text = yt_render.graph_file(p, WD)
            self.assertEqual(a[a.index('-/filter_complex') + 1], path)
            self.assertGreater(len(text), 100000)
            self.assertEqual(text, yt_render.filtergraph(p, WD))

    def test_source_start_time_reset(self):
        g = graph(args_for([item('cut', 5, 9)])[1])
        self.assertIn("[0:v]setpts=PTS-STARTPTS,select=", g)
        self.assertIn("[0:a]asetpts=PTS-STARTPTS,", g)
        self.assertLess(g.index('[0:a]asetpts=PTS-STARTPTS'), g.index('aselect='))

    def test_probe_rotation_swaps_size(self):
        base = {'format': {'duration': '5'}, 'streams': [
            {'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080, 'avg_frame_rate': '30/1'}]}
        import copy
        self.assertEqual(yt_render.probe_info(base)[('w')], 1920)
        d = copy.deepcopy(base); d['streams'][0]['side_data_list'] = [{'side_data_type': 'Display Matrix', 'rotation': -90}]
        i = yt_render.probe_info(d)
        self.assertEqual((i['w'], i['h']), (1080, 1920))
        d = copy.deepcopy(base); d['streams'][0]['tags'] = {'rotate': '270'}
        self.assertEqual((yt_render.probe_info(d)['w'], yt_render.probe_info(d)['h']), (1080, 1920))
        d = copy.deepcopy(base); d['streams'][0]['side_data_list'] = [{'rotation': 180}]
        self.assertEqual(yt_render.probe_info(d)['w'], 1920)

    def test_missing_file_becomes_ask(self):
        p = plan.build(ed_with([item('broll', 2, 3, file='broll/gone.mp4'), item('music', 0, 5, file='music/m.mp3'),
                                item('picture', 6, 7, file='photos/ok.jpg')]), True, SRC)
        def fake_probe(path):
            if 'gone' in path or path.endswith('m.mp3'):
                raise RuntimeError('ffprobe failed')
            return {'w': 100, 'h': 100, 'dur': 1.0, 'audio': False}
        yt_render.fill_media(p, fake_probe)
        self.assertEqual([o['file'] for o in p['overlays']], ['/videos/library/photos/ok.jpg'])
        self.assertEqual(p['audio'], [])
        self.assertEqual(sorted((q['n'], q['question']) for q in p['asks']),
                         [(1, 'file not found: gone.mp4'), (2, 'file not found: m.mp3')])

    def test_unlicensed_free_file_becomes_ask(self):
        from unittest import mock
        ed = ed_with([item('music', 0, 5, file='/videos/library/music/Free/a.mp3'), item('music', 6, 7, file='music/b.mp3')])
        def run(has_licence):
            p = plan.build(ed, True, SRC)
            with mock.patch.object(os.path, 'isfile', lambda f: has_licence and f.endswith('.license.json')):
                yt_render.fill_media(p, lambda path: {'dur': 1.0, 'audio': True})
            return p
        p = run(False)
        self.assertEqual([a['file'] for a in p['audio']], ['/videos/library/music/b.mp3'])
        self.assertEqual([(q['n'], q['question']) for q in p['asks']], [(1, 'file has no licence record: a.mp3')])
        self.assertEqual(len(run(True)['audio']), 2)

    def test_text_files_written_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 't1.txt')
            yt_render.write_files([(path, 'caf\u00e9 \u2702')])
            with open(path, 'rb') as f:
                self.assertEqual(f.read(), 'caf\u00e9 \u2702'.encode('utf-8'))

    def test_intro_outro_concat_not_captioned(self):
        lines = [{'n': 1, 'start': 0.0, 'end': 1.8, 'text': 'w0 w1', 'w0': 0, 'w1': 1}]
        fi, fo = '/videos/library/intro/i.mp4', '/videos/library/outro/o.mp4'
        p, a = args_for([item('intro', 0, 0, file='intro/i.mp4'), item('outro', 19, 19, file='outro/o.mp4')],
                        options={'captions': True}, lines=lines,
                        media={fi: {'dur': 3.0, 'audio': True}, fo: {'dur': 2.0, 'audio': False}})
        g = graph(a)
        ki, ko = input_index(a, fi), input_index(a, fo)
        self.assertIn('concat=n=3:v=1:a=1[outv][outa]', g)
        self.assertIn('anullsrc=r=48000:cl=stereo', g)     # outro has no sound
        cap = g.index('drawtext')
        self.assertLess(cap, g.index('concat=n=3'))
        intro_chain = [s for s in g.split(';\n') if s.startswith('[%d:v]' % ki)][0]
        self.assertNotIn('drawtext', intro_chain)
        self.assertAlmostEqual(yt_render.total(p), 25.0)

    def test_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(yt_render.next_output(d, 'My: Talk'), os.path.join(d, 'My Talk - YT.mp4'))
            open(os.path.join(d, 'My Talk - YT.mp4'), 'w').close()
            self.assertEqual(yt_render.next_output(d, 'My: Talk'), os.path.join(d, 'My Talk - YT 2.mp4'))
            self.assertEqual(yt_render.next_output(d, 'T', preview=True), os.path.join(d, 'T - YT preview 1 (low-res).mp4'))
            open(os.path.join(d, 'T - YT preview 1 (low-res).mp4'), 'w').close()
            self.assertEqual(yt_render.next_output(d, 'T', preview=True), os.path.join(d, 'T - YT preview 2 (low-res).mp4'))
            # placing the finished file never replaces one that appeared meanwhile
            part = os.path.join(d, 'x.partial.mp4')
            with open(part, 'w') as f:
                f.write('new')
            with self.assertRaises(FileExistsError):
                yt_render.place(part, os.path.join(d, 'My Talk - YT.mp4'))
        p, a = args_for([])
        self.assertIn('-n', a)
        self.assertNotIn('-y', a)

    def test_check_lines(self):
        p = plan.build(ed_with([]), False, SRC)
        ok = {'vcodec': 'h264', 'acodec': 'aac', 'duration': 20.2, 'max_volume': -3.0}
        self.assertEqual(yt_render.check_lines(ok, p), [])
        bad = {'vcodec': 'hevc', 'acodec': 'aac', 'duration': 21.0, 'max_volume': -91.0}
        lines = yt_render.check_lines(bad, p)
        self.assertEqual(len(lines), 3)
        self.assertTrue(all(isinstance(l, str) for l in lines))


if __name__ == '__main__':
    unittest.main()
