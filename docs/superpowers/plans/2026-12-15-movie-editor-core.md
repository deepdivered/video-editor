# Movie Editor Core (Plan 1 of 5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upgrade the mark tool so it opens *projects* (one project.json per movie), adds S/N notes with status, a timeline strip, a see-through cut overlay, the pre-job picker (movie → filters → Go) and a Words found list, running side by side with the live tool until Ed approves the swap.

**Architecture:** `server.py` stays a stdlib HTTP server but becomes importable and configurable by env; a new `projects.py` owns project files, the filter profile and the job queue. Projects reuse the existing marks plumbing: a project shows up in the clip picker as id `proj/<slug>`, and `/api/marks?file=proj_<slug>` reads/writes the `marks` field of its project.json. New browser logic lives in `review.js` (pure, node-tested) and `review-ui.js` (DOM), loaded by `index.html` with small hooks; existing C/P/B/D/Blur lab code is not rewritten.

**Tech Stack:** Python 3.13 stdlib (http.server, unittest), vanilla JS (ES modules not required; plain script), Node 24 `node:test` for JS logic, systemd, Tailscale serve.

**Spec:** `docs/superpowers/specs/2026-12-15-movie-editor-design.md`

**The five plans** (each ships working software): 1 Core (this) → 2 Job runner + headless passes + drafts → 3 Approve & render → 4 Music changer → 5 Halloween migration. Plan 1's Start job only queues a request and shows "queued"; Plan 2 makes it run.

## Global Constraints

- Every existing mark tool feature keeps working unchanged: C/P/B/D modes, shapes and handles, Blur lab round trip (`mk_lab`, `mk_keep`, `mk_lab_out`), Load auto blurs, zoom, hold-to-repeat, landscape layout, resume (`mk_last`), existing `work/marks/*.json` files.
- Marks format unchanged: `{mode, start, end, shape?, auto?, pts:[...]}`; new optional fields only: `note`, `reason`, `conf`, `unsure`, `by` (`"claude"|"ed"`), `status` (`"open"|"done"|"ok"`), `reply`, `gain_db`. New modes: `S`, `N`, `M`.
- Project file: `work/projects/<slug>/project.json`; drafts later go to `/videos/out/drafts/`. Never write to `/videos/in`, Jellyfin, or anything outside `work/projects`, `work/marks`.
- Buttons that start work (Start job / Go, Send notes to Claude) only work through the Tailscale https address; the plain LAN address can view and mark only.
- Default filter profile = Ed's rule: mute fuck, shit, bitch, ass (all forms); leave dick, pussy, hell, damn, goddamn, slut, queer, balls. Scenes: Nudity Cut, Sex seen Cut, Hot and heavy Cut, Sex heard not seen Mute. Change music off; No repeats off; music folder `music`.
- Cut overlay default opacity 0.85 (black), adjustable 0–1 in Settings, saved in localStorage `mk_cutop`.
- Before editing any live server file: copy it to `/portainer/Files/AppData/Config/hal9000-ops/backups/` with a `-before-<date>` name. Never delete backups.
- Privileged steps (systemd units, `tailscale serve`) need Ed: run them with `! sudo …` in this session or through the hal9000 connector; never edit OMV-generated files.
- Run JS syntax check after every HTML/JS edit: extract inline scripts and `node --check`.

## Review Focus

1. **Phone and job write project.json at the same time** → the later save must not silently drop the other's changes: POST with a stale `rev` gets 409 and the page reloads marks and says so. (Task 3 test `test_marks_post_stale_rev_conflict`.)
2. **Opening a project with no draft yet** → plays the source movie from `/videos/in` (not a 404), and the cut overlay still darkens proposed cuts. (Task 3 `test_video_proj_falls_back_to_source`, Task 5 `cutOverlayAt` tests.)
3. **Request forged from the LAN with a fake Tailscale header** → refused; only connections arriving on 127.0.0.1 with `Tailscale-User-Login` are trusted. (Task 4 `test_job_refused_from_lan_even_with_header`.)
4. **Movie names with spaces, brackets, quotes or `../`** → job accepted only for an exact basename that exists in `/videos/in`; slug is safe; path traversal refused. (Task 4 `test_job_rejects_traversal`, Task 2 `test_slugify_brackets`.)
5. **Old per-clip marks files and Blur lab still work after the upgrade** (superseded 2026-12-15: Ed had the Blur lab removed; its Box from detector moved to Blur look. Old per-clip marks files still apply.) → regression tests on `/api/marks` for `prev_…` ids and `/api/style`. (Task 1 tests.)

---

### Task 1: Make server.py importable and configurable (no behaviour change)

**Files:**
- Modify: `tools/marker/server.py`
- Create: `tools/marker/tests/test_server_base.py`, `tools/marker/tests/helpers.py`

**Interfaces:**
- Produces: `server.make_server(host: str, port: int) -> ThreadingHTTPServer`; module globals read from env at import: `W = os.environ.get('MARK_WORK', '/srv/mergerfs/storage/storage/videos/library/editor/work')`, `VID = os.environ.get('MARK_VIDEOS', '/srv/mergerfs/storage/storage/videos')`, `ROOTS = {'out': VID+'/out', 'prev': W+'/zz_music/previews', 'in': VID+'/in'}`, `MARKS = W+'/marks'`. `__main__` binds `MARK_BIND` (default `192.168.1.111`) and also `127.0.0.1`, both on `MARK_PORT` (default `8797`), each in its own thread.
- Produces (tests): `helpers.start(tmp) -> (base_url, server)` — sets env to a temp tree (`work/marks`, `work/zz_music/previews`, `videos/in`, `videos/out`, `work/projects/queue`), imports a fresh `server` via `importlib.reload`, serves on `127.0.0.1:0` in a thread.

- [ ] **Step 1: Write failing tests** `test_list_includes_out_and_prev`, `test_marks_roundtrip_prev_id` (POST then GET `file=prev_K4 NO BOXES with v10 clock.mp4` returns same marks), `test_style_roundtrip`, `test_video_range_206` (Range `bytes=2-5` on a 10-byte file returns 206, body bytes 2..5, `Content-Range: bytes 2-5/10`), `test_api_list_skips_non_mp4`.
- [ ] **Step 2: Run** `cd tools/marker && python3 -m unittest discover -s tests -v` → FAIL (import starts serving / globals fixed).
- [ ] **Step 3: Implement**: env globals as above; `ROOTS` gains `'in'`; wrap startup in `if __name__ == '__main__':`; `make_server` returns the server without serving.
- [ ] **Step 4: Run tests** → PASS.
- [ ] **Step 5: Commit** `git commit -m "marker: make server importable and env-configurable, add regression tests"`

### Task 2: projects.py — project files

**Files:**
- Create: `tools/marker/projects.py`, `tools/marker/tests/test_projects.py`

**Interfaces:**
- Produces:
  - `slugify(title: str) -> str` — lowercase, runs of non `[a-z0-9]` → `-`, trimmed, max 60 chars; empty → `"project"`.
  - `title_from_file(name: str) -> str` — strip extension and bracketed/parenthesised tags like `[Bluray-1080p]`, keep `(2007)`-style years: `"Halloween (2007) [Bluray-1080p].mkv"` → `"Halloween (2007)"`.
  - `new_project(root: str, movie: str, filters: dict) -> dict` — creates `root/<slug>/project.json` (slug made unique with `-2`, `-3`…), fields: `title, kind:"movie", slug, source:{file:"/videos/in/"+movie}, filters, marks:[], words:[], guide_items:[], drafts:[], rev:0, job:{state:"queued", step:"", log:[]}, music_tools:false`. Returns the project.
  - `load(root, slug) -> dict`; `list_projects(root) -> list[dict]` (`{slug,title,state,rev}`, sorted by title).
  - `save_marks(root, slug, marks: list, rev: int|None) -> int` — if `rev` is not None and differs from stored `rev`, raise `StaleRev(stored_rev)`; else write marks, `rev += 1`, atomic write (temp file in same dir + `os.replace`), file mode 0664; returns new rev.
  - `update(root, slug, **fields) -> dict` — same atomic write, bumps rev (used by later plans).
  - `class StaleRev(Exception)` with attribute `rev`.

- [ ] **Step 1: Write failing tests**: `test_slugify_brackets` (`"Halloween (2007) [Bluray-1080p]"` → `"halloween-2007-bluray-1080p"`; `"../x"` → `"x"`), `test_title_from_file`, `test_new_project_unique_slug` (two calls → `halloween-2007`, `halloween-2007-2`), `test_save_marks_bumps_rev`, `test_save_marks_stale_rev_raises`, `test_save_is_atomic` (no `*.tmp` left; JSON parses), `test_list_projects`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the functions above.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"marker: add projects.py (project files, rev-checked atomic saves)"`

### Task 3: Server routes for projects

**Files:**
- Modify: `tools/marker/server.py`
- Create: `tools/marker/tests/test_server_projects.py`

**Interfaces:**
- Consumes: `projects.list_projects, load, save_marks, StaleRev`; `PROJ = W+'/projects'`.
- Produces:
  - `/api/list` appends `{id:"proj/<slug>", name:"★ <title>", root:"proj", mb:0, state}` for each project, before clip entries.
  - `GET /api/marks?file=proj_<slug>` → `{file:"proj/<slug>", marks, rev, words, guide_items, job, music_tools}`.
  - `POST /api/marks?file=proj_<slug>` body `{marks, rev}` → `{ok:true, rev:new}`; stale → HTTP 409 `{error:"stale", rev}`. Other ids keep old behaviour.
  - `GET /v/proj/<slug>` → newest `drafts[-1].file` if it exists, else `source.file` mapped from `/videos/…` to `VID`. Same Range handling (factor the Range code into `send_file(path)`).
  - `GET /api/project?slug=` → full project.json.

- [ ] **Step 1: Write failing tests**: `test_list_has_projects_first`, `test_marks_get_project`, `test_marks_post_project_bumps_rev`, `test_marks_post_stale_rev_conflict` (409), `test_video_proj_falls_back_to_source` (no drafts → source bytes), `test_video_proj_prefers_draft`, `test_unknown_slug_404`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** routes; slug validated with `^[a-z0-9-]{1,60}$` else 404.
- [ ] **Step 4: Run** all marker tests → PASS.
- [ ] **Step 5: Commit** `"marker: project routes (list, marks with rev, video, project)"`

### Task 4: Filters, trusted check, job and notes requests

**Files:**
- Create: `tools/marker/filters.json`, `tools/marker/tests/test_server_jobs.py`
- Modify: `tools/marker/server.py`, `tools/marker/projects.py`

**Interfaces:**
- `filters.json` (defaults, shipped in repo):
  ```json
  {"words": {
     "profanity":  {"label":"Profanity","words":{"fuck":true,"shit":true,"motherfucker":true}},
     "blasphemy":  {"label":"Blasphemy","words":{"goddamn":false,"jesus christ":false,"oh my god":false,"christ":false}},
     "crude":      {"label":"Crude","words":{"ass":true,"bitch":true,"bastard":false,"crap":false,"piss":false,"balls":false}},
     "sexual":     {"label":"Sexual words","words":{"dick":false,"pussy":false,"slut":false,"whore":false,"cock":false}},
     "slurs":      {"label":"Slurs","words":{"queer":false}},
     "mild":       {"label":"Mild","words":{"hell":false,"damn":false}}},
   "forms_note": "each word also matches its forms (fucking, shitty, asshole, bitches...)",
   "scenes": {"nudity":{"label":"Nudity","choices":["cut","blur","leave"],"value":"cut"},
              "sex_seen":{"label":"Sex seen","choices":["cut","leave"],"value":"cut"},
              "hot_heavy":{"label":"Hot and heavy","choices":["cut","leave"],"value":"cut"},
              "sex_heard":{"label":"Sex heard, not seen","choices":["cut","mute","leave"],"value":"mute"}},
   "music": {"change_music":false,"no_repeats":false,"folder":"music"}}
  ```
  The builder may add more common slurs to `slurs.words` (all `false`).
- Produces in `projects.py`:
  - `load_profile(root) -> dict` — `root/filter_profile.json` if present, else `filters.json` defaults.
  - `save_profile(root, prof: dict) -> None` — validates against defaults (same category/scene keys, scene value in its `choices`, words bool; new words allowed in a category), atomic write.
  - `music_folders(library: str) -> list[str]` — `"music"` plus each subfolder `"music/<name>"`.
  - `queue_request(root, kind: "clean"|"notes", slug: str, extra: dict) -> str` — writes `root/queue/<UTC yyyymmddTHHMMSS>-<slug>-<kind>.json` `{kind, slug, made_at, **extra}`, returns path.
- Produces in `server.py`:
  - `trusted(handler) -> bool` — `handler.connection.getsockname()[0] == '127.0.0.1'` and header `Tailscale-User-Login` non-empty.
  - `GET /api/filters` → `{profile, defaults, music_folders, movies:[basenames of .mp4/.mkv/.m4v in VID/in]}`; `POST /api/filters` (trusted) saves profile.
  - `POST /api/job` (trusted) body `{movie, filters}` → `movie` must be exactly one of the listed basenames (else 400); `save_profile`, `new_project`, `queue_request("clean", slug, {movie, filters})` → `{ok, slug}`.
  - `POST /api/notes-job?slug=` (trusted) → `queue_request("notes", slug, {})` and project `job.state = "notes queued"`.
  - Untrusted POST to these → 403 `{error:"Use the Tailscale address to start jobs"}`.

- [ ] **Step 1: Write failing tests**: `test_filters_defaults_match_ed_rule` (fuck/shit/bitch/ass true; dick/pussy/hell/damn/goddamn/slut/queer/balls false; sex_heard = mute), `test_profile_validation_rejects_bad_scene_value`, `test_job_creates_project_and_queue` (trusted), `test_job_refused_from_lan_even_with_header` (bind second server on a non-127 address is not possible in CI → instead call `trusted()` with a fake handler whose `getsockname` returns `('192.168.1.111', 8797)` and the header set → False), `test_job_refused_without_header` (403), `test_job_rejects_traversal` (`"../x.mkv"` → 400), `test_notes_job_queues`, `test_music_folders_lists_subfolders`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Queue dir and project files are created with mode 0664/2775 so the claude-code runner (Plan 2, group `users`) can write them.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"marker: filter profile, trusted check, job and notes queue requests"`

### Task 5: review.js — pure browser logic

**Files:**
- Create: `tools/marker/review.js`, `tools/marker/tests/review.test.mjs`

**Interfaces:**
- `review.js` is a plain script defining `window.RV` in the browser and `module.exports` under node (`if (typeof module!=='undefined') module.exports = RV`).
- Produces:
  - `RV.COL = {C:'#ff6b6b',P:'#6bb6ff',B:'#ffd23f',D:'#c58bff',S:'#4dd0e1',N:'#ffffff',M:'#ff9f43',music:'#3ecf6e',piece:'#666'}`
  - `RV.S_CHIPS = ['music too loud','music too quiet','change track','mute this','dialog hard to hear','swear missed']`
  - `RV.blocks(marks: object[], dur: number) -> {mode,start,end,left,width,color,dim}[]` — `left/width` in percent of `dur`; zero-length marks get width 0.4; `dim` true when `status` is `"done"` or `"ok"`.
  - `RV.cutAt(marks, t) -> boolean` — true when any `C` mark has `start <= t <= end`.
  - `RV.wordsToggle(marks, word: {t,end,word,muted}) -> marks` — muted→unmuted removes the `M` mark with matching start/end (±0.05 s); unmuted→muted adds `{mode:'M',start:t,end,note:word,by:'ed',status:'open'}`; returns a new array.
  - `RV.statusLabel(m) -> string` — `"open"` | `"done ✓ <reply>"` | `"OK"`; marks without `status` → `""`.
  - `RV.openCount(marks) -> number` — marks with `status === "open"`.

- [ ] **Step 1: Write failing tests** with `node:test` + `assert`: blocks percent math (`{start:10,end:20}`, dur 100 → left 10, width 10), zero-length width 0.4, dim on done/ok, `cutAt` edges inclusive, `wordsToggle` add then remove round trip, `statusLabel` three cases, `openCount`.
- [ ] **Step 2: Run** `node --test tools/marker/tests/` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `"marker: review.js pure logic with node tests"`

### Task 6: S and N modes, note panel, note status in the marks list

**Files:**
- Modify: `tools/marker/index.html` (small hooks only)
- Create: `tools/marker/review-ui.js`, `tools/marker/review.css`
- Modify: `tools/marker/server.py` (serve `/review.js`, `/review-ui.js`, `/review.css` like the icons)

**Interfaces:**
- Consumes: `RV.*` (Task 5); existing globals in index.html: `marks, cur, mode, file, setMode, save, render, say, v, fmtc`.
- Hooks in index.html: add buttons `<button id="mS">S sound</button><button id="mN">N note</button><button id="nhere">Note here</button>`; `COL` gets `S,N,M` from `RV.COL`; `setMode` loops over `'CPBDSN'`; keys `s`/`n` are taken (`s` = start today) → use `o` for S, `n` for N; tag names in `render()` add `S:'SOUND', N:'NOTE', M:'MUTE'`; `end()` calls `RVUI.afterEnd(m)` after pushing the mark; `save()` for `proj/` ids sends `{marks, rev}` and on 409 calls `load()` and `say('Changed elsewhere, reloaded')`; `load()` stores `rev`, `words`, `job`, `music_tools` from the response into `window.PROJ`.
- `review-ui.js` produces `RVUI.afterEnd(m)` — opens the note panel: S mode shows `RV.S_CHIPS` as buttons; all modes show a text box (phone mic works through the keyboard) and **Save note** / **Skip**. Saving sets `m.note`, `m.by='ed'`, `m.status='open'` for S and N (C/P/B/D get `status` only when a note is written), then `save()`. `Note here` = N mark with `start=end=currentTime`, then the panel.
- Marks list rows: show `m.note` (and `m.reason` if `by==='claude'`), `RV.statusLabel(m)`, and for `status==='done'` buttons **OK** (→ `'ok'`) and **Reopen** (→ `'open'`), each saving.

- [ ] **Step 1: Write failing node test** `review-ui.test.mjs` only for the pure part: `RVUI.applyNote(m, text, chip, mode)` returns the mark with `note` = chip and text joined by `" — "`, `status='open'` for S/N; C mark with empty note gets no `status`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** `applyNote` and the DOM panel. **Step 4: Run** → PASS; extract `index.html` script → `node --check` passes.
- [ ] **Step 5: Manual check** on a local test instance (`MARK_WORK=/tmp/... MARK_PORT=8796 python3 server.py`, then a desktop browser): C/P/B/D unchanged, Blur lab round trip still returns shape keyframes, S note saved with chip text and shows "open".
- [ ] **Step 6: Commit** `"marker: S and N modes, note panel, note status"`

### Task 7: Timeline strip and see-through cut overlay

**Files:**
- Modify: `tools/marker/review-ui.js`, `tools/marker/review.css`, `tools/marker/index.html` (one `<div id="strip"></div>` under `#seek`; `draw()` calls `RVUI.drawOverlay(ctx, cv, t)` first)

**Interfaces:**
- Consumes: `RV.blocks`, `RV.cutAt`, `RV.COL`.
- Produces: `RVUI.drawStrip()` (re-run from `render()`; each block is a positioned div, tap → pause + seek to `start`, and for B marks select like the list does); `RVUI.drawOverlay(ctx, cv, t)` — when `RV.cutAt(marks,t)`: fill canvas with `rgba(0,0,0,op)` (`op` from localStorage `mk_cutop`, default 0.85) and draw red text `CUT m:ss` (cut length) top-left; also mutes the video element while inside a cut (`v.muted=true`, restored after). **Skip cuts** toggle button (`id="skipc"`, saved `mk_skipc`): while playing, entering a cut jumps to its `end`. Settings (a ⚙ button) holds the opacity slider.
- The overlay must be drawn before shapes and dots so marking handles stay visible.

- [ ] **Step 1: Write failing node test** for `RVUI.cutLabel(marks,t) -> "CUT 2:14"|null` (length of the containing cut, `m:ss`).
- [ ] **Step 2–4:** fail → implement → pass; `node --check` passes.
- [ ] **Step 5: Manual check**: inside a C mark the picture is ~85% dark with the label, sound off; slider 1.0 → fully black; Skip cuts jumps over; strip blocks jump on tap.
- [ ] **Step 6: Commit** `"marker: timeline strip, cut overlay, skip cuts, settings"`

### Task 8: Start job screen, Send notes, job status, Words found

**Files:**
- Modify: `tools/marker/review-ui.js`, `tools/marker/review.css`, `tools/marker/index.html` (buttons `Start job`, `Send notes to Claude`; status line `<span id="jobst">`; `<div id="words"></div>` under the marks list)

**Interfaces:**
- Consumes: `GET/POST /api/filters`, `POST /api/job`, `POST /api/notes-job`, `window.PROJ`, `RV.wordsToggle`, `RV.openCount`.
- Start job opens a full-screen panel in three steps:
  1. **Movie** — list of `movies`; tap one.
  2. **What to do** — word categories: a checkbox per category (checked = all on, partly = indeterminate) that opens to its words; scene rows with one button per choice; **Change music** tick with **No repeats** tick and a folder select (`music_folders`) shown only when Change music is on.
  3. **Go** — POST `/api/job`; on 403 show the server's message; on success switch the picker to `proj/<slug>`.
- `#jobst` shows `job.state` + `job.step` and the last log line for project ids, refreshed every 10 s while `state` is not `"ready"`/`"done"`.
- **Needs you** box at the top of the marks list for project ids: shows each `PROJ.job.needs` string (filled by Plan 2, e.g. "subtitles need clicks: sound scan skipped") and each `guide_items` entry with `found_mark_id === null` as "Guide mentions, not found: <text> (<sources>)". Hidden when both are empty.
- **Send notes to Claude**: enabled when `RV.openCount(marks) > 0`; POST `/api/notes-job`.
- **Words found**: from `PROJ.words` (`[{word, cat, t, end, muted}]`, filled by Plan 2): rows `word (count)` expanding to times; tap time → seek and play 3 s from `t-1`; toggle mute → `RV.wordsToggle` then `save()`.

- [ ] **Step 1: Write failing node test** for `RVUI.catState(words: {[w]:bool}) -> "on"|"off"|"some"` and `RVUI.groupWords(words) -> [{word,count,items}]` sorted by count desc.
- [ ] **Step 2–4:** fail → implement → pass; `node --check` passes.
- [ ] **Step 5: Manual check** (local test instance, curl with header from 127.0.0.1 to simulate trusted): profile defaults show Ed's rule; Go on a fake movie creates `projects/<slug>/project.json` and a queue file; LAN request → message shown; a fixture `words` list toggles M marks.
- [ ] **Step 6: Commit** `"marker: start job picker, send notes, job status, words found"`

### Task 9: Side-by-side test instance on hal9000

**Files:**
- Create: `tools/marker/marker-next.service` (copy of `marker-tool.service` with `WorkingDirectory`/`ExecStart` pointing at `work/tools/marker-next`, `Environment=MARK_PORT=8796`, `UMask=0002`, same `MemoryMax=256M`, `Nice=10`, `User=claude-ops`)
- Server: copy repo `tools/marker/*` (not tests) to `/srv/mergerfs/storage/storage/videos/library/editor/work/tools/marker-next/`; create `work/projects/queue` with mode 2775 group `users`.

- [ ] **Step 1:** Run all tests: `python3 -m unittest discover -s tools/marker/tests -v` and `node --test tools/marker/tests/` → all PASS.
- [ ] **Step 2:** Copy files to `marker-next/`; no live file is touched.
- [ ] **Step 3 (Ed runs, privileged):** install and start `marker-next.service`; `tailscale serve --bg --https=8796 http://127.0.0.1:8796`. Undo: `systemctl disable --now marker-next; tailscale serve --https=8796 off`.
- [ ] **Step 4: Smoke test:** `curl -s http://192.168.1.111:8796/api/list` lists clips and projects; `curl -s -X POST http://192.168.1.111:8796/api/job -d '{}'` → 403; `free -m` shows no swap jump.
- [ ] **Step 5:** Send Ed the test link https://hal9000-admin.tailf9328.ts.net:8796/ with a short list of what to try (old marking unchanged, S/N notes, strip, cut overlay, Start job picker; Start job only queues in this plan).
- [ ] **Step 6:** Update `handoff.md` (repo) with the test instance, undo, and what is waiting on Ed; commit `"marker-next test instance and handoff"`.

### Task 10: Swap in (only after Ed says the test instance works)

- [ ] **Step 1:** Back up live `tools/marker/*` to `hal9000-ops/backups/marker-before-core-<date>/` and `tailscale serve status --json` to the same folder.
- [ ] **Step 2 (Ed runs, privileged):** copy `marker-next/*` over `marker/`; repoint `tailscale serve --bg --https=8797 http://127.0.0.1:8797`; `systemctl restart marker-tool`; then `systemctl disable --now marker-next` and `tailscale serve --https=8796 off`. Undo: copy the backup folder back, restore the serve target to `http://192.168.1.111:8797`, restart marker-tool.
- [ ] **Step 3:** Smoke test on 8797 as in Task 9; confirm the Halloween marks file still opens with its marks.
- [ ] **Step 4:** Commit README/handoff updates `"marker: core review features live"`.
