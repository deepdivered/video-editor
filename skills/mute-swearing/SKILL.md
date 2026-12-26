---
name: "mute-swearing"
description: "Use when Ed wants swear words muted or cut from a movie or added footage, word by word, while keeping the rest of the sound."
---

# Mute swearing, word by word

First read claude/project-rules.md. Use with hal9000-job-runner (Whisper is a heavy job: one at a time) and render-and-check-joins.

## Ed's rules
- Mute only the swear word, so a line plays like "on your [mute] face". Keep the rest of the line and all music and effects.
- Avoid piles of tiny cuts ("a million audio cuts feels weird"): prefer picking stretches with 0-1 swear words when choosing what to include. Where a line is full of swearing, cut the line or skip the stretch (and say so) instead of ten mutes.
- Applies to everyone's lines, including characters Ed wants to keep talking. Do the mute list as part of the plan so Ed can overrule.
- Confirm with Ed before deleting any files.

## Method
1. Find the words: take the time-matched subtitle (see get-synced-subtitles) and list swear words with start/end (the profanity filter in the editor venv, better-profanity, finds them). Also list crude sex talk lines (those are cut or muted per Ed's clean rules).
2. Get exact word times: subtitle times are for whole lines, not words. Run Whisper (editor /api/transcribe, or word-level timestamps) on just the needed stretches and take the swear word's start/end. Whisper sometimes hears a line differently from the subtitle: trust what is actually spoken, and mark any mute estimated only from subtitle position as "unchecked".
3. Make the mute list: [start, end] per word with a small margin (about 0.05-0.1 s before, 0.1 s after), the word, and the line it is in. Save it in the project (redo recipe) and show Ed the list in plain words: time, line, which word is muted, plus any line cut instead.
4. Apply: a short volume-to-zero (or a 20-30 ms fade in and out to avoid clicks) on the dialogue track for exactly those ranges. If the dialogue is separated from music and effects (CDX23 dialog+effects), mute only the dialogue stem so music and effects stay. If it is one mixed track, a short volume dip is fine for single words; for longer stretches say that music dips too.
5. Check: listen around every mute in the NEW file (or transcribe the clip again and search for the swear words). Look for the word still audible at the edges, clipped neighbouring words, and clicks. Fix and re-render to a new file name.
6. Report: how many mutes, the list, what was cut instead, and what was not checked. Update claude/handoff.md.