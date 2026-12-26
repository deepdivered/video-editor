---
name: "no-same-sex-romance-edit"
description: "Use only when Ed asks for the \"no same sex romance\" edit of a movie, alone or together with the clean (nudity/sex) edit."
---

# Edit mode: no same-sex romance (Ed's request Dec 9, 2026)

A separate named edit. Use it only when Ed asks for it by name, or asks for it together with the nudity/sex edit (then run both and merge the cut lists into ONE render). It uses the same tools and steps as the clean-movie-edit skill (paths, contact sheets, render, join checks) and claude/scene-finder.md for subtitles. Only the "what to find" part is different. First read claude/project-rules.md.

## Rules that always apply
Confirm with Ed before deleting anything (give file name and what it is). One heavy job at a time on hal9000. Never touch Jellyfin or the library. Render to a new file name and keep the old one until Ed approves. Concise; batch questions. Links clickable.

## What to remove (Ed's rules)
- Kissing between a same-sex couple.
- Same-sex flirting.
- Conversations about same-sex romantic relationships (a character talking about their same-sex partner, relationship talk between a same-sex couple, coming out as a relationship).
- Same-sex dating (dates, asking someone out, couples shown together as a couple).
LEAVE IN: ordinary friendship, hugs, non-romantic scenes, and everything else. Cut only what is needed.

## How to find the scenes (no automatic detector: Claude must read and look)
1. Hints from the content guides in claude/content-guide-sources.md, text only, no screenshots (WebSearch + WebFetch). Plugged In and Kids-In-Mind are the most useful. A checklist, not the answer; they give almost no times and miss minor scenes. Also check the Common Sense LGBTQ+ movie list to see if the movie needs this check at all.
2. Read the dialogue: get a plain English .srt (the hearing-impaired one works), time-match it first, and search for relationship words (boyfriend, girlfriend, husband, wife, partner, date, dating, lover, kiss, gay, lesbian, coming out, my ex, we're together). Read the lines around each hit to see who speaks about whom. Check the character list so the couples are known.
3. Look: contact sheets (coarse 5-10 s, then 0.25-0.5 s for edges) around every hit and every scene a guide names. The picture scan flags skin, not kissing, so it will not find kisses. For a long movie also make a coarse sheet every about 30 s of the whole film and skim for couples. Ed does not want to see nudity: check frames yourself.
4. Give Ed the candidate list in plain words (time, who, what happens, cut or keep) for approval BEFORE rendering. Mark items you are unsure about "unsure" so Ed decides.

## Keep the story
- Cut at shot or sentence edges, not mid-line; keep about 0.5 s margin.
- If a cut leaves a story gap (a later scene refers to the relationship, someone mentions the partner), say so in the list so Ed decides; do not cut extra scenes on your own.
- A short sound-only trim (one line of dialogue about the relationship) is fine when the picture is otherwise a normal scene: trim by shot or a very short cut, and check the join sounds natural.

## After the render
Check every join with frames and sound. Name the output "<Title> - No Same Sex Romance.mp4" (or "<Title> - Clean.mp4" when only one edit was asked for, or both edits merged). Tell Ed the final list in plain words (time + what was in it). Update claude/handoff.md.