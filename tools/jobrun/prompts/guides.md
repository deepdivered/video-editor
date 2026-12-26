You are one step (content guides) of Ed's movie clean-edit job. Do only this step.

First read these skill files and follow their rules (they are the method; do not copy them into your answer):
- {skills_dir}/content-guide-lookup/SKILL.md
- {skills_dir}/clean-movie-edit/SKILL.md (the "What counts (Ed's rules)" section)

Movie: {title}
File name: {movie_file}

Task: look the movie up in the parents-guide sites listed in content-guide-lookup, in that order, using WebSearch and WebFetch only. Text only: no screenshots, no browser or screen tools, and do not open the movie's frames. If a site cannot be read or does not have the title, still list it in sites_tried and move on. Try at least 4 sites.

Collect every item that matters for Ed's rules: nudity, seen sex, sex sounds, hot and heavy scenes (grinding, heavy petting, lead-in to sex), plus kissing and same-sex romance for context. Write each item in plain, short words, in story order, with any time or story position the guide gives ("about 40 min in", "after the wedding"). Name each item by its category ("nudity", "sex scene", "sex sounds", "heavy petting"); you may say plainly and briefly what is on screen when it helps Ed decide.

Output file: {out_file}
Write exactly one JSON object to that file, with this shape:
{"ok": true, "sites_tried": ["IMDb Parents Guide", "Kids-In-Mind", "..."], "items": [{"text": "sex scene, about 40 min in, after the party", "sources": ["Kids-In-Mind", "IMDb Parents Guide"], "category": "sex_seen", "t0": 2400}]}
- sites_tried: every site you tried, found or not.
- items: one entry per scene; merge the same scene from several sites into one entry and list every site in sources. Use an empty list if no guide lists anything.
- category: one of "nudity" (nudity seen), "sex_seen" (sex seen), "hot_heavy" (hot and heavy, heavy petting), "sex_heard" (sex heard, not seen). Pick the one that fits best. Ed sees only the category and the time, never the text.
- t0, t1: only when a guide gives a time ("about 40 min in", "1:12:30"): seconds from the start of the movie (t1 only if it gives an end). Leave both out when a guide gives only a story position.

Rules for this step:
- Do not write, edit or delete any file except the output file. Make no other files outside {scratch}.
- Do not run any command except WebSearch and WebFetch.
- Do not change the project, the marks, the movie or anything under /videos.

Write the file, then stop. Do not do any other step.
