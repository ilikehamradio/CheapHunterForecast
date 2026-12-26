#!/usr/bin/env bash
# Screenshots of the Teach page (web-teach-*.webp), and of the Photos section (its bucks, its less common visitors) and the photo viewer
# (web-bucks, web-photos, web-lightbox) and Wrong animal? (web-fix-animal*), from made-up data: teach_demo.py + teach.cjs. Same tools as
# shoot.sh (Playwright in $SHOTS_TOOLS, ImageMagick); talks only to its own local demo server.
#   tools/screenshots/teach.sh [OUT_DIR]
# DRAWN=1: the Wrong animal? pictures (web-fix-animal*) and only those, with drawn animals instead of photos.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(realpath -m "${1:-$ROOT/docs/images}")
TOOLS=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}
PY=${PYTHON:-$ROOT/.venv/bin/python}
PORT=${SHOTS_TEACH_PORT:-8767}
export PLAYWRIGHT_BROWSERS_PATH="$TOOLS/browsers"
[[ -d $TOOLS/node_modules/playwright ]] || { echo "run tools/screenshots/shoot.sh once first (installs Playwright)" >&2; exit 1; }
command -v magick >/dev/null || { echo "needs ImageMagick 7 (magick)" >&2; exit 1; }
! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$PORT/" || { echo "port $PORT is already in use: set SHOTS_TEACH_PORT to a free port" >&2; exit 1; }
WORK=$(mktemp -d "${TMPDIR:-/tmp}/chf-teach-shots.XXXXXX")
SERVER=""
cleanup() { [[ -n $SERVER ]] && kill "$SERVER" 2>/dev/null; wait 2>/dev/null; rm -rf "$WORK"; }
trap cleanup EXIT
"$PY" "$ROOT/tools/screenshots/teach_demo.py" "$WORK/data" --port "$PORT" ${DRAWN:+--drawn} >"$WORK/server.log" 2>&1 &
SERVER=$!
for _ in $(seq 1 120); do curl -fs "http://127.0.0.1:$PORT/api/v1/health" >/dev/null && break; sleep 0.5; done
mkdir -p "$WORK/png" "$OUT"
NODE_PATH="$TOOLS/node_modules" node "$ROOT/tools/screenshots/teach.cjs" "http://127.0.0.1:$PORT" \
    demo-admin-token-not-real "$WORK/png" "$WORK/profile"
for f in "$WORK"/png/*.png; do
    case $(basename "$f") in web-fix-animal*) [[ -n ${DRAWN:-} ]] || continue ;; *) [[ -z ${DRAWN:-} ]] || continue ;; esac
    case $(basename "$f") in web-teach-*) w=780 ;; *) w=1280 ;; esac   # phone shots, or desktop ones
    magick "$f" -resize "${w}x>" -strip -quality 80 -define webp:method=6 "$OUT/$(basename "$f" .png).webp"
    echo "  $(basename "$f" .png).webp"
done
