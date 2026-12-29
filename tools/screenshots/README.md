# Documentation screenshots

`shoot.sh` re-makes the web-page pictures in [docs/images/](../../docs/images/) from **made-up demo data**, in a bit
over a minute. Run it again whenever the pages' look changes.

```sh
tools/build_pages.sh /path/to/cheapHunter            # the web pages, once (or set CHF_UI_DIR to a built dist-server)
tools/screenshots/shoot.sh /tmp/shots                # somewhere else, to look at first
tools/screenshots/shoot.sh                           # docs/images/*.webp
SHOTS_ONLY="gallery backup" tools/screenshots/shoot.sh /tmp/shots   # only these jobs (the names in the .cjs files)
```

It ends with **FAILED** and the job's name if a picture couldn't be taken; the others are still written.

## What it does

1. Builds a throwaway database with `tools/demo_db.py --fake --photos demo-photos` in a temporary folder: three made-up
   properties, five cameras, made-up weather and sightings. Each sighting shows one of the photos in
   [demo-photos/](demo-photos/README.md) (trail-cam photos by the project author, CC BY 4.0; see
   [docs/media.md](../../docs/media.md)). Placeholder model files only make the models read as installed: they never run.
2. Starts six throwaway servers on `127.0.0.1`, ports 8765 to 8770: the demo; one with made-up teaching
   (`teach_demo.py`); one with a stump and a salt block in its photos (`objects_demo.py`); a pretend Raspberry Pi with a
   drive and an SD card (a made-up `/proc` tree and a folder: no real drive or card is touched); and two that nobody
   has set up yet. The demo location (33.30, -108.45) is on public land open to hunting.
3. Runs the scripts side by side, each in a headless Chromium with a fresh profile that can only reach those servers:

   | Script | Pictures |
   |---|---|
   | `web.cjs` | Sign-in, This week, Season log, Gallery, Patterns, How to, and the Settings screens |
   | `teach.cjs` | Teach, Photos, the photo viewer, Wrong animal?, things that aren't animals |
   | `storage.cjs` | The drive, the SFTP inbox, SD cards, uploads, and the setup's drive step |
   | `setup.cjs` | The first-run setup, and the server right after it |
   | `phone.cjs` | The phone app (optional, below) |

4. Converts them to WebP (at most 1280 px wide), stops the servers and deletes the temporary folder.

`kit.cjs` is what they share: opening a page signed in, waiting until it's quiet, and `screen` (the whole screen) or
`part` (some sections of it). Before each picture it replaces the temporary folder, this computer's address, the share
keys and the fingerprints with made-up ones, and `workpath.cjs` refuses a picture that still shows the folder.

Some states are answers made up inside the browser (`web_demo.cjs`, `folders_demo.cjs`, `picker_demo.cjs`,
`tidy_demo.cjs`): progress bars, a newer version, storages that aren't there, a merge. Nothing is sent, moved or
downloaded for them. No sign-in page of a provider is ever opened, and no connection to one is ever tried.

## Checks that use a browser

- `workpath_check.cjs`: the folder's name never gets into a picture (`tests/test_screenshot_tools.py`).
- `zoom_check.cjs`: the pictures on the how-to website open and zoom (`tests/test_howto.py`).
- `upload_big.cjs`: hundreds of photos uploaded through the page, a lost connection waited out, none sent twice
  (`CHF_LAYOUT=1 pytest tests/test_upload_big.py`; it needs the built pages).

## Phone app shots (optional)

With a checkout of the CheapHunter app that has a built web app in `dist/` (`npm install` and `npm run build:web`
there; `npm install` also copies the browser database's `public/assets/sql-wasm.wasm`, without which the app never
gets past loading and `phone.cjs` times out at the disclaimer), also run:

```sh
CHEAPHUNTER_APP=/path/to/cheapHunter tools/screenshots/shoot.sh
```

This serves that `dist/` with `vite preview` on `127.0.0.1:4173` (it only reads), and `phone.cjs` pairs it with
the demo server at a phone-sized viewport, typing the example address (`192.168.50.50`) and the key
under **Type the address** (the key shows only as dots). Every request to that address is answered by Playwright from the demo
server, inside the browser, so nothing is ever sent to it; and the browser is started with a dead local proxy
(`127.0.0.1:9`), so a request the script didn't answer fails on this computer and can't leave it either. The app tries https first, which fails (the browser
refuses it), so its one-time http question appears and is captured too. The demo server
gets `ALLOWED_ORIGINS=http://127.0.0.1:4173` so the browser build may call it. The app's first-start disclaimer is
accepted in the throwaway profile.

All `app-*` pictures in `docs/images/` come from `phone.cjs`, together, from the app's browser build with a drawn status
bar. `app-setup-link` pastes a made-up `https://forecast.example.com/setup?code=XXX-XXX-XXX` link (never opened), and
`app-setup-required` is a try against the still unclaimed setup server, so the phone part runs before `setup.cjs`
sets that server up. `app-update-check`'s newer version and `app-offline`'s silent server are answered in the browser.
For `app-activity`, `app-menu` and `app-gallery` the app is paired with its own address, answered from the demo server, so its cards show their
photos as the Android app does. The "Hunting buddy" key is made in the app on the throwaway demo server, opened in a
second fresh profile and revoked; the pictures show only the start of its message, never the key. The app shows an
Android share sheet after a key is made; a browser can't, so there is no picture of it.

## Requirements

- This repo's Python environment (`.venv`, or set `PYTHON=/path/to/python`).
- Node.js with npm, and ImageMagick 7 (`magick`).
- Playwright and its headless Chromium are installed on first run into `~/.cache/chforecast-screenshots`
  (override with `SHOTS_TOOLS=/some/dir`), never into the repo.

Other settings: `SHOTS_PORT` (the first of the six ports, 8765), `SHOTS_SFTP_PORT` (8781), `SHOTS_APP_PORT` (4173),
`SHOTS_WIDTH` (1280), `SHOTS_QUALITY` (80). `shoot.sh` stops at once if one of its ports already answers.

## Rules for new shots

The repo is public. Shots come from `--fake` data only, never from a real archive or a real server. Nothing
personal may appear: no real names, camera ids, coordinates, paths, tokens or keys. Any location shown must be the
public-land demo location above, never private land. Keep each image small
(under about 200 KB) and give it alt text where it's used.

## Install-guide shots (virtual machines)

The step-by-step install pages ([docs/install/](../../docs/install/start.md)) show real runs, made in throwaway
virtual machines so the computer taking them is never changed. Their pictures are in `docs/install/images/`; the
tools are in [install/](install/):

- **Terminal pictures** (`term.cjs`, `tmux.sh`): the commands are typed into a `tmux` session inside the VM over
  SSH, and `tmux capture-pane -e` saves what the screen shows, colors included. `term.cjs` draws that text in a
  terminal window (QR codes as crisp squares).
  For v0.1.48 the words of `linux-03` to `linux-07` were brought up to the current installer by hand instead of a
  new run (its questions, the version, the example address), with the real `setup-link` answer and QR code of a
  throwaway server; in `pi-console` only the address was changed.
- **Browser pictures** (`vmweb.cjs`): a headless Chromium with a fresh profile opens the server, Portainer or Nginx
  Proxy Manager in the VM through its forwarded port on `127.0.0.1`. The address bar shows the example address
  `http://192.168.50.50`: every request to it is answered by Playwright from the forwarded port, so the browser
  never contacts that address. Guards: the VM must be on `127.0.0.1`, any other request to a `192.168.x.x` address
  stops the run, the browser's proxy is a dead local port and no hostname resolves, and a navigation that wasn't
  intercepted stops the run.
  The Portainer and Nginx Proxy Manager pictures are the earlier runs' pages with the address bar redrawn to that
  address (and, in `portainer-09`, the address in two log lines). `VMWEB_FOR` makes the requests look like a
  home-network visitor's, for the setup page without its code.
- **Raspberry Pi Imager**: the official Imager AppImage (from Raspberry Pi's GitHub releases, checksum checked) in
  an Ubuntu VM under Xvfb, driven with `xdotool`, writing to a virtual USB card reader.
- **The Pi itself** (`pi-emulator/`): `qemu-system-aarch64` from Debian, inside a container (no root needed on the
  host), runs QEMU's `raspi3b` machine on the card Imager wrote: the Pi OS kernel, its device tree with the `dwc2`
  USB overlay and without the watchdog (QEMU's reset loops), no initramfs (its first-boot resize is done on the
  image file instead), and a USB network adapter, for which `network-config` gets a `usb0` entry. Slow (Docker's
  install takes about 15 minutes) but real: the same Raspberry Pi OS, Docker and server image as on a Pi.
- The VMs use Ubuntu 24.04 and Debian 12 cloud images with cloud-init, QEMU user-mode networking only, at most
  4 GB of memory and 4 CPUs each. Names (`hunter`, `trailcam`, `forecast-pc`), passwords and addresses are made
  up; setup codes and tokens belong to throwaway servers.
