# Documentation screenshots

`shoot.sh` re-makes every image in [docs/images/](../../docs/images/) from **made-up demo data**. Run it again
whenever the web app's look changes.

```sh
tools/screenshots/shoot.sh                 # writes docs/images/*.webp
tools/screenshots/shoot.sh /tmp/shots      # or somewhere else, to compare first
```

What it does:

1. Builds a throwaway database with `tools/demo_db.py --fake --photos demo-photos` in a temporary folder: three
   made-up properties, five cameras, made-up weather and sightings. Each made-up sighting shows one of the real
   animal photos in [demo-photos/](demo-photos/README.md) (trail-cam photos by the project author, CC BY 4.0,
   people-free, info bar cropped off, no metadata; see [docs/media.md](../../docs/media.md)); the other photos are
   tiny solid-color files. No archive, no network, no other real data.
   Twelve of Trail's photos get a second copy, for the Cameras table's copies (its button reads **Delete copies** in
   the shot; on this read-only demo it says Show copies).
2. Adds two made-up share keys, and placeholder model files (onnxruntime's tiny sample model) so the Server card
   reads "installed". The placeholders only load: every demo photo is already processed, so they never run.
3. Starts the server on `127.0.0.1:8765` with fake settings only: `PUBLIC_URL=https://forecast.example.com`, a
   fake admin token, weather off, and the demo location (33.30, -108.45, `America/Denver`): inside the Gila
   Wilderness, Gila National Forest, New Mexico. That is public land open to hunting, and both demo locations
   (the default and the one property with its own) lie inside it, so no shot ever points at private land.
4. Drives a headless Chromium with a **fresh, throwaway profile** that may only reach the local server
   (`shoot.cjs`). Paths of the temporary folder are shown as the Docker paths (`/photos`, `/data`), and the script
   refuses to save a shot that still shows them (`workpath.cjs`). Settings cards load on their own, so a card can
   draw its folder line a moment late: the page is scrubbed, checked, shot and checked again, and the shot is taken
   again if a late card showed the folder; only a folder that stays after scrubbing stops the run. The new share
   key's text is replaced with an obviously made-up one.
5. For the first-run setup shots (`setup-*.webp`, `setup.cjs`), starts a second server on `127.0.0.1:8766`
   (`SHOTS_SETUP_PORT`) that is new and unclaimed: an empty data folder, no admin token, no models, no location or
   address, reading the same made-up photos. It walks the wizard with that server's own setup code at phone size
   (390 px wide, 2x) and desktop size, enters the demo location and the example address `http://192.0.2.50`.
   On a Raspberry Pi, or with a drive at `/drive`, the wizard would ask about an external drive before the photos
   step and count eight steps. The guides show the seven steps every server has, so the script changes the
   wizard's info answer inside the browser to "not a Raspberry Pi, no drive" (`setup_steps.cjs`): the shots read
   "of 7" on any computer, and the run stops if the drive question shows up anyway (`setup-storage` comes from
   `storage.sh`). It waits as long as the page does (300 s, from the moment the step opens) for a slow photo
   check, and says what was on screen if the photos step never comes.
   The "home network" shot pretends to come through a proxy from `192.168.50.20` and is only looked at, never
   pressed. The models step is shot as it is (no models: the Download button, never pressed), and
   `setup-models-progress` with made-up download progress that the browser answers itself for the page's model
   status calls: no model is downloaded and GitHub is never contacted. After the last step it opens the new server's
   report (`web-new-server`, with its "models aren't installed" notice) and two of its Settings cards: Detection
   models with the Download button (`settings-models-download`, never pressed) and pairing with its plain-http
   notice (`settings-pairing-http`).
6. Also takes the README's `web-season-log-dark` (a busy day in the dark theme) and `web-report-phone` (the top of
   the report at 390 px, 2x, in a fresh throwaway context), and in that phone context `web-week-day-phone` (a day of
   the week grid opened with a tap, as big hour blocks, one hour's words open).
7. Converts the shots to WebP (at most 1280 px wide), then stops the server and deletes the temporary folder.

The demo server runs without background thumbnails (`THUMB_WARMUP=false`): with the real demo photos they'd take
minutes and show as progress in the shots. Thumbnails are made as the pages ask for them; the Detection card is
shown with them on (the default), not saved. The layout check (below) saves settings on the demo server, so the
shots are taken after the server is restarted on a clean copy of the demo data. Toasts left over from earlier steps are hidden
in the shots; `settings-restore-wrong-password` shows the restore form with its own red toast, as on the page.

The backup shots (`settings-backup*`, `settings-restore-*`) download a real, password-protected backup of the demo
data with a made-up password, into the throwaway profile only. The restore is shown up to its confirm box, and with
a real wrong-password answer (nothing is replaced); its success message is answered inside the browser, so the demo
server never restarts. `setup-restore` only opens the wizard's restore page.
The re-check shot (`settings-models-recheck`) shows a made-up check half way after a move to BioCLIP 2 (the notice,
the progress with Pause, the Expert threshold with its count, and an earlier run under See what changed), answered in
the browser for `/api/v1/recheck` and its estimate: the demo server has no re-check running and no model runs.
The update-check shots (`web-banner-update`, `settings-updates`) show made-up versions ("Version 0.1.30 is out (you have 0.1.29)", the same whatever the real version is) that the
browser adds to the page's `/api/v1/status` answers itself. The demo server's own Check for new versions stays off,
so nothing asks GitHub. `app-update-check` is the CheapHunter app's `forecast-update-check` shot (its
`scripts/dev/guide-screenshots.mjs`, the web build at phone size against this demo server, with the same made-up
version answered in the browser).
The "Bring in results" shots (`settings-merge-*`) choose a made-up file in the page, and the page's merge calls are
answered inside the browser with made-up numbers (the demo server has nothing left to process): nothing is
uploaded or merged.
The Folders & cameras shot (`settings-folders`) and the layout check's Folders & cameras pass use made-up
storages from `folders_demo.cjs` (a library on this server, a NAS share at `nas.example.lan`, an S3 bucket that
isn't answering), answered inside the browser: nothing is listed, saved or connected.

`howto.cjs` takes the How to page's shots (`web-howto`, `web-howto-article`): `/howto` on the demo server, searched
for a misspelled "camra direction" and one how-to opened. The page needs no token and reads only the server's own
`static/howto.json`.

`facing_check.cjs` is a check too: tests/test_camera_facing.py runs it whenever Playwright is installed here. It
builds the Cameras card's facing and field-of-view control from `webapp/facing.js` in a throwaway headless Chromium (no server, no
network) and drives both sliders with keys, a mouse drag and a touch tap, checking the numbers, hints and preview cone.

`zoom_check.cjs` is a check too: tests/test_howto.py runs it whenever Playwright is installed here. It builds a
how-to page from `tools/docs/zoom.js` and `site.css` in a throwaway headless Chromium (no server, no network) and
opens a picture with a click, a tap and the keyboard, zooms it with the wheel, a double-click and a pinch, drags it,
and closes it with ✕, Esc and a tap on the background.

`morph_check.cjs` is a check too: tests/test_quiet_saves.py runs it whenever Playwright is installed here. It takes
the web app's `morph` (how a section is drawn again after a save or the minute's check) from `webapp/app.js` into a
throwaway headless Chromium (no server, no network) and checks, on random trees and shuffled lists: the section ends
up exactly as the new HTML, unchanged nodes stay the very same nodes, a moved row keeps its node, focus and open
state, a fold the owner opened stays open when the new HTML has it folded (the new HTML can only open one), a typed
field that didn't change keeps what was typed, and a loaded photo isn't shown as loading again.

`upload_big.cjs` is a check, not shots: tests/test_upload_big.py (with `CHF_LAYOUT=1`) makes 325 made-up photos
(noise, about 1 MB each, `CHF_UPLOAD_MB`), starts a throwaway server and uploads them through Settings → Photos →
Upload photos in headless Chromium: feedback when picked, bytes, speed and time left, the page's memory and stalls, the
summary and toast, only new photos sent the second time, a dropped connection waited out, a reload mid-upload, and
a photo whose read never gets going (its upload held by the test, the page's stall time cut to a few seconds through
`window.chfUploadTimes`): the slow-folder hint, "waiting for a slow photo…" in place of the time left, the photo
tried again and then failed with the reason, the rest done; and a photo stuck only once, after which the speed and
time left come back. Freezes are measured as the page's longest task (Long Tasks API), so a busy machine doesn't count.
`STALL_ONLY=1` runs only that last part; with `SHOTS_OUT=DIR` too it saves it (`slow-*.png`: the hint and the summary;
desktop and phone, light and dark).
With `SHOTS_OUT` it first uploads 40 of them on a slowed link the ordinary way and saves the card while they go and
when done (`upload-progress-desktop-light.png`, `upload-summary-desktop-light.png`): the user guide's
`settings-upload-progress` and `settings-upload-done` (converted like `shoot.sh` does), for example:
`CHF_LAYOUT=1 STALL_ONLY=1 SHOTS_OUT=/tmp/up CHF_UPLOAD_PHOTOS=60 pytest tests/test_upload_big.py`.

`tidy.sh OUT_DIR` takes the "loose photos at the top" shots (`tidy-*.png`: the offer, the write warning, the move in
progress, done, and a read-only storage; desktop and phone, light and dark) from made-up storages in
`tidy_demo.cjs`, answered inside the browser: nothing is listed, written or moved. Its demo server uses port 8951
(`SHOTS_TIDY_PORT`). The user guide's `settings-folders-tidy-offer` and `settings-folders-tidy-done` are
`tidy-offer-desktop-light` and `tidy-done-desktop-light`, converted like `shoot.sh` does.

The "is it working?" shots (`settings-photo-source-working`, `settings-photo-source-models`, `web-banner-progress`)
show made-up progress (13,240 photos waiting, about 100 a minute) that the browser answers itself for the page's
status calls. No photo is processed and no model runs.

The stacked progress shot (`web-banner-jobs`) and the storage check's preview (`settings-photo-check`) are made-up answers the
browser gives itself for the page's status and photo-check calls: no check runs, nothing is merged, and the missing
file names are invented.

The "no longer supported" notice (`settings-source-unsupported`) is a made-up answer the browser gives itself for the
page's photo-source call: no Dropbox or Google Drive connection exists and nothing is removed. The cloud-storage
wizard is only shown in its local states. "Start sign-in" and "Test connection" are never
pressed, and no provider page is ever opened. The password forms are filled with example values only
(`cloud.example.com`, `nas.example.lan`, `192.0.2.20`). The SFTP fingerprint step is shown by answering the page's
host-key request inside the browser with an obviously made-up fingerprint, so no SSH server is asked.

## Phone app shots (optional)

With a checkout of the CheapHunter app that has a built web app in `dist/` (`npm install` and `npm run build:web`
there; `npm install` also copies the browser database's `public/assets/sql-wasm.wasm`, without which the app never
gets past loading and `phone.cjs` times out at the disclaimer), also run:

```sh
CHEAPHUNTER_APP=/path/to/cheapHunter tools/screenshots/shoot.sh
```

This serves that `dist/` with `vite preview` on `127.0.0.1:4173` (it only reads), and `phone.cjs` pairs it with
the demo server at a phone-sized viewport, typing the example address (`192.0.2.50`) and the key
under **Type the address** (the key shows only as dots). Every request to that address is answered by Playwright from the demo
server, inside the browser, so nothing is ever sent to it; and the browser is started with a dead local proxy
(`127.0.0.1:9`), so a request the script didn't answer fails on this computer and can't leave it either. The app tries https first, which fails (the browser
refuses it), so its one-time http question appears and is captured too. The demo server
gets `ALLOWED_ORIGINS=http://127.0.0.1:4173` so the browser build may call it. The app's first-start disclaimer is
accepted in the throwaway profile.

`app-pair`, `app-http-question` and `app-forecast` in `docs/images/` come from `phone.cjs` (the browser build). The
other `app-*.webp` images are taken from the Android app on an emulator instead (an
AOSP system image with no accounts, paired with a `--fake` demo server, the status bar in demo mode, the
navigation bar cropped off, 780 px wide). The demo server runs in a scratch container on port 80 with no settings,
claimed through its setup link, and the emulator routes the example address `http://192.0.2.50` to it, so the
shots show a plain home-network address without a port. `app-setup-link` and `app-setup-required` show the app's
first-run explanations: a pasted, made-up `https://forecast.example.com/setup?code=XXX-XXX-XXX` link (never
opened), and a pairing attempt against the still-unclaimed server. `phone.cjs` overwrites
`app-pair`, `app-http-question` and `app-forecast`: give `shoot.sh` another output folder to keep other versions.

The `app-share-*` shots (and the current `app-paired` and `app-guest-key`) come from the same kind of
emulator: an AOSP image with no accounts, the "tall" display-cutout emulation (so the status bar matches the older
shots), the status bar in demo mode (12:00, full Wi-Fi and battery), and a `--fake` demo server started with
`PUBLIC_URL=https://forecast.example.com`, reached through `http://192.0.2.50` (an emulator NAT rule to the host).
The debug build's WebView is driven through its DevTools socket, and `adb exec-out screencap` takes the shots,
cropped above the navigation bar and scaled to 780 px wide. Location permission is refused. The QR codes and the
share sheet hold keys of that throwaway server only, and the sheet and the paste box show only the start of the
message, never the key.

`app-share-activity`, `app-share-sheet`, `app-share-edit` and `app-share-revoke` were re-taken the same way after
the app's wording changed (American "checked", the new pairing steps in the message, "anymore" and "restore or
delete it"), with a debug build of the app's current master from a copy of that repo, on a read-only AOSP emulator
with no accounts and no network at all: its Wi-Fi was down and DNS pointed nowhere, and the local `--fake` demo
server was reached only through `adb reverse` as `http://127.0.0.1:8865` (the address isn't in these shots). The
status bar was in demo mode with three-button navigation, cropped off as before. "Neighbor" was made with
`chforecast share create` and "Hunting buddy" in the app (both throwaway keys; the list is in the order they were
made, so they were remade to keep Hunting buddy first). Dialogs were opened with real taps (`adb shell input tap`),
so they show no keyboard focus ring.

`app-share-make` and `app-share-created` were re-taken from the app's browser build instead, after its wording
changed: the CheapHunter app's `scripts/dev/guide-screenshots.mjs` (in a copy of that repo) with a small extra step
that types "Hunting buddy" and presses Make share key, at a 390 x 821 phone viewport (2x, so 780 x 1642 like the
emulator shots) with a drawn 12:00 status bar. It pairs with this repo's `--fake` demo server on 127.0.0.1, reached
as `http://192.0.2.50` (the browser answers that address from the local server; nothing goes to the network). The
QR code holds the example address `https://forecast.example.com` and a key of that throwaway server only.

`app-share-make`, `app-share-activity` and `app-share-edit` were re-taken from the app's browser build when its
Share with someone form took the web page's words (Buddy's name, What can they see?, Which places?): a small
Playwright script (390 x 821, 2x, no drawn status bar) that pairs with a local `--fake` demo server reached as the
made-up address `http://10.0.0.5` (the browser answers it from 127.0.0.1; every other host is blocked), types
"Hunting buddy", opens the Which days animals came notice (canceled) and opens the demo's "Neighbor" key. No key is
made.

`app-forecast-camera`, `app-forecast-dark`, `app-offline`, `app-activity`, `app-paired`,
`app-guest-key`, `app-revoked`, `app-share-paste`, `app-setup-link` and `app-setup-required` were re-taken the same
way (browser build, 390 x 821, 2x, drawn 12:00 status bar) after the app's Forecast screen got its drop-downs and
the big "N% chance of a visit": the script's forecast group in a copy of the app repo, with only 127.0.0.1
reachable, plus a few extra steps: the Water hole camera picked (and the same in the dark theme), a made-up "Hunting
buddy" share key for all cameras made on the throwaway demo server through its admin API, its Share-sheet message
pasted (the box shows only the start of the message, never the key), paired, shown and then revoked, and the pasted,
made-up setup link `https://forecast.example.com/setup?code=XXX-XXX-XXX` (never opened). For `app-setup-required`
the example address is answered from a second, new and unclaimed local demo server (empty data folder, no admin
token), paired by hand with a made-up key.

`app-forecast-camera`, `app-forecast-dark` and `app-offline` were re-taken once more when the best sits lost the
words under the big % (just the number now): the same script and steps (390 x 821, 2x, drawn 12:00 status bar, only
127.0.0.1 reachable, the example address answered in the browser from the local `--fake` demo server); `app-offline`
is that run's saved-copy shot.

`app-pair`, `app-http-question`, `app-forecast`, `app-forecast-camera`, `app-forecast-dark`, `app-activity`,
`app-paired`, `app-offline`, `app-update-check`, `app-setup-link`, `app-setup-required`, `app-share-paste`,
`app-guest-key` and `app-revoked` were all re-taken together when the app's connect flow changed ("How
do you want to connect?" with Scan the code, Someone sent me a key and Type the address; the Server button; the
Server screen's Connected, Server tools, Status and Test or disconnect sections; the Cameras: picker). Same kind of
run: the app's browser build from a copy of its repo, 390 x 821, 2x, a drawn 12:00 status bar, a throwaway browser
profile that could reach only 127.0.0.1, and `http://192.0.2.50` answered in the browser from a local `--fake`
demo server (its event streams answered with an empty one); https to that address is refused, so the app asks its
one-time http question. `app-setup-required` came from a second, new and unclaimed local demo server, with a made-up
key; `app-setup-link` from the pasted, made-up `https://forecast.example.com/setup?code=XXX-XXX-XXX` (never opened).
`app-update-check` shows a made-up next version number, added by the browser to the demo server's status answer
(nothing asks GitHub). The "Hunting buddy" key (forecast, all cameras) was made on the throwaway demo server through
its admin API, its message (the web app's own wording, with the example address) pasted in a second fresh profile;
the box shows only the start of the message, never the key. It was then revoked for `app-revoked`.

`app-paired` was re-taken when the Server screen's rows were renamed (Server settings in a browser): the app's own
`scripts/dev/guide-screenshots.mjs` forecast group (its `forecast-paired` shot) with `SHOTS_VIEW=390x821` and
`SHOTS_WIDTH=780`, against this repo's `--fake` demo server on 127.0.0.1; that script draws a 7:30 status bar.

## Requirements

- This repo's Python environment (`.venv`, or set `PYTHON=/path/to/python`).
- Node.js with npm, and ImageMagick 7 (`magick`).
- Playwright and its headless Chromium are installed on first run into `~/.cache/chforecast-screenshots`
  (override with `SHOTS_TOOLS=/some/dir`), never into the repo.

Other settings: `SHOTS_PORT` (default 8765), `SHOTS_SETUP_PORT` (8766), `SHOTS_LAYOUT_PORT` (8768),
`SHOTS_APP_PORT` (4173), `SHOTS_WIDTH` (1280), `SHOTS_QUALITY` (80). `shoot.sh` stops at once if one of its ports
already answers (another demo server, say): set the variable to a free port, or the shots would come from that
server.

## Rules for new shots

The repo is public. Shots come from `--fake` data only, never from a real archive or a real server. Nothing
personal may appear: no real names, camera ids, coordinates, paths, tokens or keys. Any location shown must be the
public-land demo location above, never private land. Keep each image small
(under about 200 KB) and give it alt text where it's used.

## Teach page shots

`tools/screenshots/teach.sh [OUT_DIR]` makes `web-teach-label.webp` and `web-teach-train.webp` at phone size, and
then, at desktop size, `web-bucks`, `web-photos`, `web-lightbox` and the **Wrong animal?** picker on a season-log
day card, `web-fix-animal` and `web-fix-animal-saved` (it saves a fix, then undoes it; they need animal-looking photos). It
starts its own demo server (`teach_demo.py`, port 8767) on `demo_db.py --fake` data with the same demo photos
(cartoon silhouettes if that folder is missing), with made-up embeddings and some made-up earlier taps, and the shipped starter head (no
models). `teach.cjs` signs in, taps a few labels and trains, in a throwaway profile that can reach only that server.
Run `shoot.sh` once first (it installs Playwright). Its port: `SHOTS_TEACH_PORT` (8767).

## Storage shots (Raspberry Pi)

`tools/screenshots/storage.sh [OUT_DIR]` makes `settings-storage`, `settings-sftp-password`, `settings-sftp-connect`,
`settings-sdcard`, `import-card-found`, `import-copying`, `import-done` and `setup-storage` at phone size, and checks
each card's layout. It pretends to be a Raspberry Pi with an exFAT drive named CHFPHOTOS through a made-up `/proc`
tree (`CHF_HOST_ROOT`), and runs the real SD-card helper in its demo mode, where a folder of made-up files plays the
card: no real drive, card or device is touched. The SFTP password and fingerprint in the pictures are replaced with
made-up ones, and the address with `192.0.2.50`. Run `shoot.sh` once first (it installs Playwright). Its ports:
`SHOTS_STORAGE_PORT` (8769), `SHOTS_STORAGE_SETUP_PORT` (8770), `SHOTS_STORAGE_SFTP_PORT` (8771).

## Layout check

Before shooting, `shoot.sh` runs `layout.cjs`: at 360, 768, 970 and 1280 px it opens Settings and every
photo-source form in turn (the read-only sign-ins, Nextcloud to B2, the SFTP fingerprint, the plain-http warning,
share links, and a made-up connection that's no longer supported),
fills them with long made-up values, walks the setup wizard of a third, unclaimed demo server (port 8768,
`SHOTS_LAYOUT_PORT`), and fails if anything sticks out of its card or the page scrolls sideways. Nothing is sent
to a provider: forms are only opened, and the SFTP host-key answer is made up in the page.

It also checks the report's photos at 1280 px, with the photo routes slowed down inside the browser (a made-up slow
photo source): thumbnails show **Loading…** and then the photo, each asked for once; a double-click opens one viewer
with one request; a slow photo that arrives after **›** was pressed again isn't shown, and "Still fetching" appears
after 8 s; with reduced motion the spinner doesn't turn; and the day card's **Animals spotted** chips (All first and picked, then each animal) switch the animal
picker at the top, with the day's photos and the lit chip following it. `shoot.cjs` takes `web-photo-loading` the
same way (the photo held back in the browser).

Spacing (`gapsInPage`): no two blocks stacked one above the other may sit closer than 8 px (a legend over chips,
chips over the photo grid, a heading over a card or chart), or 2 px between two lines of plain words. Blocks are
measured by what they paint (words, and boxes with a background, a border, a picture or a field), so line spacing
counts as space; a label right over its own field only needs the 2 px. It runs in every Settings and setup state
above, and on the sign-in page, the report with a day open, Teach, Settings with every section open and the
shared view, at 360 and 1280 px, light and dark. Use the steps in `app.css` (`--s1` to `--s6`: 4, 8, 12, 16, 24
and 40 px) to fix what it finds. The banner's meta line is checked too: the photos' dates and the forecast's age
only (no camera names), inside the banner at 360 to 1600 px.

```sh
SHOTS_LAYOUT_ONLY=1 tools/screenshots/shoot.sh                     # only the check
LAYOUT_SHOTS=/tmp/layout SHOTS_LAYOUT_ONLY=1 tools/screenshots/shoot.sh   # and keep a picture of each state
SHOTS_COMPARE=/tmp/compare tools/screenshots/shoot.sh                 # also the owner's page next to the shared view, full page
CHF_LAYOUT=1 pytest tests/test_webapp_layout.py                    # the same check from pytest
```

CI has no browser, so there only the static CSS checks in `tests/test_webapp_layout.py` run.

## Install-guide shots (virtual machines)

The step-by-step install pages ([docs/install/](../../docs/install/start.md)) show real runs, made in throwaway
virtual machines so the computer taking them is never changed. Their pictures are in `docs/install/images/`; the
tools are in [install/](install/):

- **Terminal pictures** (`term.cjs`, `tmux.sh`): the commands are typed into a `tmux` session inside the VM over
  SSH, and `tmux capture-pane -e` saves what the screen shows, colors included. `term.cjs` draws that text in a
  terminal window (QR codes as crisp squares). Nothing is retyped or invented.
- **Browser pictures** (`vmweb.cjs`): a headless Chromium with a fresh profile opens the server, Portainer or Nginx
  Proxy Manager in the VM through its forwarded port on `127.0.0.1`. The address bar shows the example address
  `http://192.0.2.50`: every request to it is answered by Playwright from the forwarded port, so the browser
  never contacts that address. Guards: the VM must be on `127.0.0.1`, any other request to a `192.168.x.x` address
  stops the run, the browser's proxy is a dead local port and no hostname resolves, and a navigation that wasn't
  intercepted stops the run.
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

`app-activity` was re-taken when the app's Recent activity screen became the Season log's **Last 14 days**: the
CheapHunter app's `scripts/dev/guide-screenshots.mjs` (season group) at a 390 x 821 phone viewport (2x, 780 px wide),
with a drawn 12:00 status bar, against this repo's local `--fake` demo server. For that shot the script pairs the app
with its own address and answers its `/api/` and `/web/api/` paths from the demo server in the browser, so the cards
show their (made-up, plain-color) photos as the Android app does; nothing goes to the network.

`app-forecast-camera` was re-taken when the best sits lost the big % and their buttons started naming the day ("See
tomorrow morning ›"): the CheapHunter app's `scripts/dev/guide-screenshots.mjs` (forecast group, 390 x 821, 2x,
780 px wide, drawn status bar) with one extra step that picks the Water hole camera, paired with this repo's `--fake`
demo server on 127.0.0.1 (reached as the example home address, answered in the browser).

`app-forecast-camera`, `app-forecast-dark` and `app-offline` were re-taken when the best sits got their % back as the
headline number, with "2 times better than usual" right under it: the same script and extra step (forecast group,
390 x 821, 2x, 780 px wide, drawn status bar, the Water hole camera picked; `app-forecast-dark` with the app's
appearance set to dark in the script's prefs, `app-offline` the run's saved-copy shot), paired with this repo's
`--fake` demo server on 127.0.0.1 (reached as the example home address, answered in the browser).

They were re-taken the same way when each best-sit card became one button, with the % in its own column on the
right and a › (no See … button).

`app-forecast-camera`, `app-forecast-dark` and `app-forecast`, were re-taken when the last 4 weeks became the big number, the notes under the cards got short and
Upload joined Server in the title bar: the browser build paired with the `--fake` demo server through a small Playwright
script (`app-forecast-camera` and `app-forecast-dark` at 360 x 758, `app-forecast` at 390 x 844, 2x).

`web-bucks`, `web-photos` and `web-patterns` were re-taken when the Bucks tab was folded into Photos (U3): `web-bucks`
is now the top of Photos (the "When bucks show up" line and the first row of buck visits) and `web-photos` the less
common visitors below them, both from `teach.sh`; `web-patterns` (the plain Time of day intro) from `shoot.sh`.
