# video-editor

Ed's home video editor, running as the `video-editor` Docker container on hal9000 (OpenMediaVault).

- Tools inside: FFmpeg 7.1, MLT/melt, Kdenlive (no display), Blender 4.3, MoviePy, faster-whisper, auto-editor, Kokoro voices.
- Video Cockpit page: http://192.168.1.111:8766/ (LAN) and the tailnet https address on port 8766.
- Job runner API: http://192.168.1.111:8765 (POST a job, GET /status/<id>).
- Watch folder: drop a video plus `<name>.job.json` into `videos/in`; results land in `videos/out`.
- n8n: `n8n/video-editor-job.workflow.json` is a webhook workflow that sends a job to the runner and returns the result.

The code itself (Cockpit, runner, Blender and Whisper scripts) lives on the server at `/portainer/Files/AppData/Config/video-editor/work` and is NOT copied here yet. See `handoff.md` for the full state, test list and undo commands.

## Import the n8n workflow

```
sudo docker cp n8n/video-editor-job.workflow.json n8n:/tmp/wf.json
sudo docker exec n8n n8n import:workflow --input=/tmp/wf.json
sudo docker exec n8n n8n publish:workflow --id=videojob1
sudo docker restart n8n
```
