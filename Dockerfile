# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv
FROM mwader/static-ffmpeg:9.1-1 AS ffmpeg
FROM denoland/deno:bin-2.9.10 AS deno

# The panel is the same for every platform, so it is built on that of the builder. Nothing of Node
# gets into the image.
FROM --platform=$BUILDPLATFORM node:26.13.1-trixie-slim AS panel
WORKDIR /app/panel
COPY panel/package.json panel/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --ignore-scripts --no-audit --no-fund
COPY panel ./
RUN npm run build

FROM python:3.14.11-slim-trixie AS build
COPY --from=uv /uv /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=0
WORKDIR /app
# The packages change less often than our code, so they get a layer of their own.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project
COPY eca_bot eca_bot
COPY --from=panel /app/eca_bot/web/static eca_bot/web/static
# Without --refresh-package the cache would give an older build of our own package.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --refresh-package eca-bot

FROM python:3.14.11-slim-trixie
LABEL org.opencontainers.image.source=https://github.com/SeferCinar/ECA_BOT
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libopus0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home app \
    && install --directory --owner=app --group=app /app/data
COPY --from=ffmpeg /ffmpeg /usr/local/bin/
COPY --from=deno /deno /usr/local/bin/
COPY --from=build /app/.venv /app/.venv
# FFmpeg checks certificates since version 9. The static one was built for another system, so it
# is told where they are.
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
WORKDIR /app
USER app
# A new volume takes its owner from the folder in the image.
VOLUME /app/data
EXPOSE 8080
# Tells that the process answers, not that Discord is connected: Traefik hides an unhealthy
# container, and with it the panel that shows what is wrong.
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s --start-interval=5s --retries=3 \
    CMD ["python", "-c", "import http.client, os, sys; c = http.client.HTTPConnection('127.0.0.1', int(os.environ.get('PORT') or 8080), timeout=4); c.request('GET', '/health'); sys.exit(c.getresponse().status != 200)"]
CMD ["python", "-m", "eca_bot"]
