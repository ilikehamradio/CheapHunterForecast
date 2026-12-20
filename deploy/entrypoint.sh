#!/bin/sh
# Run as PUID:PGID (the NAS convention) so files in the mounted /data belong to the host user.
set -e
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
if [ "$(id -u)" = "0" ]; then
    mkdir -p /data
    # only fix ownership when needed, so a large /data doesn't slow every start
    if [ "$(stat -c %u:%g /data)" != "$PUID:$PGID" ]; then
        chown -R "$PUID:$PGID" /data
    fi
    export HOME=/data
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
fi
exec "$@"
