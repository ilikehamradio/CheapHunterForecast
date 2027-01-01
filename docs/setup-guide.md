# Setup guide

> **New to this? [Start here: pick your setup, one step per page, with screenshots →](install/start.md)** A
> Raspberry Pi, the Linux installer, Docker Compose, Portainer, a cloud server, or Windows and Mac. This page is the
> reference: every detail in one place.

This guide takes you from nothing to a working forecast on your phone. Pick **one** route in step 1 (a Raspberry Pi at home is the simplest),
then do the rest in order.

- [1. Install the server](#1-install-the-server)
  - [**Recommended: a Raspberry Pi at home**](#recommended-a-raspberry-pi-at-home), with a USB drive for photos
  - [Route A: a fresh cloud VM, with built-in HTTPS](#route-a-a-fresh-cloud-vm-with-built-in-https)
  - [Route B: behind a reverse proxy you already run](#route-b-behind-a-reverse-proxy-you-already-run)
  - [Route C: a box on your home network (Raspberry Pi, old PC, NAS)](#route-c-a-box-on-your-home-network)
  - [Route D: just Docker, no settings (a NAS app store, your own compose file)](#route-d-just-docker-no-settings)
  - [Portainer (stacks)](#portainer-stacks)
- [First run: set it up in the browser](#first-run-set-it-up-in-the-browser): open the setup page, then
  [location](#step-1-of-7-where-are-your-cameras), [time zone](#step-2-of-7-your-time-zone),
  [address](#step-3-of-7-your-servers-address), [photos](#step-4-of-7-your-photos),
  [animals](#step-5-of-7-which-animals-live-where-your-cameras-are),
  [models](#step-6-of-7-animal-detection-download-the-models), [admin access key](#step-7-of-7-save-your-admin-access-key)
- [2. Connect your photos](#2-connect-your-photos)
  - [A folder on the machine, or a NAS share](#a-folder-on-the-machine-or-a-nas-share)
  - [Photos from cloud storage (your NAS, Nextcloud, S3, Google Drive, OneDrive)](#photos-from-cloud-storage)
- [3. Install the models](#3-install-the-models)
  - [Instead: build or copy them yourself](#instead-build-or-copy-them-yourself-offline-servers)
  - [Advanced: models from a host folder](#models-in-a-folder-on-the-host)
- [4. Sign in to the web app](#4-sign-in-to-the-web-app)
- [5. Pair the CheapHunter app](#5-pair-the-cheaphunter-app)
- [6. Share with someone (optional)](#6-share-with-someone-optional)
- [7. Storage on the server: drive, SFTP inbox, SD cards](#7-storage-on-the-server-drive-sftp-inbox-sd-cards)
  - [The photo drive](#the-photo-drive) · [SFTP inbox](#sftp-inbox-copy-from-your-phone-or-computer) ·
    [SD-card import](#sd-card-import)
- [Backups](#backups) · [Updates](#updates) · [Installer reference](#installer-reference) ·
  [Building from source](#building-from-source) · [Releasing](#releasing) · [Troubleshooting](#troubleshooting) ·
  [Why SQLite](#why-sqlite)

You need a 64-bit Linux machine (x86 or ARM) that can run Docker: a $5-a-month cloud VM, a Raspberry Pi 5 (64-bit
OS), an old PC or a NAS that runs containers. 2 GB of memory is enough to start. All commands below run on that
machine, in a terminal (over SSH for a VM).

> **Status:** early development. Releases are published: the installer downloads everything, and the server image
> is `ghcr.io/ilikehamradio/cheaphunter-forecast:<version>` (the versions are on the
> [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page). The installer, Docker Compose and
> Portainer steps were run in throwaway virtual machines.
>
> **Rather build the image yourself?** On the server with [Building from source](#building-from-source) (Docker
> Compose), or for Portainer on your own computer, sent to the server over SSH
> ([Portainer: build the image first](#if-no-release-is-published-yet-build-the-image-first)). Everything after
> that is the same. If something here doesn't match what you see, please open an issue.

## 1. Install the server

Routes A to D end up with the same thing: an install folder (`/opt/cheaphunter-forecast`) holding
**`docker-compose.yml`** and an optional **`.env`**, the server image from `ghcr.io`, and the Docker volumes for its
data. The installer only automates the manual steps: it downloads those two files from a release, fills in `.env`
from your answers, and runs `docker compose pull`, `docker compose up -d` and
`docker compose exec forecast chforecast setup-link`. No git, no source code on the server, and nothing is built
there. Either way you need **Docker Compose 2.24 or newer** (`docker compose version`); the installer checks.
[Portainer](#portainer-stacks) needs none of that: you paste a stack into its web page, and the same volume holds
the data.

**No settings are required.** A new server starts with none, prints a setup link to its log, and you finish in the
browser ([First run](#first-run-set-it-up-in-the-browser)): location, time zone, address, photos. Everything in
`.env` is optional and only gives starting values.

The server listens on **port 80** in its container, and `docker-compose.yml` publishes it on the host's port 80
(`HTTP_PORT` changes that; with the built-in HTTPS it's 8080 on 127.0.0.1, because Caddy has 80 and 443).

### Recommended: a Raspberry Pi at home

The simplest server: a Raspberry Pi on your home Wi-Fi, with a USB stick or an external hard disk for the photos.
Photos get onto it three ways, all set up on its web page: from a folder or cloud storage as usual, **from your phone or
computer over the built-in SFTP inbox**, or **by putting a camera's SD card into the Pi** (it copies the card by
itself). The phone app shows copies as they happen. Everything runs in Docker with named volumes: nothing else is
installed or set up on the Pi.

**What to buy**

- A **Raspberry Pi 5** (4 GB or 8 GB) or a **Pi 4** (4 GB or more), its official power supply (Pi 5: the 27 W one,
  so USB drives get enough power), and a case with a fan or heatsink.
- A **microSD card** for the Pi's own system, 32 GB or more (an "A2" card is faster).
- **Storage for the photos:** a USB 3 flash drive (128 GB or more) or an external hard disk or SSD. A 2.5-inch disk
  that runs from USB power is fine on a Pi 5; on a Pi 4 a big disk may need its own power supply or a powered hub.
- For SD-card import: a **USB SD-card reader** (USB 3). The Pi's own card slot holds its system card.

**1. Put Raspberry Pi OS on the system card.** On your computer, install
[Raspberry Pi Imager](https://www.raspberrypi.com/software/). Choose your Pi, then **Raspberry Pi OS Lite
(64-bit)** (under "Raspberry Pi OS (other)"; Lite has no desktop, which also means nothing opens your SD cards
behind the server's back), and the card. When it asks to apply OS customization, set a host name (say `trailcam`),
a user name and password, your Wi-Fi (or use a network cable), your time zone, and under **Services** turn on
**SSH**. Write it, put the card in the Pi, and power it on. A 32-bit OS doesn't work.

**2. Give the Pi a fixed address** in your router (a "DHCP reservation"), e.g. `192.168.50.50`, so the phone app
and SFTP apps always find it. Then connect from your computer: `ssh you@trailcam.local` (or `ssh you@192.168.50.50`).

**3. Install Docker**, the official way, with Docker's own install script (it sets up Docker's package repository;
see [Docker's Debian instructions](https://docs.docker.com/engine/install/debian/), which Raspberry Pi OS 64-bit
follows):

```sh
curl -fsSL https://get.docker.com -o get-docker.sh
sudo sh get-docker.sh
sudo usermod -aG docker $USER      # then log out and back in, so docker works without sudo
docker compose version             # 2.24 or newer
```

(The installer in Route C does this step for you, after asking, if you prefer it.) **Portainer** is optional: if
you like a web page for Docker, install it as on [portainer.io](https://docs.portainer.io/start/install-ce) and use
the stack in step 5 there.

**4. Get the drive ready.** The server finds the drive by its **name: `CHFPHOTOS`**. Renaming keeps everything on it:

- **Windows:** plug it in, open File Explorer → This PC, right-click the drive → **Rename**, type `CHFPHOTOS`.
- **Mac:** click the drive's name in the Finder sidebar (or select it and press Return), type `CHFPHOTOS`.

Note how it's formatted (Windows: right-click → Properties → File system; Mac: Disk Utility): **exFAT** (most USB
sticks and drives, and the best choice), **FAT32**, **NTFS** or **ext4**. A brand-new drive that's NTFS or Mac-only
(APFS, Mac OS Extended)? Format it as exFAT first, **which erases it**: Windows: right-click → **Format** → File
system **exFAT**, Volume label `CHFPHOTOS`. Mac: Disk Utility → select the drive → **Erase** → Format **ExFAT**,
Name `CHFPHOTOS`. Then plug it into the Pi (a blue USB 3 port).

**5. Start the server**, in a folder of its own on the Pi:

```sh
mkdir ~/cheaphunter && cd ~/cheaphunter
curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/docker-compose.yml
printf 'DRIVE=photo-drive\nDRIVE_FS=exfat\n' > .env     # vfat for FAT32, ntfs3 for NTFS, ext4 (+ DRIVE_OPTIONS=noatime)
docker compose --profile sdcard up -d                    # leave out --profile sdcard if you don't want SD-card import
docker compose logs forecast                             # shows the setup link
```

`DRIVE=photo-drive` tells Docker to mount the drive named `CHFPHOTOS` itself, as a named volume (the
`photo-drive` volume in `docker-compose.yml`): nothing is added to the Pi's own settings. **Plug the drive in before
starting**: without it the server won't start (`docker compose logs` says the device is missing). `--profile sdcard`
also starts the small SD-card add-on ([SD-card import](#sd-card-import) explains what it may do). In Portainer:
**Stacks → Add stack**, paste `docker-compose.yml`, add the environment variables `DRIVE=photo-drive` and
`DRIVE_FS=exfat`, and to include SD-card import, also add `COMPOSE_PROFILES=sdcard`.

**6. First run.** Open `http://192.168.50.50/` from a phone or computer on the same Wi-Fi and follow the
[setup page](#first-run-set-it-up-in-the-browser). On a Pi it has one more step, **Use an external drive for
photos**: when it shows your drive, tap **Read photos from the drive**, then **Continue**. Then [pair the app](#5-pair-the-cheaphunter-app),
and turn on the [SFTP inbox](#sftp-inbox-copy-from-your-phone-or-computer) or [SD-card import](#sd-card-import) in
Settings if you want them. Everything about plain `http://` at home in [Route C](#route-c-a-box-on-your-home-network)
applies here too.

![The setup page on a Raspberry Pi with no drive yet, Use an external drive for photos: the steps to rename a USB drive CHFPHOTOS and add it, and Skip for now](images/setup-storage.webp)

### Route A: a fresh cloud VM, with built-in HTTPS

Best if you don't already run a web server. You get a real `https://` address with a free certificate, without
buying a domain.

1. **Create the VM.** Debian or Ubuntu, 1 or 2 CPUs, 2 GB of memory, 20 GB of disk.
2. **Open ports 80 and 443** in your provider's firewall (often called "security group" or "firewall rules").
   Let's Encrypt needs both to issue the certificate. Don't open 8080. (The installer doesn't touch firewalls.)
3. **Run the installer:**

   ```sh
   curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
   ```

   Prefer to read it first? Download it, look it over, then run `sudo bash install.sh`.

4. **Answer the questions.** Press Enter to accept the suggestion in brackets.

   | Question | What to enter |
   |---|---|
   | Install Docker now? | Only asked if Docker isn't installed. Yes installs it with Docker's official script (get.docker.com). |
   | Photo source | Press Enter for `local:/photos` now. You can connect cloud storage later on the web page ([step 2](#2-connect-your-photos)). |
   | Folder that holds the photos | Press Enter for the suggestion, or give a folder on this machine. |
   | HTTPS address | Press Enter for **`sslip`**: a free name like `203-0-113-5.sslip.io` made from the VM's public IP. Or type your own domain, e.g. `forecast.example.com` (point its DNS A record at the VM first). |
   | Go ahead? | It lists what it's about to do first. |

   It writes the settings to `/opt/cheaphunter-forecast/.env`, starts the server with Caddy (which gets the
   certificate), and prints the setup link. Time zone and location are asked on the setup page.

5. **What you should see** at the end: the setup link, a QR code of it, and lines like

   ```
       https://203-0-113-5.sslip.io/setup?code=7KQ-M3X-9TD
   Setup code: 7KQ-M3X-9TD (works once). ...
   Dashboard: https://203-0-113-5.sslip.io/
   ```

   Open the link (or scan the QR code with your phone's camera) and follow
   [First run](#first-run-set-it-up-in-the-browser). The installer offers to download the detection models
   first (say yes); if you skipped that, press **Download models** in the setup page ([step 3](#3-install-the-models)).

The installer is safe to run again: that's how you [update](#updates). It keeps your `.env` and your data. What it
checks and asks, and how to answer everything up front (`curl ... | sudo DOMAIN=forecast.example.com ... bash`), is
in the [installer reference](#installer-reference).

About sslip.io: it's a free public DNS service that turns `203-0-113-5.sslip.io` into the address `203.0.113.5`. It
only answers DNS lookups; your traffic goes straight to your VM. To find the VM's public IP, the installer asks
`api.ipify.org` once. If you'd rather not rely on either, use your own domain. These services, their terms and
what they're sent are listed in [data-sources.md](data-sources.md).

From now on, run the `docker compose` commands in this guide from the install folder:

```sh
cd /opt/cheaphunter-forecast
```

With built-in HTTPS, add `--profile https` whenever you run `docker compose up -d`, so Caddy keeps running:
`docker compose --profile https up -d`.

### Route B: behind a reverse proxy you already run

If you already run Nginx Proxy Manager, Traefik, Caddy, nginx/SWAG, a Cloudflare Tunnel or Tailscale, let it
handle HTTPS and skip the built-in Caddy. (The installer notices when ports 80 and 443 are taken and offers this
route itself.)

1. **Install Docker** with the Compose plugin, if it isn't there yet. `docker compose version` should print 2.24
   or newer.
2. **Download the two files** from the newest release (the version is on the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page; a release attaches
   `.env.example` as `env.example`, because release files can't start with a dot):

   ```sh
   VERSION=v0.1.61
   sudo mkdir -p /opt/cheaphunter-forecast && cd /opt/cheaphunter-forecast
   sudo curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/docker-compose.yml
   sudo curl -fsSL -o .env.example https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/env.example
   sudo cp .env.example .env && sudo chmod 600 .env
   sudo nano .env
   ```

3. **Fill in `.env`**, if you like (every line is optional; the setup page asks for location, time zone and
   address):

   ```sh
   PUBLIC_URL=https://forecast.example.com     # the address your proxy serves: the setup link uses it
   PHOTO_DIR=/srv/trailcam                     # folder with one subfolder per camera, if local
   BIND_ADDR=127.0.0.1                         # if the proxy runs on this same machine
   HTTP_PORT=8080                              # if port 80 on this machine is taken (by the proxy, say)
   ```

   Leave `DOMAIN` empty. `TRUSTED_PROXIES` already covers the private address ranges, so a proxy in Docker or on
   your network is trusted as it is.

4. **Start it:**

   ```sh
   sudo docker compose pull
   sudo docker compose up -d
   ```

5. **Point your proxy at it**: `forecast:80` on a shared Docker network (or the container's name,
   `cheaphunter-forecast-forecast-1`), or `127.0.0.1:HTTP_PORT` from a proxy on the host. Step-by-step
   for each proxy, including Access Lists and SSO, is in **[docs/reverse-proxy.md](reverse-proxy.md)**. Changes such
   as joining the proxy's network go in a `docker-compose.override.yml` next to `docker-compose.yml`, so updates can
   replace `docker-compose.yml` without losing them.
6. **Check it:** `https://forecast.example.com/api/v1/health` in a browser should show `{"ok":true,...}`.
7. **Set it up:** `sudo docker compose logs forecast` shows the setup link
   (`https://forecast.example.com/setup?code=...`); see [First run](#first-run-set-it-up-in-the-browser).

The installer can do steps 1 to 4 for you: run it as in Route A and answer **`none`** at the HTTPS question. It
then asks for your `PUBLIC_URL` and doesn't start Caddy.

### Route C: a box on your home network

A Raspberry Pi 5 (64-bit Raspberry Pi OS), an old PC or a NAS at home, reached over plain `http://` on your own
Wi-Fi. Simplest to set up; the app can reach it only when your phone is on your home network (or over a VPN such
as Tailscale).

1. **Give the box a fixed address** on your network (a DHCP reservation in your router), e.g. `192.168.50.50`.
2. **Install** with the installer and answer **`none`** at the HTTPS question, then give
   `http://192.168.50.50` as the address (or leave it blank: the setup page fills it in):

   ```sh
   curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
   ```

   Or by hand, as in [Route D](#route-d-just-docker-no-settings). If port 80 is taken on the box, the installer asks
   for another port (say 8080); the address is then `http://192.168.50.50:8080`.
3. **What you should see:** the setup link. Open `http://192.168.50.50/` from a phone or computer on the same
   Wi-Fi: on your home network the setup page works without the code. Later you'll see a warning that
   `PUBLIC_URL is plain http:// on your home network`. That warning is expected here: on plain http your token
   travels unencrypted on your own network, which is a small risk at home. Don't forward the server's port on your
   router to the internet. If you later want to reach it from
   anywhere, use Tailscale Serve (it gives you an `https://` address; see
   [reverse-proxy.md](reverse-proxy.md#tailscale-only-nothing-public)) instead.

**Keep Docker's data on the box's own disk.** On a NAS, run the container on the NAS itself, with Docker's data on
its internal disks; don't put the data volume on a share mounted over SMB/CIFS or NFS from another machine (SQLite's
locking and WAL mode aren't reliable there: see [Why SQLite](#why-sqlite)). Photos on a share are fine.

The image is published for 64-bit ARM too, so a Pi downloads it like any other machine. Processing photos is slower
on a Pi than on a PC, but it keeps up with a few cameras. A 32-bit OS isn't supported.

### Route D: just Docker, no settings

For a NAS's container app, or anyone who'd rather write the compose file themselves. **Using Portainer?** Its
section, with ready-made stacks, is next: [Portainer (stacks)](#portainer-stacks). This is the whole thing:

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.61
    restart: unless-stopped
    ports:
      - "80:80"                      # or "8080:80" if port 80 is taken
    volumes:
      - forecast-data:/data
      - photos:/drive
      - /path/to/your/photos:/photos:ro    # optional: one folder per camera inside
    # networks: [your-proxy-network] # optional: the network your reverse proxy (e.g. NPM) is on; declare it
    #                                # external too, as in Portainer Stack 1, and forward the proxy to forecast:80
volumes:
  forecast-data:
    name: cheaphunter-forecast-data  # the name the rest of this guide uses
  photos:
    name: cheaphunter-internal-storage
```

No release published yet? Build the image first ([Building from source](#building-from-source), or
`docker build -t cheaphunter-forecast:latest .` in a clone of the repo) and use `image: cheaphunter-forecast:latest`
with `pull_policy: never`.

Start it, then read the setup link from its log:

```sh
docker compose up -d
docker compose logs forecast
```

The log shows a link like `http://YOUR-SERVER-ADDRESS/setup?code=7KQ-M3X-9TD`: put your server's address in it
(e.g. `http://192.168.50.50/setup?code=7KQ-M3X-9TD`). Every setting from `.env.example` still works as an
`environment:` entry if you want one, but none is needed. Set `PUBLIC_URL` and the log shows the whole link and a
QR code.

The server runs as user 1000, not root, and listens on port 80 inside the container: Docker allows that by default
(it sets `net.ipv4.ip_unprivileged_port_start=0` in containers). On a runtime that doesn't, such as some Podman
setups, add `sysctls: {net.ipv4.ip_unprivileged_port_start: 0}` to the service (the published
`docker-compose.yml` has it), or set `LISTEN_PORT=8080` and publish `"80:8080"` instead.

### Portainer (stacks)

[Portainer](https://www.portainer.io/) runs the server as a **stack**: a compose file you paste into its web page.
No terminal is needed for the stack itself, and **no settings**: you set the server up in the browser afterward.
**Nothing is kept on the server's own file system:** everything the server keeps, the models included, goes in
the Docker volume `cheaphunter-forecast-data`, and photos kept on the server (uploads, the SFTP inbox, SD cards) in
`cheaphunter-internal-storage`. No folder needs to be created on the host. (The one exception is
[Stack 2](#stack-2-a-photo-folder-behind-a-reverse-proxy), which mounts your photo folder, because that's where the
photos are.)

1. [Get the image](#portainer-step-1-the-image) (once releases are published, Portainer downloads it by itself).
2. Pick the stack that fits, below, and change the marked lines.
3. In Portainer: **Stacks → Add stack**, name it `cheaphunter-forecast`, choose **Web editor**, paste the stack.
   **Leave the "Environment variables" section empty**: nothing is needed there. Click **Deploy the stack**.
4. [Set up the reverse proxy](#portainer-nginx-proxy-manager) (if you use one), then
   [open the setup link](#portainer-the-setup-link).
5. [Connect your photos](#photos-from-cloud-storage) and press [Download models](#portainer-models).

| Your situation | Stack |
|---|---|
| Photos in cloud storage (your NAS, Nextcloud, S3, Google Drive, OneDrive), and a reverse proxy in Docker (Nginx Proxy Manager, Traefik...) | [Stack 1](#stack-1-cloud-photos-behind-a-reverse-proxy) |
| Photos in a folder on this machine or a NAS share, and a reverse proxy in Docker | [Stack 2](#stack-2-a-photo-folder-behind-a-reverse-proxy) |
| No reverse proxy: reach it at `http://192.168.50.50` on your home network | [Stack 3](#stack-3-no-reverse-proxy-port-80) |

<a id="portainer-step-1-the-image"></a>

#### Step 1: the image

**Releases published (the normal case).** The stacks below use the published image,
`ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.61`. Change `0.1.61` to the newest version on the
[Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page. Portainer downloads it when you
deploy.

#### If no release is published yet: build the image first

Before the first release there is no image to download, and Portainer's stack editor can't build one from the
source code. Build it on your own computer (it needs Docker and `git`, and takes a few minutes), then send it
straight to the server's Docker over SSH. No source code, and no image file, is left on the server:

```sh
git clone https://github.com/ilikehamradio/CheapHunterForecast && cd CheapHunterForecast
docker build -t cheaphunter-forecast:latest .
docker save cheaphunter-forecast:latest | ssh you@server 'docker load'
```

- `you@server` is your SSH login on the Portainer machine. That account must be able to run `docker` without
  `sudo` (it's in the `docker` group), because `sudo` can't ask for a password in the middle of a pipe.
- Build for the server's processor. If your computer is x86 and the server is ARM (a Raspberry Pi, many NAS
  boxes), build with `docker buildx build --platform linux/arm64 -t cheaphunter-forecast:latest --load .`
  instead (and `linux/amd64` the other way round).

Then, in the stack you paste, replace the `image:` line with these two lines, so Portainer uses the image you sent
and doesn't look for it online:

```yaml
    image: cheaphunter-forecast:latest
    pull_policy: never
```

Once releases are published, switch to the published image: see
[Updating the stack](#portainer-updating-the-stack). (You can also build on the server itself, with the same
`git clone` and `docker build` there, but that leaves the source code on the server.)

#### Stack 1: cloud photos, behind a reverse proxy

Photos come from cloud storage you connect later on the web page, so no photo folder is mounted: `/photos` is an
empty placeholder volume. The reverse proxy (Nginx Proxy Manager, say) reaches the server over a shared Docker
network, so no port is published on the host.

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.61   # the newest version on the Releases page
    container_name: cheaphunter-forecast     # what your proxy forwards to (you may change it)
    restart: unless-stopped
    volumes:
      - forecast-data:/data                  # settings, results and models: keep this volume
      - photos:/drive                        # photos kept on this server (uploads, SD cards): keep it too
      - no-photos:/photos:ro                 # stays empty: the photos come from the cloud
    networks:
      - your-proxy-network                   # the network your reverse proxy (e.g. NPM) is on: change it here...
networks:
  your-proxy-network:                        # ...and here
    external: true
volumes:
  forecast-data:
    name: cheaphunter-forecast-data
  photos:
    name: cheaphunter-internal-storage
  no-photos:
    name: cheaphunter-no-photos
```

- **`your-proxy-network`** is a placeholder: put the name of the Docker network your reverse proxy is on, in both
  places. To find it, look in Portainer under **Networks**, or run `docker network ls` on the server (a proxy
  deployed as a stack named `npm` is usually on `npm_default`; **Containers →** your proxy shows its networks
  under **Connected networks**). Have none yet? Make one for proxied apps (**Networks → Add network**, any name,
  driver `bridge`; or `docker network create <name>`), and connect the proxy's container to it too
  (**Containers →** your proxy **→ Connected networks → Join a network**). The stack fails with
  `network your-proxy-network declared as external, but could not be found` until the name matches a network that
  exists.
- **`cheaphunter-forecast`** is this project's default container name. It's the host name your proxy forwards to,
  and the name the commands below use. You may change it; then use your name in those places too.
- **No `environment:` section and no host folders:** every setting is made on the web page, and the models go in the
  data volume ([below](#portainer-models)).

#### Stack 2: a photo folder, behind a reverse proxy

The same, with your photo folder (one subfolder per camera) mounted read-only. Change `/path/to/photos` to the
folder on the server; a NAS share must be mounted on the server first. This folder is the only thing from the
host in the stack: the photos live there.

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.61   # the newest version on the Releases page
    container_name: cheaphunter-forecast     # what your proxy forwards to (you may change it)
    restart: unless-stopped
    volumes:
      - forecast-data:/data                  # settings, results and models: keep this volume
      - photos:/drive                        # photos kept on this server (uploads, SD cards): keep it too
      - /path/to/photos:/photos:ro           # your photo folder, read-only: one subfolder per camera
    networks:
      - your-proxy-network                   # the network your reverse proxy (e.g. NPM) is on: change it here...
networks:
  your-proxy-network:                        # ...and here
    external: true
volumes:
  forecast-data:
    name: cheaphunter-forecast-data
  photos:
    name: cheaphunter-internal-storage
```

The server runs as user 1000, so the photos must be readable by that user (they usually are: `ls -ln` shows the
owner's number). If they belong to another user, add `environment: {PUID: "1001", PGID: "1001"}` (their numbers)
to the service to run the server as that user, and use the same numbers in the models command below.

#### Stack 3: no reverse proxy, port 80

For a server on your home network, reached over plain `http://` at its address (see
[Route C](#route-c-a-box-on-your-home-network) for what that means). Port 80 on the server is published; use
`"8080:80"` if something else already has port 80, and the address becomes `http://192.168.50.50:8080`.

```yaml
services:
  forecast:
    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.61   # the newest version on the Releases page
    container_name: cheaphunter-forecast
    restart: unless-stopped
    ports:
      - "80:80"                              # or "8080:80" if port 80 is taken
    volumes:
      - forecast-data:/data                  # settings, results and models: keep this volume
      - photos:/drive                        # photos kept on this server (uploads, SD cards): keep it too
      - no-photos:/photos:ro                 # cloud photos; or /path/to/photos:/photos:ro for a folder
volumes:
  forecast-data:
    name: cheaphunter-forecast-data
  photos:
    name: cheaphunter-internal-storage
  no-photos:
    name: cheaphunter-no-photos
```

Don't forward this port on your router to the internet. For access from anywhere, use a reverse proxy with HTTPS
(Stack 1 or 2) or Tailscale ([reverse-proxy.md](reverse-proxy.md#tailscale-only-nothing-public)).

<a id="portainer-nginx-proxy-manager"></a>

#### Nginx Proxy Manager

With Stack 1 or 2, and Nginx Proxy Manager (NPM) on the same Docker network:

1. **Hosts → Proxy Hosts → Add Proxy Host.** Domain name `forecast.example.com` (point its DNS at your server
   first). Scheme `http`, Forward Hostname / IP **`cheaphunter-forecast`** (the container name from the stack:
   this project's default, or your own if you changed it), Forward Port **`80`**. Turn on **Block Common Exploits**.
2. **SSL tab:** **Request a new Certificate** (Let's Encrypt), and turn on **Force SSL** and **HTTP/2 Support**.
   Save.
3. Check it: `https://forecast.example.com/api/v1/health` in a browser shows `{"ok":true,...}`.

Nothing else is needed: the server already trusts NPM's forwarding headers, because Docker networks use private
addresses. Other proxies, Access Lists and SSO are in [reverse-proxy.md](reverse-proxy.md). (If NPM runs on the
host instead of in Docker, it can't reach a container network: use Stack 3 with `"127.0.0.1:8080:80"` under
`ports:` and forward NPM to `127.0.0.1:8080`.)

<a id="portainer-the-setup-link"></a>

#### The setup link

In Portainer, open **Containers → cheaphunter-forecast → Logs**. Near the top is a line like

```
http://YOUR-SERVER-ADDRESS/setup?code=7KQ-M3X-9TD
```

Put your server's address in place of `YOUR-SERVER-ADDRESS`: `https://forecast.example.com/setup?code=7KQ-M3X-9TD`
behind NPM, or `http://192.168.50.50/setup?code=7KQ-M3X-9TD` with Stack 3. Open it and follow
[First run](#first-run-set-it-up-in-the-browser). From a device on your home network the setup page may not even
ask for the code. In the photos step, a cloud user sees "No photos here yet": that's the empty
placeholder, and it's expected. Click **Continue**, finish setup, then connect the cloud storage:
[Photos from cloud storage](#photos-from-cloud-storage).

<a id="portainer-commands"></a>

#### Commands, without docker compose

This guide's commands start with `docker compose exec forecast`. With Portainer, run the part after that in the
container's console instead: **Containers → cheaphunter-forecast → Console → Connect**, then type e.g.
`chforecast setup-link` or `chforecast backup --keep 7`. From a terminal on the server, `docker exec` does the same:

```sh
docker exec cheaphunter-forecast chforecast setup-link
docker exec cheaphunter-forecast chforecast backup --keep 7
docker cp cheaphunter-forecast:/data/backups/. ./backups      # copy the backups off the volume
```

<a id="portainer-models"></a>

#### The models, into the data volume

Press **Download models** in the setup page's step **Find the animals in your photos?** (or **Settings → Advanced → Detection models**). That's
all: the server downloads them (about 390 MB, from this project's GitHub release), checks them and puts them in
`/data/models`, inside the data volume, so nothing is kept on the host. No terminal, no restart. Portainer's
console (**Containers → cheaphunter-forecast → Console → Connect**) works too: `chforecast models download`.

For a server without internet access, see
[Instead: build or copy them yourself](#instead-build-or-copy-them-yourself-offline-servers).

**What you should see:** the step says "Your server can spot animals and tell species apart.", and
**Settings → Status** says **Animal detector: Ready**. Since the models are in the data volume,
`chforecast backup --models` (in the console) includes them in a backup ([Backups](#backups)).

<a id="portainer-updating-the-stack"></a>

#### Updating the stack

Everything the server keeps is in the volume `cheaphunter-forecast-data`, and photos kept on the server in
`cheaphunter-internal-storage`. An update leaves both alone. Make a backup first anyway ([Backups](#backups)).

> **Updating from v0.1.24 or older? Check for a `- photos:/drive` line first.** Stacks from those versions had no
> photos volume, so photos you uploaded, sent to the SFTP inbox or copied from SD cards were kept inside the
> container, and **the update deletes them**. If your stack has no `/drive` line and you added photos that way,
> keep copies first: [Keep your photos when you update](howto/keep-your-photos-when-you-update.md). Then add the
> two `photos` lines from the stacks above and update.

1. **Stacks → cheaphunter-forecast → Editor.**
2. Change the version in the `image:` line to the newest on the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases)
   page, e.g. `ghcr.io/ilikehamradio/cheaphunter-forecast:0.1.61`.
3. Click **Update the stack**, with **Re-pull image and redeploy** turned on.

With an image you built yourself: on your computer, `cd CheapHunterForecast && git pull`, build and send it again
(`docker build -t cheaphunter-forecast:latest .`, then
`docker save cheaphunter-forecast:latest | ssh you@server 'docker load'`), and click **Update the stack** with
re-pull off (keep `pull_policy: never`). Moving from your own build to the published image: replace the two lines
with the published `image:` line, and remove the old image under **Images** if you like. The data volume, models
included, carries over either way.

Don't delete the stack to update it, and never delete the volumes `cheaphunter-forecast-data` (your database,
admin access key, cloud sign-ins and models) or `cheaphunter-internal-storage` (photos kept on the server) under
**Volumes**. (The `cheaphunter-no-photos` volume is always empty.)

## First run: set it up in the browser

A new server has no owner: until someone sets it up, it answers only the setup page, `/api/v1/health` and its own
page files, and every other request gets "setup not finished". The first person who proves it's theirs becomes the
admin. The whole setup happens in your browser, on a phone or a computer, in about five minutes.

**What you need:** the setup link (from the installer, or from the server's log: in Portainer, **Containers →
cheaphunter-forecast → Logs**), or a phone or computer on the same home network as the server.

On a keyboard, **Enter** in a box saves the step and moves on, like **Continue**.

### Open the setup page

Pick **one** way in:

- **The setup link** from the installer or the server's log, `https://your-server/setup?code=XXX-XXX-XXX`. Open it
  (or scan the installer's QR code with your phone's camera). The code is filled in already: tap **Continue**.

  <img src="images/setup-code.webp" width="300" alt="The setup page on a phone: Welcome, the setup code filled in from the link, where to find it, and a Continue button">

- **From your home network, no code:** open the server's address (for example `http://192.168.50.50/`) from a phone
  or computer on the same network as the server. The page offers **Set up this server** straight away: tap it.

  <img src="images/setup-home-network.webp" width="300" alt="The setup page from the home network: Welcome, You're on the same home network as the server, so you don't need a setup code, and a Set up this server button">

**If it asks for a code you don't have:** the server couldn't be sure you're at home (see
[how the server knows you're at home](#how-the-server-knows-youre-at-home)). Use the setup link from the server's
log. **"Too many wrong codes":** after 5 wrong codes from one address (or 10 from anywhere) the code is locked
for 5 minutes; wait, then use the link instead of typing. The code works once, stops working when setup is done, and isn't
your admin access key.

**With the CheapHunter app in hand?** In the app, tap **Forecast** on the map's toolbar, then **Scan the code** to scan
the setup link, or **Someone sent me a key** to paste it. The app recognizes it, explains, and offers to open it in your browser. It opens only `https://` setup
links: on plain `http://`, type the link into your browser yourself. Nothing is sent to the link by the app, and if
you try to connect before setup is finished, the app says the server isn't set up yet.

<img src="images/app-setup-link.webp" width="300" alt="The app after a setup link was pasted: This server isn't set up yet. Finish setup in your browser, then scan the pairing code it shows. Open the setup page on forecast.example.com in your browser? Buttons Cancel and Open setup"> <img src="images/app-setup-required.webp" width="300" alt="The app after trying to connect before setup: This server isn't set up yet. Finish setup in your browser, then scan the pairing code it shows. Open the setup link from the server's log or the installer. An OK button">

Then seven short steps, made for a phone as much as a computer (eight on a Raspberry Pi, or with a drive plugged in: one is about the
[photo drive](#the-photo-drive)). The top shows how far you are, like "Step 2 of 7"; **Back** goes to the previous step.

### Step 1 of 7: where are your cameras?

**Needed for the forecast, and it can't be skipped:** sunrise, sunset, shooting light, the weather and the usual
rut date for your area all come from this location. Without it there's no forecast for the coming week.

<img src="images/setup-location.webp" width="300" alt="Step 1 of 7, Where are your cameras?: a Use my location button, the box Not at the cameras? Paste the spot with 33.30, -108.45 in it, Continue, and the link Moving from another server? Restore a backup instead">

1. Tap **Use my location** if you're near your cameras. Your browser asks for permission: allow it. (The button
   only appears on an `https://` page or on the server itself.) The location is rounded to 2 decimals (about half a
   mile) on your device and sent only to your own server.
2. Or paste the spot. Press and hold it in your phone's map app: it shows two numbers like `33.30, -108.45` (latitude,
   then longitude; the second is negative everywhere in the US). Copy them and paste them into the box.
3. Tap **Continue**.

Not sure of the exact spot? A rough one is fine (the town nearest your cameras will do), and you can change it later
in **Settings → Location & time**. It's saved for your first property too, and the last step shows that property's
usual rut date, an estimate you can change in **Settings → Cameras & properties**. Each further property gets its own location when you add it. (A server set up earlier with no location uses the
middle of your cameras' spots, set on the map or filled in from your photos' GPS tags, and that point is
what goes to the weather service.) For the weather, the server sends Open-Meteo only this point
rounded to about 10 km and a date range ([weather data by Open-Meteo.com](https://open-meteo.com/),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), free for non-commercial use:
[data sources](data-sources.md#open-meteo-weather)).

### Step 2 of 7: your time zone

<img src="images/setup-timezone.webp" width="300" alt="Step 2 of 7, What time zone are the cameras in?: a list with Mountain (Denver) picked, the note that it was picked from this device, Continue and Back">

It's picked from your device. If it's wrong, choose the right one from the list: the US time zones come first. Tap
**Continue**.

You can change it later in **Settings → Location & time**. Changing it fetches the weather again, re-works
dawn/day/dusk/night and updates the times of cameras whose clock is set to always-DST or always-standard time:
photos aren't processed again. (`TZ` in `.env`
only gives the starting value.)

### Step 3 of 7: your server's address

<img src="images/setup-address.webp" width="300" alt="Step 3 of 7, Where will your phone use it?: Only at home, on my Wi-Fi is picked, below it Anywhere; then the address your phone will use with a Change link, Continue, Back and Set it later"> <img src="images/setup-address-anywhere.webp" width="300" alt="The same step with Anywhere picked: the Your web address box with https://forecast.example.com, and the note that it should start with https://">

It asks **Where will your phone use it?** This is the address the CheapHunter app will use (`PUBLIC_URL`), and it
goes into the pairing QR code.

- **Only at home, on my Wi-Fi** (picked for you): it fills in your server's home address, like
  `http://192.168.50.50`. Tap **Continue**. Wrong address? Tap **Change** and type the one your phone
  uses on your Wi-Fi (your router's list of devices shows it). The connection at home isn't encrypted, so the app
  asks you to OK it once.
- **Anywhere:** type your `https://` address, like `https://forecast.example.com`. The page
  warns about `http://` off your home network, and about `localhost` or `127.0.0.1` (they only work on the server
  itself). No web address yet? Set up `https://` first ([Route A](#route-a-a-fresh-cloud-vm-with-built-in-https),
  [a reverse proxy](reverse-proxy.md) or Tailscale), or pick **Only at home** for now.

Not sure? Pick **Only at home**, or tap **Set it later**. You can change it in **Settings → Sharing & access → This
server's address**.

### Step 4 of 7: your photos

<img src="images/setup-photos.webp" width="300" alt="Step 4 of 7, Are these your cameras?: 1,694 photos found in 5 camera folders, water, meadow, creek, trail and ridge, with a Looks right button"> <img src="images/setup-photos-empty.webp" width="300" alt="Step 4 of 7 with no photos, How will you add your photos?: four choices, upload, SD cards, copy over the home network, a NAS or the cloud, and Decide later">

It lists the camera folders in `/photos` and how many photos each holds. If they look right, tap **Looks right**.

- **No photos yet?** It asks **How will you add your photos?** (upload them, SD cards in the server,
  copy them over your home network, or a NAS or the cloud): tap one and finish setup, and the screen for it opens.
  Not sure? Tap **Decide later**.
- **Photos elsewhere** (your NAS, Nextcloud, S3, Google Drive, OneDrive)? This step finds nothing, which is
  expected: tap **They're on a NAS or in the cloud**, finish setup, then connect your storage: see
  [Photos from cloud storage](#photos-from-cloud-storage) and [sources.md](sources.md).

Each top folder becomes one camera; you can give
them friendly names later in **Settings → Cameras & properties → Cameras**, and, if you like, note which way each
one faces and how wide it sees ([camera facing](howto/set-camera-facing-and-field-of-view.md)).

### Step 5 of 7: which animals live where your cameras are?

<img src="images/setup-species.webp" width="300" alt="Step 5 of 7, Which animals live where your cameras are?: a checklist from turkey to armadillo, with black bear and elk unchecked, Continue and Back">

A checklist of the species the classifier knows. **Uncheck** the ones that don't live there (no bears,
say, or no armadillos): the classifier then never picks them, so a raccoon at night isn't counted as a bear. Deer
and "not an animal" aren't on the list: they're always on. Not sure? Leave it checked. Tap **Continue**. You can change
it later in **Settings → Animals**.

### Step 6 of 7: animal detection (download the models)

<img src="images/setup-models.webp" width="300" alt="Step 6 of 7, Find the animals in your photos?: a one-time download of about 390 MB, with Download models, Do it later and Back"> <img src="images/setup-models-progress.webp" width="300" alt="Step 6 of 7 while downloading: a progress bar, Downloading: 44%, it keeps going while you finish setup, Continue and Back">

1. Tap **Download models**. It's a one-time download of about 390 MB.
2. Tap **Continue**. You don't have to wait: the server keeps downloading while you finish setup, or if you close the
   page.

Photos wait in the queue until the models are in; the server starts using them by itself, with no restart
([step 3](#3-install-the-models)). You can also tap **Do it later** and find it in **Settings → Advanced → Detection models**.
**Download stopped?** Tap **Try again**: it carries on where it stopped.

### Step 7 of 7: save your admin access key

<img src="images/setup-done.webp" width="300" alt="Step 7 of 7, You're all set: Connect your phone with a QR code and a code to type, Save your key with the key hidden, Save it as a file, Print it, Copy and Show, the box I saved my key somewhere safe, a note to check your state's regulations, and a faded Open my forecast">

1. **Save your admin access key now.** Under **Save your key**, tap **Save it as a file** (a small text file with the key, your server's address
   and a reminder to keep it safe), **Print it**, or **Copy** it into a password manager. It's the key to everything
   on your server: you need it to sign in from another browser. The file and the printout are made on your device:
   nothing is sent anywhere.
2. **Open my forecast** stays faded until you've saved the key: a save or print button does it, or check
   **I saved my key somewhere safe**.
3. The QR code under **Connect your phone** is for the CheapHunter app: [pair it now](#5-pair-the-cheaphunter-app) if your phone is handy, or
   later from **Settings → Connect your phone**. The code works once, for 10 minutes; **Make a new code** makes another.
4. Tap **Open my forecast**. This browser is signed in already.

The page also reminds you: forecasts are a guide, not a promise, and not legal advice. Check your state's regulations
on seasons, legal shooting hours, baiting and trail cameras.

On a computer it's the same page, centered.

**What you'll see next:** the screen for adding photos that you picked in step 4, or a **Forecast** page that says the
server hasn't processed any photos yet. That's
normal for a new server: see [your first look at a new server](howto/first-look-at-a-new-server.md).

Nothing is contacted during setup but your own server (and GitHub, for the model download): the location stays
between your browser and the server, and no account is made anywhere.

<details>
<summary>Advanced: from the terminal</summary>

- Show the setup link again: `sudo docker compose exec forecast chforecast setup-link` (Portainer: the container's
  **Console**, then `chforecast setup-link`).
- Skip the browser setup entirely: `sudo docker compose exec forecast chforecast pair --rotate` makes the admin
  token and shows it.
- Turn off the no-code setup from the home network: `SETUP_ALLOW_LAN=false` in `.env`.

</details>

### How the server knows you're at home

The setup page skips the code only if the visitor's real address is a private one (10.x, 172.16-31.x, 192.168.x
or an IPv6 `fd..` address). Some connections look private without being from your home, so these never count:

- **Docker's own port forwarding** (`docker-proxy`). A connection to a published port over IPv6, or from the server
  machine itself, reaches the container from Docker's gateway address (e.g. `172.17.0.1`), whoever made it, and
  carries no reliable forwarding header. The gateway is never proof, even with an `X-Forwarded-For` header, which
  the visitor could have written. (A router's NAT loopback looks the same.) A reverse proxy installed directly on
  the host comes from this address too, so with one, use the setup link.
- **Tunnels and proxies** (Cloudflare Tunnel, Tailscale Funnel, ngrok, a proxy in Docker): they connect from a private
  address but say who's really behind them in `X-Forwarded-For` (and `CF-Connecting-IP`), and that address
  decides. A proxy or another container that sends no `X-Forwarded-For` doesn't count, nor does one that isn't in
  `TRUSTED_PROXIES`.
- **Carrier-grade NAT and Tailscale addresses** (`100.64.0.0/10`), loopback and link-local addresses.

So a phone on your Wi-Fi opening `http://192.168.50.50/`, or a home-network visitor through Nginx Proxy Manager in
Docker, gets in without the code; the internet, a tunnel's visitors and Docker's IPv6 forwarding don't. Behind a
cloud load balancer that hides the visitor's address (one that connects from a private address without
`X-Forwarded-For`), set `SETUP_ALLOW_LAN=false`.

## 2. Connect your photos

The server needs one folder whose **subfolders are your cameras**:

```
trailcam/
  water/         <- camera "water"
    2026-11-02/IMG_0001.JPG
  creek/         <- camera "creek"
    IMG_0001.JPG
```

- The top folder name becomes the camera's id. You can give each camera a friendly name later.
- Card dumps named by date (`10-03-2026/`) and photos right in the top folder aren't a camera's: they wait, unread,
  until you pick their camera in **Settings → Photos → Folders and cameras**.
- Only `.jpg`/`.jpeg` files are read. Folders starting with `.` or `_` are skipped. Copying the same card twice is
  fine: duplicates are counted once.
- The server **only lists and reads** photos. It never moves, changes or deletes anything there.

### A folder on the machine, or a NAS share

Set `PHOTO_DIR` in `.env` to the folder, as an absolute path such as `/srv/trailcam` or a path starting with `./`
(relative to the install folder). For a NAS, mount the share on the host first. Then restart:

```sh
docker compose up -d          # add --profile https with built-in HTTPS
```

The folder is mounted read-only at `/photos` inside the container. Photos can live on a NAS share; the server's own
data volume can't (see [Backups](#backups)). The folder must be readable by the user the server runs as
(`PUID`/`PGID` in `.env`, set by the installer to your own user). On the web page, **Settings → Photos → Add photo storage →
A folder on this server** lets you pick a subfolder and check it. With Portainer, the folder goes in the stack
instead: [Stack 2](#stack-2-a-photo-folder-behind-a-reverse-proxy).

<a id="cloud-storage-from-the-web-app"></a>

### Photos from cloud storage

Your photos can stay on a NAS or server over **SFTP, SMB (Windows/Samba share) or WebDAV**, in your own
**Nextcloud or ownCloud**, in an **S3-compatible bucket** (AWS, Cloudflare R2, Wasabi, MinIO, Backblaze...) or
**Backblaze B2**, in **Google Drive** or **OneDrive** (read-only sign-in), or behind a **Nextcloud or ownCloud
share link**, all in one list in **Settings → Photos → Add photo storage** ([docs/sources.md](sources.md) has a section for
each: [what to enter for each provider](sources.md#what-to-enter-for-each-provider),
[paste a share link](sources.md#paste-a-share-link)). The list only has services where you can give limited,
cancelable access ([why only these?](sources.md#why-only-these)): Dropbox, MEGA, pCloud and the like aren't in
it. You pick the service and fill in plain boxes; the server sets up the connection. No terminal needed. You connect it on the web page, after the first setup; nothing about it goes in `.env` or the
stack. The server lists the folder every few minutes and reads new photos from it; it doesn't keep copies of them
(only small thumbnails of the photos you look at).

**Tip: do this on a computer, not a phone.** The browser sign-in (Google Drive, OneDrive)
ends with copying an address from the browser's address bar back into the page, which is fiddly on a phone.

**1. Start without a photo folder.** Install with no photo folder: leave `PHOTO_DIR` in `.env` empty (or answer
the installer's photo question with the default), or use the `no-photos` volume in Portainer
([Stack 1](#stack-1-cloud-photos-behind-a-reverse-proxy)). Then `/photos` is an empty placeholder. In the setup
page's photos step that shows as **How will you add your photos?** That's expected: tap **They're on a NAS or in the
cloud** and finish setup.

**2. Open Settings → Photos → Add photo storage.** After setup, **Open my forecast** opens it for you if you picked the
NAS or cloud choice. Any other time: **Settings** (at the bottom on a phone, in the side menu on a computer), then
**Photos**. **Photo storage** lists what the server reads now; tap **Add photo storage** under it. It asks **Where are
the photos?** and lists every place: a share link, the server itself, **Your own server or NAS**, **Nextcloud or
ownCloud**, **Bucket storage (S3)** and **Cloud sign-in, read-only** (Google Drive, OneDrive). Tap yours.

<img src="images/settings-photo-source.webp" width="420" alt="Photo storage in Settings, Photos: Folder: /photos, on this server, 1,694 photos, default storage, then Add photo storage and Folders and cameras">

<img src="images/settings-storage-picker.webp" width="420" alt="Add photo storage, Where are the photos?: A share link; on this server, a drive plugged in, the SFTP inbox and SD-card import; and your own server or NAS, with WebDAV, SFTP and SMB"> <img src="images/settings-storage-picker-more.webp" width="420" alt="The rest of the list: Nextcloud and ownCloud, bucket storage with S3-compatible and Backblaze B2, and Google Drive and OneDrive, read-only">

**3a. Google Drive and OneDrive (read-only sign-in).**

1. Tap the service.
   - **Google Drive:** first make your own free Google OAuth client and paste its **Client ID** and
     **Client secret** under **Advanced: use your own sign-in app**. Why: the shared Google sign-in app the server uses
     otherwise is being retired and stops working during 2026. Your own client
     takes about ten minutes, costs nothing and is used only by you. Step by step:
     **[Your own Google OAuth client](sources.md#your-own-google-oauth-client)**.
   - **OneDrive:** works as is.

   Both ask only for **read-only** access, and the page says where to cancel it later: your Google Account →
   Security → third-party access, or your Microsoft account → Privacy → Apps and services
   ([sources.md](sources.md#google-drive-read-only)).

   <img src="images/settings-cloud-drive-start.webp" width="420" alt="Google Drive: you sign in on Google's own page and the server asks only to read, how to cancel the access later, Advanced: use your own sign-in app, and Get the sign-in link"> <img src="images/settings-cloud-own-app.webp" width="420" alt="The same page with your own sign-in app opened: the boxes Client ID and Client secret">

2. Tap **Get the sign-in link**, then **Open the ... sign-in page**. It opens the provider's own sign-in page in a new
   tab. Sign in with your own account and approve.
3. The tab then goes to an address starting with `http://localhost:53682/` that **doesn't load** ("This site
   can't be reached" or similar). **That's expected**, not an error: the approval is in that address, and the server
   has no browser of its own to receive it, so you carry it back by hand. Copy the **whole** address from the
   address bar (it's long, with `state=` and `code=` in it), switch back to the server's page, paste it into the box
   and tap **Finish**. If it says no sign-in is waiting, or the address doesn't belong to this sign-in, tap
   **Cancel the sign-in** and start again (the provider's approval only lasts a few minutes).

   <img src="images/settings-cloud-signin-finish.webp" width="420" alt="The second half of the sign-in, for OneDrive: three numbered steps with Open the OneDrive sign-in page, a box to paste the localhost address into, Finish and Cancel the sign-in">

**3b. Your own server or NAS, Nextcloud, ownCloud, S3 or B2: fill in the form.** Pick your service, fill in its
form and tap **Connect**. The server signs in, lists the top folders, and keeps the connection only if
that worked; otherwise it says why in plain words (wrong password, address not found, ...) and keeps nothing.
Use a login, key or share that can **only read** your photos (the default and the safest choice): a read-only NAS
user, a Nextcloud **app password**, an S3 or B2 key limited to **one bucket**. Only if you want
[Upload photos](install/upload/README.md) to save into this storage, or the server to move loose photos into a
folder, give it read, write and delete in that folder or bucket only, and keep a backup
([Write access](sources.md#write-access-for-upload-photos)). What each provider's fields mean, where to find them, and how to make
the limited login or key (with AWS, Wasabi, Backblaze B2 and Cloudflare R2 step by step), is in
**[docs/sources.md](sources.md#what-to-enter-for-each-provider)**. Two forms ask one more thing:

- **SFTP** shows the server's key fingerprint first. Compare it with your server's, check **It matches: trust this server**
  and tap **Trust and connect** ([why](sources.md#sftp-ssh)).
- **An `http://` address** sends your password unencrypted. The form warns you (more strongly for an
  address on the internet than on your home network) and connects only if you check **Send it unencrypted**.

<img src="images/settings-cloud-nextcloud.webp" width="420" alt="The Nextcloud form: server address, user name and app password, where to make an app password, Connect and Back">

<img src="images/settings-cloud-sftp-fingerprint.webp" width="420" alt="The SFTP form after asking the server for its key: the fingerprint, how to check it, the box It matches: trust this server, and Trust and connect">

**3c. A Nextcloud or ownCloud share link.** Got a link to a shared Nextcloud or ownCloud folder? Tap **A share
link**, paste it, tap **Check the link**, add its password if it has one, then **read the warning, check its box** and tap **Connect**: anyone who
has a public link can see those photos, and you're responsible for who has it and for following your state's laws.
**Before you use one, read [Public share links: read this first](sources.md#public-share-links-read-this-first).**
Links from Google Drive and OneDrive can't be read here: the page tells you to sign in to the service instead (3a). Links
from anything else (Dropbox, MEGA, public buckets, ...) aren't supported, and the page says why. Which links work: [sources.md](sources.md#paste-a-share-link).

**4. Choose the folder.** Right after connecting, the page lists your storage's folders. Tap a folder to open it; **Up
one folder** goes back. When you're in the folder whose
**subfolders are your cameras** (one folder per camera, see [Organize your photos](howto/organize-your-photo-folders.md)),
tap **Use this folder**. The page then shows the cameras it found, for example "2 cameras found: Creek Stand, North
Ridge." (a big cloud folder can take a minute). If it says everything is inside one more folder, tap **Back** and open
that one. If the cameras look right, tap **Read this folder too** to read it beside the storage you have, or **Use it
instead of the main one** to make it the default storage. Then **Folders and cameras** opens, where you can change
which camera each folder is. The server starts reading the photos within a few minutes; **Settings → Status** shows
how many are waiting.

<img src="images/settings-folder-picker-preview.webp" width="420" alt="The folder Trailcams: 2 cameras found, Creek Stand and North Ridge, a box to keep the results of photos the server knows, Read this folder too and Use it instead of the main one">

The connection then appears under **Connections** in **Settings → Photos**. Tap it: **Choose a folder** picks another
folder, **Change** (or **Sign in again**) puts in a new password or sign-in, and
**Remove** deletes the connection and its sign-in from the server.

**Read-only by default.** To find and check photos, the server only lists and reads them: it never moves, changes
or deletes anything in your storage. Google Drive and OneDrive are connected with read-only permission. With key- or
password-based storage, a read-only key or login enforces it, and everything works except **Upload photos**, which
says why it can't save there. The server writes only when you, the owner, upload photos (new files only, never
overwriting or deleting) or say yes to moving loose photos into a folder (each copied, checked, then the original
deleted), after accepting the [write-access warning](write-access.md). For that, the key or login needs read, write
and delete in that folder or bucket only ([Write access](sources.md#write-access-for-upload-photos)). Google Drive and OneDrive stay read-only, so
uploads can't be saved there.

**Connected something before that's no longer in the list** (Dropbox, MEGA, FTP, ...)? **Settings → Photos** says it's no longer
supported and why. Tap it under **Connections**, then **Remove**, to delete its saved sign-in. Your photos already on
the server stay. See [Connections from before](sources.md#connections-from-before).

**Where the sign-in is kept.** The sign-in token, key or password is stored only on your server, in the data volume
(`/data/rclone/rclone.conf`, readable only by the server; SFTP keys in `/data/rclone/ssh/`). Passwords are
*obscured* the way the storage engine (rclone) stores them, which hides them from a glance but is not encryption: anyone who can read the
file can recover them. They're never shown on the web page (it says only that one is saved), returned by the
API or sent anywhere but to that provider. It's included in `chforecast backup` ([Backups](#backups)), so a restore
reconnects your storage; keep backups private for that reason.

If the photos stop coming in (**Photos come from** in **Settings → Status** says **Problem** and why), the sign-in has usually
expired, the password changed or the folder was moved: tap that row, then the connection, and **Change** or **Sign in again**, or see [sources.md: Troubleshooting](sources.md#troubleshooting). Each provider's API
terms are linked in [data-sources.md](data-sources.md#cloud-storage-through-rclone). More (rclone in a terminal,
troubleshooting) is in **[docs/sources.md](sources.md)**.

## 3. Install the models

The server finds animals with two AI models, its "animal-spotting brains". They aren't in the Docker image (they're
about 390 MB), so a new server downloads them once. **Once both are installed, species work out of the box**: the
server ships a small starter classifier (zero-shot, built from BioCLIP 2) that names deer, turkey, raccoon, coyote and
the other common visitors. You can then teach it bucks and does for your own cameras in **Settings → Teach** ([user guide](howto/teach-it-bucks-and-does.md)).

**The easy way: one tap.** You may have done this already in setup (**Find the animals in your photos?**). If not:

1. On your server's web page, open **Settings → Advanced → Detection models**. (While they're missing, **Settings** also
   has **Download the animal models** at the very top.)

   <img src="images/settings-models-download.webp" width="420" alt="Detection models on a server without them: Not installed, a one-time download of about 390 MB, Download models, and under The files the two models, each Not installed, and Check the files">

2. Tap **Download models**.
3. Wait. A progress bar shows how far along it is and about how long is left (a few minutes on a fast connection).
   You can close the page meanwhile: the server keeps downloading, and starts using the models by itself as soon as
   they're in place. **No restart.**

4. **If the connection drops** (or you tapped **Stop**), tap **Try again**: it carries on where it stopped.

The installer offers the same at the end ("Download them now? [Y/n]").

<details>
<summary>Advanced: from the terminal (a server without a browser)</summary>

```sh
cd /opt/cheaphunter-forecast && sudo docker compose exec forecast chforecast models download
sudo docker compose exec forecast chforecast models status      # what's installed (exit 2: not yet)
```

(Portainer or plain `docker`: `docker exec cheaphunter-forecast chforecast models download`.)

</details>

Where they come from: this project's own GitHub releases
[`models-v1`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v1) (the detector) and
[`models-v2`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v2) (BioCLIP 2), served by
`github.com` and GitHub's download storage (`release-assets.githubusercontent.com`, formerly
`objects.githubusercontent.com`). The server knows each file's SHA-256 (built into the server,
`src/chforecast/models_manifest.json`), checks every download against it, and throws away anything that doesn't
match, so a damaged or tampered file is never used. Only the files are requested: nothing about you, your
location or your photos is sent ([data sources](data-sources.md#github-model-downloads)).

| File | What it does | Needed? |
|---|---|---|
| `megadetector.onnx` (80 MB) | MegaDetector v6 (Microsoft AI for Good Lab, Apache-2.0): finds animals, people and vehicles in each photo | **Yes.** Until it's there, photos wait in the queue. |
| `embedder-bioclip2.onnx` (309 MB) | BioCLIP 2 image encoder (Imageomics Institute, MIT), with 8-bit weights: turns each animal crop into numbers the species classifier reads | Strongly recommended. Without it (or the older `embedder.onnx`), every animal is just "animal" and the forecast covers "any animal". |
| `embedder.onnx` (345 MB) | The older BioCLIP image encoder | No longer downloaded. A server updated from an older version keeps using it until BioCLIP 2 is in, then moves over by itself ([how-to](howto/see-photos-checked-again.md)). |
| `classifier.json` | Your own species classifier, if you trained one with the export tool | No. Without it the built-in starter is used. It's never downloaded or published. |

**What you should see:** **Detection models** says **Ready**, "Your server can spot animals and tell species
apart.", **Settings → Status** says **Animal detector: Ready**, and **Download the animal models** is gone from the top of Settings.
Photos start being processed; the forecast fills in as they finish, with species names (deer, turkey, raccoon...).
Photos processed before the embedder was installed get their species in the background, a few at a time. The
models are in the data volume, so `chforecast backup --models` includes them ([Backups](#backups)).

The models are credited, with their licenses, in the release's `NOTICE.txt` and in
[tools/export/README.md](../tools/export/README.md). This project converted them to ONNX; it isn't made or
endorsed by their authors.

### Instead: build or copy them yourself (offline servers)

For a server with no internet access, or if you'd rather build the files yourself, the models can still be copied
in by hand. Build them on any Linux or Mac computer with Python 3.11 or newer (about 2 GB of downloads the first
time), or download `megadetector.onnx` from the
[`models-v1` release](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v1) and
`embedder-bioclip2.onnx` from the
[`models-v2` release](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v2) on another
computer (check them with `sha256sum -c SHA256SUMS` in each):

```sh
git clone https://github.com/ilikehamradio/CheapHunterForecast && cd CheapHunterForecast
tools/export/export_models.sh
```

That writes `data/models/megadetector.onnx` and `data/models/embedder-bioclip2.onnx`. (If you already have labeled crops
from another tool, the export tool can train a full `classifier.json` from them too; see
[tools/export/README.md](../tools/export/README.md).) A file you built yourself is used as it is, even though its
hash differs from the release's (**Settings → Advanced → Detection models → The files** says "Your own copy").

The models go in the data volume, in `/data/models`. Stream them from your computer straight into the running
container over SSH, so nothing is written to the server's disk outside the volume (run it in the folder that holds
`data/models`; on a Mac put `COPYFILE_DISABLE=1` in front of `tar`):

```sh
tar -C data/models -c . | ssh you@server 'cd /opt/cheaphunter-forecast && docker compose exec -T -u 1000:1000 forecast sh -c "mkdir -p /data/models && tar -C /data/models -x"'
```

(Portainer or plain `docker`: `docker exec -i -u 1000:1000 cheaphunter-forecast` in place of
`cd /opt/cheaphunter-forecast && docker compose exec -T -u 1000:1000 forecast`. If your SSH account needs `sudo`
for docker, put `sudo` in front of `docker` and `-u 1000:1000` still makes the files the server's.) `-u 1000:1000`
unpacks the files as the server's own user (use your `PUID`:`PGID` if you set them). Files already on the server:

```sh
sudo docker compose cp ./models/. forecast:/data/models/
sudo docker compose exec forecast chown -R 1000:1000 /data/models
```

The server notices new files within a minute and loads them, **no restart needed**. If it doesn't, the server's
log says why (a file it can't read: run the `chown` again).

A local mirror works too: put both releases' files in one folder on any web server you run and set `CHF_MODELS_URL`
(e.g. `CHF_MODELS_URL: http://192.168.50.10/models` under the service's `environment:`). **Download models** then
fetches from there only, and still checks every file's SHA-256.

<a id="models-in-a-folder-on-the-host"></a>

### Advanced: models from a host folder

Not needed, and not what the stacks do. If you'd rather keep the model files in a folder on the host (say a NAS
share you already manage), mount it read-only and tell the server where it is: add
`- /path/to/models:/models:ro` under the service's `volumes:` and `MODELS_DIR: /models` under `environment:`
(with the published `docker-compose.yml`, in a `docker-compose.override.yml` next to it), make the files readable
by user 1000 (the server notices changes within a minute; **Download models** can't write to a read-only folder, so copy the files there yourself). You then back that folder up yourself: `chforecast backup --models`
can't restore into a read-only folder.

## 4. Sign in to the web app

The browser you set the server up with is signed in already. To sign in from another browser or device:

1. Open the server's address:
   - Route A: `https://203-0-113-5.sslip.io/` (or your domain)
   - Route B: `https://forecast.example.com/`
   - Route C: `http://192.168.50.50/`
2. Under **Your access key, pairing code, or the message someone sent you**, paste the **admin access key** you saved
   at the end of setup.

   <img src="images/web-sign-in.webp" width="300" alt="The sign-in screen: CheapHunter Forecast, one box for your access key, pairing code, or the message someone sent you, Sign in, Where do I find it? and How to: steps with pictures">

3. Tap **Sign in**. The browser remembers it, so you sign in once per browser.

**Lost your key?** On a browser that's still signed in with it, open **Settings → Sharing & access**, tap **Show** under **Your admin access key**, then
**Copy**. Or make a one-time code instead: **Settings → Connect your phone → Connect a phone or tablet**. **"Wrong access key"?** Copy it again, without spaces at either end; if someone
made a **New key**, the old one stopped working.

This is the **admin** key: it can do everything. Keep it to yourself; give other people a share key instead
([step 6](#6-share-with-someone-optional)). Signing out, and what each part of the web page does, is in the
[user guide](howto/sign-out.md).

<details>
<summary>Advanced: from the terminal (no browser signed in any more)</summary>

```sh
sudo docker compose exec forecast chforecast pair
```

Copy the `Token:` line. It shows the token even before `PUBLIC_URL` is set (the QR code for the app only comes once
it is). (Portainer: the container's **Console**, then `chforecast pair`.)

</details>

**Then check the server settings.** Open **Settings** and look over your location and time zone (**Location & time**), the
address your phone uses (**Sharing & access → This server's address**) and how often to look for new photos (**Advanced →
Check for new photos**). Changes are saved on the server and apply right away. They override
`.env`, which only gives the starting values on the first start. **How sure it must be** (under **Advanced**; 60% to begin with) is how
sure the detector must be before a box counts as an animal; changing it recounts every photo from the boxes already
stored (photos with boxes that were never classified at the new value go through the models again). **Ignore repeat
detections** (on to begin with) leaves out static objects the camera keeps mistaking for animals, like a bucket or a
stump. Every setting is explained in the [user guide](user-guide.md) ([detection and counting](howto/change-how-photos-are-counted.md)).

<img src="images/settings-location-time.webp" width="420" alt="Location & time: the spot with Use mine, the time zone, the clock for new cameras, Use the weather forecast, the season dates Deer season opens and Peak of the rut, and Save">

## 5. Pair the CheapHunter app

You need the CheapHunter app on your phone, and a computer (or a second screen) showing your server's web page.

1. On the web page, open **Settings → Connect your phone** and tap **Connect a phone or tablet**. It shows a QR code made from
   your server's address and a one-time pairing code, and the same code as letters and numbers. It works once, for
   10 minutes. The phone that uses it gets its own key, listed under **Added devices**, where you can remove it.

   <img src="images/settings-pairing.webp" width="320" alt="Connect your phone: what a connected device can do, Connect a phone or tablet, Added devices (none yet), and under More, Share with a hunting buddy and The server's address and access key"> <img src="images/settings-add-device.webp" width="320" alt="After tapping Connect a phone or tablet: a big QR code, the code as letters and numbers with 10:00 left, works once, the steps for the app and for a browser, New code and Stop code">

   With a plain `http://` address, **Settings → Sharing & access → This server's address** notes that the connection isn't
   encrypted. On your home network that's fine (the
   app asks once before using it); over the internet, set up `https://` first.

   <img src="images/settings-pairing-http.webp" width="420" alt="This server's address with http://192.168.50.50, Save, and the note that the connection isn't encrypted: fine at home, for use away from home set up https">

2. Open CheapHunter on your phone, tap **Forecast**, then **Scan the code**, and scan it. Can't scan (say, you're
   on the phone itself)? In the app tap **Type the address**, and enter the server's address and the code.

   <img src="images/app-pair.webp" width="320" alt="The app's Forecast screen before connecting: How do you want to connect? with three big buttons, Scan the code, Someone sent me a key and Type the address, and What is a forecast server?">

3. **The app always tries `https://` first.** If your server answers only over plain `http://` (Route C), the app
   asks you once before using it. On a private home address it's one question, *"Use an unencrypted connection?"*:
   tap **Use http**. For any other address it warns more strongly and asks twice. Your answer is remembered, and
   the app switches to https by itself if the server gets it later.

   <img src="images/app-http-question.webp" width="320" alt="The app asking: Use an unencrypted connection? The server didn't answer over https, but it does over plain http; usually fine on your home network. Buttons Cancel and Use http">

4. The app opens its Forecast screen with when deer are moving and the next 7 days. The menu (**☰**) at the top right,
   then **Server**, opens the
   **Forecast server** screen: under **Connected**, the server, whether the key is the admin key or a share key, and
   the connection (**Connection: Home network only**, **Secure** or **Not secure**); then **Server tools** and
   **Status** for the admin key; and under **Test or disconnect**, **Test the connection** and **Disconnect from
   this server**.

   <img src="images/app-forecast.webp" width="320" alt="The app's Forecast screen: the menu button at the top right, the Cameras: and animal choices, When deer are moving, with the morning and evening counts, and Deer times, last 14 days, a chart of every visit"> <img src="images/app-paired.webp" width="320" alt="The app's Forecast server screen when connected: under Connected, the server's address, key Admin (full access to this server) and Connection: Home network only with the date you allowed it; under Server tools, Share with someone, Upload photos, Photos & storage, Server settings, Server settings in a browser and Check for new versions">

Using the forecast in the app (cameras, the season log, the Gallery, share keys, offline) is in the
[user guide](howto/use-the-forecast-in-the-app.md).

**If it doesn't work:**

- *The app says the server isn't set up yet:* finish [First run](#first-run-set-it-up-in-the-browser) in a
  browser first.
- *It can't reach the server:* is the phone on the same network (for a home address like `192.168.50.50`), or on
  mobile data for an internet address? Open the same address in the phone's browser to check.
- *The code isn't accepted:* it works once, for 10 minutes. Tap **Connect a phone or tablet** (or **New code**) on the web page and
  scan the one it shows.

<details>
<summary>Advanced: from the terminal</summary>

`docker compose exec forecast chforecast pair` prints a QR code in the terminal, with the address and the admin access key. Keep it private.
`chforecast pair --rotate` makes a new token.

</details>

No QR code? `PUBLIC_URL` isn't set. Set it in **Settings → Sharing & access → This server's address** (or in `.env`),
and the QR code appears.

**New key** (in **Settings → Sharing & access**, under **Your admin access key**, or `chforecast pair --rotate`) makes a new admin access key: every app and browser
using the old one is signed out. Share keys and added devices keep working. If you set `API_TOKEN` in
`.env` yourself, change it there instead.

## 6. Share with someone (optional)

Give a hunting partner their own **read-only share key** instead of your admin access key. You decide what it can see:
**Best times to hunt** (the forecast), and if you choose, **Which days animals came** (the season log: recent visits
and sightings, as text). You can limit it to some properties or cameras. They can use it in the CheapHunter app or on your server's web page (a read-only
shared view). A share key can never reach settings, pairing or the admin pages, and it can't change anything.
Photos stay private unless you turn on **Trail-camera photos** for that one key, after a short note
([Trail-camera photos](#trail-camera-photos-opt-in)). For the owner of the property you hunt, there's a **Privileged**
key that can show more ([below](#a-privileged-key-for-the-propertys-owner)). You can change what it sees, or revoke it, at any time.

You can make one on your server's web page or in the CheapHunter app; it's the same screen, and the same key, either way. The key is
shown **once**: the server keeps only a scrambled copy (a hash) of it, so it can't be shown again. If it gets lost,
make a new key for the same person ([below](#change-revoke-or-remake-a-key)): the old one stops working at once.

### From the web page

1. Sign in to your server's web page ([step 4](#4-sign-in-to-the-web-app)) and open **Settings → Share your forecast**.
2. Under **Buddy's name**, type a name, e.g. *Cousin*. **Who are they? (optional)** is a label only you see. Leave **What kind of key?** on **Standard**.
3. Under **What can they see?**, tap the rows you want. **Best times to hunt** is checked for you. Check **Which days
   animals came** only if you want them to see recent visits and sightings: a note about state laws opens, and it
   turns on only when you tap **Turn on** (**Cancel** leaves it off; see
   [About sharing which days animals came](#about-sharing-which-days-animals-came-and-state-laws) below). Leave
   **Trail-camera photos** off unless you trust them ([below](#trail-camera-photos-opt-in)).

   <img src="images/settings-share-activity.webp" width="320" alt="Share which days animals came? The note that some states restrict sharing recent game sightings or trail-camera data during hunting season and that you're responsible for following your state's laws, with Cancel and Turn on buttons">
4. Under **Which places?**, keep **All my places**, pick one property, or pick **Pick cameras…** and check the
   properties or cameras they may see. A whole property covers every camera on it, including cameras you add later.
5. Tap **Make a key to send**.

   <img src="images/settings-new-share-form.webp" width="320" alt="Share with a buddy: the name Cousin, Who are they?, What kind of key? on Standard, Best times to hunt and Which days animals came checked with the state-law note, Trail-camera photos off, Which places? on All my places, and Make a key to send">

6. The page now says **Key made for** the name, with a QR code. The key is shown only now, so hand it over
   before you leave the page:
   - **Standing together?** They open the CheapHunter app, tap **Forecast** on the map's toolbar, then **Scan the code** (connected to another server already? the menu (**☰**) at the top right, then **Server**, first), and
     point it at your screen.
   - **Far away?** Tap **Share…** and pick how to send it: the message has the key and how to use it. Or **Copy** only
     the key's code (JSON, no instructions) and paste it where you want. Nothing is sent for you: you choose how it goes.

   <img src="images/settings-new-share-key.webp" width="320" alt="Key made for Cousin: This key is shown only now, what it can read, a QR code, and the buttons Share, Copy and Done">

7. Tap **Done** when they have it.

### From the CheapHunter app

Your phone must be paired with the admin key ([step 5](#5-pair-the-cheaphunter-app)). Phones paired with a share
key don't see these screens.

1. In the app, tap **Forecast** on the map's toolbar, then the menu (**☰**) at the top right, then **Server** (the **Forecast server** screen).
2. Tap **Share with someone**.

   <img src="images/app-paired.webp" width="320" alt="The app's Forecast server screen connected with the admin key: server, key Admin, connection, and under Server tools the Share with someone row, Make a read-only key for a hunting buddy">

3. Under **Buddy's name**, type a name, e.g. *Hunting buddy*. **Who are they? (optional)** is a label only you see.
   Leave **What kind of key?** on **Standard**; **Privileged** is for the owner of the property you hunt
   ([how](howto/share-with-a-property-owner.md)).
4. Under **What can they see?**, **Best times to hunt** is checked. Leave **Which days animals came** off unless you
   want to share recent visits and sightings; if you check it, the app shows the state-law note and asks you to tap
   **Turn on** first. **Trail-camera photos** are off unless you check them ([below](#trail-camera-photos-opt-in)). With an
   older server, the app offers to open its web page to turn them on.
5. Under **Which places?**, keep **All my places**, pick one property, or pick **Pick cameras…** and check
   properties or single cameras.
6. Tap **Make a key to send**.

   <img src="images/app-share-make.webp" width="320" alt="The Share with a buddy form: Buddy's name Hunting buddy, Who are they? (optional), and What kind of key? with Standard picked and Privileged under it"> <img src="images/app-share-activity.webp" width="320" alt="Checking Which days animals came asks first: Share which days animals came? Some states restrict sharing recent game sightings or trail-camera data during hunting season. You're responsible for following your state's laws. Cancel or Turn on">

7. The key is shown **only now**, with what it can read. Hand it over before you leave the screen:
   - **Standing together?** They scan the QR code with their CheapHunter app.
   - **Far away?** Tap **Share…** and pick the app to send it with (a text, an email). Nothing is sent until you
     choose. **Copy** puts only the key's code (JSON, no instructions) on the clipboard.
8. Tap **Done** when they have it.

   <img src="images/app-share-created.webp" width="320" alt="Send this key: This key is shown only now, anyone who has it can read what you checked (Best times to hunt, all my places), so send it only to Hunting buddy; a QR code; Share, Copy and Done buttons">

### For the person you're sharing with: pair with the key

They need the free CheapHunter app on their phone. Nothing else to install, and no account.

1. Open the app and tap **Forecast**.
2. Either:
   - **Scan:** tap **Scan the code** and point it at the QR code on your screen, or
   - **Paste:** copy the whole message or code you sent them (long-press it in the text or email, then **Copy**), tap
     **Someone sent me a key**, paste it and tap **Connect**.
3. If the server uses plain http on your home network, the app asks once before using it: tap **Use http** only
   on your own home network.
4. Done: the app shows the forecast. The **Forecast server** screen says **Read-only share** and what the key may
   read.

<img src="images/app-share-paste.webp" width="320" alt="The app's Someone sent me a key step with the whole message pasted into the box, and the Paste and Connect buttons"> <img src="images/app-guest-key.webp" width="320" alt="Connected with a share key: the server's address, key Hunting buddy, forecast, all cameras, Read-only share, Connection: Home network only, no Server tools">

### Change, revoke or remake a key

On **Share with someone** (web page: **Settings → Share your forecast**; app: **Server → Share with someone**), **Your
share keys** lists each key with what it can see and when it was last used. Tap one to open it:

- Change the buddy's name, **Who are they?**, the kind of key, **What can they see?** or **Which places?**, then tap
  **Save changes**.
- **Make a new key** is for a lost key. Confirm, and the replacement is shown once, with the same name and access; the
  old one stops working at once.
- **Revoke key** cuts it off at once. The key stays on the list, marked revoked. Tap it for **Restore** (the same key
  works again) or **Delete** (removes it).

<img src="images/settings-share-keys.webp" width="420" alt="Your share keys on the web page: Hunting buddy, Neighbor, Photo buddy and Clear Creek key, each with its kind, what it can see, its places, when it was made and that it's not used yet"> <img src="images/settings-share-key-edit.webp" width="320" alt="The Neighbor key opened: Buddy's name, Who are they?, What kind of key?, Best times to hunt and Which days animals came with the state-law note, Which places? Clear Creek, Save changes, Make a new key and Revoke key">

Changes apply right away, and the key itself stays the same, so they don't need to pair again. A revoked key stops
working on its very next request; their app then says the key was changed or revoked and shows no old forecast.

<img src="images/app-share-edit.webp" width="320" alt="Your share keys: Neighbor (Standard, Best times to hunt and Which days animals came, Clear Creek) opened for editing, with Who are they? (optional), What kind of key? on Standard, and What can they see?"> <img src="images/app-share-revoke.webp" width="320" alt="Revoke the key for Neighbor? It stops working right away: their app can't read anything from your server anymore. You can restore or delete it afterward. Cancel or Revoke">

### A Privileged key, for the property's owner

Hunting on someone's land? Under **What kind of key?**, pick **Privileged** to give its owner a key one step below
yours. It can look at whatever you leave checked on a list: the forecast, the season log and its photos, the Gallery,
saved copies, patterns and camera places. Photos with people or vehicles start off. It never opens Settings and never
changes anything. Pick which property is theirs, and accept a short state-law note the first time. Step by step:
[give a property's owner a Privileged key](howto/share-with-a-property-owner.md). Send them
[their own short guide](howto/look-at-your-property-with-a-key.md) with it.

<img src="images/settings-share-privileged.webp" width="320" alt="The share form with Privileged picked: Which property is theirs?, and What can they look at?, with everything checked except Photos with people or vehicles">

**Who are they? (optional)** on any key is a short label for you alone, e.g. *Hunting buddy*. It changes nothing.

### About sharing which days animals came, and state laws

Sharing recent visits and sightings is your decision. **Some states restrict sharing recent game sightings or
trail-camera data during hunting season. You're responsible for following your state's laws.** The web
page and the app both show this note and ask you to confirm (**Turn on**) before **Which days animals came** is
turned on, for a new key or an existing one; the form keeps the note under any key that has it.
It's off unless you choose it. It's text and counts only: on its own it never gets photos. Forecasts are a
guess from your own camera history, not a promise, and shooting hours are approximate: check your state's
regulations.

### Trail-camera photos (opt-in)

**Trail-camera photos** lets one key see the photos of its visits. It's off for every key, brings **Which days
animals came** with it. The first time on your server, a short note shows on the form: *Some states limit sharing trail-camera photos and recent game sightings for hunting. Who you share with, and following your state's rules, is up to you: check your state's regulations.* Check *I understand: sharing is my choice and my responsibility.* before saving (the details are under **More about this**). The server records it once, with the time; after that, photos are a plain checkbox on any key, and new keys still start with them off.
**Some states restrict or ban using or sharing trail-camera photos, or live information about where game is, to
help hunt, at least during some seasons. You're responsible for following your state's laws. This isn't legal
advice.** The server removes each photo's GPS and other hidden details before sending it (anything printed on the
picture stays visible), never sends photos with a person or vehicle in it as far as the detector can tell, and
pushes nothing: the person sees a note that the photos are for personal viewing and they must follow their
state's laws. Uncheck it, or revoke the key, to stop it. Step by step:
[share photos with a key](howto/share-photos-with-a-key.md); why it's built this way:
[legal review of shared photos](legal-review-shared-photos.md).

<details>
<summary>Advanced: from the terminal</summary>

The same with `chforecast share` (with Portainer, use the [container's console](#portainer-commands)):

```sh
docker compose exec forecast chforecast share create "Hunting buddy"                     # forecast only, all cameras
docker compose exec forecast chforecast share create "Neighbor" --property 2             # one property
docker compose exec forecast chforecast share create "Partner" --scope forecast --scope activity
docker compose exec forecast chforecast share create "Clear Creek key" --tier privileged --property 2 --accept-privileged-warning   # for its owner
docker compose exec forecast chforecast share list
docker compose exec forecast chforecast share revoke 3                                   # stops working, still listed
docker compose exec forecast chforecast share delete 3                                   # removes it
```

</details>

## 7. Storage on the server: drive, SFTP inbox, SD cards

These three work on any server, and are made for a [Raspberry Pi at home](#recommended-a-raspberry-pi-at-home).
Photos from the SFTP inbox and SD cards go to your **default storage** (marked in **Settings → Photos → Photo storage**; tap another one, then **Make it the default
storage**, to change it),
one folder per camera and date, as if you had copied them there yourself, and are checked from there. If that's a
NAS, an S3 bucket or an SFTP server somewhere else, the server only holds them for a moment, checks each one arrived,
then deletes its own copy; if the storage can't take them right now (or its write warning isn't accepted yet) they
wait on the server, and **Settings → Photos → Folders and cameras** says why. Writing to a storage is your choice: keep your own backup of it, and see
[Giving the server write access](write-access.md).
If the default storage is the **photo library** at `/drive/CheapHunter/photos` in the container (on the external
drive if there is one, else on the server's own disk, the `cheaphunter-internal-storage` volume), they go there:
**Keep uploads on this server**, in **Settings → Photos → Photos kept on this server**, makes it a storage and the default.

### The photo drive

**Settings → Photos → Photos kept on this server** shows the drive's name and format, how much space is free, and whether it's healthy. "Read-only"
or "Not responding" means the drive had a problem: unplug it, check it on a computer, plug it back in, and restart
the server. Under 2 GB or 5 % free you get a warning: move old photos off it, or use a bigger drive.

<img src="images/settings-storage.webp" width="420" alt="Photos kept on this server: the drive CHFPHOTOS, exFAT, with 13 GB of 16 GB free, and Healthy: photos can be saved">

Adding a drive later: rename it `CHFPHOTOS` ([step 4 of the Pi setup](#recommended-a-raspberry-pi-at-home)), plug it
in, add `DRIVE=photo-drive` and `DRIVE_FS=...` to `.env` (Portainer: the stack's environment variables), and
`docker compose up -d` again. **Use a USB flash drive or hard drive** (same place in Settings) shows the lines to add for the format you pick. Photos already on the
server's own disk stay in the `cheaphunter-internal-storage` volume. Expert settings: `DRIVE_LABEL` (another drive
name), `DRIVE_OPTIONS` (the mount options; the default `uid=PUID,gid=PGID,umask=0022,noatime` is for exFAT, FAT32
and NTFS; use `noatime` for ext4). Changed `DRIVE_FS` or `DRIVE_LABEL` after the first start? Run
`docker volume rm cheaphunter-photo-drive` once first (only Docker's note of the drive goes; the photos stay on it).
The server's own data (database, settings, sign-ins) stays in its `cheaphunter-forecast-data` volume on the Pi's
system card; it's small, and keeping it there means the server still starts if the drive fails.

### SFTP inbox: copy from your phone or computer

Open **Settings → Photos**, and under **SFTP inbox** turn on **Copy photos to this server at home**. The first
time, it shows a strong password **once** (**New password** makes another one). Save it in your SFTP app (or a password manager). Then connect with any SFTP app:

| | |
|---|---|
| Server | the server's address on your home network, e.g. `192.168.50.50` |
| Port | `2222` (`SFTP_PORT` in `.env` changes it) |
| User name | `upload` |
| Password | the one you made |
| Folder | make one folder per camera, e.g. `North feeder`, and copy that camera's photos into it |

The first time, the app shows the server's **fingerprint** (`SHA256:...`): accept it only if it matches the one in
Settings. Photos and videos are moved into the photo library when you disconnect (photos the library has already are
skipped), and **Settings → Photos & storage** (in the app too) shows the upload as it happens, under **Copying now**.

<img src="images/settings-sftp-password.webp" width="420" alt="The SFTP inbox turned on: port 2222, user name upload, the password shown once, New password, Add a key instead of a password, and the server's own key to compare">

**From a phone.** Android: a file manager that speaks SFTP (e.g. Material Files: **+** → **Add storage** → **SFTP
server**; or Solid Explorer), then copy photos from the camera's card reader or your gallery into a camera folder.
iPhone: the Files app can't do SFTP; a file manager such as FE File Explorer or Secure ShellFish can. **From a
computer:** WinSCP or FileZilla (Windows), FileZilla or Cyberduck (Mac), or the Linux file manager with the address
`sftp://upload@192.168.50.50:2222`. These are examples of free apps, in no order; none is endorsed, and any SFTP app
works.

<img src="images/settings-sftp-connect.webp" width="420" alt="The SFTP inbox in Photos & storage: on, with the address 192.168.50.50, port 2222, user upload and the server fingerprint, each with a copy button">

**Safe defaults.** **Home network only: never forward port 2222 on your router.** The server also refuses SFTP
connections from outside your home network (private addresses only; `SFTP_ALLOW_ANY_ADDRESS=true` in `.env` turns
that off for a VPN, at your own risk). On a cloud server, or behind a proxy, set `SFTP_BIND_ADDR=127.0.0.1` (the installer does): Docker can hand some outside connections on from its own private address, so the address check alone isn't enough there. Access is **upload only**: add photos, make folders, nothing can be read back
or deleted except what you just uploaded. `SFTP_MODE=readwrite` in `.env` lets the app also read, rename and
delete inside the inbox, never elsewhere. There is no shell, no commands, no port forwarding and no links. Five wrong
passwords from one address lock it out for 15 minutes (then longer), and many from everywhere pause all logins for a
minute; the log notes each failure without the password. Instead of a password you can paste a **public** key (**Add a key instead of a password**; one
line from a `.pub` file), and then **Turn the password off**. **New password** closes open connections at once.
The inbox's login and host key are in backups, so a restored server keeps its fingerprint.

### SD-card import

Put a trail camera's SD card (in a USB card reader, or the computer's own slot) into the server, and it copies the
new photos and videos to the photo library by itself. It needs the **SD-card add-on**, started with the `sdcard`
profile (`docker compose --profile sdcard up -d`; Portainer: `COMPOSE_PROFILES=sdcard`), then
turn on **Copy cards on their own** in **Settings → Photos**, under **SD card import**.

<img src="images/settings-sdcard.webp" width="420" alt="SD card import: Copy cards on their own, turned on">

Put a card in and open **Settings → Photos & storage** (in the app too): **Copying now** shows the card, the progress, and
**Done — safe to remove the card** at the end. The first
time a card goes in, it asks which camera the card is from: pick it, or **A new camera…**, and tap **Copy the card**. It's asked
once: the server recognizes the card by its serial number, and copies it by itself from then on. Known cards are listed under **SD card import**, each
with **Forget**.

<img src="images/import-card-found.webp" width="320" alt="Photos & storage with a card just put in: under Copying now, Found card TRAILCAM, Which camera is it from?, a list of cameras and Copy the card">

How it copies: only FAT32 and exFAT cards (what trail cameras use), mounted **read-only**; every photo and video
(`DCIM` and other folders; not hidden or system folders) is copied to a temporary name, synced, read back from the
drive and compared by size and SHA-256 before it gets its real name. Files the library has already (same content,
from any earlier card or upload) are skipped, so putting the same card in again copies only what's new. **Nothing on
the card is ever changed or deleted**: clearing the card is out of scope, so format it in the camera as usual.
**Stop copying** ends a copy cleanly and keeps every file already checked. A card taken out too early fails with a plain
message and keeps what was copied. On a computer with a desktop that opens cards by itself, turn that off (or use
Raspberry Pi OS Lite): a card the computer has opened is left alone.

**What the add-on is allowed to do, and why.** Reading an SD card needs permission to mount a disk, which a normal
container doesn't have. Rather than give it to the server, `docker-compose.yml` runs a separate small helper (the
same image) that:

- has **no network** at all (`network_mode: none`), only two volumes (the photo drive and a tiny shared folder for
  talking to the server), and never sees the server's data volume;
- runs as your user (`PUID`), with every capability dropped except **SYS_ADMIN** (to mount) and **MKNOD** (to make
  the card's device node); SETUID and SETGID are there only to switch to `PUID` at start; `no-new-privileges` is on;
- may open only USB/SCSI disks (`b 8:*`) and SD slots (`b 179:*`), and only to **read** them and make their nodes
  (`rm`: the kernel refuses to open them for writing from this container);
- runs **without AppArmor confinement**, because Docker's default AppArmor profile forbids every mount, read-only
  ones too. Docker's seccomp filter still applies;
- is **not** `privileged`.

SYS_ADMIN is a broad capability, which is why it's in a separate, optional helper without a network that only runs
this project's code, and why the card is also switched to read-only in the kernel (`BLKROSET`) before mounting. It
only looks at removable USB or SD devices that nothing has mounted (the system disk and the photo drive are always
in use, and a drive named `CHFPHOTOS` is skipped). Don't want any of that? Leave the profile out: copy cards over
the [SFTP inbox](#sftp-inbox-copy-from-your-phone-or-computer) or into the photo folder instead.

## Backups

Everything the server keeps is in one Docker volume named **`cheaphunter-forecast-data`**, mounted at `/data`.
Your photos aren't in it: they stay in your own folder or cloud. Backing it up and restoring it are buttons on the
web page, no commands needed.

> **Keep the data volume on a local disk.** Not on a NAS share mounted over SMB/CIFS or NFS: SQLite's locking and
> its WAL mode don't work reliably on network filesystems, which can corrupt the database. The default named volume
> is on the machine's own disk, which is right. Back up *to* a NAS instead (below). See [Why SQLite](#why-sqlite).

### Make a backup

It's safe while the server runs: the database is copied with SQLite's online backup API, which gives a consistent
snapshot even while new photos are being processed.

1. Sign in to your server's web page and open **Settings → Backup & restore**.
2. Leave **Protect with a password** on and type a password (at least 8 characters) twice. Keep it in a
   password manager: without it the backup can't be opened.
3. Tap **Make a backup**. Your browser saves `forecast-backup-YYYYMMDD-HHMMSS.tar.gz.enc`.
4. Copy that file off the server's machine: to a NAS, another computer, a USB stick or cloud storage.

<img src="images/settings-backup.webp" width="420" alt="Make a backup: Protect with a password turned on, the password typed twice and the button Make a backup">

| In the backup | Not in the backup |
|---|---|
| `forecast.db`: settings made on the web page, the setup state, properties, cameras, visits, sightings, refills, share keys, forecasts, crop embeddings and your Teach-page labels | Your photos (they're yours, often large: back them up on their own) |
| `api_token`: the admin access key, so the app stays paired | `models/` (large: press **Download models** again after a restore) |
| `rclone/rclone.conf` and `rclone/ssh/`: cloud and storage sign-ins, passwords, SFTP keys | `thumbs/` (a cache, rebuilt when needed) and older backups |
| `trained_classifier.json`: what the Teach page learned, if you trained it | `.env` (it's on the host next to `docker-compose.yml`: keep a copy of it yourself) |

**This file can unlock your server. Keep it somewhere safe.** It holds your admin access key and storage sign-ins. With
a password the whole file is encrypted (AES-256-GCM, with a key made from the password by scrypt), so it's safe on
a USB stick or in cloud storage. Without one, treat it like a password.

### Restore

Restoring replaces everything on the server with the backup: on the same machine after a problem, or on a new one.

1. On a new machine, install as usual first ([1. Install the server](#1-install-the-server)), with your saved `.env` if you had one.
2. Sign in to its web page and open **Settings → Backup & restore**. (A brand-new server: see
   [Move to a new server](#move-to-a-new-server) below instead.)
3. Under **Restore a backup**, choose the backup file, and type its password if it has one.
4. Tap **Restore**, read **This replaces everything on this server**, and tap **Replace
   everything**.
5. The server checks the whole file first (nothing changes if anything is wrong), then restarts by itself. The
   page waits for it.
6. Sign in with the admin access key of the server the backup came from, if the page asks you to. Share keys and the
   app's pairing come back as they were.
7. Press **Download models** in **Settings → Advanced → Detection models** if the models aren't there.

<img src="images/settings-restore-confirm.webp" width="420" alt="Restore a backup with a file chosen: This replaces everything on this server, with Replace everything and Cancel">

Step by step with every message: [user guide: Back up your server](howto/restore-a-backup.md).

If `API_TOKEN` is set in `.env`, that token is used instead of the restored one. The restored settings made on the
web page win over `.env`, as always.

### Move to a new server

A new server's setup offers the restore right after you've proved it's yours (the setup code, or your home
network):

1. Open the setup link of the new server and continue past the first page.
2. On **Where are your cameras?**, tap **Moving from another server? Restore a backup instead**.
3. Choose the backup file, type its password, tap **Restore** and then **Replace everything**.
4. The server restarts with the old server's settings, and setup counts as done. Sign in with the **old** server's
   admin access key. The CheapHunter app keeps working once the new server is at the same address; if the address
   changed, set it in **Settings → Sharing & access → This server's address** and pair again
   ([step 5](#5-pair-the-cheaphunter-app)).

<img src="images/setup-restore.webp" width="300" alt="Backup & restore opened from setup, on a phone: choose the backup file, its password, Restore, and Back to setup">

<details>
<summary><b>Advanced: from the terminal</b> (nightly backups, scripts, a server without a browser)</summary>

The same backups from the command line. The web page reads backups made here, and `chforecast restore` reads the
web page's (password-protected ones too). From the install folder (with Portainer, use the
[container's console or `docker exec`](#portainer-commands)):

```sh
docker compose exec forecast chforecast backup --keep 7
```

That writes `/data/backups/forecast-backup-YYYYMMDD-HHMMSS.tar.gz` inside the volume and, with `--keep 7`, deletes
all but the newest 7 backups in that folder (it only ever deletes files named like its own backups). Give a folder
or a `.tar.gz` name to write somewhere else, e.g. `chforecast backup /data/backups/before-update.tar.gz`, or set
`BACKUP_DIR` in `.env` to change the default folder. `--models` includes the models folder (large).

**A password:** `--encrypt` asks for one twice (`docker compose exec` gives it a terminal), or
`--password-file FILE` reads it from the first line of a file (`-` reads standard input). There's no option that
takes the password itself, since that would show up in `ps` and your shell history. Protected backups end in
`.tar.gz.enc`. Backups are written readable only by their owner (mode 0600) either way.

**Copy it off the machine.** A backup inside the volume doesn't help if the disk dies. Copy the folder out of the
volume (`/.` copies the folder's contents, so running it again updates `./backups`; old copies there stay until
you delete them), then to another machine, a NAS or cloud storage:

```sh
docker compose cp forecast:/data/backups/. ./backups
```

To back up every night, add a line like this to the host's crontab (`crontab -e`), with your install folder:

```
30 3 * * * cd /path/to/install && docker compose exec -T forecast chforecast backup --keep 7 && docker compose cp forecast:/data/backups/. ./backups
```

(With `--password-file`, keep the password file readable only by you, e.g. `chmod 600`, and outside the backups.)

**Restore** with the server stopped, from the install folder, with the backup file in `./backups/`:

```sh
docker compose stop forecast
docker compose run --rm --no-deps -v "$PWD/backups/forecast-backup-YYYYMMDD-HHMMSS.tar.gz:/restore.tar.gz:ro" \
  forecast chforecast restore /restore.tar.gz --force
docker compose start forecast
```

A protected backup asks for its password. `restore` checks the archive (only the files a backup holds, no links or odd paths) and the
database's integrity and version first, replaces the database (and removes its old `-wal`/`-shm` files, which must
not be mixed with another copy), and puts back the token and cloud sign-ins; storage sign-ins and the trained head
that aren't in the backup are removed, so the server matches it. `--force` is needed when a database is already
there. Stop the server first: never restore under a running server (the web page's restore restarts it for you).
If the file can't be read (`Permission denied`), the backup belongs to another user: run `chmod 644` on it for
the restore, then `chmod 600` again.

**Bring in results from another server** (only the photo results of another server's backup, nothing else; see
[user guide: Bring in results from another server](howto/bring-in-results-from-another-server.md)), with the
server running, the file copied into the volume first:

```sh
docker compose cp ./backups/other-server.tar.gz.enc forecast:/data/other-server.tar.gz.enc
docker compose exec forecast chforecast merge-results /data/other-server.tar.gz.enc --dry-run
docker compose exec forecast chforecast merge-results /data/other-server.tar.gz.enc
docker compose exec forecast rm /data/other-server.tar.gz.enc
```

`--dry-run` only shows what would come in. A protected backup asks for its password (or `--password-file FILE`).
`--add-unseen` also adds photos the server hasn't found in its source yet, as processed: use it only when the
source holds the very same files. The file's settings, admin access key, share keys, setup state, storage sign-ins and
SFTP keys are never used.

</details>

`docker compose down` keeps the volume; only `docker compose down -v` deletes it. The HTTPS certificates live in
`cheaphunter-caddy-data` and are simply requested again if lost.

## Updates

> **Portainer, NAS or Windows-or-Mac stack from v0.1.24 or older?** Those stacks had no `/drive` line, so photos
> uploaded, sent to the SFTP inbox or copied from SD cards were kept inside the container, and an update deletes
> them. Copy them first and add the photos volume: [Keep your photos when you update](howto/keep-your-photos-when-you-update.md).
> The installer and the project's `docker-compose.yml` always had it: nothing to do there.

Step by step, for the way you installed it (installer, Raspberry Pi, Docker Compose, Portainer or a NAS, Windows or
Mac): [Update the server](install/update.md).

**Knowing when there's a new version:** the server can check for you. Turn on **Check for new versions** in
**Settings → Status → Updates** (or under **Server tools** on the CheapHunter app's Server screen, or `UPDATE_CHECK=true` in `.env`). It's off by
default. When it's on, the server asks GitHub's public releases API for the newest version number once shortly
after it starts and then once a day, with no token and nothing about you (only the request, with a User-Agent
naming the server and its version), and the admin sees **Update your server** at the top of **This week**; tap it
for these steps. It never updates by itself. Turned off, it contacts nothing. What's sent and GitHub's limits:
[data-sources.md](data-sources.md#github-releases-api-update-check).

On a Raspberry Pi set up with the [Raspberry Pi steps](install/pi/README.md), the files are in `~/cheaphunter`:

```sh
cd ~/cheaphunter
curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/docker-compose.yml
docker compose --profile sdcard pull
docker compose --profile sdcard up -d
```

With Portainer, see [Updating the stack](#portainer-updating-the-stack). Otherwise, run the installer one-liner again. It always fetches the newest release's installer, which installs that release:
on an existing install it asks "Update it?", then downloads that release's `docker-compose.yml` (the previous one
is kept as `docker-compose.yml.old` if it changed), pulls the new image and restarts the containers. Your `.env`
and the data volumes are kept; if the new `.env.example` has settings your `.env` doesn't, it lists them (their
defaults apply until you add them).

```sh
curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
```

By hand, it's the same:

```sh
cd /opt/cheaphunter-forecast
VERSION=v0.1.61      # the newest version on the Releases page
sudo curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/docker-compose.yml
sudo curl -fsSL -o .env.example https://github.com/ilikehamradio/CheapHunterForecast/releases/download/$VERSION/env.example
sudo docker compose pull
sudo docker compose up -d                    # add --profile https with built-in HTTPS
```

Each release's `docker-compose.yml` names its exact image version (e.g. `:0.1.61`), so `docker compose pull` on its
own never upgrades you by surprise: it only fetches that same version again. Updating always means a newer
`docker-compose.yml`, as above. To stay on (or try) another version, set `CHF_IMAGE_TAG` in `.env` to it (e.g.
`CHF_IMAGE_TAG=0.1.61`); it wins over the version in `docker-compose.yml`, and the installer keeps it on updates
(remove it to follow the releases again). Database changes are applied automatically on start. Make a backup before a big update anyway.

Image tags, for each release `vX.Y.Z`: `X.Y.Z`, `X.Y`, `X` and `latest` (a pre-release such as `vX.Y.Z-rc.1` gets
only its own tag). Images are built for `linux/amd64` and `linux/arm64`.

## Installer reference

What the installer checks before changing anything, and what it does about it:

| It finds | What it does |
|---|---|
| Docker and Compose 2.24+ | Uses them. Nothing is reinstalled. |
| Nothing Docker-like | Explains, then asks before installing Docker with get.docker.com (Debian, Ubuntu, Raspberry Pi OS, Fedora, CentOS, RHEL; needs sudo). |
| An older Compose, or only `docker-compose` v1 | Explains. If your Docker package repository has the compose v2 plugin, it offers to install it (`apt-get` or `dnf`, after asking); v1 is left alone. Otherwise it tells you how and stops. A standalone `docker-compose` 2.24+ is used as is. |
| Docker installed but not running | Offers `systemctl enable --now docker` (asks first). |
| Docker it can't use (permission denied) | Stops: run it with sudo, or add yourself to the `docker` group yourself. It never changes groups. |
| Podman, the Docker snap, Docker Desktop, rootless Docker | Explains the catch (untested, folder access, ports 80/443) and asks whether to go ahead anyway. It never replaces or removes them. Podman without a `docker` command: it stops. |
| Ports 80/443 already in use (built-in HTTPS chosen) | Says what holds them (often a reverse proxy) and offers Route B instead: no Caddy, `BIND_ADDR=127.0.0.1`. |
| `HTTP_PORT` (80, or 8080 with the built-in HTTPS) in use, e.g. by Nginx Proxy Manager | Explains, and asks for another port (suggesting the first free one of 8080-8089). Without a terminal it takes that free port and says so; if you gave `HTTP_PORT` yourself, it stops instead. On an update it asks before restarting. |
| An install from before port 80 was the default (its `docker-compose.yml` said 8080, and `.env` has no `HTTP_PORT`) | Writes `HTTP_PORT=8080` to `.env`, so the server stays where it was. |
| An existing install in the folder | Offers to update it (keeps `.env` and the volumes) or to stop. |
| An install running from another folder | Stops, and tells you to rerun with that folder. |
| Existing `cheaphunter-*` volumes or containers | Tells you. They're reused, never deleted. |
| Other containers | Mentions them; not a problem. |

Every change to the system (installing packages, starting Docker, creating the install folder and starting
containers) is listed and needs a yes first. It never opens firewall ports, changes groups or deletes anything.

**Answers up front.** Each answer can be set as a variable, e.g.
`curl -fsSL .../install.sh | sudo DOMAIN=forecast.example.com LAT=33.30 LON=-108.45 TZ=America/Denver bash`:

| Variable | Meaning |
|---|---|
| `INSTALL_DIR` | Install folder (default `/opt/cheaphunter-forecast`). It may already hold a `docker-compose.override.yml`. |
| `TZ`, `LAT`, `LON`, `PHOTO_SOURCE`, `PHOTO_DIR`, `PUBLIC_URL`, `HTTP_PORT`, `BIND_ADDR` | As in `.env`. `PHOTO_DIR` (default `<install folder>/photos`, created if missing) is asked for and used only with a `local:` source; with `rclone:` no host folder is made or mounted |
| `DOMAIN` | Your domain, `sslip` for `<ip>.sslip.io`, or `none` for no built-in HTTPS |
| `CHF_REF` | Release tag whose files to install, e.g. `v0.1.61` (default: the installer's own release). Better: run that release's own installer, `.../releases/download/v0.1.61/install.sh` |
| `CHF_NONINTERACTIVE=1` | Never prompt (also the case with no terminal) |
| `CHF_MODELS` | `download` or `skip`: the detection models (about 390 MB from this project's GitHub release) at the end. Asked, default yes; without a terminal and without `CHF_MODELS` they're skipped (tap **Download models** on the web page later) |

Yes/no answers take `1` or `0`: `CHF_YES` (go ahead with a new install), `CHF_UPDATE` (update an existing one),
`CHF_INSTALL_DOCKER`, `CHF_INSTALL_COMPOSE`, `CHF_START_DOCKER`, `CHF_USE_OWN_PROXY` (ports 80/443 taken: use your
own proxy), `CHF_PORTS_BUSY_OK` (update while a port is taken) and `CHF_ALLOW_UNSUPPORTED` (Podman, snap, Docker
Desktop, rootless).

**Without a terminal it fails safe.** Questions with a harmless default (time zone, location, photo source) take
it, but `DOMAIN` must be given, and any yes/no question without its variable stops the installer with a message
naming the variable, before anything is changed. A fully unattended new install, for example:

```sh
curl -fsSL .../install.sh | sudo CHF_NONINTERACTIVE=1 CHF_YES=1 DOMAIN=none \
    PUBLIC_URL=https://forecast.example.com BIND_ADDR=127.0.0.1 TZ=America/Denver LAT=33.30 LON=-108.45 bash
```

and an unattended update: `curl -fsSL .../install.sh | sudo CHF_NONINTERACTIVE=1 CHF_UPDATE=1 bash`.

**Which release it installs.** Each release attaches its own `install.sh`, with that release's version written
in it (`CHF_VERSION`), and it downloads `docker-compose.yml` and `.env.example` from that same release
(`.../releases/download/v<CHF_VERSION>/`). `releases/latest/download/install.sh` is always the newest release's
installer, so the one-liner installs, or updates to, the newest release. Pre-releases are never "latest".

For testing the installer itself: `CHF_RAW_BASE` (where to download the two files from, default
`https://github.com/ilikehamradio/CheapHunterForecast/releases/download`; they're fetched from
`$CHF_RAW_BASE/$CHF_REF/`, as `env.example` or else `.env.example`, so a git tree such as
`https://raw.githubusercontent.com/ilikehamradio/CheapHunterForecast` with `CHF_REF=master` works too),
`CHF_SKIP_PULL=1` (use an image already on the machine instead of pulling), and `COMPOSE_PROJECT_NAME` (a throwaway
project name).

## Building from source

For developing, or for trying the server before an image is published. In a clone of the repo:

```sh
git clone https://github.com/ilikehamradio/CheapHunterForecast && cd CheapHunterForecast
docker compose -f docker-compose.yml -f compose.dev.yml up -d --build   # .env optional
docker compose exec forecast chforecast setup-link                       # then finish setup in the browser
```

Building needs Docker's `buildx` part. Docker from docker.com has it; some Linux distributions have it as its own
package (often `docker-buildx`). Without it the build stops with *"BuildKit is enabled but the buildx component is
missing"* or a message about an invalid platform. Running a published image doesn't need it.

`compose.dev.yml` only adds `build: .` to the published `docker-compose.yml`, so everything else (volumes, ports,
the `https` profile) is identical. The image it builds gets the same `ghcr.io/...` name, so later plain
`docker compose` commands use it, until a `docker compose pull` replaces it. Note that the volumes have fixed names:
a development stack on the same machine as a real install shares its data volume. Use another machine, or a
`docker-compose.override.yml` that renames the volumes, to keep them apart. For a multi-arch build like the release
workflow's: `docker buildx build --platform linux/amd64,linux/arm64 .`.

`.github/workflows/ci.yml` runs the tests, and checks that the version agrees across files, on every push and pull
request. It runs the tests a second time in the Docker image's base (Debian bookworm), so the older SQLite the
server runs on there is tested too. A test that needs an older database drops columns with
`tests/oldschema.drop_columns`, never a bare `DROP COLUMN` (older SQLite gets that wrong when a column comment has
a comma).

## Releasing

For maintainers. The version lives in four places: `pyproject.toml`, `src/chforecast/__init__.py`, the image tag
in `docker-compose.yml` and `CHF_VERSION` in `deploy/install.sh`. `tools/release.sh` sets them together, and
`tools/check_version.sh` checks they agree (CI runs it on every push). The copy-paste examples in `README.md` and
`docs/` pin the current version too: `tools/release.sh` moves them to the new one (screenshot lines and "vX or
older" notes keep theirs), and `tests/test_doc_versions.py` fails if a doc names any other version. Examples that
aren't about a real release use `X.Y.Z`.

On public master pushes, `.github/workflows/master.yml` runs both CI suites. If the tested commit is still
at the tip and untagged, it increments the stable patch version, pushes the release commit and tag together,
and starts the image workflow on that tag. Pull master before your next change. If dispatch fails after the
push, run the image workflow from the existing tag in GitHub Actions.

For manual major, minor or pre-release versions, follow these steps.

1. On an up-to-date, clean `master`, with the changes for the release merged:

   ```sh
   tools/release.sh X.Y.Z
   ```

   It refuses a dirty working tree, a version that isn't `X.Y.Z` (or `X.Y.Z-rc.1` style), and an existing tag.
   It sets the version, runs the tests (undoing the change if they fail), commits `Release vX.Y.Z` and adds an
   annotated tag `vX.Y.Z`. It pushes nothing.
2. Look it over (`git show`), then push the commit and the tag together, as the script prints:

   ```sh
   git push --atomic origin master vX.Y.Z
   ```

3. The tag runs `.github/workflows/image.yml`: it checks the tag matches the four files, runs the tests, builds
   and pushes the multi-arch image to `ghcr.io` (tags `X.Y.Z`, `X.Y`, `X` and `latest`; a pre-release gets only
   its own), and only then creates the GitHub release, with generated notes and `install.sh`,
   `docker-compose.yml` and `env.example` attached. A release therefore never points at an image that isn't
   there. If a job fails, fix the cause and re-run the workflow for the same tag; a re-run refreshes the assets of
   a release that already exists.

Publishing and the release only run while the GitHub repository is public; in a private repository the workflow
stops after the tests. After the first publish, check the package's visibility on `ghcr.io` (your GitHub profile,
Packages, cheaphunter-forecast, Package settings): if it's private, make it public, or `docker compose pull` is
refused.

## Troubleshooting

Look at the logs first: `docker compose logs -f forecast` (Ctrl+C to stop watching). A summary:
`docker compose exec forecast chforecast status`.

| What you see | What to do |
|---|---|
| The one-liner fails with `curl: (22) The requested URL returned error: 404` | No release is published yet, so `releases/latest/download/install.sh` doesn't exist (or the URL has a typo). See [Building from source](#building-from-source). |
| Installer: "couldn't download …/docker-compose.yml. Is vX.Y.Z a published release?" | That release tag (`CHF_REF`, or the installer's own) has no files attached, or the network is down. Nothing was changed. Use the newest release's installer. |
| Installer: "couldn't download the server image" | The release's image isn't published (yet), or the network is down. The installer never builds locally; see [Building from source](#building-from-source). |
| Portainer: `pull access denied`, `manifest unknown` or `not found` for the image | The version isn't published (yet), or has a typo. Check the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page, or [build the image first](#if-no-release-is-published-yet-build-the-image-first). A self-built image needs `pull_policy: never`. |
| Portainer: `network your-proxy-network declared as external, but could not be found` (or another name) | The network named in the stack doesn't exist: `your-proxy-network` is a placeholder. Put your proxy's network name in both places (`docker network ls`, or Portainer → **Networks**), or create one ([Stack 1](#stack-1-cloud-photos-behind-a-reverse-proxy)). |
| NPM shows "502 Bad Gateway" | NPM can't reach the server: both must be on the same Docker network, and the forward host must be the container name (`cheaphunter-forecast` in the Portainer stacks) with port 80. |
| `docker compose` complains about `configs` or `content`, or the installer says Compose is too old | Docker Compose is older than 2.24. Update the compose plugin ([installer reference](#installer-reference)). |
| Caddy keeps restarting, log says "set DOMAIN in .env" | Built-in HTTPS needs `DOMAIN` in `.env`. Set it, or start without `--profile https`. |
| **Settings** says "Download the animal models", photos waiting | Tap **Download models** in **Settings → Advanced → Detection models** ([step 3](#3-install-the-models)). No restart needed. |
| Download models fails | The message says why: no internet on the server (it needs `github.com` and `release-assets.githubusercontent.com`), not enough disk space (about 500 MB free), or a damaged download (thrown away; tap **Try again**). Offline servers: [copy them in](#instead-build-or-copy-them-yourself-offline-servers). |
| **Photos come from** says **Problem** in **Settings → Status** | Local: check `PHOTO_DIR` exists and is readable by `PUID`/`PGID`. Cloud: the sign-in expired or the folder moved; see [sources.md](sources.md#troubleshooting). |
| "Your cameras need a location" at the top of **This week** | Set your location in **Settings → Location & time** (or `.env`). |
| "Not enough visits on camera yet to forecast any animal" | An animal needs about a dozen visits before it gets a forecast. The season log still shows every visit. |
| No QR code / `PUBLIC_URL is not set` | Set your server's address in **Settings → Sharing & access → This server's address**, or `PUBLIC_URL` in `.env`. |
| Warning that `PUBLIC_URL` is plain http | Expected on a home network (Route C). Across the internet, set up https ([reverse-proxy.md](reverse-proxy.md)). |
| The app can't connect | Open `<your address>/api/v1/health` on the phone's browser. If that fails, it's the network, firewall or proxy. Route C only works on your home Wi-Fi. |
| Certificate errors (Route A) | Ports 80 and 443 must be open to the VM, and `DOMAIN` must point at it. `docker compose logs caddy` shows why. |
| Some photos "failed" | They're tried again at the next start, when the photo folder changes or when your storage answers again. `docker compose exec forecast chforecast retry` queues them again now. |
| Photos under the wrong camera, or times off by an hour | Check the folder layout above, and each camera's clock setting in **Settings → Cameras & properties → Cameras** ([fix a camera's clock](howto/fix-a-camera-clock.md)). |
| "database is locked" errors | The data volume is on a network share. Move it to a local disk ([Why SQLite](#why-sqlite)). |
| The app or a page says "This server isn't set up yet" (503) | Nobody has finished the first setup step. Open the setup link: `docker compose exec forecast chforecast setup-link` shows it. |
| The setup page asks for a code although you're at home | The server couldn't be sure you're on its home network (Docker's IPv6 or localhost forwarding, a proxy on the host, a tunnel, a Tailscale address: see [how the server knows](#how-the-server-knows-youre-at-home)). Use the setup link. |
| "Too many wrong codes" | Wait 5 minutes (or restart the container), then copy the code again from the log. |
| The server won't start after `DRIVE=photo-drive`: `error while mounting volume`, `no such file or directory` | The drive isn't plugged in, or isn't named `CHFPHOTOS` (or `DRIVE_LABEL`). Plug it in and `docker compose up -d` again. To run without it, take `DRIVE` out of `.env`. |
| `error while mounting volume ... invalid argument` or `unknown filesystem type` | `DRIVE_FS` doesn't match the drive's format (exfat, vfat, ntfs3, ext4), or for ext4 `DRIVE_OPTIONS=noatime` is missing. Fix `.env`, run `docker volume rm cheaphunter-photo-drive`, then `docker compose up -d`. |
| The server won't start with the drive: `failed to copy file info ... lchown ... operation not permitted` | Your `docker-compose.yml` is from v0.1.8 or older: get the current one, or change both `${DRIVE:-internal-storage}:/drive` lines to end in `:/drive:nocopy`. Then `docker compose up -d` again. |
| The drive says "Read-only" or "Not responding" in **Settings → Photos** | The drive had an error. Stop the server, check the drive on a computer, plug it back in, start again. |
| SFTP app: "connection refused" | The inbox is off (**Settings → Photos → SFTP inbox**), the port is wrong (2222), or your device isn't on the home network. |
| SFTP app: "permission denied" when copying | Upload-only mode: files can't be replaced, read back or deleted. Upload under a new name, or set `SFTP_MODE=readwrite` in `.env`. |
| SD-card import: "The SD-card add-on isn't running" | Start with `docker compose --profile sdcard up -d` (Portainer: `COMPOSE_PROFILES=sdcard`). `docker compose logs sdcard` shows why it stopped. |
| A card is put in and nothing happens | Turn on **Copy cards on their own** in **Settings → Photos**. The card must be FAT32 or exFAT; a card the computer opened by itself (a desktop) is left alone. |
| A card isn't copied | The first time, the server waits until you say which camera the card is from: pick it in **Settings → Photos & storage**, under **Copying now**. |
| Forgot the admin access key | `docker compose exec forecast chforecast pair` shows it (or `docker compose exec forecast cat /data/api_token`). |

More for proxies: [reverse-proxy.md](reverse-proxy.md#troubleshooting). For cloud storage:
[sources.md](sources.md#troubleshooting).

## Why SQLite

The server keeps everything in one SQLite database file instead of a separate database server. That keeps the
whole thing to **one container and one volume**: nothing else to install, update or secure, and a backup is one
file copy. SQLite runs in WAL mode, so the app and the web page read while new photos are processed.

One rule: **keep the data volume on a local disk**, not on a NAS share mounted over SMB/CIFS or NFS. SQLite relies on
file locking that network shares don't do reliably, which can corrupt the database. The default named volume is
on the machine's own disk, which is right. Your **photos** can live on a NAS: they're only read.
