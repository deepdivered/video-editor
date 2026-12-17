# YouTube editor — design (2026-12-17)

## Intent
Ed makes his own YouTube videos by **telling Claude what he wants in chat**. Claude builds the edit.
A web page exists **only for the moments Ed's eyes or taste are needed** (order, approve, pick, point),
the same idea as the movie editor's gallery. Everything else is dictated. Nothing full-size is rendered
without Ed's OK.

## Core rule: the transcript is the timeline (Ed 2026-12-17)
Every job starts by transcribing (word timings). Ed dictates edits by his own words, not by clock
times: "when I say 'look here to my right', put image A there with the caption 'show me the money'".
Claude finds the phrase in the transcript and pins the item to it (start = the phrase, end = the end of
that sentence unless Ed says otherwise). A phrase found more than once, or not found, becomes a
"tap which one" question on the page. Items stay pinned to words, so re-cutting moves them along.

Flow: drop recordings in videos/in → "new YouTube video" → transcribe + cut silence/flubs → (order page
if several clips) → Ed dictates → low-res preview + review page (numbered items, each showing the
words it is pinned to; OK / Redo / Note; picks inline) → Send → Claude fixes → Render.

## Editor like the mark tool (Ed 2026-12-17, replaces the review-page-only idea)
"You would show it to me in a tool like the marker. Marked on a timeline but buttons are different."
- **Pre-run page**: pick the recording (videos/in/youtube, proposed), title, and tick boxes for the
  first pass: cut silence, cut um/uh, mute sniffs, picture magic, intro (which), outro (which), music
  (which or none), captions burned in (yes/no); B-roll, sounds (effects) and music each: off / my media /
  free use / both (Ed's own files win; free = no-credit licences only), picked by Claude from what Ed is
  saying; green screen off/on + background (library picture/video or free use). Ticks are remembered as
  his defaults.
- **Presets** (Ed 2026-12-17: "let me save presets"; also covers clients' shows): the pre-run page has a
  Preset picker (e.g. "Unbroken", "Ed talking head"); a preset fills every option (ticks, start/end
  words, intro/outro/music, media sources, green screen). Changes apply to this video only unless Ed taps
  "Update this preset" or "Save as new preset".
- **Trim the ends** option (a client: "chop off any chatting before I start and any dead air once I say
  goodbye to the guest… I ask the guest, ready? Then I start with welcoming them to Unbroken… a minute
  or two of chit chat"): Claude reads the first and last minutes of the transcript, cuts everything
  before the sentence where the show begins (show's start words, e.g. "welcome … to Unbroken"; the
  "ready?" goes too) and everything after the last goodbye to the guest (+~1 s). Shown as C blocks Ed
  can drag; unclear (no start words found, two candidates, no goodbye) → a question, never a guess. Go. Or Ed says
  "start it" in chat (his saved defaults are used).
- Claude transcribes and does the first pass; the editor opens with all of Claude's work already on the
  timeline; Ed changes what he wants.
- **YouTube editor page** — reuses the mark tool's code (player, timeline ruler/zoom/strip, mark list,
  dots, drawn boxes, Undo/Redo, Delete, Note) with its own page and its own modes:
  **C** cut · **P** picture (draw a box = where text goes; draw a box = picture goes in it; or full-screen
  cover picture; Ed 2026-12-17: text gets a box, not a dot)
  · **dots with notes** on the picture (as in the mark tool) to point at something and say what it is ("this is the
  speaker") — a way for Ed to show what he is talking about; Claude reads them as instructions · **S** sound (music / effects) · **V** video clip (B-roll) · **I** intro · **O** outro.
  Each mark shows the transcript words it is pinned to; files picked from videos/library.
- **The timeline is the transcript** (Ed 2026-12-17): the words (and [sound notes]) run left to right
  at their real timing as the ruler (zoom/scroll; tap a word = jump there). Below the words, one lane
  per kind — Cut, Picture/text, Video clip, Sound (Intro/Outro at the ends). Each block sits under the
  words it covers; drag its ends to change the words; tap it for its box on the picture, file pick or
  note. Add = pick the mode, drag along the words.
  Stretches without words show in the word row as grey blocks with their real length
  ([no speech], [music]) and are dragged over like words (e.g. a title over the first silent seconds).
  The I/O lane has a slot before time 0 and after the end: intros/title cards there add new time
  (push the video later) instead of covering footage.
  Touch (Ed 2026-12-17): a swipe always scrolls; only the selected block shows finger-sized end handles
  (44 px hit area) that snap word by word; start/end ◀ ▶ nudge one word per tap; pinch zooms the words.
  Picture boxes: quick buttons (Left half, Right half, Full screen, Lower third, Top) first; the selected
  box shows finger-sized corner handles; snaps to edges and centre lines.
  Neighbours (Ed 2026-12-17): only the selected block/box has handles; handles sit just inside their own
  block when it touches another; touching blocks also get one shared-edge handle that moves the boundary
  (one longer, the other shorter, no gap/overlap); tiny blocks get handles outside them; tapping where
  things overlap cycles the selection (selected name shown above the timeline); picture boxes snap to
  each other's edges so side-by-side pictures line up.
  Layout (Ed 2026-12-17): video, then the word timeline directly under it, then all buttons below.
  Navigation (Ed 2026-12-17): swipe sideways on the timeline scrolls; a thin overview bar under it jumps
  far; while playing the view pages itself to keep the playhead visible. Playhead: tap a word = jump to
  its start; drag the playhead knob to scrub; word ◀ ▶ and ±1 s steps; Play/Pause.
  Live preview while playing (in the page, no render): cut blocks are skipped, mute blocks silent,
  pictures/text drawn in their boxes, B-roll plays over Ed (his voice kept), music/sounds play under with
  a dip while he talks, picture magic approximated with a CSS filter. Close, not frame-perfect: the
  Preview button makes the real low-res render.
  Mode buttons are icons with a tiny word under each (Ed 2026-12-17): ✂️ Cut · 🖼️ Picture/Text ·
  📹 Clip (B-roll) · 🎵 Sound · 🎬 Intro · 🏁 Outro · 📍 Note · ❓ Help (legend of every icon, colour and
  handle). Lane labels use the same icons.
- **Teleprompter script with codes** (Ed 2026-12-17): Ed may paste his script (pre-run page or the chat
  message that starts the job) with bracket codes where things happen, e.g. `Look here to my right
  [image a, right] show me the money`. Claude aligns the script to the transcript (tolerates ad-libs and
  skipped lines); each code is pinned at its spot and is already a block when the editor opens. A code
  lasts to the end of its sentence unless closed with `[/]` or given a length (`[broll city, 5s]`).
  Codes are plain words Claude interprets ([image a right], [b-roll downtown], [music calm], [cut],
  [text "..."]); unplaceable or unclear codes become questions in the editor, never guesses. Where the
  script matches, its spelling is used in the transcript and captions.
- **Clean-up in Claude's first pass** (Ed 2026-12-17), each shown as blocks Ed can drag or delete
  (a deleted one stays deleted — his word is final): cut silence (pauses over ~0.5 s; Cockpit
  cut-silence/auto-editor code) as C blocks; cut "um"/"uh" fillers found in the transcript as C blocks;
  mute sniffs/breaths between words (muted, not cut, so the picture does not jump) as mute blocks in the
  S lane; picture "magic" = automatic look fix for the whole video (exposure, white balance, contrast,
  a little colour, light denoise, sharpen) with a hold-to-compare before/after button and an off switch.
- **Transcript = hearing-impaired style subtitles** (Ed 2026-12-17: "use your hearing impaired
  transcript"): subtitle lines with times plus sound notes ([music], [laughs], [no speech]); shown in the
  editor like the movie tool's .en.hi.srt lines; Claude's first pass and every pin use these lines; also
  available as burned-in captions or an .srt for YouTube. Words come from Whisper; sound notes from
  Whisper's tags plus measured audio (speech-free stretches).
- No separate transcript page by default: Claude does the first pass from the transcript; Ed fixes and
  points things out in the editor (dots with notes), or tells Claude in chat.
- Then low-res preview → Render (only on Ed's tap or his say-so in chat).
- The transcript-page / notes flow below stays as an optional way to tell Claude what goes where before
  the first pass (or Ed says it in chat).

## Headless flow (Ed 2026-12-17, replaces the dictation-first flow)
"I want this pretty headless. I drop stuff in folders, you transcribe, send it to me, and then I tell you
what happens at each part that's written in the transcript." Mostly a full screen of Ed talking; green
screen sometimes (later plan).
1. Ed drops the recording in videos/in (assets in videos/library). The runner notices a new file and
   starts a YouTube job by itself (no chat needed).
2. Transcribe, then publish a **transcript page**: numbered paragraphs (time + text), a note box under
   each; Ed types or dictates what happens there; Send.
3. A Claude step turns each note into items pinned to that paragraph's words (pin rules above);
   anything unclear becomes a question on the review page, never a guess.
4. Low-res preview + review page (OK / Redo / Note, picks, taps) → Send → fixes → Render.
Ed may also give instructions in chat at any point ("paragraph 4: B-roll of the city").

## Goals
- Inputs Ed starts from (any mix):
  1. Ed talking to camera (one recording, cut down, then covered with B-roll and text).
  2. Several clips to join, in an order Ed sets.
  3. Green-screen recording (background swapped).
  4. Split layout: Ed on one side, an image or text on the other.
- Building blocks (from the old Cockpit's feature set): B-roll over a line while Ed's voice keeps
  playing; picture pans (Ken Burns) for images; intro and outro; text on screen (titles, lower thirds,
  side text, captions); music with dip under speech; cuts from the transcript.
- B-roll sources: Ed's own folder first (`/srv/mergerfs/storage/storage/videos/library/broll`), then
  free / open-use stock video clips (downloaded into a library folder, licence and source kept with each
  clip).
- Outputs: long 16:9 video, plus Shorts (9:16) cut from it when Ed asks.

## The feedback pages (transcript page + review page; only these things)
0. **Transcript page** — numbered paragraphs with a note box each (what happens there); Send.
1. **Order clips** — Ed drags his clips (and inserted pictures) into order before the first build.
2. **Preview** — a low-res cut of the whole edit with a numbered list of items (each B-roll, text,
   pan, intro/outro, cut). Per item: OK, Redo, or a note (with a time).
3. **Picks** — when it is taste, 2–3 options side by side (B-roll clips, text styles, music,
   thumbnail); Ed taps one.
4. **Tap on a frame** — on a still: where text sits, a pan's start and end box, which side Ed is on
   in a split, where Ed sits over a green-screen background.
5. **Render** — one button; only this makes the full-size file.
- Each page shows on top what kind of check it is and what to look for (Ed's rule from the gallery).
- Send → Claude gets an alert (watcher) and keeps working; Ed's answers are final and never re-asked.
- Works on Ed's phone over Tailscale; big buttons, one line of nav, gap between nav and bulk buttons.

## Non-goals
- No editing controls on the page (no timeline, no sliders, no settings screens). Changes are dictated.
- Not a replacement for the Video Cockpit or the movie editor; both stay as they are.
- No paid AI services, no uploading to YouTube (later, separately, if Ed asks).

## Anti-goals (a failure even if it works)
- The page grows into a control panel.
- A full-size render happens without Ed's Render tap.
- Ed is asked the same thing twice.
- B-roll without a known free/open licence ends up in a video.

## Constraints
- Runs on hal9000. Own systemd service and own port, reachable over Tailscale only for anything that
  starts work (same trusted-header rule as the mark tool). One heavy job at a time, `nice -n 19`; check
  RAM after starting (swap has been full).
- Renders inside the existing `video-editor` container (FFmpeg 7.1, Blender 4.3, MLT); originals are
  never touched, outputs get new names (`<title> - YT.mp4`, then `YT 2`…), Shorts `<title> - Short N.mp4`.
- Secrets (any stock-site API keys) in `/portainer/Files/AppData/Config/video-editor/secrets/`.
- Tests first; deploy only when idle; backups + an undo for each server change.

## Approaches considered
- A. Fold it into the movie editor's pages. Not picked: a different job needs its own page.
- B. A Claude mode inside the old Cockpit page. Fights "no controls on the page". Not picked.
- C. A new app from scratch. Not picked: rebuilds what already works.
- **Picked (Ed 2026-12-17): its own job and its own page, reusing what is already built.**
  "Reuse and things you made, but this is a different job and does not need the same GUI."

## How (decided)
- Its own page (designed for these five feedback moments, not the gallery's layout) and its own job
  kind, but reusing the built pieces: the job runner (tools/jobrun: queue, one job at a time, steps,
  resume, Needs lines), the Send → alert → watcher flow, "Ed's answers are final" (stored per item,
  never re-asked), the lanshow way of publishing a page over Tailscale, and the Cockpit's proven render
  code (captions, green screen, insert box, music dip, pans, Blender title, B-roll finder).
- An edit is one project file (`edit.json`): sources, order, segments/cuts, overlays (B-roll, text,
  pan, split, green screen), music, intro/outro, Ed's answers. Claude changes it from Ed's dictation;
  the page only reads it and posts Ed's answers.
- Renders in the `video-editor` container.

## Folder layout (Ed 2026-12-17)
- Recordings to edit: `videos/in/youtube/`; several clips for one video: a folder per video inside it
  (folder name = title; joining is Plan 3).
- B-roll over Ed: `videos/library/broll/` (subfolders by subject, e.g. broll/city, broll/nature, help
  Claude match what Ed says).
- Green-screen background videos: `videos/library/broll/backgrounds/`.
- Intro / outro: `videos/library/intro/`, `videos/library/outro/`.
- Music `videos/library/music/`, sound effects `videos/library/sounds/` (new), pictures
  `videos/library/photos/` and `videos/library/stickers/`; free downloads in a `free/` subfolder of each.
- The pre-run page has a ❓ Help button listing where every kind of file goes, and each option shows its folder under it (Ed: so he never has to remember before he starts).
- Created at deploy (Plan 1 Task 9): `videos/in/youtube`, `library/sounds`, `library/broll/backgrounds`.

## Settled after the builder check (2026-12-17)
- Licences (Ed): only clips that need **no credit** — public domain, CC0, Pexels/Pixabay-style. CC-BY and
  anything with an unknown licence are filtered out. Each downloaded clip keeps its source URL and licence
  next to it. Ed's own `library/broll` clips are always allowed.
- Music (Ed): his `videos/library/music` folder first (38 files today), plus free music that needs no
  credit (same rule), each new track offered as a Pick.
- Recordings and assets (Ed): videos go in `videos/in`; everything else in the `videos/library` folders (broll, music, sounds, intro, outro, photos, stickers; sounds is new, for sound effects); no upload on the page.
- Page approved from the mockup (show/yt-mockup-20261217): numbered items pinned to Ed's words, OK/Redo/Note, inline picks, tap on frame, Send + Render.
  Finished files go to `videos/out`; projects live in the work folder, one folder per video.
- Access (my call): the whole page is tailnet-only (it shows raw footage); Send and Render also need the
  Tailscale login header like the mark tool.
- Intro / outro / text look (my call): from `library/intro`, `library/outro` (and `photos`, `stickers`);
  text styles are offered as Picks the first time and then remembered as defaults.
- Shorts (my call): each Short is its own job with its own preview and Render tap; the 9:16 crop follows
  Ed's face (Cockpit face-follow), and asks for a tap on a frame where he is off-centre (split, green screen).

## Left to the builder
- Exact file layout, edit.json fields, page markup, the low-res preview size, how stock clips are
  searched (which free sites), queue mechanics inside the new app.
