# Throwaway image for tools/voicecheck.py; the build context is tools/.
FROM python:3.14-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg libopus0 \
    && rm -rf /var/lib/apt/lists/*
# The version locked in uv.lock.
RUN pip install --no-cache-dir "disnake[voice]==2.12.2"

RUN useradd --create-home app
WORKDIR /app
COPY voicecheck.py .
USER app

ENV PYTHONUNBUFFERED=1
CMD ["python", "voicecheck.py"]
