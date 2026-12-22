#!/usr/bin/env bash
# Screenshots of the "tidy the top" offer in Folders & cameras (tidy.cjs, tidy_demo.cjs), from made-up data only.
#   tools/screenshots/tidy.sh OUT_DIR
# Builds a throwaway demo database, starts the server on 127.0.0.1 (SHOTS_TIDY_PORT, default 8951) with fake
# settings, drives a headless Chromium that may only reach it, and stops everything again. The storages, the
# loose photos and the move are answered inside the browser: nothing is listed, written or moved.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(realpath -m "${1:?usage: tidy.sh OUT_DIR}")
TOOLS=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}
PY=${PYTHON:-$ROOT/.venv/bin/python}
PORT=${SHOTS_TIDY_PORT:-8951}
export PLAYWRIGHT_BROWSERS_PATH="$TOOLS/browsers"
[[ -d $TOOLS/node_modules/playwright ]] || { echo "run tools/screenshots/shoot.sh once first (installs Playwright)" >&2; exit 1; }
! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/" || { echo "port $PORT is already in use" >&2; exit 1; }
WORK=$(mktemp -d "${TMPDIR:-/tmp}/chf-tidy-shots.XXXXXX")
PID=""
cleanup() { [[ -z $PID ]] || { kill "$PID" 2>/dev/null || true; wait "$PID" 2>/dev/null || true; }; rm -rf "$WORK"; }
trap cleanup EXIT
mkdir -p "$OUT"
"$PY" "$ROOT/tools/demo_db.py" "$WORK/data" --fake --lat 33.30 --lon -108.45 --tz America/Denver 2>&1 | tail -1
export DATA_DIR="$WORK/data" MODELS_DIR="$WORK/models" PHOTO_SOURCE="local:$WORK/data/photos" THUMB_WARMUP_MB_S=0 \
    WEATHER_ENABLED=false LAT=33.30 LON=-108.45 TZ=America/Denver PUBLIC_URL=https://forecast.example.com \
    API_TOKEN=demo-admin-token-not-a-real-secret HOME="$WORK" RCLONE_CONFIG="$WORK/none.conf" PYTHONPATH="$ROOT/src"
# the server's own words for the warning and the read-only case
TIDY_WARNING=$("$PY" -c 'import json; from chforecast import uploads; print(json.dumps(uploads.warning_for("your NAS (SMB), nas.example.lan · folder trailcam")))')
TIDY_READONLY=$("$PY" -c 'from chforecast import tidy, uploads; print(tidy._read_only_words(uploads.Target(None, problem=uploads.READ_ONLY_SIGNIN.format(label="Google Drive"))))')
export TIDY_WARNING TIDY_READONLY
"$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$PORT" >"$WORK/server.log" 2>&1 &
PID=$!
for _ in $(seq 60); do curl -fs "http://127.0.0.1:$PORT/api/v1/health" >/dev/null 2>&1 && break; sleep 0.5; done
curl -fs "http://127.0.0.1:$PORT/api/v1/health" >/dev/null || { cat "$WORK/server.log" >&2; exit 1; }
NODE_PATH="$TOOLS/node_modules" node "$ROOT/tools/screenshots/tidy.cjs" "http://127.0.0.1:$PORT" "$API_TOKEN" "$OUT"
ls "$OUT"/tidy-*.png | wc -l
