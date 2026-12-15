# Handoff — video editor (updated 2026-12-15)

Start a new chat in the "Video editor" project with "continue" and read this first.

## In progress: movie editor (mark tool upgrade), 2026-12-15
- Design: docs/superpowers/specs/2026-12-15-movie-editor-design.md (approved by Ed). Plan 1 of 5: docs/superpowers/plans/2026-12-15-movie-editor-core.md. Work is on branch `movie-editor-core` (not pushed, not merged).
- Plan 1 adds to the mark tool: projects (work/projects/<slug>/project.json), S sound and N note marks with optional notes, a cut strip under the seek bar, see-through black cut preview (85%, ⚙ Settings), Skip cuts, Start job picker (movie, words/scenes/music, Go), Send notes to Claude, job status line, Needs you box, Words found. Start job and Send notes only work over the Tailscale address; in Plan 1 they only QUEUE a request in work/projects/queue (no runner yet: Plan 2).
- LIVE since 2026-12-15: the new movie editor replaced the old mark tool on https://hal9000-admin.tailf9328.ts.net:8797/ (same `marker-tool.service`, files in work/tools/marker). `tailscale serve --https=8797` now points to http://127.0.0.1:8797 (needed so Start job / Send notes are trusted). Old marks in work/marks load unchanged (K4 preview: 18 marks checked). The 8796 test copy (marker-next) was removed.
- Note pins: while a note box is open, tap the picture to drop numbered pins (drag/nudge to adjust, Undo pin removes); saved as mark.pins [{n,t,x,y}].
- Phone-size browser testing: /portainer/Files/AppData/Config/hal9000-ops/tools/phone-test (Playwright headless Chromium, libs unpacked locally, nothing installed system-wide; `./run.sh <script.mjs>`; example-mark-tool-pins.mjs). Real taps/drags work there, unlike the connector browser.
- Buttons (Ed 2026-12-15): D delete-blur button removed (old D marks still show and save). 'Delete' deletes whatever is picked: a pin (note box open), a dot, or a blur shape. 'Undo' undoes the last change of any kind (a held nudge or a drag is one step), 'Redo' steps forward again (cleared by a new change); keys Delete/Backspace, z, y.
- Review aids (Ed 2026-12-15): ◀ Mark / Mark ▶ jump through marks (keys < >). Timeline works like an editor: ruler with round movie-time labels, Timeline +/− zoom around the playhead (Full, 1 h, 30/10/5/2/1 min, 30/10/5 s), grey scroll slider under the strip moves the view without moving the playhead (view pages by itself only when the playhead leaves it), tap a mark block = jump + pick, press/drag empty strip = scrub. Top position slider = whole clip. Small current-time readout on the picture (top-right) in the mark tool, movie clock via RV.clockOffset.
- Blur look (Ed 2026-12-15): Blur look button on the mark tool opens a panel: This blur (picked blur's own look, saved as m.style, Back to default drops it, Undo covers it) and Default (blur_style.json, Save as default). Show blur draws the real blur on the picture paused and playing (tools/marker/blurlook.js, RV.effStyle/ownLook/fxRegion/blurSegment); Hold = original, Hide lines, Play this blur (1 s before to 1 s after, Loop). tools/auto_blur.py renders a blur's own look (style_blur own=). Backup of the files before this: hal9000-ops/backups/marker-blurlook-20261215/. Blur lab removed (Ed 2026-12-15); its Box from detector is in the Blur look panel (K4 only, uses the movie clock, only on a frame inside the picked blur). Backup of lab.html and the files before: hal9000-ops/backups/marker-remove-lab-20261215/.
- Layout + pans (Ed 2026-12-15): buttons under the video are rows: step/Play; modes C P B S N; the picked mode's tools only (C: Skip cuts; P: Pan preview, Deselect; B: Blur look, Shape, nudge, Deselect, Reset detector blurs; S/N: Note here); Start/End/Undo/Redo/Delete/⋯ More. More holds ±10 s, speeds, picture zoom, Full screen, Cut darkness, Blur look. Pan (P) marks: tap 1 = edge dot, tap 2 on the same frame away from it = arrow (pts dot gets dir u/d/l/r); later dots glide and keep the last arrow. Pans keep the black bars (Ed): crop inside the picture only, then zoom, then pan. The picture area is found per file (RV.pictureArea from brightest rows/cols; the page learns it from a 16-frame scan and from the video being watched). One window size per pan, RV.panSize(m, area) (tightest edge, zoom at most 4x); each moment RV.panCrop(RV.panEdge(m,t), size, area) slides it to touch the edge, centred on the dot, inside the picture; it is scaled back into the picture area. The full v10 movie has even bars (138/136 px at 1080p); the K3/K4 preview clips are off-centre (about 16 top, 90 bottom at 720p). Paused in P mode the page shows the edge, arrow and dashed box; playing (or another mode) it shows the zoomed view with blurs (Pan preview on/off, localStorage mk_panpv). The Plan 2 draft and the final render must crop the same way.
- Final review fixes (2026-12-15, branch pushed as movie-editor-core): detector blurs Ed deleted stay deleted in auto_blur renders (tools/blur_rules.py skip_own_tracking; deploy blur_rules.py next to auto_blur.py). Mark/style saves must be same-site JSON (server same_site_error), bodies capped (16 MB marks, negative/oversize refused), files written atomically, style values cleaned (blur_rules.clean_style, also used by auto_blur). The page escapes mark labels and clip names, saves nothing until a clip's marks have loaded, and retries a failed save every 3 s (not after a 4xx). Saves now carry v:2; a marks file with marks but no v and no auto_loaded counts as old-tool and does not get detector blurs by itself (Reset detector blurs adds them). Undo refuses while a note box is open; Undo after the detector load steps back over it. Play this blur needs End first. Blur look edits find the blur by start+end+first keyframe and are stored against the SAVED default. No job depends on the Blur lab or /lab.
- Detector blurs by default (Ed 2026-12-15): first time a clip is opened, its detector blurs (marks/auto_K3|K4.json) are added by themselves and the marks file gets auto_loaded:true, so deleted ones stay deleted (RV.autoFirstOpen). The old Load auto blurs button is now Reset detector blurs (asks first; puts them back as they first came).
- Note box opens by itself only after S and N (Ed's choice); other marks get a note from the Note button in the marks list.
- Backup of the old tool, marks, unit and tailscale serve config: /portainer/Files/AppData/Config/hal9000-ops/backups/marker-tool-before-movie-editor-20261215/ (undo: copy marker/ back over work/tools/marker, `tailscale serve --bg --https=8797 http://192.168.1.111:8797`, restart marker-tool).
- Later plans: 2 job runner + headless passes + low-res drafts (out/drafts), 3 Approve & render, 4 music changer (optional, off by default), 5 Halloween migration. Then YouTube editor, then slideshow tool.

## Done: base container
- Container `video-editor` BUILT and RUNNING on hal9000 (OMV Compose entry "video-editor", uuid c4d22189-a966-40bb-bfec-a795321791b8, file /Compose/video-editor/compose.yml).
- Image `video-editor:1` (Debian 13 trixie-slim, 2.4 GB): FFmpeg 7.1, MLT/melt 7.30, Kdenlive (no display), Blender 4.3.2, MoviePy 2.1.2, faster-whisper 1.2.1, auto-editor 31.12.
- Limits: 12 GB RAM cap, 12 CPUs, runs as 1000:100.
- Folders (inside storage/storage): `videos` -> /videos in the container. Drop videos in /srv/mergerfs/storage/storage/videos/in; results appear in .../videos/out. Work files: /portainer/Files/AppData/Config/video-editor/work -> /work. Whisper models: .../video-editor/models -> /models.
- Run anything directly: `sudo docker exec video-editor <command>` via the hal9000 connector.
- Watch-folder job files: put the video in `in` plus `<name>.job.json` like `{"steps": ["cut_silence", {"job": "captions", "model": "small"}, "burn_captions", "thumbnail", {"job": "encode", "height": 1080, "qp": 23}]}`. Results and log go to `out`; originals move to `in/done` or `in/failed`.
- Web runner (LAN only): http://192.168.1.111:8765 (POST / with JSON like {"job":"thumbnail","input":"in/x.mp4"}; GET /status/<id>, /health). Whisper "base" mishears names; use small or medium. Thumbnail default is 5 s in, so clips shorter than 5 s fail unless "at" is set.

## Done: Video Cockpit page (batches 2-12, all installed and tested on the server with made-up clips)
Page: http://192.168.1.111:8766/ and https://hal9000-admin.tailf9328.ts.net:8766/ (tailnet only). Extras card: timeline, output formats, music, insert box, green screen, vertical, fillers, presets, quick preview, skin scan, cut silence (auto-editor), animated title (Blender), subtitles as transcript, caption style and Ask Claude, faces follow, voice-only mute, Kokoro voice-overs (default voice af_heart), record-my-own-voice, Settings, Talk to Claude, MLT rough cut and Kdenlive file. All three engines (ffmpeg, Blender, MLT/Kdenlive) are in use. The Instruction Book doc (slug 5da04772-7487-485b-93f2-db35088af808) is up to date as of the Cockpit batches; it does NOT yet mention the n8n workflow.

## Done: n8n workflow (2026-12-08)
- Workflow "Video editor job" (id videojob1) in n8n at http://192.168.1.111:5678, imported, published and tested on the server. A copy is in this repo: n8n/video-editor-job.workflow.json.
- POST http://192.168.1.111:5678/webhook/video-job with the same JSON the runner takes (job, input, and options). It starts the job on the runner, checks every 15 s, and returns the final {"state","log"} when done. Tested with a thumbnail job on a made-up clip: returned state "done".

## Ed still needs to test (on his phone, later)
1. Settings: pick a voice, Hear this voice, change speed, reload and confirm it stuck.
2. Voice-over: type text, Hear it, Add to the video here, render, listen for the voice at the right spot with the video sound dipping.
3. Record my own voice: use the https address (mic is blocked on the plain 192.168 address); allow the mic, record, play back, add, render.
4. Talk to Claude: tap Talk (browser must support listening), Send to Claude, then tell Claude "check my requests"; confirm the answer shows and reads aloud.
5. Rough cut and Kdenlive file (MLT): try both on a real video with a transcript. The .mlt points at container paths (/videos/in/...), so Kdenlive on another computer needs the path fixed.
6. Real-video checks (only tested on made-up clips so far): skin scan, face-follow vertical, word-highlight captions, Blender title, voice-only mute.

## Open
- AI thumbnail through the server browser, only when Ed asks (request flow in library/requests).
- If Ed asks Claude to answer saved requests: read library/asks/*.json on the server, write the answer into "answer", set status "done". (Checked 2026-12-08: none waiting.)
- Code copy is in this repo (cockpit/, docker/) as of 2026-12-08. It is a snapshot: re-copy after future changes only if Ed asks.
- Optional: add the n8n workflow to the Instruction Book doc. Image base tag not pinned by digest (only matters if the image is rebuilt).

## Undo
- n8n workflow: `sudo docker exec n8n n8n delete:workflow --id=videojob1`
- Cockpit add-ons: each has a backup in /portainer/Files/AppData/Config/video-editor/work. Batch N (2-7, 9, 12): `sudo sh -c 'W=/portainer/Files/AppData/Config/video-editor/work; cp $W/bak-before-fxN/* $W/ && rm -f $W/fxN.js && docker restart video-editor'`. Batch 4 also removes title_blender.py and cockpit/title_blender.py; batch 8 restores only fx.py and fx.js; record-voice and Settings use bak-before-fx11 and bak-before-fx9/fx9.js.set.
- Kokoro voice: `sudo rm -rf /portainer/Files/AppData/Config/video-editor/work/pylibs_tts /portainer/Files/AppData/Config/video-editor/work/models`
- Stop and remove container: `sudo docker compose -f /Compose/video-editor/compose.yml down`
- Remove OMV entry: `sudo omv-rpc -u admin Compose deleteFile '{"uuid":"c4d22189-a966-40bb-bfec-a795321791b8"}'`
- Remove image: `sudo docker rmi video-editor:1`
- Remove work/models folders: `sudo rm -rf /portainer/Files/AppData/Config/video-editor`
- Only remove in/out if empty: `sudo rmdir /srv/mergerfs/storage/storage/videos/in /srv/mergerfs/storage/storage/videos/out`

## Notes
- Code changes need `sudo docker restart video-editor`. Keep commands under about 3,500 characters. Uploads land in /portainer/Files/AppData/Config/hal9000-ops/tmp/cockpit/.
- Honest limits: skin scan is a guide only; voice-only mute is rough; faces only front-facing; Blender titles are big files; subtitle word timing is approximate.
