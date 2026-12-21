#!/bin/sh
# Run as PUID:PGID (the NAS convention) so files in the mounted /data belong to the host user.
set -e
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
if [ "$(id -u)" = "0" ]; then
    if [ "$1" = "chforecast" ] && [ "$2" = "sdcard-helper" ]; then
        # The sdcard add-on (docker-compose.yml, profile sdcard): run as PUID, keeping only the two capabilities it
        # needs, to mount cards read-only and make their device nodes. Nothing else of root's carries over.
        export HOME=/tmp
        exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups \
            --inh-caps=-all,+sys_admin,+mknod --ambient-caps=-all,+sys_admin,+mknod -- "$@"
    fi
    DATA="${DATA_DIR:-/data}"
    mkdir -p "$DATA"
    # only fix ownership when needed, so a large data folder doesn't slow every start
    if [ "$(stat -c %u:%g "$DATA")" != "$PUID:$PGID" ]; then
        chown -R "$PUID:$PGID" "$DATA"
    fi
    # The photo storage (/drive: an external drive or a volume). On a drive formatted ext4 its top folder belongs
    # to root, so make the server's own folders there. exFAT and FAT drives get their owner from docker-compose.yml
    # (uid=, gid=) and can't be changed: the || true.
    if [ -d /drive ] && [ -w /drive ]; then
        for d in /drive/CheapHunter /drive/CheapHunter/photos /drive/CheapHunter/inbox; do
            mkdir -p "$d" 2>/dev/null || true
            if [ "$(stat -c %u:%g "$d" 2>/dev/null)" != "$PUID:$PGID" ]; then
                chown "$PUID:$PGID" "$d" 2>/dev/null || true
            fi
        done
    fi
    export HOME="$DATA"
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups -- "$@"
fi
exec "$@"
