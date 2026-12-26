import subprocess, sys
import numpy as np
from faster_whisper import WhisperModel
src, out, model = sys.argv[1], sys.argv[2], sys.argv[3]
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", src, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"], capture_output=True, check=True).stdout
audio = np.frombuffer(raw, dtype=np.float32)
m = WhisperModel(model, device="cpu", compute_type="int8", download_root="/models")
segs, info = m.transcribe(audio, vad_filter=True)
def ts(t):
    h, r = divmod(int(t * 1000), 3600000)
    mi, r = divmod(r, 60000)
    s, ms = divmod(r, 1000)
    return f"{h:02}:{mi:02}:{s:02},{ms:03}"
with open(out, "w") as f:
    for i, s in enumerate(segs, 1):
        f.write(f"{i}\n{ts(s.start)} --> {ts(s.end)}\n{s.text.strip()}\n\n")
print("done", info.language)
