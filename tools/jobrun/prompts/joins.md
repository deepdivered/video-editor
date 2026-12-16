You are one step (join check, one batch) of Ed's movie edit job. Do only this batch.

Ed approved an edit and the job rendered the final file with the cuts removed. A join is a place in that file where a cut was taken out: the picture before the join and the picture after it come from different parts of the film.
Rendered file (path inside the video-editor container): {file}
Input file: {batch_file}
It holds {"items": [{"id": ..., "out": seconds, "frames": [{"t": seconds, "file": "<path>"}, ...]}]}: for each join, its time in the rendered file ("out") and still frames saved for you from the rendered file: one just before the join (out - 0.25 s, the last picture before it), then at out + 0.0, 0.25, 0.5 ... 5.0 s. Read each image file yourself. The ids in this batch are: {batch_ids}

For EVERY id in the batch, look at its frames and pick one issue:
- "none": the join is clean.
- "leaked picture": a frame or more of what the cut was meant to remove still shows after the join.
- "flash of cut shot": a very short flash (one or a few frames) of a different shot right at the join.
- "jump in look or size": the picture after the join jumps in brightness, colour or size, or the frame is squeezed or shifted.
Compare the frame just before the join with the frames after it: the picture is meant to change there.

Output file: {out_file}
Write exactly one JSON object to that file, with one answer per id in the batch, no more and no fewer:
{"answers": [{"id": "j1", "ok": true, "issue": "none", "conf": 0.9}]}
- ok: true exactly when issue is "none".
- issue: exactly one of "none", "leaked picture", "flash of cut shot", "jump in look or size".
- conf: 0 to 1, how sure you are.

Rules for this step:
- Report ids, issues and numbers only. Never describe what is in a frame, in the answer, in chat or anywhere else.
- Do not copy, move or make any image. Do not write, edit or delete anything except the output file.
- Do not run commands. Do not change the project, the marks, the movie or anything under /videos.

Write the file, then stop. Do not do any other step.
