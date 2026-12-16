# video-editor

Ed's home video editor, running as the `video-editor` Docker container on hal9000 (OpenMediaVault).

- Tools inside: FFmpeg 7.1, MLT/melt, Kdenlive (no display), Blender 4.3, MoviePy, faster-whisper, auto-editor, Kokoro voices.
- Video Cockpit page: http://192.168.1.111:8766/ (LAN) and the tailnet https address on port 8766.
- Job runner API: http://192.168.1.111:8765 (POST a job, GET /status/<id>).
- Watch folder: drop a video plus `<name>.job.json` into `videos/in`; results land in `videos/out`.
- n8n: `n8n/video-editor-job.workflow.json` is a webhook workflow that sends a job to the runner and returns the result.

## Layout

- `cockpit/`: the code that runs inside the container (Cockpit page and server, runner, Blender title and Whisper scripts). On the server this is `/portainer/Files/AppData/Config/video-editor/work` (mounted as `/work`).
- `tools/`: helper scripts that run inside the container (on the server `/work/tools`): `audio_measure.py` (tempo, key, loudness of a track), `music_match.py` (match replacement music to original-film music blocks, uses audio_measure), `music_preview.py` (short A/B preview clips with replacement music), `openverse.py` (free CC0 audio/image search), `nude_scan.py` (NudeNet frame scan, reports times only), `match.py` (match shots between two versions of a film by picture), `auto_blur.py` (detector + CSRT tracker blur; reads the mark tool's marks; needs `pylibs_contrib`), `blur_apply.py` (tracked blur preview), and `marker/` (the cut/pan/blur mark tool PWA: `server.py` serves port 8797, marks are saved to `work/marks/*.json`, B mode draws blur shapes, D is delete-blur mode, detector blurs load by themselves the first time a clip is opened (Reset detector blurs puts them back), Blur look panel for the blur effect; runs as systemd `marker-tool.service` (copy in `marker/marker-tool.service`) behind `tailscale serve --https=8797`, tailscale serve points to http://127.0.0.1:8797; projects live in `work/projects/<slug>/`, Start job requests in `work/projects/queue/`). Paths inside are server paths (`/work`, `/videos`); one heavy job at a time, run with `nice -n 19`. Not included: the `venv`, `pylibs`, `pylibs_contrib`, `alass` and `mkvtoolnix` installs, and the generated `.json`/`.srt` results.
- `tools/jobrun/`: the movie editor's job runner (systemd `job-runner.service`, unit file in the same folder). Runs queued Start job / Send notes / Approve & render requests from `work/projects/queue/` one at a time: guides, subtitles, scene scans, Claude review, Whisper word times, marks, low-res draft (`videos/out/drafts`), mute and picture checks, report; the render job runs `tools/render_final.py` in the container (never overwrites: `<title> - Clean.mp4`, `Clean 2`…) then file, mute, join and picture checks with one fix re-render. Each step's output is saved under `work/projects/<slug>/runs/`, so a stopped job resumes where it stopped. Tests: `cd tools/jobrun && python3 -m unittest discover -s tests`.
- `docker/Dockerfile`: how the `video-editor:1` image is built. `docker/compose.yml`: the OMV Compose entry.
- `n8n/`: the webhook workflow.
- `handoff.md`: full state, test list and undo commands.

Live location of the work folder is `/srv/mergerfs/storage/storage/videos/library/editor/work` (see `docker/compose.yml`).

Not in this repo on purpose: `pylibs_tts/` (a `pip install --target` folder for the Kokoro voice-over: kokoro-onnx, onnxruntime, numpy, soundfile, phonemizer; `fx.py` adds it to the path), one-off edit working folders (`en/`, `ext/`, `ext2/`, `tools/`, `finds/`), the icon PNG files on the server are newer than the ones here, `hal-video-icon.png`, `notify.json` (email password), `subs.json`, whisper and voice models, backups (`bak-before-fx*`).

To restore on the server, copy `cockpit/` into the work folder and run `sudo docker restart video-editor`.

## Import the n8n workflow

```
sudo docker cp n8n/video-editor-job.workflow.json n8n:/tmp/wf.json
sudo docker exec n8n n8n import:workflow --input=/tmp/wf.json
sudo docker exec n8n n8n publish:workflow --id=videojob1
sudo docker restart n8n
```

## Installing this for someone else (own accounts, own names)
Built for one owner's server. The repo holds no secrets. For a new owner:
- Replace the original owner's hostnames and LAN address (`docker/compose.yml`, `cockpit/`) with your own server name and your own Tailscale machine name (create your own Tailscale account and auth key; type the key on the server only).
- **No paid accounts are required** for the editor itself (FFmpeg, Blender, Whisper and Kokoro run locally). Optional: a Tailscale account if you want the Cockpit page reachable from your phone, and your own n8n instance for the webhook workflow.
- Use the ops connector (`hal9000-ops-connector`, see its `INSTALL_WITH_CLAUDE.md`) if you want Claude to install and run it with phone approval.
