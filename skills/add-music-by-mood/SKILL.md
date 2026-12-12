---
name: "add-music-by-mood"
description: "Use when adding score or music cues under added or restored footage by mood, with ducking, fades and loudness matched to the main edit."
---

# Add music by mood

First read claude/project-rules.md. Use with hal9000-job-runner and render-and-check-joins. Music files live under /srv/mergerfs/storage/storage/videos/library/music/ (container /videos/library/music). Use only music Ed put there; do not download from unlicensed sites.

## Rules
- Music goes under ADDED footage only. The main edit's own score stays as it is, unless Ed says otherwise.
- Ed picks the music source; ask once if none is in the library. Confirm with Ed before deleting any files. Save the cue list in the project (redo recipe).

## Method
1. List the tracks and measure each: length (ffprobe) and loudness (ffmpeg ebur128: I in LUFS, LRA). Quieter and low LRA = steady bed under dialogue; loud with big LRA = hits or build-ups. Track titles often tell the mood, but check by measuring and, when possible, a short listen or a transcription of what plays. Do not claim you listened when you only measured.
2. Write a mood table: track, length, loudness, mood (tense/steady, lonely/gentle, stalking, harsh build, shock hit, near-silence).
3. Map moods to scenes in the cut list: steady quiet cues under dialogue scenes; gentle cues for lonely or quiet moments; rising stalking cues before violence; harsh building cues for the violent peak; short stingers only on shock shots; almost silence with one soft held note for aftermath. Use short cues for short scenes and a long cue only if the scene is long enough; never loop a short cue under a long scene without Ed knowing.
4. Mix: duck the cue under dialogue (sidechain or a fixed -12 to -18 dB bed under speech), fade in and out about 1 s so joins do not jump, keep stingers from being louder than screams or kill sounds, and set final levels by ear/measurement. Match the overall loudness to the main edit (measure the main edit's LUFS first).
5. Show Ed the table in the plan (scene -> track -> why) before rendering; he can overrule any cue. After rendering, listen to or measure around every cue start/end.
6. Update claude/handoff.md with the cue list and where the mix script lives.