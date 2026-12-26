FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg melt kdenlive blender python3 python3-venv python3-pip intel-media-va-driver vainfo ca-certificates fonts-dejavu && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir moviepy faster-whisper auto-editor
ENV PATH=/opt/venv/bin:$PATH
WORKDIR /work
CMD ["sleep","infinity"]
