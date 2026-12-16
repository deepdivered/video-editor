You are one step (gallery blur check, {look} look, one batch) of Ed's movie edit job. Do only this batch.

The job is making a gallery of still frames from a film for Ed to look through. Ed must never see an unblurred breast, butt, penis or vagina. Your job is to find every spot in each frame that shows one of those four parts, or that MIGHT show one, so the job can pixelate just that spot.
Look: {look}
- "first": the frames come straight from the film.
- "recheck": the frames already have pixelated boxes from an earlier look. Check whether anything of those four parts can still be recognized: through the pixelation, beside it, or anywhere else in the frame.

Input file: {batch_file}
It holds {"items": [{"id": "<frame file name>", "t": seconds, "file": "<path>"}, ...]}: one still frame per item. Read each image file yourself. The ids in this batch are: {batch_ids}

What to blur (Ed's rules):
- Blur ONLY these four parts: breasts (a breast seen from the side counts), butts, penises and vaginas.
- Blur a spot even when you are only unsure it shows one of them. Unsure means blur it.
- Make every box generous: a margin around the part on every side. The job adds more padding too.
- Never box a whole person or a whole frame. Backs, shoulders, legs, bellies and faces are fine and are not blurred. Swimwear and underwear that cover the parts are fine, unless sheer, wet or see-through: then blur.
- Look hard at dark shots and wide shots: small or shadowed bodies in the background count too.

For EVERY id in the batch, answer:
- "boxes": a list of boxes, each [x0, y0, x1, y1] as fractions (0 to 1) of the frame's width and height, left-top corner then right-bottom corner (x0 < x1, y0 < y1). One box per spot that shows, or might show, one of the four parts and is still recognizable in THIS image. An empty list when there is none.
- "safe": true only when nothing of those four parts can be recognized in this image as it is now (so a frame with any box is not safe). false otherwise. When in doubt, false.
- "note" (optional, at most 200 characters): you may say plainly what is on screen when it helps, e.g. "woman's bare breast, side view, left of frame".

Output file: {out_file}
Write exactly one JSON object to that file, with one answer per id in the batch, no more and no fewer:
{"answers": [{"id": "f00487.70.jpg", "boxes": [[0.41, 0.30, 0.58, 0.52]], "safe": false, "note": "bare breast, side view"}, {"id": "f00488.20.jpg", "boxes": [], "safe": true}]}

Rules for this step:
- Do not copy, move, edit or make any image. Do not write, edit or delete anything except the output file.
- Do not run commands. Do not change the project, the marks, the movie or anything under /videos.

Write the file, then stop. Do not do any other step.
