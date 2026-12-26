#!/bin/sh
# Build the new pages (/next/, src/chforecast/nextui.py) from the CheapHunter app and put them in the server package.
#   tools/build_next_ui.sh /path/to/CheapHunter
# The app's server-shell build (npm run build:server) fails by itself if any map, land, parcel, contacts or SQLite code
# or a third-party host got into it (its scripts/build/checkServerBundle.mjs). The result goes to src/chforecast/webui
# (not in git; packaged into the wheel and the image by pyproject's artifacts). The app commit it came from is kept
# next to it in .app-commit, so a server can say which app build its pages are.
set -eu
APP=${1:?usage: tools/build_next_ui.sh /path/to/CheapHunter}
HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT="$HERE/src/chforecast/webui"
(cd "$APP" && npm run build:server)
rm -rf "$OUT"
cp -R "$APP/dist-server" "$OUT"
rm -f "$OUT/.modules"
git -C "$APP" rev-parse HEAD > "$OUT/.app-commit"
echo "New pages in $OUT (app $(cut -c1-12 "$OUT/.app-commit"))"
