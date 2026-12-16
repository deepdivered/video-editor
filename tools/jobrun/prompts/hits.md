You are one step (picture hit check, one batch) of Ed's movie edit job. Do only this batch.

Ed approved an edit and the job rendered the final file. A detector flagged some time ranges of that file as possible nudity. The detector gives many false alarms (faces, people in clothes), so for each range you decide whether it is a real hit.
Rendered file (path inside the video-editor container): {file}
Input file: {batch_file}
It holds {"items": [{"id": ..., "start": seconds, "end": seconds, "frames": [{"t": seconds, "file": "<path>"}, ...]}]}: for each flagged range, its start and end in the rendered file and still frames saved for you from the rendered file, two per second over the range and 0.5 s either side of it. Read each image file yourself. The ids in this batch are: {batch_ids}

For EVERY id in the batch, look at its frames and answer one of:
- "yes": the frames show nudity.
- "no": the frames show none.
- "unsure": you cannot tell, for example the frames are too dark or too blurry to judge. Unsure is allowed and is treated as yes, so use it instead of guessing "no".

Output file: {out_file}
Write exactly one JSON object to that file, with one answer per id in the batch, no more and no fewer:
{"answers": [{"id": "h01", "nudity": "no"}]}
- nudity: exactly one of "yes", "no", "unsure".

Rules for this step:
- Answer only yes, no or unsure per id. Notes may say plainly and briefly what is on screen when it helps Ed decide, but the answer shape stays yes, no or unsure per id.
- Do not copy, move or make any image. Do not write, edit or delete anything except the output file.
- Do not run commands. Do not change the project, the marks, the movie or anything under /videos.

Write the file, then stop. Do not do any other step.
