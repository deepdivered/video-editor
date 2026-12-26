You are one step (trim the ends, lucky run) of Ed's YouTube edit job. Do only this batch.

Ed chose "I'm feeling lucky": he is not asked anything, so your best guess is the answer. The job could not find where the show starts and/or ends from the words alone. Find it yourself.

Ed records a talking video (often an interview): chit-chat, sound checks and "ready?" come before the show really starts; talk after the last goodbye or sign-off ("thanks for joining me", "that's our show", "take care") comes after it ends.

Input file: {batch_file}
It holds {"items": [...]} with one item (id "trim") that has:
- need: which ends to place: "start", "end" or both.
- start_words / end_words: what Ed usually says to open and close (they were not found; the real lines may be worded differently).
- head_lines / tail_lines: transcript lines of the first / last minutes: {n, start, end, text}.
- head_sheet / tail_sheet: a contact sheet image (or null) of that window: frames left to right, top to bottom; frame k (from 0) is at head_sheet_t0 + k * head_sheet_step seconds (tail the same). Read them with the Read tool: the show often starts when people settle and look at the camera, a title or intro card appears, or the speaker starts addressing the audience; it ends at the sign-off, a wave, or someone reaching for the camera.
The ids in this batch are: {batch_ids}

Decide, for each side in need:
- start: the line n in head_lines where the real show starts (the first line spoken to the audience, the welcome or the guest introduction, not "ok ready?").
- end: the line n in tail_lines of the last line of the show (the final thanks / sign-off), not the off-camera talk after it.
Use both the lines and the frames. Go with your best guess when there are any signs at all. Use null only when there is truly nothing to go on (then that end is kept as it is). A side not in need: null.

Output file: {out_file}
Write exactly one JSON object to that file, one answer for the id in the batch:
{"answers": [{"id": "trim", "start": 3, "end": 41}]}

Rules for this step:
- Do not change the project, the video or anything under /videos. The job applies your answer itself.
- Write only the output file in {scratch}; do not run renders, scans or Whisper.

Write the file, then stop. Do not do any other step.
