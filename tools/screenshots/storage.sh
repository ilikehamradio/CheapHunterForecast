#!/usr/bin/env bash
# Screenshots of the Raspberry Pi storage features (settings-storage*, settings-sftp-*, settings-sdcard,
# import-*, setup-storage), from made-up data: storage.cjs. Same tools as shoot.sh (Playwright in $SHOTS_TOOLS,
# ImageMagick). Talks only to its own local demo servers. Pretends to be a Raspberry Pi with an exFAT drive named
# CHFPHOTOS through a fake /proc tree (CHF_HOST_ROOT); the "SD card" is a folder of made-up files fed to the real
# SD-card helper in its demo mode (folders as cards). No real device, card, drive or account is touched.
#   tools/screenshots/storage.sh [OUT_DIR]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(realpath -m "${1:-$ROOT/docs/images}")
TOOLS=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}
PY=${PYTHON:-$ROOT/.venv/bin/python}
PORT=${SHOTS_STORAGE_PORT:-8769}
SETUP_PORT=${SHOTS_STORAGE_SETUP_PORT:-8770}
SFTP_PORT_LOCAL=${SHOTS_STORAGE_SFTP_PORT:-8771}
export PLAYWRIGHT_BROWSERS_PATH="$TOOLS/browsers"
[[ -d $TOOLS/node_modules/playwright ]] || { echo "run tools/screenshots/shoot.sh once first (installs Playwright)" >&2; exit 1; }
command -v magick >/dev/null || { echo "needs ImageMagick 7 (magick)" >&2; exit 1; }
for p in "$PORT" "$SETUP_PORT"; do
    ! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$p/" || { echo "port $p is already in use" >&2; exit 1; }
done
WORK=$(mktemp -d "${TMPDIR:-/tmp}/chf-storage-shots.XXXXXX")
PIDS=""
cleanup() { for p in $PIDS; do kill "$p" 2>/dev/null || true; wait "$p" 2>/dev/null || true; done; rm -rf "$WORK"; }
trap cleanup EXIT

"$PY" "$ROOT/tools/demo_db.py" "$WORK/data" --fake --lat 33.30 --lon -108.45 --tz America/Denver 2>&1 | tail -1
# a pretend Raspberry Pi whose drive is mounted at $WORK/drive
mkdir -p "$WORK/host/proc/device-tree" "$WORK/host/proc/self" "$WORK/drive/CheapHunter" "$WORK/cards" "$WORK/run"
printf 'Raspberry Pi 5 Model B Rev 1.0\0' > "$WORK/host/proc/device-tree/model"
# (the setup server's $WORK/nodrive: a plain volume on the Pi's own disk, so no "not on a lasting volume" note)
printf '22 1 0:21 / / rw,relatime - overlay overlay rw\n41 22 8:1 / %s rw,noatime - exfat /dev/sda1 rw,uid=1000,gid=1000\n42 22 179:2 /var/lib/docker/volumes/cheaphunter-internal-storage/_data %s rw,relatime - ext4 /dev/mmcblk0p2 rw\n' \
    "$WORK/drive" "$WORK/nodrive" > "$WORK/host/proc/self/mountinfo"
mv "$WORK/data/photos" "$WORK/drive/CheapHunter/photos"
mkdir -p "$WORK/setup-data"

export CHF_HOST_ROOT="$WORK/host" CHF_DRIVE_DIR="$WORK/drive" DRIVE_LABEL=CHFPHOTOS CHF_SDCARD_SOCKET="$WORK/run/sd.sock" \
    SFTP_LISTEN_PORT="$SFTP_PORT_LOCAL" SFTP_PORT=2222 HOME="$WORK" RCLONE_CONFIG="$WORK/none.conf" \
    WEATHER_ENABLED=false LAT=33.30 LON=-108.45 TZ=America/Denver PYTHONPATH="$ROOT/src" CHF_DEMO_SLOW=4
DATA_DIR="$WORK/data" MODELS_DIR="$WORK/models" PHOTO_SOURCE="local:$WORK/drive/CheapHunter/photos" \
    PUBLIC_URL=https://forecast.example.com API_TOKEN=demo-admin-token-not-a-real-secret \
    "$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$PORT" >"$WORK/server.log" 2>&1 &
PIDS="$PIDS $!"
"$PY" -m chforecast.cli sdcard-helper --demo-cards "$WORK/cards" >"$WORK/helper.log" 2>&1 &
PIDS="$PIDS $!"
# an unclaimed server on the same pretend Pi, without a drive, for the setup wizard's storage step
env -u API_TOKEN -u NEW_PAGES CHF_DRIVE_DIR="$WORK/nodrive" CHF_SDCARD_SOCKET="$WORK/run/none.sock" DATA_DIR="$WORK/setup-data" \
    MODELS_DIR="$WORK/setup-models" SFTP_LISTEN_PORT=0 \
    "$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$SETUP_PORT" >"$WORK/setup.log" 2>&1 &
PIDS="$PIDS $!"
for p in "$PORT" "$SETUP_PORT"; do
    for _ in $(seq 1 120); do curl -fs "http://127.0.0.1:$p/api/v1/health" >/dev/null && break; sleep 0.5; done
done
for _ in $(seq 1 60); do [[ -s $WORK/setup-data/setup_code ]] && break; sleep 0.5; done

mkdir -p "$WORK/png" "$OUT"
NODE_PATH="$TOOLS/node_modules" node "$ROOT/tools/screenshots/storage.cjs" "http://127.0.0.1:$PORT" \
    demo-admin-token-not-a-real-secret "$WORK/png" "$WORK" "http://127.0.0.1:$SETUP_PORT" "$(cat "$WORK/setup-data/setup_code")"
for f in "$WORK"/png/*.png; do
    magick "$f" -resize "780x>" -strip -quality 80 -define webp:method=6 "$OUT/$(basename "$f" .png).webp"
    printf '  %-34s %s\n' "$(basename "$f" .png).webp" "$(du -h "$OUT/$(basename "$f" .png).webp" | cut -f1)"
done
