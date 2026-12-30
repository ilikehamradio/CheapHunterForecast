# One UI: parity checklist

The server has one web UI: the CheapHunter app itself, served by the server at its plain address
(`src/chforecast/pages.py`). The web pages it had before are gone. An address from before (`/next/...`,
`/old`) goes on to the plain one, and `#settings/location` style links open the same screen. This is the record of what
moved, and what is still to do.

Look rules for every ported screen (approved by the user): the four-tab bar; a card's headline number (%, range,
count, "N times better") in a right-hand column, never a line of its own; text and controls never touch.

How the pages are built and kept safe:

- **One codebase, two shells.** The forecast screens are the phone app's own views (CheapHunter `src/views`). The
  server shell (CheapHunter `src/server`, `vite.server.config.ts`) swaps in a few server-only parts: no database (the
  server is the store; the browser keeps only two display choices: light or dark, and a finished move's note already read), its own sign-in and navigation. Build it with
  `tools/build_pages.sh /path/to/CheapHunter`.
- **Nothing phone-only comes along.** The app's build fails if any map, land, parcel, landowner, contacts or
  tracks code, SQLite, or a third-party host is in the server shell (CheapHunter
  `scripts/build/checkServerBundle.mjs`). The server never shows owner data (rule 1) and its pages contact only the
  server itself (`connect-src 'self'`).
- **Same sign-in rules.** The owner is signed in by the server's httpOnly, SameSite=Strict cookie (the key never
  reaches the page). A guest's share key is sent in a header with no cookies, and `access.SHARE_ROUTES` is still the
  only thing it can reach; trail-camera photos only with the opt-in photos scope, as before.
- **Strict page policy.** Scripts, styles, pictures and requests from this server only; no frames, plugins or
  workers; no service worker; `index.html` never cached. How to is a screen of its own for that reason: it reads the
  server's how-to file and shows only plain text tags, links to other how-tos or https pages, and the server's own
  how-to pictures.
- **The shared client.** CheapHunter `src/lib/chf` (typed calls and junk checks, used by both the phone app and the
  server shell). `tests/test_one_ui.py` checks every route it calls still exists and is gated the same way. The
  owner-only screens' calls are CheapHunter `src/server/admin.ts` (`ADMIN_ROUTES`, checked the same way).

Status: **Done** (works, tested), **Partly**, **To do**.

## Screens

| # | Screen / feature | Before | Now | Notes |
|---|---|---|---|---|
| 1 | Sign in (access key, pairing code, share message) | login form | **Done** | One box; the server says which kind it was; plain errors (wrong key, too many tries, offline) |
| 2 | Guest (share key) view | `guest.js` | **Done** | Key kept in its own slot, sent with no cookies; only the screens the key has (Season log, Gallery, Patterns, where the cameras are); Sign out |
| 3 | This week: best sits, week grid, cameras picker, log a visit | report top | **Done** | The app's Forecast screen; best sits are the app's BestSitCard in the chosen look (whole card one button, ›, the % in the right column) |
| 4 | Season log: calendar, day card, ranges, photos, Wrong animal? | `#log` | **Done** | The app's Season log screen; photos same-origin. The animal buttons are above the calendar and change its numbers, a plain 0 is a day a camera was on without that animal, **Whole season** starts July 1, and a card opens all of its visit's photos |
| 5 | Patterns: totals, when to expect what, time of day, what moves the odds | `#patterns` | **Done** | New screen, one card per animal; each card's number (visits, busiest hour) in a right-hand column |
| 6 | Share keys (create, edit, revoke, Standard or Privileged with its checklist, the two notes) | Settings › Sharing | **Done** | The app's Share screen (reached from Settings › Sharing & access for now) |
| 7 | Upload photos | upload dialog | **Done** | The app's Upload screen |
| 8 | Storage view and imports | Settings › Photos | **Done** (view) | The app's Storage screen; Tidy, SFTP and SD card are row 15 |
| 9 | Needs a look (no location, photos waiting for a camera, new version) | banners | **Done** | Settings tab, each with the one place to fix it |
| 10 | Settings: Connect your phone | Settings | **Done** (one-time code, added devices) | One button makes a one-time code (QR, 12 characters, countdown); it closes by itself when the device connects; Added devices with Remove. The admin access key is never fetched or shown here: the address and the key are row 16 |
| 11 | Settings: Status, Updates | Settings | **Done** | Read-only rows, the number or state on the right, each problem opening its fix. Updates: the daily check on or off (off by default, saves at once), what it found, How to update, and Release notes (this project's own releases page only) |
| 12 | Settings: Location & time | Settings | **Done** | Where the cameras are (pasted latitude, longitude, or Use mine), time zone and clock for new cameras from lists, the weather switch, the season dates as month and day lists; one Save for the screen |
| 13 | Settings: Animals | Settings | **Done** | A switch per animal in a right-hand column; saves by itself; one line about relabeling; a missing model is named with its fix |
| 14 | Settings: Cameras & properties (names, places, facing) | Settings | **Done** | Properties with their rut date and location; cameras with their location, facing and width picked from lists beside a compass, the feeder, trips to a camera, the "Default camera" checkbox under Note, "Same spot as" with several cameras, Delete copies (the list of what goes and what stays, a red Delete, five at a time), and the things that aren't animals (by camera, See more, Remove, I moved this camera, Undo) |
| 15 | Settings: Photos (source, cloud sign-in, folders, storage, Tidy, SFTP, SD card) | Settings | **Done** | Places for photos with stop, read again, send uploads here and remove; adding a folder on this server, your own server or NAS, a cloud sign-in (your own sign-in app's ID under Advanced on that step), a share link; changing a saved connection (its form, a new sign-in, a share link's new link or password, accepting a link's warning again); folders and cameras with the server's notes; moving loose photos into a folder (Tidy) behind the write warning; keeping photos on this server and the drive they are on (the steps for a USB drive); the SFTP inbox; SD cards. A cloud sign-in page is only ever a link the person opens |
| 16 | Settings: Sharing & access (access key, pairing) | Settings | **Done** | Share keys are row 6 and Connect is row 10, one tap away. The server's address with the server's own warning. The admin access key is asked for only on Show, kept in memory only and gone on Hide or on leaving; a device key gets none. A new key asks first and shows the server's reason when it can't |
| 17 | Settings: Backup & restore, merge | Settings | **Done** | A password is on by default, typed twice, sent in the request body only; restore asks first and says why a file was refused. Bring in results: check the other server's backup (nothing changes), read what would come in, then bring it in, with a progress bar |
| 18 | Settings: Advanced | Settings | **Done** | Checking and counting, Recount, Detection models, Sync photos with storage (which place to check, the lists of files, small pictures or not), your own species model with relabel, the re-check after a model change |
| 19 | Teach | `#teach` | **Done** | A tap saves and shows the next animal; Undo, Train, undo training; missing models are named with a button to get them. One photo's animals are fixed with "Wrong animal?" in the photo viewer |
| 20 | Photos tab (gallery) | `#photos` | **Done** | The app's own photo card, viewer (all of a visit's photos, one at a time), correction sheet and same-thing offer; Upload is the app's own screen (the reading line, the camera pick); a guest needs the photos scope |
| 21 | First-run setup (claim, wizard steps) | `/setup` | **Done** | Every question, the drive step (a Raspberry Pi, or a USB drive plugged in), or a backup to restore instead; at the end the phone's pairing code, and the access key to save, print or copy. |
| 22 | How it works | `#method` | **Done** | For the owner and a guest; the estimate, Open-Meteo and check-your-state's-regulations notes stay |
| 23 | How to | `/howto` | **Done** | The server's own how-tos, searched and shown there, pictures zoom. |
| 24 | Cameras and accuracy: coverage, log of changes, feeder history, the forecast's check | none | **Done** | One screen shared with the phone app (`ForecastCheckPage.vue`), owner only; from This week's menu and Settings. The history file is in Backup & restore, on the server only |
| 25 | Activity charts: by hour, week by hour, week, day, camera and spot | none | **Done** | One screen shared with the phone app (`ForecastActivityPage.vue`), owner only; from This week's menu and Settings |
| 26 | Hour by hour, recalibrating, how fresh the photos are | none | **Done** | On This week, shared with the phone app. A guest gets the hours, not the setup's changes or the freshness |
| 24 | Desktop layout (side menu at 992 px and up) | `app.css` | **Done**, look approved | The four main screens down the left side of every screen; phones and tablets keep the bottom bar |
| 25 | Keyboard: Esc closes sheets, focus rings, Enter submits | various | **Done** | Esc closes the photo viewer (and what is open in it first), a zoomed how-to picture and every question; everything else opens in the page itself; Enter submits; focus rings |
| 26 | Easy to read: words at 4.5:1, field edges at 3:1, light and dark, and text at 200% on a 360 px phone | `app.css` | **Done** | The app's own colors and sizes, the photo viewer included; measured on every screen with demo data |
| 27 | Gallery (every photo by date, Save, Share) | `#gallery` | **Done** | The app's own Gallery screen; its own tab; filters by camera and by animal; **Wrong animal?** on the open photo (the owner only); also for a Privileged key that has it, as clean copies |

## What you can do

Everything a person could do on the pages before. `[x]` works and is tested; `[ ]` doesn't yet.

### Signing in and looking around

- [x] Sign in with the access key, a one-time code or a share message; sign out
- [x] Open the pages as a guest with a share key (only what the key allows)
- [x] Switch between light and dark (Settings → This browser; follows the device unless you pick)
- [x] Use it on a phone, a tablet or a computer (bottom bar, or the side menu on wide screens)
- [x] Close a picture or a question with Esc and move through the controls with the keyboard (Enter submits)

### This week

- [x] See what the cameras saw: counts by part of the day, the last 14 days, the last daylight visit
- [x] See the coming days, By day or Best first, and open one for its weather, moon and hours
- [x] Pick which cameras or property count: all, one property, one camera, or a mix ("Pick cameras…")
- [x] Log a visit to the stand
- [x] See what needs a look (no location, photos waiting for a camera, a new version) and open the fix

### Season log

- [x] Pick a month and a day and see what the cameras saw
- [x] See that day's camera hours, weather, sun, moon, visits by hour, feeder drops, and when someone was at a camera
- [x] Pick a range of days (last 7, 30, a custom range)
- [x] Pick an animal above the calendar: the calendar, the line above it and the cards follow it
- [x] Open a photo full screen and go through all the photos of that visit, or on to the next visit
- [x] Fix a wrong animal ("Wrong animal?"), a whole visit or one photo of it, also for look-alike photos the server offers
- [x] Jump from a photo in the viewer to its day ("Show this day")
- [x] Download a photo from the viewer (the owner only; never in the phone app)

### Patterns

- [x] See totals per animal, when to expect each one, the time of day and what moves the odds

### Photos

- [x] See the buck visits and the less common visitors, and open all the photos of a visit
- [x] Upload photos and pick their camera
- [x] See where photos are kept and what was imported

### Teach

- [x] Label animals one tap at a time, undo a label
- [x] Train on your labels, undo a training
- [x] Get the models when they are missing

### Settings: Connect your phone, Status

- [x] Make a one-time code (QR and 12 characters) for a phone; remove a device
- [x] See how many photos are done, the newest photo and when the forecast was built
- [x] Turn the daily check for a new version on or off; read how to update; open the release notes
- [x] Read and close the two owner notices (fixes to check, odd photo times)
- [x] Watch what the server is doing right now ("Right now" on Status: each running job, its bar, Cancel)

### Settings: Photos

- [x] See every place photos are read from; stop or start reading one; send uploads to it; remove it
- [x] Add a folder on this server
- [x] Connect your own server or NAS (SFTP with its key check, WebDAV, SMB, S3 and the others the server lists)
- [x] Sign in to a cloud service on its own page (the page only shows the link); use your own sign-in app
- [x] Add a share link after reading its warning
- [x] Change a saved connection: a new password or address, sign in again, a new link or link password
- [x] Accept a share link's warning again when it changed
- [x] Remove a connection
- [x] Choose the folder, see which cameras it holds, keep the results of photos that are in both
- [x] Say which camera each folder is, or not to read a folder
- [x] Give a folder's new camera a name of your own while picking it
- [x] Move loose photos at the top of a place into a folder (Tidy): start, stop, continue, leave them
- [x] Keep photos on this server; see the room left and the drive's health
- [x] Read the steps for adding a USB drive (the lines for the format you pick)
- [x] Turn the SFTP inbox on or off, make or remove its password, add and remove keys, upload-only or read and write
- [x] Turn SD-card copying on or off; forget a card

### Settings: Cameras & properties

- [x] Add, rename and remove a property; set its location and rut date
- [x] Rename a camera, write a note, pick its property and clock
- [x] Make a camera the default camera
- [x] Place a camera, set which way it faces, how wide and how far it sees
- [x] Fix a camera whose clock is some hours off ("Photo times wrong?")
- [x] See how many photos each camera has and its newest one
- [x] Say cameras watch the same spot (one, several, or let the server decide)
- [x] Delete exact copies of photos after seeing what goes and what stays
- [x] See the things that aren't animals (a stump, a bucket), remove one, say the camera was moved
- [x] Keep feeder times and trips to a camera

### Settings: Location & time, Animals

- [x] Set where the cameras are, the time zone, the clock for new cameras, the weather switch, the season dates
- [x] Turn animals on or off for your area

### Settings: Sharing & access

- [x] Make, change and revoke share keys; opt a key in to trail-camera photos after the warning
- [x] See the server's address with its warning; show, hide and replace the access key

### Settings: Backup & restore

- [x] Download a backup (with a password), restore one
- [x] Bring in another server's results (check first, then bring in)

### Settings: Advanced

- [x] Change how often photos are checked, the visit gap, how sure it must be, repeat detections
- [x] Settings for a slow NAS (photos read at once, small pictures ahead and their speed)
- [x] Recount
- [x] Download or update the detection models; use your own species model; relabel
- [x] Follow, pause and undo the re-check after a model change
- [x] Check a place against the server's list and sync (pick the place, see the file lists, sync after a yes)

### Help and setup

- [x] Search the how-tos and read one with its pictures
- [x] Read how the numbers are made (How it works)
- [x] Set up a new server from the setup link: the code, location, time zone, the phone's address, photos, animals,
      models, saving the key; or restore a backup instead
- [x] The setup's drive step: use the USB drive for photos (a Raspberry Pi, or a drive plugged in)
- [x] The phone's pairing code (QR code, or a message to copy) on the last setup step
- [x] Print the access key from the last setup step

## Small differences from before

- Photos: the cards don't show the camera's temperature.
- Patterns: the strip of hours shows the colors only, not the visits of each hour.
- This week: a day's sunrise, moon and next feeder drop show when it's opened.
- Season log calendar: days before the first photo are plain, not striped gray.
- The picked cameras go back to everything after a reload.
- Some words are the phone's ("tap", "pinch to zoom", "kept on your phone").

## Still to do

- [ ] Try by hand with the real parts: cloud sign-in, a USB drive, the SD-card add-on, and the offers that need the
      animal models (same-thing photos, things that aren't animals).
- [x] Before a release, `APP_COMMIT` in the `Dockerfile` must name an app commit that is in the app's public repository
      and builds the pages for the plain address.
