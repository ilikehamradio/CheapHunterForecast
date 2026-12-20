#!/usr/bin/env bash
# Build data/models/ (or $MODELS_DIR): creates the export venv on first run, then exports and trains.
#   tools/export/export_models.sh --emb DIR --labels DIR       all three models
#   tools/export/export_models.sh                              detector and embedder only (no classifier)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
venv="$here/.venv"
if [[ ! -x "$venv/bin/python" ]]; then
    python3 -m venv "$venv"
    "$venv/bin/pip" install -q --upgrade pip
    "$venv/bin/pip" install -q torch==2.16.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cpu
    "$venv/bin/pip" install -q -r "$here/requirements.txt"
fi
py=("$venv/bin/python" -W ignore "$here/export_models.py")
"${py[@]}" detector
"${py[@]}" embedder
if [[ $# -gt 0 ]]; then
    "${py[@]}" classifier "$@"
fi
