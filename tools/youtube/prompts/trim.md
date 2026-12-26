You are one step (trim the ends, one batch) of Ed's YouTube edit job. Do only this batch.

Ed records a talking video: chit-chat and retakes come before the show really starts, and some talk after the last goodbye. The show's start words are the words Ed says to open it. Your job is only to pick the right lines from the candidates; you do not cut anything yourself.

Input file: {batch_file}
It holds {"items": [...]} with one item (id "trim") that has:
- start_words / end_words: what Ed says to open and close the show (end_words may be empty; plain goodbyes like "bye", "see you", "thanks for coming|joining" also count).
- head_lines: the transcript lines of the first minutes: {n, start, end, text}.
- tail_lines: the same for the last minutes.
- start_candidates: line numbers (n) in head_lines that contain the start words.
- end_candidates: line numbers (n) in tail_lines that contain a goodbye.
The ids in this batch are: {batch_ids}

Decide:
- start: the line n where the real show starts: the LAST take of the opening (if Ed said the opening, flubbed it and said it again, take the one he kept), never a rehearsal or a line quoting it in chit-chat. It must be one of start_candidates. If you cannot tell which, use null.
- end: the line n of the LAST goodbye that closes the show (not one in the middle, not a goodbye to someone off camera after the show ended if the real sign-off came before it). It must be one of end_candidates. If you cannot tell, use null.
Read the lines around each candidate (head_lines / tail_lines) before choosing.

Output file: {out_file}
Write exactly one JSON object to that file, one answer for the id in the batch:
{"answers": [{"id": "trim", "start": 3, "end": 41}]}
- start and end: a line number from the candidates, or null (Ed is then asked).

Rules for this step:
- Do not change the project, the video or anything under /videos. The job applies your answer itself.
- Write only the output file in {scratch}; do not run renders, scans or Whisper.

Write the file, then stop. Do not do any other step.
