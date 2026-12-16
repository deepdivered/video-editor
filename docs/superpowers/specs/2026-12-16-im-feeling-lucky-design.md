# "I'm feeling lucky" jobs: design (2026-12-16)

## Intent
Ed wants a Start job option where Claude also does Ed's review step: the work Claude did by hand on Crystal Lake S01E06 on 2026-12-16 (check every flag from the frames, drop cuts that aren't nudity, keep a story moment inside a cut, then Send notes). He keeps the final say. Without Auto render he gets a report of every call Claude made, reviews it, makes changes and taps Approve & render himself. With Auto render the job also renders.

## Ed's decisions (cards, 2026-12-16)
- Start job gets an "I'm feeling lucky" checkbox, off every time the picker opens.
- Ticking it shows a second checkbox, "Auto render", also off by default. Ticked: the job renders by itself. Not ticked: the job stops at ready with a report of Claude's calls, Ed reviews and changes things, then taps Approve & render.
- A spot Claude can't judge for sure from the frames is cut (Ed's default), and the report lists it.
- Ed's rules decide every call (prompts/review.md and memory nudity-cut-vs-blur): nudity is cut by default, even in horror; sex scenes are always cut; a story moment inside one (a kill, a big plot beat) is kept only in a window that shows nothing, or with a pan or blur that shows none of the characters; mark reasons are category + short note and never describe what is shown.

## Flow
1. Clean job, unchanged (13 steps), with `lucky` and `auto_render` in its request.
2. Clean report, when the request is lucky: queues a `lucky` request for the same project, instead of handing off to Ed. The job state stays busy and is not set to ready.
3. Lucky job:
   - **lucky_review** (Claude step): look at frames for every open item and decide:
     - each "possible nudity left in" flag: OK it (status ok) if there's no nudity, otherwise cut it;
     - each "Claude would leave" cut Ed's settings made: remove the cut if the frames show none of the category, otherwise keep it;
     - each cut with a story_note (plot lost): keep the cut, or split it around a clean window that keeps the story moment (frames checked at 4 fps around the window edges, like the 8:19.4–8:25.2 window on Crystal Lake);
     - unsure: cut.

     Mark changes go through the normal locked marks write (projects.update_marks). Each change is recorded in the step output as a short line, e.g. "Lucky: removed cut 3:19–3:26 (no nudity seen)", "Lucky: kept 8:19–8:25 inside the cut (story moment)", "Lucky: cut 12:04–12:07 (unsure)". These lines never describe what is shown.
   - Then the notes steps unchanged: marks, blur, draft, verify_mutes, verify_picture.
   - **lucky_recheck** (Claude step, once): new flags from this rescan, decided the same way. A cut added here gets no extra draft; the render's own checks and its one fix re-render cover it.
   - **report**: Needs = the "Lucky:" lines + anything still open. Then:
     - Auto render on and approval has no blockers: queue a render request with the current rev (the same snapshot /api/render uses), so the job goes on to Clean.mp4.
     - Otherwise: state ready, and Ed reviews and taps Approve & render.
4. Render job, unchanged.

## Approaches considered
- **A (chosen):** a new `lucky` request kind chained after the clean job, reusing the notes steps. Every finished step resumes after a crash, and the clean job itself is untouched.
- B: extra steps appended to the clean job. Rejected: the clean report would set ready halfway through, and the step list would need two shapes.
- C: Claude reviews in chat instead (what was done by hand today). Rejected: not a button Ed can press, and it needs a chat.

## Constraints
- (Ed 2026-12-16, later) Descriptions allowed: lines, notes and reasons may say what is on screen. Claude still checks frames itself and never shows Ed nude frames.
- One heavy job at a time (guard); Claude steps use the existing claude_step runner and retry rules.
- A lucky job never deletes Ed's own marks (by "ed"), and never changes a mark Ed has set OK or done.
- Approve & render stays Tailscale-only and needs no lucky flag. Auto render queues the request from the runner, never from the page.

## Left to the builder
Frame sampling sizes, the prompt wording (prompts/lucky.md), and the step output schema and validators, following the existing review step.

## Added 2026-12-16 (Ed, cards, after the Crystal Lake run)
- The final picture check asks Claude to confirm each detector hit before it becomes a fix cut. "No" hits are listed in the report but not cut; "unsure" is cut.
- Send notes and lucky jobs mute swears on Ed's list in any part that is no longer cut (from the clean run's film-wide Whisper words).
- Lucky with Auto render: if checks after a render find more confirmed problems, fix and render again, at most 3 fix renders.
- Mark tool: cut edge handles on the timeline strip. The left edge has a stick going up with a dot on top, the right edge a stick going down with a dot at the bottom. Press a dot and pull left or right: the edge steps one frame at a time, 3 frames a second, showing each frame, and stops on release.
- (Ed, later the same day) In I'm feeling lucky, Claude always verifies the start and stop of every nudity or sex cut from the frames, trimming, widening or splitting it to the real span plus padding; unsure keeps the wider cut.
