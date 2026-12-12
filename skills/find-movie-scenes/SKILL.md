---
name: "find-movie-scenes"
description: "Use when Ed needs a movie's scenes found on hal9000: running scenefind.py, or getting and time-matching hearing-impaired subtitles for a sound scan."
---

# Find scenes in a movie (scenefind.py)

First read claude/project-rules.md. Full detail: claude/scene-finder.md. This finds CANDIDATES only; Claude must look at the frames and decide (see the clean-movie-edit skill). Ed does not want to see nudity: check frames yourself, report times only.

## Rules that always apply
- One heavy job at a time on hal9000 (the picture scan runs about an hour; do not start renders, Whisper, ffsubsync or sound separation alongside it).
- Confirm with Ed before deleting anything (including scratch sheets, test zips and finds folders): give file names and what they are, then wait for his yes.
- Never touch Jellyfin or the library. Keep Ed's originals.

## Run the finder
Script (root-owned, edit with sudo): /portainer/Files/AppData/Config/video-editor/work/scenefind.py (uses combo.py). Run on hal9000 through hal9000_ops as claude-ops (it calls `sudo docker exec` itself):
`cd /portainer/Files/AppData/Config/video-editor/work && python3 scenefind.py "<movie file name in /videos/in>" --bg`
Options: --step 2 (scan spacing s), --thr 0.4 (body score), --pad 10, --max 40 (sheets), --scan-json FILE (reuse an old scan, skips the hour-long scan), --imdb ttNNNNNNN (when the title lookup guesses wrong; phone-video names have no title), --shift S / --drift D (override the automatic subtitle time match).
What it does: (0) gets hearing-impaired subtitles if none with 5+ bracketed notes sit next to the movie; (1) picture scan; (2) time-matches the subtitles (Whisper listens to 3 samples; cached in finds/<slug>/align.json); (3) sound scan with shift/drift; (4) combines; (5) one contact-sheet JPG per candidate, ranked.
Output: work/finds/<slug>/ (report.md first, candidates.json, sheets/, scan.json, sound.json, align.json, subs_tried.txt, status.txt). Poll status.txt with short commands (connector limit about 230 s); set a send_later check-in instead of waiting for Ed to say continue.

## Subtitles: use the get-synced-subtitles skill
Finding hearing-impaired subtitles (source order, picking the best file by bracketed-note count, saving, time-match and checks) is in the get-synced-subtitles skill; follow it and do not repeat it here. In this job:
- If status says NEED SUBS, work get-synced-subtitles while the scan runs, but only its light steps (searching and downloading); start ffsubsync/alass or Whisper alignment only after the picture scan has finished (one heavy job at a time).
- If the report says ALIGN FAILED the subtitle is from another cut: try the next candidate and rerun.
- If the report ends with SUBTITLE SOURCES STILL TO TRY, do not accept picture-only until that list is empty; then rerun with --scan-json work/finds/<slug>/scan.json.
- Log each source tried in finds/<slug>/subs_tried.txt.

## After finding
Look at every sheet yourself, make finer sheets for exact cut edges, then follow the clean-movie-edit skill (cut list in plain words for Ed's approval, render to a new file name, join checks). Stop any http.server with `kill $(pgrep -f "[h]ttp.server 8799")` (not pkill -f). Update claude/handoff.md.