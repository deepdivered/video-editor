# Job Runner (Plan 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** When Ed presses Start job (or Send notes) in the mark tool, the job runs every pass in order, every time, to the end. It produces a reviewable project with a low-res draft. Swear mutes are checked in the draft's audio, and the draft is rescanned for nudity.

**Architecture:** The step order lives in Python, not in a prompt. A small runner service (`tools/jobrun/runner.py`, systemd, user `claude-code`) takes one queued request at a time and walks a fixed checklist. Each step must write one output file, `work/projects/<slug>/steps/NN-<id>.json`, and that file must pass the step's validator before the next step may start. Mechanical steps are plain scripts. Judgment steps (reading guides, looking at frames, answering notes) run one small `claude -p` call per step or per batch. Each batch call gets the exact input file, the exact output file and a JSON shape. The validator then checks that every item in the batch got an answer. A step that fails validation runs once more. If it fails again, the job stops with a "needs you" line naming the step. A job can never skip ahead, and it can never call itself done.

**Why this fixes what Ed saw (2026-12-15):**
- **"Stops partway / does some marks, not all":** review runs in batches of 8 candidates. The batch validator requires a decision for every candidate id, so a batch with a missing id is re-run.
- **"Does one step or the other / out of order":** `next_step()` returns the first step without a valid output file, and nothing else runs.
- **"Swears on the list still get through":** words are timed from faster-whisper word timestamps, not subtitle lines. Each mute is then checked in the rendered draft: the word must be gone from a re-transcription and the range must be silent. A failed mute is widened and re-rendered once, then flagged.
- **"Nudity missed":** a second detector (the ViT NSFW classifier already at `/models/nsfwcls/m.onnx`) scans the whole film alongside the NudeNet scan. Then the finished draft is rescanned outside its cuts with both detectors, and every hit becomes an unsure mark (times only).

**Tech Stack:** Python 3 stdlib on the host (runner, checklist). Inside the `video-editor` container: ffmpeg, faster-whisper, onnxruntime, NudeNet, OpenCV (`/work/tools/pylibs`). `claude -p` for judgment steps. systemd for the service.

**Spec:** docs/superpowers/specs/2026-12-15-movie-editor-design.md (sections "Job runner", "Draft preview", "Filter picker"). Plan 1: docs/superpowers/plans/2026-12-15-movie-editor-core.md. Skills it encodes: skills/clean-movie-edit, skills/mute-swearing, skills/find-movie-scenes, skills/get-synced-subtitles, skills/content-guide-lookup.

## Global Constraints
- One heavy job at a time. Before each heavy step, check `docker ps` for harvest-/grid-/bakeoff-/stems containers and for a running render or scan. If one is running, wait (poll every 60 s); never run in parallel.
- Heavy `docker run`/`exec` work: `--memory` ≤12g with a matching `--memory-swap`, `--cpus` set, `nice -n 19`. Check free RAM first and wait below 3 GB available. Swap on hal9000 has been full.
- Ed does not want to see nudity. Frames are looked at only by the headless Claude, and only times are reported. No frame images go in logs, the tool or chat.
- Never touch Jellyfin or `/videos/library` content (read-only music/subtitles only). Never overwrite originals. Drafts go to `/videos/out/drafts/<Title> - draft N (low-res).mp4`, with N one higher than any existing draft.
- The headless allow-list is limited to: `docker exec video-editor`, the scripts in work/tools, web search/fetch, writing inside the project folder and `/videos/out/drafts/`, and reading `/videos/in` and `/videos/library`. No deletes outside the project's own `scratch/`. Never edit compose files.
- Job writes never bump `rev` unless they change `marks` (Plan 1 ledger carry: a job-side bump makes Ed's next save fail with 409).
- The runner ignores dotfiles in `queue/` and tolerates a briefly empty request file (Plan 1 ledger carry).
- Word forms: a ticked word matches its forms (fucking, motherfucker, asshole, bitches). It never matches inside an unrelated word (class, assassin, pass, Dickens, scunthorpe).
- Default scene action is CUT. Blur/pan is used only when the scene matters to the story, and then it is flagged `unsure`. Ed's LEAVE IN list (kissing, shirtless men, towels, bare shoulders) is never cut.
- Every mark the job writes has `by: "claude"`, a `reason`, and `conf`. It gets `unsure: true` when the job could not check it.

## Review Focus
1. **A `claude -p` step that returns prose, partial JSON or nothing**, or times out. Expected: one re-run, then "needs you: <step> gave no valid answer". Never a half-written marks list.
2. **Runner or server restarts mid-job.** Expected: on restart the job resumes at the first step without a valid output file. Earlier steps are not redone, and no duplicate marks or draft numbers are created.
3. **Ed edits marks while a job runs.** Expected: his saves succeed (no 409 from job-state writes). The job's marks step merges into the current marks under the lock and keeps every `by: "ed"` mark.
4. **A movie with no subtitles found / no guide entry / zero candidates.** Expected: the job finishes with "needs you" items. The words step still runs from a Whisper transcript, and a valid empty result counts as done, not as a failure.
5. **Swear word at a line edge or repeated in one line** ("fuck, fuck"). Expected: every occurrence gets its own mute and its own verify result, and repeats are never merged into one.

---

### Task 1: Checklist core

**Files:**
- Create: `tools/jobrun/checklist.py`, `tools/jobrun/__init__.py`
- Test: `tools/jobrun/tests/test_checklist.py`

**Interfaces:**
- Produces: `Step(id:str, n:int, kind:'script'|'claude'|'batch', heavy:bool, validate:callable(data, projdir)->list[str])` (empty list = valid). `CLEAN_STEPS`, `NOTES_STEPS` (ordered lists). `out_path(projdir, step)->str` (`steps/%02d-%s.json`). `next_step(projdir, steps)->Step|None`. `record(projdir, step, data)` (validates, then writes atomically; raises `Invalid(errors)` without writing). `reset_from(projdir, steps, step_id)` (renames that and later outputs to `*.old`; used by re-apply).
- CLEAN_STEPS order (ids): `guides, subs, scan, scan2, candidates, review, words, marks, blur, draft, verify_mutes, verify_picture, report`. NOTES_STEPS: `notes, marks, blur, draft, verify_mutes, verify_picture, report`.

- [ ] **Step 1: Write the failing tests:**
  - `test_next_step_is_first_missing` (outputs for steps 1–2 exist → returns `scan`)
  - `test_invalid_output_not_counted` (an output file failing its validator → `next_step` returns that step)
  - `test_record_refuses_invalid_and_writes_nothing`
  - `test_order_fixed` (`[s.id for s in CLEAN_STEPS]` equals the list above)
  - `test_all_done_returns_none`
  - `test_reset_from_keeps_earlier`
- [ ] **Step 2: Run them.** `cd tools/jobrun && python3 -m unittest discover -s tests`. Expected: fail (no module).
- [ ] **Step 3: Implement.** Validators for each step live with the step's task below. Here, add a registry hook `VALIDATORS[id]` that defaults to "must be a JSON object with `ok: true`".
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: fixed ordered checklist with required output file per step`.

### Task 2: Job state without rev bump

**Files:**
- Modify: `tools/marker/projects.py`
- Test: `tools/marker/tests/test_projects.py`

**Interfaces:**
- Produces: `projects.job_update(root, slug, state=None, step=None, log=None, needs=None)`. It runs under the project lock, appends log lines (keeping the last 200), sets fields, and **does not change rev**. `projects.merge_claude_marks(root, slug, new_marks)` runs under the lock: it replaces all `by:"claude"` marks whose `status` is `open`, keeps every `by:"ed"` mark and every claude mark Ed touched (`touched: true`, set by the mark tool when Ed adds or edits a note or pins on a Claude mark, or `status` ok/done), and bumps rev once.
- `set_job_state` now calls `job_update` (no rev bump). The Plan 1 notes-job guard: `_job_post` refuses a new request while `job.state` is running (409 "a job is running").

- [ ] **Step 1: Write the failing tests:**
  - `test_job_update_keeps_rev`
  - `test_job_log_capped_200`
  - `test_merge_keeps_ed_marks_and_touched_claude_marks`
  - `test_merge_bumps_rev_once`
  - `test_ed_save_with_old_rev_after_job_update_succeeds`
- [ ] **Step 2: Run** `cd tools/marker && python3 -m unittest discover -s tests`. Expected: the new tests fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run all marker tests** (Python, and JS `node --test tools/marker/tests/*.test.mjs`). Expected: all pass.
- [ ] **Step 5: Commit** `projects: job state writes keep rev; merge claude marks under lock`.

### Task 3: Runner service

**Files:**
- Create: `tools/jobrun/runner.py`, `tools/jobrun/guard.py`, `tools/jobrun/job-runner.service`
- Test: `tools/jobrun/tests/test_runner.py`

**Interfaces:**
- Consumes: Task 1 checklist, Task 2 `job_update`.
- Produces:
  - `guard.heavy_busy()->str|None` (the name of what is running, or None) and `guard.ram_ok(min_gb=3)->bool`.
  - `runner.pick(queue_dir)->path|None`: oldest `*.json`, skipping dotfiles and empty or unparseable files, which are retried for up to 30 s.
  - `runner.run_job(req, steps, impl)`: `impl` maps step id → callable(projdir, req)->data. The loop is:
    1. Call `next_step`.
    2. Wait on the guard if the step is heavy.
    3. Run the step, then `record` its output.
    4. On `Invalid`, run once more. If it fails again, `job_update(state='needs you', needs=[...])` and stop.
    5. On success, log the line `"<n>/<total> <id>: <summary>"`.
  - Each request moves to `queue/done/` or `queue/failed/` after the job.
  - A lock file `queue/.running` makes sure only one job runs.
- Service: `User=claude-code`, `Nice=19`, `Restart=on-failure`, `WorkingDirectory` = live work/tools/jobrun, env `JOB_WORK=<work>`. It polls the queue every 10 s.

- [ ] **Step 1: Write the failing tests** (fake impls, temp dirs):
  - `test_runs_all_steps_in_order`
  - `test_stops_after_second_invalid_and_sets_needs`
  - `test_resume_skips_done_steps` (Review Focus 2)
  - `test_pick_ignores_dotfiles_and_waits_on_empty`
  - `test_heavy_step_waits_while_busy` (guard stubbed busy twice, then free)
  - `test_one_job_at_a_time_lock`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: queue runner, heavy-job and RAM guard, resume, systemd unit`.

### Task 4: Claude step wrapper and batches

**Files:**
- Create: `tools/jobrun/claude_step.py`, `tools/jobrun/prompts/{guides,review,notes}.md`
- Test: `tools/jobrun/tests/test_claude_step.py`

**Interfaces:**
- Produces:
  - `claude_step.ask(prompt_name, inputs:dict, out_file, timeout=1800)->dict`. It fills the template and runs `claude -p --output-format json --allowedTools <allow-list from Global Constraints>` in the project folder. The answer is read only from `out_file`, never from chat text.
  - `claude_step.batches(items, size=8)`.
  - `run_batched(step, items, prompt)`: each batch writes `scratch/<step>-bNN.json`; the merged result is recorded only when the union of ids equals the input ids.
- Each prompt begins with the matching skill rules (it quotes the skill files by path, so they are read rather than copied). It states the exact JSON shape, and it ends: "Write the file, then stop. Do not do any other step."
- `review.md` input: a batch of candidates `{id, t0, t1, why}` plus the guide items. For each id, Claude makes contact sheets in the container itself (coarse, then 0.25–0.5 s steps) and answers `{id, action: cut|blur|pan|mute|leave, start, end, reason, conf, story_note?, guide_item?}`. Edges go on shot edges with about 0.5 s margin, following the clean-movie-edit Step 7 rules. Sheets go in `scratch/` only.

- [ ] **Step 1: Write the failing tests** (`claude` replaced by a stub script on PATH):
  - `test_ask_reads_only_out_file`
  - `test_ask_timeout_raises`
  - `test_batch_missing_id_is_invalid` (Review Focus 1)
  - `test_batch_extra_id_is_invalid`
  - `test_prose_answer_is_invalid`
  - `test_batches_size_8`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: claude -p per step, batch must answer every id`.

### Task 5: Scene steps (guides → candidates → review)

**Files:**
- Create: `tools/jobrun/steps_scene.py`, `tools/scan2.py` (runs in the container)
- Test: `tools/jobrun/tests/test_steps_scene.py`

**Interfaces:**
- Consumes: `scenefind.py` (`/portainer/Files/AppData/Config/video-editor/work/scenefind.py`, existing; called with `--scan-json` when a scan exists) and Task 4.
- Produces these step implementations and validators:
  - `guides`: Claude step → `{ok, sites_tried:[≥4], items:[{text,sources}]}`. Valid if `items` is non-empty, or `sites_tried` has ≥4 entries.
  - `subs`: runs scenefind's subtitle fetch and align → `{ok, srt|null, shift, drift, notes}`. With `srt: null` the step is still valid, and it adds needs "subtitles need clicks: sound scan skipped".
  - `scan`: NudeNet picture scan plus sound scan via scenefind → its `candidates.json` copied in.
  - `scan2`: `scan2.py <movie> <out>`, the ViT classifier at 1 frame/s over the whole film (heavy). Hits are score ≥0.6, merged into ranges.
  - `candidates`: union of `scan`, `scan2` and guide items, merged within 10 s, each with an `id` and `why` (picture/sound/vit/guide).
  - `review`: `run_batched` over the candidates. Skipped as `{ok, decisions:[]}` when every scene action is Leave.

- [ ] **Step 1: Write the failing tests:**
  - `test_candidates_union_merges_within_10s`
  - `test_vit_only_hit_becomes_candidate`
  - `test_guides_valid_with_4_sites_and_no_items`
  - `test_subs_null_adds_needs`
  - `test_review_skipped_when_all_leave`
  - `test_scan2_ranges_from_scores` (pure merge function)
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.** `scan2.py` uses onnxruntime on `/models/nsfwcls/m.onnx` (input 384, class index 1, the same as `cockpit/bench.py` `cls`). It writes times and scores only.
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: scene steps, second detector over whole film`.

### Task 6: Words (swear mutes from word timings)

**Files:**
- Create: `tools/jobrun/words.py` (pure), `tools/word_times.py` (runs in the container, faster-whisper)
- Test: `tools/jobrun/tests/test_words.py`

**Interfaces:**
- Produces:
  - `words.forms_regex(ticked:list[str])`: whole-word matching of forms, with the exceptions listed in Global Constraints.
  - `words.subtitle_hits(srt, regex)->[{line_i, word, t0, t1, text}]`, one entry per occurrence.
  - `word_times.py <movie> <windows.json> <out.json>`: faster-whisper `word_timestamps=True`, model `small`, over each line window ±1.5 s. It also runs over the whole film when there are no subs.
  - `words.mutes(hits, whisper_words, pre=0.08, post=0.12)->[{word, t, end, line, source:'whisper'|'subtitle-estimate', unchecked}]`. Each subtitle hit is paired with the nearest unused whisper word of the same form inside its window.
- Step `words` is valid when every subtitle hit has exactly one mute row and the output has `words` in the shape Plan 1's Words found expects (`[{word, cat, t, end, muted}]`).

- [ ] **Step 1: Write the failing tests:**
  - `test_forms_match` (fuck, fucking, motherfucker, asshole, bitches)
  - `test_forms_no_false_hits` (class, assassin, pass, bass, Dickens, hello)
  - `test_repeat_in_line_gives_two_mutes` (Review Focus 5)
  - `test_unmatched_hit_is_subtitle_estimate_unchecked`
  - `test_margins_applied`
  - `test_every_hit_has_one_row`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: swear mutes from whisper word times, every hit accounted for`.

### Task 7: Marks, blur and draft

**Files:**
- Create: `tools/jobrun/steps_draft.py`, `tools/draft.py` (runs in the container)
- Test: `tools/jobrun/tests/test_steps_draft.py`

**Interfaces:**
- Consumes: Task 2 `merge_claude_marks`, `tools/auto_blur.py` (existing; honors a blur's own style).
- Produces:
  - `marks`: review decisions mapped by the project's scene actions (C, B, P, M) plus word mutes (M), each with `by:"claude"`, written through `merge_claude_marks`. Its output records the mark ids.
  - `blur`: auto_blur on detector hits inside B ranges (heavy).
  - `draft`: `draft.py` renders 640 wide with `-preset veryfast`. Mutes are 25 ms fades to 0 volume. Blurs are baked in. Pans are baked in exactly as the mark tool previews them: for each frame inside a P mark, find the picture area (bars), take one window size `RV.panSize(m, area)`, crop to `RV.panCrop(RV.panEdge(m, t), size, area)` and scale it back into the picture area only, so the black bars stay as they are (port pictureArea/panEdge/panSize/panCrop to Python, with a test that matches the JS on the same cases). Cut ranges get an 85% black overlay with a red "CUT m:ss" label, and the sound is muted there. Output is the next N name. The result is valid only if the file exists and its duration is within 1 s of the source.
  - Sets `drafts[]` and `job.state='ready'` only at `report`.

- [ ] **Step 1: Write the failing tests** (filter-string and naming functions are pure):
  - `test_next_draft_number`
  - `test_mute_filter_has_each_range`
  - `test_cut_overlay_ranges`
  - `test_marks_step_uses_scene_actions` (nudity=blur → B, sex_heard=mute → M)
  - `test_draft_invalid_if_short`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: marks merge, tracked blur, low-res draft`.

### Task 8: Check the draft (mutes and picture)

**Files:**
- Create: `tools/jobrun/verify.py`, `tools/verify_draft.py` (runs in the container)
- Test: `tools/jobrun/tests/test_verify.py`

**Interfaces:**
- Produces:
  - `verify_mutes`: for each M mark, re-transcribe the draft at [t-1, end+1] with word timestamps and measure RMS inside [t, end]. A mute passes when no form of its word is heard inside the range and the RMS is below -50 dBFS.
    - Failures are widened by 0.15 s each side. Then the runner resets from `draft` and re-runs once (`attempt` is stored in the output).
    - Still failing: the mute gets `unsure:true` and an S mark "swear may still be heard", and needs lists it.
    - Output: `{ok, checked:n, passed:n, failed:[...], attempt}`.
  - `verify_picture`: NudeNet (thr 0.25) and ViT (≥0.6) on the draft every 0.5 s outside cut ranges. Each hit range becomes a new `N` mark, `by:"claude"`, `unsure:true`, note "possible nudity left in, check". Output is times only.
  - `report`: counts per step, needs list, draft name. Sets `job.state='ready'`.

- [ ] **Step 1: Write the failing tests** (pure decision functions):
  - `test_mute_fails_when_word_heard`
  - `test_mute_fails_when_loud`
  - `test_widen_once_then_flag`
  - `test_picture_hits_outside_cuts_only`
  - `test_report_lists_needs`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: verify mutes in draft audio, rescan draft for nudity`.

### Task 9: Notes job

**Files:**
- Modify: `tools/jobrun/steps_scene.py` (notes step)
- Test: `tools/jobrun/tests/test_notes.py`

**Interfaces:**
- `notes`: `run_batched` over open marks that have a note (S, N, or any note). Each answer is `{id, status:'done', reply, change:{start?,end?,mode?,gain_db?}|null}`, and the batch must answer every open note. Changes are applied through `merge_claude_marks`. Ed's own marks get only status and reply, never other changes, unless the note asks for one.

- [ ] **Step 1: Write the failing tests:**
  - `test_every_open_note_answered`
  - `test_ed_mark_change_only_status_reply_when_not_asked`
  - `test_notes_then_draft_order`
- [ ] **Step 2: Run.** Expected: fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: pass.
- [ ] **Step 5: Commit** `jobrun: notes job answers every open note`.

### Task 10: Go live on a test clip

- [ ] Back up the files being replaced to `hal9000-ops/backups/job-runner-<date>/`. Copy `tools/jobrun` and the new container scripts into the live work/tools. Install `job-runner.service` (user claude-code) and enable it. Undo: disable the unit and restore the backup.
- [ ] Check RAM after starting the service.
- [ ] End-to-end on a short test clip in `/videos/in` (a 3–5 min piece with known swears and one known scene). Expected:
  - all 13 steps are logged in order;
  - the draft exists and every mute passes, or is flagged;
  - the picture rescan reports times only;
  - the mark tool shows the project as ready.
- [ ] Kill the runner mid-job once and restart it. Expected: it resumes at the same step (Review Focus 2).
- [ ] Update handoff.md, the README and the ledger. Commit `jobrun: live`.
