---
name: "video-editor-handoff"
description: "Use only in the Video editor project: when Ed says \"continue\", or a long chat needs a handoff note or new-chat suggestion. Not for the hal9000 server admin project."
---

# Video editor handoff (Video editor project only)
Applies only in the Video editor project. In any other project (for example the hal9000 server admin project), do not use this skill; use that project's own handoff skill.

## When Ed starts a chat with "continue"
1. Read claude/project-rules.md (rules + index of every project file), then claude/handoff.md. Read the job-specific doc the handoff points to only if the job is being resumed.
2. Reply in a few lines: what is done (output file names), what is still open, what was running (and whether it finished or the server failed), and the next step. Then pick up from there; do not ask what he wants if the handoff makes it clear.
3. Do not repeat the whole history. Do not re-run heavy jobs without checking what is still running (see hal9000-job-runner).

## Keeping claude/handoff.md current
It is the one running status file. Replace it (do not pile up old versions); docs are full-file rewrites, so read it first and keep everything still true. Update it:
- when a step finishes (a list, a render, a fix);
- when Ed decides or changes his mind;
- BEFORE starting any heavy job, and again when it ends or fails;
- when the server or a connector fails;
- when Ed agrees to start a new chat.
It must say: what is done (exact output file names and where they are), what is still open, what is running right now, any unchecked joins or mutes, and where the redo recipe lives (cut lists, mute lists, music choices, script names and folders). A lost output must be remakeable from the project files alone.

## Suggesting a new chat (Ed's rule)
When a chat is past about 30 back-and-forth messages, has covered more than one big job, has had earlier parts summarized, or a tool/connector change only shows up in a new chat: wait until whatever is running wraps up, then ask ONCE: "I suggest starting a new chat. Want to?" Do not ask just because a single task finished. If Ed says no or keeps going, do not ask again for about 15 more messages.
If he says yes: write claude/handoff.md (replacing the old one) with what is done, what is still open, and the redo recipe locations; then tell him to start the new chat with "continue". Outside a project, give the same summary in a code block to paste.

## Other upkeep
- Put Ed's decisions in the job's own doc the same day. Lasting how-to lessons go in claude/tools-cheatsheet.md; new rules in claude/project-rules.md.
- When a project file is added, renamed or retired, update the index in claude/project-rules.md.
- Confirm with Ed before deleting any file, even a note.