# I'm Feeling Lucky Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Start job option where Claude also does Ed's review (flags, wrong cuts, story moments), sends notes, and then either hands off to Ed with a report or renders by itself.

**Architecture:** A new request kind `lucky` is queued by the clean job's report when the clean request has `lucky: true`. It runs `LUCKY_STEPS`: a Claude review step that changes marks, the existing notes steps (marks, blur, draft, verify_mutes, verify_picture), a one-pass Claude recheck of new flags, and the report. When the lucky request has `auto_render: true`, the runner queues the render (`projects.queue_render`) after the lucky job finishes.

**Tech Stack:** Python 3.13 stdlib (unittest), the jobrun runner, the mark tool (server.py, projects.py, review-ui.js with node --test).

**Spec:** docs/superpowers/specs/2026-12-16-im-feeling-lucky-design.md

## Global Constraints

- (Changed by Ed 2026-12-16: lines and notes may describe what is on screen; Ed is never shown nude frames.) Every Claude-written note goes through `reasons.clean_story` (length and empty checks).
- A lucky job never changes or deletes a mark with `by` other than `"claude"`, nor any mark with status `"ok"` or `"done"`.
- Unsure = cut (Ed). The report lists each unsure cut.
- Checkbox copy is exactly "I'm feeling lucky" and "Auto render". Both are off every time the Start job picker opens, and Auto render shows only while I'm feeling lucky is ticked.
- `auto_render` is ignored unless `lucky` is true.
- Approve & render stays Tailscale-only. Auto render is queued only by the runner (never from the page), through `projects.queue_render(root, slug, rev, approval.blockers)`.
- Report lines start with "Lucky: " and use m:ss times (`steps_draft.mmss`).
- Tests: `cd tools/jobrun && python3 -m unittest discover -s tests`, `cd tools/marker && python3 -m unittest discover -s tests` and `cd tools/marker && node --test tests/*.mjs` all pass after every task.
- Commit trailer:
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`
  `Claude-Session: https://claude.ai/code/session_01WpudYQXukfpSDBvBzwjm1s`

## Review Focus

- Lucky item set is empty (a clean film): lucky_review asks Claude nothing, makes no changes, and the job still runs to its report. Test in Task 3.
- Ed changes marks while the lucky job is queued: apply works on the live marks under the lock, and an item whose mark is gone or now Ed-touched is skipped. Test in Task 2.
- The split window Claude returns is outside the cut, inverted, or shorter than 1 s: the cut is kept whole and the line says so. Test in Task 2.
- Auto render refused (blockers, or the rev moved): the job ends ready with a Needs line "Auto render not started: <error>", and nothing crashes. Test in Task 4.
- The runner is restarted mid-lucky job: the steps resume like any job, and a finished lucky_review is not re-asked or re-applied (its recorded output is reused). Test in Task 3.

---

### Task 1: Plumbing for the lucky kind

**Files:**
- Modify: `tools/marker/projects.py` (`queue_request` accepts `'lucky'`)
- Modify: `tools/marker/server.py` (`/api/job` takes `lucky`, `auto_render`)
- Modify: `tools/jobrun/checklist.py` (`LUCKY_STEPS`)
- Modify: `tools/jobrun/runner.py` (`STEPS["lucky"]`), `tools/jobrun/verify.py` (its kind→steps map; the rescan cache used for `"lucky"` as for `"notes"`)
- Test: `tools/marker/tests/test_server_jobs.py`, `tools/marker/tests/test_projects.py`, `tools/jobrun/tests/test_runner.py`

**Interfaces:**
- Produces: `cl.LUCKY_STEPS` with ids in order `lucky_review, marks, blur, draft, verify_mutes, verify_picture, lucky_recheck, report`. Kinds: lucky_review `batch`, lucky_recheck `batch`; the others have the same kind and heavy flag as in NOTES_STEPS. A clean request body may carry `lucky: bool` and `auto_render: bool`.

- [ ] Step 1: Failing tests:
  - `test_job_carries_lucky_flags`: POST /api/job with `lucky: true, auto_render: true` → the queued clean request has both true.
  - With `lucky: false, auto_render: true` → `auto_render` is false.
  - Omitted → both false.
  - `test_job_lucky_must_be_bool`: `lucky: "yes"` → 400.
  - `test_queue_request_lucky_kind`: `projects.queue_request(root, 'lucky', slug, {})` writes `...-lucky.json`.
  - `test_lucky_steps_order`: `[s.id for s in cl.LUCKY_STEPS]` equals the list above, and `runner.STEPS["lucky"] is cl.LUCKY_STEPS`.
- [ ] Step 2: Run them: they FAIL.
- [ ] Step 3: Implement. Grep every `req.get("kind")` / `kind ==` in jobrun and make each one treat `"lucky"` like `"notes"` where the code means "a job that re-drafts an existing project". Two exceptions: `marks_impl` keeps returning empty for non-clean jobs, and the rescan cache is used for lucky too. List each site you changed in the report.
- [ ] Step 4: All three suites PASS.
- [ ] Step 5: Commit "lucky: request kind, LUCKY_STEPS, /api/job flags".

### Task 2: Pure decisions — `tools/jobrun/lucky.py`

**Files:**
- Create: `tools/jobrun/lucky.py`
- Test: `tools/jobrun/tests/test_lucky.py`

**Interfaces:**
- Consumes: `verify.LEFT_NOTE` (the note on "possible nudity left in" N marks), `reasons.clean_story`, `steps_draft.mmss`, `projects._new_id`.
- Produces:
  - `lucky_items(marks) -> list[dict]`: one item per reviewable mark, in time order: `{"id", "kind", "start", "end", "category"}`.
    - kind `"flag"`: an N mark by claude with note == LEFT_NOTE.
    - kind `"leave_cut"`: a C mark by claude whose reason ends with ": Claude would leave".
    - kind `"story_cut"`: a C mark by claude with a non-empty `story` field.
    - Excluded: marks whose status is ok/done, and marks not by claude.
  - `apply_lucky(marks, items, answers, recheck=False) -> (new_marks, lines)`, pure.
    - answers: `[{"id", "decision", "keep": [a, b] (split only), "unsure": bool, "note": str}]`.
    - Decisions per kind:
      - flag: `ok` or `cut`;
      - leave_cut: `remove` or `keep`;
      - story_cut: `keep` or `split` (`split` not allowed when `recheck`).
    - `unsure: true` forces the cutting choice: flag → cut, leave_cut → keep, story_cut → keep.
    - Effects:
      - flag `ok` → status `"ok"`;
      - flag `cut` → a new C mark by claude over the flag span ±0.5 s (clamped at 0), reason `"Nudity: Claude unsure"` if unsure else `"Nudity: lucky check"`, and the N mark set to status `"done"`;
      - `remove` → the C mark is dropped;
      - `split` → the C becomes two C marks `[start, keep[0]]` and `[keep[1], end]`, same reason and story, new id on the second. It is applied only when `start < keep[0] < keep[1] < end` and `keep[1] - keep[0] >= 1.0`; otherwise the cut is kept whole.
    - An answer whose mark is missing, or is now not by claude, or has status ok/done, is skipped with no line.
    - Lines, exact formats (m:ss via mmss):
      - `"Lucky: flag at A–B OK, no nudity seen"`
      - `"Lucky: cut A–B (flagged)"`
      - `"Lucky: cut A–B (unsure)"`
      - `"Lucky: removed cut A–B (none of it seen)"`
      - `"Lucky: kept cut A–B"`
      - `"Lucky: kept A–B inside the cut C–D (story moment)"`
      - `"Lucky: split refused, cut C–D kept whole"`

      A non-empty cleaned note is appended as `": " + note`.

- [ ] Step 1: Failing tests, one per rule above, including:
  - `test_eds_marks_untouched`
  - `test_ok_status_untouched`
  - `test_unsure_flag_cuts`
  - `test_split_bad_window_keeps_whole` (outside / inverted / 0.8 s)
  - `test_split_refused_in_recheck`
  - `test_missing_mark_skipped`
  - `test_note_cleaned` (a note with a DESCRIBE word is dropped)
  - `test_items_exclude_ok_and_ed`
- [ ] Step 2: They FAIL (no module).
- [ ] Step 3: Implement `lucky.py`.
- [ ] Step 4: PASS; full jobrun suite PASS.
- [ ] Step 5: Commit "lucky: items and apply (pure)".

### Task 3: Claude steps — lucky_review and lucky_recheck

**Files:**
- Create: `tools/jobrun/prompts/lucky.md`
- Modify: `tools/jobrun/claude_step.py` (answer kind `"lucky"` validator), `tools/jobrun/steps_scene.py` or a new `tools/jobrun/steps_lucky.py` (impls + register), `tools/jobrun/runner.py` `_load_impls`
- Test: `tools/jobrun/tests/test_steps_lucky.py`

**Interfaces:**
- Consumes: `lucky.lucky_items`, `lucky.apply_lucky`, `claude_step.run_batched(step_id, items, prompt_name, inputs, projdir)`, `projects.update_marks(root, slug, fn)`.
- Produces:
  - `lucky_review_impl(projdir, req)`: items = `lucky_items(live marks)`, sent with `run_batched("lucky_review", items, "lucky", {"movie": movie, "recheck": "no"}, projdir)`. Answers are applied inside one `projects.update_marks` call (apply on the marks read inside fn). Returns `{"ok": True, "items": n, "lines": [...], "needs": [...lines], "summary": "%d checked, %d changed"}`.
  - `lucky_recheck_impl(projdir, req)`: the same, but items are only flags whose ids are not in the lucky_review step's recorded item ids, with `recheck: "yes"`, `apply_lucky(..., recheck=True)`, and no redraft.
  - Validator: each answer's `decision` is valid for its item's kind; `keep` is two numbers only on `split`; `unsure` is bool; `note` is ≤ 120 chars.
- Prompt `lucky.md`:
  - Starts from the rules in `prompts/review.md` step 2 (copy Ed's rules text: cut by default; sex scenes always cut; story moment kept only in a window that shows nothing, or with a pan or blur that shows none of the characters; LEAVE IN list).
  - Explains the three item kinds and their decisions.
  - Says to look at contact sheets from the original movie (the review.md ffmpeg tile recipe). For a split: find the window at 4 fps around its edges, with no nude frame inside it.
  - Says: unsure → answer unsure: true; notes never describe what is seen.
  - When recheck is "yes": no split.
- [ ] Step 1: Failing tests (patch `claude_step.ask` the way existing step tests do):
  - `test_review_applies_answers`
  - `test_empty_items_asks_nothing`
  - `test_recheck_only_new_flags`
  - `test_resume_reuses_recorded_review` (a recorded valid output is not re-applied: marks unchanged on the second run)
  - `test_validator_rejects_split_on_flag`
- [ ] Step 2: FAIL.
- [ ] Step 3: Implement and register (both step ids in IMPLS and the validator map).
- [ ] Step 4: PASS; full suite PASS.
- [ ] Step 5: Commit "lucky: Claude review and recheck steps".

### Task 4: Chaining — clean → lucky → (render)

**Files:**
- Modify: `tools/jobrun/verify.py` (`report_impl`), `tools/jobrun/runner.py` (`run_once` after a done move)
- Test: `tools/jobrun/tests/test_verify.py`, `tools/jobrun/tests/test_runner.py`

**Interfaces:**
- Consumes: `projects.queue_request`, `projects.queue_render`, `projects.RenderRefused`, `approval.blockers` (import as server.py does), the lucky steps' recorded `lines`.
- Produces:
  - Clean report with `req["lucky"]`: does everything as now, except:
    - it queues `queue_request(root, "lucky", slug, {"movie": req["movie"], "filters": req.get("filters"), "auto_render": bool(req.get("auto_render"))})`;
    - it sets job `state="queued"`, `step="report"`, with log line `"lucky: Claude reviews next"`, instead of `"ready"`.
  - Lucky report: Needs = lucky_review lines + lucky_recheck lines + the usual needs; state `"ready"`.
  - Runner: after a `lucky` request finishes `done` and is moved, if `auto_render`, call `queue_render(root, slug, current rev, approval.blockers)`. On `RenderRefused`, call `job_update(needs=["Auto render not started: " + error])` with the state left ready.
- [ ] Step 1: Failing tests:
  - `test_clean_report_lucky_queues_lucky` (request file exists, state queued, never set to ready)
  - `test_clean_report_not_lucky_unchanged`
  - `test_lucky_report_lists_lucky_lines`
  - `test_runner_auto_render_queues_render`
  - `test_runner_auto_render_refused_needs_line`
  - `test_runner_no_auto_render_no_render`
- [ ] Step 2: FAIL.
- [ ] Step 3: Implement.
- [ ] Step 4: PASS; all suites PASS.
- [ ] Step 5: Commit "lucky: clean hands off to lucky; auto render after".

### Task 5: Start job checkboxes

**Files:**
- Modify: `tools/marker/review-ui.js` (Start job picker), `tools/marker/review.js` (pure helper), `tools/marker/review.css` if needed
- Test: `tools/marker/tests/review.test.mjs`

**Interfaces:**
- Produces: `RV.jobBody(movie, prof, lucky, autoRender) -> {movie, filters, lucky, auto_render}`, where auto_render is `!!lucky && !!autoRender`.
- UI:
  - A section "Hands-off" in the picker with tick "I'm feeling lucky". While it's ticked, a second tick "Auto render" shows.
  - Both are reset to off each time the picker opens.
  - drawGo's summary gets a row "Hands-off" with text: `"no"`, `"Claude reviews, then hands off to you"`, or `"Claude reviews and renders"`.
  - go() posts `RV.jobBody(...)`.
- [ ] Step 1: Failing node tests:
  - `jobBody drops auto_render without lucky`
  - `jobBody passes both`
- [ ] Step 2: FAIL. Step 3: implement. Step 4: node + marker suites PASS.
- [ ] Step 5: Commit "marker: I'm feeling lucky and Auto render on Start job".

### Task 6: Final picture check confirms hits with Claude

**Files:**
- Modify: `tools/jobrun/steps_render.py` (`check_picture_impl`; RENDER_STEPS check_picture kind → `batch` in `checklist.py`)
- Create: `tools/jobrun/prompts/hits.md`
- Modify: `tools/jobrun/claude_step.py` (answer kind `"hits"` validator)
- Test: `tools/jobrun/tests/test_steps_render.py`

**Interfaces:**
- Each hit range that is not a KEEP part becomes an item `{"id": "h01"…, "start", "end", "frames"}`. The frames come from the rendered file at 2 per second over the range ±0.5 s, 640 wide, via `grab_frames`. Items go to `claude_step.run_batched("check_picture", items, "hits", {"file": ...}, projdir, size=6)`.
- Answer: `{"id", "nudity": "yes"|"no"|"unsure"}`.
  - "yes" or "unsure" → a problem plus a fix, as today (unsure = cut, Ed).
  - "no" → no fix; a line `"Detector only at file A (film B): Claude saw none"` goes in the report, not counted as failed.
- KEEP handling is unchanged.

- [ ] Failing tests:
  - `test_picture_hit_claude_no_is_not_a_problem`
  - `test_picture_hit_unsure_cuts`
  - `test_picture_kept_part_not_asked`
- [ ] Implement; all suites PASS.
- [ ] Commit "render: Claude confirms final picture hits".

### Task 7: Swears in uncovered parts get muted

**Files:**
- Modify: `tools/jobrun/steps_draft.py` (`marks_impl` for kinds `notes` and `lucky`; until now it returned empty for them, ruling R6)
- Test: `tools/jobrun/tests/test_steps_draft.py`

**Interfaces:**
- Produces: `uncovered_mutes(marks, words, ticked) -> list[dict]` (pure).
  - Inputs: the film-wide Whisper words recorded by the project's latest clean run (find where its words step / word_times output keeps them; `whisper_words` in the step output is only a count). For each word on Ed's ticked list (`V.heard` style matching) that is outside every C mark and not covered by an M mark, return an M mark `{"mode": "M", "start", "end", "by": "claude", "reason": steps_scene.SWEAR_REASON, "conf": 0.9, "unsure": False, "note": <word>}`.
  - `marks_impl` for notes/lucky merges these (`projects.merge_claude_marks`) and adds a needs line per mute: `"Swear muted at m:ss (part no longer cut)"`. verify_mutes then checks them like any mute.
- Example from Crystal Lake: the cut 452.5–517.0 is split to keep 499.4–505.2; the word "fuck?" at film 499.92–500.5 must come back as a mute.

- [ ] Failing tests:
  - `test_uncovered_swear_gets_mute`
  - `test_swear_inside_cut_no_mute`
  - `test_already_muted_no_duplicate`
  - `test_marks_impl_notes_adds_uncovered_mutes`
- [ ] Implement; all suites PASS.
- [ ] Commit "jobrun: mute swears in parts that are no longer cut".

### Task 8: Lucky auto render redoes up to 3 fix renders

**Files:**
- Modify: `tools/jobrun/steps_render.py` (fix budget, fix file per attempt), `tools/jobrun/runner.py` (the auto-render request carries `lucky: true`)
- Test: `tools/jobrun/tests/test_steps_render.py`

**Interfaces:**
- A render request with `lucky: true` (queued by Task 4's auto render) may do up to 3 fix renders (Ed: "always redo if you find more", capped at 3 by card). Fix files are `fix-1.json`, `fix-2.json`, `fix-3.json`, each building on the one before. Each new Clean N lists its fixes as today.
- Render requests without lucky keep exactly one fix render.
- After the cap, the job stops at needs you, listing what's left.

- [ ] Failing tests:
  - `test_lucky_render_second_fix_round`
  - `test_lucky_render_stops_after_three`
  - `test_plain_render_one_fix_only`
- [ ] Implement; all suites PASS.
- [ ] Commit "render: lucky auto render fixes up to 3 times".

### Task 9: Cut edge handles on the timeline strip

**Files:**
- Modify: `tools/marker/review.js` (pure helpers), `tools/marker/review-ui.js` (strip drawing and pointer handling), `tools/marker/review.css`
- Test: `tools/marker/tests/review.test.mjs`

**Interfaces:**
- Look (Ed): every C mark on the timeline strip gets a handle at each edge.
  - Left edge (start): a thin vertical stick going UP from the strip, with a round dot on top.
  - Right edge (end): a stick going DOWN, with a dot at the bottom.
  - Only the dots are grab targets (at least 24 px for a phone finger).
- Behaviour (Ed: "hold to step"):
  - Press a dot and pull left or right past a 6 px dead zone. The edge moves one frame at a time in that direction at 3 frames per second (every 333 ms) for as long as the pointer stays pulled that way. Each step seeks the video to the edge, so the picture shows the frame.
  - Pulling back across the press point reverses the direction; releasing stops.
  - An edge never crosses the other edge (at least one frame apart) and stays within 0..duration.
  - One drag is one Undo step, and the mark saves as usual.
- Pure helpers:
  - `RV.edgeStep(t, dir, fps) -> number`: the next frame boundary from t in dir ±1, on the grid k/fps.
  - `RV.edgeClamp(mark, side, t, fps, dur) -> number`.
  - `RV.pullDir(dx, dead=6) -> -1|0|1`.

- [ ] Failing node tests:
  - `edgeStep moves one frame on the grid`
  - `edgeClamp keeps one frame between edges`
  - `pullDir dead zone`
- [ ] Implement; node + marker suites PASS. Check it in the phone-size browser (tools/phone-test) with a drag held for 1 s: the edge moves 3 frames.
- [ ] Commit "marker: drag cut edges frame by frame".

### Task 11: Lucky checks the start and stop of every nudity/sex cut

**Files:**
- Modify: `tools/jobrun/lucky.py`, `tools/jobrun/steps_lucky.py`, `tools/jobrun/claude_step.py` (lucky validator), `tools/jobrun/prompts/lucky.md`
- Test: `tools/jobrun/tests/test_lucky.py`, `tools/jobrun/tests/test_steps_lucky.py`

**Interfaces (Ed 2026-12-16: "always verify the start and stop of a nude or sex scene in I'm feeling lucky"):**
- New item kind `"edges"`: every touchable Claude C mark whose reason category is nudity or sex (see `reasons`), and that is not a leave_cut. For these marks `edges` replaces `story_cut`; story_cut stays for other categories. The item carries `start`, `end`, and `story` (as story_cut did).
- Decisions:
  - `"spans"` with `spans: [[a, b], ...]` (1–4 spans, film seconds, ascending, non-overlapping) is where the nudity or sex really is.
  - `"keep"` leaves the cut as is.
  - `unsure: true` → keep.
- Apply `spans`:
  - Each span is padded by `EDGE_PAD = 0.5` s, clamped to 0..film end.
  - A span may reach at most `EDGE_GROW = 10.0` s beyond the original cut's edges; invalid spans → keep, with the line saying so.
  - Merge padded spans whose gap is under `KEEP_MIN = 1.0` s.
  - The first piece replaces the mark (same id, reason, note); further pieces are new marks with the same reason and note.
  - Line: `"Lucky: cut A–B now X–Y (checked start and stop)"`, with several pieces joined by ", ". For keep: `"Lucky: cut A–B checked, kept as is"`. Times are m:ss via `steps_draft.mmss`.
- Prompt: for each edges item, look at the original movie at 4 fps from 10 s before the cut to 10 s after it. Return the exact seconds where nudity or sex starts and stops.
  - Sex scenes follow Ed's rule: the lead-in (kissing) and the aftermath (lying covered, talking) are not part of the span; the sex is.
  - A kill or story moment inside, with no nudity on screen, is a gap between spans.
  - Never describe what is seen.
- Recheck (`recheck=True`): `edges` items are not offered again.

- [ ] Failing tests:
  - `test_edges_item_for_nudity_cut`
  - `test_edges_trim_shorter`
  - `test_edges_split_two_spans`
  - `test_edges_grow_capped`
  - `test_edges_unsure_keeps`
  - `test_edges_gap_under_1s_merged`
  - `test_validator_edges_spans`
- [ ] Implement; all suites PASS.
- [ ] Commit "lucky: check start and stop of every nudity/sex cut".

### Task 10: Deploy and live test (controller, ops)

- Back up the live files to hal9000-ops/backups/im-feeling-lucky-<date>/.
- Copy jobrun, marker, and `prompts/lucky.md` live. Restart job-runner and marker-tool only when no job is running, then check RAM.
- Live test on a 3-minute test clip (new test name):
  1. Lucky with Auto render off: the clean job runs, then the lucky job; the job ends ready, Needs shows "Lucky:" lines, and nothing renders.
  2. Lucky with Auto render on: the job ends with a Clean.mp4 and its four checks.
  3. Kill the runner during lucky_review and resume: the review is not asked twice.
  4. Check a frame at each "kept" or "OK" spot yourself, times only.
- List the test files to Ed by card and delete only after his yes.
- Update handoff.md and the README.

## Self-review notes
- Spec flow steps 1–4 map to Tasks 1, 4, 3/2 and 4. The UI is Task 5. The constraints are in Global Constraints and the Task 2 tests.
- Name check: `lucky_items`, `apply_lucky`, `lucky_review_impl`, `lucky_recheck_impl`, `LUCKY_STEPS` and `RV.jobBody` are used the same way in every task.
