# Quick check, pause-and-ask and gallery review: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every job gets one of three modes: Normal, Quick check or I'm feeling lucky. In all three, Claude scans and makes the calls. In Normal and Quick check, spots Claude is still unsure about pause the job behind a blurred Keep/Skip gallery. Quick check ends in a gallery of the cut edges, with a Render button. The mark tool can open the same gallery for any cut.

**Architecture:**
- The gallery page and its small web server move into the repo, as `tools/lanshow/`. Answers are accepted only through Tailscale.
- One pure module, `jobrun/gallery.py`, picks frame times and turns Ed's answer into mark changes.
- One step module, `jobrun/steps_gallery.py`, grabs frames, has Claude blur and re-check them, and publishes the page.
- A paused job is a request parked in `queue/waiting/`. The runner moves it back to the queue when the gallery's `answer.json` appears, and the job resumes from its run folder.

**Tech Stack:**
- Python 3.13 stdlib: the runner, the mark tool server, the lanshow server.
- Plain JS: review.js (pure, node tests) and review-ui.js (DOM).
- ffmpeg in the video-editor container.
- `claude -p` batches through claude_step.run_batched.

**Spec:** docs/superpowers/specs/2026-12-16-gallery-review-design.md

**Not in this plan (Plan B, later):** home job screen with the project list, several source videos per job, job notes, starting a job from chat.

## Global Constraints

- Ed never sees an unblurred breast, butt, penis or vagina. When Claude only MIGHT see one (not sure), it blurs that spot anyway (Ed 2026-12-16). Blur only those parts with generous boxes, never whole people or frames. Every blurred frame is re-checked by a second Claude look. A frame still unsafe after `BLUR_ROUNDS = 2` is left out of the page: it shows a grey "hidden: could not blur safely" tile with its Keep/Skip checkboxes.
- Images never go to the chat. Only `claude -p` job steps read frames.
- Nothing renders without Ed: the gallery's Render button (Quick check), Approve & render, or I'm feeling lucky's auto render.
- Mode values are exactly `"normal"`, `"quick"` and `"lucky"`. Labels: "Normal", "Quick check", "I'm feeling lucky". Start job opens on Normal every time.
- Gallery frames: every `GALLERY_STEP = 0.5` s from `EDGE_WINDOW = 3.0` s before to 3.0 s after each cut edge. For an unsure spot, the range ±`ASK_PAD = 0.5` s, at most `MAX_GALLERY_FRAMES = 400` per gallery. Frame width is 1280, with a 64 px yellow timestamp.
- Show folder: `/portainer/Files/AppData/Config/hal9000-ops/tmp/show/<gallery id>/`. The gallery id is `<slug>-<kind>-<UTC stamp>`. Link: `https://hal9000-admin.tailf9328.ts.net:8798/<gallery id>/index.html`.
- lanshow listens on `192.168.1.111:8798` (GET only, for the server browser) and on `127.0.0.1:8796` (GET and POST answer). Tailscale serve `https:8798` proxies to `http://127.0.0.1:8796`.
- Gallery page layout (Ed):
  - the picture, then the timeline strip, then Back and Next buttons with the Keep and Skip checkboxes (their words UNDER the boxes);
  - Keep all and Cut all as buttons that set every frame;
  - a note per frame, and comment dots placed by tapping the picture;
  - Send answer, plus a Render button only on Quick-check galleries;
  - small buttons (font 20px), no text selection except in the note box.
- One heavy step at a time (existing guard). ffmpeg runs under `nice -n 19` in the container.
- Commit trailer:
  - Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  - Claude-Session: https://claude.ai/code/session_01WpudYQXukfpSDBvBzwjm1s
- Tests:
  - `cd tools/jobrun && python3 -m unittest discover -s tests`
  - `cd tools/marker && python3 -m unittest discover -s tests && node --test tests/*.mjs`
  - `cd tools/lanshow && python3 -m unittest discover -s tests && node --test tests/*.mjs`

## Review Focus

1. Ed changes a cut in the mark tool while a gallery is waiting. The answer still applies by film time, against the live marks. One Needs line says "Marks changed since the gallery was made: check <m:ss>" for every edge that moved. (Task 3 test `test_apply_after_marks_changed_warns`.)
2. Ed sends twice, or sends from an old tab. Only the first answer for a gallery is applied. A later one is kept as `answer-late-<stamp>.json` and leaves one Needs line. (Task 5 test `test_second_answer_not_applied`.)
3. A POST reaches the LAN port. It is refused with 405, and nothing is written. (Task 1 test `test_lan_port_refuses_post`.)
4. A waiting job's run folder or gallery folder disappears (tmp cleanup after 10 days). The runner moves the request to failed with "Gallery gone: start the job again". It never loops. (Task 5 test `test_waiting_with_missing_gallery_fails_once`.)
5. Every frame in an ask gallery is hidden as unsafe. The page still lists the spots and lets Ed answer Keep or Skip per hidden tile. (Task 4 test `test_all_hidden_still_publishes`.)

---

### Task 1: lanshow in the repo, with answers accepted only through Tailscale

**Files:**
- Create: `tools/lanshow/serve.py`, `tools/lanshow/page.py`, `tools/lanshow/lan-show.service`, `tools/lanshow/tests/test_serve.py`, `tools/lanshow/tests/test_page.py`, `tools/lanshow/tests/page.test.mjs`
- Reference (live copies, not in the repo): `/portainer/Files/AppData/Config/hal9000-ops/tools/lan-show/serve.py` and `make_gallery.py` are today's working versions. Port them; don't import them.

**Interfaces:**
- Produces:
  - `page.build(frames: list[dict], question: str, render_button: bool) -> str`. Each frame is `{"file": "f487.7.jpg" | None, "t": float, "label": "8:07.7", "group": str}`. `file` None means a hidden tile.
  - The page POSTs to `answer`: `{"question", "render": bool, "frames": [{"t", "choice": "keep"|"skip"|null, "note": str, "dots": [{"x","y","text"}]}]}`.
  - `serve.make_servers(root, lan=("192.168.1.111",8798), local=("127.0.0.1",8796))`.
  - The POST handler writes `<root>/<gallery>/answer.json`, only if no answer.json exists yet. Otherwise it writes `answer-late-<stamp>.json`.

- [ ] **Step 1: Write the failing tests**
  - `test_lan_port_refuses_post`: a POST to the LAN handler returns 405 and no file is created.
  - `test_local_post_writes_answer`: a POST to the local handler writes answer.json, adds `received`, and leaves no `.answer.tmp`.
  - `test_second_post_is_late`: a second POST writes `answer-late-*.json`, and answer.json is unchanged.
  - `test_post_outside_gallery_404`: `/../x/answer`, `/nofolder/answer` and bodies over 65536 bytes (413) are rejected.
  - `test_page_has_checkboxes_and_buttons`: the build output has 2 per-frame checkboxes, buttons Back, Next, Keep all, Cut all and Send answer, and a Render button only when `render_button=True`.
  - `test_hidden_tile`: a frame with file None renders the text "hidden: could not blur safely" and no `<img src` for it.
  - In node, `page.test.mjs`, extract the page script and run it with stub elements:
    - setAll('keep') ticks every frame;
    - per-frame notes stay with their frame;
    - dots add, edit and remove, and their text is escaped;
    - Send refuses an all-empty answer;
    - Render sends `render: true`.
- [ ] **Step 2: Run them, expect FAIL** (no modules).
- [ ] **Step 3: Implement `serve.py` and `page.py`.**
  - Port the live versions.
  - Rename the JS `all()` to `setAll()`: inline handlers resolve `all` to `document.all`.
  - Escape `%` if you keep %-formatting.
  - `lan-show.service`: `ExecStart=/usr/bin/python3 <work>/tools/lanshow/serve.py /portainer/Files/AppData/Config/hal9000-ops/tmp/show`.
- [ ] **Step 4: Run the lanshow tests, expect PASS.**
- [ ] **Step 5: Commit** `lanshow: gallery page and server in the repo; answers only via Tailscale`.

### Task 2: Three modes on Start job, the request and the chain

**Files:**
- Modify: `tools/marker/server.py` (/api/job), `tools/marker/review.js` (jobBody, modeLabel), `tools/marker/review-ui.js` (Hands-off section becomes Mode), `tools/jobrun/verify.py` (report_impl chain), `tools/jobrun/runner.py` (after lucky)
- Test: `tools/marker/tests/test_server_jobs.py`, `tools/marker/tests/review.test.mjs`, `tools/jobrun/tests/test_verify.py`, `tools/jobrun/tests/test_runner.py`

**Interfaces:**
- Produces:
  - `RV.jobBody(movie, prof, mode) -> {movie, filters, mode}`.
  - `RV.MODES = [["normal","Normal"],["quick","Quick check"],["lucky","I'm feeling lucky"]]`.
  - Clean request field `mode` ∈ MODES. A request with no mode but the old fields maps as: `lucky` + `auto_render` → "lucky", `lucky` alone → "quick", neither → "normal".
  - The lucky request carries `mode`.
  - After a lucky job is done: mode "lucky" runs `_auto_render` (as today); mode "quick" queues a `gallery` request `{scope: "edges", render_button: true}` (Task 4); mode "normal" does nothing more.

- [ ] **Step 1: Failing tests:**
  - `test_job_mode_values`: 400 for any other mode, or for a non-string.
  - `test_old_fields_map_to_mode`: the mapping above.
  - jobBody tests in node.
  - `test_clean_report_always_chains_lucky_with_mode`: every mode queues lucky once.
  - `test_runner_after_lucky_by_mode`: lucky → auto render, quick → gallery request, normal → none.
  - UI: the summary row reads "Mode: Quick check".
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
  - The Mode section is three radio buttons with the words under them, defaulting to Normal each time the picker opens. It replaces the lucky and Auto render checkboxes.
  - Keep scroll when changing mode, as the lucky tick does today.
- [ ] **Step 4: Run all three suites, expect PASS.**
- [ ] **Step 5: Commit** `jobs: three modes (Normal, Quick check, I'm feeling lucky)`.

### Task 3: gallery.py (pure): frame times and applying Ed's answer

**Files:**
- Create: `tools/jobrun/gallery.py`, `tools/jobrun/tests/test_gallery.py`

**Interfaces:**
- Produces:
  - `edge_frames(marks, length, only_id=None) -> list[{"t", "group", "mark_id", "side": "start"|"end"}]`.
    - Covers every C mark (or only `only_id`), every `GALLERY_STEP` from edge−EDGE_WINDOW to edge+EDGE_WINDOW, clamped to [0, length].
    - Times are rounded to 0.1 and deduplicated across nearby edges. Groups are labelled like "Cut 7:32.9–8:07.6, start".
  - `ask_frames(items, length) -> list[...]`, the same shape, `side: "spot"`, over each item's start−ASK_PAD … end+ASK_PAD.
  - `cap(frames) -> frames`: at most MAX_GALLERY_FRAMES, evenly thinned per group.
  - `apply_answer(marks, frames, answer, length) -> (marks, lines)`.
    - Every choice is a cell `[t − GALLERY_STEP/2, t + GALLERY_STEP/2]`. The new cut set is (C intervals ∪ skip cells) − keep cells.
    - The C marks are rebuilt from it. A mark keeps its id, note and reason when its interval survives. A split piece gets a new id and copies the note. A new interval gets `{"mode":"C","by":"ed","reason":"Ed: gallery"}`.
    - Answer times not in `frames` are ignored. Notes and dots are appended to the nearest C or N mark's note as `"Ed (gallery m:ss.s): <note>; dot (x,y): <text>"`.
    - Lines are like `"Gallery: cut 7:32.5–8:37.0 now 7:32.95–8:07.45"`, `"Gallery: kept 8:31.75–8:36.6 back in"` and `"Gallery: new cut 2:10.0–2:11.0"`.
  - `apply_ask(marks, items, frames, answer, length) -> (marks, lines, answers)`, for a paused lucky step. It turns each ask item's frames into a lucky answer the existing `lucky.apply_lucky` takes:
    - flag: any Skip → "cut"; all Keep → "ok".
    - leave_cut: any Keep → "keep"; all Skip → "remove".
    - edges: spans from the Skip frames' cells.
    - Frames with no choice keep that item unsure, and it is decided the lucky way (cut).
- [ ] **Step 1: Failing tests:**
  - `test_edge_frames_window_and_clamp`
  - `test_dedupe_close_edges`
  - `test_cap_thins_evenly`
  - `test_keep_frames_shrink_cut`: Crystal Lake. Cut 452.5–494.5. Keep at 487.5–494.0 gives a cut of 452.5–487.25.
  - `test_skip_frames_extend_cut`
  - `test_keep_middle_splits_with_new_id`
  - `test_skip_outside_new_cut_by_ed`
  - `test_unknown_times_ignored`
  - `test_notes_and_dots_go_to_nearest_mark`
  - `test_apply_after_marks_changed_warns`
  - `test_apply_ask_maps_each_kind`
  - `test_unanswered_ask_item_stays_unsure`
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** with plain interval lists, no third-party code.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `gallery: frame times and applying Ed's answer (pure)`.

### Task 4: steps_gallery: frames, Claude blur, re-check, publish; the gallery job

**Files:**
- Create: `tools/jobrun/steps_gallery.py`, `tools/jobrun/prompts/blur_check.md`, `tools/jobrun/tests/test_steps_gallery.py`
- Modify: `tools/jobrun/checklist.py` (GALLERY_STEPS), `tools/jobrun/runner.py` (STEPS, registration), `tools/marker/projects.py` (queue_request kinds add "gallery" and "apply"), `tools/marker/server.py` (`POST /api/gallery?slug=[&mark=<id>]`, Tailscale-only like /api/render)

**Interfaces:**
- Consumes: `gallery.edge_frames`, `gallery.ask_frames`, `gallery.cap`, `lanshow.page.build`, `claude_step.run_batched`.
- Produces:
  - `build_gallery(projdir, req, frames, question, render_button) -> {"id", "url", "dir", "shown", "hidden"}`. It grabs frames into `scratch/gallery/` with `steps_render.grab_frames`-style ffmpeg (adding the timestamp), then has Claude find boxes.
  - The `blur_check` prompt answers `{"answers": [{"id": "<frame file>", "boxes": [[x0,y0,x1,y1],...], "safe": true|false}]}`. A box covers only breasts, butts or genitals.
  - The boxes are applied with ffmpeg pixelate (like lanshow's blur_box), then a second blur_check look runs on the blurred frames, up to BLUR_ROUNDS. Frames still unsafe become hidden tiles.
  - It copies the frames to the show folder and writes `index.html` (page.build) and `gallery.json` `{id, kind, slug, rev, frames, made_at}`.
  - GALLERY_STEPS: `gallery_frames` (script, heavy), `gallery_blur` (batch), `gallery_publish` (script).
  - Publishing sets `job.gallery = {"id", "url", "kind": "review", "made_at"}`, adds the Needs line `"Gallery ready: <url>"` and sets state `"waiting for you"`.
  - `/api/gallery` queues `{"scope": "edges"|"mark", "mark": id?, "render_button": bool}`. It is refused (409) while a job for the film is queued, running or waiting.
- [ ] **Step 1: Failing tests:**
  - `test_blur_prompt_names_only_private_parts`
  - `test_boxes_validated` (fractions 0–1, x0<x1, y0<y1)
  - `test_unsafe_after_two_rounds_hidden`
  - `test_all_hidden_still_publishes`
  - `test_publish_writes_gallery_json_and_needs_url`
  - `test_api_gallery_queues_and_refuses_when_busy`
  - Stub `run_batched` and ffmpeg as the steps_render tests do.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** The prompt repeats Ed's rules: only those four parts, blur a spot even when only unsure it shows one, generous boxes, backs OK, a breast seen from the side is a breast, look hard at dark wide shots, notes may describe.
- [ ] **Step 4: Run the jobrun and marker suites, expect PASS.**
- [ ] **Step 5: Commit** `gallery job: frames, Claude blur and re-check, publish`.

### Task 5: Pause and ask in lucky steps; the waiting queue; applying answers

**Files:**
- Modify: `tools/jobrun/steps_lucky.py`, `tools/jobrun/checklist.py` (LUCKY_STEPS adds `ask_ed` after lucky_review and `ask_ed2` after lucky_recheck; APPLY_STEPS), `tools/jobrun/runner.py` (waiting folder, answer watcher, apply chain), `tools/marker/projects.py` (BUSY_STATES adds "waiting for you"; `_requests_for` also scans `queue/waiting`)
- Test: `tools/jobrun/tests/test_steps_lucky.py`, `tools/jobrun/tests/test_runner.py`

**Interfaces:**
- Consumes: `gallery.apply_ask`, `gallery.apply_answer`, `steps_gallery.build_gallery`.
- Produces:
  - In mode "normal" or "quick", `_apply` holds back answers with `unsure: true` instead of applying them, and records them in the step output as `"ask": [item...]`. Mode "lucky" is unchanged.
  - `ask_ed` (script, not heavy):
    - no ask items → `{ok, asked: 0}`;
    - no answer yet → build_gallery(ask_frames, question "Claude is still unsure here: Keep or Skip?", render_button False), then raise `cl.Paused(gallery_id)`;
    - answer.json present → apply_ask through `projects.update_marks`, output `{ok, asked: n, lines}`.
  - The runner on `cl.Paused`: moves the request to `queue/waiting/`, keeps the run folder, sets state "waiting for you" and the Needs line `"Gallery ready: <url>"`, and releases the lock.
  - Each loop the runner checks every request in `queue/waiting/`:
    - gallery `answer.json` exists → move the request back to `queue/` (it resumes and ask_ed applies);
    - gallery folder or run folder gone → move it to failed with "Gallery gone: start the job again".
  - Review galleries (Task 4, state "waiting for you", `job.gallery.kind == "review"`): when answer.json appears, the runner queues an `apply` request `{gallery: id}`.
    - APPLY_STEPS: `gallery_apply` (script: apply_answer through update_marks, lines to the log, moves the answer to `answer-applied-<stamp>.json`), then marks, blur, draft, verify_mutes, verify_picture, report.
    - When the answer has `render: true`, after report → `_auto_render`-style queue_render with `extra={"gallery": id}`.
  - Late or second answers stay as files; one Needs line.
- [ ] **Step 1: Failing tests:**
  - `test_quick_unsure_held_back_lucky_applied`
  - `test_ask_ed_pauses_with_gallery`
  - `test_ask_ed_applies_answer_on_resume`
  - `test_waiting_request_requeued_on_answer`
  - `test_waiting_with_missing_gallery_fails_once`
  - `test_other_jobs_run_while_waiting`
  - `test_review_answer_queues_apply_then_render_only_if_render_true`
  - `test_second_answer_not_applied`
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run all suites, expect PASS.**
- [ ] **Step 5: Commit** `lucky: pause and ask Ed in Normal and Quick check; apply gallery answers`.

### Task 6: Mark tool: gallery buttons, links, states

**Files:**
- Modify: `tools/marker/review.js`, `tools/marker/review-ui.js`, `tools/marker/review.css`
- Test: `tools/marker/tests/review.test.mjs`

**Interfaces:**
- Consumes: `POST /api/gallery`, `job.gallery`, state "waiting for you".
- Produces:
  - `RV.linkify(text) -> html`: esc first, then wrap `https://hal9000-admin.tailf9328.ts.net:8798/...` in `<a target=_blank>`.
  - `RV.canGallery(job)`: true when the state is ready or rendered.
  - UI:
    - the report's top line "Review the cuts in a gallery?" with a **Make gallery** button, shown when canGallery;
    - a **Gallery** button on the selected C mark's row, which POSTs `mark=<id>`;
    - Needs links are clickable;
    - the state chip shows "waiting for you".
- [ ] **Step 1: Failing node tests:**
  - `linkify` escapes and links only that host;
  - `canGallery` states;
  - the waiting state counts as busy for Send notes and Start job (jobBusy).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the marker suites, expect PASS.**
- [ ] **Step 5: Commit** `mark tool: Make gallery, per-cut Gallery, clickable gallery links`.

### Task 7: Lucky edges learn the Crystal Lake lesson

**Files:**
- Modify: `tools/jobrun/steps_lucky.py` (edges items carry `captions`), `tools/jobrun/prompts/lucky.md`
- Test: `tools/jobrun/tests/test_steps_lucky.py`, `tools/jobrun/tests/test_claude_step.py`

**Interfaces:**
- Produces:
  - Each edges item gets `"captions": [{"t0","t1","text"}]`: the hearing-impaired caption cues from mark.start−10 to mark.end+10, aligned with the subs step's shift. The list is empty when there are no captions.
  - New prompt rules, verbatim:
    - "When a kill or attack follows sex, the sex ends at the last sex sound or sex line in the captions, or where the attacker appears, whichever is first. Keep from there."
    - "After that, cut only shots that show breasts, butts or genitals. Backs and shoulders are fine."
    - "A shot with no sex and no nudity at the start (for example the killer watching) is kept."
- [ ] **Step 1: Failing tests:**
  - `test_edges_item_has_captions_in_window`
  - `test_edges_item_no_captions_empty_list`
  - `test_lucky_prompt_has_kill_after_sex_rule`
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `lucky: edges use captions; kill-after-sex rule (Crystal Lake lesson)`.

## Deploy (controller, after the final review and Ed's OK)

1. Back up the live files.
2. Copy `tools/jobrun`, `tools/marker` and `tools/lanshow` to the live work/tools.
3. Point lan-show.service at the repo copy. The local port is 8796.
4. Run `tailscale serve --https=8798 http://127.0.0.1:8796`.
5. Restart job-runner, marker-tool and lan-show.
6. Copy cockpit/ (Task 13 from the lucky plan), then restart video-editor when nothing runs.
7. Test on the zz-lucky-test clip in Quick check mode.
