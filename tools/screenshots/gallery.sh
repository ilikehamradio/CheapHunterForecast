#!/usr/bin/env bash
# Screenshots of the Gallery (web-gallery*.webp) from made-up data: demo_db.py --fake with the photos of demo-photos/, and
# gallery.cjs. Same tools as shoot.sh (Playwright in $SHOTS_TOOLS, ImageMagick); talks only to its own local demo server.
#   tools/screenshots/gallery.sh [OUT_DIR]
# ALL=DIR: also every state (phone and desktop, light and dark) as PNG into DIR, named server-*.png.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(realpath -m "${1:-$ROOT/docs/images}")
TOOLS=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}
PY=${PYTHON:-$ROOT/.venv/bin/python}
PORT=${SHOTS_GALLERY_PORT:-8772}
export PLAYWRIGHT_BROWSERS_PATH="$TOOLS/browsers"
[[ -d $TOOLS/node_modules/playwright ]] || { echo "run tools/screenshots/shoot.sh once first (installs Playwright)" >&2; exit 1; }
command -v magick >/dev/null || { echo "needs ImageMagick 7 (magick)" >&2; exit 1; }
! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/" || { echo "port $PORT is already in use: set SHOTS_GALLERY_PORT to a free port" >&2; exit 1; }
WORK=$(mktemp -d "${TMPDIR:-/tmp}/chf-gallery-shots.XXXXXX")
SERVER=""
cleanup() { [[ -n $SERVER ]] && kill "$SERVER" 2>/dev/null; wait 2>/dev/null; rm -rf "$WORK"; }
trap cleanup EXIT
"$PY" "$ROOT/tools/demo_db.py" "$WORK/data" --fake --lat 33.30 --lon -108.45 --tz America/Denver --photos "$ROOT/tools/screenshots/demo-photos" >/dev/null
( cd "$WORK"; exec env DATA_DIR="$WORK/data" MODELS_DIR="$WORK/models" PHOTO_SOURCE="local:$WORK/data/photos" THUMB_WARMUP=false WEATHER_ENABLED=false \
    LAT=33.30 LON=-108.45 TZ=America/Denver API_TOKEN=demo-admin-token-not-real HOME="$WORK" RCLONE_CONFIG="$WORK/none.conf" PYTHONPATH="$ROOT/src" \
    "$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$PORT" ) >"$WORK/server.log" 2>&1 &
SERVER=$!
for _ in $(seq 1 120); do curl -fs "http://127.0.0.1:$PORT/api/v1/health" >/dev/null && break; sleep 0.5; done
mkdir -p "$WORK/png" "$OUT"
NODE_PATH="$TOOLS/node_modules" node "$ROOT/tools/screenshots/gallery.cjs" "http://127.0.0.1:$PORT" demo-admin-token-not-real "$WORK/png" ${ALL:+"$(realpath -m "$ALL")"}
for f in "$WORK"/png/*.png; do
    magick "$f" -resize "1280x>" -strip -quality 80 -define webp:method=6 "$OUT/$(basename "$f" .png).webp"
    echo "  $(basename "$f" .png).webp"
done
