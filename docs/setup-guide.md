# Setup guide

This guide takes you from nothing to a working forecast on your phone. Pick **one** of the three routes in step 1,
then do the rest in order.

- [1. Install the server](#1-install-the-server)
  - [Route A: a fresh cloud VM, with built-in HTTPS](#route-a-a-fresh-cloud-vm-with-built-in-https)
  - [Route B: behind a reverse proxy you already run](#route-b-behind-a-reverse-proxy-you-already-run)
  - [Route C: a box on your home network (Raspberry Pi, old PC, NAS)](#route-c-a-box-on-your-home-network)
- [2. Connect your photos](#2-connect-your-photos)
- [3. Install the models](#3-install-the-models)
- [4. Sign in to the web app](#4-sign-in-to-the-web-app)
- [5. Pair the CheapHunter app](#5-pair-the-cheaphunter-app)
- [6. Share with someone (optional)](#6-share-with-someone-optional)
- [Backups](#backups) · [Updates](#updates) · [Troubleshooting](#troubleshooting) · [Why SQLite](#why-sqlite)

You need a Linux machine that can run Docker: a $5-a-month cloud VM, a Raspberry Pi 5 (64-bit OS), an old PC or a
NAS that runs containers. 2 GB of memory is enough to start. All commands below run on that machine, in a terminal
(over SSH for a VM).

> **Status:** early development. The installer and the Docker Compose steps haven't yet been run end to end on a
> real VM, and no prebuilt image is published yet, so the first start builds the image on your machine (a few
> minutes). If something here doesn't match what you see, please open an issue.

## 1. Install the server

### Route A: a fresh cloud VM, with built-in HTTPS

Best if you don't already run a web server. You get a real `https://` address with a free certificate, without
buying a domain.

1. **Create the VM.** Debian or Ubuntu, 1 or 2 CPUs, 2 GB of memory, 20 GB of disk.
2. **Open ports 80 and 443** in your provider's firewall (often called "security group" or "firewall rules").
   Let's Encrypt needs both to issue the certificate. Don't open 8080.
3. **Run the installer:**

   ```sh
   curl -fsSL https://raw.githubusercontent.com/ilikehamradio/CheapHunterForecast/master/deploy/install.sh | sudo bash
   ```

   Prefer to read it first? Download it, look it over, then run `sudo bash install.sh`.

4. **Answer the questions.** Press Enter to accept the suggestion in brackets.

   | Question | What to enter |
   |---|---|
   | Time zone of your cameras | e.g. `America/Denver`. Use the zone your cameras' clocks are set to. |
   | Latitude, Longitude | Your hunting area, roughly, e.g. `40.0` and `-90.0`. Two decimals is plenty: it's rounded to about 10 km before any weather request. Leave blank to skip (no weather or sun times until you set it). |
   | Photo source | Press Enter for `local:/photos` now. You can connect cloud storage later in the web app ([step 2](#2-connect-your-photos)). |
   | Folder that holds the photos | Press Enter for the suggestion, or give a folder on this machine. |
   | HTTPS address | Press Enter for **`sslip`**: a free name like `203-0-113-5.sslip.io` made from the VM's public IP. Or type your own domain, e.g. `forecast.example.com` (point its DNS A record at the VM first). |

   It installs Docker, writes the settings to `/opt/cheaphunter-forecast/.env`, starts the server with Caddy
   (which gets the certificate), and prints a QR code.

5. **What you should see** at the end: a QR code, then lines like

   ```
     URL:   https://203-0-113-5.sslip.io
     Token: (a long random string)
   Dashboard: https://203-0-113-5.sslip.io/
   ```

   A warning that no detector model is installed is normal at this point ([step 3](#3-install-the-models)).

The installer is safe to run again: it keeps your `.env` and your data. To answer without prompts, set the values
first, e.g. `curl ... | sudo DOMAIN=forecast.example.com LAT=40.0 LON=-90.0 TZ=America/Denver bash`.

About sslip.io: it's a free public DNS service that turns `203-0-113-5.sslip.io` into the address `203.0.113.5`. It
only answers DNS lookups; your traffic goes straight to your VM. To find the VM's public IP, the installer asks
`api.ipify.org` once. If you'd rather not rely on either, use your own domain.

From now on, run the `docker compose` commands in this guide from the install folder:

```sh
cd /opt/cheaphunter-forecast
```

With built-in HTTPS, add `--profile https` whenever you run `docker compose up -d`, so Caddy keeps running:
`docker compose --profile https up -d`.

### Route B: behind a reverse proxy you already run

If you already run Nginx Proxy Manager, Traefik, Caddy, nginx/SWAG, a Cloudflare Tunnel or Tailscale, let it
handle HTTPS and skip the built-in Caddy.

1. **Install Docker** with the Compose plugin, if it isn't there yet (`docker compose version` should print a
   version).
2. **Get the code and the settings file:**

   ```sh
   sudo git clone https://github.com/ilikehamradio/CheapHunterForecast /opt/cheaphunter-forecast
   cd /opt/cheaphunter-forecast
   sudo cp .env.example .env
   sudo nano .env
   ```

3. **Fill in `.env`.** At least:

   ```sh
   TZ=America/Denver
   LAT=40.0
   LON=-90.0
   PUBLIC_URL=https://forecast.example.com     # the address your proxy serves
   TRUSTED_PROXIES=172.16.0.0/12               # your proxy's IP or Docker network
   BIND_ADDR=127.0.0.1                         # if the proxy runs on this same machine
   PHOTO_DIR=/srv/trailcam                     # folder with one subfolder per camera, if local
   ```

   Leave `DOMAIN` empty.

4. **Start it:**

   ```sh
   sudo docker compose up -d
   ```

5. **Point your proxy at it** (port 8080; host `forecast` on a shared Docker network, or `127.0.0.1`). Step-by-step
   for each proxy, including Access Lists and SSO, is in **[docs/reverse-proxy.md](reverse-proxy.md)**.
6. **Check it:** `https://forecast.example.com/api/v1/health` in a browser should show `{"ok":true,...}`.

The installer can do steps 1 to 4 for you: run it as in Route A and answer **`none`** at the HTTPS question. It
then asks for your `PUBLIC_URL` and doesn't start Caddy.

### Route C: a box on your home network

A Raspberry Pi 5 (64-bit Raspberry Pi OS), an old PC or a NAS at home, reached over plain `http://` on your own
Wi-Fi. Simplest to set up; the app can reach it only when your phone is on your home network (or over a VPN such
as Tailscale).

1. **Give the box a fixed address** on your network (a DHCP reservation in your router), e.g. `192.168.1.50`.
2. **Install** with the installer and answer **`none`** at the HTTPS question, then give
   `http://192.168.1.50:8080` as the address:

   ```sh
   curl -fsSL https://raw.githubusercontent.com/ilikehamradio/CheapHunterForecast/master/deploy/install.sh | sudo bash
   ```

   Or by hand, as in Route B steps 1 to 4, with `PUBLIC_URL=http://192.168.1.50:8080` and `BIND_ADDR=0.0.0.0`.
3. **What you should see:** the QR code, and a warning that `PUBLIC_URL is plain http:// on your home network`.
   That warning is expected here: on plain http your token travels unencrypted on your own network, which is a
   small risk at home. Don't forward port 8080 on your router to the internet. If you later want to reach it from
   anywhere, use Tailscale Serve (it gives you an `https://` address; see
   [reverse-proxy.md](reverse-proxy.md#tailscale-only-nothing-public)) instead.

The first start builds the image on the Pi itself, which takes a while. Processing photos is slower on a Pi than
on a PC, but it keeps up with a few cameras.

## 2. Connect your photos

The server needs one folder whose **subfolders are your cameras**:

```
trailcam/
  feeder/        <- camera "feeder"
    2026-11-02/IMG_0001.JPG
  creek/         <- camera "creek"
    IMG_0001.JPG
```

- The top folder name becomes the camera's id. You can give each camera a friendly name later.
- Card dumps named by date (`10-03-2026/`) and photos right in the top folder count as camera `main`.
- Only `.jpg`/`.jpeg` files are read. Folders starting with `.` or `_` are skipped. Copying the same card twice is
  fine: duplicates are counted once.
- The server **only lists and reads** photos. It never moves, changes or deletes anything there.

### A folder on the machine, or a NAS share

Set `PHOTO_DIR` in `.env` to the folder (for a NAS, mount the share on the host first), then restart:

```sh
docker compose up -d          # add --profile https with built-in HTTPS
```

The folder is mounted read-only at `/photos` inside the container. It must be readable by the user the server runs
as (`PUID`/`PGID` in `.env`, set by the installer to your own user). In the web app, **Settings → Photo source →
Folder on this server** lets you pick a subfolder and check it.

### Cloud storage, from the web app

Open the web app ([step 4](#4-sign-in-to-the-web-app)) → **Settings → Photo source**.

![The Photo source card in Settings, showing the current source local:/photos and buttons to connect Dropbox, Google Drive, OneDrive, S3-compatible storage or Backblaze B2](images/settings-photo-source.webp)

**Dropbox, Google Drive or OneDrive:**

1. Click the provider, keep the suggested name, and click **Start sign-in**.

   ![The Dropbox form: a name for the connection on this server, an optional own Dropbox app, and a Start sign-in button](images/settings-cloud-dropbox-start.webp)

2. Click **Open the ... sign-in page**. Sign in with your own account and approve.
3. Your browser then lands on an address starting with `http://localhost:53682/` that **doesn't load**. That's
   expected: the server has no browser of its own, so you carry the approval back by hand. Copy the whole address
   from the address bar, paste it into the box and click **Finish**.

   ![Step two of the sign-in: three numbered instructions, a button to open the sign-in page, and a box to paste the localhost:53682 address into, with a Finish button](images/settings-cloud-dropbox-finish.webp)

4. Pick the folder whose subfolders are your cameras, click **Check this folder** (it counts the photos per camera),
   then **Use as photo source**.

Google Drive and OneDrive are connected read-only. Dropbox, through rclone's own app, gets the access rclone asks
for, although the server only reads; for a Dropbox app that sees just one folder, follow
[docs/sources.md](sources.md#dropbox-start-here) and paste its app key and secret under **Use your own Dropbox app**.

**S3-compatible storage or Backblaze B2:** click it, paste a key that can **only read** the one bucket, click
**Connect**, then pick the folder as above.

![The Backblaze B2 form: name on this server, account and key fields, and Connect and Cancel buttons](images/settings-cloud-b2.webp)

Sign-in tokens and keys stay on your server, in the data volume (`/data/rclone/rclone.conf`, readable only by the
server). They're never shown in the web app or sent anywhere else. More options (rclone in a terminal, other
providers, troubleshooting) are in **[docs/sources.md](sources.md)**.

## 3. Install the models

The server finds animals with two model files that you build once with the export tool. They aren't shipped with
the code.

| File | What it does | Needed? |
|---|---|---|
| `megadetector.onnx` | MegaDetector v6: finds animals, people and vehicles in each photo | **Yes.** Until it's there, photos wait in the queue. |
| `embedder.onnx` + `classifier.json` | BioCLIP image encoder plus a small species classifier (buck, doe, turkey...) | No. Without them, every animal is just "animal" and the forecast covers "any animal". |

Build them on any Linux or Mac computer with Python 3.11 or newer (a PC is much faster than a Pi; about 1 GB of
downloads the first time):

```sh
git clone https://github.com/ilikehamradio/CheapHunterForecast && cd CheapHunterForecast
tools/export/export_models.sh
```

That writes `data/models/megadetector.onnx` and `data/models/embedder.onnx`. The species classifier
(`classifier.json`) is trained from your own labeled photos; how is in
[tools/export/README.md](../tools/export/README.md).

Copy the files to the server's install folder (e.g. with `scp -r data/models you@server:/tmp/`), then on the server:

```sh
cd /opt/cheaphunter-forecast
sudo docker compose cp /tmp/models/. forecast:/data/models/
sudo docker compose restart forecast
```

**What you should see:** in the web app, **Settings → Server** says **Detector: installed**, and the "No detector
model installed" banner is gone. Photos start being processed; the page updates as they finish.

The models are MegaDetector (Microsoft AI for Good Lab, Apache-2.0) and BioCLIP (Imageomics Institute, MIT). See
[tools/export/README.md](../tools/export/README.md) for their licenses and how to credit them.

## 4. Sign in to the web app

Open the address from the installer in a browser:

- Route A: `https://203-0-113-5.sslip.io/` (or your domain)
- Route B: `https://forecast.example.com/`
- Route C: `http://192.168.1.50:8080/`

It asks for the **API token**. To see it, run on the server:

```sh
sudo docker compose exec forecast chforecast pair
```

and copy the `Token:` line. The browser remembers it, so you sign in once per browser. (That command shows the
token only once `PUBLIC_URL` is set. Before that, `sudo docker compose exec forecast cat /data/api_token` prints it.)

![The sign-in screen: Trail-cam forecast, a note on how to find the API token, a token box and a Sign in button](images/web-sign-in.webp)

This token is the **admin** key: it can do everything. Keep it to yourself; give other people a share key instead
([step 6](#6-share-with-someone-optional)).

Then check **Settings → Server settings**: your location, the public address, how often to look for new photos.
Changes made there are saved on the server and apply right away. They override `.env`; **Use .env** puts one back.
The time zone and models stay in `.env`.

![The Server settings card: default latitude and longitude, public address, check interval, visit gap, minimum animal confidence, clock for new cameras, and fetch weather, with a Save button](images/settings-server-settings.webp)

## 5. Pair the CheapHunter app

1. In the web app, open **Settings → Pair CheapHunter (admin)**. It shows a QR code made from your `PUBLIC_URL`
   and the admin token. (Or run `docker compose exec forecast chforecast pair` and scan the QR code in the
   terminal.)

   ![The Pair CheapHunter card: a QR code, the URL https://forecast.example.com, the hidden token with a Show button, and a New token button](images/settings-pairing.webp)

2. In the CheapHunter app: **Forecast → Pair server → Scan QR code**, and scan it. No camera handy? Use **Read QR
   code from a photo**, paste the pairing text, or type the address and key by hand.

   ![The app's Forecast server screen: Scan QR code, Read QR code from a photo, a box to paste the pairing text, and Enter by hand](images/app-pair.webp)

3. **The app always tries `https://` first.** If your server answers only over plain `http://` (Route C), the app
   asks you once before using it. On a private home address it's one question, *"Use an unencrypted connection?"*:
   tap **Use http**. For any other address it warns more strongly and asks twice. Your answer is remembered, and
   the app switches to https by itself if the server gets it later.

   ![The app asking: Use an unencrypted connection? The server didn't answer over https but does over plain http; usually fine on your home network. Buttons Cancel and Use http](images/app-http-question.webp)

4. The app opens its Forecast screen with your best sits and the coming week.

   ![The app's Forecast screen: property and animal choices, the five best sits with dates, times, property and chance of a visit, and the next 7 days as colored hour squares](images/app-forecast.webp)

No QR code? `PUBLIC_URL` isn't set. Set it under **Settings → Server settings → Public address** (or in `.env`),
and the QR code appears.

**New token** (on the pairing card, or `chforecast pair --rotate`) makes a new admin token: every app and browser
using the old one is signed out, so pair again afterwards. Share keys keep working. If you set `API_TOKEN` in
`.env` yourself, change it there instead.

## 6. Share with someone (optional)

Give a hunting partner a **read-only share key** instead of your admin token: **Settings → Share read-only access**.
Type who it's for, tick what they may read (**Forecast**, and if you choose, **Activity**), limit it to some
properties or cameras if you like, and click **Make key**. It shows a QR code they scan in their CheapHunter app,
the same way as above.

The key is shown **once**; the server keeps only a hash of it. A share key can never reach settings,
pairing, photos or the web app. You can change what it can see at any time, or revoke it.

Sharing visit history (**Activity**) is your decision: some states restrict sharing recent game sightings or
trail-camera data during hunting season. Details and screenshots are in the
[user guide](user-guide.md#share-keys).

From the terminal:

```sh
docker compose exec forecast chforecast share create "Hunting buddy"                     # forecast only, all cameras
docker compose exec forecast chforecast share create "Neighbor" --property 2             # one property
docker compose exec forecast chforecast share create "Partner" --scope forecast --scope activity
docker compose exec forecast chforecast share list
docker compose exec forecast chforecast share revoke 3
```

## Backups

Everything the server keeps (the database, the admin token, the models, cloud sign-ins) is in one Docker volume
named **`cheaphunter-forecast-data`**. Your photos aren't in it: they stay in your own folder or cloud.

Back it up (from the install folder):

```sh
docker compose stop forecast
docker run --rm -v cheaphunter-forecast-data:/data -v "$PWD":/out alpine tar czf /out/forecast-data.tgz -C /data .
docker compose start forecast
```

That makes `forecast-data.tgz` in the current folder; copy it somewhere else. To restore it on a new machine,
install as usual, then:

```sh
docker compose stop forecast
docker run --rm -v cheaphunter-forecast-data:/data -v "$PWD":/in alpine sh -c "rm -rf /data/* && tar xzf /in/forecast-data.tgz -C /data"
docker compose start forecast
```

Also keep a copy of your `.env`. `docker compose down` keeps the volume; only `docker compose down -v` deletes it.
The HTTPS certificates live in `cheaphunter-caddy-data` and are simply requested again if lost.

## Updates

Run the installer again: it updates the code, keeps your `.env` and data, and restarts the server. Or, if you
cloned the code yourself (Route B):

```sh
cd /opt/cheaphunter-forecast
sudo git pull
sudo docker compose build forecast           # or `docker compose pull forecast` once a published image exists
sudo docker compose up -d                    # add --profile https with built-in HTTPS
```

Database changes are applied automatically on start. Make a backup before a big update anyway.

## Troubleshooting

Look at the logs first: `docker compose logs -f forecast` (Ctrl+C to stop watching). A summary:
`docker compose exec forecast chforecast status`.

| What you see | What to do |
|---|---|
| Banner "No detector model installed", photos waiting | Install the models ([step 3](#3-install-the-models)) and restart the container. |
| Banner "Can't read the photo source" | Local: check `PHOTO_DIR` exists and is readable by `PUID`/`PGID`. Cloud: the sign-in expired or the folder moved; see [sources.md](sources.md#troubleshooting). |
| Banner "LAT and LON aren't set" | Set your location in **Settings → Server settings** (or `.env`). |
| "Not enough visits to forecast yet" | An animal needs about a dozen visits before it gets a forecast. The season log still shows every visit. |
| No QR code / `PUBLIC_URL is not set` | Set the public address in **Settings → Server settings** or `PUBLIC_URL` in `.env`. |
| Warning that `PUBLIC_URL` is plain http | Expected on a home network (Route C). Across the internet, set up https ([reverse-proxy.md](reverse-proxy.md)). |
| The app can't connect | Open `<your address>/api/v1/health` on the phone's browser. If that fails, it's the network, firewall or proxy. Route C only works on your home Wi-Fi. |
| Certificate errors (Route A) | Ports 80 and 443 must be open to the VM, and `DOMAIN` must point at it. `docker compose logs caddy` shows why. |
| Some photos "failed" | `docker compose exec forecast chforecast retry` queues them again. |
| Photos under the wrong camera, or times off by an hour | Check the folder layout above, and each camera's clock setting in **Settings → Cameras** ([user guide](user-guide.md#cameras)). |
| "database is locked" errors | The data volume is on a network share. Move it to a local disk ([Why SQLite](#why-sqlite)). |
| Forgot the admin token | `docker compose exec forecast chforecast pair` shows it (or `docker compose exec forecast cat /data/api_token`). |

More for proxies: [reverse-proxy.md](reverse-proxy.md#troubleshooting). For cloud storage:
[sources.md](sources.md#troubleshooting).

## Why SQLite

The server keeps everything in one SQLite database file instead of a separate database server. That keeps the
whole thing to **one container and one volume**: nothing else to install, update or secure, and a backup is one
file copy. SQLite runs in WAL mode, so the app and web page read while new photos are processed.

One rule: **keep the data volume on a local disk**, not on a NAS share mounted over SMB/CIFS or NFS. SQLite relies on
file locking that network shares don't do reliably, which can corrupt the database. The default named volume is
on the machine's own disk, which is right. Your **photos** can live on a NAS: they're only read.
