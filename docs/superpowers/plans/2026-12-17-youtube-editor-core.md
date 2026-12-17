# YouTube editor — Plan 1: core (transcript-pinned edit, review page, preview, render)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ed drops a talking-to-camera recording in `videos/in`; the job transcribes it by itself and sends a transcript page; Ed notes per paragraph what happens there (or tells Claude in chat); a Claude step turns the notes into pinned items; gets a phone review page with a low-res preview, answers OK/Redo/Note/pick/tap, and taps Render for the full-size file.

**Architecture:** A new package `tools/youtube/` holds the edit model (`edit.json`), phrase pinning, the review page and the container renderer. Jobs run in the existing job runner (`tools/jobrun`, same queue: one heavy job at a time across movie and YouTube work) as three new job kinds. A YouTube project is a normal project folder in the projects root with `project.json` `"kind": "youtube"` (so `projects.job_update/add_needs/queue_request` and the runner work unchanged) plus its own `edit.json`. Pages are published into the lanshow show folder and answered through lanshow's existing POST; the runner's watcher queues the apply.

**Tech Stack:** Python 3.13 stdlib, unittest; FFmpeg 7.1 and faster-whisper (`/work/tools/word_times.py`) inside the `video-editor` container; plain HTML/JS page (no framework), node --test for page JS.

**Spec:** docs/superpowers/specs/2026-12-17-youtube-editor-design.md

Later plans (not here): 2 order page + joining clips; 3 green screen + split layout; 4 free no-credit stock finders (B-roll, music); 5 Shorts.

## Global Constraints
- The transcript is the timeline: every item is pinned to Ed's words (phrase → start; end = end of that sentence unless given). A phrase found 0 or 2+ times becomes a "tap which one" question, never a guess.
- Page holds only: Preview, OK / Redo / Note per item, inline Picks, Tap on a frame, Send, Render. No timeline, sliders or settings.
- Top of every page: a title (`PREVIEW CHECK`) and one line saying what to look for (same `#tt`/`#hl` look as lanshow/page.py).
- Render button only posts `render: true`; it is enabled only when every item is OK. Nothing full-size renders without it.
- Ed's answers are final: an item Ed marked OK is never asked again; a pick or tap he made is kept.
- Files: recordings from `/videos/in`; assets only from `/videos/library/{broll,music,intro,outro,photos,stickers}`; outputs `/videos/out/<title> - YT.mp4`, then `- YT 2.mp4`… never overwriting; preview `/videos/out/drafts/<title> - YT preview N (low-res).mp4`.
- Everything that starts work needs the Tailscale login header (lanshow POST already enforces it); pages are served on the tailnet address.
- Heavy steps run in the container with `nice -n 19`; never edit originals.
- Commit trailer per repo convention; deploy only when the runner is idle (`ps --ppid $(systemctl show job-runner -p MainPID --value)` empty).

## Review Focus
1. A phrase with different punctuation/case or a split contraction ("I'm" vs "I am", "look here, to my right") — expected: still matched (normalized words) — test in Task 2.
2. Two items overlapping in time (image + B-roll on the same sentence) — expected: both render, B-roll under, image/text above — test in Task 5.
3. B-roll shorter than its span — expected: it loops; longer — trimmed — test in Task 5.
4. Ed answers a page for an older edit after Claude rebuilt it — expected: answers apply by item id, items that no longer exist are reported, not applied — test in Task 7.
5. Render tapped while an item is Redo or unanswered — expected: page button disabled; a forged `render:true` is ignored by apply — test in Tasks 6 and 7.

---

### Task 1: Edit model and YouTube project

**Files:**
- Create: `tools/youtube/__init__.py`, `tools/youtube/edit.py`
- Modify: `tools/marker/projects.py` (queue_request kinds; list_projects skips kind youtube)
- Test: `tools/youtube/tests/test_edit.py`, `tools/marker/tests/test_projects.py`

**Interfaces:**
- Produces:
  - `edit.new_project(root: str, title: str, source: str) -> str` (slug). Writes `<root>/<slug>/project.json` = `{"kind":"youtube","title","slug","rev":1,"marks":[],"source":{"file":"/videos/in/<source>"},"job":{"state":"new","step":"","log":[],"needs":[]}}` and `edit.json` = `{"title","source","rev":1,"cuts":[],"items":[]}`. Slug from `projects.slugify`, suffix `-2…` when taken.
  - `edit.load(root, slug) -> dict`, `edit.save(root, slug, ed: dict, rev: int) -> int` (atomic, raises `edit.StaleRev` when rev differs, returns new rev).
  - Item dict: `{"id": "i<n>", "kind": one of KINDS, "phrase": str|None, "at": "start"|"end"|None, "occurrence": int|None, "until": str|None, "start": float|None, "end": float|None, "params": dict, "choices": list[str], "chosen": str|None, "pos": {"x","y","w","h"}|None (0–1 of frame), "status": "pending"|"ok"|"redo"|"where", "note": str}`.
  - `edit.KINDS = ("image", "text", "lowerthird", "broll", "intro", "outro", "music")`.
  - `edit.add_item(ed, kind, phrase=None, at=None, until=None, params=None, choices=None) -> dict` (assigns next id, status pending).
  - `projects.queue_request` accepts kinds `yt_build`, `yt_apply`, `yt_render`; `projects.list_projects` skips `kind == "youtube"`.

- [ ] **Step 1: Write failing tests** — `test_new_project_writes_both_files` (kinds/fields above, slug `my-first-video` from title "My first video", second one `my-first-video-2`), `test_save_stale_rev_refused`, `test_add_item_ids_and_kind_checked` (`ValueError` on kind "zoom"), `test_add_item_needs_phrase_or_at` (`ValueError` when neither); in marker: `test_queue_request_accepts_yt_kinds`, `test_list_projects_skips_youtube`.
- [ ] **Step 2: Run** `cd tools/youtube && python3 -m unittest discover -s tests` and `cd tools/marker && python3 -m unittest discover -s tests` — Expected: FAIL (module missing / ValueError bad kind).
- [ ] **Step 3: Implement** `tools/youtube/edit.py` and the two `projects.py` changes. `tests/helpers.py` in youtube puts `tools/` and `tools/marker` on sys.path (same pattern as marker/tests/helpers.py).
- [ ] **Step 4: Run both suites** — Expected: OK.
- [ ] **Step 5: Commit** `youtube: edit model and project`.

### Task 2: Pin items to Ed's words

**Files:**
- Create: `tools/youtube/pin.py`
- Test: `tools/youtube/tests/test_pin.py`

**Interfaces:**
- Consumes: words `[{"w": str, "t0": float, "t1": float}]` (word_times.py output), item dicts (Task 1).
- Produces:
  - `pin.norm(text: str) -> list[str]` — lowercase, strip punctuation, expand `'m 're 's 've 'll 'd n't` to `am are is have will would not`.
  - `pin.find(words, phrase) -> list[tuple[float, int]]` — (start time, index of last word) of every match.
  - `pin.sentence_end(words, i) -> float` — t1 of the first word at/after i ending in `.?!` or followed by a gap > `GAP = 0.7` s; else the last word's t1.
  - `pin.resolve(ed: dict, words, length: float) -> list[str]` — sets each item's start/end; `at:"start"` → 0, `at:"end"` → length (outro/intro/music spans handled by renderer); 1 match → start = match, end = `until` match end or sentence_end; 0 or 2+ matches and no `occurrence` → status `"where"`, start/end None. Returns lines like `"#3 'look here to my right' found 2 times: Ed taps which"`.

- [ ] **Step 1: Write failing tests** — `test_norm_contractions_and_punctuation` (`"Look here, to my RIGHT!"` and `"I'm"`→`["i","am"]`), `test_find_two_matches`, `test_resolve_single_match_to_sentence_end` (words for "so look here to my right. next part" → start = t0 of "look", end = t1 of "right"), `test_resolve_until_phrase`, `test_resolve_twice_needs_where`, `test_resolve_occurrence_picks_second`, `test_resolve_not_found_needs_where`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement** `pin.py`.
- [ ] **Step 4: Run** — Expected: OK.
- [ ] **Step 5: Commit** `youtube: pin items to Ed's words`.

### Task 3: Claude's command line (how dictation becomes the edit)

**Files:**
- Create: `tools/youtube/ytcli.py`
- Test: `tools/youtube/tests/test_ytcli.py`

**Interfaces:**
- Consumes: Task 1, Task 2.
- Produces: `python3 ytcli.py <command>` with `ROOT` = projects root (env `YT_ROOT`, default `/srv/mergerfs/storage/storage/videos/library/editor/work/projects`):
  - `new "<title>" "<file in videos/in>"` → prints slug; refuses a file not in `/srv/.../videos/in`.
  - `add <slug> <kind> [--phrase P] [--at start|end] [--until P] [--text T] [--file F] [--side left|right] [--choices F1,F2,F3]` → prints item id; `--file`/`--choices` must exist under the matching `videos/library/<folder>` (broll, music, intro, outro, photos, stickers) else exit 2 with the reason.
  - `drop <slug> <id>`, `list <slug>` (one line per item: id, kind, pinned words, status).
  - `build <slug>` → `projects.queue_request(ROOT, "yt_build", slug, {})`; `render <slug>` → `yt_render` (only used after Ed taps Render or says so in chat).
  - Edits use `edit.save` with the loaded rev (retry once on StaleRev).

- [ ] **Step 1: Write failing tests** (temp root, `videos/in` + `library/*` folders under a temp `VIDEOS` env): `test_new_and_add_image_with_caption` (`add s image --phrase "look here to my right" --file photos/a.jpg --text "show me the money" --side right` → item params `{"file":"photos/a.jpg","text":"show me the money","side":"right"}`), `test_add_refuses_file_outside_library`, `test_choices_three_broll`, `test_build_queues_request`.
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — OK. **Step 5: Commit** `youtube: ytcli for dictated edits`.

### Task 3b: Headless start and the transcript page

**Files:**
- Create: `tools/youtube/watch_in.py`, `tools/youtube/transcript_page.py`, `tools/youtube/prompts/notes_to_items.md`
- Modify: `tools/youtube/steps.py`
- Test: `tools/youtube/tests/test_watch_in.py`, `tools/youtube/tests/test_transcript_page.py`, `tools/youtube/tests/test_notes.py`

**Interfaces:**
- `watch_in.scan(videos_in: str, root: str, seen_path: str) -> list[str]` — called from `runner.watch`: a video in videos/in that is new, stable (same size for 60 s) and not a movie-editor project source → `edit.new_project` + `queue_request("yt_start")`; returns new slugs. Skips files Ed named with a leading `zz` or `movie-` (test clips / movie jobs) and anything already seen.
- `YT_START_STEPS = [("yt_words","script",True), ("yt_paragraphs","script",False), ("yt_transcript_publish","script",False)]` — paragraphs: split words at sentence ends into ~20–40 s paragraphs `[{n, start, end, text}]` saved in edit.json `paragraphs`.
- `transcript_page.build(paragraphs) -> str` — `#tt` "TRANSCRIPT", `#hl` "Under each part, say what happens there (pictures, text, B-roll, music…). Leave it empty when nothing changes."; one note box per paragraph; Send posts `{"notes":[{"n","note"}]}`; job.gallery kind `"yt_notes"`.
- `check_review` kind `"yt_notes"` answered → `queue_request("yt_notes")`; `YT_NOTES_STEPS = [("yt_note_items","batch",False)] + YT_BUILD_STEPS[1:]` — a Claude batch (claude_step.run_batched, prompt notes_to_items.md) turns each non-empty note into items `{kind, phrase (exact words from that paragraph), until, params, choices}`; files must exist in videos/library (validator rejects others); unclear notes → an item with status "where" and the note as its question.
- Chat path stays: ytcli `add` for anything Ed says in chat.

- [ ] Step 1: failing tests — `test_new_stable_file_starts_job_once`, `test_unstable_or_zz_file_skipped`, `test_paragraphs_split_at_sentences_20_40s`, `test_transcript_page_one_box_per_paragraph`, `test_note_items_validator_rejects_missing_file`, `test_note_items_phrase_must_be_in_paragraph`.
- [ ] Step 2: run — FAIL. Step 3: implement. Step 4: run all suites — OK. Step 5: commit `youtube: headless start and transcript page`.

### Task 4: Runner job kinds and the watch hook

**Files:**
- Create: `tools/youtube/steps.py` (step impls; registered like other step modules)
- Modify: `tools/jobrun/checklist.py` (YT_BUILD_STEPS, YT_APPLY_STEPS, YT_RENDER_STEPS), `tools/jobrun/runner.py` (STEPS, `_load_impls`, `check_review` for kind `"yt"`, post-apply render hook)
- Test: `tools/jobrun/tests/test_runner.py` (new class `YouTubeJobsTest`), `tools/youtube/tests/test_steps.py`

**Interfaces:**
- Produces:
  - `YT_BUILD_STEPS = [("yt_words","script",True), ("yt_pin","script",False), ("yt_assets","script",True), ("yt_preview","script",True), ("yt_publish","script",False)]`
  - `YT_APPLY_STEPS = [("yt_apply","script",False)]`, `YT_RENDER_STEPS = [("yt_render","script",True), ("yt_check","script",True)]`.
  - `yt_words`: runs `docker exec video-editor nice -n 19 python3 /work/tools/word_times.py <src> [[0,null]] <projdir>/words.json`, cached in `<root>/<slug>/words.json` (reused when the source is unchanged: same size + mtime).
  - `yt_pin`: `pin.resolve` on edit.json (saved), lines into the job log, `"where"` items into Needs.
  - `yt_assets`: one 320-wide JPEG thumbnail per choice/file and one still of the frame at each `"where"` match and at each image/text item start into `<root>/<slug>/thumbs/`.
  - `yt_preview` (Task 5), `yt_publish` (Task 6), `yt_apply` (Task 7), `yt_render`/`yt_check` (Task 8).
  - `check_review`: a job.gallery with `kind == "yt"`, not applied, with answer.json → `queue_request(root, "yt_apply", slug, {"gallery": id})`.
  - After a done `yt_apply` whose output has `render: true` → `queue_request(root, "yt_render", slug, {})`.

- [ ] **Step 1: Write failing tests** — `test_yt_build_runs_its_steps_in_order` (ok impls), `test_yt_answer_queues_apply`, `test_yt_apply_with_render_queues_render`, `test_yt_apply_without_render_does_not`, `test_yt_words_reuses_cached_words` (container call mocked, called once for two builds).
- [ ] **Step 2: Run** jobrun + youtube suites — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** all three suites (jobrun, marker, youtube) — OK.
- [ ] **Step 5: Commit** `youtube: runner job kinds`.

### Task 5: Renderer (preview and full)

**Files:**
- Create: `tools/youtube/yt_render.py` (runs in the container: `python3 /work/tools/youtube/yt_render.py <plan.json> <out.mp4> [--preview]`), `tools/youtube/plan.py` (builds the plan on the host)
- Test: `tools/youtube/tests/test_plan.py`, `tools/youtube/tests/test_render_args.py`

**Interfaces:**
- Consumes: edit.json with resolved items (Task 2).
- Produces:
  - `plan.build(ed, length, preview: bool) -> dict` `{"src","length","keep":[[a,b]...] (complement of cuts), "layers":[{n, kind, start, end, ...params}] sorted by start, b-roll first then image/text/lowerthird, "intro","outro","music":{"file","dip_db":-14}|None, "size": [640,360] preview else source size}` — times are output times (after cuts).
  - `yt_render.ffmpeg_args(plan, out) -> list[str]` — pure function (tested without running ffmpeg): trim+concat kept spans; B-roll `overlay` full frame with `-stream_loop -1` and trimmed to its span, source audio kept; image on `side` at 40% width with caption `drawtext` under it; lower third box + text bottom-left for 4 s from start; `text` items as large text at `pos` (default centre) for their span; intro/outro concat (not captioned); music `amix` with `sidechaincompress` dip under speech; preview adds `drawtext` "#n" top-left while each item is on screen, `-crf 32 -preset veryfast`; full `-crf 20 -preset medium`, h264 + aac 48k.
  - Fonts: copy `find_font` and the drawtext escaping from `cockpit/fx.py` (`text_filters`) into yt_render.py.

- [ ] **Step 1: Write failing tests** — `test_plan_maps_times_through_cuts` (cut 10–20 s → item at 25 s plays at 15 s), `test_plan_orders_broll_under_text` (Review Focus 2), `test_args_loop_short_broll_and_trim` (Review Focus 3), `test_args_preview_numbers_and_small`, `test_args_music_dips_under_speech`, `test_args_text_escaped` (`show me the money: 100%` survives drawtext).
- [ ] **Step 2: Run** — FAIL. **Step 3: Implement.** **Step 4: Run** — OK.
- [ ] **Step 5: Container smoke** on a 30 s test clip made with ffmpeg `testsrc`+`sine` (in the container): preview and full render both exit 0, ffprobe shows h264/aac and expected length; delete the test files after.
- [ ] **Step 6: Commit** `youtube: renderer`.

### Task 6: Review page

**Files:**
- Create: `tools/youtube/page.py`, `tools/youtube/tests/page.test.mjs`
- Test: `tools/youtube/tests/test_page.py`

**Interfaces:**
- Produces: `page.build(ed: dict, video: str, thumbs: dict[str,str]) -> str` — one self-contained index.html shaped like the approved mockup (`hal9000-ops/tmp/show/yt-mockup-20261217/index.html`): `#tt` "PREVIEW CHECK", `#hl` line, `<video>` of the preview, numbered items (time ▶ seeks the video, pinned words in yellow, what it is), OK / Redo / Note, inline picks (thumbnails, one choosable), "where" items show the frame stills to tap which match, tap-on-frame items take one tap on the still → `pos`. Items Ed already marked OK show as OK with no buttons (final). Bottom: Send (left), gap, Render (right, disabled until every item is OK).
- Answer posted to `/<gid>/answer` (lanshow): `{"render": bool, "items": [{"id", "status": "ok"|"redo"|null, "note", "chosen", "pos", "occurrence"}]}`.

- [ ] **Step 1: Write failing tests** — python: `test_page_has_title_and_help`, `test_ok_items_have_no_buttons`, `test_text_escaped`; node: `render disabled until all ok` (Review Focus 5), `pick sets chosen`, `tap sets pos 0-1`, `send posts items`.
- [ ] **Step 2: Run** `python3 -m unittest discover -s tests && node --test tests/page.test.mjs` — FAIL.
- [ ] **Step 3: Implement**; `yt_publish` step writes `<show>/<slug>-yt-<stamp>/index.html`, preview mp4 copy, thumbs, `gallery.json {"id","kind":"yt","slug","rev"}`, sets `job.gallery {id,url,kind:"yt",applied:false}` and Needs `Gallery ready: <url>`.
- [ ] **Step 4: Run** — OK. **Step 5: Commit** `youtube: review page`.

### Task 7: Apply Ed's answers

**Files:**
- Modify: `tools/youtube/steps.py` (`yt_apply`)
- Test: `tools/youtube/tests/test_apply.py`

**Interfaces:**
- Produces: `steps.apply_answer(ed, answer) -> (ed, lines, render: bool)` — by item id: status ok/redo, note, chosen (must be one of choices), pos (clamped 0–1), occurrence (→ re-pin later); an OK item is never changed afterwards; unknown ids → line `"Answer for #x not applied: that item is gone"` (Review Focus 4); `render` is true only when the answer asks it AND every item is ok after applying (forged render ignored, Review Focus 5). Redo/Note items go to Needs as `"#n Redo: <note>"` for Claude.

- [ ] **Step 1: Write failing tests** — `test_ok_is_final`, `test_chosen_must_be_a_choice`, `test_gone_item_reported`, `test_render_only_when_all_ok`, `test_redo_note_to_needs`.
- [ ] **Step 2–4: Fail, implement, pass.** **Step 5: Commit** `youtube: apply answers`.

### Task 8: Full render and check

**Files:**
- Modify: `tools/youtube/steps.py` (`yt_render`, `yt_check`)
- Test: `tools/youtube/tests/test_steps.py`

**Interfaces:**
- Produces: `yt_render` → `plan.build(..., preview=False)` → container render to the next free name `<title> - YT.mp4`, `- YT 2.mp4`…; refuses (Stop) unless every item is ok. `yt_check` → ffprobe: h264+aac, length within 0.5 s of the plan, audio not silent; failed checks become Needs lines, never a re-render.

- [ ] **Step 1: Failing tests** — `test_never_overwrites_names`, `test_refuses_with_pending_items`, `test_check_length_mismatch_is_a_need`.
- [ ] **Step 2–4.** **Step 5: Commit** `youtube: full render`.

### Task 9: Deploy and live test

- [ ] **Step 1:** Backup the live `work/tools/{jobrun,marker}` files this plan changes into `hal9000-ops/backups/youtube-core-<date>/`; copy `tools/youtube` and the changed files to work/tools; restart `job-runner` and `marker-tool` when idle; check RAM.
- [ ] **Step 2:** Live test on a short talking clip Ed drops in `videos/in` (ask Ed for one): `ytcli new`, three dictated items (image+caption by phrase, lower third at start, B-roll pick of 3 from `library/broll`), `build`, page link to Ed. Expected: page shows 3 numbered items pinned to his words; his Send applies; Render after all OK makes `- YT.mp4`.
- [ ] **Step 3:** Update handoff.md (what is live, undo, next plan) and commit.
