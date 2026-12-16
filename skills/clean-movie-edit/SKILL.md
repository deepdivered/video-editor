---
name: "clean-movie-edit"
description: "Use when Ed asks to remove nudity, sex scenes, sex sounds or hot-and-heavy scenes from a movie on hal9000 (the clean edit recipe)."
---

# Clean movie edit (Ed's recipe, worked out Dec 9, 2026 on Jerry Maguire)

Ed gives only the movie and what to remove. Claude finds the times, lists the cuts in plain words (time + what is in it + cut or mute) for Ed to approve, then renders. Ed never needs to know times.

First read the Project doc claude/project-rules.md (rules + file index). Full detail lives in claude/cockpit-notes.md, claude/scene-finder.md, claude/content-guide-sources.md and claude/tools-cheatsheet.md. Pending example fix: claude/jerry-maguire-fix.md.

## Rules that always apply
- Confirm with Ed before deleting anything, even if he says delete: give the exact file name and what it is, then wait for his yes.
- One heavy job at a time on hal9000 (renders, Whisper, scans, sound separation). Check what is running first.
- Never touch Jellyfin or the library. Work in scratch folders. Render to a NEW file name and keep the old one until Ed approves.
- Ed does not want to see nudity: check frames yourself; never show him nude frames. Reports may describe what is on screen (Ed, 2026-12-16).
- Concise, batch questions, no extra work. Links clickable, never in code blocks. No undo commands for the hal9000 connector.

## What counts (Ed's rules)
- REMOVE: real nudity, seen sex, sex sounds, and hot and heavy (grinding, heavy petting, lead-in to sex). Cut starts at the turn from kissing into grinding/petting.
- LEAVE IN: making out and ordinary or passionate kissing, shirtless men, men in towels, bare chests, bare shoulders, shirtless locker-room men. Never cut or extend a cut for these.

## Steps
1. Guides (text only, no screenshots): check claude/content-guide-sources.md sites in order (IMDb Parents Guide, Kids-In-Mind, Plugged In, Common Sense Media, Movieguide, Dove, Parent Previews, VidAngel guides) with WebSearch + WebFetch. One line per site. A checklist, not the answer.
2. Find candidates: `scenefind.py` does picture scan + sound scan + combine in one command (see claude/scene-finder.md). By hand: POST /api/scan (step 2, mode sensitive) on the editor API http://192.168.1.111:8766, body score >=0.4 candidate, >=0.7 strong; samples every 2 s so short shots can slip by.
3. Sound scan needs hearing-impaired subtitles with bracketed notes ([Moaning]). Get them: editor /api/sub_fetch, else opensubtitles/subdl through the hal browser. Pick by counting bracketed notes, not the HI label. Time-match them to the movie (they can be seconds off, e.g. 13 s) and check one hit on a frame. Moaning/panting/breathing/orgasm/bed notes are strong; gasps and groans give false alarms.
4. Combine (combo.py): STRONG (picture + sound), PICTURE ONLY, SOUND ONLY. A ranked list to check by eye.
5. LOOK at frames yourself (required): contact sheets in the container (ffmpeg tile), coarse 5-10 s then 0.25-0.5 s steps for exact edges. Add about 0.5 s margin. Judge with the rules above.
6. Sex sounds and story (Step 7 rules):
   - Take the whole span: earliest of first nude picture / first sex-sound note / start of grinding, to the latest of last nude picture / last sex-sound note. Include cutaway shots (dog, window, food, bare shoulder) playing over the sounds, or sounds leak.
   - Put cut edges on shot edges. End after the whole following shot if it belongs to the scene; end before the first clearly clean shot.
   - Check shots just after each cut for continuing nudity or sex.
   - Keep the story: cut only what is needed; if a plot line falls inside, trim around it or use a voice-only mute, and tell Ed what line is lost.
   - SOUND-ONLY scenes (sex heard, not seen): keep the scene if the story is better; mute only the sex sounds (editor fx voice mode / short volume-down on that range); keep music and effects. For each, tell Ed: time, what is heard, what is kept, mute only or cut.
   - A voice-only mute also removes spoken words in that range; say so.
7. Plain-words list to Ed for approval BEFORE rendering.
8. Render (inside container `video-editor`, sudo docker exec): keep-filter E="not(between(t,a1,b1)+between(t,a2,b2)+...)"; ffmpeg select/aselect, H.264 High 4.1 + AAC stereo MP4, crf 18, +faststart, output /videos/out/<Title> - Clean.mp4 (new name for any re-render). About 8x realtime; run in background and poll (connector limit about 230 s). Do not run frame checks during a render.
9. After the render: look at about 5 s of frames after every join in the NEW file and check sound around every join and mute for leftover moans/panting/bed noise. Fix and re-render to a new name if anything leaks.
10. Tell Ed the final list in plain words. Ask before deleting any scratch files (list them). Update claude/handoff.md.

## Gotchas
ffmpeg exists only inside the container; use `sudo docker`. `chmod 777` host work folders before the container writes. Subtitles are left out of the render (timing shifts after cuts) unless Ed wants them retimed. Do not run frame checks while a render is going.