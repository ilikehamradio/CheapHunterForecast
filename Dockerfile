# syntax=docker/dockerfile:1
# CheapHunter Forecast: API, poller and worker in one container. Multi-arch (amd64, arm64):
#   docker buildx build --platform linux/amd64,linux/arm64 -t ghcr.io/ilikehamradio/cheaphunter-forecast:dev .
# Releases are built and pushed by .github/workflows/image.yml. For a local build: compose.dev.yml.

# The new pages (/next/, src/chforecast/nextui.py) are the CheapHunter app's server-shell build, made here from one
# exact app commit: APP_COMMIT is the pin, changed only on purpose. BuildKit fetches that commit from the app's
# public repository (GPL-3.0-or-later). To build from an app checkout on this machine instead (a commit that isn't
# published yet):
#   docker buildx build --build-context appsrc=../CheapHunter \
#     --build-arg APP_COMMIT=$(git -C ../CheapHunter rev-parse HEAD) .
# Node is used in this stage only; nothing of it, and no node_modules, is in the final image.
ARG APP_REPO=https://github.com/ilikehamradio/CheapHunter.git
ARG APP_COMMIT=b7b205cddd91cf093db68b5043a66443f3159823

FROM scratch AS appsrc
ARG APP_REPO
ARG APP_COMMIT
ADD ${APP_REPO}#${APP_COMMIT} /

FROM --platform=$BUILDPLATFORM node:24-bookworm-slim AS pages
ARG APP_COMMIT
WORKDIR /app
COPY --from=appsrc / /app
# npm ci: exactly the versions in the app's package-lock.json. build:server fails by itself if any map, land, parcel,
# contacts or SQLite code, or a third-party host, got into the pages (the app's scripts/build/checkServerBundle.mjs).
RUN npm ci --no-audit --no-fund \
 && npm run build:server \
 && rm -f dist-server/.modules \
 && printf '%s\n' "$APP_COMMIT" > dist-server/.app-commit

FROM python:3.12-slim-bookworm

# Also set by the release workflow; source links the ghcr.io package to the repo.
LABEL org.opencontainers.image.title="CheapHunter Forecast" \
      org.opencontainers.image.description="Self-hosted trail-camera analysis and hunting forecast server for CheapHunter" \
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/ilikehamradio/CheapHunterForecast"

ARG RCLONE_VERSION=v1.76.1
ARG TARGETARCH

# tesseract: temperature-bar OCR. rclone: cloud photo sources (the Debian package is too old, so use the release).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr ca-certificates curl unzip \
 && arch="${TARGETARCH:-$(dpkg --print-architecture)}" \
 && curl -fsSLo /tmp/rclone.zip "https://downloads.rclone.org/${RCLONE_VERSION}/rclone-${RCLONE_VERSION}-linux-${arch}.zip" \
 && unzip -j /tmp/rclone.zip '*/rclone' -d /usr/local/bin \
 && chmod 755 /usr/local/bin/rclone \
 && rm /tmp/rclone.zip \
 && apt-get purge -y curl unzip && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
# The dependencies first, from pyproject.toml alone: a change to the server's own code reuses this layer instead of
# installing every package again. Then the server itself, without touching them; its source folder isn't kept (the
# package is in site-packages).
COPY pyproject.toml README.md LICENSE ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/deps.txt \
 && pip install --no-cache-dir -r /tmp/deps.txt && rm -rf /root/.cache /tmp/deps.txt
COPY src ./src
# the new pages, packaged with the server (pyproject's artifacts); /api/v1/health names their app commit (ui_build)
COPY --from=pages /app/dist-server ./src/chforecast/webui
RUN pip install --no-cache-dir --no-deps . && rm -rf /root/.cache /app/src

# /run/chf: the socket shared with the sdcard add-on (a named volume starts as a copy of this folder);
# /var/lib/chforecast: the add-on's card device nodes and read-only mount points. Both sticky, like /tmp, so the
# add-on can use them as any PUID without needing CAP_CHOWN. /drive: photo storage (docker-compose.yml).
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod 755 /usr/local/bin/entrypoint.sh \
 && mkdir -p /run/chf /var/lib/chforecast /drive \
 && chmod 1777 /run/chf /var/lib/chforecast

# LISTEN_PORT: the port inside the container (80). The server runs as PUID, not root: Docker lets any user listen on
# low ports in a container (net.ipv4.ip_unprivileged_port_start=0, also set in docker-compose.yml).
# SFTP_LISTEN_PORT: the SFTP inbox inside the container (off until turned on in Settings).
ENV DATA_DIR=/data PHOTO_SOURCE=local:/photos PUID=1000 PGID=1000 PYTHONUNBUFFERED=1 LISTEN_PORT=80 ORT_DISABLE_TELEMETRY=1 \
    SFTP_LISTEN_PORT=2222
# /drive is a volume too, so photos kept on the server (uploads, SFTP inbox, SD cards) are never in the container's
# own layer, which an update throws away. A stack without a /drive line then gets an anonymous volume: `docker compose
# up` keeps it, but Portainer's "Update the stack", removing the stack or `docker run` again start an empty one, so
# every guide names it (`- photos:/drive`), and the server warns about both cases (storage.keeping).
VOLUME ["/data", "/drive"]
EXPOSE 80 2222

HEALTHCHECK --interval=1m --timeout=5s --start-period=30s \
  CMD python -c "import os,urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('LISTEN_PORT', '80'), timeout=4).status == 200 else 1)"

ENTRYPOINT ["entrypoint.sh"]
CMD ["chforecast", "serve", "--host", "0.0.0.0"]
