# YouTube editor: what a chat does with "YouTube project: <slug>"

When Ed pastes **YouTube project: <slug>** (the 📋 Copy for Claude button on the YouTube page, or the
"⏸ Waiting for you in Claude — paste: YouTube project: <slug>" line), he means one of his YouTube edits
on the server. The slug names the project folder. "My YouTube project" or "my video" with no slug: run
`list` and ask which one if there is more than one.

Everything goes through the **ops connector's `run_command`** tool, as one command each:

    python3 <work>/tools/youtube/ytcli.py <command> ...

Every command that changes something is an approval tap for Ed (`list`, `show` and `--help` only read).

## Commands

| Command | What it does |
|---|---|
| `--help` | the full list below, with arguments |
| `list` | YouTube projects: slug, title, state (waiting first) |
| `show <slug>` | options, the transcript with **every word's number** (`12:word`), then the items numbered 1, 2, 3 … with any `ASK:` question |
| `start <file> [--preset P] [--title T] [--script-file F]` | start a recording that is in videos/in/youtube (one file; folders of clips come later) |
| `notes <slug> "<text>"` | add Ed's wishes in plain words; the next `continue` turns them into items |
| `add <slug> <kind> <start_word> <end_word> ['<json params>']` | add an item on those words (kinds: cut, mute, picture, text, broll, sound, music, intro, outro) |
| `set <slug> <item#> ['<json params>'] [--start-word N [--end-word N]] [--file F]` | Ed's answer for item N: params merged in, words move it, `--file` is a path under videos/library (e.g. `broll/city/a.mp4`); the item becomes OK and Ed's (final) |
| `cover <slug> [--file F \| --time T \| --none]` | the cover image: any picture in the videos folder (it need not be in the video), or a frame of the recording; the full render embeds it in the mp4 as cover art (YouTube uses it; it never shows while playing) and saves `<video> - cover.jpg` beside it |
| `drop <slug> <item#>` | Ed deletes item N; it is never added again |
| `continue <slug>` | after the chat (state "waiting"): codes, media, first pass and the low-res preview |
| `preview <slug>` | a fresh preview after `set` / `drop` (no full render) |
| `retry <slug>` | a job that stopped ("needs you") runs again from where it stopped |
| `render <slug>` | the full render. **Only when Ed says so in the chat.** Refused while any item still asks |

## Rules

- Word numbers always come from `show`; never guess them. Item numbers are 1-based and shift after a
  `drop` or a re-run: run `show` again before the next `set` / `drop`.
- Ed's answer is final: `set` / `add` items are his, and later passes never change them.
- `render` only on Ed's say-so (his "render it", "make the full video"). Otherwise stop after the preview.
- Questions in `show` (`ASK:`) and "Pick:" links in the needs lines are for Ed: a Pick link is a frame
  gallery where he taps the answer; in the chat, answer with `set` (or `drop`) and then `preview`.
- States: new → queued → waiting (paused for the chat) → ready (preview done) → render queued → rendered;
  "needs you" means a job stopped: read the needs lines in `show`, fix what they say, then `retry`
  (or `preview` when it was a render or preview that stopped).
