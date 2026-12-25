#!/usr/bin/env bash
# Collects the models-vN GitHub release assets in one folder: the manifest's files of that release (models-v2:
# embedder-bioclip2.onnx; files that name an older release stay there) from a models folder (made by
# export_models.sh), the license and notice texts in tools/export/release/, and SHA256SUMS. It
# checks the files against src/chforecast/models_manifest.json (the hashes the server accepts) and refuses
# anything else in the models folder: classifier.json is yours and is never published.
#
#   tools/export/release_assets.sh data/models /tmp/models-v2
#   gh release create models-v2 /tmp/models-v2/* --latest=false --title "Detection models v2" --notes-file ...
set -euo pipefail
[[ $# -eq 2 ]] || { echo "usage: $0 MODELS_DIR OUT_DIR" >&2; exit 1; }
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
manifest=$here/../../src/chforecast/models_manifest.json
src=$1 out=$2
mkdir -p "$out"
[[ -z $(ls -A "$out") ]] || { echo "error: $out isn't empty" >&2; exit 1; }
while read -r name size sha; do
    f=$src/$name
    [[ -f $f ]] || { echo "error: no $f" >&2; exit 1; }
    [[ $(stat -c %s "$f") == "$size" ]] || { echo "error: $name isn't $size bytes (the manifest's)" >&2; exit 1; }
    [[ $(sha256sum "$f" | cut -d' ' -f1) == "$sha" ]] || { echo "error: $name doesn't match the manifest's SHA-256" >&2; exit 1; }
    cp -- "$f" "$out/$name"
done < <(jq -r '.release as $r | .files[] | select((.release // $r) == $r) | "\(.name) \(.size) \(.sha256)"' "$manifest")
cp -- "$here"/release/NOTICE.txt "$here"/release/LICENSE-*.txt "$out/"
(cd "$out" && sha256sum -- * > SHA256SUMS && sha256sum -c --quiet SHA256SUMS)
ls -l "$out"
