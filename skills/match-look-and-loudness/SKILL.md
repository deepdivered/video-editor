---
name: "match-look-and-loudness"
description: "Use when joining footage from different files (added scenes into a fan edit or other cut) so picture size, frame rate, look, grain and loudness match."
---

# Match picture and sound when joining footage from different files

First read claude/project-rules.md. Use with hal9000-job-runner and render-and-check-joins. Never alter Ed's originals; work on copies and render to a new file name.

## 1. Compare the sources (ffprobe, in the container: `sudo docker exec video-editor ffprobe ...`)
For the main edit and every source: codec, width x height, frame rate, pixel aspect, audio channels/sample rate, length. Example differences seen: one file 1920x798 HEVC at 24 fps with 5.1 audio, another 1920x1080 H.264 at 23.976 fps with stereo.

## 2. Make the added footage fit
- Frame rate: convert all pieces to the main edit's rate (for 23.976 use 24000/1001); small rate differences should be re-timed, not left to drift.
- Size and shape: match the main edit's frame (scale and letterbox/pad or crop). Prefer the main edit's size and letterboxing so joins do not jump; keep the picture undistorted.
- Audio: same sample rate (48 kHz) and stereo. If the source is 5.1, down-mix with dialogue kept clear.

## 3. Match the look
- Compare frames side by side from both files (contact sheets of the same kind of scene). Note colour, contrast, grain, saturation, brightness.
- Make a grade that moves the added footage toward the main edit (a .cube LUT built or tuned for it, plus grain if the main edit is grainy). Test on 3-4 stills, then on a short clip. Do not change the main edit's own footage.
- If the main edit has a distinctive filmic look (for example a 1970s look), apply the same grade to ALL added footage and check the joins on frames.

## 4. Match the loudness
- Measure the main edit with ffmpeg ebur128 (integrated LUFS) over a dialogue stretch; measure each added piece the same way; apply gain so they match (aim within about 1 LU), then limit peaks. Report the numbers.
- Dialogue of added pieces should sit at the same level as the main edit's dialogue; music and effects follow (see add-music-by-mood).
- If the added footage has dialogue/effects separated from music (CDX23 stems), rebuild the mix from the stems you want and then match loudness. Stems separation is slow (about 2x realtime) and very heavy: short stretches only, nothing else running.

## 5. Check
At every join, look at about 5 s of frames either side (no jump in size, colour or grain) and listen for a jump in level or room tone. Fix and re-render to a new file name. Report what you checked and what you did not. Update claude/handoff.md with the grade file name and the scripts.