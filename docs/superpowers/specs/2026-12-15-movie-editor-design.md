# Movie editor (mark tool upgrade) — design

Date: 2026-12-15. Owner: Ed. Status: approved by Ed 2026-12-15.

## Why
Ed's clean edits (Halloween 2007 fan edit v11, Jerry Maguire, future films) end in a chat full of timestamps, file names and "is this OK?" lists. Ed wants to:
1. pick a movie file on his phone and tap **Start job**;
2. have his Claude Code run every detection pass headless and turn the result into a marked-up project plus a rough draft preview;
3. watch the draft on his phone and react in place ("music too loud here", "change that track", "cut this"), either fixing small things himself or leaving notes;
4. have Claude act on the notes, make a new draft, and only render the real file after his OK.

This is the first of three tools (movie editor → YouTube editor → slideshow maker). The shared core built here (phone player, timeline strip, notes, sliders, project file, job runner) is reused by the other two; they get their own designs later.

## Goals
- One **project file** per job that fully describes the edit (source, pieces, cuts, pans, blurs, mutes, music cues and levels, notes). It is also the redo recipe Ed's rules require: a lost output must be remakeable from it.
- Mark tool upgraded in place (same address :8797, same phone icon), keeping every current feature unchanged.
- New: project picker, timeline strip, **S** sound notes, **N** general notes, optional **Music tools** for editing the music track (off by default: music/dialog/effects sliders, music cues, music matching), note status (open / done with Claude's reply / OK'd by Ed).
- **Start job** button: pick a file in `/videos/in`, starts Claude headless immediately (no phone tap — Ed's choice), progress shown in the tool.
- Every pass writes its findings into the project file with a reason and a confidence, not into chat.
- Automatic **draft** preview at the end of a job and after each round of notes.

## Non-goals
- YouTube editor and slideshow maker (later, separate designs).
- Final renders without Ed's OK. Drafts only are automatic.
- Replacing the Hal Video cockpit (:8766); it stays for short videos.
- Showing Ed any nudity: the tool never shows detector thumbnails or contact sheets; marks show times and reasons only.

## Anti-goals (failure even if it "works")
- Breaking or changing the current mark tool workflow while Halloween marking is ongoing.
- A job silently filling the server: more than one heavy job at a time, no memory caps, swap pressure.
- Claude deciding final content without Ed seeing it: every proposed cut/blur/pan is visible and editable, "unsure" items are flagged first.
- Writing anywhere near Jellyfin or the library; overwriting originals or older renders.

## Constraints (Ed's rules, from project-rules / CLAUDE.md)
- One heavy job at a time (check `docker ps` for harvest-/grid-/bakeoff-/stems and running renders/scans first). Heavy `docker run` gets `--memory` ≤12g, matching `--memory-swap`, `--cpus`; `nice -n 19`.
- New outputs always get new file names; v10 and other originals untouched. Confirm before deleting anything; never delete backups.
- Back up every edited tool file to `/portainer/Files/AppData/Config/hal9000-ops/backups/` first; keep an undo for each change.
- Ed's content rules (clean-movie-edit skill): remove real nudity, seen sex, sex sounds, hot-and-heavy; leave kissing, shirtless men, etc. Default is CUT; blur / small cuts / pan only when the scene matters to the story.
- Swap on hal9000 has been full: the job runner checks free RAM before heavy steps.

## Approaches considered
1. **Upgrade the mark tool in place — chosen by Ed.** Same address and icon, one code base for blur/pan, new version tested at a side address before swap. Risk: touches a tool in active use; mitigated by side-by-side testing and backups.
2. Separate new tool reusing the mark tool's code: zero risk to the current tool, but two apps and blur fixes made twice.
3. Build into the Hal Video cockpit (:8766): runs in the container (restart per change), made for short videos, no blur shape tools. Rejected.

Start-job trigger: Ed chose **starts immediately** over a phone-approval tap. Draft previews: Ed allowed **automatic low-res drafts**, saved in `out/drafts/`.

## The design

### Project file
`work/projects/<slug>/project.json` (slug from the movie title), plus the folder holds that job's scratch (finds, sheets, stems, logs). Shape:
```
{ "title", "kind": "movie",
  "source": {"file": "/videos/in/<movie>", "dur", "fps"},
  "pieces": [ {"id","file","in","out"} ],      // optional; for multi-source fan edits like Halloween
  "audio":  {"music": "<wav>", "dialog": "<wav>", "effects": "<wav>", "levels": {"music":0,"dialog":0,"effects":0}},
  "marks":  [ {id, mode: C|P|B|D|S|N|M, start, end, shape?, pts?, note?, reason?, conf?, unsure?, by: "claude"|"ed",
               status: "open"|"done"|"ok", reply?, gain_db?} ],
  "music_cues": [ {id, start, end, track, gain_db, fade_in, fade_out} ],
  "guide_items": [ {text, sources, found_mark_id | null} ],   // what the guides list; null = not found yet
  "drafts": [ {n, file, made_at, from_rev} ], "rev": n,
  "job": {"state","step","log"} }
```
- Times are **source** seconds (for pieces: edit-timeline seconds, with a clock offset shown like today's K4/K3 clocks).
- B/P/D/C keep the current marks format exactly (pts keyframes, shape, rotation), so `auto_blur.py` and existing marks files keep working. `M` = mute (sound-only removal, e.g. a swear or moan).
- Existing per-clip marks files in `work/marks/` stay readable; opening a plain clip (no project) works exactly like today.

### Filter picker: words and scene types (Ed, 2026-12-15)
Modeled on VidAngel-style filter categories. Step 2 of Start job (decided before the job runs); can still be changed on a project afterwards; Ed's choices are saved as his default profile and can be changed per project.
- **Words.** Categories with a checkbox each, and each opens to a list of single words (all forms of a word count, e.g. fuck/fucking/motherfucker): Profanity, Blasphemy (God's name in vain, Jesus Christ, goddamn), Crude (ass, bitch, piss, crap…), Sexual words, Slurs, Mild (hell, damn). Ticked = muted. Default profile = Ed's current rule: mute fuck, shit, bitch, ass (all forms); leave dick, pussy, hell, damn, goddamn, slut, queer, balls.
- Words are found from Whisper word times plus the subtitles (mute-swearing rules); muted words become M marks. A **Words found** list shows each word with its count and times; tapping a time plays it, and any single one can be un-muted or a missed one added.
- **Scene types**, each with an action chosen from Cut / Mute / Blur / Leave: Nudity (default Cut; Blur/pan when the scene matters to the story), Sex seen (Cut), Hot and heavy (Cut), **Sex heard but not seen** (default Mute: keep the scene, mute only the sex sounds; Cut is the alternative). The job follows these choices when it proposes marks.
- Changing a choice on an existing project re-applies it to that project's marks (e.g. switching heard-not-seen from Mute to Cut turns those M marks into C marks) and makes a new draft.

### Draft preview (Ed, 2026-12-15)
- Folders (Ed, 2026-12-15): SMB share `storage/videos` = `/srv/mergerfs/storage/storage/videos` (container `/videos`). `in/` holds the movies to work on **and** any extra clips to add to an edit (e.g. fan footage pieces); `out/` holds finished videos and draft previews.
- Full length, in source time (so marks made on the draft need no time conversion). Blurs and pans are baked in.
- Proposed CUT stretches: covered by a dark, slightly see-through layer (default about 85% black, adjustable in Settings) with a red "CUT m:ss" label and no sound, so Ed can tell which shot is being cut without seeing it clearly. Playback can skip cuts (toggle). Ed moves a cut's edges with the frame buttons, watching the clean shots either side.
- Low-res (about 640 wide), fast encode. Saved in `/videos/out/drafts/` as `<Title> - draft N (low-res).mp4` (Ed, 2026-12-15: finished videos and previews both go in `out`; the `drafts/` subfolder and name keep them apart from finals). Old drafts stay until Ed approves deleting them.

### Mark tool upgrade (phone)
- Top: **Project** picker (new) next to the existing clip picker. Opening a project loads its latest draft preview and its marks.
- **Timeline strip** under the video: pieces as grey blocks, music cues green, cuts red, blurs orange, pans purple, S blue, N white; tap a block to jump there. Open items are bright, done items dim.
- Modes: C, P, B, D exactly as today, plus **S** (sound) and **N** (note). Start / End, then an optional note: quick chips for S (*music too loud*, *music too quiet*, *change track*, *mute this*, *dialog hard to hear*, *swear missed*), a text box (phone keyboard mic works for talking). Notes are optional on every mode.
- **Music tools (off by default, Ed 2026-12-15).** Most clean edits keep the film's own audio with only cuts and mutes, so a normal project has no stems, no sliders and no music cues, and the draft plays its ordinary soundtrack. S notes (e.g. *swear missed*, *mute this*) always work. Ed turns on Music tools per project only when he wants an audio change (Halloween is the main case); then Claude makes stems for the stretches involved and the sliders appear. With Music tools on, the page plays the draft's three stems in sync with the (silent) draft picture through Web Audio, so level changes are heard instantly. Moving a slider while an S mark is selected sets that stretch's gain (saved as `gain_db` on the mark); otherwise it sets the global level.
- Notes list: each row shows time (tap to jump), mode, note, status; Claude's reply shown under done items; **OK** and **Reopen** buttons.
- **Start job** is three steps (Ed, 2026-12-15): (1) pick the movie from `/videos/in`; (2) the Filter picker: tick words and pick an action per scene type (pre-filled from his default profile); (3) **Go**. No separate job types: the job runs only the passes the picks need (e.g. all scene types on Leave = words only, no guide lookup, picture or sound scan). The tool shows the job's current step and short log lines, and turns the project into a reviewable one when the draft is ready.
- Every existing feature (Blur lab, Load auto blurs, zoom, hold-to-repeat, landscape layout, resume) stays and works on project files as well as clips.

### Job runner
- A small queue service running as the `claude-code` user (where Claude Code is installed). The mark tool server (runs as claude-ops) writes a request file to `work/projects/queue/`; the runner picks it up and starts `claude -p` with a fixed prompt naming the project folder and the job type. No phone tap (Ed's choice).
- The headless Claude follows the existing skills in order and writes each result into project.json, logging one line per step:
  1. content guides (content-guide-lookup) → `guide_items`;
  2. hearing-impaired subtitles (get-synced-subtitles), sync to the file;
  3. sound scan of subtitle notes, picture (nudity) scan, combine (scenefind.py);
  4. check each guide item against the combined hits; unfound items stay in `guide_items` with `found_mark_id: null`;
  5. Claude looks at frames itself to set exact start/stop (on shot edges, ~0.5 s margin);
  6. per scene: CUT by default; blur / small cuts / pan when it is important to the story, flagged `unsure`;
  7. tracked blur (auto_blur.py) on detector hits inside blur scenes, added as B marks with `by: claude`;
  8. swear mutes (mute-swearing rules) as M marks — a standard step in every clean-edit job, Ed uses it often;
  9. low-res draft preview (e.g. 640 wide, fast preset; plus stems only if Music tools are on), saved in `/videos/out/drafts/` (see Draft preview).
- Safety: one job at a time; the runner refuses to start while another heavy job runs and waits instead; heavy container work gets memory/CPU caps and `nice -n 19`. The headless run gets an allow-list limited to `docker exec video-editor`, the work tools, web lookups and writing inside the project folder and `/videos/out/drafts/`; reading `/videos/in` and the editor library `/videos/library`; no deletes outside its own scratch, no edits to compose files, and never touching Jellyfin or its media library.
- **Check my notes**: Ed tells Claude (chat, or a "Send notes to Claude" button that queues a notes job the same way). Claude handles each open note, sets status done with a one-line reply, bumps `rev`, makes a new draft.
- **Final render**: only after Ed's OK on a plain-words plan (plan-for-approval). Renders to a new file name in `/videos/out`, then join checks (render-and-check-joins) and a nude_scan rescan.

### Music changer (Ed, 2026-12-15) — optional, a tick in the pre-job picker
Off unless Ed ticks **Change music** in step 2 of Start job (or turns it on later for a project). When on, the job adds these passes:
1. **Split the soundtrack** into dialog / music / effects stems (whole film; heavy, can take a few hours — OK by Ed 2026-12-15; runs as its own step under the one-heavy-job rule).
2. **Find the music.** Scan the music stem (speech band filtered out, see below) for where music is playing and where it is not → a list of music blocks with start/end, plus a **level curve** for each block (loudness every fraction of a second, so every rise, fall and fade is captured).
3. **Measure each block**: loudness, key, tempo, plus brightness/bass/energy (audio_measure.py).
4. **Measure the music library** the same way. Library = Ed's editor content folder `/srv/mergerfs/storage/storage/videos/library` (container `/videos/library`; SMB share `storage/videos/library`), music in its `music/` folder (38 Halloween 1978 tracks as of 2026-12-15); other folders there (subtitles, broll, intro, outro, photos, stickers, thumbnails) are inputs for this and the later tools. The pre-job picker lets Ed choose `music/` or one of its subfolders, so a movie only matches against the music meant for it. Results are cached, so each library track is listened to once; only new files get measured on later jobs.
5. **Match** a library track to each block (music_match.py: key, tempo, mood/energy, length). Repeats allowed by default (`--reuse`, like the original film); a **No repeats** tick under Change music in the pre-job picker switches to one track per block. Keep the next 2 best as alternates.
6. **Place** each chosen track only inside its original music block, trimmed to fit with short fades; no music where the film had none.
7. **Follow the original level**: the new track's volume is shaped to the block's level curve, so it rises and falls exactly where the original did.
8. **Mix**: dialog + effects + new music for those blocks; the rest of the film keeps its original audio.
9. **Review in the tool**: music blocks show green on the timeline with the chosen track's name; tap one to hear it, swap to an alternate or any library track, or move its level with the slider. S notes ("too loud", "change track") work as usual.
Existing tools cover steps 3–5 today (blocks were picked by hand); new work is automatic block finding (2), level-curve following (7), the library cache (4) and the review UI (9).

### Audio: matching the original music level (Ed, 2026-12-15) — only when Music tools are on
Mostly unique to the Halloween fan edit; off by default and not part of a normal clean-edit job.
Replacement music is leveled to follow the original film's music loudness (music_match / match-look-and-loudness). That works except during dialog, where replacement music comes out as loud as the words. Ed's diagnosis: the separated original *music* stem has dialog bleeding into it, so the level measurement sees speech peaks and thinks the music is loud there.
- **Speech-band filter for measuring only.** Before measuring the original music stem's loudness envelope, filter out the band where speech lives (about 300 Hz–4 kHz, main weight 1–4 kHz; builder tunes). The filter is used only to get the true music level; it is never applied to any audio that is heard or rendered.
- **Check after mixing.** Claude compares the replacement-music level against the filtered original-music level stretch by stretch, and during dialog lines; stretches that still look off get an S mark "music may be too loud" for Ed.
- **Levels carry into the final.** Where music is replaced or re-leveled, the final audio is rebuilt from stems (dialog + effects + processed music); elsewhere the original mix is kept and only gain/mutes are applied. Stems are made only for stretches that need them, not the whole film.
- Ed's sliders and S-mark gains apply on top of the matched level and are saved per stretch.

### Decisions made without Ed's answer (tell Ed, he can change them)
- Stuck steps (subtitles need clicks, no guide has the title): the job keeps going with what it has, flags the affected marks "unsure, needs subtitles", and shows a "needs you" item at the top of the tool.
- Final render approval: an **Approve & render** button in the tool shows the plain-words plan; open notes block it until done or OK'd. Saying "render it" in chat also works.
- Start job / notes / render buttons work only through the Tailscale https address (Tailscale login header checked); the plain LAN address can view and mark only.

### Halloween v11
Marks stay clip-relative per piece (today's K4/K3 offsets become per-piece clock offsets), so auto_blur.py and existing marks files keep working. Authoritative v10 order: work/en/v8/list10.txt and the start times in the handoff. Conversion happens only after the new tool passes Ed's testing; until then the current tool keeps working unchanged.

### Halloween v11 (project conversion)
Converted into the first project (pieces = v10 build order, K4/K3 no-box clips, Ed's existing marks and blur style imported) so the open v11 work continues in the new tool.

## Left to the builder
Exact page layout and colors, file/endpoint names, the draft encode settings, how stems are produced per job (reuse existing separation output when present), the runner's process supervision (systemd unit), and migration of existing marks files.
