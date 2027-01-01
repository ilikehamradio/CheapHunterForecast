#!/usr/bin/env bash
# Take the documentation pictures in docs/images/ again, from made-up demo data. See tools/screenshots/README.md.
#
#   tools/screenshots/shoot.sh [OUT_DIR]          (default: docs/images)
#   SHOTS_ONLY="gallery backup" tools/screenshots/shoot.sh /tmp/shots     only these jobs (the names in the .cjs files)
#
# Needs the web pages (tools/build_pages.sh /path/to/cheapHunter, or CHF_UI_DIR). Optional phone pictures:
# CHEAPHUNTER_APP=/path/to/cheapHunter with a built dist/ (npm run build:web), served by `vite preview`.
#
# Builds throwaway demo databases, starts five servers on 127.0.0.1 with fake settings, drives headless browsers that
# may only reach them, and stops everything again. Never touches a real archive, account, device or browser profile.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT=$(realpath -m "${1:-$ROOT/docs/images}")
TOOLS=${SHOTS_TOOLS:-$HOME/.cache/chforecast-screenshots}   # Playwright and its Chromium live here, not in the repo
PY=${PYTHON:-$ROOT/.venv/bin/python}
PORT=${SHOTS_PORT:-8765}
WIDTH=${SHOTS_WIDTH:-1280}
QUALITY=${SHOTS_QUALITY:-80}

read -ra ONLY <<<"${SHOTS_ONLY:-}"
[[ -f ${CHF_UI_DIR:-$ROOT/src/chforecast/webui}/index.html ]] || {
    echo "the web pages aren't built: run tools/build_pages.sh /path/to/cheapHunter first" >&2; exit 1; }
command -v node >/dev/null || { echo "needs node and npm" >&2; exit 1; }
command -v magick >/dev/null || { echo "needs ImageMagick 7 (magick) for the WebP conversion" >&2; exit 1; }
[[ -x $PY ]] || { echo "no Python venv at $PY: set PYTHON=/path/to/python (with this repo installed)" >&2; exit 1; }

export PLAYWRIGHT_BROWSERS_PATH="$TOOLS/browsers"
if [[ ! -d $TOOLS/node_modules/playwright ]]; then
    echo "==> Installing Playwright into $TOOLS (once)"
    mkdir -p "$TOOLS"
    (cd "$TOOLS" && npm init -y >/dev/null && npm install --silent playwright)
fi
[[ -n ${SHOTS_CHROMIUM:-} ]] || (cd "$TOOLS" && npx playwright install chromium-headless-shell >/dev/null)
export NODE_PATH="$TOOLS/node_modules${NODE_PATH:+:$NODE_PATH}"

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
for p in 0 1 2 3 4 5; do port_free $((PORT + p)) SHOTS_PORT; done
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
# the made-up share keys, for the shared-view checks and shot (web.cjs): forecast only,
# forecast plus activity on one property, and that with photos
GUEST_KEY=$($CHF share create "Hunting buddy" | sed -n 's/^  Key: //p')
GUEST_ACT_KEY=$($CHF share create "Neighbor" --scope forecast --scope activity --property 2 | sed -n 's/^  Key: //p')
# and the same with photos (opt-in: the photo-sharing warning accepted on the command line)
GUEST_PHOTO_KEY=$($CHF share create "Photo buddy" --scope forecast --scope activity --scope photos --property 2 \
    --accept-photo-warning | sed -n 's/^  Key: //p')
[[ $GUEST_KEY == chs_* && $GUEST_ACT_KEY == chs_* && $GUEST_PHOTO_KEY == chs_* ]] || { echo "couldn't make the demo share keys" >&2; exit 1; }
OWNER_KEY=$($CHF share create "Clear Creek key" --tier privileged --property 2 --relation "Property owner" \
    --accept-privileged-warning | sed -n 's/^  Key: //p')
export GUEST_KEY GUEST_ACT_KEY GUEST_PHOTO_KEY OWNER_KEY
TIDY_WARNING=$("$PY" -c 'import json; from chforecast import uploads; print(json.dumps(uploads.warning_for("your NAS (SMB), nas.example.lan · folder trailcam")))')
TIDY_READONLY=$("$PY" -c 'from chforecast import tidy, uploads; print(tidy._read_only_words(uploads.Target(None, problem=uploads.READ_ONLY_SIGNIN.format(label="Google Drive"))))')
export TIDY_WARNING TIDY_READONLY

# serve NAME PORT [VAR=value ...]: one more server, with these settings changed
serve() {
    local name=$1 port=$2; shift 2
    env "$@" "$PY" -m chforecast.cli serve --host 127.0.0.1 --port "$port" >"$WORK/$name.log" 2>&1 &
    SERVER="$SERVER $!"
}
trouble() { for f in "$WORK"/*.log; do echo "== $f"; tail -n 5 "$f"; done >&2; echo "$1" >&2; exit 1; }
up() {
    for _ in $(seq 200); do
        curl -fs "http://127.0.0.1:$1/api/v1/health" >/dev/null 2>&1 && return
        for pid in $SERVER; do kill -0 "$pid" 2>/dev/null || trouble "a demo server stopped"; done
        sleep 0.3
    done
    trouble "no answer on port $1"
}

echo "==> Servers on 127.0.0.1:$PORT to $((PORT + 5))"
# things that aren't animals: the same demo with a stump and a salt block in it
cp -a "$WORK/data" "$WORK/data-objects"
"$PY" "$ROOT/tools/screenshots/objects_demo.py" "$WORK/data-objects"
# a pretend Raspberry Pi with an exFAT drive (a fake /proc tree); its "SD card" is a folder of made-up files
mkdir -p "$WORK/host/proc/device-tree" "$WORK/host/proc/self" "$WORK/drive/CheapHunter" "$WORK/cards" "$WORK/run" "$WORK/setup-data" "$WORK/pi-setup-data"
printf 'Raspberry Pi 5 Model B Rev 1.0\0' > "$WORK/host/proc/device-tree/model"
printf '22 1 0:21 / / rw,relatime - overlay overlay rw\n41 22 8:1 / %s rw,noatime - exfat /dev/sda1 rw,uid=1000,gid=1000\n42 22 179:2 /var/lib/docker/volumes/cheaphunter-internal-storage/_data %s rw,relatime - ext4 /dev/mmcblk0p2 rw\n' \
    "$WORK/drive" "$WORK/nodrive" > "$WORK/host/proc/self/mountinfo"
cp -a "$WORK/data" "$WORK/data-pi"
mv "$WORK/data-pi/photos" "$WORK/drive/CheapHunter/photos"
PI=(CHF_HOST_ROOT="$WORK/host" DRIVE_LABEL=CHFPHOTOS SFTP_PORT=2222 CHF_DEMO_SLOW=1.5)

serve demo "$PORT"
serve objects $((PORT + 2)) DATA_DIR="$WORK/data-objects" PHOTO_SOURCE="local:$WORK/data-objects/photos"
serve pi $((PORT + 3)) "${PI[@]}" DATA_DIR="$WORK/data-pi" PHOTO_SOURCE="local:$WORK/drive/CheapHunter/photos" CHF_DRIVE_DIR="$WORK/drive" \
    CHF_SDCARD_SOCKET="$WORK/run/sd.sock" SFTP_LISTEN_PORT="${SHOTS_SFTP_PORT:-8781}"
env CHF_SDCARD_SOCKET="$WORK/run/sd.sock" CHF_DEMO_SLOW=1.5 "$PY" -m chforecast.cli sdcard-helper --demo-cards "$WORK/cards" >"$WORK/helper.log" 2>&1 &
SERVER="$SERVER $!"
# two new servers that nobody has set up: one on that Pi without a drive, and a plain one (its link's code only)
serve pi-setup $((PORT + 4)) -u API_TOKEN "${PI[@]}" DATA_DIR="$WORK/pi-setup-data" MODELS_DIR="$WORK/setup-models" CHF_DRIVE_DIR="$WORK/nodrive" \
    CHF_SDCARD_SOCKET="$WORK/run/none.sock" SFTP_LISTEN_PORT=0
serve setup $((PORT + 5)) -u API_TOKEN -u PUBLIC_URL -u LAT -u LON -u TZ DATA_DIR="$WORK/setup-data" MODELS_DIR="$WORK/setup-models"
"$PY" "$ROOT/tools/screenshots/teach_demo.py" "$WORK/data-teach" --port $((PORT + 1)) >"$WORK/teach.log" 2>&1 &
SERVER="$SERVER $!"
for p in 0 1 2 3 4 5; do up $((PORT + p)); done
for d in setup-data pi-setup-data; do for _ in $(seq 60); do [[ -s $WORK/$d/setup_code ]] && break; sleep 0.3; done; done

echo "==> Shooting"
mkdir -p "$WORK/png" "$OUT"
export NODE_PATH="$TOOLS/node_modules"
S="$ROOT/tools/screenshots" U="http://127.0.0.1" BAD=0 JOBS=()
node "$S/web.cjs" "$U:$PORT" "$API_TOKEN" "$WORK/png" "$WORK" "${ONLY[@]}" & JOBS+=($!)
node "$S/teach.cjs" "$U:$((PORT + 1))" "$U:$((PORT + 2))" demo-admin-token-not-real "$WORK/png" "$WORK" "${ONLY[@]}" & JOBS+=($!)
node "$S/storage.cjs" "$U:$((PORT + 3))" "$API_TOKEN" "$WORK/png" "$WORK" "$U:$((PORT + 4))" "$(cat "$WORK/pi-setup-data/setup_code")" "${ONLY[@]}" & JOBS+=($!)
if [[ -n ${CHEAPHUNTER_APP:-} ]]; then       # before the setup's: one phone picture is of a server that isn't set up yet
    [[ -f $CHEAPHUNTER_APP/dist/index.html ]] || { echo "no $CHEAPHUNTER_APP/dist: run npm run build:web there first" >&2; exit 1; }
    # vite preview only serves dist/ (with the single-page-app fallback); it writes nothing
    (cd "$CHEAPHUNTER_APP" && exec npx vite preview --host 127.0.0.1 --port "$APP_PORT" --strictPort) >"$WORK/app.log" 2>&1 &
    APP=$!
    for _ in $(seq 60); do curl -fs "$U:$APP_PORT/" >/dev/null 2>&1 && break; sleep 0.5; done
    node "$S/phone.cjs" "$U:$APP_PORT" "$U:$PORT" "$API_TOKEN" "$WORK/png" "$WORK/phone-profile" "$U:$((PORT + 5))" || BAD=1
fi
node "$S/setup.cjs" "$U:$((PORT + 5))" "$(cat "$WORK/setup-data/setup_code")" "$WORK/png" "$WORK" "${ONLY[@]}" & JOBS+=($!)
for j in "${JOBS[@]}"; do wait "$j" || BAD=1; done

echo "==> Converting to WebP in $OUT"
# phone pictures are twice their size on screen (780 px); computer ones are 1280
find "$WORK/png" -name '*.png' -print0 | xargs -0 -P 4 -I{} sh -c 'magick "$1" -resize "$2x>" -strip -quality "$3" -define webp:method=6 "$4/$(basename "$1" .png).webp"' _ {} "$WIDTH" "$QUALITY" "$OUT"
[[ ! -f $OUT/browser-setup-code.webp || $OUT != "$ROOT/docs/images" ]] || mv "$OUT"/browser-*.webp "$ROOT/docs/install/images/"
du -ch "$OUT"/*.webp | tail -1
exit "$BAD"
