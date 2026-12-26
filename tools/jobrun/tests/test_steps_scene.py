import json
import os
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "marker"))

from jobrun import checklist as cl  # noqa: E402
from jobrun import claude_step as cs  # noqa: E402
from jobrun import runner  # noqa: E402
from jobrun import steps_scene as ss  # noqa: E402
import projects  # noqa: E402

STUB = os.path.join(HERE, "stub_claude.py")
STEP = {s.id: s for s in cl.CLEAN_STEPS}
MOVIE = "Film (2001).mkv"
ALL_LEAVE = dict(nudity="leave", sex_seen="leave", hot_heavy="leave", sex_heard="leave")


def filters(**values):
    prof = projects.defaults()
    for k, v in values.items():
        prof["scenes"][k]["value"] = v
    return prof


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = os.path.join(self._tmp.name, "work")
        self.root = os.path.join(self.work, "projects")
        self.slug = "film-2001"
        os.makedirs(os.path.join(self.root, self.slug))
        with open(os.path.join(self.root, self.slug, "project.json"), "w") as f:
            json.dump({"title": "Film (2001)", "slug": self.slug, "rev": 4, "marks": [],
                       "filters": filters(),
                       "job": {"state": "running", "step": "", "log": [],
                               "needs": ["older need"]}}, f)
        self.projdir = os.path.join(self.root, self.slug, "runs", "req1")
        os.makedirs(self.projdir)
        self.plan = os.path.join(self._tmp.name, "plan.json")
        self.calls = os.path.join(self._tmp.name, "calls.json")
        env = {"CLAUDE_BIN": STUB, "STUB_PLAN": self.plan, "STUB_CALLS": self.calls,
               "JOB_WORK": self.work}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cl.restore, cl.snapshot())
        saved_impls = dict(runner.IMPLS)
        self.addCleanup(lambda: (runner.IMPLS.clear(), runner.IMPLS.update(saved_impls)))
        runner._load_impls()
        self.req = {"kind": "clean", "slug": self.slug, "movie": MOVIE,
                    "filters": filters(), "root": self.root, "projdir": self.projdir,
                    "request_id": "req1"}

    def set_plan(self, *actions):
        with open(self.plan, "w") as f:
            json.dump(list(actions), f)

    def ncalls(self):
        if not os.path.exists(self.calls):
            return 0
        with open(self.calls) as f:
            return len(json.load(f))

    def record(self, sid, data):
        cl.record(self.projdir, STEP[sid], data)

    def run_step(self, sid, req=None):
        data = runner.IMPLS[sid](self.projdir, req or self.req)
        self.record(sid, data)
        return data

    def project(self):
        return projects.load(self.root, self.slug)


class CandidatesTest(Base):
    def test_candidates_union_merges_within_10s(self):
        scan = [{"kind": "STRONG", "start": 100.0, "end": 130.0, "body": 0.8, "n": 5,
                 "notes": ["[moaning]"]},
                {"kind": "SOUND", "start": 600.0, "end": 604.0, "body": 0, "n": 0,
                 "notes": ["[panting]"]}]
        vit = [{"t0": 138.0, "t1": 150.0, "max": 0.9, "n": 12},   # 8 s after scan: merged
               {"t0": 161.0, "t1": 162.0, "max": 0.7, "n": 1},    # 11 s after: separate
               {"t0": 590.0, "t1": 595.0, "max": 0.65, "n": 5}]   # 5 s before sound: merged
        guide = [{"text": "sex scene, about 40 min in", "sources": ["IMDb"], "category": "sex_seen", "t0": 2400},
                 {"text": "nudity after the wedding", "sources": ["Kids-In-Mind"]}]
        out = ss.merge_candidates(scan, vit, guide)
        self.assertEqual([(c["t0"], c["t1"]) for c in out],
                         [(100.0, 150.0), (161.0, 162.0), (590.0, 604.0),
                          (2400.0 - ss.GUIDE_PAD, 2400.0 + ss.GUIDE_PAD)])
        self.assertEqual([c["id"] for c in out], ["c001", "c002", "c003", "c004"])
        self.assertEqual(out[0]["why"], ["picture", "sound", "vit"])
        self.assertEqual(out[1]["why"], ["vit"])
        self.assertEqual(out[2]["why"], ["sound", "vit"])
        self.assertEqual(out[3]["why"], ["guide"])
        self.assertIn("[moaning]", out[0]["notes"])
        self.assertIn("guide: sex scene, about 40 min in", out[3]["notes"])
        # the untimed guide item made no candidate
        self.assertFalse(any("wedding" in n for c in out for n in c["notes"]))

    def test_long_chain_split_at_largest_gaps(self):
        """I4: a merged chain over 120 s is split at its largest internal gap(s); each piece
        keeps its own why, notes and evidence (R37)."""
        # run 4's c001: hits every few seconds over 137 s, the widest gap (9 s) at 60..69
        scan = [{"kind": "SOUND", "start": 0.0, "end": 5.0, "body": 0, "n": 0,
                 "notes": ["[moans]"]},
                {"kind": "SOUND", "start": 12.0, "end": 20.0, "body": 0, "n": 0},
                {"kind": "SOUND", "start": 25.0, "end": 60.0, "body": 0, "n": 0},
                {"kind": "STRONG", "start": 69.0, "end": 100.0, "body": 0.8, "n": 4},
                {"kind": "PICTURE", "start": 106.0, "end": 137.0, "body": 0.3, "n": 2}]
        out = ss.merge_candidates(scan, [], [])
        self.assertEqual([(c["id"], c["t0"], c["t1"]) for c in out],
                         [("c001", 0.0, 60.0), ("c002", 69.0, 137.0)])
        self.assertEqual([c["evidence"] for c in out], [False, True])
        self.assertEqual([c["why"] for c in out], [["sound"], ["picture", "sound"]])
        self.assertEqual(out[0]["notes"], ["[moans]"])
        self.assertNotIn("notes", out[1])
        # a 400 s chain of 8 s hits 2..9 s apart: every piece <= 120 s, nothing lost
        t, scan = 0.0, []
        for k in range(40):
            scan.append({"kind": "PICTURE", "start": t, "end": t + 8.0, "body": 0.7, "n": 2})
            t += 8.0 + 2 + (k * 7) % 8
        out = ss.merge_candidates(scan, [], [])
        self.assertGreater(len(out), 3)
        self.assertTrue(all(c["t1"] - c["t0"] <= ss.MAX_CANDIDATE for c in out))
        self.assertEqual((out[0]["t0"], out[-1]["t1"]), (0.0, round(scan[-1]["end"], 1)))
        self.assertEqual([c["id"] for c in out], ["c%03d" % i for i in range(1, len(out) + 1)])

    def test_long_chain_without_a_real_gap_stays_one_piece(self):
        """I4 re-review: overlapping parts are never split into nested/overlapping candidates."""
        scan = [{"kind": "STRONG", "start": 600.0, "end": 610.0, "body": 0.8, "n": 3}]
        guide = [{"text": "sex scene", "sources": ["IMDb"], "t0": 600, "t1": 620}]
        out = ss.merge_candidates(scan, [], guide)
        self.assertEqual([(c["t0"], c["t1"], c["evidence"]) for c in out],
                         [(540.0, 680.0, True)])
        self.assertEqual(out[0]["why"], ["picture", "sound", "guide"])
        scan = [{"kind": "PICTURE", "start": 0.0, "end": 100.0, "body": 0.7, "n": 2},
                {"kind": "PICTURE", "start": 50.0, "end": 150.0, "body": 0.3, "n": 2}]
        out = ss.merge_candidates(scan, [], [])
        self.assertEqual([(c["t0"], c["t1"], c["evidence"]) for c in out], [(0.0, 150.0, True)])

    def test_vit_only_hit_becomes_candidate(self):
        self.record("scan", {"ok": True, "candidates": []})
        self.record("scan2", {"ok": True, "fps": 1.0, "thr": 0.6, "frames": 7200,
                              "hits": 1, "ranges": [{"t0": 3000.0, "t1": 3001.0,
                                                     "max": 0.61, "n": 1}]})
        self.record("guides", {"ok": True, "sites_tried": ["a", "b", "c", "d"], "items": []})
        data = self.run_step("candidates")
        self.assertEqual(data["candidates"],
                         [{"id": "c001", "t0": 3000.0, "t1": 3001.0, "why": ["vit"],
                           "notes": ["vit max 0.61"], "evidence": False}])  # n=1

    def test_candidates_carry_evidence(self):
        """Ruling R37: STRONG, PICTURE body >= 0.6 or a ViT range is real evidence."""
        scan = [{"kind": "STRONG", "start": 100.0, "end": 110.0, "body": 0.3, "n": 2},
                {"kind": "PICTURE", "start": 300.0, "end": 310.0, "body": 0.6, "n": 3},
                {"kind": "PICTURE", "start": 500.0, "end": 510.0, "body": 0.59, "n": 3},
                {"kind": "SOUND", "start": 700.0, "end": 704.0, "body": 0, "n": 0},
                {"kind": "PICTURE", "start": 900.0, "end": 905.0, "body": 0.4, "n": 1}]
        vit = [{"t0": 912.0, "t1": 914.0, "max": 0.7, "n": 2},          # merged into 900
               {"t0": 1200.0, "t1": 1201.0, "max": 0.93, "n": 1}]       # one frame only
        guide = [{"text": "nudity", "sources": ["IMDb"], "t0": 1500}]
        out = ss.merge_candidates(scan, vit, guide)
        self.assertEqual([c["evidence"] for c in out],
                         [True, True, False, False, True, False, False])
        v = STEP["candidates"].validate
        self.assertEqual(v({"ok": True, "candidates": out}, self.projdir), [])
        old = [{k: x for k, x in c.items() if k != "evidence"} for c in out]
        self.assertEqual(v({"ok": True, "candidates": old}, self.projdir), [])  # older runs
        self.assertTrue(v({"ok": True, "candidates": [dict(out[0], evidence="yes")]},
                          self.projdir))

    def test_scan2_only_candidate_needs_two_frames_for_a_leave_mark(self):
        """A confident leave on a 1-frame ViT candidate stands; on 2 frames Ed's cut wins."""
        from jobrun import steps_draft as sd
        actions = {"nudity": "cut"}
        a = {"id": "c001", "action": "leave", "category": "nudity", "start": 561.0,
             "end": 562.0, "reason": "nothing found", "conf": 0.95, "unsure": False}
        for n, want in ((1, []), (2, [("C", True)])):
            cands = ss.merge_candidates([], [{"t0": 561.0, "t1": 562.0, "max": 0.93, "n": n}],
                                        [])
            marks, _ = sd.review_marks([a], actions, sd.evidence_of(cands))
            self.assertEqual([(m["mode"], m["unsure"]) for m in marks], want)

    def test_zero_candidates_is_valid(self):
        self.record("scan", {"ok": True, "candidates": []})
        self.record("scan2", {"ok": True, "fps": 1.0, "thr": 0.6, "frames": 10,
                              "hits": 0, "ranges": []})
        self.record("guides", {"ok": True, "sites_tried": ["a", "b", "c", "d"], "items": []})
        self.assertEqual(self.run_step("candidates")["candidates"], [])

    def test_candidates_validator_rejects_bad_rows(self):
        v = STEP["candidates"].validate
        good = {"id": "c001", "t0": 1.0, "t1": 2.0, "why": ["vit"]}
        self.assertEqual(v({"ok": True, "candidates": [good]}, self.projdir), [])
        self.assertTrue(v({"ok": True, "candidates": [dict(good, t1=1.0)]}, self.projdir))
        self.assertTrue(v({"ok": True, "candidates": [dict(good, why=["eyes"])]}, self.projdir))
        self.assertTrue(v({"ok": True, "candidates": [good, good]}, self.projdir))


class TitleQueryTest(unittest.TestCase):
    def test_episode_name_gives_series_and_sxxexx(self):
        self.assertEqual(ss.title_query("Crystal Lake - S01E06 - Kill Them, Mommy WEBDL-1080p.mkv"),
                         "Crystal Lake S01E06")
        self.assertEqual(ss.title_query("Crystal.Lake.S01E06.1080p.mkv"), "Crystal Lake S01E06")
        self.assertEqual(ss.title_query("Crystal Lake S01E06"), "Crystal Lake S01E06")

    def test_movie_name_unchanged(self):
        self.assertEqual(ss.title_query("Film (2001).mkv"), "Film")
        self.assertEqual(ss.title_query("The.Big.Film.2001.1080p.mkv"), "The Big Film")
        self.assertEqual(ss.title_query("No Year Here.mkv"), "No Year Here")


class GuidesTest(Base):
    def test_guides_valid_with_4_sites_and_no_items(self):
        self.set_plan({"write": {"ok": True, "items": [],
                                 "sites_tried": ["IMDb", "Kids-In-Mind", "CSM", "Movieguide"]}})
        data = self.run_step("guides")
        self.assertEqual(data["items"], [])
        self.assertEqual(data["needs"], [ss.NO_GUIDE_NEED])
        self.assertEqual(ss.NO_GUIDE_NEED, "NOT DONE: parents-guide check, no guide lists this film; scene list is from the detectors only.")
        proj = self.project()
        self.assertEqual(proj["job"]["needs"], ["older need", ss.NO_GUIDE_NEED])
        self.assertEqual(proj["guide_items"], [])
        self.assertEqual(proj["rev"], 4)
        v = STEP["guides"].validate
        self.assertTrue(v({"ok": True, "items": [], "sites_tried": ["IMDb", "CSM", "x"]},
                          self.projdir))
        self.assertTrue(v({"ok": True, "items": [], "sites_tried": ["a", "a", "a", "a"]},
                          self.projdir))
        self.assertEqual(v({"ok": True, "sites_tried": ["IMDb"],
                            "items": [{"text": "nudity", "sources": ["IMDb"],
                                       "category": "nudity"}]},
                           self.projdir), [])
        no_cat = {"ok": True, "sites_tried": ["IMDb"],
                  "items": [{"text": "nudity", "sources": ["IMDb"]}]}
        self.assertTrue(v(no_cat, self.projdir))          # live: category required
        self.assertEqual(STEP["guides"].validate_recorded(no_cat, self.projdir), [])  # resume
        self.assertTrue(v({"ok": True, "sites_tried": ["IMDb"],
                           "items": [{"text": "nudity", "sources": ["IMDb"], "t0": "40m"}]},
                          self.projdir))
        # the prompt got the title and file, and the answer went to scratch/
        with open(self.calls) as f:
            prompt = json.load(f)[0]["argv"][1]
        self.assertIn("Movie: Film (2001)", prompt)
        self.assertIn(os.path.join(self.projdir, "scratch", "guides.json"), prompt)


    def test_guides_write_project_guide_items(self):
        items = [{"text": "sex scene, about 40 min in", "sources": ["IMDb"], "category": "sex_seen", "t0": 2400},
                 {"text": "nudity after the wedding", "sources": ["CSM"], "category": "nudity"}]
        self.set_plan({"write": {"ok": True, "sites_tried": ["IMDb", "CSM"], "items": items,
                                 "skipped": ss.SKIPPED}})
        data = self.run_step("guides")
        self.assertEqual(data["needs"], [])
        self.assertNotIn("skipped", data)
        proj = self.project()
        self.assertEqual(proj["guide_items"],
                         [dict(items[0], found_mark_id=None), dict(items[1], found_mark_id=None)])
        self.assertEqual(proj["job"]["needs"], ["older need"])
        self.assertEqual(proj["rev"], 4)

    def test_bad_guides_answer_does_not_touch_project(self):
        self.set_plan({"write": {"ok": True, "sites_tried": ["IMDb"], "items": []}})
        with self.assertRaises(cl.Invalid):
            runner.IMPLS["guides"](self.projdir, self.req)
        self.assertEqual(self.project()["job"]["needs"], ["older need"])
        self.assertNotIn("guide_items", self.project())


class AllLeaveTest(Base):
    def test_all_leave_skips_scene_steps_but_not_subs(self):
        req = dict(self.req, filters=filters(**ALL_LEAVE))
        self.set_plan({"write": {"ok": True, "sites_tried": [], "items": []}})
        with mock.patch.object(ss, "_run", side_effect=AssertionError("ran")):
            for sid in ("guides", "scan", "scan2", "candidates", "review"):
                data = self.run_step(sid, req)
                self.assertEqual(data["skipped"], "all scene types on Leave", sid)
        self.assertEqual(self.ncalls(), 0)
        self.assertEqual(self.project()["job"]["needs"], ["older need"])
        with mock.patch.object(ss, "IN_DIR", self._tmp.name), \
                mock.patch.object(ss, "_post", side_effect=OSError("down")):
            data = self.run_step("subs", req)
        self.assertNotIn("skipped", data)
        self.assertIsNone(data["srt"])

    def test_unskipped_steps_cannot_pass_as_skipped(self):
        v = STEP["guides"].validate
        self.assertTrue(v({"ok": True, "sites_tried": [], "items": []}, self.projdir))
        self.assertTrue(STEP["scan2"].validate({"ok": True, "frames": 0, "ranges": []},
                                               self.projdir))
        self.assertEqual(STEP["scan2"].validate({"ok": True, "frames": 0, "ranges": [],
                                                 "skipped": ss.SKIPPED}, self.projdir), [])


class SubsTest(Base):
    def setUp(self):
        super().setUp()
        self.vin = os.path.join(self._tmp.name, "in")
        self.finds = os.path.join(self._tmp.name, "finds")
        os.makedirs(self.vin)
        self.api = []

        def post(path, body):
            self.api.append((path, body))
            return {"id": "j1"}

        def get(path):
            return self.jobs.pop(0) if self.jobs else {"state": "done", "msg": "none"}
        self.jobs = []
        for name, val in (("IN_DIR", self.vin), ("FINDS_DIR", self.finds),
                          ("_post", post), ("_get", get), ("_sleep", lambda s: None)):
            p = mock.patch.object(ss, name, val)
            p.start()
            self.addCleanup(p.stop)

    def test_subs_null_adds_needs(self):
        rev = self.project()["rev"]
        data = self.run_step("subs")
        self.assertIsNone(data["srt"])
        line = ss.no_subs_need("yts-subs, OpenSubtitles")
        self.assertEqual(data["needs"], [line])
        self.assertEqual(line, "NOT DONE: sex-sound scan, no hearing-impaired captions found "
                         "(tried: yts-subs, OpenSubtitles). Add a .srt with [sound] notes next to "
                         "the movie and press Retry to run it.")
        self.assertEqual([p for p, _ in self.api], ["/api/sub_fetch"])
        proj = self.project()
        self.assertEqual(proj["job"]["needs"], ["older need", line])
        self.assertEqual(proj["rev"], rev)
        # running it again does not add the line twice
        ss.add_needs(self.root, self.slug, [line])
        self.assertEqual(self.project()["job"]["needs"], ["older need", line])

    def test_subs_null_names_the_sources_the_fetch_tried(self):
        self.jobs = [{"state": "error", "msg": "no captions (tried: yts-subs, OpenSubtitles TV)"}]
        data = self.run_step("subs")
        self.assertEqual(data["needs"], [ss.no_subs_need("yts-subs, OpenSubtitles TV")])
        self.assertEqual(ss.validate_subs(data, self.projdir), [])
        self.assertTrue(ss.validate_subs(dict(data, needs=["unrelated"]), self.projdir))

    def test_subs_null_when_fetch_did_not_run_says_so(self):
        def boom(path, body):
            raise OSError("down")
        with mock.patch.object(ss, "_post", boom):
            data = self.run_step("subs")
        self.assertEqual(data["needs"], [ss.no_subs_need("none, caption fetch did not run")])
        self.assertIn("(tried: none, caption fetch did not run)", data["needs"][0])
        self.assertNotIn("yts-subs", data["needs"][0])

    def test_old_recorded_subs_output_still_validates_on_resume(self):
        old = {"ok": True, "srt": None, "hi": False, "shift": 0.0, "drift": 0.0, "notes": "",
               "needs": ["subtitles need clicks: sound scan skipped"]}
        self.assertTrue(ss.validate_subs(old, self.projdir))
        self.assertEqual(ss.RESUME_VALIDATORS["subs"](old, self.projdir), [])

    def test_subs_found_are_aligned_and_cached(self):
        srt = "1\n00:00:01,000 --> 00:00:02,000\n[moans] [gasps] [panting] (sighs) [music]\n"
        with open(os.path.join(self.vin, "Film (2001).en.hi.srt"), "w") as f:
            f.write(srt)
        self.jobs = [{"state": "done", "shift": 1.5, "drift": 0.0001, "msg": "matched"}]
        data = self.run_step("subs")
        self.assertEqual(data["srt"], os.path.join(self.vin, "Film (2001).en.hi.srt"))
        self.assertEqual((data["shift"], data["drift"]), (1.5, 0.0001))
        self.assertEqual(data["needs"], [])
        self.assertEqual([p for p, _ in self.api], ["/api/align_subs"])
        # same cache file scenefind reads, so the scan step does not align again
        with open(os.path.join(self.finds, "Film_2001", "align.json")) as f:
            self.assertEqual(json.load(f)["name"], "Film (2001).en.hi.srt")

    def test_subs_result_kept_on_the_project_for_later_jobs(self):
        with open(os.path.join(self.vin, "Film (2001).en.hi.srt"), "w") as f:
            f.write("1\n00:00:01,000 --> 00:00:02,000\n[moans] [gasps] [panting] (sighs) [music]\n")
        self.jobs = [{"state": "done", "shift": 1.5, "drift": 0.0001, "msg": "matched"}]
        rev = self.project()["rev"]
        self.run_step("subs")
        proj = self.project()
        self.assertEqual(proj["subs"], {"srt": os.path.join(self.vin, "Film (2001).en.hi.srt"),
                                        "hi": True, "shift": 1.5, "drift": 0.0001,
                                        "alignment_ok": True})
        self.assertEqual(proj["rev"], rev)
        # a failed time match is kept as such: lucky must not use the 0 shift
        os.remove(os.path.join(self.finds, "Film_2001", "align.json"))
        self.jobs = [{"state": "error", "msg": "no match"}]
        self.run_step("subs")
        self.assertIs(self.project()["subs"]["alignment_ok"], False)


FAKE_SCENEFIND = textwrap.dedent("""
    import json, os, sys
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "argv.json"), "w") as f:
        json.dump(sys.argv[1:], f)
    out = os.path.join(here, "finds", "Film_2001")
    os.makedirs(out, exist_ok=True)
    json.dump({"samples": [[1.0, 0.5]]}, open(os.path.join(out, "scan.json"), "w"))
    json.dump([{"start": 5, "end": 9, "note": "moans"}], open(os.path.join(out, "sound.json"), "w"))
    json.dump([{"kind": "STRONG", "start": 1.0, "end": 9.0, "body": 0.7, "n": 3,
                "notes": ["moans"], "sheet": "sheets/01.jpg", "step": 0.5, "sheet_from": 0}],
              open(os.path.join(out, "candidates.json"), "w"))
    sys.exit(int(os.environ.get("FAKE_RC", "0")))
""")

FAKE_SCAN2 = textwrap.dedent("""
    import json, sys
    movie, out, fps, thr = sys.argv[1:5]
    scores = [[0.0, 0.1], [1.0, 0.7], [2.0, 0.8], [3.0, 0.1]]
    json.dump({"video": movie, "fps": float(fps), "thr": float(thr), "frames": 4,
               "scores": scores, "done": True}, open(out, "w"))
""")


class ScanTest(Base):
    def setUp(self):
        super().setUp()
        self.sfdir = os.path.join(self._tmp.name, "sf")
        os.makedirs(self.sfdir)
        self.sf = os.path.join(self.sfdir, "scenefind.py")
        with open(self.sf, "w") as f:
            f.write(FAKE_SCENEFIND)
        p = mock.patch.object(ss, "SCENEFIND", self.sf)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(ss, "FINDS_DIR", os.path.join(self.sfdir, "finds"))
        p.start()
        self.addCleanup(p.stop)
        self.vin = os.path.join(self._tmp.name, "in")
        os.makedirs(self.vin)
        self.movie_file = os.path.join(self.vin, MOVIE)
        with open(self.movie_file, "wb") as f:
            f.write(b"movie")
        p = mock.patch.object(ss, "IN_DIR", self.vin)
        p.start()
        self.addCleanup(p.stop)

    def argv(self):
        with open(os.path.join(self.sfdir, "argv.json")) as f:
            return json.load(f)

    def test_scan_copies_candidates_times_only(self):
        data = self.run_step("scan")
        self.assertEqual(self.argv(), [MOVIE, "--max", "999"])
        self.assertEqual((data["kept"], data["left_out"]), (1, 0))
        self.assertEqual(data["candidates"], [{"kind": "STRONG", "start": 1.0, "end": 9.0,
                                               "body": 0.7, "n": 3, "notes": ["moans"]}])
        self.assertEqual(data["scan_json"],
                         os.path.join(self.sfdir, "finds", "Film_2001", "scan.json"))
        # a second run reuses the picture scan the runner kept for this very file
        self.run_step("scan")
        cache = os.path.join(self.sfdir, "finds", ss.cache_slug(MOVIE), "scan.json")
        self.assertEqual(self.argv(), [MOVIE, "--max", "999", "--scan-json", cache])

    def test_scan_cache_needs_same_name_size_and_mtime(self):
        # I3: a picture scan is reused only for the file it was made from
        self.run_step("scan")
        meta = os.path.join(self.sfdir, "finds", ss.cache_slug(MOVIE), "scan.meta.json")
        with open(meta) as f:
            self.assertEqual(json.load(f)["movie"], MOVIE)
        with open(self.movie_file, "ab") as f:  # replaced by another cut / another file
            f.write(b"more")
        self.run_step("scan")
        self.assertNotIn("--scan-json", self.argv())

    def test_scan_never_reuses_another_films_scan(self):
        # I3: scenefind's own folder (40-char slug) can hold another film's scan.json
        out = os.path.join(self.sfdir, "finds", "Film_2001")
        os.makedirs(out)
        with open(os.path.join(out, "scan.json"), "w") as f:
            json.dump({"samples": [[1.0, 0.9]]}, f)
        self.run_step("scan")
        self.assertNotIn("--scan-json", self.argv())

    def test_cache_slug_is_unique_past_40_chars(self):
        a = "The Very Long Title Of A Film Part One Two (2001).mkv"
        b = "The Very Long Title Of A Film Part One Two (2003).mkv"
        self.assertEqual(ss.finds_slug(a), ss.finds_slug(b))  # scenefind's folder clashes
        self.assertNotEqual(ss.cache_slug(a), ss.cache_slug(b))

    def test_scan_records_left_out_from_report(self):
        report = os.path.join(self.sfdir, "finds", "Film_2001", "report.md")
        os.makedirs(os.path.dirname(report))
        with open(report, "w") as f:
            f.write("# report\n\n12 lower-ranked candidates were left out (raise --max).\n")
        self.assertEqual(self.run_step("scan")["left_out"], 12)

    def test_scan_failure_is_invalid(self):
        with mock.patch.dict(os.environ, {"FAKE_RC": "3"}):
            with self.assertRaises(cl.Invalid) as e:
                runner.IMPLS["scan"](self.projdir, self.req)
        self.assertIn("exit 3", str(e.exception))


class Scan2Test(Base):
    def test_scan2_ranges_from_scores(self):
        scores = [[0, 0.1], [1, 0.7], [2, 0.65], [3, 0.2], [5, 0.61], [10, 0.9], [11, 0.59],
                  [20, 0.6]]
        self.assertEqual(ss.vit_ranges(scores, thr=0.6, gap=3.0, step=1.0),
                         [{"t0": 1.0, "t1": 6.0, "max": 0.7, "n": 3},
                          {"t0": 10.0, "t1": 11.0, "max": 0.9, "n": 1},
                          {"t0": 20.0, "t1": 21.0, "max": 0.6, "n": 1}])
        self.assertEqual(ss.vit_ranges([[0, 0.2]]), [])

    def test_scan2_step_runs_script_and_records_ranges(self):
        script = os.path.join(self._tmp.name, "scan2.py")
        with open(script, "w") as f:
            f.write(FAKE_SCAN2)
        with mock.patch.object(ss, "scan2_argv",
                               lambda movie, out, fps, thr:
                               [sys.executable, script, movie, out, str(fps), str(thr)]):
            data = self.run_step("scan2")
        self.assertEqual(data["frames"], 4)
        self.assertEqual(data["ranges"], [{"t0": 1.0, "t1": 3.0, "max": 0.8, "n": 2}])
        self.assertNotIn("scores", data)

    def test_scan2_argv_uses_container_paths(self):
        out = os.path.join(self.projdir, "scratch", "scan2.json")
        argv = ss.scan2_argv("/videos/in/movies/" + MOVIE, out, 1.0, 0.6)
        self.assertEqual(argv[:4], ["docker", "exec", "video-editor", "nice"])
        self.assertIn("/work/tools/scan2.py", argv)
        self.assertEqual(argv[-4:], ["/videos/in/movies/" + MOVIE,
                                     "/work/projects/film-2001/runs/req1/scratch/scan2.json",
                                     "1", "0.6"])

    def test_scan2_ranges_without_frames_is_an_empty_result(self):
        import importlib.util
        import io
        import sys as _sys
        spec = importlib.util.spec_from_file_location(
            "scan2_under_test", os.path.join(os.path.dirname(ss.__file__), "..", "scan2.py"))
        stubs = {"numpy": mock.MagicMock(), "onnxruntime": mock.MagicMock()}
        with mock.patch.dict(_sys.modules, stubs):
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        out = os.path.join(self.projdir, "scan2-empty.json")

        def popen(cmd, stdout=None):
            return mock.Mock(stdout=io.BytesIO(b""), wait=lambda: 0)
        with mock.patch.object(mod.subprocess, "Popen", popen):
            self.assertEqual(mod.main(["/v.mp4", out, "2", "0.6", "1.00-1.20,5.00-5.30"]), 0)
            with open(out) as f:
                data = json.load(f)
            self.assertEqual((data["scores"], data["done"], data["ranges"]),
                             ([], True, [[1.0, 1.2], [5.0, 5.3]]))
            self.assertTrue(ss._scan2_done(data, "/v.mp4", 2.0, [[1.0, 1.2], [5.0, 5.3]]))
            self.assertEqual(mod.main(["/v.mp4", out + "2", "2", "0.6"]), 2)  # whole film: still an error

    def test_scan2_argv_and_done_take_ranges(self):
        out = os.path.join(self.projdir, "scratch", "scan2.json")
        argv = ss.scan2_argv("/v.mp4", out, 2.0, 0.6, [[1.0, 2.5], [10.0, 12.0]])
        self.assertEqual(argv[-1], "1.00-2.50,10.00-12.00")
        done = {"done": True, "video": "/v.mp4", "fps": 2.0, "scores": [],
                "ranges": [[1.0, 2.5]]}
        self.assertTrue(ss._scan2_done(done, "/v.mp4", 2.0, [[1.0, 2.5]]))
        self.assertFalse(ss._scan2_done(done, "/v.mp4", 2.0))          # whole needs no ranges
        self.assertFalse(ss._scan2_done(dict(done, ranges=None), "/v.mp4", 2.0, [[1.0, 2.5]]))
        self.assertTrue(ss._scan2_done(dict(done, ranges=None), "/v.mp4", 2.0))


class ReviewTest(Base):
    def cands(self, n):
        self.record("guides", {"ok": True, "sites_tried": ["a", "b", "c", "d"], "items": []})
        self.record("candidates", {"ok": True, "candidates": [
            {"id": "c%03d" % i, "t0": 10.0 * i, "t1": 10.0 * i + 5, "why": ["vit"]}
            for i in range(1, n + 1)]})

    def test_review_skipped_when_all_leave(self):
        self.cands(3)
        stale = cs.ids_path(self.projdir, "review")
        os.makedirs(os.path.dirname(stale), exist_ok=True)
        with open(stale, "w") as f:
            json.dump(["c001"], f)
        req = dict(self.req, filters=filters(**ALL_LEAVE))
        data = self.run_step("review", req)
        self.assertEqual((data["ok"], data["answers"]), (True, []))
        self.assertNotIn("decisions", data)
        self.assertFalse(os.path.exists(stale))
        self.assertEqual(self.ncalls(), 0)

    def test_review_asks_every_candidate(self):
        self.cands(10)
        self.set_plan({"answer_all": True})
        req = dict(self.req, filters=filters(nudity="leave"))  # one non-leave: not skipped
        data = self.run_step("review", req)
        self.assertEqual([a["id"] for a in data["answers"]],
                         ["c%03d" % i for i in range(1, 11)])
        self.assertEqual(self.ncalls(), 2)
        with open(self.calls) as f:
            prompt = json.load(f)[0]["argv"][1]
        self.assertIn("/videos/in/movies/" + MOVIE, prompt)
        self.assertIn('"nudity": "leave"', prompt)
        self.assertIn(cl.out_path(self.projdir, STEP["guides"]), prompt)

    def test_review_batch_has_no_evidence_field(self):
        self.cands(2)
        data = cs._read_json(cl.out_path(self.projdir, STEP["candidates"]))
        for c in data["candidates"]:
            c["evidence"] = True
        cl.record(self.projdir, STEP["candidates"], data)
        self.set_plan({"answer_all": True})
        self.run_step("review", dict(self.req, filters=filters(nudity="leave")))
        batch = cs._read_json(os.path.join(self.projdir, "scratch", "review-b01-in.json"))
        self.assertEqual([sorted(it) for it in batch["items"]], [["id", "t0", "t1", "why"]] * 2)
        kept = cs._read_json(cl.out_path(self.projdir, STEP["candidates"]))["candidates"]
        self.assertTrue(all(c["evidence"] for c in kept))


class LoadImplsTest(Base):
    def test_load_impls_registers_scene_steps_and_batch_validators(self):
        for sid in ("guides", "subs", "scan", "scan2", "candidates", "review"):
            self.assertIn(sid, runner.IMPLS)
            self.assertIn(sid, cl.VALIDATORS)
        self.assertIn("notes", cl.VALIDATORS)


if __name__ == "__main__":
    unittest.main()
