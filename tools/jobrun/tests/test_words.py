import json
import os
import sys
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "marker"))

from jobrun import checklist as cl  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_words as SW  # noqa: E402
from jobrun import words as W  # noqa: E402
import projects  # noqa: E402
from test_steps_scene import Base, MOVIE, STEP, filters  # noqa: E402

REAL_ARGV = SW.word_times_argv
TICKED = ["fuck", "shit", "motherfucker", "ass", "bitch"]


def found(text, ticked=TICKED):
    rx = W.forms_regex(ticked)
    return [(W.word_of(m), m.group(0)) for m in rx.finditer(text)]


def srt(*lines):
    """lines: (t0, t1, text) -> SRT text."""
    def tc(t):
        return "%02d:%02d:%02d,%03d" % (t // 3600, t // 60 % 60, t % 60, round(t % 1 * 1000))
    return "\n".join("%d\n%s --> %s\n%s\n" % (i, tc(a), tc(b), x)
                     for i, (a, b, x) in enumerate(lines, 1))


def ww(word, t0, t1, p=0.9):
    return {"w": " " + word, "t0": t0, "t1": t1, "p": p}


class FormsTest(unittest.TestCase):
    def test_forms_match(self):
        for text, want in [("fuck", "fuck"), ("Fucking well", "fuck"),
                           ("you motherfucker!", "motherfucker"), ("an asshole", "ass"),
                           ("those bitches", "bitch"), ("FUCKIN' A", "fuck"),
                           ("bullshit", "shit"), ("shitty", "shit"), ("dumbass", "ass"),
                           ("half-assed", "ass"), ("what a fuckup", "fuck"),
                           ("hellish", "hell"), ("hellfire", "hell")]:
            self.assertEqual([w for w, _ in found(text, TICKED + ["hell"])], [want], text)
        self.assertEqual(found("Fucking well")[0][1], "Fucking")
        self.assertEqual(found("you motherfucker!")[0][1], "motherfucker")
        # without motherfucker ticked, the mother- prefix still makes it a form of fuck
        self.assertEqual(found("motherfucker", ["fuck"]), [("fuck", "motherfucker")])

    def test_forms_no_false_hits(self):
        text = ("class assassin pass bass Dickens hello shell Scunthorpe embassy cocky Christy "
                "titter godhead godless christies dicker cocked cocker goddess godly")
        self.assertEqual(found(text, TICKED + ["dick", "hell", "cock", "christ", "cunt", "tit",
                                               "god"]), [])

    def test_phrase_matches_across_punctuation(self):
        self.assertEqual(found("Oh, my God!", ["oh my god"]), [("oh my god", "Oh, my God")])
        self.assertEqual(found("Jesus Christ", ["christ", "jesus christ"]),
                         [("jesus christ", "Jesus Christ")])


class SrtTest(unittest.TestCase):
    def test_parse_srt_strips_tags_and_joins_lines(self):
        text = "﻿1\r\n00:00:01,000 --> 00:00:02,500\r\n<i>Hello</i>\r\n{\\an8}there\r\n\r\n"
        self.assertEqual(W.parse_srt(text), [{"i": 0, "t0": 1.0, "t1": 2.5, "text": "Hello there"}])

    def test_hits_apply_shift_and_drift(self):
        h = W.subtitle_hits(srt((100, 102, "Oh fuck.")), W.forms_regex(TICKED), shift=2.0,
                            drift=0.001)
        self.assertEqual(len(h), 1)
        self.assertAlmostEqual(h[0]["t0"], 100 * 1.001 + 2.0)
        self.assertAlmostEqual(h[0]["t1"], 102 * 1.001 + 2.0)
        self.assertEqual((h[0]["word"], h[0]["form"], h[0]["line_i"], h[0]["text"]),
                         ("fuck", "fuck", 0, "Oh fuck."))

    def test_windows_are_padded_and_merged(self):
        hits = [{"t0": 10.0, "t1": 12.0}, {"t0": 13.0, "t1": 14.0}, {"t0": 40.0, "t1": 41.0},
                {"t0": 0.5, "t1": 1.0}]
        self.assertEqual(W.hit_windows(hits), [[0.0, 2.5], [8.5, 15.5], [38.5, 42.5]])


class MutesTest(unittest.TestCase):
    rx = W.forms_regex(TICKED)

    def rows(self, subs, words, **kw):
        hits = W.subtitle_hits(subs, self.rx)
        return hits, W.mutes(hits, W.whisper_hits(words, self.rx), **kw)

    def test_repeat_in_line_gives_two_mutes(self):
        hits, rows = self.rows(srt((10, 12, "Fuck, fuck!")),
                               [ww("Fuck,", 10.2, 10.5), ww("fuck!", 10.9, 11.2)])
        self.assertEqual(len(hits), 2)
        self.assertEqual([(r["hit"], r["source"]) for r in rows], [(0, "whisper"), (1, "whisper")])
        self.assertEqual([r["t"] for r in rows], [round(10.2 - 0.08, 3), round(10.9 - 0.08, 3)])

    def test_unmatched_hit_is_subtitle_estimate_unchecked(self):
        # line 10-20 s, 20 characters; "shit" starts at char 10 and ends at 14
        hits, rows = self.rows(srt((10, 20, "It is all shit here")), [ww("It", 10.1, 10.3)])
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["source"], r["unchecked"], r["word"], r["line"]),
                         ("subtitle-estimate", True, "shit", "It is all shit here"))
        n = len("It is all shit here")
        self.assertAlmostEqual(r["t"], round(10 + 10 * 10 / n - 0.08, 3))
        self.assertAlmostEqual(r["end"], round(10 + 10 * 14 / n + 0.12, 3))

    def test_margins_applied(self):
        _, rows = self.rows(srt((5, 7, "shit")), [ww("shit", 5.5, 5.8)], pre=0.1, post=0.2)
        self.assertEqual((rows[0]["t"], rows[0]["end"]), (5.4, 6.0))
        _, rows = self.rows(srt((0, 1, "shit")), [ww("shit", 0.02, 0.3)])
        self.assertEqual((rows[0]["t"], rows[0]["end"]), (0.0, 0.42))

    def test_every_hit_has_one_row(self):
        subs = srt((10, 12, "Fuck you."), (12.5, 14, "Shit, shit, shit."), (60, 62, "Asshole!"),
                   (90, 91, "nice day"))
        words = [ww("Fuck", 10.1, 10.4), ww("shit,", 12.6, 12.9), ww("shit!", 13.4, 13.7),
                 ww("fucking", 61.0, 61.4)]
        hits, rows = self.rows(subs, words)
        self.assertEqual(len(hits), 5)
        idx = sorted(r["hit"] for r in rows if r["hit"] is not None)
        self.assertEqual(idx, [0, 1, 2, 3, 4])
        by = {r["hit"]: r for r in rows}
        self.assertEqual(by[0]["source"], "whisper")
        self.assertEqual(sum(1 for i in (1, 2, 3) if by[i]["source"] == "whisper"), 2)
        self.assertEqual(by[4]["source"], "subtitle-estimate")
        # Whisper heard "fucking" inside the Asshole line's window, the subtitle did not
        extra = [r for r in rows if r["hit"] is None]
        self.assertEqual([(r["word"], r["source"], r["unchecked"]) for r in extra],
                         [("fuck", "whisper", False)])
        self.assertEqual(rows, sorted(rows, key=lambda r: r["t"]))

    def test_no_subtitles_every_whisper_match_is_a_mute(self):
        rows = W.mutes([], W.whisper_hits([ww("Well", 1, 1.2), ww("shit.", 1.3, 1.6),
                                           ww("Bitches", 50, 50.5)], self.rx))
        self.assertEqual([(r["word"], r["source"], r["unchecked"], r["hit"]) for r in rows],
                         [("shit", "whisper", False, None), ("bitch", "whisper", False, None)])

    def test_whisper_phrase_spans_words(self):
        rx = W.forms_regex(["oh my god"])
        h = W.whisper_hits([ww("Oh", 3.0, 3.2), ww("my", 3.3, 3.4), ww("God!", 3.5, 3.9)], rx)
        self.assertEqual([(x["word"], x["t0"], x["t1"]) for x in h], [("oh my god", 3.0, 3.9)])
        # words far apart in time are not one phrase
        h = W.whisper_hits([ww("Oh", 3.0, 3.2), ww("my", 3.3, 3.4), ww("God!", 9.5, 9.9)], rx)
        self.assertEqual(h, [])

    def test_hit_does_not_steal_next_lines_word(self):
        # Whisper missed the third fuck of line 0 (~11.7 s); it must not take line 1's word
        subs = srt((10, 12, "Fuck, fuck! What the fuck"), (12.5, 13.5, "fuck this"))
        hits, rows = self.rows(subs, [ww("Fuck,", 10.1, 10.4), ww("fuck!", 10.6, 10.9),
                                      ww("fuck", 12.6, 12.9)])
        by = {r["hit"]: r for r in rows}
        self.assertEqual([by[i]["source"] for i in range(4)],
                         ["whisper", "whisper", "subtitle-estimate", "whisper"])
        self.assertEqual((by[0]["wt"], by[1]["wt"], by[3]["wt"]), (10.1, 10.6, 12.6))
        self.assertTrue(by[2]["unchecked"])
        self.assertGreater(by[2]["wt"], 11.0)
        self.assertEqual([r for r in rows if r["hit"] is None], [])

    def test_overlapping_windows_pair_each_line_with_its_own_word(self):
        # windows of the two lines overlap; line 0's word was not heard
        subs = srt((10, 11, "Shit."), (11.3, 12.3, "Oh shit."))
        hits, rows = self.rows(subs, [ww("shit.", 11.9, 12.2)])
        self.assertEqual(W.hit_windows(hits), [[8.5, 13.8]])
        by = {r["hit"]: r for r in rows}
        self.assertEqual((by[0]["source"], by[1]["source"]), ("subtitle-estimate", "whisper"))
        self.assertEqual(by[1]["wt"], 11.9)

    def test_second_pass_uses_pad_when_line_span_has_nothing(self):
        # subtitle shown slightly early: the word is heard 1 s after the line ends
        hits, rows = self.rows(srt((10, 11, "Shit.")), [ww("shit", 12.0, 12.3)])
        self.assertEqual((rows[0]["source"], rows[0]["wt"]), ("whisper", 12.0))

    def test_same_line_pairing_keeps_text_order(self):
        # nearest-first alone would give hit 0 the later word; text order must hold
        hits, rows = self.rows(srt((10, 14, "Fuck you, fuck")),
                               [ww("fuck", 13.0, 13.3), ww("fuck", 11.0, 11.3)])
        by = {r["hit"]: r for r in rows}
        self.assertEqual((by[0]["wt"], by[1]["wt"]), (11.0, 13.0))
        self.assertEqual(len(rows), 2)

    def test_merge_matches_drops_film_duplicates(self):
        near = [{"word": "shit", "form": "shit", "t0": 10.0, "t1": 10.3, "p": 0.9}]
        film = [{"word": "shit", "form": "shit", "t0": 10.05, "t1": 10.35, "p": 0.8},
                {"word": "fuck", "form": "fuck", "t0": 10.1, "t1": 10.3, "p": 0.8},
                {"word": "shit", "form": "shit", "t0": 300.0, "t1": 300.3, "p": 0.8}]
        pool = W.merge_matches(near, film)
        self.assertEqual([(m["word"], m["t0"]) for m in pool],
                         [("shit", 10.0), ("fuck", 10.1), ("shit", 300.0)])

    def test_words_list_shape(self):
        _, rows = self.rows(srt((5, 7, "shit")), [ww("shit", 5.5, 5.8)])
        self.assertEqual(W.words_list(rows, {"shit": "profanity"}),
                         [{"word": "shit", "cat": "profanity", "t": 5.5, "end": 5.8,
                           "muted": True}])


FAKE_WORD_TIMES = textwrap.dedent("""\
    import json, os, sys
    movie, windows, out = sys.argv[1:4]
    wins = json.load(open(windows))
    words = json.load(open(os.environ["FAKE_WORDS"]))
    keep = [w for w in words if any(w["t0"] >= a and (b is None or w["t1"] <= b) for a, b in wins)]
    open(os.environ["FAKE_CALLS"], "a").write(json.dumps([movie, wins]) + "\\n")
    json.dump(keep, open(out, "w"))
""")


class WordsStepTest(Base):
    def setUp(self):
        super().setUp()
        self.script = os.path.join(self._tmp.name, "word_times.py")
        with open(self.script, "w") as f:
            f.write(FAKE_WORD_TIMES)
        self.fake_words = os.path.join(self._tmp.name, "words.json")
        self.fake_calls = os.path.join(self._tmp.name, "wt-calls.txt")
        p = mock.patch.dict(os.environ, {"FAKE_WORDS": self.fake_words,
                                         "FAKE_CALLS": self.fake_calls})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(SW, "word_times_argv",
                              lambda movie, wins, out: [sys.executable, self.script, movie,
                                                        wins, out])
        p.start()
        self.addCleanup(p.stop)
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({k: self.req[k] for k in ("kind", "slug", "movie", "filters")}, f)
        self.srt = os.path.join(self._tmp.name, "film.en.srt")

    def whisper(self, words):
        with open(self.fake_words, "w") as f:
            json.dump(words, f)

    def subs(self, text, shift=0.0, drift=0.0):
        path = None
        if text is not None:
            path = self.srt
            with open(path, "w") as f:
                f.write(text)
        self.record("subs", {"ok": True, "srt": path, "hi": True, "shift": shift, "drift": drift,
                             "notes": "", "needs": [] if path else [SW.ss.NO_SUBS_NEED]})

    def wt_calls(self):
        if not os.path.exists(self.fake_calls):
            return []
        with open(self.fake_calls) as f:
            return [json.loads(l) for l in f]

    def test_words_step_from_subtitles(self):
        self.subs(srt((10, 12, "Fuck, fuck!"), (30, 33, "You little bitch."), (50, 51, "hi")),
                  shift=1.0)
        self.whisper([ww("Fuck,", 11.2, 11.5), ww("fuck!", 11.9, 12.2), ww("hi", 51.2, 51.4)])
        data = self.run_step("words")
        self.assertEqual(data["hits"], 3)
        self.assertEqual([(m["word"], m["source"], m["hit"]) for m in data["mutes"]],
                         [("fuck", "whisper", 0), ("fuck", "whisper", 1),
                          ("bitch", "subtitle-estimate", 2)])
        calls = self.wt_calls()
        self.assertEqual(calls, [["/videos/in/" + MOVIE, [[9.5, 14.5], [29.5, 35.5]]],
                                 ["/videos/in/" + MOVIE, [[0.0, None]]]])
        proj = projects.load(self.root, self.slug)
        self.assertEqual(proj["words"], data["words"])
        self.assertEqual(proj["rev"], 4)
        self.assertEqual(data["words"][0], {"word": "fuck", "cat": "profanity", "t": 11.2,
                                            "end": 11.5, "muted": True})
        # resumed: the step is done and whisper is not run again
        self.assertIsNone(cl.next_step(self.projdir, [STEP["subs"], STEP["words"]]))
        self.run_step("words")
        self.assertEqual(len(self.wt_calls()), 2)

    def test_words_step_without_subtitles_runs_whole_film(self):
        self.subs(None)
        self.whisper([ww("Shit.", 100.0, 100.4), ww("fine", 101, 101.3)])
        data = self.run_step("words")
        self.assertEqual(self.wt_calls(), [["/videos/in/" + MOVIE, [[0.0, None]]]])
        self.assertEqual(data["hits"], 0)
        self.assertEqual([(m["word"], m["source"], m["unchecked"]) for m in data["mutes"]],
                         [("shit", "whisper", False)])

    def test_no_ticked_words_is_valid_empty(self):
        prof = filters()
        for c in prof["words"].values():
            for w in c["words"]:
                c["words"][w] = False
        self.req["filters"] = prof
        with open(os.path.join(self.projdir, "request.json"), "w") as f:
            json.dump({"kind": "clean", "slug": self.slug, "movie": MOVIE, "filters": prof}, f)
        self.subs(srt((10, 12, "Fuck!")))
        data = self.run_step("words")
        self.assertEqual((data["mutes"], data["words"], data["hits"]), ([], [], 0))
        self.assertEqual(self.wt_calls(), [])

    def test_all_leave_still_runs_words(self):
        self.req["filters"] = filters(nudity="leave", sex_seen="leave", hot_heavy="leave",
                                      sex_heard="leave")
        self.subs(srt((10, 12, "Shit!")))
        self.whisper([ww("Shit!", 10.2, 10.5)])
        data = self.run_step("words")
        self.assertNotIn("skipped", data)
        self.assertEqual(len(data["mutes"]), 1)

    def test_validator_needs_one_row_per_hit(self):
        self.subs(srt((10, 12, "Fuck, fuck!")))
        self.whisper([ww("Fuck,", 10.2, 10.5), ww("fuck!", 10.9, 11.2)])
        data = SW.words_impl(self.projdir, self.req)
        self.assertEqual(STEP["words"].validate(data, self.projdir), [])
        bad = dict(data, mutes=data["mutes"][:1], words=data["words"][:1])
        self.assertTrue(STEP["words"].validate(bad, self.projdir))
        dup = dict(data, mutes=[data["mutes"][0], dict(data["mutes"][1], hit=0)])
        self.assertTrue(STEP["words"].validate(dup, self.projdir))
        fewer = dict(data, hits=1, mutes=data["mutes"][:1], words=data["words"][:1])
        self.assertTrue(STEP["words"].validate(fewer, self.projdir))  # srt has 2 hits
        est = dict(data, mutes=[dict(data["mutes"][0], source="subtitle-estimate",
                                     unchecked=False), data["mutes"][1]])
        self.assertTrue(STEP["words"].validate(est, self.projdir))
        badw = dict(data, words=[{"word": "fuck", "t": 1}] + data["words"][1:])
        self.assertTrue(STEP["words"].validate(badw, self.projdir))

    def test_whole_film_always_heard_extra_words_muted_once(self):
        # the subtitle leaves out the swear at 500 s; the line's word is heard twice
        self.subs(srt((10, 12, "Fuck!"), (499, 501, "Well, well.")))
        self.whisper([ww("Fuck!", 10.2, 10.5), ww("Well,", 499.1, 499.4),
                      ww("shit.", 500.0, 500.3)])
        data = self.run_step("words")
        self.assertEqual(self.wt_calls()[1], ["/videos/in/" + MOVIE, [[0.0, None]]])
        self.assertEqual([(m["word"], m["source"], m["hit"], m["wt"]) for m in data["mutes"]],
                         [("fuck", "whisper", 0, 10.2), ("shit", "whisper", None, 500.0)])
        self.assertEqual(data["hits"], 1)

    def test_validator_row_word_must_match_its_hit(self):
        self.subs(srt((10, 12, "Fuck, shit!")))
        self.whisper([ww("Fuck,", 10.2, 10.5), ww("shit!", 10.9, 11.2)])
        data = SW.words_impl(self.projdir, self.req)
        self.assertEqual(STEP["words"].validate(data, self.projdir), [])
        swapped = dict(data, mutes=[dict(data["mutes"][0], hit=1), dict(data["mutes"][1], hit=0)])
        self.assertTrue(STEP["words"].validate(swapped, self.projdir))
        badform = dict(data, mutes=[dict(data["mutes"][0], form="shit"), data["mutes"][1]])
        self.assertTrue(STEP["words"].validate(badform, self.projdir))

    def test_word_times_argv(self):
        out = os.path.join(self.projdir, "scratch", "word-times.json")
        wins = os.path.join(self.projdir, "scratch", "word-windows.json")
        argv = REAL_ARGV("/videos/in/" + MOVIE, wins, out)
        self.assertEqual(argv[:6], ["docker", "exec", "video-editor", "nice", "-n", "19"])
        self.assertEqual(argv[6:], ["python3", "/work/tools/word_times.py", "/videos/in/" + MOVIE,
                                    "/work/projects/film-2001/runs/req1/scratch/word-windows.json",
                                    "/work/projects/film-2001/runs/req1/scratch/word-times.json"])

    def test_load_impls_registers_words(self):
        self.assertIn("words", runner.IMPLS)
        self.assertIn("words", cl.VALIDATORS)


class WordTimesPiecesTest(unittest.TestCase):
    def test_pieces_are_at_most_10_minutes(self):
        sys.path.insert(0, os.path.join(HERE, "..", ".."))
        import word_times
        self.assertEqual(word_times.pieces([[0, None]], 1500.0),
                         [(0.0, 600.0), (600.0, 1200.0), (1200.0, 1500.0)])
        self.assertEqual(word_times.pieces([[8.5, 13.5], [2990, None]], 3000.0),
                         [(8.5, 13.5), (2990.0, 3000.0)])


if __name__ == "__main__":
    unittest.main()
