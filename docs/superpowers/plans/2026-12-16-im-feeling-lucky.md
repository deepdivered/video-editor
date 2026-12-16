# I'm Feeling Lucky Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Start job option where Claude also does Ed's review (flags, wrong cuts, story moments), sends notes, and then either hands off to Ed with a report or renders by itself.

**Architecture:** A new request kind `lucky` is queued by the clean job's report when the clean request has `lucky: true`. It runs `LUCKY_STEPS`: a Claude review step that changes marks, the existing notes steps (marks, blur, draft, verify_mutes, verify_picture), a one-pass Claude recheck of new flags, and the report. When the lucky request has `auto_render: true`, the runner queues the render (`projects.queue_render`) after the lucky job finishes.

**Tech Stack:** Python 3.13 stdlib (unittest), the jobrun runner, the mark tool (server.py, projects.py, review-ui.js with node --test).

**Spec:** docs/superpowers/specs/2026-12-16-im-feeling-lucky-design.md

## Global Constraints

- Times only: no line, note, reason or log describes nudity or bodies; every Claude-written note goes through `reasons.clean_story`.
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

### Task 6: Deploy and live test (controller, ops)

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
