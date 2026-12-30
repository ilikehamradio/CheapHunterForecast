#!/usr/bin/env bash
# CheapHunter Forecast installer. It does what the manual Docker Compose steps do, and nothing else:
#
#   1. checks for Docker and Docker Compose 2.24+, and offers to install them only if nothing Docker-like is there
#   2. creates the install folder (default /opt/cheaphunter-forecast)
#   3. downloads docker-compose.yml and .env.example from its own release (no git, no source code)
#   4. writes .env from your answers (only what the browser setup can't do: photo folder, HTTPS, port)
#   5. docker compose pull && docker compose up -d   (with --profile https for the built-in HTTPS)
#   6. optionally: docker compose exec forecast chforecast models download  (the detection models, from GitHub)
#   7. docker compose exec forecast chforecast setup-link  (the link and QR code that open the setup page; on an
#      install that's set up already: chforecast pair, the QR code for the CheapHunter app)
#
#   curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
#
# Read it first if you prefer: download it, look it over, then `sudo bash install.sh`. It asks before every change
# to the system, and never removes or replaces an existing Docker setup, container or volume.
#
# Each release attaches its own copy of this script, which installs that release (CHF_VERSION below): the
# docker-compose.yml and .env.example come from the same release, and that docker-compose.yml names the exact image
# version. Running the latest installer again on an existing install is the update: it keeps .env and the data
# volumes, downloads the newer docker-compose.yml (the old one is kept as docker-compose.yml.old if it differs),
# pulls and restarts.
#
# Every answer can be given up front (see docs/setup-guide.md, "Installer reference"):
#   INSTALL_DIR       install folder (default /opt/cheaphunter-forecast)
#   CHF_REF           release tag to install, e.g. v0.2.0 (default: this installer's own, v$CHF_VERSION)
#   CHF_RAW_BASE      where to download the files from: $CHF_RAW_BASE/$CHF_REF/docker-compose.yml and so on
#                     (default https://github.com/<repo>/releases/download, the release assets)
#   TZ LAT LON        time zone and rough location of the cameras (optional: the setup page asks for them)
#   PHOTO_SOURCE      local:/photos (with PHOTO_DIR=/host/folder) or rclone:<remote>:<folder>
#   DOMAIN            your domain, "sslip" for a free <ip>.sslip.io name, or "none" for your own proxy / no HTTPS
#   PUBLIC_URL        with DOMAIN=none: the address the app uses to reach the server
#   HTTP_PORT         host port for plain HTTP (default 80; 8080 with the built-in HTTPS, which has 80 and 443).
#                     If the default is busy, it asks for another; without a terminal it takes the first free one
#                     of 8080-8089. A busy HTTP_PORT given here stops the installer.
#   CHF_NONINTERACTIVE=1   never prompt; a missing answer to a yes/no question stops the installer
#   Yes/no answers (1 = yes, 0 = no): CHF_YES (go ahead with the install), CHF_UPDATE (update an existing install),
#   CHF_INSTALL_DOCKER (install Docker with get.docker.com), CHF_INSTALL_COMPOSE (install the compose plugin with
#   apt/dnf), CHF_START_DOCKER (start the docker service), CHF_USE_OWN_PROXY (ports 80/443 busy: use your own
#   proxy instead of the built-in HTTPS), CHF_PORTS_BUSY_OK, CHF_ALLOW_UNSUPPORTED (Podman, snap, Docker Desktop,
#   rootless Docker)
#   CHF_MODELS        download or skip: the detection models (about 390 MB from this project's GitHub release).
#                     Asked at the end (default yes); without a terminal and without CHF_MODELS they're skipped.
#   CHF_SKIP_PULL=1   use an image already on this machine instead of pulling (testing, offline)
set -euo pipefail
# Under `curl ... | sudo bash` the script itself arrives on stdin, and bash reads it as it goes, so a command that
# reads stdin (docker compose exec -T, for one) would swallow the rest of it. The braces make bash read the whole
# script before it runs any of it; the closing one is the last line.
{

CHF_VERSION="0.1.58"    # the release this installer belongs to (tools/release.sh sets it)
REPO=ilikehamradio/CheapHunterForecast
PROJECT=${COMPOSE_PROJECT_NAME:-cheaphunter-forecast}     # `name:` in docker-compose.yml
MIN_COMPOSE=2.24.0                                         # inline `configs: content:`, optional env_file
INSTALL_DIR=${INSTALL_DIR:-/opt/cheaphunter-forecast}
CHF_RAW_BASE=${CHF_RAW_BASE:-https://github.com/$REPO/releases/download}
CHF_REF=${CHF_REF:-v$CHF_VERSION}
CHF_TTY=${CHF_TTY:-/dev/tty}     # where answers are read from (tests point this at a file)

if [[ -t 2 ]]; then B=$'\033[1m' Y=$'\033[33m' R=$'\033[31m' N=$'\033[0m'; else B='' Y='' R='' N=''; fi
say()  { printf '%s==> %s%s\n' "$B" "$*" "$N"; }
note() { printf '    %s\n' "$@"; }
warn() { printf '%swarning:%s %s\n' "$Y" "$N" "$*" >&2; }
die()  { printf '%serror:%s %s\n' "$R" "$N" "$*" >&2; exit 1; }

# Prompts read from the terminal (stdin is the script itself under `curl | bash`), on fd 3.
INTERACTIVE=0
if [[ ${CHF_NONINTERACTIVE:-0} != 1 ]] && { exec 3<"$CHF_TTY"; } 2>/dev/null; then INTERACTIVE=1; fi

# ask VAR "question" "default" [required]: keeps VAR if it's set in the environment (even empty)
ask() {
    local var=$1 q=$2 def=${3:-} req=${4:-} ans=""
    if [[ -n ${!var+x} ]]; then note "$var=${!var} (given)"; return; fi
    if (( INTERACTIVE )); then
        printf '%s%s: ' "$q" "${def:+ [$def]}" >&2
        read -r -u 3 ans || true
    elif [[ -n $req ]]; then
        die "$q: no terminal to ask on. Set $var (see the top of this script)."
    fi
    printf -v "$var" '%s' "${ans:-$def}"
}

# confirm VAR "question" y|n: VAR=1/0 answers it up front; without a terminal and without VAR, stop (fail safe)
confirm() {
    local var=$1 q=$2 def=$3 ans=""
    case ${!var:-} in
        1|y|Y|yes|true) note "$q yes ($var=${!var})"; return 0 ;;
        0|n|N|no|false) note "$q no ($var=${!var})"; return 1 ;;
    esac
    if (( ! INTERACTIVE )); then
        die "$q: no terminal to ask on. Set $var=1 for yes or $var=0 for no."
    fi
    printf '%s [%s] ' "$q" "$([[ $def == y ]] && echo Y/n || echo y/N)" >&2
    read -r -u 3 ans || true
    ans=${ans:-$def}
    [[ $ans == [yY]* ]]
}

# port_suffix: ":PORT" unless HTTP_PORT is http's own 80
port_suffix() { [[ ${HTTP_PORT:-80} == 80 ]] || printf ':%s' "$HTTP_PORT"; }
# lan_ip: this machine's address on its network (a local routing-table lookup; nothing is sent)
lan_ip() {
    local a=""
    command -v ip >/dev/null 2>&1 && a=$(ip -4 route get 192.0.2.1 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit }}')
    [[ -z $a ]] && command -v hostname >/dev/null 2>&1 && a=$(hostname -I 2>/dev/null | awk '{print $1}')
    printf '%s' "$a"
}

# version_ge A B: A >= B
version_ge() { [[ $(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n1) == "$2" ]]; }

# set_env KEY VALUE: replace KEY=... in .env, or append it (any characters in VALUE)
set_env() {
    local tmp
    tmp=$(mktemp "$INSTALL_DIR/.env.XXXXXX")
    K=$1 V=$2 awk 'BEGIN { k = ENVIRON["K"]; v = ENVIRON["V"] }
        index($0, k "=") == 1 { if (!done) print k "=" v; done = 1; next } { print }
        END { if (!done) print k "=" v }' .env > "$tmp"
    cat "$tmp" > .env && rm -f "$tmp"
}
get_env() { grep -m1 "^$1=" "${2:-.env}" 2>/dev/null | cut -d= -f2- || true; }

# other_files DIR: DIR holds anything besides a docker-compose.override.yml
other_files() {
    local f found=1
    shopt -s nullglob dotglob
    for f in "$1"/*; do [[ ${f##*/} == docker-compose.override.yml ]] || found=0; done
    shopt -u nullglob dotglob
    return "$found"
}

# port_busy PORT: something on this machine listens on it
port_busy() {
    if command -v ss >/dev/null 2>&1; then
        [[ -n $(ss -Hltn "sport = :$1" 2>/dev/null) ]]
    else
        (exec 4<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
    fi
}
# port_ours PORT: published by this install's own containers (fine on an update)
port_ours() { grep -q ":$1->" < <(docker ps --filter "label=com.docker.compose.project=$PROJECT" --format '{{.Ports}}'); }
# port_users PORT: containers publishing it, and processes (named only when run as root)
port_users() {
    local who
    who=$(docker ps --format '{{.Names}} ({{.Image}})|{{.Ports}}' | grep ":$1->" | cut -d'|' -f1 | paste -sd, - || true)
    if [[ -z $who ]] && command -v ss >/dev/null 2>&1; then
        who=$(ss -Hltnp "sport = :$1" 2>/dev/null | grep -o '(("[^"]*"' | tr -d '("' | sort -u | paste -sd, - || true)
    fi
    printf '%s' "${who:-an unknown program}"
}

# ======================================================================== the machine
say "Checking this machine"
[[ $(uname -s) == Linux ]] || die "this installer is for Linux. Elsewhere, install Docker Desktop and follow the manual steps in docs/setup-guide.md."
case $(uname -m) in
    x86_64|amd64|aarch64|arm64) ;;
    *) die "the server image is built for 64-bit x86 and ARM only, and this machine is $(uname -m). On a Raspberry Pi, use the 64-bit OS." ;;
esac
for tool in curl awk sed grep sort mktemp; do
    command -v "$tool" >/dev/null 2>&1 || die "$tool is missing; install it, then run this again"
done
IS_ROOT=0; [[ $(id -u) -eq 0 ]] && IS_ROOT=1
(( INTERACTIVE )) || note "No terminal (or CHF_NONINTERACTIVE=1): using the answers given in the environment."

unsupported() {   # unsupported "what's wrong" "advice"
    warn "$1"
    note "$2"
    confirm CHF_ALLOW_UNSUPPORTED "Go ahead anyway?" n || die "stopped; nothing was changed"
}

install_docker() {
    local id like osr=${CHF_OS_RELEASE:-/etc/os-release}   # (overridable for tests)
    # shellcheck disable=SC1090
    id=$(. "$osr" 2>/dev/null; echo "${ID:-unknown}")
    # shellcheck disable=SC1090
    like=$(. "$osr" 2>/dev/null; echo "${ID_LIKE:-}")
    case " $id $like " in
        *" debian "*|*" ubuntu "*|*" raspbian "*|*" fedora "*|*" centos "*|*" rhel "*) ;;
        *) die "Docker isn't installed, and Docker's install script doesn't support this system ($id). Install Docker Engine and the compose plugin yourself (https://docs.docker.com/engine/install/), then run this again." ;;
    esac
    (( IS_ROOT )) || die "Docker isn't installed. Run this again with sudo so it can install Docker, or install Docker yourself (https://docs.docker.com/engine/install/)."
    say "Docker isn't installed"
    note "The installer can install Docker Engine and the compose plugin with Docker's official script," \
         "https://get.docker.com. It adds Docker's package repository to this system ($id), installs the" \
         "docker-ce packages and starts the docker service. Nothing else on the system is changed."
    confirm CHF_INSTALL_DOCKER "Install Docker now?" y || die "stopped. Install Docker yourself, then run this again."
    curl -fsSL https://get.docker.com | sh
    if command -v systemctl >/dev/null 2>&1; then systemctl enable --now docker >/dev/null 2>&1 || true; fi
}

# ---------------------------------------------------------------- docker CLI
if ! command -v docker >/dev/null 2>&1; then
    if command -v podman >/dev/null 2>&1; then
        die "Podman is installed, but Docker isn't. This installer needs Docker Engine with the compose plugin, and won't install Docker next to Podman. Install Docker yourself (https://docs.docker.com/engine/install/), or follow the manual steps in docs/setup-guide.md at your own risk."
    fi
    if command -v docker-compose >/dev/null 2>&1; then
        die "docker-compose is installed but the docker command isn't. Fix the Docker install first (https://docs.docker.com/engine/install/), then run this again."
    fi
    install_docker
    command -v docker >/dev/null 2>&1 || die "Docker still isn't available after the install script; see its output above"
fi

docker_bin=$(command -v docker)
if [[ $(readlink -f "$docker_bin") == *podman* ]] || grep -qi podman < <(docker --version 2>&1); then
    unsupported "the docker command here is Podman's Docker emulation, which this setup isn't tested with (named volumes and inline compose configs behave differently)." \
        "Recommended: Docker Engine (https://docs.docker.com/engine/install/). The installer won't replace Podman."
fi
if [[ $docker_bin == /snap/* ]]; then
    unsupported "Docker here is the snap package. Its confinement lets containers use folders under /home only, so the install folder ($INSTALL_DIR) and a photo folder elsewhere may not work." \
        "Recommended: Docker's own packages (https://docs.docker.com/engine/install/), or INSTALL_DIR and PHOTO_DIR under /home. The installer won't touch the snap."
fi

# ---------------------------------------------------------------- docker daemon
docker_err=$(docker info --format '{{.ServerVersion}}' 2>&1 >/dev/null) || true
if ! docker info >/dev/null 2>&1; then
    if [[ $docker_err == *"permission denied"* ]]; then
        die "Docker is installed, but $(id -un) may not use it. Run this again with sudo, or add yourself to the docker group (sudo usermod -aG docker $(id -un), then log out and back in; that group is root-equivalent). The installer doesn't change groups."
    fi
    if (( IS_ROOT )) && command -v systemctl >/dev/null 2>&1 && systemctl cat docker.service >/dev/null 2>&1; then
        say "Docker is installed but not running"
        note "${docker_err:-docker info failed}"
        confirm CHF_START_DOCKER "Start it now and at every boot (systemctl enable --now docker)?" y \
            || die "stopped. Start Docker, then run this again."
        systemctl enable --now docker
        docker info >/dev/null 2>&1 || die "Docker still doesn't answer; see: systemctl status docker"
    else
        die "Docker is installed but doesn't answer: ${docker_err:-docker info failed}. Start it (e.g. sudo systemctl start docker), then run this again."
    fi
fi
docker_os=$(docker info --format '{{.OperatingSystem}}' 2>/dev/null || true)
docker_sec=$(docker info --format '{{join .SecurityOptions ","}}' 2>/dev/null || true)
ROOTLESS=0
if [[ $docker_os == *"Docker Desktop"* ]]; then
    unsupported "this is Docker Desktop, which runs containers in a virtual machine: the photo folder must be shared with it (Settings, Resources, File sharing), and it stops when you log out." \
        "Fine for trying it out. For a server that keeps running, Docker Engine is better."
fi
if [[ $docker_sec == *rootless* ]]; then
    ROOTLESS=1
    unsupported "this is rootless Docker. It works behind your own proxy, but the built-in HTTPS needs ports 80 and 443, which rootless Docker can't open unless net.ipv4.ip_unprivileged_port_start is lowered to 80." \
        "Recommended with rootless Docker: DOMAIN=none and your own proxy, or lower that setting yourself."
fi
note "Docker $(docker version --format '{{.Server.Version}}' 2>/dev/null || echo '?') ($docker_bin)"

# ---------------------------------------------------------------- docker compose
DC=()
compose_found=""
find_compose() {
    local v
    DC=(); compose_found=""
    if v=$(docker compose version --short 2>/dev/null) && [[ -n $v ]]; then
        v=${v#v}
        if version_ge "$v" "$MIN_COMPOSE"; then DC=(docker compose); return; fi
        compose_found="the Docker Compose plugin $v, which is too old"
    fi
    if command -v docker-compose >/dev/null 2>&1 && v=$(docker-compose version --short 2>/dev/null) && [[ -n $v ]]; then
        v=${v#v}
        if [[ $v == 1.* ]]; then
            compose_found="${compose_found:+$compose_found, and }docker-compose $v (version 1, end of life)"
        elif version_ge "$v" "$MIN_COMPOSE"; then
            DC=(docker-compose); return
        else
            compose_found="${compose_found:+$compose_found, and }docker-compose $v, which is too old"
        fi
    fi
}
compose_package() {   # prints a package that provides the compose v2 plugin, if the package manager has one
    local p
    if command -v apt-cache >/dev/null 2>&1; then
        for p in docker-compose-plugin docker-compose-v2; do
            grep -q 'Candidate: [0-9]' < <(apt-cache policy "$p" 2>/dev/null) &&{ echo "apt-get install -y $p"; return; }
        done
    elif command -v dnf >/dev/null 2>&1; then
        dnf -q list docker-compose-plugin >/dev/null 2>&1 && { echo "dnf install -y docker-compose-plugin"; return; }
    fi
    return 0
}
find_compose
if (( ${#DC[@]} == 0 )); then
    say "Docker Compose $MIN_COMPOSE or newer is needed"
    note "Found: ${compose_found:-no Docker Compose}." \
         "docker-compose.yml keeps the Caddy settings inline and its .env optional, which needs Compose $MIN_COMPOSE or newer."
    cmd=""
    (( IS_ROOT )) && cmd=$(compose_package)
    if [[ -n $cmd ]]; then
        note "It can be installed or upgraded from this system's Docker package repository with:" "    $cmd" \
             "This adds the compose v2 plugin; an existing docker-compose v1 stays as it is."
        if confirm CHF_INSTALL_COMPOSE "Run that now?" y; then
            if [[ $cmd == apt-get* ]]; then apt-get update -qq; fi
            $cmd
            find_compose
        fi
    fi
    (( ${#DC[@]} )) || die "install the Docker Compose v2 plugin (https://docs.docker.com/compose/install/linux/; for your user only, it's one file in ~/.docker/cli-plugins/), then run this again."
fi
note "Compose $("${DC[@]}" version --short 2>/dev/null) (${DC[*]})"

# ======================================================================== what's already here
INSTALL_DIR=$(realpath -m "$INSTALL_DIR")
MODE=fresh
if [[ -f $INSTALL_DIR/.env || -f $INSTALL_DIR/docker-compose.yml ]]; then
    MODE=update
elif [[ -d $INSTALL_DIR ]] && other_files "$INSTALL_DIR"; then
    # (a docker-compose.override.yml prepared in advance is fine, e.g. to join a proxy's network)
    die "$INSTALL_DIR exists, isn't empty and isn't a CheapHunter Forecast install. Choose another folder with INSTALL_DIR=..."
fi
probe=$INSTALL_DIR
while [[ ! -d $probe ]]; do probe=$(dirname "$probe"); done
[[ -w $probe ]] || die "can't write to $probe. Run this again with sudo, or choose a folder with INSTALL_DIR=..."

# containers of this compose project, and where they were started from
while IFS='|' read -r cname cdir; do
    [[ -z $cname ]] && continue
    if [[ -n $cdir && $(realpath -m "$cdir") != "$INSTALL_DIR" ]]; then
        die "an install of CheapHunter Forecast already runs from $cdir (container $cname). To update it, run this again with INSTALL_DIR=$cdir. The installer won't take it over from a second folder."
    fi
done < <(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" \
            --format '{{.Names}}|{{.Label "com.docker.compose.project.working_dir"}}')
own=$(docker ps -a --filter "label=com.docker.compose.project=$PROJECT" --format '{{.Names}} ({{.Status}})' | paste -sd, - || true)
others=$(docker ps -a --format '{{.Names}}|{{.Label "com.docker.compose.project"}}' | grep -i cheaphunter \
            | grep -v "|$PROJECT\$" | cut -d'|' -f1 | paste -sd, - || true)
volumes=$(docker volume ls --format '{{.Name}}' | grep '^cheaphunter-' | paste -sd, - || true)
running=$(docker ps -q | wc -l)
own_running=$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" | wc -l)

[[ -n $own ]] && note "This install's containers: $own"
[[ -n $others ]] && warn "other CheapHunter containers exist: $others. They're left alone."
if [[ -n $volumes ]]; then
    note "Existing data volumes: $volumes" "They're kept and reused (the installer never deletes volumes)."
    [[ $MODE == fresh ]] && warn "$INSTALL_DIR is new, but these volumes are from an earlier install: its data (database, token, models) will be used again."
fi
(( running - own_running > 0 )) && note "$((running - own_running)) other container(s) running on this machine; that's fine."

# ======================================================================== the release
[[ $CHF_REF =~ ^[A-Za-z0-9._/-]+$ ]] || die "CHF_REF looks wrong: $CHF_REF"
say "Release $CHF_REF"
dl=$(mktemp -d)
trap 'rm -rf "$dl"' EXIT
src=$CHF_RAW_BASE/$CHF_REF
curl -fsSL "$src/docker-compose.yml" -o "$dl/docker-compose.yml" \
    || die "couldn't download $src/docker-compose.yml. Is $CHF_REF a published release (https://github.com/$REPO/releases), and is the network up? Nothing was changed."
# Release assets can't start with a dot, so the release attaches .env.example as env.example. A git tree (e.g.
# CHF_RAW_BASE=https://raw.githubusercontent.com/<repo>) has .env.example.
curl -fsSL "$src/env.example" -o "$dl/.env.example" 2>/dev/null \
    || curl -fsSL "$src/.env.example" -o "$dl/.env.example" \
    || die "couldn't download $src/env.example (or .env.example)"
if ! grep -q '^services:' "$dl/docker-compose.yml" || ! grep -q 'cheaphunter-forecast' "$dl/docker-compose.yml"; then
    die "the downloaded docker-compose.yml doesn't look right ($CHF_RAW_BASE/$CHF_REF)"
fi
grep -q '^PHOTO_SOURCE=' "$dl/.env.example" || die "the downloaded .env.example doesn't look right"

# ======================================================================== answers
if [[ $MODE == update ]]; then
    say "Found an install in $INSTALL_DIR"
    note "Updating downloads docker-compose.yml for $CHF_REF, pulls the image and restarts the containers." \
         "Your .env and the data volumes are kept."
    [[ -d $INSTALL_DIR/.git ]] && note "This folder is a git checkout from an older installer. Only docker-compose.yml, .env and" \
        ".env.example are used now; the rest can be removed later (keep .env)."
    confirm CHF_UPDATE "Update it?" y || { say "Nothing changed."; exit 0; }
    envfile=$INSTALL_DIR/.env
    [[ -f $envfile ]] || envfile=$dl/.env.example
    DOMAIN=$(get_env DOMAIN "$envfile"); HTTP_PORT=$(get_env HTTP_PORT "$envfile")
    PHOTO_SOURCE=$(get_env PHOTO_SOURCE "$envfile"); PUBLIC_URL=$(get_env PUBLIC_URL "$envfile")
    if [[ -z $HTTP_PORT ]] && grep -q 'HTTP_PORT:-8080' "$INSTALL_DIR/docker-compose.yml" 2>/dev/null; then
        # an older docker-compose.yml published 8080 by default; the new one, 80. Keep this install where it was.
        HTTP_PORT=8080
        KEEP_8080=1
    fi
    [[ -n $HTTP_PORT ]] || { if [[ -n $DOMAIN ]]; then HTTP_PORT=8080; else HTTP_PORT=80; fi; }   # compose's default
else
    say "Settings (Enter accepts the suggestion in brackets)"
    (( INTERACTIVE )) && note "Time zone and camera location are asked on the setup page in your browser, at the end."
    TZ=${TZ:-} LAT=${LAT:-} LON=${LON:-}      # given in the environment: written to .env; otherwise left to setup
    ask PHOTO_SOURCE "Photo source: local:/photos, or rclone:<remote>:<folder> (see docs/sources.md)" "local:/photos"
    if [[ $PHOTO_SOURCE == local:* ]]; then
        ask PHOTO_DIR "Folder on this machine that holds the photos (one subfolder per camera)" "$INSTALL_DIR/photos"
        # absolute, so docker-compose.yml never reads a bare name as a volume name
        if [[ -n $PHOTO_DIR ]]; then PHOTO_DIR=$(realpath -m "$PHOTO_DIR"); fi
    else
        PHOTO_DIR=""     # nothing mounted from the host (docker-compose.yml's empty placeholder volume)
    fi
    ask DOMAIN "HTTPS address: your domain, 'sslip' for a free <ip>.sslip.io name (asks api.ipify.org for this machine's IP), or 'none' (own proxy, Tailscale, home network)" "sslip" required
    HTTP_PORT_GIVEN=${HTTP_PORT:-}
    BIND_ADDR=${BIND_ADDR:-}
    TRUSTED_PROXIES=${TRUSTED_PROXIES:-}
fi

own_proxy() {   # switch a fresh install to the bring-your-own-proxy route
    DOMAIN=none
    BIND_ADDR=127.0.0.1
    TRUSTED_PROXIES=127.0.0.1,172.16.0.0/12
    HTTP_PORT=${HTTP_PORT_GIVEN:-80}
}
if [[ $MODE == fresh ]]; then
    # plain HTTP on 80 by default; with the built-in HTTPS, Caddy has 80 and 443, so the server's own port is 8080
    if [[ -n $DOMAIN && $DOMAIN != none ]]; then HTTP_PORT=${HTTP_PORT_GIVEN:-8080}; else HTTP_PORT=${HTTP_PORT_GIVEN:-80}; fi
fi

# ---------------------------------------------------------------- ports
busy=()
if [[ -n $DOMAIN && $DOMAIN != none ]]; then
    for p in 80 443; do port_busy "$p" && ! port_ours "$p" && busy+=("$p"); done
fi
if (( ${#busy[@]} )); then
    who=$(port_users "${busy[0]}")
    say "Port(s) ${busy[*]} already in use, by $who"
    note "That's usually a reverse proxy you already run (Nginx Proxy Manager, Traefik, nginx, Caddy...)." \
         "The built-in HTTPS needs ports 80 and 443, so it can't run next to it. Recommended: let your proxy do" \
         "HTTPS. Then the server listens on this machine only (127.0.0.1), and you point your proxy at it" \
         "(docs/reverse-proxy.md)."
    if [[ $MODE == update ]]; then
        confirm CHF_PORTS_BUSY_OK "Restart anyway (Caddy won't be able to start until they're free)?" n \
            || die "stopped; nothing was changed. Free ports ${busy[*]}, or set DOMAIN= in $INSTALL_DIR/.env to drop the built-in HTTPS."
    elif confirm CHF_USE_OWN_PROXY "Use your own proxy instead of the built-in HTTPS?" y; then
        own_proxy
    else
        die "stopped; nothing was changed. Free ports ${busy[*]}, or run this again with DOMAIN=none."
    fi
fi
if port_busy "$HTTP_PORT" && ! port_ours "$HTTP_PORT"; then
    who=$(port_users "$HTTP_PORT")
    if [[ $MODE == update ]]; then
        warn "port $HTTP_PORT (HTTP_PORT in .env) is in use by $who"
        confirm CHF_PORTS_BUSY_OK "Restart anyway (the server won't start until it's free)?" n \
            || die "stopped; nothing was changed. Free port $HTTP_PORT or change HTTP_PORT in $INSTALL_DIR/.env."
    else
        say "Port $HTTP_PORT is in use, by $who"
        note "The server's plain HTTP needs a free port on this machine. Port $HTTP_PORT is often taken by a" \
             "reverse proxy (Nginx Proxy Manager, Traefik...) or another web server: that's fine, the server can use" \
             "another port, and your proxy can still forward to it (docs/reverse-proxy.md)."
        free=""
        for p in 8080 8081 8082 8083 8084 8085 8086 8087 8088 8089; do
            if ! port_busy "$p"; then free=$p; break; fi
        done
        if (( ! INTERACTIVE )); then
            [[ -z $HTTP_PORT_GIVEN ]] || die "port $HTTP_PORT (HTTP_PORT) is in use by $who. Set HTTP_PORT to a free port."
            [[ -n $free ]] || die "port $HTTP_PORT is in use by $who, and so are 8080-8089. Set HTTP_PORT to a free port."
            HTTP_PORT=$free
            note "HTTP_PORT=$HTTP_PORT (the first free one; set HTTP_PORT to choose)"
        else
            while port_busy "$HTTP_PORT"; do
                unset HTTP_PORT
                ask HTTP_PORT "Another port for the server's plain HTTP" "${free:-8080}"
                [[ $HTTP_PORT =~ ^[0-9]+$ ]] || HTTP_PORT=${free:-8080}
            done
        fi
    fi
fi

if [[ $MODE == fresh ]]; then
    if [[ $DOMAIN == sslip ]]; then
        ip=$(curl -fsS4 --max-time 10 https://api.ipify.org || true)
        [[ $ip =~ ^[0-9]+(\.[0-9]+){3}$ ]] || die "couldn't find this machine's public IPv4 address; run this again with DOMAIN=your.domain or DOMAIN=none"
        DOMAIN="${ip//./-}.sslip.io"
        note "DOMAIN=$DOMAIN"
    fi
    if [[ $DOMAIN == none ]]; then
        ask PUBLIC_URL "Address CheapHunter will use to reach this server, e.g. https://forecast.example.com or http://192.168.50.50$(port_suffix) (blank: set it later)" ""
        # the server gives the full warning (pairing.url_warning); this is a heads-up
        if [[ -n $PUBLIC_URL && $PUBLIC_URL != https://?* ]]; then
            warn "PUBLIC_URL isn't https://, so the token travels unencrypted. See docs/reverse-proxy.md"
        fi
    else
        PUBLIC_URL="https://$DOMAIN"
        BIND_ADDR=127.0.0.1              # plain HTTP only reachable through Caddy
        TRUSTED_PROXIES=172.16.0.0/12
        (( ROOTLESS )) && warn "rootless Docker: Caddy needs ports 80 and 443 (see above)"
    fi
fi
[[ $DOMAIN == none ]] && DOMAIN=""
PROFILE=()
[[ -n $DOMAIN ]] && PROFILE=(--profile https)

# ---------------------------------------------------------------- summary
if [[ $MODE == fresh ]]; then
    say "About to"
    note "- create $INSTALL_DIR with docker-compose.yml and .env.example from release $CHF_REF" \
         "- write $INSTALL_DIR/.env: PHOTO_SOURCE=$PHOTO_SOURCE${TZ:+ TZ=$TZ}${LAT:+ LAT=$LAT LON=$LON}" \
         "  DOMAIN=${DOMAIN:-(none)} PUBLIC_URL=${PUBLIC_URL:-(not set)} HTTP_PORT=$HTTP_PORT ${BIND_ADDR:+BIND_ADDR=$BIND_ADDR}"
    [[ $PHOTO_SOURCE == local:* && -n $PHOTO_DIR && ! -d $PHOTO_DIR ]] && note "- create the photo folder $PHOTO_DIR"
    if [[ -n $DOMAIN ]]; then
        note "- pull the server image and caddy:2, and start both: Caddy on ports 80 and 443, which asks Let's" \
             "  Encrypt for a certificate for $DOMAIN"
    else
        note "- pull the server image and start it on ${BIND_ADDR:-0.0.0.0}:$HTTP_PORT (no built-in HTTPS)"
    fi
    vols=cheaphunter-forecast-data; [[ -z $PHOTO_DIR ]] && vols+=", cheaphunter-no-photos (empty, mounted at /photos)"
    note "- create the Docker volumes $vols${DOMAIN:+, cheaphunter-caddy-data and cheaphunter-caddy-config}, unless they're already there"
    confirm CHF_YES "Go ahead?" y || die "stopped; nothing was changed"
fi

# ======================================================================== files
mkdir -p "$INSTALL_DIR"
cd "$INSTALL_DIR"
if [[ -f docker-compose.yml ]] && ! cmp -s docker-compose.yml "$dl/docker-compose.yml"; then
    cp docker-compose.yml docker-compose.yml.old
    note "The previous docker-compose.yml is saved as docker-compose.yml.old. Put your own changes in docker-compose.override.yml."
fi
cp "$dl/docker-compose.yml" "$dl/.env.example" .

if [[ $MODE == fresh ]]; then
    cp .env.example .env
    chmod 600 .env
    owner=${SUDO_USER:-$(id -un)}
    if (( ! IS_ROOT )) || [[ $owner != root ]]; then
        set_env PUID "$(id -u "$owner")"; set_env PGID "$(id -g "$owner")"
    fi
    [[ -n $TZ ]] && set_env TZ "$TZ"
    [[ -n $LAT && -n $LON ]] && { set_env LAT "$LAT"; set_env LON "$LON"; }
    set_env PHOTO_SOURCE "$PHOTO_SOURCE"
    if [[ $PHOTO_SOURCE == local:* && -n $PHOTO_DIR ]]; then
        mkdir -p "$PHOTO_DIR"
        set_env PHOTO_DIR "$PHOTO_DIR"
    fi
    set_env DOMAIN "$DOMAIN"
    set_env PUBLIC_URL "${PUBLIC_URL:-}"
    set_env HTTP_PORT "$HTTP_PORT"
    [[ -n ${BIND_ADDR:-} ]] && set_env BIND_ADDR "$BIND_ADDR"
    # SFTP inbox: off the network unless the server is on the home network (it is off by default anyway)
    [[ ${BIND_ADDR:-} == 127.0.0.1 ]] && set_env SFTP_BIND_ADDR 127.0.0.1
    [[ -n ${TRUSTED_PROXIES:-} ]] && set_env TRUSTED_PROXIES "$TRUSTED_PROXIES"
else
    [[ -f .env ]] || { cp .env.example .env; chmod 600 .env; }
    new=$(grep -o '^[A-Z_][A-Z0-9_]*=' .env.example | tr -d = | while read -r k; do
        grep -q "^$k=" .env || printf '%s ' "$k"; done)
    [[ -n $new ]] && note "New settings in .env.example that your .env doesn't have (the defaults apply): $new"
    if [[ ${KEEP_8080:-0} == 1 ]]; then
        set_env HTTP_PORT 8080
        note "HTTP_PORT=8080 written to .env: the server stays on port 8080, as before (the new default is 80)."
    fi
fi
"${DC[@]}" "${PROFILE[@]}" config -q || die "docker compose doesn't accept the settings in $INSTALL_DIR/.env (see above)"

# ======================================================================== start
image=$("${DC[@]}" config --images 2>/dev/null | grep cheaphunter-forecast | head -n1 || true)
if [[ ${CHF_SKIP_PULL:-0} == 1 ]]; then
    docker image inspect "$image" >/dev/null 2>&1 || die "CHF_SKIP_PULL=1, but $image isn't on this machine"
    note "Using $image from this machine (CHF_SKIP_PULL=1)"
else
    say "Downloading the images"
    "${DC[@]}" pull forecast || die "couldn't download the server image $image. Either nothing is published for this release yet (the installer never builds one on your machine), or the network is down. Your .env is saved in $INSTALL_DIR; run this again later."
    if [[ -n $DOMAIN ]]; then "${DC[@]}" "${PROFILE[@]}" pull caddy || die "couldn't download the Caddy image"; fi
fi

say "Starting"
"${DC[@]}" "${PROFILE[@]}" up -d

say "Waiting for the server"
healthy=0
for _ in $(seq "${CHF_WAIT_TRIES:-60}"); do
    if "${DC[@]}" exec -T forecast python -c \
        "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('LISTEN_PORT', '80'), timeout=2)" >/dev/null 2>&1
    then healthy=1; break; fi
    sleep 2
done
if (( ! healthy )); then
    "${DC[@]}" logs --tail 30 forecast || true
    die "the server didn't come up; see the logs above (cd $INSTALL_DIR && ${DC[*]} logs forecast)"
fi

if [[ ${PHOTO_SOURCE:-} == rclone:* ]] && ! "${DC[@]}" exec -T forecast test -s /data/rclone/rclone.conf; then
    echo
    say "Connect your cloud folder in the web app (Settings, Photo source), or with:"
    echo "    cd $INSTALL_DIR && ${DC[*]} run --rm forecast rclone config --config /data/rclone/rclone.conf"
fi
# The detection models (about 390 MB) aren't in the image: offer to download them from this project's GitHub
# release (`chforecast models download` checks their SHA-256). CHF_MODELS=download or skip answers up front.
mrc=0
"${DC[@]}" exec -T forecast chforecast models status >/dev/null 2>&1 || mrc=$?
if (( mrc == 2 )); then
    models=${CHF_MODELS:-}
    if [[ -z $models ]] && (( INTERACTIVE )); then
        echo
        say "The detection models aren't installed yet"
        note "The server finds animals with MegaDetector (Microsoft AI for Good Lab, Apache-2.0) and tells species apart" \
             "with BioCLIP 2 (Imageomics Institute, MIT). This project publishes them, converted to ONNX, on its GitHub" \
             "releases models-v1 and models-v2 (about 390 MB). Nothing about you is sent. You can also do it later in the web app."
        printf 'Download them now? [Y/n]: ' >&2
        ans=""; read -r -u 3 ans || true
        [[ ${ans,,} == n* ]] && models=skip || models=download
    fi
    case ${models:-skip} in
        download|1|yes)
            say "Downloading the detection models (about 390 MB from github.com)"
            if "${DC[@]}" exec -T forecast chforecast models download; then
                note "Installed. The server starts using them within a minute."
            else
                warn "the model download didn't finish; run it again later (it carries on where it stopped):"
                echo "    cd $INSTALL_DIR && ${DC[*]} exec forecast chforecast models download"
            fi ;;
        skip|0|no)
            note "Models not downloaded. Photos wait in the queue until they are: press Download models in the setup page" \
                 "(or Settings), or run: cd $INSTALL_DIR && ${DC[*]} exec forecast chforecast models download" ;;
        *) warn "CHF_MODELS=$models: expected download or skip; not downloading" ;;
    esac
fi
if [[ -n $DOMAIN ]]; then
    echo "Ports 80 and 443 must be open to this machine for the HTTPS certificate (check your provider's firewall)."
fi

# A new server is set up in the browser: show its setup link (and QR code). Exit 3: it's set up already, so show
# the pairing QR code for the CheapHunter app, as before.
base=""
if [[ -z ${PUBLIC_URL:-} && ${BIND_ADDR:-} != 127.0.0.1 ]]; then
    ip_here=$(lan_ip)
    [[ -n $ip_here ]] && base="http://$ip_here$(port_suffix)"
fi
rc=0
"${DC[@]}" exec -T forecast chforecast setup-link ${base:+--base "$base"} || rc=$?
if (( rc == 3 )); then
    "${DC[@]}" exec -T forecast chforecast pair || true
elif (( rc != 0 )); then
    warn "couldn't get the setup link from the server; see: cd $INSTALL_DIR && ${DC[*]} logs forecast"
elif [[ ${BIND_ADDR:-} == 127.0.0.1 && -z ${PUBLIC_URL:-} ]]; then
    note "The server only listens on this machine (127.0.0.1:$HTTP_PORT): open the link through your proxy's address."
fi
echo
echo "Dashboard: ${PUBLIC_URL:-${base:-http://<this-machine>$(port_suffix)}}/"
echo "Folder:    $INSTALL_DIR    Logs: ${DC[*]} logs -f    Update: run the installer one-liner again"
}
