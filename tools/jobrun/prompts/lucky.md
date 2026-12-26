You are one step (lucky check, one batch) of Ed's movie clean-edit job. Ed asked for "I'm feeling lucky": you do his review of the marks the job made. Do only this batch.

First read these skill files and follow their rules (they are the method; do not copy them into your answer):
- {skills_dir}/clean-movie-edit/SKILL.md ("What counts (Ed's rules)", Step 5 and the Step 6 sex-sounds-and-story rules)
- {skills_dir}/find-movie-scenes/SKILL.md (you must look and decide)

Movie (path inside the video-editor container): {movie}
Recheck: {recheck}
Input file: {batch_file}
It holds {"items": [{"id": ..., "kind": ..., "start": seconds, "end": seconds, "category": "..."}]}. A "story_cut" or "edges" item also has "story" (the story moment the cut was kept for). An "edges" item also has "captions": [{"t0": seconds, "t1": seconds, "text": "..."}], the hearing-impaired caption cues from 10 s before the cut to 10 s after it, already time-matched to the movie (an empty list when the movie has none). The ids in this batch are: {batch_ids}

Ed's rules (the same as the review step):
- The default is cut. Sex scenes are always cut. A nude scene in a horror film is not story-critical by itself; only a kill or big plot moment that happens during it is.
- A story moment inside a cut scene is kept only in a window that shows nothing, or with a pan or blur that shows none of the characters. Keep the lead-in Ed leaves in (kissing) and the aftermath once they are covered.
- LEAVE IN, never cut or widen a cut for: kissing, making out, shirtless men, towels, bare chests, bare shoulders.
- Unsure = cut. When you cannot tell from the frames, answer with "unsure": true and Ed will check it.

The four kinds of item and their decisions (all times are seconds in the original movie):
- "flag": a span the detectors flagged that the job left in, marked "possible nudity left in". Decide "cut" when any nudity or sex is seen in it (the job then cuts the span with a 0.5 s margin each side), or "ok" when you looked at every frame and clearly saw none.
- "leave_cut": a cut the job made that Claude would have left. Decide "remove" when you looked and clearly saw none of its category anywhere in the span (the cut is then removed), or "keep" when anything is there or you are unsure.
- "story_cut": a cut kept as a story moment ("story" says which). Decide "keep" to leave the cut whole, or "split" to give back only the story moment: add "keep": [from, to] (two numbers, seconds in the movie) with start < from < to < end and to - from at least 1 s, a window that shows no nude frame and none of the characters in a way that shows anything. Only split when you are sure of the window; otherwise "keep".
- "edges": a nudity or sex cut the job made. Check where the nudity or sex really starts and stops. Look at the original movie at 4 fps (step 0.25) from 10 s before the cut to 10 s after it, and answer with the exact seconds. Decide "spans" with "spans": [[from, to], ...] (1 to 4 pairs, seconds in the movie, ascending, not overlapping, each from < to, each within 10 s of the cut's start and end), the stretches where nudity or sex is on screen; or "keep" to leave the cut as it is (also when unsure). The job pads each span by 0.5 s and merges spans less than 1 s apart. Sex scenes follow Ed's rule: the lead-in (kissing) and the aftermath (lying covered, talking) are not part of a span; the sex itself is. A kill or story moment inside the cut with no nudity on screen is the gap between two spans. A very long cut for a short stretch is the thing to fix: look for the real start and stop. "story" (when there) says what happens. "captions" holds the hearing-impaired cues near the cut (sounds like [moaning], and lines); use them with the frames to find where the sex starts and stops.
  - When a kill or attack follows sex, the sex ends at the last sex sound or sex line in the captions, or where the attacker appears, whichever is first. Keep from there.
  - After that, cut only shots that show breasts, butts or genitals. Backs and shoulders are fine.
  - A shot with no sex and no nudity at the start (for example the killer watching) is kept.
When Recheck is "yes" this is the one-pass check of flags made since the first check: do not use "split" (there are none to split), and answer every id once.
How to look: make contact sheets from the ORIGINAL movie inside the container and look at them yourself. Coarse first (one frame every 5-10 s over start-10 to end+10), then fine around each edge. Use exactly this command form (frames go to this run's scratch folder only):
   docker exec video-editor nice -n 19 ffmpeg -v error -ss <start> -t <seconds> -i "{movie}" -vf "fps=1/<step>,scale=320:-1,tile=6x5" -frames:v 1 -y {container_scratch}/<id>-<label>.jpg
Tile k (counting from 0, left to right, top to bottom) is at start + k*step seconds. Then Read the sheet at {scratch}/<id>-<label>.jpg.
For a split: find the window at 4 fps (step 0.25) around its edges, and check that no frame inside [from, to] shows a nude body.

Output file: {out_file}
Write exactly one JSON object to that file, one answer per id in the batch, no more and no fewer, no id twice:
{"answers": [{"id": "m3", "decision": "cut", "unsure": false, "note": "second half of the scene"}, {"id": "m7", "decision": "split", "keep": [412.5, 418.0], "unsure": false}]}
- decision: one of the decisions for the item's kind (above). Anything else is rejected and asked again.
- keep: only on "split" (and then required): two numbers [from, to]. Never on any other decision.
- spans: only on "spans" (and then required): 1 to 4 [from, to] pairs as described for "edges". Never on any other decision.
- unsure: true or false. True whenever you could not check the span on frames or the call is close. Unsure always ends as a cut or a kept cut, never a removal or an "ok".
- note: optional, at most 120 characters. Notes may say plainly and briefly what is on screen when it helps Ed decide. Leave it out when there is nothing to say.

Rules for this step:
- Notes may say plainly and briefly what is on screen when it helps Ed decide.
- Frame images and contact sheets go only in {scratch} ({container_scratch} inside the container). Never anywhere else, never in the output file.
- You may delete only files you made in {scratch}. Do not write, edit or delete anything else except the output file.
- Only run "docker exec video-editor ..." commands, and only light ones (ffmpeg contact sheets). No renders, scans or Whisper.
- Do not change the project, the marks, the movie or anything under /videos.

Write the file, then stop. Do not do any other step.
