#!/usr/bin/env bash
# CheapHunter Forecast: one-command install on a fresh Linux VM (Debian/Ubuntu or anything get.docker.com supports).
#
#   curl -fsSL https://raw.githubusercontent.com/ilikehamradio/CheapHunterForecast/master/deploy/install.sh | sudo bash
#
# Read it first if you prefer: download, inspect, then `sudo bash install.sh`. Safe to run again: it keeps an
# existing .env and data. It installs Docker, writes .env, starts docker-compose.yml (with built-in HTTPS by
# default) and prints the pairing QR code for CheapHunter.
#
# Settings can be given up front instead of answering prompts:
#   INSTALL_DIR  (default /opt/cheaphunter-forecast)   REPO_URL, REPO_REF (default master)
#   DOMAIN       your domain, or "sslip" for <ip>.sslip.io (default), or "none" to skip built-in HTTPS
#   PHOTO_SOURCE local:/photos (with PHOTO_DIR=/host/folder) or rclone:remote:path
#   LAT, LON, TZ
set -euo pipefail

INSTALL_DIR="${INSTALL_DIR:-/opt/cheaphunter-forecast}"
REPO_URL="${REPO_URL:-https://github.com/ilikehamradio/CheapHunterForecast.git}"
REPO_REF="${REPO_REF:-master}"

say()  { printf '\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33mwarning:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[31merror:\033[0m %s\n' "$*" >&2; exit 1; }

# Prompts read from the terminal, since stdin is the script itself under `curl | bash`.
ask() {   # ask VAR "question" "default"
    local var=$1 q=$2 def=${3:-} ans=""
    if [[ -n "${!var:-}" ]]; then return; fi
    if [[ -r /dev/tty ]]; then
        read -r -p "$q${def:+ [$def]}: " ans </dev/tty || true
    fi
    printf -v "$var" '%s' "${ans:-$def}"
}

# set_env KEY VALUE: replace KEY=... in .env, or append it
set_env() {
    local key=$1 val=$2
    if grep -q "^${key}=" .env; then
        sed -i "s|^${key}=.*|${key}=${val//|/\\|}|" .env
    else
        printf '%s=%s\n' "$key" "$val" >> .env
    fi
}

get_env() { grep -m1 "^$1=" .env | cut -d= -f2- || true; }

[[ $(id -u) -eq 0 ]] || die "run as root: curl -fsSL ... | sudo bash"

# ------------------------------------------------------------------ Docker and git
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
    say "Installing Docker"
    curl -fsSL https://get.docker.com | sh
fi
systemctl enable --now docker >/dev/null 2>&1 || true
if ! command -v git >/dev/null; then
    say "Installing git"
    if command -v apt-get >/dev/null; then apt-get update -qq && apt-get install -y -qq git
    elif command -v dnf >/dev/null; then dnf install -y -q git
    else die "install git, then run this again"; fi
fi

# ------------------------------------------------------------------ code
if [[ -d "$INSTALL_DIR/.git" ]]; then
    say "Updating $INSTALL_DIR"
    git -C "$INSTALL_DIR" fetch -q origin "$REPO_REF" && git -C "$INSTALL_DIR" checkout -q FETCH_HEAD
else
    say "Downloading to $INSTALL_DIR"
    git clone -q --depth 1 --branch "$REPO_REF" "$REPO_URL" "$INSTALL_DIR"
fi
cd "$INSTALL_DIR"

# ------------------------------------------------------------------ .env
if [[ -f .env ]]; then
    say "Keeping the existing .env (edit it, then: docker compose up -d)"
    FRESH=0
else
    cp .env.example .env
    chmod 600 .env
    FRESH=1
fi

if [[ $FRESH -eq 1 ]]; then
    owner="${SUDO_USER:-}"
    if [[ -n "$owner" && "$owner" != root ]]; then
        set_env PUID "$(id -u "$owner")"; set_env PGID "$(id -g "$owner")"
    fi

    zone=$(timedatectl show -p Timezone --value 2>/dev/null || true)
    [[ -z "$zone" || "$zone" == UTC || "$zone" == Etc/UTC ]] && zone=America/Denver
    ask TZ "Time zone of your cameras" "$zone"
    set_env TZ "$TZ"

    echo "Rough camera location for weather and sunrise times (rounded to ~10 km; blank to skip)."
    ask LAT "Latitude, e.g. 33.30" ""
    ask LON "Longitude, e.g. -108.45" ""
    set_env LAT "$LAT"; set_env LON "$LON"

    ask PHOTO_SOURCE "Photo source: local:/photos, or rclone:<remote>:<folder> (see docs/sources.md)" "local:/photos"
    set_env PHOTO_SOURCE "$PHOTO_SOURCE"
    if [[ "$PHOTO_SOURCE" == local:* ]]; then
        ask PHOTO_DIR "Folder on this machine that holds the photos (one subfolder per camera)" "$INSTALL_DIR/photos"
        mkdir -p "$PHOTO_DIR"
        set_env PHOTO_DIR "$PHOTO_DIR"
    fi

    ask DOMAIN "HTTPS address: your domain, 'sslip' for a free <ip>.sslip.io name, or 'none' (own proxy / Tailscale)" "sslip"
    if [[ "$DOMAIN" == sslip ]]; then
        ip=$(curl -fsS4 --max-time 10 https://api.ipify.org || true)
        [[ $ip =~ ^[0-9]+(\.[0-9]+){3}$ ]] || die "couldn't find this machine's public IPv4 address; rerun with DOMAIN=your.domain"
        DOMAIN="${ip//./-}.sslip.io"
    fi
    if [[ "$DOMAIN" == none ]]; then
        set_env DOMAIN ""
        ask PUBLIC_URL "https:// address CheapHunter will use to reach this server (e.g. https://forecast.example.com)" ""
        # the server gives the full warning (pairing.url_warning); this is a heads-up
        if [[ -n "$PUBLIC_URL" && "$PUBLIC_URL" != https://?* ]]; then
            echo "Warning: PUBLIC_URL isn't https://, so the token travels unencrypted. See docs/reverse-proxy.md" >&2
        fi
        set_env PUBLIC_URL "$PUBLIC_URL"
    else
        set_env DOMAIN "$DOMAIN"
        set_env PUBLIC_URL "https://$DOMAIN"
        set_env BIND_ADDR 127.0.0.1          # plain HTTP only reachable through Caddy
        set_env TRUSTED_PROXIES 172.16.0.0/12
    fi
fi

for key in PUID PGID PHOTO_SOURCE DOMAIN PUBLIC_URL HTTP_PORT; do
    printf -v "$key" "%s" "$(get_env "$key")"
done
mkdir -p data
chown "${PUID:-1000}:${PGID:-1000}" data

PROFILE=()
[[ -n "${DOMAIN:-}" ]] && PROFILE=(--profile https)

# ------------------------------------------------------------------ start
say "Starting"
if ! docker compose pull -q forecast 2>/dev/null; then
    say "No published image yet: building it here (a few minutes)"
    docker compose build -q forecast
fi
docker compose "${PROFILE[@]}" up -d

say "Waiting for the server"
for _ in $(seq 60); do
    docker compose exec -T forecast python -c \
        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=2)" \
        >/dev/null 2>&1 && break
    sleep 2
done

if [[ "${PHOTO_SOURCE:-}" == rclone:* ]] && ! docker compose exec -T forecast test -s /data/rclone/rclone.conf; then
    echo
    say "Connect your cloud folder (read-only) with:"
    echo "    cd $INSTALL_DIR && docker compose run --rm forecast rclone config --config /data/rclone/rclone.conf"
fi
if ! docker compose exec -T forecast sh -c 'ls /data/models/*.onnx' >/dev/null 2>&1; then
    warn "no detector model in the data volume yet: photos wait in the queue until one is installed"
    echo "    Build them with tools/export (it writes data/models/), copy that folder here, then:"
    echo "    cd $INSTALL_DIR && docker compose cp <copied folder>/. forecast:/data/models/ && docker compose restart forecast"
fi
if [[ -n "${DOMAIN:-}" ]]; then
    echo "Ports 80 and 443 must be open to this machine for the HTTPS certificate (check your provider's firewall)."
fi

docker compose exec forecast chforecast pair || true
echo "Dashboard: ${PUBLIC_URL:-http://<this-machine>:${HTTP_PORT:-8080}}/   Logs: cd $INSTALL_DIR && docker compose logs -f"
