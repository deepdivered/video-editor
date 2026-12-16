# Gallery review of cut edges (Ed, 2026-12-16)

## Why
On Crystal Lake, Ed checked the cut edges in a frame gallery: Keep/Skip per frame, nudity blurred, his answer sent straight back. He brought back 7 s of the attack and the killer's face shot that the automatic edge check had cut. He wants this in the job flow, offered as a question rather than forced.

## What Ed sees
- Every report that hands off to him shows the top line "Review the cuts in a gallery?" with a **Make gallery** button. This covers normal clean jobs, notes jobs, and lucky jobs without auto render. Lucky with auto render renders as today; he chose "both" via "What should we do?" → Claude's recommendation.
- Make gallery queues a `gallery` job:
  - For every C mark it takes frames from 3 s before to 3 s after each edge, every 0.5 s. Each frame is labelled with its film time.
  - A Claude step looks at each frame and blurs only breasts, butts and genitals with generous boxes, using tools/lan-show/blur_box.sh. Then it re-reads every blurred frame and redoes any that still show something.
  - It builds the page with make_gallery.py in the show folder and puts the Tailscale link (https://hal9000-admin.tailf9328.ts.net:8798/<slug>-<rev>/index.html) in the report's Needs.
- The gallery works as today: Keep/Skip checkboxes per frame, Keep all and Cut all buttons, a note per frame, comment dots, and Send.
- When Ed hits Send, the runner sees answer.json and applies it:
  - A frame inside a cut ticked Keep moves that cut's edge to just past the frame, to the next 0.5 s step.
  - A frame outside a cut ticked Skip extends the cut over it.
  - Notes and dots are added to the nearest C mark's note.
  - Then a notes job runs. The report says what changed, and the state becomes ready.
- Nothing renders until Ed taps Approve & render or says "Render" (memory: no-render-until-ed-reviews).

## Also
The lucky edge check learns the Crystal Lake lesson. When a kill follows sex, it ends the sex cut at the last sex sound or line in the captions, or where the attacker appears. After that it cuts only shots that show breasts, butts or genitals. Backs are OK.

## Constraints
- Ed never sees unblurred nudity. Images never go to the chat.
- Cut edges move only through the existing marks API with rev checks.
- One heavy job at a time.
- Undo: the marks revision history, and the gallery folder is deleted after the answer is applied.

## Ed's decisions after talking it through (2026-12-16, later; NOT approved to build yet)
- There are three job modes. Claude's scanning and checking always run in all of them:
  1. **Normal**: when the job is done, Ed goes through it in the mark tool and starts the render himself. Claude's calls come already set, and Ed fine-tunes them as needed (Ed).
  2. **Quick check**: Claude makes the calls, and Ed gets the gallery (cut edges plus unsure spots, blurred). The gallery has a Render button.
  3. **I'm feeling lucky**: Claude makes all calls, and it renders by itself.
- The mark tool gets a **Gallery** button on each cut. It opens blurred frames around that cut's start and end every 0.5 s (blurring takes a minute or two). Keep/Skip moves the edge. The drag handles stay for the last frame or two.
- "Auto" is not used as a name, because it gets confused with auto render.
- Start job keeps all of today's pre-job selections (filters and so on). Ed's flow (2026-12-16):
  1. Select the stuff (filters).
  2. Select a mode: Normal, Quick check, or I'm feeling lucky. This replaces the separate lucky and auto-render checkboxes.
  3. Select one video **or several videos**.
  4. Set some notes.
  5. Hit Go.
  "Several videos" means ONE edit built from several source files, like the Halloween 2007 fan edit, which started from 2 videos (the design's `pieces`, multi-source). Ed's job notes tell Claude how to combine and handle them. Picking several sources and job notes are new on Start job and need building (Plan 5, the Halloween migration, is the first user).
- Home screen (Ed): the tool opens on the job screen, not the mark tool.
  - At the top is the job form: filters, mode, one or more videos, notes, and Go.
  - Below it, on the same screen, is the project list with each project's state (running, needs you, ready, rendered). Tapping a project opens it in the mark tool or its gallery.
- Starting from chat (Ed): Ed can also start a job by telling Claude the job info in chat (dictated) and saying "go". Claude fills in the same request as the form: filters, mode, videos, notes. It reads the request back in one short line and queues it. This is the same path as the form, not a separate kind of job.
- Pause and ask (Ed, 2026-12-16): in Normal and Quick check, Claude looks at every flagged spot first. If a spot is STILL unsure after Claude looked, the job pauses right then and sends Ed a blurred gallery of just those spots. While it waits, other jobs keep running. Ed's Send resumes the job with his answers. I'm feeling lucky never pauses: unsure means cut.
- Scene detector (Ed, 2026-12-16): PySceneDetect 0.7.4 is installed in the video-editor venv and nothing uses it yet.
  - Gallery scenes come from it. A gallery "scene" is a detected scene, and the cuts inside the same detected scene, or inside detected scenes that touch, are shown together. The 10 s gap rule is only a fallback for when detection is missing.
  - Shot changes are found once per project and cached.
  - Approved by Ed: one scene-detection pass per film in the clean job, cached. It is used to:
    1. tell Claude the scene and shot boundaries around each cut (lucky edges, review);
    2. snap cut edges to a nearby camera change;
    3. group gallery scenes.
    This is why the detector was installed: to find where nudity scenes really start and end.
  - Dropped (Claude's advice, Ed agreed): processing the movie scene by scene in batches. The whole-file scans are faster as one pass.
