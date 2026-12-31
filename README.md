# video-editor

A home video editor for an OpenMediaVault server: clean versions of movies (cuts, voice-only swear mutes, blurs, pans) and YouTube edits (transcript, cuts, pictures, clips, music, captions), made by Claude and checked by the owner from a phone or laptop.

**Installing it on your own server: [INSTALL_WITH_CLAUDE.md](INSTALL_WITH_CLAUDE.md)** (written so Claude can do the work; not yet tried on a second server). **Already have it? [Update it](INSTALL_WITH_CLAUDE.md#11-updating-and-removing)**, your settings and projects stay.

It was built for one person, "Ed" in comments and some page texts. No paid account is needed for the editing itself (FFmpeg, Blender, Whisper and Kokoro run on the server); the judgment steps use your own Claude Code login.

## What is in it

| Page or service | Port | What it does |
|---|---|---|
| Video Cockpit (in the container) | 8766 | upload, trim, captions, titles, green screen, voice-over, B-roll |
| Job API (in the container) | 8765 | `POST` a job, `GET /status/<id>`; also a watch folder: a video plus `<name>.job.json` in `videos/in` |
| Mark tool | 8797 | cut / mute / blur / pan marks on a movie, notes to Claude, Start job, Approve & render |
| Galleries | 8798 | flip-through pictures to judge, and `/watch/<file>`, a player page |
| YouTube editor | 8794 | the start page, the timeline editor and Color Lab |
| Job runner | - | works through the queue, one job at a time, and picks up where it stopped |
| Video connector (optional) | 8795 | an MCP server so a Claude chat can list, start and continue edits |

The Cockpit and the job API have no login: LAN or Tailscale only. The other pages start jobs and take answers only through Tailscale; from the LAN the Mark tool can still save marks and the galleries can be looked at.

**Movies.** A job reads content guides and subtitles, scans the film with two detectors, lets Claude review what they found, finds each swear word's exact time, and makes a small draft with marks. You correct the marks or write notes; "Approve & render" makes `<title> - Clean.mp4` (never overwriting) and checks every join, mute and blur in the new file.

**Voice-only mutes.** With the optional voice splitter a swear mute takes out only the voices; music and effects keep playing. Without it the moment is silent.

**YouTube editor.** Pick a recording on the start page (options, presets, teleprompter script). Claude makes the transcript, trims, cleans up and places media; then you work on the timeline: move and resize boxes and text, insert pictures, clips, music and effects, and play the edit live.
- **Media picker:** browse and search your library with thumbnails, upload, or get free media (Openverse, Wikimedia Commons; Pexels and Pixabay with your own keys). Only licences that need no credit; each download keeps a licence note beside it.
- **Process notes:** leave notes on the timeline; Claude changes the edit, answers each note and links it to what it made. It never renders by itself.
- **Quick edit:** one task without the whole process, from the start page or a chat: cut, mute, join, bring to YouTube's level, clean the voices, add a cover.
- **From a chat:** [docs/youtube-chat-howto.md](docs/youtube-chat-howto.md) (`tools/youtube/ytcli.py`).

## Folders

- `cockpit/`: runs in the container; copied into the work folder (`/work`).
- `tools/`: copied to `<work>/tools`.
  - `jobrun/` job runner, `marker/` mark tool, `lanshow/` galleries, `youtube/` YouTube steps and command line, `ytapp/` YouTube editor pages, `videotools/` connector.
  - `editorconf.py` reads this server's settings; `install/` has the unit file filler and the private-details check.
  - Scripts that run in the container: `draft.py`, `render_final.py`, `verify_draft.py`, `word_times.py`, `nude_scan.py`, `scan2.py`, `auto_blur.py`, `blur_apply.py`, `voice_split.py` (in its own container, as is what `split_sound.sh` starts); helpers for music work: `audio_measure.py`, `music_match.py`, `music_preview.py`, `openverse.py`, `match.py` (some hold paths of one old project; edit before use).
  - Helpers used by hand: `gallery/make_gallery.py` (a keep/skip page from a folder of frames), `gallery/blur_box.sh` (pixelate part of a frame), `phone-test/` (open a page at phone size, needs Node), `check.sh` (syntax check for .sh, .py, .json, .yml).
- `skills/`: the editing rules the job runner hands to Claude. Addresses are placeholders.
- `docker/`: the images (`Dockerfile`, optional `Dockerfile.stems`) and `compose.yml`, a template for the OMV Compose plugin.
- `tools/*/*.service.in`: systemd unit templates, filled by `tools/install/render_units.py`.
- `n8n/`: an optional webhook flow that sends a job to the job API and waits for the result. Replace `<your-server-ip>` in it, then:
  ```
  sudo docker cp n8n/video-editor-job.workflow.json n8n:/tmp/wf.json
  sudo docker exec n8n n8n import:workflow --input=/tmp/wf.json
  sudo docker exec n8n n8n publish:workflow --id=videojob1
  sudo docker restart n8n
  ```

Not in the repo: detection, voice and Whisper models, the Python package folders, and everything a job makes. The install guide says where each comes from, or that you must find it yourself.

## Private settings

Nothing private is in the repo.
- **Names, addresses and folders** of a server are in `<work>/editor-site.json` (or the file named by `EDITOR_SITE`): `host`, `extra_hosts`, `lan_ip`, `videos`, `work`, `config`, `tools_config`. `tools/editorconf.py` explains each. Without the file the tools use example names.
- **Secrets** (media keys, the connector's secret path) are files in `<config>/video-editor/secrets/`, typed there by the owner. Claude's login stays in the service user's home.
- `python3 tools/install/check_private.py` fails when a tracked file holds a Tailscale name, a private address, an email address or something that looks like a key.

## Tests

```
python3 -m unittest discover -s tests
cd tools/jobrun && python3 -m unittest discover -s tests
cd tools/lanshow && python3 -m unittest discover -s tests && node --test tests/*.mjs
cd tools/marker && python3 -m unittest discover -s tests && node --test tests/*.mjs
cd tools/youtube/tests && python3 -m unittest discover
cd tools/ytapp && <venv with requirements.txt>/bin/python -W ignore -m unittest discover -s tests
cd tools/videotools && <venv with requirements.txt>/bin/python -m unittest discover -s tests
```
Each line starts in the repo folder. Some tests also need `node`.
