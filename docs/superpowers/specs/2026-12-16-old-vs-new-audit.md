# Old build vs new job runner: what the new build does differently or not at all

Date: 2026-12-16. Read-only audit (nothing changed, nothing run).

## Sources read
- OLD skills (intent): `/srv/mergerfs/storage/storage/videos/library/editor/work/skills/*/SKILL.md` (11). Cited as `<skill>:<line>`. The repo copy `skills/` differs only in the "times only" lines (now "descriptions allowed").
- OLD job-runner skill: `~/.claude/plugins/synced/.../hal9000-job-runner~g2/skills/hal9000-job-runner/SKILL.md` (cited as `job-runner:<section>`).
- OLD code (work/): fx.py, cockpit.py, scenefind.py, combo.py, bodybox.py, facex.py, bench.py, broll.py, runner.py, title_blender.py, cockpit/ (state JSONs only), en/ (Halloween v6-v10 mix scripts).
- Notes: `hal9000-ops/keep/claude-code-handoff.md` (server setup only, nothing on the editor); `keep/handoff-claude-code.md` (SEO stack, nothing on the editor). **Not found on disk:** `claude/project-rules.md`, `tools-cheatsheet.md`, `scene-finder.md`, `cockpit-notes.md`, `content-guide-sources.md`, `claude/handoff.md`, and any Halloween/Jerry Maguire job doc (`jerry-maguire-fix.md`). The skills point to them, but they were Claude.ai Project files, not server files. Halloween intent was read from the en/ scripts instead.
- Memory: all files in `~/.claude/projects/-home-claude-code-video-editor/memory/`.
- NEW build: `tools/jobrun` (runner.py, checklist.py, steps_*.py, words.py, verify.py, lucky.py, gallery.py, guard.py, prompts/*.md), `tools/marker`, `tools/lanshow`, the container scripts in `tools/`.
- AGREED changes: `docs/superpowers/specs/*.md`, `docs/superpowers/plans/*.md`, `handoff.md`, plus the job-runner build rulings in `.superpowers/sdd/2026-12-15-job-runner/progress.md`. Rulings R1-R37 and P1-P31 are builder rulings, not Ed's decisions, unless they say "Ed".

## Already queued (one line each)
- Dialogue-only swear mutes using `stems:cpu` (CDX23). The old cockpit also had a no-stems fallback: "voice only" centre-cancel mute (fx.py:829). Decide whether it stays as the fallback when stems are not made.
- PySceneDetect scene detector (edges, snapping, gallery scenes).
- NudeNet 640m (being tested).

## Gaps, sorted: NOT AGREED + High first

| # | Old way (source) | New build | Agreed? | Impact |
|---|---|---|---|---|
| 1 | **Caption sources.** Try ALL sources before accepting none: editor fetch, then opensubtitles.org, opensubtitles.com, subdl.com, podnapisi (hal browser), pick by bracketed-note count, log each; on ALIGN FAILED try the next file; `--imdb tt…` when the title lookup is wrong (get-synced-subtitles:15-24, find-movie-scenes:18,25-26). "Do not accept picture-only until that list is empty." | Sidecar .srt, else ONE `/api/sub_fetch` (yts-subs + OpenSubtitles RSS) by title only, then a NOT DONE line (steps_scene.py:142-145, 524). No subdl, no opensubtitles.com, no IMDb id, no next-best file. | NOT AGREED. Ed agreed to "keep going with a NOT DONE line" but also asked to "try every caption source" (memory job-steps-get-skipped). | High: with no HI captions the sex-sound scan is skipped, so heard-only sex and sex-sound edges are missed (Crystal Lake). |
| 2 | **Sex heard, not seen: mute the sex sounds only**, keep music and effects ("editor fx voice mode / short volume-down"), and tell Ed which spoken words are lost (clean-movie-edit:34-35). | An M mark silences ALL audio over the span (steps_draft.py:263-278, 25 ms fades). Music, effects and dialogue go silent. | NOT AGREED. Mute as the default action is agreed (spec 2026-12-15 line 72); the method is not. It could ride on the queued stems plan. | High: it is the default for that scene type and leaves dead-silent stretches. |
| 3 | **Match look and loudness** when joining footage from different files: same fps (24000/1001), size/letterbox, 48 kHz stereo, a grade/LUT and grain toward the main edit, LUFS within 1 LU, checks at every join (match-look-and-loudness:10-29). Halloween used `lut3d=/work/tools/fan_look.cube`, `fps=24000/1001` and `loudnorm I=-26.7` (work/en/*.sh). | Missing. The design has `pieces` (multi-source) but no look, grain, fps or loudness matching (spec 2026-12-15 lines 55, 132-136). Several sources are deferred to Plan 5 / Plan B (gallery spec line 42). | NOT AGREED: no spec or plan mentions the look/grain/loudness matching. | High for Halloween (Plan 5, "mission critical"); none for single-file clean edits. |
| 4 | **Music under ADDED footage by mood**: measure tracks (LUFS, LRA), make a mood table, map moods to scenes (steady bed under dialogue, stalking cues, stingers only on shock shots), duck under dialogue -12 to -18 dB, about 1 s fades, stingers never louder than screams, never loop a short cue without telling Ed, show the cue table in the plan (add-music-by-mood:11-20). Halloween used `sidechaincompress` ducking and per-cue `afade` (work/en/kmix_en.py, v8 mix scripts). | Plan 4 music changer (not built) only replaces music INSIDE the film's own music blocks, follows the original level curve and puts "no music where the film had none" (spec 2026-12-15 lines 106-117). Nothing covers cues under added footage, mood mapping or ducking. | Partly. The block-replacement method is agreed (spec lines 106-117); music under added footage is NOT AGREED (not covered). | High for Halloween; none for clean edits. |
| 5 | **No same-sex romance edit**: remove same-sex kissing, flirting, relationship talk and dating; search the time-matched subtitles for relationship words; coarse sheets every ~30 s; Common Sense LGBTQ+ list; merge with the clean cut list into ONE render; name "<Title> - No Same Sex Romance.mp4" (no-same-sex-romance-edit:12-32). | Missing: no scene type in filters.json, no relationship-word search, no naming. The guides prompt only notes same-sex romance "for context" (prompts/guides.md:12). | NOT AGREED | Med (used only when Ed asks). |
| 6 | **Sound check at every join**: listen or transcribe around every join and mute for leftover words, moans, panting, bed noise, music jumps, clicks, or a line cut mid-word (clean-movie-edit:38, render-and-check-joins:24). | check_joins re-hears ±2 s with Whisper for ticked swears only, and only reports them (steps_render.py docstring, check_joins). Nothing checks moans, music jumps or clicks at joins. The joins are hard cuts with no audio fade. | NOT AGREED | Med: a sex sound or a click can leak at a join unseen. |
| 7 | **Skin-area signal with faces left out**: the scan keeps skin fractions with frontal/profile Haar + YuNet faces cut out (fx.py:1033-1097). combo.py counts a frame as a hit when the body detector fires OR the skin area is large, which "catches dark scenes" (combo.py:10). | Kept in the first scan (scenefind runs `mode: sensitive`, scenefind.py:91). The re-scans of the draft and the final file (verify_picture, check_picture) use NudeNet thr 0.25 + ViT ≥0.6 only, with no skin signal and no face exclusion (verify.py:41-68, 114-116). | NOT AGREED | Med: dark wide shots are where NudeNet misses (memory descriptions-allowed, Crystal Lake 7:38). |
| 8 | **Automatic blur/zoom setup**: `scene_box` samples a scene and returns the box holding skin and exposed parts outside faces, plus the face position, "so a blur box or zoom can be set up" (fx.py:1114-1187). Spot blur/cover/zoom followed the subject (fx.py:163-300). | A Claude pan becomes a P mark with no dots: "Ed places pans by hand" (ruling R22, progress.md:78). The draft dims it. Lucky and Quick check cannot finish a story-moment pan by themselves. | NOT AGREED (builder ruling) | Med: the Halloween 1978 shadow pan and similar story pans always need Ed. |
| 9 | **No piles of tiny mutes**: "a million audio cuts feels weird"; where a line is full of swearing, cut the line or skip the stretch and say so (mute-swearing:12). | Every ticked word gets its own M mark (words.py mutes()). There is no rule that groups them or cuts the line. | NOT AGREED | Med |
| 10 | **Crude sex talk lines** are listed with the swears and cut or muted per the clean rules (mute-swearing:17). | Only single words. "Sexual words" is a filter category, default off (marker/filters.json:5). Sexual lines are not found. | NOT AGREED | Med |
| 11 | **No guide has the title**: fall back to the subtitle search and a coarse contact sheet about every 30 s of the film; ask Ed once about other guide sites (content-guide-lookup:21). | NOT DONE line "scene list is from the detectors only" (steps_scene.py:140-141). There is no coarse whole-film look. | NOT AGREED | Med: obscure titles and TV episodes rely on the detectors alone. |
| 12 | **Tell Ed when a job finishes**: old runner.py `notify()` emailed/texted Ed (runner.py:50-59); the skills say to set a send_later check-in instead of waiting for "continue" (job-runner: How to run; find-movie-scenes:20). | The runner only sets job.state (ready / needs you / waiting for gallery). No message reaches Ed. | NOT AGREED | Med: a job paused for a gallery answer sits until Ed opens the tool. |
| 13 | **5.1 down-mix with dialogue kept clear** (match-look-and-loudness:16). | Plain `-ac 2` down-mix in the final and the draft (render_final.py:165, draft.py:303). | NOT AGREED | Med: dialogue can come out quieter on 5.1 sources. |
| 14 | **Fast detector mode**: NudeNet and ViT take turns frame by frame (fx.py:1079); "normal" runs ViT only when skin ≥0.03 or body ≥0.05 (fx.py:1093). | Only the precise path runs: scenefind sensitive every 2 s, plus scan2 ViT at 1 fps. No fast choice. | NOT AGREED | Low: speed only. |
| 15 | **Subtitles from another cut mapped onto a fan edit** (match theatrical lines to the edit's Whisper transcript, shift each stretch; get-synced-subtitles:33). | Missing. Whole-film Whisper still finds swears. | NOT AGREED | Low (Halloween sound scan only). |
| 16 | **Sync second opinion**: ffsubsync and alass, and always check one sound hit or line on a real frame or by ear (get-synced-subtitles:28-30). | Editor align plus Whisper self-align (rulings R34/R35, builder). No frame or ear check of a hit. | NOT AGREED (builder rulings) | Low: the self-align is strict. |
| 17 | **Blur box finder** `bodybox.py`: NudeNet 320n + 640m, people segmentation and skin colour, cleaned to the main blobs (bodybox.py:1-2). | The blur step uses nude_scan.py (NudeNet package default model, thr 0.25) + auto_blur CSRT. | NOT AGREED | Low (the 640m test is queued). |
| 18 | **Plan lines**: "Not included (on purpose)", one line each on music/look/loudness, and a risks line ("time match weak past 45 min") (plan-for-approval:15-17). | The Approve & render panel shows items, story notes, blockers, unchecked flags and the name hint (approval.py:265-296). No "not included", music/look or risks lines; some risks show only as Needs lines. | NOT AGREED | Low |
| 19 | **Mute check details**: listen for the word at the edges, clipped neighbouring words and clicks (mute-swearing:21). | RMS ≤ -50 dBFS + Whisper for the swear (verify.py verify_mutes). Clipped neighbours and clicks are not checked. | NOT AGREED | Low |
| 20 | **Words list**: show time, line, which word is muted, and any line cut instead (mute-swearing:19). | Words found shows ticked words, counts and times only (ruling R21, builder), not the line or near-misses. | NOT AGREED | Low |
| 21 | **Play check**: play a couple of random spots of the final (render-and-check-joins:25). | ffprobe length and streams only (check_file). | NOT AGREED | Low |
| 22 | **Heavy docker runs capped** `--memory 16g --memory-swap 16g --cpus` (job-runner: Core rules). | Steps use `docker exec` into the running container, so per-step caps can't be set. They rely on the container's 12 GB cap, nice 19 and the RAM guard (ruling R25). | NOT AGREED (builder ruling; spec 2026-12-15 line 35 asks for caps ≤12g) | Low |
| 23 | **Subtitles retimed into the render** when Ed wants them (clean-movie-edit:42, render-and-check-joins:19). | No option; renders have no subtitles. | NOT AGREED | Low |
| 24 | **Titles**: Blender animated titles and text overlays (title_blender.py, fx.py:59-111 text_filters); intro clips (work/en/intro.mp4, intro75.mp4). | Not in the movie editor; the spec keeps the cockpit for short videos (spec line 25). The library intro/outro folders are listed as inputs for later tools (spec line 111). | NOT AGREED | Low |
| 25 | **B-roll**: search and download from Wikimedia Commons, Pexels and Openverse, video and audio (broll.py). | Not in the movie editor; the library broll folder is listed for later tools (spec line 111). | NOT AGREED | Low |

## Differences Ed already agreed (not gaps)
- Guide items with no time and no detector hit stay unfound and show as Needs lines (spec 2026-12-15 line 96). The old rule was "one found by only one guide still gets a look" (content-guide-lookup:20).
- Ed's word filter profile replaces better-profanity (spec line 70). Whisper over the whole film adds swears the subtitles left out (ruling R20; serves Ed's #1 complaint).
- Sex heard defaults to Mute (spec line 72). See gap 2 for the method.
- A step that can't run gives a NOT DONE line and the job keeps going (memory job-steps-get-skipped, Ed 2026-12-16). The old rule was "do not accept picture-only".
- Replaced drafts and applied gallery folders are deleted automatically (handoff.md line 23; gallery spec line 27). The old rule was to confirm every delete.
- Descriptions are allowed in reports; Ed is still never shown nude frames (lucky spec line 92; memory).
- Lucky with Auto render renders without Ed's tap (lucky spec lines 63-64). One fix re-render normally, up to 3 in lucky (handoff line 24; lucky spec line 103).
- Whole-file scans; no scene-by-scene batches (gallery spec line 56).
- Music changer: replacement music matched to the film's own music blocks and their level curve (spec lines 106-125).
- Memory caps ≤12g instead of 16g (spec line 35).
- Several source videos (multi-source edits) are deferred to Plan 5 / Plan B (gallery spec line 42; quick-check plan "Not in this plan").

## Kept as the old way (checked, no gap)
- Nudity detectors: NudeNet 320n + ViT nsfwcls both on every sample, with skin + face exclusion, in the first scan (scenefind.py:91 → fx.skin_scan2 sensitive), plus scan2 ViT over the whole film at 1 fps.
- Combining with sound notes: STRONG / PICTURE / SOUND ranking and the HOT sound words (combo.py, scenefind WORDS), merged with ViT ranges and timed guide items (steps_scene candidates).
- Parents-guide lookups: the guides step follows the content-guide-lookup skill (text only, ≥4 sites).
- Frame review: coarse then 0.25-0.5 s sheets, shot edges, ~0.5 s margin, whole span with cutaways, story notes (prompts/review.md); lucky edge checks at 4 fps with captions.
- Swear method: Whisper word times, margins 0.08/0.12 s (old: 0.05-0.1/0.1), 25 ms fades (old: 20-30 ms), subtitle-estimate rows marked unchecked, verified in the draft and the final.
- Render settings: H.264 High 4.1, crf 18, preset medium, AAC 192k stereo 48 kHz, +faststart, new file name every time (render_final.py; render-and-check-joins:17-19).
- Join frames: just before and 0-5 s after every join, checked by Claude; length checked against the cut list.
- Job-runner rules: one heavy job (guard incl. harvest-/grid-/bakeoff-/stems), RAM guard, nice 19, resume after a crash, never Jellyfin or originals, render only after Ed's OK (except agreed lucky auto render).

## Side finding
- `work/notify.json` (old runner's mail settings) holds a plaintext mail app password in the editor work folder. CLAUDE.md says secrets belong under `.../<area>/secrets/`. Not changed.

## Ed's decisions (2026-12-16, one card per gap)

1. **Subtitles:** YES. Restore the old full search: every site, by IMDb number, trying files until the timing matches.
2. **Sex heard but not seen:** YES. Mute only the sex sounds, via stems (CDX23). Music and effects stay.
3. **Halloween look, grain and loudness match:** YES, but only for the Halloween edit. Claude should know how to do it, because Ed may ask for it in job notes.
4. **Halloween mood music under added scenes:** YES, a one-off for the Halloween edit. Claude should know how to do it for when job notes ask.
5. **Same-sex romance edit:** YES, as a pre-job filter option.
6. **Sound check at every cut** (leftover moans, music jumps, clicks): YES.
7. **Skin measure for dark scenes** (faces ignored): YES.
8. **Claude may place pans in lucky mode:** YES, with this rule:
   - non-sex nudity: pan, or cut if the scene is worthless;
   - sex scene: cut, unless something plot-important happens during it. Then pan, and mute only the sex sounds, keeping the other sounds.
9. **Swear-heavy lines** (3 or more swears, or swears are half the words or more): NEVER cut. Mute the voice for the whole sentence, keeping music and effects.
10. **Crude sex talk:** NO. Mute only the swears Ed selected.
11. **Story read** (changed the same day): runs on EVERY film, in this order:
    1. **Hearing-impaired subtitles exist:** Claude reads the whole file (the sound notes plus the story) and lists the likely nudity and sex spots. Only those spots get frame checks.
    2. **Only normal subtitles exist:** Claude reads them and works out, from the story, where a nude or sex scene is likely.
    3. **No subtitles at all** (common with TV episodes): Claude reads the Whisper transcript the swear step already makes, AND does the quick whole-film frame look (one frame every 10-15 s), because the transcript has no sound notes.

    The detectors still run in every case.
12. **Alerts:** YES. Email or text when a job is done or needs Ed, using the old mail settings with the password moved into the secrets folder.
13. **5.1 sound:** keep the original channel layout in final renders (5.1 stays 5.1). Drafts may stay stereo.
