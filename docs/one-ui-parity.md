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
| 11 | Settings: Status, Updates | Settings | **Done** (Status) / Linked (Updates on/off) | Read-only rows, the number or state on the right, each problem opening its fix |
| 12 | Settings: Location & time | Settings | **Done** | Where the cameras are (pasted latitude, longitude, or Use mine), time zone and clock for new cameras from lists, the weather switch, the season dates as month and day lists; one Save for the screen |
| 13 | Settings: Animals | Settings | **Done** | A switch per animal in a right-hand column; saves by itself; one line about relabeling; a missing model is named with its fix |
| 14 | Settings: Cameras & properties (names, places, facing) | Settings | **Done** (properties with their rut date and location, cameras, trips to a camera) / Linked (where a camera is and which way it faces, feeder) | A property is the hunter's own name, note and optional location, nothing about an owner; each form has one Save; a trip uses the app's own visit form |
| 15 | Settings: Photos (source, cloud sign-in, folders, storage, Tidy, SFTP, SD card) | Settings | Linked | The largest; last |
| 16 | Settings: Sharing & access (access key, pairing) | Settings | **Done** | Share keys are row 6 and Connect is row 10, one tap away. The server's address with the server's own warning. The admin access key is asked for only on Show, kept in memory only and gone on Hide or on leaving; a device key gets none. A new key asks first and shows the server's reason when it can't |
| 17 | Settings: Backup & restore, merge | Settings | **Done** (make a backup, restore) / Linked (bring in results from another server) | A password is on by default, typed twice, sent in the request body only; restore asks first, sends the confirm header, and says why a file was refused (password needed or wrong, not a backup) and that nothing changed |
| 18 | Settings: Advanced | Settings | **Done** (checking and counting, Recount) / Linked (Detection models, Sync photos with storage) | Every number is picked from a list (nothing typed), within the same limits as `admin_web.SettingsPatch`; saves by itself |
| 19 | Teach | `#teach` | Linked | |
| 20 | Photos tab (gallery, download) | `#photos` | **Done** (bucks first, then the less common visitors; the viewer; Wrong animal? as a button inside each card) / Linked (Upload) | The app's own photo card, viewer and correction sheet; a guest needs the photos scope |
| 21 | First-run setup (claim, wizard steps) | `/setup` | Linked | An unclaimed server sends `/next/` to `/setup` |
| 22 | How it works | `#method` | To do | |
| 23 | How to | `/howto` | Linked | Merge the two how-to sets before retiring |
| 24 | Desktop layout (side menu at 992 px and up) | `app.css` | To do | Needs the look approved first |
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
