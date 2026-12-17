# YouTube editor — Plan 1: headless pipeline

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ed drops a recording in `videos/in/youtube` (optionally with his teleprompter script and its bracket codes), starts it from the pre-run page or chat, and gets a hearing-impaired-style transcript, Claude's first pass (silence, um/uh, sniff mutes, picture look, his codes) as an `edit.json`, a low-res preview, and — on his say-so — the full render.

**Architecture:** New package `tools/youtube/`. A YouTube project is a folder in the projects root with `project.json` `"kind": "youtube"` (so the existing runner, queue and `projects.job_update/add_needs` work unchanged, and YouTube jobs share the one-heavy-job-at-a-time queue with movie jobs) plus `edit.json`. Job kinds `yt_start` and `yt_render` run in `tools/jobrun`. The pre-run page is served by the mark tool server (same Tailscale trust rules as Start job). Plan 2 adds the editor page on top of `edit.json`.

**Tech Stack:** Python 3.13 stdlib + unittest; FFmpeg 7.1, faster-whisper (`/work/tools/word_times.py`) in the `video-editor` container; plain HTML/JS.

**Spec:** docs/superpowers/specs/2026-12-17-youtube-editor-design.md

Plans after this: 2 editor page (transcript timeline, C/P/V/S/I/O lanes, boxes, dots with notes, picks, Send, Render); 3 order + joining clips and split layout; 4 Shorts.

## Global Constraints
- The transcript is the timeline: every item is pinned to words (`start_word`, `end_word` indexes into `words`); times derive from them.
- Drop folder `/srv/mergerfs/storage/storage/videos/in/youtube` (container `/videos/in/youtube`); assets only from `/videos/library/{broll,music,sounds,intro,outro,photos,stickers}`; outputs `/videos/out/<title> - YT.mp4`, then `- YT 2.mp4`…; preview `/videos/out/drafts/<title> - YT preview N (low-res).mp4`. Never overwrite, never touch originals.
- Nothing full-size renders unless Ed tapped Render (Plan 2) or said so in chat.
- Ed's changes are final: an item he deleted or changed is never re-added or overruled by a later pass (`by: "ed"` items and `deleted` spans are kept).
- Unclear or unplaceable script codes and unknown files → an item with `status: "ask"` and the question, never a guess.
- Starting work needs the Tailscale login header (mark tool `trusted()`); heavy steps run in the container with `nice -n 19`; deploy only when the runner is idle.
- Pre-run defaults (per preset): `trim_ends` off, `cut_silence` on, `cut_fillers` on, `mute_sniffs` on, `look` on, `captions` off, intro/outro none, `broll`/`sounds`/`music` each `"off"|"mine"|"free"|"both"` (default `"mine"` for music, `"off"` for the others), `green` `{on:false, background:null}` — remembered from Ed's last Go.
- Free media: only licences needing no credit (CC0, public domain, Pexels/Pixabay licence); source URL + licence saved in `<file>.license.json` beside each download in `videos/library/<broll|music|sounds>/free/`; anything else is never used.

## Review Focus
1. Script vs. what Ed actually said differs (ad-libs, skipped line, repeated take) — codes still land on the right words; a code whose words were skipped becomes an `ask` item — test in Task 3.
2. A filler or silence cut inside a span a code covers — the cut still happens and the code's span shrinks with it — test in Task 6.
3. A sniff right next to a word — muted only between words, never clipping a word — test in Task 4.
4. Recording still copying into the drop folder — not listed until its size is stable for 60 s — test in Task 7.
5. Very dark or already-good footage — look fix bounded (brightness ±0.15, saturation ≤ 1.15, contrast ≤ 1.1) — test in Task 5.

---

### Task 1: Edit model and YouTube project
**Files:** Create `tools/youtube/{__init__,edit}.py`, `tools/youtube/tests/{helpers,test_edit}.py`; modify `tools/marker/projects.py` (+ `tests/test_projects.py`).

**Interfaces (produces):**
- `edit.new_project(root, title, source, options) -> slug` — `project.json` `{"kind":"youtube","title","slug","rev":1,"marks":[],"source":{"file":"/videos/in/youtube/<source>"},"job":{"state":"new","step":"","log":[],"needs":[]}}`; `edit.json` `{"title","source","options","script":null,"rev":1,"words":[],"lines":[],"items":[],"deleted":[],"look":null}`.
- `edit.load(root, slug)`, `edit.save(root, slug, ed, rev) -> new rev` (atomic; raises `edit.StaleRev`).
- Item `{"id","kind","start_word","end_word","params","status":"ok"|"ask","question","by":"claude"|"ed"|"script","source":"silence"|"filler"|"sniff"|"code"|"claude"|"ed"}`; `edit.KINDS = ("cut","mute","picture","text","broll","sound","music","intro","outro")`.
- `edit.add_item(ed, kind, start_word, end_word, **fields) -> item|None` — returns None for a span listed in `ed["deleted"]` with the same kind.
- `projects.queue_request` accepts `yt_start`, `yt_render`; `projects.list_projects` skips `kind == "youtube"`.

- [ ] Step 1: failing tests — `test_new_project_files`, `test_slug_suffix`, `test_save_stale_rev`, `test_add_item_bad_kind`, `test_deleted_span_never_readded`; marker `test_queue_accepts_yt_kinds`, `test_list_skips_youtube`.
- [ ] Step 2: run `cd tools/youtube && python3 -m unittest discover -s tests` and the marker suite — FAIL.
- [ ] Step 3: implement. Step 4: both suites OK. Step 5: commit `youtube: edit model`.

### Task 2: Hearing-impaired transcript
**Files:** Create `tools/youtube/transcript.py`; test `test_transcript.py`.

**Interfaces:**
- Consumes word_times.py output `[{"w","t0","t1","p"}]` and speech-free spans `[[a,b]]` (container `ffmpeg silencedetect=n=-35dB:d=1.0`).
- `transcript.lines(words, gaps) -> [{"n","start","end","text","w0","w1"}]` — subtitle lines ≤ 42 chars × 2 rows, break at sentence ends and gaps > 0.7 s; `[no speech]` lines for speech-free spans ≥ 2 s; bracketed Whisper sound tags kept (`[laughs]`).
- `transcript.srt(lines) -> str`.

- [ ] Step 1: failing tests — `test_lines_break_at_sentence_and_length`, `test_no_speech_line_for_long_gap`, `test_sound_tag_kept`, `test_srt_format`.
- [ ] Steps 2–5; commit `youtube: HI transcript`.

### Task 3: Teleprompter script and its codes
**Files:** Create `tools/youtube/script.py`; test `test_script.py`.

**Interfaces:**
- `script.parse(text) -> (plain_words: list[str], codes: [{"code": str, "after": int}])` — `[...]` codes; `after` = index into plain_words; `[/]` closes the last open code (`"close": int`); `, 5s` kept in the code text.
- `script.norm(word) -> str` — lowercase, punctuation stripped, contractions expanded (`'m 're 's 've 'll 'd n't`).
- `script.align(plain_words, words) -> dict[int,int]` — script index → transcript index by longest-common-subsequence on normalized words.
- `script.place(codes, mapping, words) -> [{"code","start_word","end_word"} | {"code","ask": str}]` — start = first matched word after the code; end = `[/]`, given length, or the sentence end; no matched word within the next 8 script words → `ask` ("couldn't find where you said this").
- `script.spelling(plain_words, mapping, words) -> words` — matched transcript words take the script's spelling.

- [ ] Step 1: failing tests — `test_parse_codes_and_close`, `test_align_with_adlib_and_skipped_line` (Review Focus 1), `test_place_skipped_code_asks`, `test_place_length_5s`, `test_spelling_from_script`.
- [ ] Steps 2–5; commit `youtube: script codes`.

### Task 4: Clean-up finders
**Files:** Create `tools/youtube/cleanup.py`; test `test_cleanup.py`.

**Interfaces:**
- `cleanup.silences(words, min_gap=0.5, keep=0.15) -> [(t0, t1)]` — gaps between words over `min_gap`, leaving `keep` s each side.
- `cleanup.fillers(words) -> [int]` — indexes whose `script.norm` is in `FILLERS = {"um","uh","umm","uhh","er","erm","hmm"}`.
- `cleanup.sniffs(words, bursts) -> [(t0, t1)]` — `bursts` = short non-speech loud blobs 0.1–0.6 s from the container (`astats` RMS envelope); kept only when between two words with ≥ 0.05 s margin each side (Review Focus 3).

- [ ] Step 1: failing tests — `test_silence_keeps_padding`, `test_fillers_found`, `test_sniff_never_overlaps_a_word`.
- [ ] Steps 2–5; commit `youtube: clean-up finders`.

### Task 4b: Trim the ends and presets
**Files:** Create `tools/youtube/trim.py`, `tools/youtube/presets.py`, `tools/youtube/prompts/trim.md`; modify `tools/youtube/steps.py` (step `yt_trim`, batch, right after `yt_transcript`); tests `test_trim.py`, `test_presets.py`.

**Interfaces:**
- `presets.load(root) -> {name: {"options": {...}, "start_words": str|None, "end_words": str|None}}` from `<root>/yt_presets.json`; `presets.save(root, name, preset)` (new or update), `presets.delete(root, name)`. Pre-run page (Task 7): Preset select fills every field; per-video changes are not saved unless Ed taps "Update this preset" or "Save as new preset" (POST `/api/yt/preset`, trusted + same-site); the last used preset is preselected.
- `trim.candidates(lines, start_words, end_words, head=300, tail=300) -> {"start": [line n…], "end": [line n…]}` — lines in the first/last `head`/`tail` seconds containing the show's start words (normalized, all words in order) / a goodbye (`bye`, `goodbye`, `see you`, `thanks for coming|joining`, plus end_words).
- `yt_trim` (when `options.trim_ends`): exactly one start candidate and ≥ 1 end candidate → the Claude batch (prompt trim.md: the head/tail lines + candidates) confirms the start line and the last goodbye line; items `cut` from 0 to the start line's first word (−0.3 s) and from the goodbye line's last word (+1.0 s) to the end, `source:"trim"`; zero or 2+ start candidates the batch can't settle, or no goodbye → one `ask` item ("Where does the show start?" / "Where does it end?").
- [ ] Step 1: failing tests — `test_start_found_cuts_chat_and_ready` (lines: chit-chat…, "Ready?", "Welcome Sam to Unbroken" → cut ends just before "Welcome"), `test_end_cuts_after_last_goodbye_plus_1s`, `test_no_start_words_asks`, `test_two_welcomes_go_to_claude`, `test_preset_save_update_delete`, `test_video_changes_not_saved_to_preset`.
- [ ] Steps 2–5; commit `youtube: trim the ends and presets`.

### Task 5: Picture look
**Files:** Create `tools/youtube/look.py`; test `test_look.py`.

**Interfaces:**
- `look.measure(samples) -> dict` — from container `signalstats` (YAVG, YMIN, YMAX, UAVG, VAVG over ~20 frames).
- `look.filter(m) -> str` — `eq=brightness=..:contrast=..:saturation=..`, `colorbalance` toward neutral, `hqdn3d=1.5:1.5:6:6`, `unsharp=5:5:0.4`; clamps per Review Focus 5; `look.filter(None) == ""`.

- [ ] Step 1: failing tests — `test_dark_footage_brightened_within_clamp`, `test_good_footage_nearly_unchanged`, `test_blue_cast_balanced`.
- [ ] Steps 2–5; commit `youtube: picture look`.

### Task 6: Start job (first pass)
**Files:** Create `tools/youtube/steps.py`, `tools/youtube/prompts/codes.md`; modify `tools/jobrun/checklist.py`, `tools/jobrun/runner.py`; tests `tools/youtube/tests/test_steps.py`, `tools/jobrun/tests/test_runner.py` (`YouTubeJobsTest`).

**Interfaces:**
- `YT_START_STEPS = [("yt_words","script",True), ("yt_transcript","script",False), ("yt_trim","batch",False), ("yt_cleanup","script",True), ("yt_codes","batch",False), ("yt_media","batch",False), ("yt_first_pass","script",False), ("yt_preview","script",True)]` (yt_media impl is Task 8b; Task 6 registers a no-op until then)`; `YT_RENDER_STEPS = [("yt_render","script",True), ("yt_check","script",True)]`; both in `runner.STEPS`; `steps.register(register_impl)` in `_load_impls`.
- `yt_words`: word_times.py on the source, cached by size+mtime; script spelling applied when a script was given.
- `yt_transcript`: Task 2 lines saved in edit.json and as `<title>.en.hi.srt` in the project folder.
- `yt_cleanup`: per options — `cut` items (silence, fillers), `mute` items (sniffs), `look` (Task 5).
- `yt_codes`: Claude batch (`claude_step.run_batched`, prompt codes.md) turns each placed code into one item (kind + params); a file not found under videos/library → `ask`; Task 3 `ask` codes stay `ask`.
- `yt_first_pass`: intro at start / outro at end / music under all, from options.
- Overlap rule (Review Focus 2): cuts win; items over cut words keep only their kept words; none left → `ask`.
- `yt_preview`: Task 8 preview; Needs `"Preview ready: <file>"` plus one line per `ask` item.

- [ ] Step 1: failing tests — `test_start_steps_in_order`, `test_words_cached`, `test_cleanup_respects_options`, `test_codes_missing_file_asks`, `test_cut_shrinks_code_item`, `test_ed_deleted_cleanup_not_readded`.
- [ ] Steps 2–5; commit `youtube: start job`.

### Task 7: Drop folder, pre-run page, chat start
**Files:** Create `tools/youtube/watch_in.py`, `tools/youtube/prerun.py`, `tools/youtube/ytcli.py`; modify `tools/marker/server.py` (GET `/yt`, POST `/api/yt/start`), `tools/jobrun/runner.py` (`watch` calls `watch_in.scan`); tests `test_watch_in.py`, `test_prerun.py`, `test_ytcli.py`, marker server test.

**Interfaces:**
- `watch_in.scan(drop, root, state_path, now) -> list[str]` — a video stable for 60 s (Review Focus 4) gets a `"new"` project and shows on the pre-run page; no job starts by itself.
- Pre-run page `/yt`: title "START A YOUTUBE EDIT" + help line; a ❓ Help button (top right) opens a card "Where things go" listing every folder from the spec's Folder layout (recordings → `videos/in/youtube`, one folder per video for several clips; B-roll → `videos/library/broll` with subject subfolders; green-screen backgrounds → `videos/library/broll/backgrounds`; intro/outro → `videos/library/intro|outro`; music, sounds, photos, stickers → `videos/library/<name>`; free downloads land in `free/` inside each) plus one line per option on what it does; each media option also shows its folder in small text under it; folder list comes from one constant `prerun.FOLDERS` so page and help never disagree; per new recording: title, paste-script box, ticks (cut silence, cut um/uh, mute sniffs, picture magic, captions), intro/outro selects from the library folders (+ none), B-roll / sounds / music each off·mine·free·both, green screen off/on + background select; Go → POST `/api/yt/start {slug, title, script, options, preset}` (trusted + same-site) → `yt_start` queued (options stored in edit.json; presets change only via Task 4b's buttons).
- `ytcli.py start <file> [--preset P] [--title T] [--script-file F]` (chat start; last used preset when none given), `ytcli.py render <slug>` (only on Ed's say-so).

- [ ] Step 1: failing tests — `test_unstable_file_waits`, `test_stable_file_listed_once`, `test_start_queues_with_options`, `test_start_untrusted_refused`, `test_prerun_page_has_ticks_and_script_box`, `test_help_lists_every_folder` (every `prerun.FOLDERS` path appears in the help card and under its option), `test_cli_start_uses_preset`.
- [ ] Steps 2–5; commit `youtube: pre-run page and drop folder`.

### Task 8: Renderer (preview and full)
**Files:** Create `tools/youtube/plan.py`, `tools/youtube/yt_render.py` (container: `python3 /work/tools/youtube/yt_render.py <plan.json> <out.mp4> [--preview]`); tests `test_plan.py`, `test_render_args.py`.

**Interfaces:**
- `plan.build(ed, preview) -> dict` — kept spans (complement of cuts) in output time; mutes as volume=0 windows; look filter; intro/outro concat (not captioned); music with sidechain dip −14 dB under speech; captions from transcript lines when on.
- `yt_render.ffmpeg_args(plan, out) -> list[str]` (pure): B-roll full frame, looped/trimmed to its span, source audio kept; picture in its box (`pos` 0–1) or full screen; text `drawtext` in its box (font + escaping copied from `cockpit/fx.py` `find_font`/`text_filters`); preview 640 wide `-crf 32 -preset veryfast` with item numbers; full source size `-crf 20 -preset medium`, h264 + aac 48k.
- `yt_render` refuses while any item is `ask`; next free `- YT N.mp4`. `yt_check`: ffprobe codecs, length within 0.5 s of plan, audio not silent → Needs lines only.

- [ ] Step 1: failing tests — `test_cuts_map_times`, `test_mute_windows`, `test_broll_loops_and_trims`, `test_text_escaped`, `test_preview_small_with_numbers`, `test_render_refuses_ask_items`, `test_never_overwrites`.
- [ ] Steps 2–4; Step 5: container smoke on a 30 s `testsrc`+`sine` clip (preview + full exit 0, ffprobe OK; test files deleted); Step 6: commit `youtube: renderer`.

### Task 8b: Media picks (B-roll, sounds, music) from Ed's library and free use
**Files:** Create `tools/youtube/media.py`, `tools/youtube/free.py`, `tools/youtube/prompts/media.md`; modify `tools/youtube/steps.py` (step `yt_media` between `yt_codes` and `yt_first_pass`); tests `test_media.py`, `test_free.py`.

**Interfaces:**
- `media.library(kind) -> [{"file","name","dur","tags"}]` — scan `videos/library/<broll|sounds|music>` (incl. `free/`), tags from file names and `.license.json`.
- `free.search(kind, query, n=6) -> [{"url","license","source","preview"}]` — reuse `cockpit/broll.py` sources and `work/tools/openverse.py`; keep only no-credit licences (`free.ALLOWED`); `free.fetch(hit, kind) -> path` downloads into `videos/library/<kind>/free/` with `.license.json`. API keys from `/portainer/Files/AppData/Config/video-editor/secrets/` only.
- `yt_media`: Claude batch (prompt media.md) reads the transcript lines and proposes, per option, B-roll spans (what to show, query), sound spots and one music track; resolves each to a library file (mine/both) or a free download (free/both, mine first); items `broll`/`sound`/`music` with `by:"claude"`, `source:"claude"`; nothing found → no item (no ask).
- [ ] Step 1: failing tests — `test_license_filter_drops_cc_by`, `test_both_prefers_mine`, `test_off_adds_nothing`, `test_download_writes_license_json`, `test_media_items_pinned_to_words`.
- [ ] Steps 2–5; commit `youtube: media picks`.

### Task 8c: Green screen
**Files:** Create `tools/youtube/green.py`; modify `tools/youtube/plan.py`, `tools/youtube/yt_render.py`; test `test_green.py`.

**Interfaces:**
- `green.key_filter(sample) -> str` — chromakey colour measured from the frame border of a sample frame (Cockpit `green_stage`/`green_preview` method copied), `chromakey=<hex>:0.12:0.08` + `despill`.
- Plan: when `options.green.on`, the background (library or free picture/video; looped) goes under the keyed Ed for the whole video; B-roll still covers it full frame.
- [ ] Step 1: failing tests — `test_key_colour_from_border`, `test_green_background_loops_under_ed`, `test_green_off_no_key`.
- [ ] Steps 2–4; Step 5: container smoke with a synthetic green clip; commit `youtube: green screen`.

### Task 9: Deploy and live test
- [ ] Step 1: back up changed live files to `hal9000-ops/backups/youtube-core-<date>/`; copy `tools/youtube` + changed files to work/tools; create `videos/in/youtube`, `videos/library/sounds`, `videos/library/broll/backgrounds`; restart `job-runner` and `marker-tool` when idle; check RAM.
- [ ] Step 2: live test on a short talking clip Ed drops, with a 3-line script holding two codes: pre-run Go → transcript + `.srt` → first pass → preview; Ed watches; render only on his say-so.
- [ ] Step 3: update handoff.md (live, undo, next = Plan 2 editor) and commit.
