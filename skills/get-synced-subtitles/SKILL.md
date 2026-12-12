---
name: "get-synced-subtitles"
description: "Use when Ed needs hearing-impaired (SDH) subtitles found for a movie and time-synced to his video file, for sound scans, mutes or transcripts."
---

# Get hearing-impaired subtitles and sync them to the video

First read claude/project-rules.md. Details: claude/scene-finder.md and claude/tools-cheatsheet.md.

## Rules that always apply
- Confirm with Ed before deleting anything (leftover zips, test .srt files, synced copies): give file names and what each is, then wait for his yes.
- One heavy job at a time on hal9000 (ffsubsync and Whisper alignment are heavy; do not run them alongside renders, scans or sound separation).
- Never touch Jellyfin or the library. Never overwrite Ed's own subtitle file: save new ones under new names.

## 1. Find candidates (try ALL sources before accepting none)
Order: editor /api/sub_fetch (POST {file, query: title or IMDb tt number} on http://192.168.1.111:8766; looks the title up, downloads up to 12 English files from yts-subs.com, keeps the one with most bracketed notes) -> opensubtitles.org -> opensubtitles.com -> subdl.com -> podnapisi.net -> subf2m.co -> addic7ed.com (TV only).
- opensubtitles.org (hal browser works): https://www.opensubtitles.org/en/search/sublanguageid-eng/imdbid-<number without tt>/hearingimpaired-on ; read rows with tab_js; download https://www.opensubtitles.org/en/subtitleserve/sub/<subid> (about 8 s countdown, then a zip). A file listed for a different cut (theatrical vs unrated) is fine if its LENGTH matches Ed's file: check the last cue time against the movie runtime.
- opensubtitles.com (works): open https://www.opensubtitles.com/en, set form q with tab_js and submit; open a result; click the link whose href has direct_dl using tab_js (a.click()). Do NOT tab_goto that link.
- subdl.com (works, no HI filter): https://subdl.com/search/<title>; tab_js lists Quick Download links (dl.subdl.com zip); tab_goto them. Download about 10 and count notes.
- subf2m.co (empty), podnapisi.net (unreachable), addic7ed (TV only): skip.
- Downloads land in /srv/mergerfs/storage/storage/downloads (container /pool-downloads). Unzip with python3 zipfile.
- PICK by counting bracketed sound notes (regex [\[\(][^\]\)]{2,60}[\]\)]), not by the HI label. Real HI files for a feature film have 300+. Up to ~10 English candidates per site; log each site in finds/<slug>/subs_tried.txt.
- Check: last cue time close to the movie runtime (a file 87 min long for a 69 min video is another cut), plus a few lines you can recognise.
- Save the winner next to the movie as "<movie>.en.hi.srt" (or a clear new name such as ".en.theatrical.srt").

## 2. Sync (time-match)
- Built-in: POST /api/align_subs {file, kind: "sidecar", name}, poll /api/job/<id>. Whisper listens to three 150 s samples at 20/50/80% and returns shift (s) and drift (s per s). Corrected time = start*(1+drift)+shift. "could not match" = wrong movie or cut: try the next candidate.
- ffsubsync (editor tools): `/work/tools/venv/bin/ffs "<video>" -i <sub.srt> -o <out.srt> --no-fix-framerate --max-offset-seconds 60`. Good result = small offset (a few seconds), scale 1.000, high score. Example: Halloween theatrical sub offset -4.28 s. A weak score (about a third of a good one) or an offset like -40 s means the file does not fit: do not trust it past the start.
- alass (/work/tools/alass) is another aligner for a second opinion. Run only one of these at a time.
- ALWAYS check one or two sound hits or lines on a real frame or by listening before trusting the sync (Jerry Maguire's file was 13 s off).

## 3. When the subtitle is for a different cut
A subtitle for the theatrical cut can be mapped onto a fan edit or other cut: compare the edit's Whisper transcript (/api/transcribe, saved in /work/cockpit/<video>.json) with the subtitle lines, then shift each matching stretch to the edit's timing (Ed's idea; first version at /work/tools/fan_from_theatrical.srt, covers only about the first 45 of 69 min; looser matching or audio matching would extend it). Say plainly which stretches are covered.

## Report to Ed
One short list: which file was chosen, how many sound notes it has, the sync shift/drift and score, what you checked, and what is still uncertain. Update claude/handoff.md.