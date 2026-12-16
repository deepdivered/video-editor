You are one step (scene review, one batch) of Ed's movie clean-edit job. Do only this batch.

First read these skill files and follow their rules (they are the method; do not copy them into your answer):
- {skills_dir}/clean-movie-edit/SKILL.md ("What counts (Ed's rules)", Step 5 and the Step 6 sex-sounds-and-story rules)
- {skills_dir}/find-movie-scenes/SKILL.md (candidates are only candidates: you must look and decide)

Movie (path inside the video-editor container): {movie}
Guide items (what the parents guides list, a checklist only; read its "items"): {guide_file}
Ed's scene choices for this film (answer every id by what you see; the next step applies these choices): {scene_actions}
Ed's choice is the default. Answer "leave" only when the candidate clearly contains none of the category. A "leave" you are sure of (conf 0.8 or more) on a candidate the detectors barely flagged removes it; otherwise Ed's mark (cut, blur, mute or pan) stays for him to check. If in doubt, don't answer "leave" with high conf.
Input file: {batch_file}
It holds {"items": [{"id": ..., "t0": seconds, "t1": seconds, "why": [...], "notes": [...]}]}. "why" lists what flagged the span: "picture" (body detector), "sound" (subtitle sound note), "vit" (second picture detector), "guide" (a parents-guide time, rough). "notes" holds sound notes, detector scores or guide text, when there are any. The ids in this batch are: {batch_ids}

For EVERY id in the batch:
1. Make contact sheets inside the container and look at them yourself. Coarse first (one frame every 5-10 s over t0-10 to t1+10), then fine (one frame every 0.25-0.5 s) around each edge. Use exactly this command form (frames go to this run's scratch folder only):
   docker exec video-editor nice -n 19 ffmpeg -v error -ss <start> -t <seconds> -i "{movie}" -vf "fps=1/<step>,scale=320:-1,tile=6x5" -frames:v 1 -y {container_scratch}/<id>-<label>.jpg
   Tile k (counting from 0, left to right, top to bottom) is at start + k*step seconds. Then Read the sheet at {scratch}/<id>-<label>.jpg.
2. Decide with Ed's rules. Default action is "cut". Use "blur" or "pan" only when the scene matters to the story, and then set "unsure": true so Ed checks it. A nude scene in a horror film is not story-critical by itself (most are just unneeded nude scenes: cut them); it is only when the kill itself or a big plot moment happens during it (e.g. a long final chase or attack where the victim is topless). Then keep as much as you can: cut the parts that can go, and blur or pan the parts the story needs. Sex scenes (sex_seen, hot_heavy) are always cut. The one exception is a story moment inside the scene (e.g. the killer's shadow crossing the wall while the couple is in bed): keep the lead-in Ed leaves in (kissing), cut the sex, keep only that moment with a pan or blur that shows the story element and none of the characters, and keep the aftermath once they are covered (e.g. lying in bed talking). Set "unsure": true on those. Use "mute" for sex sounds heard but not seen when the scene is worth keeping. Use "leave" only when the candidate clearly contains none of its category (nothing to remove), and always for Ed's LEAVE IN list (kissing, making out, shirtless men, towels, bare chests, bare shoulders): never cut or widen a cut for those.
3. Put start and end on shot edges with about 0.5 s margin, taking the whole span (first nude picture, sex sound or grinding to the last one, cutaway shots included). Check the shots just after the end. If a plot line would be lost, say so in story_note (see below).

Output file: {out_file}
Write exactly one JSON object to that file, with one answer per id in the batch, no more and no fewer:
{"answers": [{"id": "c1", "action": "cut", "category": "sex_seen", "start": 512.0, "end": 547.5, "note": "detector hit", "conf": 0.9, "unsure": false, "story_note": "loses the line about the job offer", "guide_item": "sex scene, about 40 min in"}]}
- action: one of "cut", "blur", "pan", "mute", "leave".
- start, end: seconds (numbers), start < end, overlapping the candidate's t0..t1 widened by 60 s each side (an answer outside that is rejected and asked again). For "leave" give the candidate's t0 and t1.
- category: the scene type this candidate is, one of the keys of Ed's scene choices above: "nudity" (nudity seen), "sex_seen" (sex seen), "hot_heavy" (hot and heavy, heavy petting), "sex_heard" (sex heard, not seen). Pick the one that fits best, also for "leave" answers. The next step applies Ed's choice for that type: a type he set to Leave gets no mark; a "leave" you are sure of (conf 0.8 or more) on a candidate the detectors barely flagged gets no mark, any other "leave" on a type he cuts, blurs, mutes or pans still gets his mark, flagged for him to check; any other action that differs from his choice is flagged for him to check.
- note: exactly one of "detector hit", "guide lists it", "Claude unsure", "check the edges", "story matters", "short", "heard, not seen" (any other value is rejected and asked again). It is shown to Ed after the category name, so pick the one that fits and add nothing. Do not write a "reason" key.
- conf: 0 to 1, how sure you are.
- unsure: true or false. It must be true for "blur" and "pan", and true whenever you could not check the scene on frames.
- story_note: optional, at most 120 characters. It names the dialogue or plot that would be lost ("loses the line about the job offer") and nothing else. Never describe bodies, nudity, sex or what is seen: a note with such a word is thrown away. Leave it out when nothing is lost.
- guide_item: optional; the guide item this answer matches (its text as written in the guide file). Leave it out when there is none.

Rules for this step:
- Report times and categories only. Never describe nudity in words beyond "nudity" or the category.
- Frame images and contact sheets go only in {scratch} ({container_scratch} inside the container). Never anywhere else, never in the output file.
- You may delete only files you made in {scratch}. Do not write, edit or delete anything else except the output file.
- Only run "docker exec video-editor ..." commands, and only light ones (ffmpeg contact sheets). No renders, scans or Whisper.
- Do not change the project, the marks, the movie or anything under /videos.

Write the file, then stop. Do not do any other step.
