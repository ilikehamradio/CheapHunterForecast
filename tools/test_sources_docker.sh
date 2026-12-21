#!/usr/bin/env bash
# Photo sources against throwaway servers in containers: SMB (Samba) and S3 (SeaweedFS). Each listens on 127.0.0.1 only, holds a few made-up JPEGs and fake passwords, and
# is removed again with its volumes and (with --rmi) its image. Runs the container tests in tests/test_sources_live.py.
#
#   tools/test_sources_docker.sh [--rmi]
#
# Needs Docker, rclone and this repo's .venv. Never touches a real account or provider.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PY=${PYTHON:-$ROOT/.venv/bin/python}
P=chf-srctest
RMI=${1:-}
IMAGES=(dockurr/samba:latest chrislusf/seaweedfs:latest)
WORK=$(mktemp -d "${TMPDIR:-/tmp}/chf-srctest.XXXXXX")
PW=throwaway-Pw-$RANDOM

cleanup() {
    docker rm -f -v "$P-smb" "$P-s3" >/dev/null 2>&1 || true
    if [[ $RMI == --rmi ]]; then docker rmi "${IMAGES[@]}" >/dev/null 2>&1 || true; fi
    rm -rf "$WORK" 2>/dev/null || docker run --rm -v "$WORK:/w" alpine:3 rm -rf /w/smb >/dev/null 2>&1 || true
    rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT

free_port() { "$PY" -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])'; }

# made-up photos: trailcam/{feeder,creek}/*.jpg, as in test_sources_live.py
PYTHONPATH="$ROOT" "$PY" - "$WORK/photos" <<'EOF'
import sys
from datetime import datetime
from pathlib import Path
from tests.conftest import jpeg
root = Path(sys.argv[1])
for cam, n in (("feeder", 2), ("creek", 1)):
    d = root / "trailcam" / cam
    d.mkdir(parents=True)
    for i in range(n):
        (d / f"IMG_{i}.JPG").write_bytes(jpeg(datetime(2026, 11, 1, 6, 10 * i + (cam == "creek")), color=(90 + 40 * i, 120, 60)))
EOF

SMB_PORT=$(free_port) S3_PORT=$(free_port)

echo "==> Samba on 127.0.0.1:$SMB_PORT"
mkdir -p "$WORK/smb" && cp -r "$WORK/photos/trailcam" "$WORK/smb/"
docker run -d --name "$P-smb" -p "127.0.0.1:$SMB_PORT:445" -e USER=hunter -e PASS="$PW" -e NAME=photos \
    -e UID="$(id -u)" -e GID="$(id -g)" -v "$WORK/smb:/storage" dockurr/samba:latest >/dev/null

echo "==> SeaweedFS S3 on 127.0.0.1:$S3_PORT"
cat > "$WORK/s3.json" <<EOF
{"identities": [{"name": "test", "credentials": [{"accessKey": "chftestadmin", "secretKey": "$PW"}],
                 "actions": ["Admin", "Read", "List", "Tagging", "Write"]}]}
EOF
chmod 644 "$WORK/s3.json"
docker run -d --name "$P-s3" -p "127.0.0.1:$S3_PORT:8333" -v "$WORK/s3.json:/s3.json:ro" \
    chrislusf/seaweedfs:latest server -s3 -s3.config=/s3.json >/dev/null

for _ in $(seq 60); do
    curl -s -o /dev/null "http://127.0.0.1:$S3_PORT/" && break
    sleep 1
done
sleep 5
# upload the photos to a bucket (this throwaway server is the only thing ever written to)
export RCLONE_CONFIG="$WORK/upload.conf"
rclone config create up s3 provider SeaweedFS env_auth false access_key_id chftestadmin secret_access_key "$PW" \
    endpoint "http://127.0.0.1:$S3_PORT" --non-interactive >/dev/null
for _ in $(seq 20); do rclone mkdir up:cams 2>/dev/null && break; sleep 2; done
rclone copy "$WORK/photos" up:cams
unset RCLONE_CONFIG
export CHF_TEST_SMB="127.0.0.1:$SMB_PORT:photos:hunter:$PW"
export CHF_TEST_S3="http://127.0.0.1:$S3_PORT|chftestadmin|$PW|cams"
cd "$ROOT"
"$PY" -m pytest -q tests/test_sources_live.py -k "container" -rs
