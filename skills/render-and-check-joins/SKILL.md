---
name: "render-and-check-joins"
description: "Use when rendering any edit from a cut list on hal9000 and checking every join and mute in the new file before telling Ed it is done."
---

# Render an edit and check every join

First read claude/project-rules.md. Use with hal9000-job-runner for how to run the job safely. Ed does not want to see nudity: check frames yourself and report times only.

## Rules
- Render to a NEW file name (add NEW or v2, or "- Clean" / "- Extended"); never overwrite an earlier render or Ed's original. Keep the old one until Ed approves the new one.
- Ed approves the plan first (see plan-for-approval). One heavy job at a time. No frame checks while the render runs (they share the CPU).
- Confirm with Ed before deleting anything afterwards (give exact names and what they are).
- Save the redo recipe in the project (cut list with start/stop seconds, mutes, music choices, script names and folders) BEFORE rendering, so a lost render can be remade.

## Render
- Pure cuts from one file: keep-filter E="not(between(t,a1,b1)+between(t,a2,b2)+...)"; `ffmpeg -i in -filter_complex "[0:v:0]select='$E',setpts=N/FRAME_RATE/TB[v];[0:a:0]aselect='$E',asetpts=N/SR/TB[a]" -map "[v]" -map "[a]" -c:v libx264 -preset medium -crf 18 -profile:v high -level 4.1 -pix_fmt yuv420p -c:a aac -b:a 192k -ac 2 -ar 48000 -movflags +faststart "/videos/out/<name>.mp4"`. (Use -preset veryfast if speed matters.)
- Pieces from several files: cut each piece with exact start/stop, give all the same frame rate, size and audio format (see match-look-and-loudness), then join. Re-encode for frame-accurate cuts; a stream copy only cuts on keyframes.
- Target for Jellyfin on Fire TV Stick Max: H.264 High 4.1 + AAC stereo MP4 (direct play). Subtitles are left out unless Ed wants them retimed.
- Run inside the container: `sudo docker exec -d video-editor sh -c '<script> > <log> 2>&1'` with `-progress <file>`; poll with short commands. Speed was about 8x realtime when nothing else ran. Set a send_later check-in.

## Check (required)
1. Frames: look at about 5 s after every join and at the first frame of every added piece in the NEW file (contact sheets at 0.25-0.5 s steps). Look for leaked picture, a flash of a cut shot, a jump in look or size.
2. Sound: listen to, or transcribe, the sound around every join and every mute for leftover words, moans, music jumps, clicks, or a line cut mid-word. Check the total length against the cut list.
3. Check the file plays: ffprobe length, streams, and a couple of random spots.
4. If anything leaks or jumps, fix and re-render to another new name; do not patch silently.

## Report to Ed
One short message: output file name and where, length, what you checked, and an honest list of anything NOT checked (for example "only 8 frames looked at", "mutes estimated from subtitle positions"). Update claude/handoff.md.