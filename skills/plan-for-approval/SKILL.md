---
name: "plan-for-approval"
description: "Use before any render: present Ed's edit plan in plain words (time, what is in it, cut or mute, story lost, unsure items) so he can approve fast."
---

# Plan for Ed's approval

First read claude/project-rules.md. Ed should not need to know any times or tools. Never start a render before he approves the list. Ed does not want to see nudity: never show him nude frames; describing what is on screen is fine (Ed, 2026-12-16).

## Format (concise, batched into ONE message)
- Lead with the result in one line: what the new file will be and its approximate length.
- Then a numbered list, in movie order. One line each: time (hh:mm:ss or minutes:seconds in the original), what happens in plain words, and the action: CUT, MUTE ONLY, ADD, or KEEP. For mutes name the word or sound. For added pieces say where from and where they go.
- Mark items you are unsure about "unsure" so Ed decides. Mark items from Ed's own earlier decisions as such, and do not re-ask settled ones.
- Story effects: say in plain words what dialogue or plot line is lost or added by each item (for example "she says X here"), so Ed can overrule.
- Not included: a short line of what you left out on purpose (and why).
- Music, look and loudness: one line each if relevant.
- Risks and unchecked: one line ("only guide sites checked for this part", "time match is weak past 45 min").
- Questions: batch them at the end, only real choices, each with a recommended answer first. Do not ask about trivial choices.

## After the answer
Apply Ed's changes, update the decisions doc and claude/handoff.md the same day, save the redo recipe (cut list, mutes, music), then render (see render-and-check-joins and hal9000-job-runner). Output goes to a new file name.

Links clickable, never in code blocks. No undo commands for the hal9000 connector. Confirm with Ed before deleting anything.