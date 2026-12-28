#!/usr/bin/env bash
# Re-shoot the documentation screenshots in docs/images/ from made-up demo data. See tools/screenshots/README.md.
#
#   tools/screenshots/shoot.sh [OUT_DIR]          (default: docs/images)
#
# SHOTS_ONLY="setup phone" runs only these parts (web, howto, guest, new, setup, phone), without the layout check.
# The new-pages shots, and the "Open the new pages" links, need the new pages: tools/build_next_ui.sh /path/to/cheapHunter first.
#
# Optional phone shots: CHEAPHUNTER_APP=/path/to/cheapHunter (a checkout with a built web app in dist/, from
# `npm run build:web`) also serves that build locally with `vite preview` and pairs it with the demo server.
#
# Builds a throwaway demo database (tools/demo_db.py --fake) in a temporary folder, starts the server on
# 127.0.0.1 with fake settings, drives a headless Chromium with a fresh profile, converts the shots to WebP and
# stops everything again. Never touches a real archive, a real account or your browser profile.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(realpath -m "${1:-$ROOT/docs/images}")
TOOLS=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}   # Playwright and its Chromium live here, not in the repo
PY=${PYTHON:-$ROOT/.venv/bin/python}
PORT=${SHOTS_PORT:-8765}
WIDTH=${SHOTS_WIDTH:-1280}
QUALITY=${SHOTS_QUALITY:-80}

ONLY=" ${SHOTS_ONLY:-} "
want() { [[ $ONLY == "  " || $ONLY == *" $1 "* ]]; }
[[ -n ${SHOTS_LAYOUT_ONLY:-} || -f $ROOT/src/chforecast/webui/index.html ]] || {
    echo "the new pages aren't built: run tools/build_next_ui.sh /path/to/cheapHunter first" >&2; exit 1; }
command -v node >/dev/null || { echo "needs node and npm" >&2; exit 1; }
command -v magick >/dev/null || { echo "needs ImageMagick 7 (magick) for the WebP conversion" >&2; exit 1; }
[[ -x $PY ]] || { echo "no Python venv at $PY: set PYTHON=/path/to/python (with this repo installed)" >&2; exit 1; }

export PLAYWRIGHT_BROWSERS_PATH="$TOOLS/browsers"
if [[ ! -d $TOOLS/node_modules/playwright ]]; then
    echo "==> Installing Playwright into $TOOLS (once)"
    mkdir -p "$TOOLS"
    (cd "$TOOLS" && npm init -y >/dev/null && npm install --silent playwright)
fi
(cd "$TOOLS" && npx playwright install chromium-headless-shell >/dev/null)

WORK=$(mktemp -d "${TMPDIR:-/tmp}/chf-shots.XXXXXX")
SERVER="" APP=""
APP_PORT=${SHOTS_APP_PORT:-4173}
cleanup() {
    for pid in $APP $SERVER; do
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    done
    rm -rf "$WORK"
}
trap cleanup EXIT

# Refuse a port something else already answers on: the shots would come from that server instead of the demo.
port_free() { ! curl -s -o /dev/null --max-time 2 "http://127.0.0.1:$1/" || { echo "port $1 is already in use: set $2 to a free port" >&2; exit 1; }; }
port_free "$PORT" SHOTS_PORT
port_free "${SHOTS_LAYOUT_PORT:-8768}" SHOTS_LAYOUT_PORT
[[ -n ${SHOTS_LAYOUT_ONLY:-} ]] || port_free "${SHOTS_SETUP_PORT:-8766}" SHOTS_SETUP_PORT
[[ -z ${CHEAPHUNTER_APP:-} ]] || port_free "$APP_PORT" SHOTS_APP_PORT

echo "==> Demo data in $WORK"
# the made-up sightings show the project author's own trail-camera photos (tools/screenshots/demo-photos)
"$PY" "$ROOT/tools/demo_db.py" "$WORK/data" --fake --photos "$ROOT/tools/screenshots/demo-photos" \
    --lat 33.30 --lon -108.45 --tz America/Denver 2>&1 | tail -1

# A few made-up copies of Trail's photos (the same bytes, in a second folder), so the Cameras table shows Delete copies
"$PY" - "$WORK/data" <<'COPIES'
import hashlib, pathlib, shutil, sqlite3, sys
data = pathlib.Path(sys.argv[1])
con = sqlite3.connect(data / "forecast.db")
rows = con.execute("SELECT photo_id, path, camera, ts, cam_time, source_id FROM photos WHERE camera = 'trail' AND status = 'done' ORDER BY ts DESC LIMIT 12").fetchall()
for pid, path, cam, ts, cam_time, sid in rows:
    f = data / "photos" / path
    to = f"{cam}/second card/{f.name}"
    (data / "photos" / to).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(f, data / "photos" / to)
    size, sha = f.stat().st_size, hashlib.sha256(f.read_bytes()).hexdigest()
    con.execute("UPDATE photos SET size = ? WHERE photo_id = ?", (size, pid))
    new = con.execute("INSERT INTO photos (source_id, path, size, status, camera, ts, cam_time, queued_at, processed_at) VALUES (?, ?, ?, 'duplicate', ?, ?, ?, '', '')",
                      (sid, to, size, cam, ts, cam_time)).lastrowid
    con.executemany("INSERT OR REPLACE INTO photo_hashes VALUES (?, ?, ?)", [(pid, size, sha), (new, size, sha)])
con.commit()
COPIES

# Placeholder models so the Server card reads "installed". They only load: every demo photo is already processed,
# so neither ever runs. (onnxruntime's own tiny sample model stands in for both ONNX files.)
SAMPLE=$("$PY" -c 'import onnxruntime, pathlib; print(pathlib.Path(onnxruntime.__file__).parent / "datasets" / "sigmoid.onnx")')
mkdir -p "$WORK/models"
cp "$SAMPLE" "$WORK/models/megadetector.onnx"
cp "$SAMPLE" "$WORK/models/embedder.onnx"
# a placeholder head with the starter's classes, so Settings → Animals in your area lists them
"$PY" -c 'import json, sys; c = json.load(open(sys.argv[1]))["classes"]; print(json.dumps({"classes": c, "coef": [[0]] * len(c), "intercept": [0] * len(c)}))' \
    "$ROOT/src/chforecast/starter_classifier.json" > "$WORK/models/classifier.json"

# Made-up settings only: an example host, a fake admin token, round-number coordinates. No background thumbnails
# (THUMB_WARMUP=false): with the real demo photos they'd take minutes, and their progress would show in the shots.
export DATA_DIR="$WORK/data" MODELS_DIR="$WORK/models" PHOTO_SOURCE="local:$WORK/data/photos" THUMB_WARMUP=false \
    WEATHER_ENABLED=false LAT=33.30 LON=-108.45 TZ=America/Denver \
    PUBLIC_URL=https://forecast.example.com API_TOKEN=demo-admin-token-not-a-real-secret \
    HOME="$WORK" RCLONE_CONFIG="$WORK/none.conf" ALLOWED_ORIGINS="http://127.0.0.1:$APP_PORT"
export PYTHONPATH="$ROOT/src"          # this checkout's code, even with a shared venv
CHF="$PY -m chforecast.cli"
# the made-up share keys, for the shared-view checks and shot (layout.cjs, shoot.cjs): forecast only,
# forecast plus activity on one property, and that with photos
GUEST_KEY=$($CHF share create "Hunting buddy" | sed -n 's/^  Key: //p')
GUEST_ACT_KEY=$($CHF share create "Neighbor" --scope forecast --scope activity --property 2 | sed -n 's/^  Key: //p')
# and the same with photos (opt-in: the photo-sharing warning accepted on the command line)
GUEST_PHOTO_KEY=$($CHF share create "Photo buddy" --scope forecast --scope activity --scope photos --property 2 \
    --accept-photo-warning | sed -n 's/^  Key: //p')
[[ $GUEST_KEY == chs_* && $GUEST_ACT_KEY == chs_* && $GUEST_PHOTO_KEY == chs_* ]] || { echo "couldn't make the demo share keys" >&2; exit 1; }
export GUEST_KEY GUEST_ACT_KEY GUEST_PHOTO_KEY

# The layout check changes the demo (it saves settings, such as the time zone, and puts them back): keep a clean
# copy, so the shots start from the demo as built
cp -a "$WORK/data" "$WORK/data-clean"
start_demo() {
    echo "==> Server on 127.0.0.1:$PORT"
    $CHF serve --host 127.0.0.1 --port "$PORT" >"$WORK/server.log" 2>&1 &
    DEMO=$!
    SERVER="$SERVER $DEMO"
    for _ in $(seq 60); do
        curl -fs "http://127.0.0.1:$PORT/api/v1/health" >/dev/null 2>&1 && break
        sleep 0.5
    done
    curl -fs "http://127.0.0.1:$PORT/api/v1/health" >/dev/null || { cat "$WORK/server.log" >&2; exit 1; }
}
start_demo

if [[ $ONLY == "  " ]]; then
# Layout check first (layout.cjs): nothing may stick out of a Settings card or the setup wizard at 360 to 1280 px.
# It claims its own new, unclaimed server (empty data folder, like the setup server below), so the setup shots
# still start from an unclaimed one. SHOTS_LAYOUT_ONLY=1 stops after the check.
LAYOUT_PORT=${SHOTS_LAYOUT_PORT:-8768}
mkdir -p "$WORK/layout-data" "$WORK/layout-models"
echo "==> Layout check (unclaimed server on 127.0.0.1:$LAYOUT_PORT)"
env -u API_TOKEN -u NEW_PAGES -u PUBLIC_URL -u LAT -u LON -u TZ DATA_DIR="$WORK/layout-data" MODELS_DIR="$WORK/layout-models" \
    "$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$LAYOUT_PORT" >"$WORK/layout-server.log" 2>&1 &
SERVER="$SERVER $!"
for _ in $(seq 60); do
    curl -fs "http://127.0.0.1:$LAYOUT_PORT/api/v1/health" >/dev/null 2>&1 && [[ -s $WORK/layout-data/setup_code ]] && break
    sleep 0.5
done
NODE_PATH="$TOOLS/node_modules" node "$ROOT/tools/screenshots/layout.cjs" \
    "http://127.0.0.1:$PORT" "$API_TOKEN" "http://127.0.0.1:$LAYOUT_PORT" "$(cat "$WORK/layout-data/setup_code")"
[[ -n ${SHOTS_LAYOUT_ONLY:-} ]] && exit 0
echo "==> Demo data back as built"
kill "$DEMO" 2>/dev/null || true
wait "$DEMO" 2>/dev/null || true
rm -rf "$WORK/data"
mv "$WORK/data-clean" "$WORK/data"
start_demo

fi

echo "==> Shooting"
mkdir -p "$WORK/png" "$OUT"
export NODE_PATH="$TOOLS/node_modules"
want web && node "$ROOT/tools/screenshots/shoot.cjs" \
    "http://127.0.0.1:$PORT" "$API_TOKEN" "$WORK/png" "$WORK/profile" "$WORK"
# the How to page (/howto): searched, and one how-to opened
want howto && node "$ROOT/tools/screenshots/howto.cjs" "http://127.0.0.1:$PORT" "$WORK/png"
# the shared view: what a share key opens on the web page
# (SHOTS_COMPARE=DIR also saves the owner's page next to the shared view's, full page, to look at side by side)
[[ -z ${SHOTS_COMPARE:-} ]] || mkdir -p "$SHOTS_COMPARE"
# (a property owner's Privileged key is made only now: the share form's picture above shows its note not accepted yet)
want guest && { OWNER_KEY=$($CHF share create "Clear Creek key" --tier privileged --property 2 --relation "Property owner" \
    --accept-privileged-warning | sed -n 's/^  Key: //p'); [[ $OWNER_KEY == chs_* ]] || { echo "couldn't make the demo owner's key" >&2; exit 1; }; export OWNER_KEY; }
want guest && COMPARE_DIR=${SHOTS_COMPARE:-} ADMIN_TOKEN=$API_TOKEN \
    node "$ROOT/tools/screenshots/guest.cjs" "http://127.0.0.1:$PORT" "$WORK/png"
# the new pages (/next/): This week on a computer and a phone, and the way back
want new && node "$ROOT/tools/screenshots/newpages.cjs" "http://127.0.0.1:$PORT" "$API_TOKEN" "$WORK/png" "$WORK"
if [[ -n ${SHOTS_COMPARE:-} ]]; then
    for f in "$SHOTS_COMPARE"/*-owner.png; do
        b=${f%-owner.png}
        magick "$f" "$b-guest-photos.png" "$b-guest-nophotos.png" -background '#808080' -splice 12x0 +append "$b-side-by-side.png"
    done
fi

# First-run setup wizard: a second server, new and unclaimed (no API_TOKEN, an empty data folder, no models), that
# reads the same made-up demo photos. Only its own setup code is used; nothing else is set but the demo folders.
SETUP_PORT=${SHOTS_SETUP_PORT:-8766}
mkdir -p "$WORK/setup-data" "$WORK/setup-models"
echo "==> Unclaimed server for the setup shots on 127.0.0.1:$SETUP_PORT"
env -u API_TOKEN -u NEW_PAGES -u PUBLIC_URL -u LAT -u LON -u TZ DATA_DIR="$WORK/setup-data" MODELS_DIR="$WORK/setup-models" \
    "$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$SETUP_PORT" >"$WORK/setup-server.log" 2>&1 &
SERVER="$SERVER $!"
for _ in $(seq 60); do
    curl -fs "http://127.0.0.1:$SETUP_PORT/api/v1/health" >/dev/null 2>&1 && [[ -s $WORK/setup-data/setup_code ]] && break
    sleep 0.5
done
# (the phone comes first: one of its pictures is of a server that isn't set up yet, and setup.cjs sets it up)
if [[ -n ${CHEAPHUNTER_APP:-} ]] && want phone; then
    [[ -f $CHEAPHUNTER_APP/dist/index.html ]] || { echo "no $CHEAPHUNTER_APP/dist: run npm run build:web there first" >&2; exit 1; }
    echo "==> Phone app from $CHEAPHUNTER_APP/dist on 127.0.0.1:$APP_PORT"
    # vite preview only serves dist/ (with the single-page-app fallback); it writes nothing
    (cd "$CHEAPHUNTER_APP" && exec npx vite preview --host 127.0.0.1 --port "$APP_PORT" --strictPort) >"$WORK/app.log" 2>&1 &
    APP=$!
    for _ in $(seq 60); do curl -fs "http://127.0.0.1:$APP_PORT/" >/dev/null 2>&1 && break; sleep 0.5; done
    node "$ROOT/tools/screenshots/phone.cjs" "http://127.0.0.1:$APP_PORT" "http://127.0.0.1:$PORT" "$API_TOKEN" \
        "$WORK/png" "$WORK/phone-profile" "http://127.0.0.1:$SETUP_PORT"
fi
want setup && node "$ROOT/tools/screenshots/setup.cjs" "http://127.0.0.1:$SETUP_PORT" "$(cat "$WORK/setup-data/setup_code")" "$WORK/png" "$WORK"

echo "==> Converting to WebP in $OUT"
for f in "$WORK"/png/*.png; do
    name=$(basename "$f" .png)
    magick "$f" -resize "${WIDTH}x>" -strip -quality "$QUALITY" -define webp:method=6 "$OUT/$name.webp"
    printf '  %-34s %s\n' "$name.webp" "$(du -h "$OUT/$name.webp" | cut -f1)"
done
du -ch "$OUT"/*.webp | tail -1
