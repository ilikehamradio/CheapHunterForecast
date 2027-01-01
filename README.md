# CheapHunter Forecast

**Your trail-camera photos, turned into a hunting forecast, on your own server.**

CheapHunter Forecast watches the folder where your trail-camera photos land, finds and labels the animals in them,
and counts when each animal shows up at each spot. It shows when deer have been moving, next to the weather, wind and
shooting light of the coming week, in your browser and on the Forecast screen of the
[CheapHunter](https://github.com/ilikehamradio/cheapHunter) app.

- **Self-hosted.** It runs on your machine: a $5 cloud VM, a Raspberry Pi 5, a home PC or a NAS.
- **Free.** Open source under the GPL. No subscription, no account, no ads.
- **Your photos stay yours.** Photos and history stay on your server and in your own storage. Nothing is sent to
  the authors of this project.

> **How do I…?** The **[user guide](docs/user-guide.md)** has a short, step-by-step How-to with a screenshot for
> every feature, and the **[searchable How-to site](https://ilikehamradio.github.io/CheapHunterForecast/)** takes
> you straight to the one you need: type what you're trying to do. Your server has the same search built in: open
> **Settings → How to** (it works without internet). Setting up? [Start here](docs/install/start.md).
> Forecasts are a guide, not a promise, and not legal advice: check your state's regulations
> ([disclaimers and safety notes](docs/disclaimers.md)).

![This week on a computer: the menu down the left (This week, Season log, Gallery, Patterns, Settings), the Cameras and Animal lists, When deer are moving with how often deer came in the morning and the evening lately, and Deer times, last 14 days, a chart of every visit](docs/images/web-report-hero.webp)

> **Status: early development.** Expect breaking changes. Releases are published on the
> [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page, with the server image on GitHub's
> container registry (`ghcr.io/ilikehamradio/cheaphunter-forecast`), so the installer, `docker compose pull` and
> Portainer download it. The installer, Docker Compose and Portainer steps were run in throwaway virtual machines (the
> install guides' screenshots come from those runs). To build the image yourself instead, see
> [Building from source](docs/setup-guide.md#building-from-source).

## What it looks like

<table>
<tr>
<td width="50%"><img src="docs/images/web-season-log.webp" alt="The Season log, photos by day: the Cameras list, the ranges with Calendar picked, the month and year, the animals spotted that month with All and Deer (All) filters, and a month calendar with each day colored by its number of visits"><br><b>Season log: photos by day.</b> The last 14 days to start, any range a click away, or a month's calendar: pick a day to see its photos, hours and weather.</td>
<td width="50%"><img src="docs/images/web-photos.webp" alt="The Photos screen: a grid of turkey photos, each cropped to the animal, with the server's guess, how many at once, the time, date and camera, and Wrong animal? under it"><br><b>Photos.</b> The less common visitors, rarest first, cropped to the animal.</td>
</tr>
<tr>
<td><img src="docs/images/web-bucks.webp" alt="The top of the Photos screen: Buck visits, a grid of buck photos by day and at night, with an Upload button above"><br><b>Photos.</b> Every buck visit first, then the less common visitors.</td>
<td><img src="docs/images/web-lightbox.webp" alt="The photo viewer: a big photo of a doe, its time and camera, the small pictures of its visit, Wrong animal? and Download, and an arrow to the next photo"><br><b>Photo viewer.</b> Any photo full size, with the arrow keys to step through all of a visit's photos.</td>
</tr>
<tr>
<td><img src="docs/images/web-gallery.webp" alt="The Gallery on a computer: small whole photos in rows under each day's heading, newest first, with the cameras, the animals, Go to date and Select at the top right"><br><b>Gallery.</b> Every photo by date, or one animal's. Open one, or pick up to 50 to save or share.</td>
<td><img src="docs/images/web-gallery-photo.webp" alt="One photo open in the Gallery: its camera, date and time at the top, the arrows to the photos beside it, and under it what the server takes it for with Wrong animal?, then the Save, Share and Zoom buttons"><br><b>One photo open.</b> Fix a wrong animal, zoom in, save the original, or share a copy without hidden details.</td>
</tr>
<tr>
<td><img src="docs/images/web-season-log-dark.webp" alt="The Season log in the dark theme, on its month calendar"><br><b>Dark theme,</b> or follow the device.</td>
<td align="center"><img src="docs/images/web-report-phone.webp" width="240" alt="This week on a phone: the menu button at the top right, the Cameras and Animal lists, When deer are moving, Chance for a day, and the five tabs along the bottom"><br><b>On a phone.</b> The same screens, sized for it.</td>
</tr>
</table>

<details>
<summary><b>More screenshots:</b> forecast, status, patterns, the shared view, Teach</summary>

![Current forecast: separate chances during shooting light and the full 24-hour day](docs/images/forecast-day-chance.webp)

![Current hourly forecast with ranges and confidence](docs/images/forecast-hours.webp)

![Current server Status: recent job history](docs/images/settings-job-history.webp)

![This week: When deer are moving, with the morning and evening counts, and Deer times, last 14 days, a chart of every visit; then Next 7 days with the By day and Best first switch and each day's weather, wind and shooting light](docs/images/web-best-sits-and-week.webp)

![Patterns: totals for the season, when to expect each animal (best two hours, light, temperature and moon), the time-of-day chart of each animal's visits, and what moves the odds](docs/images/web-patterns.webp)

![The shared view: what a hunting partner's read-only share key opens on the web page: the same screens as the owner's, without Settings](docs/images/web-guest-view.webp)

![The shared view's season log with the opt-in Trail-camera photos: each day's photos, with the notices about state laws](docs/images/web-guest-photos.webp)

![The Gallery opened with a property owner's Privileged key: read-only, with the notice about personal use and state laws, and the photos by date](docs/images/web-owner-gallery.webp)

![This week in the dark theme](docs/images/web-report-dark.webp)

<img src="docs/images/web-teach-label.webp" width="300" alt="The Teach page on a phone: a photo with an outline around one animal, the model's guess, and big Buck, Doe, Fawn and other buttons">

</details>

The forecast, daily and hourly estimates, season log and job-history captures are from the current shared UI. Some other examples still show earlier layouts; follow the current guide. Screenshots come from made-up demo data at a demo location on public land. The animal photos in them are
trail-cam photos by the project author ([CC BY 4.0](docs/media.md#demo-trail-camera-photos)).

## Features

- **When deer are moving:** how often buck, doe, turkey or any animal came lately, morning and evening, as a plain count
  of your own photos (*7 of 18 mornings*), and a chart of every visit in the last 14 days. A guide, not a promise or
  legal advice; shooting light is an estimate, so check your state's legal shooting hours.
- **Daily and hourly forecast:** a single-day chance of at least one visit during shooting light or the full 24-hour day, separately from the hour-by-hour chance of presence. The ranges and accuracy checks show uncertainty; gray hourly bars show history when the model has not beaten it.
- **Activity charts and Cameras and accuracy:** sightings by hour, week, camera and spot; inferred camera coverage, gaps, camera changes and comparisons against simple baselines.
- **Server Status:** live jobs, progress, elapsed time, estimated time left and rates when available; library totals and the latest 100 recorded job outcomes, with an issues-only filter.
- **The next 7 days:** each day's weather, wind and shooting light; click a day for how often deer came in each daylight
  hour over the last 3 weeks, and its weather hour by hour. **Best first** sorts them by a rough guess from the
  temperature and time of year.
- **Season log, photos by day:** what your cameras actually recorded. **Deer (All)** counts combined deer visits once, while **All** includes other animals. It opens on the last 14 days (the animals
  spotted, counted in visits, then each visit's photo, newest first); Last 7 days, Last 30 days, the whole season and
  Custom (From and To) are a click each, and so is a month calendar (month, year and camera pickers) where you pick an
  animal to count it alone, and a day for its photos, hours and weather.
- **Gallery:** every photo by date, like the photo app on a phone, or only one camera's or one animal's. Open one to zoom in, or pick up to 50 and save the
  originals or share clean copies without GPS or other hidden details
  ([how](docs/howto/look-through-all-your-photos.md)). For you, and a property owner's **Privileged** key if you allow it. Some states limit sharing trail-camera photos for
  hunting: check your state's regulations.
- **Chance for a day**, with an honest range, next to what was really counted, and **Cameras and accuracy:** when each camera ran, the hours that
  don't count, and how the forecast did against plain guesses and against what it said the day before
  ([how](docs/howto/check-cameras-and-accuracy.md)).
- **Hour by hour**, the chance of one on camera in each hour with its likely range, and **Activity charts** of when they came, by hour, week and day
  ([how](docs/howto/see-activity-charts.md)). What was decided for all of this, why, and what changes when you upgrade: [docs/roadmap-decisions.md](docs/roadmap-decisions.md).
- **Patterns:** when each animal shows up, which light, temperature and moon bring it in, and what moves the odds.
- **Several properties and cameras:** each property with its own location, weather, feeder and trip log. A property is
  only your own label, note and location: the server holds no landowner data. The feeder is for record keeping only
  (baiting and feeding are illegal for hunting in some places). Look at
  everything at once, one property, one camera, or any mix.
- **Cameras on the same spot count a deer once:** give each camera its location, facing, field of view and how far
  it sees, and the server works out which ones look at the same ground (or set it by hand with **Same spot as**).
  Their photos within the visit gap are one visit, even across properties, while each property keeps its own forecast
  ([how](docs/howto/tell-it-which-cameras-watch-the-same-spot.md)). Camera locations stay with you, unless you check **Camera
  places** on a property owner's Privileged key.
- **Works with your storage, with limited access only:** a local folder, your NAS or server (SFTP, SMB, WebDAV),
  Nextcloud or ownCloud (an app password or a share link), S3 or Backblaze B2 (a key for one bucket), or
  Google Drive and OneDrive (read-only sign-in), connected from the browser. Read-only is the default and the safest
  choice; only Upload photos and moving loose photos need write access, and Google Drive and OneDrive stay read-only
  ([how](docs/sources.md#write-access-for-upload-photos)).
  [Why only these?](docs/sources.md#why-only-these)
- **Upload photos** from the web page or the CheapHunter app (owner only): pick photos or a whole SD card's folder,
  pick the camera, and they're saved into your photo storage and checked like the rest. In the Android app, you can also share photos
  straight from your trail-camera app. Nothing is ever
  overwritten or deleted, and you accept a warning before the server first writes to a storage
  ([Giving the server write access](docs/write-access.md)). With a read-only login or key it says why it can't save;
  give it read, write and delete in that folder or bucket only to use it. [Step by step](docs/install/upload/README.md).
- **Camera-aware:** reads photo times and the temperature bar, and fixes cameras whose clocks ignore daylight saving.
  Optionally note which way each camera faces and how wide it sees (shown as a cone on a small compass; the
  CheapHunter app can link a spot on its map to the camera and draw the same cone there).
- **Phone app pairing by QR code**, and **read-only share keys** for hunting partners, made in the web app or the
  CheapHunter app and limited to the properties
  and cameras you choose. A share key works in the CheapHunter app and on the web page, where it opens your own
  page, read-only: the forecast, and the season log and patterns if you allow activity. Some states
  restrict sharing recent game sightings or trail-camera data during hunting season: activity is off unless you
  turn it on and confirm. A **Privileged** key, meant for the owner of the property you hunt, can look at whatever you
  check on a list: the Gallery, saved copies, patterns and camera places too
  ([how](docs/howto/share-with-a-property-owner.md), and [a guide for the owner](docs/howto/look-at-your-property-with-a-key.md)). No key ever gets settings,
  Teach, notes or anything that changes. Photos
  only if you turn on **Trail-camera photos** for that one key, after accepting a short note about state laws once for
  the server (off by default; photos go out without their GPS and other hidden details, never ones where a person or vehicle was spotted, unless you turn those on for a Privileged key).
- **Made for a Raspberry Pi at home:** plug in a USB drive for the photos, copy photos from your phone or computer
  to the built-in **SFTP inbox**, or put a camera's **SD card** in and it's copied by itself (read-only, checked file
  by file). The web app and the CheapHunter app show each copy live. See
  [Raspberry Pi](docs/setup-guide.md#recommended-a-raspberry-pi-at-home) and
  [Storage on the server](docs/setup-guide.md#7-storage-on-the-server-drive-sftp-inbox-sd-cards).
- **The same screens as the CheapHunter app:** the server's web pages are the app itself, at the server's plain address.
- **Simple to run:** one container, one data volume, automatic HTTPS on a fresh VM.

## Quick start

### [Start here: set up your server, one step at a time →](docs/install/start.md)

For everyone, no tech know-how needed: two plain questions (where your photos are, what the server runs on), then
one small step per page, each with a screenshot: a Raspberry Pi, any Linux computer with the one-line installer,
Docker Compose, Portainer, a rented cloud server, or Windows and Mac.

**Updating a Portainer, NAS or Windows-or-Mac install from v0.1.24 or older?** Read
[Keep your photos when you update](docs/howto/keep-your-photos-when-you-update.md) first: those stacks kept
uploaded and SD-card photos inside the container, and an update deletes them.

All the details in one page, for people who know Docker: the **[setup guide](docs/setup-guide.md)** (the
installer and its reference, Docker Compose, Portainer stacks, reverse proxies, updates and troubleshooting).
A new version out? [Update the server](docs/install/update.md).

## Organize your photos

One folder per camera, named after the camera, with its photos (or its dated folders) inside. Choose the folder
that holds the camera folders as the photo source:

```
Trailcams/            <- the photo source
├── Creek stand/      <- a camera: its photos, or its date folders
└── North ridge/
```

Avoid loose photos at the top (they wait, unread, until you pick their camera), an extra wrapper folder above the
camera folders (it'd be read as one camera), and date folders at the top (they wait too). The web app's folder picker shows how a folder
would be read as cameras before you use it. More in the
[user guide](docs/howto/organize-your-photo-folders.md).

## Guides

- **[Step-by-step setup](docs/install/start.md):** one question or one step per page, with screenshots: a
  Raspberry Pi, the Linux installer, Docker Compose, Portainer, a cloud server, Windows or Mac.
- **[Update the server](docs/install/update.md):** the steps for the way you installed it. Optional: **Check for
  new versions** (Settings → Status → Updates, off by default) tells you when there's a new one.
- **[Setup guide](docs/setup-guide.md):** all the details in one page: a cloud VM, behind your own reverse proxy, on a
  Raspberry Pi at home, or as a [Portainer stack](docs/setup-guide.md#portainer-stacks); connecting photos (a folder,
  or [cloud storage](docs/setup-guide.md#photos-from-cloud-storage)); models; pairing the app; backups, updates and
  troubleshooting.
- **[User guide](docs/user-guide.md):** a short How-to for every feature, with screenshots: the
  forecast and what it means, photos, settings, share keys and the CheapHunter app. Search them all on the
  [searchable How-to site](https://ilikehamradio.github.io/CheapHunterForecast/).
- [Disclaimers and safety notes](docs/disclaimers.md): state regulations, sharing, privacy, write access and the
  other notes shown with each How-to.
- [Photo sources](docs/sources.md): folder layout, [why only these](docs/sources.md#why-only-these), what to enter
  for each (SFTP, SMB, WebDAV, Nextcloud, ownCloud, S3, B2, Google Drive, OneDrive), how to make the limited
  login, key or read-only sign-in and cancel it, [write access for Upload photos](docs/sources.md#write-access-for-upload-photos), pasting a Nextcloud share link (and
  [read this first](docs/sources.md#public-share-links-read-this-first)), connections from before, rclone in a
  terminal.
- [Reverse proxies](docs/reverse-proxy.md): Nginx Proxy Manager, Traefik, Caddy, nginx/SWAG, Cloudflare Tunnel,
  Tailscale.
- [How the forecast's odds are worked out](docs/forecast-math.md): how the morning and evening counts and the
  Best first order are made, every formula, a worked example, the assumptions and how well it does.
- [API](docs/api.md): the REST API the CheapHunter app uses.
- [Model export](tools/export/README.md): building the model files, and their licenses.
- [Outside services and data sources](docs/data-sources.md): every service the server and installer contact,
  their terms, attribution, limits, and exactly what is sent.

<p>
<img src="docs/images/app-forecast.webp" width="260" alt="The app's Forecast screen: the menu button at the top right, the Cameras: and animal choices, When deer are moving, with the morning and evening counts, and Deer times, last 14 days, a chart of every visit">
<img src="docs/images/settings-pairing.webp" width="420" alt="The Connect your phone screen: the Connect a phone or tablet button that shows the code to scan, the devices added so far, and Share with a hunting buddy">
</p>

## How it works

```
your photo folder (local, NAS over SFTP/SMB/WebDAV, Nextcloud, S3, B2, read-only Google Drive or OneDrive...)
        │  listed every POLL_MINUTES, read-only
        ▼
poller ─► queue (SQLite) ─► worker: time + temperature + IR from the photo
                                    → MegaDetector (animal / person / vehicle)
                                    → species classifier (buck, doe, fawn, turkey...)
                                    → sightings and visits, updated incrementally
        hourly and after new photos: Open-Meteo weather + forecast rebuild
        ▼
REST API (/api/v1, bearer token) + web app ─► CheapHunter
```

- **One folder per camera.** The top folder name is the camera id (`water/`, `creek/`). Card dumps named by date
  (`10-03-2026/`) or files at the top level wait for the owner to pick their camera (Folders and cameras).
- **Properties** group cameras by where they are. Each has its own location (for weather and sun times; without
  one it uses the default `LAT`/`LON`, and with neither the middle of its cameras' spots on the map), its own automatic feeder and its own log of visits to the spot. With a single
  property you can ignore them.
- **Visits:** photos with animals no more than `VISIT_GAP_MINUTES` apart form one visit. Photos can arrive in any
  order; visits merge and split as needed. A visit never spans two properties.
- **The forecast** is a small per-animal model of "chance a visit starts this hour", using time of day, light,
  temperature band, time since people were last at the spot (person detections and logged visits; in the coming
  week your own sit counts), the property and, if you enter them in Settings, the rut and season-opener dates,
  applied to the 16-day weather forecast. Recent weeks count more. It works for any selection of cameras: one model
  per animal is fitted on every selected property's history, then each property gets its own odds from its own
  weather, sun times and feeder.
- **The self-check:** once a day (and within seconds of the first start after an upgrade), at low priority, the server replays the past weeks as if each were the coming week
  and scores the forecast against your photos. It calibrates the percentages from that, keeps a new model setup only
  if it scores better, and shows a percentage only for animals where the percentages came out close to what happened
  (elsewhere the card says why, "More weeks needed", "Not reliable yet" or, for a part of the cameras, "All cameras only", and the API sends
  `p: null`). Photos that come in late (an SD card pulled weeks later) are waited for and trigger a new check, and so
  does a batch at least as big as what was checked (a new server's first import): until then the cards say
  "Checking…", not "More weeks needed". The check starts within seconds of the photos being in, or of a setting
  that changes the results; while a card is still being read it waits for it, 10 minutes at most, and the note
  says how many photos it's waiting for. Every formula:
  [How the forecast's odds are worked out](docs/forecast-math.md).
- **Always current.** SQLite runs in WAL mode, so the API reads while the worker writes. Every response reflects the
  last processed photo.

Everything the server keeps is in one Docker volume, `cheaphunter-forecast-data` (database, API token, models,
cloud sign-ins). Your photo folder stays a read-only mount of your own folder. The install folder holds only
`docker-compose.yml` and `.env` (keep a copy of `.env`); with built-in HTTPS, the certificates are in the
`cheaphunter-caddy-data` volume and are simply requested again if lost. `docker compose down` keeps the volumes;
only `docker compose down -v` deletes them.

**Keep the data volume on a local disk**, not on a NAS share mounted over SMB/CIFS or NFS: SQLite's locking and WAL
mode aren't reliable on network filesystems and the database can be corrupted. Photos on a NAS are fine.

**Back up** from the web app: **Settings → Backup & restore → Download a backup** saves one file (optionally
password-protected, AES-256) with the database (a consistent snapshot, SQLite's online backup API), the admin access key
and cloud sign-ins; **Restore from a backup** puts one back and restarts the server by itself. Photos, models,
thumbnails and `.env` aren't included. The same backups work from the terminal (`chforecast backup` and
`chforecast restore`). **Bring in results from another server** takes only the photo results out of another
server's backup, so photos processed there aren't processed again; this server keeps its own settings, access key and
sign-ins. Step by step: [Backups](docs/setup-guide.md#backups).

## Models

Models aren't in the image (about 390 MB). They live in `/data/models/` inside the data volume. **Press Download
models** in the setup page (or **Settings → Advanced → Detection models**), say yes when the installer offers it, or run
`chforecast models download`: the server fetches them once from this project's GitHub releases
[`models-v1`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v1) (the detector) and
[`models-v2`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v2) (BioCLIP 2), checks each file
against the SHA-256 built into the server (`src/chforecast/models_manifest.json`), throws away anything that doesn't
match, and loads them without a restart. Offline servers, or to build them yourself: the
[export tool](tools/export/README.md), then copy them in
([setup guide, step 3](docs/setup-guide.md#3-install-the-models)); files copied in are noticed within a minute.

| File | What | Required |
|---|---|---|
| `megadetector.onnx` (80 MB) | MegaDetector exported to ONNX | Yes. Without it, photos wait in the queue. |
| `embedder-bioclip2.onnx` (309 MB) | BioCLIP 2 image encoder | Recommended. Without it (or the older `embedder.onnx`) every animal is labeled "animal" and the forecast covers "any animal" only. |
| `embedder.onnx` (345 MB) | The older BioCLIP image encoder | No longer downloaded. Still used when BioCLIP 2 isn't there; once it is, this file can be deleted (keep it to be able to go back). |
| `classifier.json` | Your own linear species classifier (export tool) | No. Without it the built-in starter is used. Never downloaded or published. Install it in **Settings → Advanced → Detection models** or copy it in. |

The export tool runs in its own environment (PyTorch CPU); the server itself needs only ONNX Runtime. The default
detector is MegaDetector v6 `MDV6-apa-rtdetr-c` (Apache-2.0); the embedder is BioCLIP 2 (MIT), with its weights
stored in 8 bits. The embedder's threads sleep between animals instead of busy-waiting for the next one: the same
photos per minute for about a third less CPU, which leaves room for the web pages on a small NAS.

**Moving to BioCLIP 2.** A server updated from an older version keeps working with BioCLIP and offers BioCLIP 2 once
(**Settings → Advanced → Detection models → Download BioCLIP 2**). Once the file is there, the server moves to it by
itself and says so on the page: it keeps the old model's fingerprints aside (they come back if you go back), reads
again first the animals you labeled and trains itself again on them, then the animals the old model was less than
60% sure of (`RECHECK_BELOW`) and any never sorted, in the background, behind new photos, with Pause and Resume in
the web page and the CheapHunter app. Old labels are kept (**See what changed**, with an Undo per run); your own labels
and fixes are never changed ([how-to](docs/howto/see-photos-checked-again.md)). On a test archive (1,754 labeled
crops), BioCLIP 2's starter named the right species for 91% of them against BioCLIP's 83%, and once taught, it
told bucks from does about as well or a little better (85% against 83%).

**Species out of the box.** The server ships a small starter classifier, `src/chforecast/starter_classifier.json`:
a linear head built zero-shot from BioCLIP's text encoder (and `starter_classifier_bioclip2.json`, the same from BioCLIP 2's) and a list of taxonomic and common-name prompts
([how](tools/export/README.md#the-starter-classifier-zero-shot-in-the-repo)), with no photos or labels in it. It
tells deer from other animals well (about 96% of crops on a real test archive) and knows the common visitors
(raccoon, turkey, hog) fairly well, but it can't tell bucks from does, so every deer is "deer" until you teach it,
and rarer animals are hit and miss (at night it sometimes calls raccoons a skunk, armadillo or bear). Uncheck the
animals that don't live where your cameras are (on the setup page, or **Settings → Animals**) and it
never picks them: on that test archive, from a place without bears, turning off bear and elk took out 118 phantom
bear visits, and turning off armadillo and skunk too lifted the share of labeled crops it got right from 75% to 79%.

**Your own species model, and labels from another one.** **Settings → Advanced → Detection models → Upload
classifier.json…** checks the file (`classes`, `coef`, `intercept`; the embedder's 768 values for BioCLIP 2, 512 for BioCLIP; plain
lowercase class names; at most 8 MB), puts it in `/data/models/` (the old one kept as `classifier.json.bak`) and
labels every photo again with it; a file copied in by hand is picked up within a minute. Each label records which
head made it (a fingerprint of the classes and weights, in `detections.label_head`), and the heads this server has
used are listed in `/data/label_heads.json`, which isn't in backups. Whenever the head changes (a new
`classifier.json`, Teach, Animals in your area), the server relabels its own labels and shows **Updating animal
labels** in the progress line. Labels from a head it doesn't know (a restored backup or results brought in from
another server) are kept, never replaced by a different guess from its own head; the card counts those photos and
offers **Relabel with this server's model** ([user guide](docs/howto/fix-photos-labelled-by-another-model.md)).
The model you install is your own data on your own server, and you're responsible for it (its source, training
data and license).

**Teach it bucks and does.** On the web app's **Teach** page you label crops from your own photos with big buttons
(Buck, Doe, Fawn, Not a deer, other species), then tap Train: the server fits a correction to the classifier in
plain NumPy (logistic regression on the stored embeddings, the export tool's recipe, with the starter as the
baseline), relabels every photo and recounts visits and the forecast. About 100 taps (at least 30 bucks and 30 does) got roughly 3 of 4 bucks vs does right on our test archive. Your labels and the
result stay on your server and in your backups ([user guide](docs/howto/teach-it-bucks-and-does.md)).

**Fix a wrong animal.** Under any photo, including a season-log visit's (web and the CheapHunter app, admin only; a
visit shown without a photo has nothing to judge from, so it has no button), **Wrong animal?** opens a picker with
big buttons (Not an animal, Buck, Doe, Deer, Turkey, Raccoon and the other usual ones; More animals has the rest, Something else, Person and Vehicle). The fix counts at once in the
visits, the season log and the forecast; a wrong pick is fixed the same way. Your answer is kept
apart from the model's (`user_labels`, every change logged in `label_history`), so retraining, re-checks, a model
change or reprocessing never overwrite it. A card stands for a visit, and says how many photos it has when there's
more than one; opening it goes through all of them, and a fix there changes only the photo on screen (one buck in a
visit of does makes the card Buck + Doe). Fixes are also examples: in photos that come in later, boxes that look nearly the same (embedding
similarity) lean toward your answer (a fix changes no stored photo but its own), every 5 fixes it retrains (kept only if it doesn't do worse on held-out
labels), and a low-priority job checks stored photos again in batches, with progress in Settings → Status. A
photo fixed to Person or Vehicle is never shown to a share key ([user guide](docs/howto/fix-a-wrong-animal.md),
[API](docs/api.md)).

MegaDetector v6 sometimes draws a second, small box (a head, the legs, eye-shine) inside the box for the whole
animal. When sightings are counted, such a box is dropped if it lies almost entirely inside a bigger box of the
same species (buck, doe, fawn and deer count as one), and covers at most a quarter of its area, so overlapping
animals in a flock or a group still count separately.

Nothing counts twice:

- **The same photo twice counts once.** A file with the same bytes (SHA-256) as a photo already processed, under
  another name, in another folder or on another storage (a re-upload, the SFTP inbox and an SD-card import of the
  same card, a cloud copy of the NAS), is marked a duplicate and has no sightings. Uploads skip it ("Already
  there."). Frames that merely share their time (multi-shot mode) are different photos.
- **One animal, one label.** Two boxes of different species on one animal (IoU at least 0.4, or the smaller at least
  80% inside the bigger and at least 40% of its area) count as one animal, with the better box's label. On the
  hand-labeled test archive, real animals of different species never overlapped that much.
- **A burst is one animal.** A camera's photos at most 60 s apart show the same animals. A species the model saw in
  only some of them, never beside the burst's main animal in one photo, in no more photos than it, and under 75%
  sure and less sure than of the main one, is counted as the main animal. One checked by eye never is.

Two more rules decide what counts:

- **"Not an animal" needs some certainty.** The classifier can call a box "none" (a false trigger). When the detector
  is at least 80% sure the box is an animal and the classifier is less than 50% sure it's nothing, the box counts as
  the classifier's next guess instead. Close-ups (a turkey's back filling the frame) and legs at the frame edge are
  where this helps.
- **Repeat detections are ignored** (`REPEAT_FILTER`). Some objects get mistaken for an animal again and again: a
  bucket, a stump, a stick at the frame edge. A box counts as one when the camera's other photos within 3 days
  (same day or night mode, not the same burst of photos) number at least 10, at least half of them have a box on
  the same spot, and those fall on at least 3 different days. A box the detector is 90% or more sure of is never
  marked. An animal is only there during its own visit, even one that beds in the same place, so it isn't caught;
  animals that come to the same spot every day stand there in only a fraction of the photos. A thing that's boxed in
  fewer photos (15% or more) counts as one too, but only if the detector is mostly unsure there and the box looks the
  same as on two other days (BioCLIP only). The boxes stay stored and are only left out of the counts.
- **What you say is no animal is remembered.** Pick **Not an animal** for a stump or a salt block, and the server leaves it
  out of that camera's new photos when it's beyond doubt, and offers older photos of it for you to clear
  ([how to](docs/howto/leave-out-a-stump-or-salt-block.md)). An animal standing there still counts.

Sightings and visits are always worked out from the stored boxes, so changing `MIN_ANIMAL_CONF` or `REPEAT_FILTER`
(in the web app or `.env`) recounts every photo without running the models again (`chforecast recount` does the
same by hand). After an update that changes these rules the server recounts every photo once by itself. Only lowering `MIN_ANIMAL_CONF` below a box that was never classified sends that photo back through
the models.

To check the pipeline against photos you have already sorted with another tool, see
[tools/validate_archive.py](tools/validate_archive.py): it runs the real pipeline over an archive into a separate
data folder and compares photos, species counts, visits and the forecast.

## Settings

Every setting is optional. They're environment variables (in `.env`, or `environment:` in your compose file); see
[.env.example](.env.example) for the full list. Many can also be changed in the web app (the setup page, and
Settings: Location & time, Sharing & access and Advanced), which overrides the environment: that only gives the starting values.

| Variable | Default | Meaning |
|---|---|---|
| `PHOTO_SOURCE` | `local:/photos` | `local:<path>` or `rclone:<remote>:<path>` |
| `PHOTO_DIR` | empty | Host folder mounted read-only at `/photos`, for `local:/photos` (Docker Compose). An absolute path, or one starting with `./`. Empty (rclone sources): nothing from the host is mounted |
| `LAT`, `LON` | none | Rough location of your cameras, for weather and sunrise. Rounded to ~10 km before any weather request. With none saved, the middle of your camera spots (set on the map, or filled from photo GPS tags) is used and sent the same way. |
| `TZ` | `America/Denver` | Time zone of your cameras. Asked on the setup page (guessed from your browser) and editable in the web app |
| `POLL_MINUTES` | `5` | How often the source is checked for new photos |
| `PHOTO_READS` | `0` | Photos read at once from a connected source, over one shared connection (0: automatic, 2 for SFTP and 4 for the others). Pages go first, then the detector, then background thumbnails |
| `THUMB_WARMUP` | `true` | Background thumbnails: the thumbnails of every sighting made ahead. `false` turns them off |
| `THUMB_WARMUP_MB_S` | `0` | How fast background thumbnails may read from the photo source, in MB/s (0: automatic, 1 MB/s). In older setups `0` turned them off: without `THUMB_WARMUP` set it still does |
| `VISIT_GAP_MINUTES` | `10` | Photos closer than this form one visit |
| `MIN_ANIMAL_CONF` | `0.6` | Animal boxes below this detector confidence are ignored. 0.6 suits MegaDetector v6; lower finds a few more faint animals and more false triggers. Changing it recounts every photo from the stored boxes; photos with boxes between the new and the old value that were never classified are processed again |
| `RECHECK_BELOW` | `0.6` | Expert. After the server moves to a better animal model (or learns from your fixes), animal boxes it labeled less sure than this (0.3 to 1) are read again in the background, behind new photos, with Pause and Resume; your own labels are never changed. Higher checks more photos and takes longer. Also in Settings → Advanced → Detection models → Expert, which shows the count first |
| `REPEAT_FILTER` | `true` | Ignore repeat detections: static objects the camera keeps mistaking for animals (see [Models](#models)). Changing it recounts every photo |
| `WEATHER_ENABLED` | `true` | Fetch weather from Open-Meteo |
| `UPDATE_CHECK` | `false` | Check for new versions: once a day, ask GitHub's public releases API for the newest version number and show the admin a notice when there's a newer one. Sends nothing about you. Also in Settings → Status → Updates ([data-sources.md](docs/data-sources.md#github-releases-api-update-check)) |
| `SEASON_OPENER` | none | Optional: the month and day your deer season opens (`11-15`). The forecast uses it only if its daily self-check finds it helps. Also in Settings → Location & time. Check your state's regulations |
| `RUT_PEAK` | none | Optional: the month and day the rut peaks where you hunt (`11-10`). Only a fallback: every property gets its own rut date from its location (Settings → Cameras & properties), and this one is used for a property with none |
| `SPECIES_OFF` | none | Species that don't live where your cameras are, comma-separated (e.g. `bear,elk,armadillo`): the classifier never picks them. Asked on the setup page and editable in the web app (Settings → Animals). Deer and "not an animal" can't be turned off |
| `PUBLIC_URL` | none | The address CheapHunter uses to reach this server; goes into the pairing QR code. Use `https://`. Plain `http://` still pairs (the app tries https first and asks before using http) but the web app, `chforecast pair` and the settings warn, more strongly when the host isn't a private/local IP (10.x, 172.16-31.x, 192.168.x, 127.x, 169.254.x, `localhost`, IPv6 `::1`, `fe80::`, `fc00::/7`). No QR code while it's unset |
| `ALLOWED_ORIGINS` | none | Browser origins (comma-separated) allowed to call `/api/v1` cross-origin (CORS), for a browser build of CheapHunter. Off by default; the phone app doesn't need it. An origin you list can also open the Gallery's photos with the admin key; the web app's own photo routes never allow other sites. The web app itself stays same-origin |
| `TRUSTED_PROXIES` | private ranges | Proxy IPs or subnets whose `X-Forwarded-*` headers are trusted. Default `10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,127.0.0.0/8,fc00::/7,::1`, so a proxy in Docker works as it is |
| `SETUP_ALLOW_LAN` | `true` | First-run setup without the setup code from a device on the home network ([how it decides](docs/setup-guide.md#how-the-server-knows-youre-at-home)) |
| `API_TOKEN` | made at setup | The admin token. Leave empty: one is made when you finish the first setup step and kept in `/data/api_token`. Set, it also counts as set up |
| `CAMERA_CLOCK` | `local` | Default clock mode for new cameras: `local`, `always_dst` (never falls back) or `always_std` |
| `PUID`, `PGID` | `1000` | User and group the server runs as in the container (Docker Compose) |
| `BIND_ADDR`, `HTTP_PORT` | `0.0.0.0`, `80` | Host address and port for plain HTTP (Docker Compose). `HTTP_PORT` is 8080 by default when `DOMAIN` is set, because Caddy then has 80 and 443 |
| `LISTEN_PORT` | `80` in the image | The port the server listens on inside the container (`chforecast serve` without Docker: 8080) |
| `BACKUP_DIR` | `/data/backups` | Default folder for `chforecast backup` |
| `DOMAIN` | none | Your domain or `<ip-with-dashes>.sslip.io`, for the built-in HTTPS (`--profile https`) |
| `DRIVE` | none | `photo-drive`: use the USB drive named `DRIVE_LABEL` (default `CHFPHOTOS`) for the photo library (Docker Compose). `DRIVE_FS`: `exfat` (default), `vfat`, `ntfs3` or `ext4`; `DRIVE_OPTIONS`: its mount options |
| `SFTP_ENABLED`, `SFTP_MODE` | `false`, `upload` | The built-in SFTP inbox (user `upload`), and whether it's upload-only or `readwrite` inside the inbox. Usually set in Settings → Photos & storage → SFTP inbox |
| `SFTP_PORT`, `SFTP_BIND_ADDR` | `2222`, `0.0.0.0` | Host port and address for the SFTP inbox (Docker Compose). Home network only: never forward it |
| `SFTP_ALLOW_ANY_ADDRESS` | `false` | Accept SFTP sign-ins from outside the home network's private addresses |
| `SD_IMPORT` | `false` | Copy camera SD cards by themselves (needs `--profile sdcard`). Usually set in Settings → Photos & storage → SD card import |

## Development / running the tests

```sh
git clone https://github.com/ilikehamradio/CheapHunterForecast && cd CheapHunterForecast
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'    # Python 3.11 or newer
.venv/bin/pytest                                              # the whole suite; needs no network or models
tools/check_version.sh                                        # the version agrees across files
docker compose -f docker-compose.yml -f compose.dev.yml up -d --build   # the image from this checkout
```

**The web pages.** The server serves the CheapHunter app itself as its web UI, at its plain address:
`tools/build_pages.sh /path/to/CheapHunter` builds the app's server shell and puts it in the package (it isn't in
git). Without it, the address says the pages are missing. The image builds them itself, in a
Node stage of the `Dockerfile`, from one exact app commit (`APP_COMMIT`, fetched from the app's public repository; this
needs BuildKit, `docker buildx`). To build the image from an app checkout on your machine instead:
`docker buildx build --build-context appsrc=../CheapHunter --build-arg APP_COMMIT=$(git -C ../CheapHunter rev-parse HEAD) .`
`/api/v1/health` names the app commit the pages came from (`ui_build`, or `null` without them). Progress and the rules
they follow are in [docs/one-ui-parity.md](docs/one-ui-parity.md).

`compose.dev.yml` only adds `build: .`; everything else is the published `docker-compose.yml`
([Building from source](docs/setup-guide.md#building-from-source)). The installer tests run `deploy/install.sh`
against a fake `docker`; `tests/test_compose.py` runs `docker compose config` and is skipped without Docker.
Screenshots for the docs come from made-up data: [tools/screenshots](tools/screenshots/README.md). CI
(`.github/workflows/ci.yml`) runs the tests and the version check on every push, and runs the tests again in the
Docker image's base (Debian bookworm), so its older SQLite is tested too.

## Commands

Run them in the container: `docker compose exec forecast chforecast ...`

```
chforecast serve             run the API, poller and worker (what the container runs)
chforecast setup-link [--base URL] [--no-qr] [--code-only]
                             show the first-run setup link and a QR code of it (--code-only: just the code);
                             exits 3 if set up already
chforecast pair [--rotate]   show the admin token, and the pairing QR code once PUBLIC_URL is set; --rotate issues a new admin token
                             (on a new server, --rotate also skips the browser setup)
chforecast share [list]      list read-only share keys
chforecast share create LABEL [--scope forecast|activity|photos ...] [--property ID ...] [--camera ID ...]
                             [--relation TEXT] [--accept-photo-warning]
                             make a share key and show it (and its QR code) once; --property covers every
                             camera on that property, including ones added later; neither: all cameras;
                             photos (needs activity): the first time, prints the short photos note and
                             needs --accept-photo-warning (once for the server)
chforecast share create LABEL --tier privileged [--scope ...] (--property ID ... | --all-properties)
                             [--accept-privileged-warning]
                             a key for a property's owner: everything outside Settings but photos with people
                             or vehicles, or only the scopes named (forecast, activity, photos, gallery, save,
                             patterns, places, people); the first time, prints a short note and needs
                             --accept-privileged-warning (once for the server)
chforecast share revoke ID   stop a share key working (still listed until deleted)
chforecast share delete ID   remove a share key for good
chforecast run-once          poll, process and forecast once, then exit
chforecast status            queue, properties and their cameras, forecast summary
chforecast retry             requeue photos that failed
chforecast backup [DEST] [--keep N] [--models] [--encrypt | --password-file FILE]
                             consistent backup (database, API token, cloud sign-ins) to a .tar.gz, safe while
                             running; default BACKUP_DIR or /data/backups; --keep N deletes all but the newest N;
                             --encrypt asks for a password, --password-file reads it (- for stdin): .tar.gz.enc
chforecast restore FILE [--force] [--password-file FILE]
                             put a backup back (also the web app's); stop the server first; a protected one asks
                             for its password
chforecast merge-results FILE [--password-file FILE] [--dry-run] [--add-unseen]
                             bring in only the photo results (boxes, species, times) of another server's backup
                             for photos this server has at the same path and size and hasn't processed yet;
                             never its settings, tokens, share keys or sign-ins; safe while the server runs;
                             --add-unseen also adds photos this server hasn't found yet, as processed (only if
                             its source holds the very same files)
chforecast models [status|download|check] [--replace] [--json]
                             the detection models: status (exit 2: not installed), download what's missing from
                             the GitHub releases models-v1 and models-v2 (SHA-256 checked; resumes), check: hash
                             the files
chforecast recount [--no-requeue]
                             work out sightings and visits again from the stored boxes at the current settings
                             (safe while the server runs; it rebuilds the forecast when it notices). Photos that
                             need the models again are queued, unless --no-requeue
```

## Privacy

- Photos, detections, visits, settings, and the labels and fixes you make (Teach, Wrong animal?, with what it learns from them) stay on your server and in your own storage. There's no analytics, no
  telemetry and no account with this project. ONNX Runtime, which runs the animal models, has built-in usage
  telemetry to Microsoft; the server always turns it off (`ORT_DISABLE_TELEMETRY=1`).
- The server keeps each evening's forecast for the next day, and the weather forecast it had, for 400 days, to check them later. They stay in your database. **Download the history**
  (Settings → Backup & restore, admin only) makes a file with the forecast's numbers, the times of your photos and visits among them, but no names, notes,
  locations, photos, file names or keys. It goes to your browser only; who gets it after that is up to you. Some states limit sharing
  trail-camera data for hunting: check your state's regulations.
- The server contacts only what its features need: your photo storages (one or several, read at the same time: your folder, or your own server or storage:
  a NAS over SFTP/SMB/WebDAV, Nextcloud or ownCloud, an S3 or B2 bucket, or Google Drive or OneDrive with a
  read-only sign-in, through rclone, with a login, key or sign-in you can cancel, to list and read your photos;
  it writes there only when you, the owner, use Upload photos, or when SD-card or SFTP-inbox photos go to your
  default storage, after you've accepted its [warning](docs/write-access.md), and then only adds new files, never
  overwriting or deleting;
  or the Nextcloud or ownCloud host of a share link you paste, only after you accept its warning), and
  Open-Meteo for weather, sending only coordinates rounded to about
  10 km and a date range. The coordinates are the location you saved (the default one, or a
  property's own). **If you haven't saved one, the server uses the middle of your camera spots instead**: spots
  you set on the map, or spots it filled in by itself from the GPS tag in a camera's photos. That middle point,
  rounded to about 10 km the same way, is then what goes to Open-Meteo, without you having typed a location. Only
  the admin sees it (Settings → Location & time says "Using your cameras' location"); to send nothing, turn off
  **Use the weather forecast** there. Only when you press **Download models** (or run
  `chforecast models download`, or say yes in the installer) does it fetch the two model files from this project's
  GitHub release (github.com and GitHub's download storage): an ordinary anonymous HTTPS download with a User-Agent
  naming the server and its version, with nothing about you, your location or your photos. If you turn on
  **Check for new versions** (Settings → Status → Updates; off by default), the server contacts GitHub's releases API
  (`api.github.com`) once a day to learn the newest version number, with no token and nothing about you (only the
  request, with a User-Agent naming the server and its version); only the admin sees the result, and the server
  never updates by itself. Turned off, it contacts nothing. Every outside service, its terms and exactly what is sent are listed in
  [docs/data-sources.md](docs/data-sources.md).
- Cloud sign-in tokens, storage passwords and keys stay on the server (in `/data/rclone`; passwords obscured as
  rclone stores them, which is not encryption, so keep `/data` and backups private, and protect backups with a password) and are never returned by the
  API, shown again in the web app or written to logs. Share keys are stored only as
  a hash. The admin token isn't printed at startup, so it stays out of `docker compose logs`; get it at the end
  of setup, from Settings in the web app or with `docker compose exec forecast chforecast pair`. What a new server
  logs is its one-time setup code, in the setup link it prints once at startup (the request log blanks it), and it
  stops working once setup is done.
- The web app's pages load nothing from outside your server: no CDN, web fonts or outside scripts. There's no
  built-in API docs page (those load from a CDN); the API's OpenAPI schema is at `/api/openapi.json`, admin only.
- The CheapHunter app's *Server settings* (admin key only) shows this web app's Settings inside the app. It signs in
  with a one-time code (60 seconds, single use, stored only as a hash, sent in a POST body, never in a web address
  or a log), not with the admin access key, and the key is never shown there. The session ends when the app leaves
  that screen, disconnects or connects with another key, and after an hour at most. Share keys can't get a code.
- **Connect a phone or tablet** (Settings → Connect your phone) signs in your own tablet or second phone with a one-time
  pairing code (10 minutes, single use, stored only as a hash, in memory, never logged; wrong tries are limited).
  That device gets its own key, stored only as a hash, never the admin key; remove it there at any time. Only the
  admin can make codes. Nothing new is contacted: the device talks only to your server.
- First-run setup contacts nothing outside your server. "Use my location" asks your browser (which may use its
  maker's location service), rounds the position to 2 decimals (about 1 km) on your device, and sends it only to
  your own server. In the CheapHunter app's Server settings the app asks first ("Use this phone's location?"), and
  only your server's own page can ask; the answer isn't kept after the screen closes.
- **Set a location.** Without one (Settings → Location & time, a property's own, or camera spots) the forecast has
  no sunrise, sunset, weather or week forecast, and says so at the top, with one tap to fix it.
- The Gallery (`/api/v1/gallery`) is for the admin, and for a **Privileged** share key you checked it on, after you
  accepted a short note once. That key gets only its own cameras' photos, without the ones with a person or vehicle
  (unless you turn those on for that key), and only copies written again from the picture alone, without EXIF, GPS,
  serial number or file name, when it saves too. A copy someone saved stays with them after you revoke the key. A
  Standard key gets nothing from it. For you, saving gives you your own untouched file; sharing gives a copy written again from the picture alone, without
  EXIF, GPS or other hidden details, to the app you pick on your own device. The server sends it to no one. No other
  website can use it, unless you list one yourself in `ALLOWED_ORIGINS` (and it still needs the admin key).
- No other CheapHunter API route (`/api/v1`) serves photos. The web app's own photo routes (`/web/api/photos/...`, for
  the admin token or its sign-in cookie, and for a share key only as below) do, so you can look at your photos on
  your own server. The CheapHunter Android app's Season log
  uses the same photo routes, with its key in a header. They allow no other websites (no CORS), on purpose, so the
  CheapHunter web app (iPhone, or any browser) shows no photos; on an iPhone, open this server's web page in Safari.
  A share key never reaches photos
  unless you turned them on for that key and accepted the note: then it can open only the photos
  of the cameras it can see, without a person or vehicle in them (unless you turned those on for a Privileged key),
  re-encoded with no EXIF, GPS or other hidden
  details, and nothing is pushed to anyone (the shared view loads when it's opened). A share key signed in on the
  web page gets the read-only shared view: it calls only share routes (`whoami`, the season statistics filtered
  to the key's cameras with no notes or people at the camera, and camera places only for a Privileged key you checked
  them on, `forecast`, and with photos the two photo
  image routes, or the Gallery's),
  keeps the key in that browser's storage apart from the admin sign-in, and sends it in a header, never in a link.
  The server enforces this with one central allowlist checked before every route (anything else is 403 for a share
  key) and a second check in the photo routes, not just by hiding tabs.
- The photo drive, the SFTP inbox and SD-card import contact nothing outside your server, except your own default
  storage when it's somewhere else (a NAS, a bucket): the photos are sent there, as you would copy them yourself. The inbox listens only
  for your own devices: it refuses connections from outside the home network's private addresses, and its import
  status, like everything under `/api/v1/admin/`, needs the admin token (never a share key) and shows file counts
  and sizes, never photos or locations.
- People in photos are detected only so their trips count as disturbance. No faces are recognized. Photos
  of them leave your server only if you save or share one, or turn on **Photos with people or vehicles** for a Privileged
  share key.
- **No landowner data.** A property is only your own label, note and optional location. The server never asks for,
  looks up, stores or shares anything about landowners or other people (names, addresses, land records or sale
  data), and has no mailing or export features for people (protected-person address laws, such as New Jersey's
  Daniel's Law, apply to data about other people).
- **Plain `http://` isn't encrypted.** Fine on your home network; away from home, anyone along the way could read
  your admin token. The web app, the setup wizard and the CheapHunter app warn about it; use `https://` over the
  internet ([reverse proxies](docs/reverse-proxy.md)).
- The optional tip link (in Settings, and in this README) is a plain link: the server's pages load nothing from Ko-fi
  and the server never contacts it. Only if you tap it does your browser open ko-fi.com in a new tab, under Ko-fi's own
  privacy policy.
- During setup, the installer contacts only: **GitHub** (github.com and its release download host, for the
  installer itself and its release's `docker-compose.yml` and `.env.example`); **get.docker.com** and Docker's package
  repository, only if Docker isn't installed and you agree to install it (or your system's package repository, if
  you agree to add the compose plugin); **api.ipify.org** once, only with the `sslip` option, to learn the VM's
  public IP for the sslip.io name. `docker compose pull` then downloads the server image from **ghcr.io** (GitHub)
  and, with built-in HTTPS, the Caddy image from **Docker Hub**. All of these are anonymous requests; no account is
  needed or used. The built-in HTTPS gets its certificate from **Let's Encrypt** (Caddy falls back to **ZeroSSL**
  if that fails), and **sslip.io** answers DNS lookups for its host names. Certificates are published in public
  Certificate Transparency logs, so the host name (with an sslip.io name, your server's IP address) becomes public.
  At the end it offers to download the detection models from the same GitHub release page (`CHF_MODELS=skip` to
  skip). The model export tool, if you build the models yourself, downloads them from Zenodo and Hugging Face
  (anonymously).

## Your responsibility

- **No warranty.** This software is free software under the GPL-3.0-or-later and is provided **as is, without
  warranty of any kind** (see [LICENSE](LICENSE), sections 15 and 16). You run it on your own server, at your own
  risk.
- **Follow your own state's laws.** You're responsible for complying with your state's (and county's) hunting
  regulations, including seasons, bag limits, shooting hours, baiting and feeding rules, and rules on trail cameras,
  as well as privacy laws covering anyone your cameras record.
- **Forecasts and shooting times aren't authoritative.** The odds are statistical estimates from your own photos and
  model weather. The shooting light shown (sunrise−30 min to sunset+30 min) is an approximation. Neither is legal
  advice; your state's official rules govern.
- **Giving the server write access is your choice.** Upload photos saves photos into your storage, and moving loose
  photos into a folder (only when you say yes) copies each one, checks the copy and deletes the original,
  and Delete copies (only when you ask and confirm) deletes files that are exact copies of counted photos, so the
  server needs to write there. A bug, a wrong setting or a server someone broke into could then change or delete files.
  Keep your own backup, use a separate folder or share for uploads if you're unsure, and remember you alone are
  responsible for your storage, data and backups; the software comes with no warranty (sections 15 and 16 of the
  license) and its authors aren't responsible for lost or damaged files. The server asks you to accept this before
  it first writes to a storage, records when, never overwrites anything, and deletes only a file whose exact copy it
  has just checked. See
  [Giving the server write access](docs/write-access.md).
- **Public share links are your choice.** If your photo source is a public share link, anyone who has the link
  (and its password, if it has one) can see those photos, including any locations, people or property in them and
  their hidden details such as GPS. CheapHunter Forecast doesn't create, control or protect the link; you decide to
  use it, you're solely responsible for who can see the photos and for following your state's laws (some restrict
  sharing trail-camera images or live game information for hunting), and you must own or have permission to use
  them. The web app requires you to accept this before a link is used, records when, and keeps a reminder on screen.
  See [Public share links: read this first](docs/sources.md#public-share-links-read-this-first). This isn't legal
  advice.
- **Sharing is your choice.** A share key with the **activity** scope lets someone else read your visit and sighting
  history (never photos). Some states restrict sharing recent game sightings or trail-camera data during hunting
  season. Whether, when and with whom you share is up to you, and you're responsible for it. The web app, the
  CheapHunter app and `chforecast share create` show this reminder when you give a key that scope (the app asks you
  to confirm); activity is off by default.
- **Sharing photos is your choice, and your responsibility.** **Trail-camera photos** is off for every key. Turning it on
  shows a warning you must accept: some states restrict or ban using or sharing trail-camera photos, or live game
  information, for hunting, at least in some seasons; you're responsible for following your state's laws; and it
  isn't legal advice. The server records when you accepted it. The person you share with sees a banner that the
  photos are for personal viewing and they must follow their state's laws. See the
  [legal review of shared photos](docs/legal-review-shared-photos.md). A **Privileged** key can show more and let someone
  keep copies, so it asks for its own short note first. The web page's shared view is your own page,
  read-only, filtered by the server to the key's cameras: see the [legal review of the shared view](docs/legal-review-shared-view.md).

## Legal and safety notes

- **Forecast only.** This software doesn't send live "animal there now" alerts. Several states restrict using
  trail cameras, especially live-transmitting ones, to take game.
- **Baiting and feeding** are illegal for hunting in some states and counties, and in many CWD zones. The feeder
  and refill features are for record keeping. Check your state's regulations.
- **Shooting hours** shown are approximate (sunrise−30 min to sunset+30 min). Your state's rules govern.
- **People in photos** are detected only so their trips can count as disturbance. No faces are recognized. Photos
  of them leave your server only if you save or share one, or turn on **Photos with people or vehicles** for a Privileged
  share key.

## Credits

This project isn't affiliated with or endorsed by any of the projects or services below.

- **MegaDetector** (Microsoft AI for Good Lab) finds the animals, people and vehicles: the v6 `MDV6-apa-rtdetr`
  weights under Apache-2.0, and the RT-DETRv2 model code under Apache-2.0. No Ultralytics (AGPL) code or weights
  are used.
- **BioCLIP 2** (Imageomics Institute, MIT; Gu et al. 2025) is the image encoder behind the species classifier, and
  its text encoder built the BioCLIP 2 starter (`src/chforecast/starter_classifier_bioclip2.json`, derived from the
  MIT-licensed BioCLIP 2 weights; MIT notice: Copyright (c) 2023-2026 Imageomics Institute). It was trained from
  LAION's OpenCLIP ViT-L/14 (MIT) on TreeOfLife-200M (metadata CC0-1.0; no training images are redistributed).
- **BioCLIP** (Imageomics Institute, MIT; Stevens et al. 2024) is the older image encoder, still used by servers that haven't moved to BioCLIP 2,
  and its text encoder built the starter classifier that ships with the server
  (`src/chforecast/starter_classifier.json`, derived from the MIT-licensed BioCLIP weights; MIT notice: Copyright
  (c) 2023-2024 Imageomics Institute).
- **[Weather data by Open-Meteo.com](https://open-meteo.com/)**
  ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), fetched directly by your server under Open-Meteo's
  free, non-commercial terms; running it for a business needs an Open-Meteo subscription
  ([data sources](docs/data-sources.md#open-meteo-weather)).
- **Typical rut dates** come from a small table built into the server: dates published by state wildlife agencies
  and researchers (Pennsylvania Game Commission, Virginia DWR, Illinois Natural History Survey, South Carolina DNR, University of Tennessee study), written down as
  facts, plus rules of thumb where a state publishes none. Where a state's own map spans months (the Deep South,
  Texas), there is no date: you enter yours. No agency map or text is copied, nothing is fetched, and every date is
  an estimate you can fine-tune. The state outline that finds a property's state is from the US Census Bureau
  (public domain) ([data sources](docs/data-sources.md#rut-dates-built-into-the-server)).
- **rclone** (MIT) connects your own servers and storage (SFTP, SMB, WebDAV, Nextcloud, S3, B2, Google Drive,
  OneDrive). **Caddy** (Apache-2.0) provides the built-in HTTPS, with certificates
  from Let's Encrypt, and **sslip.io** the free host names.
- The report, the forecast model and the camera handling are ported from **DeerCam**, an earlier personal
  trail-camera pipeline.
- The animal photos in the screenshots and the demo data are **trail-cam photos by the project author**, under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) ([how they were prepared](docs/media.md)).

The ONNX models aren't in this repo or the image. This project publishes its ONNX conversion of them as the
GitHub releases [`models-v1`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v1)
(MegaDetector v6 `MDV6-apa-rtdetr-c` under Apache-2.0, credited as the Zenodo record's CC BY 4.0 asks; BioCLIP
under MIT, with the OpenAI CLIP and open_clip MIT notices) and
[`models-v2`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v2) (BioCLIP 2 under MIT,
with 8-bit weights), with the license texts and a `NOTICE.txt` attached,
which the server's Download models step downloads. Only the small starter heads are in the repo and the image.
Licenses, attributions and how the release files were made are in [tools/export/README.md](tools/export/README.md).

**The published image** (`ghcr.io/ilikehamradio/cheaphunter-forecast`) is built from this repo's release tags by
`.github/workflows/image.yml`; its `org.opencontainers.image.source` label points back here, where the
corresponding source for each tag lives. It's based on the official `python:3.12-slim-bookworm` image (Debian
packages under their own free licenses, whose sources Debian publishes; Python under the PSF license) and adds
Tesseract OCR (Apache-2.0), rclone (MIT), and the Python packages in `pyproject.toml` with their dependencies
(FastAPI: MIT, with Starlette: BSD-3-Clause and AnyIO: MIT; Uvicorn, NumPy and qrcode: BSD-3-Clause, with h11: MIT; Pillow: MIT-CMU; ONNX Runtime: MIT; cryptography, for
password-protected backups and the SFTP inbox: Apache-2.0 OR BSD-3-Clause, both GPL-3.0-compatible, with its bundled OpenSSL:
Apache-2.0, and its cffi: MIT-0 and pycparser: BSD-3-Clause; opentelemetry-api:
Apache-2.0, pulled in by FastAPI, which sends nothing; AsyncSSH, for the built-in SFTP inbox: EPL-2.0 OR
GPL-2.0-or-later, used here under GPL-2.0-or-later, which is compatible with GPL-3.0-or-later, with
typing_extensions: PSF-2.0: without an OpenTelemetry SDK and exporter, which this image
doesn't have, its calls do nothing). No ONNX models are in the image (they're downloaded on request, see Models); the starter classifier heads (90 KB and 140 KB
JSON files derived from BioCLIP and BioCLIP 2, MIT, see Credits) are. When an image includes the web pages (built from the CheapHunter app, GPL-3.0-or-later), their JavaScript libraries (Vue, Ionic, Capacitor: MIT; Material
Design Icons: Apache-2.0; fflate: MIT; and the others the build lists) are named with their license texts in
`/third-party-licenses.txt`, made by the app's build. They are built in a separate stage on the official
`node:24-bookworm-slim` image (Node.js: MIT; npm: Artistic-2.0), with the versions in the app's `package-lock.json`;
that stage, Node and `node_modules` are not in the image, only the built pages. The built-in HTTPS uses the official `caddy:2` image (Apache-2.0) unchanged.

## Support the project

Like CheapHunter? It's free and always will be. If it helped you,
[tip whatever it was worth to you](https://ko-fi.com/cheaphunter). It keeps the updates coming. ☕

Tips are optional, aren't tax-deductible, and don't buy support or features. The software stays as is under the
GPL. There are no ads, no paid tiers and no tracking: the server's pages have only a plain link in Settings, and load nothing from Ko-fi.

## Contributing

See [Contributing](CONTRIBUTING.md) for the documentation, screenshot and test requirements for every change.

## License

GPL-3.0-or-later, the same license as CheapHunter. Provided as is, without warranty. See [LICENSE](LICENSE).
