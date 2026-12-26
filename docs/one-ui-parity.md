# One UI: parity checklist

The server is moving to one web UI: the CheapHunter app itself, served by the server from its own address under
`/next/` (`src/chforecast/nextui.py`). The usual web pages at `/` keep working, unchanged, until every row below is
**Done** and checked side by side. Then `/next/` becomes `/` and the old pages are retired.

Look rules for every ported screen (approved by the user): the four-tab bar; a card's headline number (%, range,
count, "N times better") in a right-hand column, never a line of its own; text and controls never touch.

How the new pages are built and kept safe:

- **One codebase, two shells.** The forecast screens are the phone app's own views (CheapHunter `src/views`). The
  server shell (CheapHunter `src/server`, `vite.server.config.ts`) swaps in a few server-only parts: no database (the
  server is the store; nothing is kept in the browser), its own sign-in and navigation. Build it with
  `tools/build_next_ui.sh /path/to/CheapHunter`.
- **Nothing phone-only comes along.** The app's build fails if any map, land, parcel, landowner, contacts or
  tracks code, SQLite, or a third-party host is in the server shell (CheapHunter
  `scripts/build/checkServerBundle.mjs`). The server never shows owner data (rule 1) and its pages contact only the
  server itself (`connect-src 'self'`).
- **Same sign-in rules.** The owner is signed in by the server's httpOnly, SameSite=Strict cookie (the key never
  reaches the page). A guest's share key is sent in a header with no cookies, and `access.SHARE_ROUTES` is still the
  only thing it can reach; trail-camera photos only with the opt-in photos scope, as before.
- **Strict page policy.** Scripts, styles, pictures and requests from this server only; no frames, plugins or
  workers; no service worker; `index.html` never cached.
- **The shared client.** CheapHunter `src/lib/chf` (typed calls and junk checks, used by both the phone app and the
  server shell). `tests/test_one_ui.py` checks every route it calls still exists and is gated the same way. The
  owner-only screens' calls are CheapHunter `src/server/admin.ts` (`ADMIN_ROUTES`, checked the same way).

Status: **Done** (works in `/next/`, tested), **Linked** (the row opens the usual page, signed in), **To do**.

## Screens

| # | Screen / feature | Usual pages | `/next/` | Notes |
|---|---|---|---|---|
| 1 | Sign in (access key, pairing code, share message) | login form | **Done** | One box; the server says which kind it was; plain errors (wrong key, too many tries, offline) |
| 2 | Guest (share key) view | `guest.js` | **Done** | Key kept in its own slot, sent with no cookies; Season log and Patterns only with the activity scope; Sign out |
| 3 | This week: best sits, week grid, cameras picker, log a visit | report top | **Done** | The app's Forecast screen; best sits are the app's BestSitCard in the chosen look (whole card one button, ›, the % in the right column) |
| 4 | Season log: calendar, day card, ranges, photos, Wrong animal? | `#log` | **Done** | The app's Season log screen; photos same-origin |
| 5 | Patterns: totals, when to expect what, time of day, what moves the odds | `#patterns` | **Done** | New screen, one card per animal; each card's number (visits, busiest hour) in a right-hand column |
| 6 | Share keys (create, edit, revoke, photos opt-in warning) | Settings › Sharing | **Done** | The app's Share screen (reached from Settings › Sharing & access for now) |
| 7 | Upload photos | upload dialog | **Done** | The app's Upload screen |
| 8 | Storage view and imports | Settings › Photos | **Done** (view) | The app's Storage screen; Tidy, SFTP and SD card are row 15 |
| 9 | Needs a look (no location, photos waiting for a camera, new version) | banners | **Done** | Settings tab, each with the one place to fix it |
| 10 | Settings: Connect your phone | Settings | **Done** (one-time code, added devices) | One button makes a one-time code (QR, 12 characters, countdown); it closes by itself when the device connects; Added devices with Remove. The admin access key is never fetched or shown here: the address and the key are row 16 |
| 11 | Settings: Status, Updates | Settings | **Done** | Read-only rows, the number or state on the right, each problem opening its fix. Updates: the daily check on or off (off by default, saves at once), what it found, How to update, and Release notes (this project's own releases page only) |
| 12 | Settings: Location & time | Settings | **Done** | Where the cameras are (pasted latitude, longitude, or Use mine), time zone and clock for new cameras from lists, the weather switch, the season dates as month and day lists; one Save for the screen |
| 13 | Settings: Animals | Settings | **Done** | A switch per animal in a right-hand column; saves by itself; one line about relabeling; a missing model is named with its fix |
| 14 | Settings: Cameras & properties (names, places, facing) | Settings | **Done** (properties with their rut date and location, cameras with their location, facing and width picked from lists beside a compass, the feeder, trips to a camera) / To do (default camera, "Same spot as", Delete copies and the stump list: waiting for `feat/delete-copies` to be released; their places are marked in `PlacesPage.vue`) | A property is the hunter's own name, note and optional location, nothing about an owner; each form has one Save; the feeder keeps its baiting note |
| 15 | Settings: Photos (source, cloud sign-in, folders, storage, Tidy, SFTP, SD card) | Settings | **Done** (places for photos with stop, read again, send uploads here and remove; adding a folder on this server, your own server or NAS, a cloud sign-in, a share link; folders and cameras; keeping photos on this server; the SFTP inbox; SD-card import) / Not built (Tidy: moving loose photos into a camera's folder; the external-drive card on a Raspberry Pi; changing a saved connection in place; your own OAuth client id) | One question per step with Back. A cloud sign-in is a link the owner opens themselves on the service's own page, then pastes the address it ends on; the page never opens it. An http address shows the server's warning and needs a yes; an SFTP server's key is shown to compare before it is trusted; a share link needs the server's warning accepted. Passwords are sent once and cleared. A place is named by its kind and the end of where it is, never a whole path |
| 16 | Settings: Sharing & access (access key, pairing) | Settings | **Done** | Share keys are row 6 and Connect is row 10, one tap away. The server's address with the server's own warning. The admin access key is asked for only on Show, kept in memory only and gone on Hide or on leaving; a device key gets none. A new key asks first and shows the server's reason when it can't |
| 17 | Settings: Backup & restore, merge | Settings | **Done** | A password is on by default, typed twice, sent in the request body only; restore asks first and says why a file was refused. Bring in results: check the other server's backup (nothing changes), read what would come in, then bring it in, with a progress bar |
| 18 | Settings: Advanced | Settings | **Done** (checking and counting, Recount, Detection models, Sync photos with storage, your own species model with relabel, the re-check after a model change: progress, Pause, which photos with what that would read, what changed, Undo) / Not built (checking a storage other than the default in Sync photos) | Every number is picked from a list; saves by itself. Models: one button, a bar with the time left, Stop, the files. Sync: check, the numbers on the right, a camera per folder, exactly what Sync now will do, and a confirm before anything is removed |
| 19 | Teach | `#teach` | **Done** (label, Undo, Train, undo training) / Not built (opening Teach on one photo's animals from the photo viewer) | A tap saves and shows the next animal; missing models are named with a button to get them |
| 20 | Photos tab (gallery, download) | `#photos` | **Done** | The app's own photo card, viewer, correction sheet and same-thing offer; Upload is the app's own screen (the reading line, the camera pick); a guest needs the photos scope |
| 21 | First-run setup (claim, wizard steps) | `/setup` | **Done** at `/next/setup` (the setup code or the home network, where the cameras are, the time zone, where the phone will use it, how photos get in, the animals, the models, saving the key; restoring a backup instead) / Not switched (the installer's and the log's setup link still open the old `/setup`; `/next/setup?code=…` takes the same code) | One question per screen, Back on every screen after the first. The location is required. The time zone is picked from a list, guessed from the device. The key is hidden until Show and never stored by the page; Open my forecast waits until it is saved. A server with no owner sends every `/next/` address to setup. The external-drive step on a Raspberry Pi is not built (row 15) |
| 22 | How it works | `#method` | **Done** | For the owner and a guest; the estimate, Open-Meteo and check-your-state's-regulations notes stay |
| 23 | How to | `/howto` | Linked | Merge the two how-to sets before retiring |
| 24 | Desktop layout (side menu at 992 px and up) | `app.css` | **Built**, look not approved yet | The four main screens down the left side of every screen; phones and tablets keep the bottom bar |
| 25 | Keyboard: Esc closes sheets, focus rings, Enter submits | various | Partly | Sign in: Enter submits; focus rings on the navigation bar |

## Before `/next/` can become `/`

- [ ] Every row above **Done**, each checked side by side with the usual pages on demo data and on a copy that
      matches a real first-time setup (no location, default time zone, nothing set).
- [ ] The look of the new pages approved (phone, tablet, desktop; light and dark).
- [x] The image builds the new pages itself: a Node build stage in the `Dockerfile`, pinned to one app commit
      (`APP_COMMIT`), and `/api/v1/health` says which app build it serves (`ui_build`). Before a release, the pin
      must name a commit that is in the app's public repository.
- [ ] How-tos, user guide, README and install guides re-shot and rewritten for the new pages.
- [ ] Legal review of the release (rules 1, 3, 6 and 7 above all).
