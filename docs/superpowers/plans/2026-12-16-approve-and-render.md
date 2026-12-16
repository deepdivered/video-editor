# Approve & Render (Plan 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ed taps **Approve & render** in the mark tool and sees the edit as a plain-words list with times only. Open notes block it. If he approves, the job runner makes the final full-quality file under a new name in `/videos/out` and checks every join and mute in it. Three changes Ed decided on 2026-12-15 also land: short, non-describing reasons; Send notes re-scans only what changed; a replaced draft is deleted automatically.

**Architecture:**
- **Render jobs:** a third job kind, `render`, in the Plan 2 runner, with a fixed checklist `RENDER_STEPS`.
- **Approval list:** a pure function, `approval.py`, builds the plain-words list from project.json. The mark tool server shows it and queues the render with a snapshot of the marks Ed approved, the same way Send notes snapshots notes (R31).
- **Rendering:** a container script, `render_final.py`, renders at source size. It reuses draft.py's blur and pan code and drops the cut frames instead of dimming them. With no blurs or pans it takes a plain ffmpeg path (`select`/`aselect`).
- **Checks after the render:** a time map from source time to output time lets the checks find each join and each mute in the new file.
- **Scope:** single-source movies only. Pieces from several files (Halloween) are Plan 5; music cues and stems are Plan 4.

**Tech Stack:** Same as Plan 2: Python 3 stdlib on the host. Inside the `video-editor` container: ffmpeg, OpenCV, NudeNet, the ViT classifier and faster-whisper. `claude -p` handles the join check. The page is plain JS (window.RV with node tests).

**Spec:** docs/superpowers/specs/2026-12-15-movie-editor-design.md (sections "Job runner" (Final render), "Decisions made without Ed's answer" (Approve & render button, open notes block it, Tailscale only), "Draft preview"). Plan 2: docs/superpowers/plans/2026-12-15-job-runner.md, with its ledger rulings R1–R37 in `.superpowers/sdd/2026-12-15-job-runner/progress.md`. Skills it encodes: skills/plan-for-approval and skills/render-and-check-joins.

**Ed's decisions, 2026-12-15, after Plan 2:**
1. Mark reasons and the parents-guide lines in Needs are the category name plus a short note that never describes what is shown.
2. Send notes re-scans only the parts whose marks changed.
3. A replaced low-res draft is deleted automatically. This overrides the spec's line "Old drafts stay until Ed approves deleting them".

## Global Constraints
- **Every Plan 2 Global Constraint still binds:**
  - one heavy job at a time;
  - `--memory` ≤12g, a matching `--memory-swap`, `--cpus` set, and `nice -n 19`;
  - wait while less than 3 GB RAM is available;
  - Ed never sees nudity: frames go only to the headless Claude, are deleted after their step, and reports give times only;
  - never touch Jellyfin or `/videos/library`;
  - job writes bump `rev` only when they change marks.
- **Renders start only after Ed's OK:** through the Approve & render button, over the Tailscale address only (`trusted()` + `csrf_error`, never weakened), or when Ed says "render it" in chat. Open notes block approval. An open note is a mark with `status: "open"` and mode S or N, or any mark whose note Ed wrote and Claude has not answered.
- **Output name:** `/videos/out/<Title> - Clean.mp4`. If that name exists, use `<Title> - Clean 2.mp4`, then 3, and so on. Never overwrite an earlier render, a draft or an original. The number is picked after encoding, with a reserved temp name and an atomic rename, as draft.py does, so an interrupted render never takes a number.
- **Final encode** (render-and-check-joins skill): `libx264 -preset medium -crf 18 -profile:v high -level 4.1 -pix_fmt yuv420p`, `aac -b:a 192k -ac 2 -ar 48000`, `-movflags +faststart`, MP4, source width and height, source frame rate. No subtitles.
- **Render reads the snapshot:** a render uses the marks snapshot stored in its request (what Ed approved), never the live marks. If `rev` moved on after approval, the report says so in one line.
- **Reasons (Ed decision 1):** a Claude mark's `reason` is `<Category>: <note>`.
  - Category is one of `Nudity`, `Sex scene`, `Heavy petting`, `Sex heard`, `Swear word`, `Pan`, `Blur`.
  - Note is one of `REASON_NOTES = ["detector hit", "guide lists it", "Claude unsure", "Claude would leave", "check the edges", "story matters", "short", "heard, not seen", "still heard in draft", "possible nudity left in"]`.
  - No other free text from Claude reaches a mark's reason or note, a Needs line, or the approval list.
- **Story notes:** the review answer's `story_note` (what dialogue or plot is lost) may appear in the approval list. Its validator refuses words from `DESCRIBE_WORDS = ["naked","nude","nudity","breast","breasts","topless","undress","undressing","bare","sex","sexual","thrust","moan","genital","butt","buttocks","lingerie","bra","panties","strip","stripping","kissing","bed","shower"]` (whole words, any case). A refused note becomes "story note left out". It never fails the step.
- **Drafts (Ed decision 3):**
  - When a job reaches `ready`, it deletes this project's earlier drafts: every file named in `drafts[]` other than the newest, plus earlier drafts made in the same run.
  - It deletes only a file that matches `^<safe title> - draft \d+ \(low-res\)\.mp4$` and sits in `/videos/out/drafts`.
  - Never a final render, never a file that is not in this project's records.
  - A deleted draft stays in `drafts[]` with `deleted: true`.

## Review Focus
1. **Ed edits marks after approving, before the render starts.** Expected: the render uses the approved snapshot exactly. The report's last line reads "Marks changed after you approved (rev A → B); this file is the approved version". No 409, and nothing of Ed's is lost.
2. **Cuts at time 0, at the end, touching or overlapping each other, or covering a mute.** Expected:
   - the time map merges them;
   - the output has no zero-length join and no doubled frame;
   - a mute inside a cut is dropped from the mute check, not reported as failed;
   - the output length is the source length minus the merged cuts, within 0.5 s.
3. **The runner is killed during render or during the checks.** Expected:
   - it resumes at the same step;
   - a half-written file never carries a final name;
   - one request makes at most two files (the first render and its one fix);
   - a pending result is published first, as in draft.py.
4. **Approval blockers:** an open S/N note, a B mark with no keyframes, a P mark with no edge or arrow, or a C/B/P mark that ends at or before it starts. Expected: Approve is disabled, every blocker is listed with its time (tap to jump), and the server refuses `/api/render` with 409 and the same list. The job never starts.
5. **Sound stays in sync after the cuts.** This covers a source whose video starts after the audio (t0 > 0), and an AAC priming offset. Expected: the check step measures the audio and video stream lengths of the output, and they agree within 0.1 s. A wider gap fails the render's check with "sound out of sync by X s", not a silent pass.

---

### Task 1: Reasons and Needs lines without descriptions (Ed decision 1)

**Files:**
- Create: `tools/jobrun/reasons.py`
- Modify: `tools/jobrun/steps_draft.py` (review_marks, word_marks, leave_needs, pan_needs, validate_marks), `tools/jobrun/verify.py` (FIX_NOTE, LEFT_NOTE, S_NOTE, still_heard_mark, left_mark), `tools/jobrun/steps_scene.py` (guide Needs lines), `tools/jobrun/claude_step.py` (review check), `tools/jobrun/prompts/review.md`, `tools/jobrun/prompts/notes.md`
- Test: `tools/jobrun/tests/test_reasons.py`; update the affected tests in test_steps_draft.py, test_verify.py and test_steps_scene.py

**Interfaces:**
- Produces:
  - `CATEGORY = {"nudity":"Nudity","sex_seen":"Sex scene","hot_heavy":"Heavy petting","sex_heard":"Sex heard","word":"Swear word","pan":"Pan","blur":"Blur"}`.
  - `REASON_NOTES` and `DESCRIBE_WORDS` (Global Constraints).
  - `reason(category_key, note) -> str`. It raises `ValueError` for an unknown key or note.
  - `clean_story(text) -> str | None`: None when the text holds a DESCRIBE_WORDS word or runs past 120 characters.
  - `guide_need(category_key, t_or_None) -> str`: "Guide lists Nudity near 1:02:10: not found, check", or "Guide lists Sex scene (time unknown): not found, check".
- Review answers gain a required `note` key whose value is in REASON_NOTES. Their free `reason` key is dropped from the shape, and old recorded reviews stay valid (resume).

- [ ] **Step 1: Write the failing tests:**
  - `test_reason_format` (`reason("sex_seen","Claude unsure") == "Sex scene: Claude unsure"`)
  - `test_reason_refuses_free_text`
  - `test_clean_story_refuses_describe_words` ("she undresses" → None; "loses the line where he quits" kept)
  - `test_guide_need_times_only`
  - `test_review_marks_use_reason` (a review answer → a mark reason in the format; an R36 leave override → "<Cat>: Claude would leave")
  - `test_rescan_and_mute_marks_use_reason` (an N mark from the rescan → "Nudity: possible nudity left in"; an S mark → "Swear word: still heard in draft")
  - `test_review_check_requires_note_enum`
  - `test_old_recorded_review_still_valid`
- [ ] **Step 2: Run.** `cd tools/jobrun && python3 -m unittest discover -s tests`. Expected: the new tests fail.
- [ ] **Step 3: Implement.**
  - Replace every place a Claude reason, a note or a guide's text reaches a mark or a Needs line.
  - `guide_items[].text` stays in project.json (for the job only). The page shows guide items as `guide_need` text (Task 7 touches review-ui's Needs render).
  - In prompts/review.md, ask for `note` from the list and a `story_note` that names lost dialogue or plot only.
- [ ] **Step 4: Run.** Expected: all pass.
- [ ] **Step 5: Commit** `jobrun: reasons are category + fixed note; Needs lines times only (Ed 2026-12-15)`.

### Task 2: Send notes re-scans only what changed (Ed decision 2)

**Files:**
- Modify: `tools/jobrun/verify.py` (`_rescan`, verify_picture for kind `notes`)
- Test: `tools/jobrun/tests/test_verify.py`

**Interfaces:**
- Produces:
  - `changed_spans(old_marks, new_marks, pad=2.0) -> [[a,b]]`: the merged spans of C/B/P marks that were added, removed, or changed in start, end, mode, pts, shape or style, padded by `pad`, clipped at 0.
  - Rescan cache `projects/<slug>/rescan.json`: `{"movie", "size", "mtime", "marks": <the C/B/P marks the scan saw>, "hits": [t, ...]}`, written atomically after every whole or partial rescan.
- A notes job rescans the new draft only inside `changed_spans(cache.marks, current marks)`, intersected with "outside C/B". It reuses cached hits everywhere else, after dropping hits that now fall inside a C or B. With no cache, a different movie size or mtime, or a clean job, it does the whole rescan as today.

- [ ] **Step 1: Write the failing tests:**
  - `test_changed_spans_detects_move_add_delete`
  - `test_changed_spans_ignores_mutes_and_notes` (M/S/N changes do not change the picture)
  - `test_notes_rescan_scans_only_changed` (stub `rescan_hits` records the ranges it was given; one moved blur → only that span ±2 s)
  - `test_notes_rescan_reuses_cached_hits_outside`
  - `test_cache_mismatch_does_whole_rescan`
  - `test_hits_inside_new_cut_dropped`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** The ViT pass (`vit_scores`) follows the same ranges. Write the cache only after the step's output validates.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: Send notes rescans only the parts whose marks changed (Ed 2026-12-15)`.

### Task 3: Delete the replaced draft (Ed decision 3)

**Files:**
- Modify: `tools/jobrun/verify.py` (`report_impl`), `tools/marker/projects.py` (`mark_drafts_deleted`)
- Test: `tools/jobrun/tests/test_verify.py`, `tools/marker/tests/test_projects.py`

**Interfaces:**
- Produces:
  - `projects.mark_drafts_deleted(root, slug, names)`: sets `deleted: true` on those `drafts[]` entries and does not bump rev.
  - `old_drafts(proj, run_drafts, keep_name, title) -> [path]`: pure. It returns the files to delete (Global Constraints rule).
- At the report step, only when the state becomes `ready`: delete `old_drafts(...)`, record them as deleted, and add one log line "deleted N old drafts". A missing file is not an error.

- [ ] **Step 1: Write the failing tests:**
  - `test_old_drafts_keeps_newest`
  - `test_old_drafts_only_this_title_pattern` ("Other Film - draft 1 (low-res).mp4" and "X - Clean.mp4" never listed)
  - `test_old_drafts_includes_same_run_rerun_drafts`
  - `test_report_deletes_only_when_ready` (needs-you → nothing deleted)
  - `test_mark_drafts_deleted_no_rev_bump`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** The run's earlier drafts come from the rerun record (`reruns.json`) and the draft step's outputs.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: a replaced draft is deleted when the job is ready (Ed 2026-12-15)`.

### Task 4: Approval list and time map (pure)

**Files:**
- Create: `tools/jobrun/approval.py`
- Test: `tools/jobrun/tests/test_approval.py`

**Interfaces:**
- Produces:
  - `merged_cuts(marks) -> [[a,b]]`: C spans sorted and merged, touching ones joined.
  - `out_time(t, cuts) -> float | None`: source time to output time; None inside a cut.
  - `joins(cuts, dur) -> [{"src": b, "out": out_time(b)}]`: one per cut end that is not the film's end; a cut at 0 gives a join at output 0.
  - `expected_length(dur, cuts) -> float`.
  - `blockers(proj) -> [{"t", "why"}]`. The `why` texts are: "Open note", "Blur has no shape", "Pan not set", "Mark ends before it starts".
  - `approval_list(proj) -> {"title", "out_name_hint", "length", "items": [{"t0","t1","action","category","note","unsure","by","story"}], "blockers", "counts": {"cut","mute","blur","pan"}, "unchecked": [str]}`.
- `action` is one of CUT, MUTE ONLY, BLUR, PAN, KEEP (a Claude mark Ed OK'd as leave). Items come in movie order, and `unsure` items keep their flag. `story` is `clean_story(story_note)` from Task 1. `unchecked` takes over the job's still-open check lines (a mute still heard, possible nudity left in) with times only.

- [ ] **Step 1: Write the failing tests:**
  - `test_merged_cuts_touching_and_overlapping`
  - `test_out_time_before_inside_after`
  - `test_joins_cut_at_start_and_end` (a cut 0–5 gives a join at out 0; a cut to the end gives no join)
  - `test_expected_length`
  - `test_blockers_open_note_shapeless_blur_unset_pan_bad_span`
  - `test_ok_note_does_not_block`
  - `test_approval_list_order_and_actions`
  - `test_approval_list_has_no_free_text` (every string is a category, a REASON_NOTES entry, a time or a cleaned story)
  - `test_mute_inside_cut_not_listed_twice`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** Pure functions only. Times stay floats here; the page formats them.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: approval list, blockers and source-to-output time map`.

### Task 5: render_final.py (container script)

**Files:**
- Create: `tools/render_final.py`
- Modify: `tools/draft.py`, to move its naming helpers and `publish`/`finish_pending` into a shared function with a name pattern parameter, and to keep its own behaviour unchanged
- Test: `tools/tests/test_render_final.py` (pure parts on the host); a container smoke test in Task 8

**Interfaces:**
- Consumes: a render plan, as draft.py's plan plus `cuts: [[a,b]]` (merged), `out_dir: "/videos/out"`, and `full: true` (source size, k = 1).
- Produces:
  - `render_name(title, n)`: "<safe title> - Clean.mp4" for n = 1, "<safe title> - Clean <n>.mp4" after that.
  - `next_render_number(names, title)`.
  - `keep_expr(cuts) -> str`: the ffmpeg `not(between(t,a,b)+...)` expression.
  - The result `{name, n, path, hash, length, pending?}` is written to `plan["result"]`.
- With no blurs and no pans, the path is a single ffmpeg `select`/`aselect` with `setpts=N/FRAME_RATE/TB` and `asetpts=N/SR/TB`, the mute `af` applied before `aselect`, and the Global encode settings.
- With blurs or pans, the path is the draft.py frame loop at source size: frames inside a cut are skipped and not written. The encoder takes the audio through `af` plus `aselect` with the same expression, and t0 is handled as in draft.py.

- [ ] **Step 1: Write the failing tests:**
  - `test_render_name_sequence` (Clean, Clean 2, Clean 3)
  - `test_next_render_number_ignores_drafts`
  - `test_keep_expr_merged`
  - `test_publish_never_overwrites`
  - `test_pending_result_finished_first`
  - `test_draft_naming_unchanged` (draft.py's existing tests stay green)
- [ ] **Step 2: Run.** `cd tools && python3 -m unittest discover -s tests -p 'test_render_final.py'`. Expected: fail.
- [ ] **Step 3: Implement.** Print "frame N (T s)" every 5000 frames as draft.py does, and exit non-zero on any ffmpeg failure.
- [ ] **Step 4: Run.** Expected: pass, plus draft.py's tests in `tools/jobrun/tests`.
- [ ] **Step 5: Commit** `render_final.py: full-quality render from a plan, cuts removed, never overwrites`.

### Task 6: Render job kind in the runner

**Files:**
- Create: `tools/jobrun/steps_render.py`, `tools/jobrun/prompts/joins.md`
- Modify: `tools/jobrun/checklist.py` (RENDER_STEPS), `tools/jobrun/runner.py` (STEPS["render"]), `tools/marker/projects.py` (queue kind `render`, `add_render`)
- Test: `tools/jobrun/tests/test_steps_render.py`, `tools/jobrun/tests/test_checklist.py`

**Interfaces:**
- Consumes:
  - the request `{kind:"render", slug, approved_rev, marks (snapshot), words, title, movie}`;
  - Task 4's functions and Task 5's script;
  - Plan 2's `_run`, `_pkill`, `probe`, `picture_area`, `blur_frames`, `pan_frames`, `mute_filter`, `silent_ranges`, `gain_ranges`, `heard_words`, `loudness`, `rescan_hits`, `vit_scores` and `claude_step` batch.
- Produces:
  - `RENDER_STEPS`: `("render_check","script",False), ("render","script",True), ("check_file","script",True), ("check_mutes","script",True), ("check_joins","batch",True), ("check_picture","script",True), ("render_report","script",False)`.
  - `projects.add_render(root, slug, entry)`: appends to `renders: [{n, file, made_at, approved_rev, length, checks}]`, with no rev bump.

**What each step does:**
- **render_check:** re-checks `blockers` on the snapshot and stops "needs you" if any are found. It records the snapshot's hash.
- **render:** builds the plan and runs render_final.py (timeout 12 h). It reuses the result on resume when the hash matches, as draft_impl does.
- **check_file:** uses ffprobe. Streams must be h264 + aac and the length must be expected ±0.5 s. Audio vs video stream length must agree within 0.1 s, else it fails with "sound out of sync by X s".
- **check_mutes:** maps each M mark in the snapshot through `out_time` and skips the ones inside cuts. It runs Plan 2's mute check (Whisper re-listen + RMS) on the output at those times; a failure becomes a report line, not a widen and re-render.
- **check_joins:**
  - For every join, it grabs frames at out+0.0, +0.25, +0.5 … +5.0 s (960 wide) into `scratch/joins/`.
  - One Claude batch of 8 joins answers per join `{id, ok, issue in ["none","leaked picture","flash of cut shot","jump in look or size"], conf}`. The validator requires every join id.
  - The frames are deleted when the step ends.
  - It also runs the Whisper re-listen ±2 s around each join for ticked words.
- **check_picture:** runs a whole-file NudeNet + ViT rescan of the output. The hits become report lines with output and source times, nothing else.
- **Fix and re-render once (Ed, 2026-12-16):**
  - If check_mutes, check_joins or check_picture fails, the job makes one fixed render and checks it again.
  - Fixes applied:
    - a mute still heard → widened by 0.15 s each side (Plan 2 WIDEN);
    - a join with "leaked picture" or "flash of cut shot" → that cut extended by 0.5 s toward the leak;
    - a picture hit outside cuts → a C mark over the hit range ±0.5 s, unsure, reason "Nudity: possible nudity left in".
  - The fixed marks are a new snapshot recorded in the run (`fix-1.json`), never written to Ed's live marks. The fixed render gets the next number (Clean 2); the first file is kept.
  - Then the checks run again. Whatever still fails is reported, with no second fix. "sound out of sync" and "join: jump in look or size" are reported only, never auto-fixed.
  - The fix cap lives in the run's reruns record, so a resume never makes a third file.
- **render_report:** writes `add_render` and a job state of `rendered`, or `needs you` when any check failed. Needs lines name the file, the length and each failed check, with times only. It adds the rev line from Review Focus 1, and an "Not checked" list (for example "music level not checked: Music tools off").

- [ ] **Step 1: Write the failing tests:**
  - `test_render_steps_order`
  - `test_render_check_stops_on_blockers`
  - `test_render_uses_snapshot_not_live_marks` (live marks changed after queue → the plan built from the snapshot; report line names both revs)
  - `test_render_resume_no_second_number`
  - `test_check_file_sync_gap_fails`
  - `test_check_mutes_skips_mutes_in_cuts_and_maps_times`
  - `test_check_joins_requires_every_join` (stub claude)
  - `test_join_frames_deleted`
  - `test_report_rendered_vs_needs_you`
  - `test_failed_check_fixes_and_rerenders_once` (still-heard mute → widened snapshot, Clean 2, checks re-run; second failure reported, no Clean 3)
  - `test_fix_never_touches_live_marks`
  - `test_queue_kind_render_accepted` (projects)
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** Render requests carry their snapshot. The runner never reads live marks for a render. While a render request is queued or running, Retry (Plan 2 I5) works on it the same way.
- [ ] **Step 4: Run** all jobrun and marker suites. Expected: pass.
- [ ] **Step 5: Commit** `jobrun: render job - approved snapshot, final file, checks, one fix re-render`.

### Task 7: Approve & render in the mark tool

**Files:**
- Modify: `tools/marker/server.py`, `tools/marker/projects.py`, `tools/marker/review-ui.js`, `tools/marker/review.js`, `tools/marker/review.css`, `tools/marker/index.html`
- Test: `tools/marker/tests/test_server_jobs.py`, `tools/marker/tests/review.test.mjs`

**Interfaces:**
- Consumes: `approval.approval_list`, `approval.blockers` (the server imports `tools/jobrun/approval.py` and `reasons.py` by path, read-only).
- Produces:
  - `GET /api/approval?slug=` → approval_list JSON (viewing only; any address).
  - `POST /api/render?slug=` with body `{rev}`. It is trusted + csrf only. It returns 409 `{blockers}` when there are blockers, 409 "marks changed, look again" when `rev` ≠ the live rev, and 409 when a job for this project is queued or running. Otherwise it snapshots marks + words under the project lock and queues kind `render`.
  - `RV.approvalRows(list) -> [{time, text, action, unsure}]` (pure, node-tested).

**The page:**
- An **Approve & render** button sits in the job line. It is shown when the job state is `ready` or `rendered`.
- The button opens a full-screen panel:
  - first line: "New file: <Title> - Clean.mp4, about h:mm:ss";
  - then the numbered list in movie order (time, category, action, note, unsure first in bold);
  - then the blockers, each tappable to jump to it;
  - then the "Not checked" lines.
- **Approve and render** is disabled while there are blockers. It posts `{rev}`.
- After a render, Needs shows the report lines, and the job line shows "Rendered: <file>".
- Guide items render as `guide_need` text (Task 1).

- [ ] **Step 1: Write the failing tests:**
  - `test_render_requires_tailscale` (no header → 403; evil Origin → 403)
  - `test_render_refused_with_blockers`
  - `test_render_refused_on_stale_rev`
  - `test_render_refused_while_job_running`
  - `test_render_queues_snapshot`
  - `test_approval_get_has_no_free_text`
  - node: `approvalRows formats times and puts unsure first in each group`
- [ ] **Step 2: Run.** `cd tools/marker && python3 -m unittest discover -s tests && node --test tests/*.mjs`. Expected: fail.
- [ ] **Step 3: Implement.** Keep the existing job line, Retry and Send notes unchanged.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `marker: Approve & render panel and /api/render (Tailscale only)`.

### Task 8: Live

- [ ] **Back up and deploy.**
  - Back up the live files being replaced into `hal9000-ops/backups/approve-render-<date>/`.
  - Copy tools/jobrun, tools/render_final.py, tools/draft.py and tools/marker live (marker through the staging copy).
  - Compare every repo file to the live copy (R8 lesson).
  - Restart marker-tool and job-runner while no job runs. Check RAM.
  - Undo: restore the backup and restart both.
- [ ] **Container smoke test:** render_final.py on a 3-minute cut of a film in `/videos/in`, under a new test name, with one cut, one mute and one blur.
  - Expected: Clean.mp4 length = source − cut ±0.5 s; h264 High 4.1 + aac 48k stereo; the mute silent at its mapped time; the blur present at its mapped time (Claude looks; times only).
  - Run it a second time. Expected: Clean 2.mp4; Clean.mp4 is unchanged.
- [ ] **End to end on the same clip:**
  - **Clean job:** runs to `ready`.
  - **Send notes after moving one blur:** the rescan log shows only that span. Expected: the old draft is deleted and the new draft is kept.
  - **Approve with one open note:** Expected: blocked, and the note is listed.
  - **OK the note, then Approve & render:** Expected: `rendered`, all four checks listed, and the report in Needs.
  - **Kill the runner during render, then let it resume:** Expected: one Clean file, no Clean 2 for that request.
- [ ] **Clean up:** list the test files for Ed and delete them only after his yes. Never delete backups.
- [ ] **Wrap up:** update handoff.md, the README (render job, `/api/render`, the "render it" chat path: queue with `projects.queue_request(root, "render", slug, snapshot)` only after Ed says so in chat) and the ledger. Commit `approve-render: live`.
- [ ] **First full-length film** (deferred by Ed until Plan 3): ask Ed for the film with a choice card. Then run clean → his review → Send notes → Approve & render. Report the times of each job, the counts of candidates and check lines, and the render's checks.
