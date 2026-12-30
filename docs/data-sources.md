# Outside services and data sources

Every service outside your own machine that the server, the installer or the built-in HTTPS contacts: who runs it,
its terms, the attribution it asks for, its limits, whether its data may be cached and passed on, and exactly what
we send. Back to the [README](../README.md).

Nothing in this list goes to the authors of this project. There is no analytics, no telemetry and no account with
us. ONNX Runtime, the library that runs the animal models, has built-in usage telemetry that would contact
Microsoft (`mobile.events.data.microsoft.com`); the server always turns it off with `ORT_DISABLE_TELEMETRY=1`, set
when the server starts and in the Docker image. All the requests below come from **your** server (or, for sign-ins,
your own browser), and each one happens only because a feature you use needs it.

These notes were checked against the services' own pages in December 2026. Terms change. Where a page didn't say
something, or couldn't be fetched, this page says so; it guesses nothing. This is a summary, not legal advice: the
linked terms are what count.

| Service | When | What we send |
|---|---|---|
| [Open-Meteo](#open-meteo-weather) | While the server runs, with weather on (`WEATHER_ENABLED=true`, the default) | Coordinates rounded to 0.1° (~10 km): the location you saved, or with none saved the middle of your camera spots (set on the map or filled from photo GPS tags); a date range, the weather variables and units, and a User-Agent |
| [Your own server or storage, through rclone](#cloud-storage-through-rclone) | While the server runs, only with an `rclone:` storage (one or several; and once when you check an SFTP server's key) | Your own sign-in token, key or password (read-only by default), and list/read requests for your photo folder; new files only when the owner uses Upload photos, or SD-card and SFTP-inbox photos go to the default storage, after accepting its [warning](write-access.md) |
| [The Nextcloud or ownCloud host of a share link you paste](#share-links) | Only after you paste a link, check it and check the warning; then while it's the photo source | The link's token and its password (if any) to that host only, and list/read requests for that folder |
| [GitHub (github.com, its release download host)](#github-and-ghcrio) | Installing and updating | Plain anonymous downloads of `install.sh`, `docker-compose.yml`, `env.example` |
| [ghcr.io](#github-and-ghcrio) | `docker compose pull` | Anonymous image pull |
| [GitHub releases API (api.github.com)](#github-releases-api-update-check) | Only with **Check for new versions** on (off by default): once shortly after the server starts, then once a day | One anonymous GET of this project's latest release, with a User-Agent naming the server and its version, and the last answer's ETag. No user data, no install id, no counts |
| [GitHub release downloads of the models](#github-model-downloads) | Only when the admin presses **Download models** (setup page or Settings), runs `chforecast models download`, or says yes in the installer | An ordinary anonymous HTTPS download of `megadetector.onnx` and `embedder.onnx`, with a User-Agent naming the server and its version (and a Range header when resuming). No user data |
| [Docker Hub](#docker-hub-caddy-image) | `docker compose pull` with built-in HTTPS | Anonymous pull of `caddy:2` |
| [get.docker.com](#getdockercom-installer-only) | Installer, only if Docker is missing and you say yes | Download of Docker's install script, which then uses Docker's package repository |
| [api.ipify.org](#apiipifyorg-installer-only) | Installer, only with the `sslip` answer | One request, to learn this machine's public IPv4 address |
| [sslip.io](#sslipio) | With an `<ip>.sslip.io` name | DNS lookups for that name (from anyone who connects, and from the certificate authority) |
| [Let's Encrypt (or ZeroSSL), via Caddy](#lets-encrypt-via-caddy) | Built-in HTTPS only | The host name, to get and renew its certificate |

The model export tool (run once, on your own computer, not on the server) has its own list: PyPI,
download.pytorch.org, Zenodo and Hugging Face. See [tools/export/README.md](../tools/export/README.md).

**Species classification and the Teach page add no service.** The starter classifier ships inside the server
(built once from BioCLIP's and BioCLIP 2's text encoders by the export tool; see its README for the license and
credit). Moving to BioCLIP 2 and checking photos again afterward also run entirely on your server. Labeling
crops, training and relabeling run entirely on your server, on your own photos; the crops are shown only to the
admin's own browser and nothing about them, your labels or the trained result is sent anywhere.

**The photo drive, the SFTP inbox and SD-card import add no service.** The drive is mounted by Docker on your own
machine. The SFTP inbox is a server inside the container (AsyncSSH, EPL-2.0 OR GPL-2.0-or-later, used under the
GPL), reached only by your own devices on your home network; it connects out to nothing itself. SD-card and SFTP-inbox
photos are sent on to your own default storage (above) when that's not this server. The SD-card helper has no
network at all (`network_mode: none`). Detecting a Raspberry Pi reads the model name the computer reports
(`/proc/device-tree/model` or `/proc/cpuinfo`), never its serial number, and sends it nowhere. The how-to steps name
free SFTP apps as examples only; the server doesn't contact them.

**Rut dates add no service.** Each property's typical rut date comes from a table built into the server, looked up
from the property's location on your server; nothing is requested and the location goes nowhere. See
[Rut dates](#rut-dates-built-into-the-server) for the sources.

**First-run setup adds no service.** The setup page, its code and its home-network check run entirely on your
server. "Use my location" asks your own browser for its position (the browser may use its maker's location service
for that, under the browser's own terms; the page itself contacts nobody), rounds it to 2 decimals on your device,
and sends it only to your server, where it's stored like a location typed in Settings. The time zone is guessed from
your browser's settings, offline. The installer finds this machine's network address for the setup link from its
local routing table, without sending anything.

## Open-Meteo (weather)

- **Who:** Open-Meteo, run by OpenMeteo GmbH (Switzerland). <https://open-meteo.com/>
- **Endpoints:** `https://api.open-meteo.com/v1/forecast` (16-day forecast and the last few days) and
  `https://archive-api.open-meteo.com/v1/archive` (older recorded weather). See `src/chforecast/weather.py`.
- **Terms:** <https://open-meteo.com/en/terms>. The free API is for **non-commercial use**. The terms list
  "private or non-profit websites or apps that do not have subscriptions or advertising" and personal home
  automation as non-commercial; apps with subscriptions or ads, and commercial products, are commercial and need
  a paid plan. Each install of this server fetches weather for its own owner, which is personal, non-commercial
  use. **If you run this server as part of a business, or sell access to it, you need an
  [Open-Meteo API subscription](https://open-meteo.com/en/pricing).**
- **This project and the tip jar:** CheapHunter Forecast is free, non-commercial software: no subscriptions, no
  paid tiers, no ads. It has an optional tip jar (a plain link to <https://ko-fi.com/cheaphunter> in the README and
  in the web app's Settings; nothing is loaded from Ko-fi and the server never contacts it). Open-Meteo's terms list it
  among non-commercial uses: "Voluntary donations, including contributions through a tip jar, are permitted."
  Tips are optional, aren't tax-deductible and don't buy support or features.
- **Data license:** API data is under **CC BY 4.0** (<https://creativecommons.org/licenses/by/4.0/>), which
  allows copying, storing, adapting and passing on the data, also commercially, with attribution. (The
  non-commercial limit is on using the free API service, not on the data license.)
- **Attribution:** Open-Meteo asks for "an attribution link next to any location where Open-Meteo data is
  displayed", e.g. *Weather data by [Open-Meteo.com](https://open-meteo.com/)*. Where we show it: under the forecast on
  This week and under a day's weather in the Season log ("Weather data by Open-Meteo.com", linked, with a link to CC BY 4.0),
  on the "How it works" page, in the README's Credits, and on this page. The API passes weather on to the CheapHunter app
  and to share-key holders; [docs/api.md](api.md) notes that a client showing it must credit Open-Meteo too.
- **Rate limits (free tier):** 600 calls a minute, 5,000 an hour, 10,000 a day, 300,000 a month, per IP address.
  The server stays far below that: one forecast call per location point at most every 3 hours, and recorded
  weather only for days it doesn't have yet (final archive days are never fetched again).
- **Caching:** the server stores what it fetches in its SQLite database (`weather_hourly`, `weather_forecast`),
  keyed by the rounded point, so properties close together share one fetch. CC BY 4.0 allows this; the terms page
  says nothing more specific about caching.
  Each day's forecast for the coming week is also kept for 400 days (`weather_issued`), so past forecasts can be checked with the weather as it was
  forecast then. No extra request is made for it, and it stays on the server; the history file leaves the place out.
- **What we send:** latitude and longitude **rounded to 0.1°** (about 10 km; `places.Place.point`), the time zone
  name `GMT` (hours are asked for in UTC and turned into your local time on the server), the start and end dates, the names of the weather variables
  (temperature, precipitation, pressure, cloud cover, wind speed; humidity for recorded days; wind direction,
  `wind_direction_10m`, for the forecast), the units, and the User-Agent `cheaphunter-forecast/<version> (self-hosted)`. Open-Meteo also sees your server's IP address,
  like any web request. Nothing about photos, cameras, properties or you.
- **Which location:** each property's own location if it has one, else the default one in **Settings → Location &
  time** (`LAT`, `LON`). **With neither saved, the middle of that property's camera spots** (of every camera's,
  when none of its own has one; `places.places`). A camera's spot is what the owner set on the map, or what the
  server filled in by itself from the GPS tag (EXIF) of one of that camera's photos when it had no spot
  (`pipeline.py`). So a server whose owner never typed a location, but whose photos carry GPS tags or whose
  cameras are on the map, does send a point to Open-Meteo: that middle point, rounded to 0.1° (about 10 km) like
  any other, never a camera's own spot and never the unrounded middle. The admin sees which location is used on
  the Location & time card ("Using your cameras' location (about 33.3, -108.45)", shown to 2 decimals); a share key
  never sees a location. The date range starts at the first photo's day.
- **Their logging:** Open-Meteo's terms say its web server logs (which can contain the coordinates asked for) are
  deleted after 90 days and not shared with third parties.
- **Turn it off:** `WEATHER_ENABLED=false` (or **Settings → Location & time**). The forecast then has no weather, and nothing is sent, whatever location is saved or worked out from camera spots.

## Cloud storage, through rclone

Only when your photo source is `rclone:<remote>:<folder>`. With a local folder, none of this is contacted.

- **rclone** (<https://rclone.org/>, MIT license) is a program inside the image that talks to the providers. It
  sends no telemetry. The image's rclone is downloaded at build time from `downloads.rclone.org` (see
  [Build and release](#build-and-release-ci-only)).
- **Which services, and why only these:** only those where you can give the server **limited, cancelable access**,
  and your own hardware ([sources.md, "Why only these?"](sources.md#why-only-these)): an SFTP, SMB or WebDAV server
  (usually your own NAS or computer), your own or your host's Nextcloud or ownCloud (an app password, or a share
  link: [Share links](#share-links)), S3-compatible storage (Amazon S3, Cloudflare R2, Wasabi, MinIO, ...) or
  Backblaze B2 with a key limited to one bucket (read-only, or for Upload photos and moving loose photos able to write and delete in that bucket only), and Google Drive or Microsoft OneDrive with a **read-only**
  sign-in. The server refuses every other kind of connection (Dropbox, MEGA, Filen, Box, pCloud, Seafile, FTP,
  Azure, Google Cloud Storage and the rest, and pasted rclone settings), and stops reading from one made before.
- **Who you talk to:** only the storage **you** connect, at the address you enter, to list your photo folder and
  read your photos, and only if you use **Upload photos** (after accepting a warning), to save the photos you upload
  there ([write-access.md](write-access.md)). No third party is involved and nothing goes to this project.
  Self-hosted servers (Nextcloud, ownCloud, WebDAV, SFTP, SMB, MinIO) have no API terms beyond your own or your
  host's; if someone else runs the server for you, their terms apply. Hosted APIs:
  - Google Drive: Google APIs Terms of Service, <https://developers.google.com/terms>, and the
    [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy)
  - OneDrive: Microsoft APIs Terms of Use, <https://learn.microsoft.com/en-us/legal/microsoft-apis/terms-of-use>
  - Amazon S3: <https://aws.amazon.com/service-terms/>; Backblaze B2: <https://www.backblaze.com/company/policy/terms-of-service>;
    Cloudflare R2: <https://www.cloudflare.com/terms/>; Wasabi: <https://wasabi.com/legal/>;
    other S3-compatible providers: their own terms.
  - **Left out on purpose:** iCloud Drive and Proton Drive offer no official interface for other apps, and Google
    Photos' API no longer lets other apps read your photos.

  These terms bind whoever registered the API app. Signing in through rclone's built-in apps uses the rclone
  project's registration; using your own app (your own Google client id, or your own Microsoft app id) makes you the
  developer under those terms, for your own account only. This project registers no app and receives nothing.
- **Sign-in:** the provider's official OAuth flow, run by rclone (`rclone config create ... config_is_local=true`,
  see `src/chforecast/connect.py`), asking for read-only access only: Google Drive `drive.readonly`, OneDrive
  `Files.Read Files.Read.All Sites.Read.All offline_access`. You open the provider's own sign-in page in your own
  browser, approve, and paste the `http://localhost:53682/...` address back; the server never sees your password
  and never opens a browser. You can cancel the access at any time in your Google Account (Security → third-party
  access) or Microsoft account (Privacy → Apps and services). S3 and B2 use an access key you create; make it
  read-only for one bucket (for Upload photos and moving loose photos: read, write and delete in that bucket only, [sources.md](sources.md#write-access-for-upload-photos)). Nextcloud and ownCloud use an app password you create, WebDAV and SMB a user name and
  password, SFTP a password or private key: each the provider's own sign-in, typed by you, with no credential
  scraping. A read-only login is best ([sources.md](sources.md#read-only-is-best)).
- **SFTP host keys:** before you connect an SFTP server, the server opens one connection to the address you typed
  and reads its host key (the start of the SSH handshake only: no login, no password sent), so you can confirm its
  fingerprint. The confirmed key is kept in `/data/rclone/ssh/` and checked on every connection.
- **Unencrypted connections:** `http://` addresses send your password and photos unencrypted; the web
  app allows them only after a warning (stronger for addresses outside your home network) and only once you check the box.
- **Tokens, client secrets, passwords and keys:** stored only on your server, in the data volume at
  `/data/rclone/rclone.conf` (mode 0600), as rclone keeps them; SFTP private keys and trusted host keys in
  `/data/rclone/ssh/` (mode 0600). Passwords are obscured with `rclone obscure`, which rclone requires; **obscuring
  is not encryption**, so anyone who can read `/data` or a backup can recover them. They're never returned by the API or shown in the web app (an own OAuth
  client's secret shows as `••••••••`), and they're left out of the logs and error messages. Backups include the file
  (so a restore keeps you signed in), which is why backups are mode 0600 too.
- **Rate limits:** set by each provider, and for rclone's built-in apps shared by every rclone user. rclone's
  docs note that its shared Google Drive client id is rate-limited and **is being retired during 2026**; for
  Google Drive, [make your own client id](https://rclone.org/drive/#making-your-own-client-id) (see
  [sources.md](sources.md#your-own-google-oauth-client)) and paste it in the web app or in `rclone config`. The server lists the folder every `POLL_MINUTES` (default 5) and reads
  each new photo once. Photos are read over one connection kept open (an `rclone serve http --read-only` that
  listens only on 127.0.0.1 inside the server, with a password made at each start), at most 2 at a time for SFTP
  and 4 for the others (`PHOTO_READS`), and background thumbnails no faster than 1 MB/s (`THUMB_WARMUP_MB_S`, off with `THUMB_WARMUP=false`).
- **Caching and redistribution:** the server reads your own files. It keeps small thumbnails of your photos
  (`/data/thumbs`, a cache) and what it detected; it never overwrites, moves or deletes anything in your storage
  (Upload photos only adds new files, with its own `rclone copyto` per photo, after you accept a warning), and
  photos are never served to share keys, unless you turn photos on for a key ([how that works](legal-review-shared-photos.md)).
- **What we send:** your token, key or password (to that storage only), and list and read requests for the folder
  you chose; and only when the owner uses Upload photos (after accepting the [warning](write-access.md)), the
  uploaded photos as new files in `<camera>/<date>/`. rclone identifies itself with its own default User-Agent (`rclone/<version>`) to HTTP-based storage.
- **Proxy:** if the server's environment sets `HTTPS_PROXY`/`HTTP_PROXY`/`NO_PROXY`, rclone uses them. The tests set
  a proxy that doesn't exist, so no test can reach a real provider.

## Share links

Only when you use **Paste a share link** ([sources.md](sources.md#paste-a-share-link)).

- **Checking a link contacts nothing:** the server only looks at the link's shape to say what it is.
- **Who you talk to:** after you check the warning, only the host in the link: your own or someone's Nextcloud or
  ownCloud server (its public WebDAV endpoint, `public.php/dav/files/TOKEN` or `public.php/webdav`, the documented way
  to read a public share), through rclone, only to list and read photos in that folder. Only Nextcloud and ownCloud
  links are supported: their owner can password-protect, expire or cancel them. The server never fetches a share
  link's web page, never scrapes, and never works around a sign-in: every other link is recognized by its address
  only and answered with "not supported" (Google Drive and OneDrive links with their read-only sign-in instead).
- **Terms:** the host's own (for someone else's server, theirs). Use only links to photos you own or may use.
- **What we send:** the link's token (it's in the address) and its password if it has one, to that host only, and
  list/read requests. Rate limits are the host's; the server lists every `POLL_MINUTES` and reads each new photo
  once.
- **Stored:** the link and its password in `/data/rclone/rclone.conf` like any password (obscured where it's a
  password; the link is treated as a secret: shown only as its host name, never returned, scrubbed from messages
  and logs), plus when you accepted the warning and which version (`share_link_ack:<connection>` in the database).
- **Privacy:** a public link lets anyone who has it see those photos; that's the user's own sharing, set up at their
  storage provider. The server itself serves photos only to share keys you turned photos on for, and never makes a
  link public.

## GitHub and ghcr.io

- **Who:** GitHub, Inc. (a Microsoft subsidiary).
- **Terms:** [GitHub Terms of Service](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service),
  [GitHub Terms for Additional Products and Features](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features)
  (Packages, which includes ghcr.io), [Acceptable Use Policies](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies),
  [Privacy Statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
- **Used for:** the installer one-liner and `install.sh`, `docker-compose.yml` and `env.example` from a release
  (github.com, which redirects to its release download host), and the server image
  `ghcr.io/ilikehamradio/cheaphunter-forecast` (`docker compose pull`).
- **Rate limits:** GitHub says abuse or excessive requests can be throttled; it publishes no fixed number for
  anonymous release downloads or public ghcr.io pulls that we could find. An install or update is a handful of
  requests.
- **Redistribution:** the files and the image are this project's own (GPL-3.0-or-later). The image contains
  third-party software under its own licenses (README, "Credits").
- **What we send:** anonymous HTTPS requests (your IP address, and curl's or Docker's default User-Agent). No
  account or token is used.

<a id="github-model-downloads"></a>

### GitHub release downloads of the detection models

- **Who:** GitHub, Inc., as above. The files are this project's own releases
  [`models-v1`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v1) (the detector) and
  [`models-v2`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v2) (BioCLIP 2).
- **When:** only when the admin asks: the **Download models** button in the setup page's Animal detection step or
  in **Settings → Advanced → Detection models** (admin only: share keys get 403, and an unclaimed server answers nothing but
  its setup page until someone has claimed it), `chforecast models download`, or "yes" to the installer's question
  (`CHF_MODELS=download`). Never on its own, never in the background, never on a schedule.
- **Hosts contacted:** `github.com` (`/ilikehamradio/CheapHunterForecast/releases/download/models-v1/<file>` and `.../models-v2/<file>`), which
  redirects to GitHub's release-asset storage, `release-assets.githubusercontent.com` (older GitHub:
  `objects.githubusercontent.com`). The server refuses a redirect to any other host, and plain http. (With
  `CHF_MODELS_URL` set, for a mirror or an offline copy, only that host is contacted.)
- **What we send:** an ordinary HTTPS GET per file with `User-Agent: CheapHunterForecast/<version> (model download;
  +https://github.com/ilikehamradio/CheapHunterForecast)`, `Accept: application/octet-stream` and, when carrying on
  after an interruption, a `Range` header. GitHub sees your server's IP address, as with any download. No token,
  no cookies, nothing about you, your location, cameras or photos.
- **What we check:** each file's size and SHA-256 against the values pinned in the server's code
  (`src/chforecast/models_manifest.json`). A file that doesn't match is deleted, never used. Files are written to
  `/data/models/<name>.part` and renamed into place only after the check.
- **Rate limits:** none published for anonymous release downloads that we could find (see above). A download is two
  files, about 390 MB, once per install (a server updated from an older version fetches only BioCLIP 2, 309 MB,
  when the admin presses Download BioCLIP 2); retries back off (2, 4, 8, 16 s) and resume rather than start over.
- **Licenses and redistribution:** the files are third-party models that this project converted to ONNX and
  redistributes under their licenses, which allow it: MegaDetector v6 `MDV6-apa-rtdetr-c` (Microsoft AI for Good
  Lab) under Apache-2.0 (the Zenodo record it comes from is CC BY 4.0), BioCLIP 2 (Imageomics Institute) under MIT,
  stored with 8-bit weights (and, on older servers, BioCLIP under MIT). BioCLIP 2 was trained from LAION's OpenCLIP
  ViT-L/14 (MIT) on TreeOfLife-200M, whose metadata is CC0-1.0 and whose images keep their own licenses: no training
  image is in the files.
  The release attaches the license texts, a `NOTICE.txt` with the credits, the changes made and citations, and
  `SHA256SUMS`. Attribution in the web app (the models card, and its Details) and the README's Credits. Caching:
  the files stay in your data volume (and in a `chforecast backup --models`); passing them on is fine under the same
  licenses, with the `NOTICE.txt`.

<a id="github-releases-api-update-check"></a>

### GitHub releases API (update check)

- **Who:** GitHub, Inc., as above. The endpoint is GitHub's public REST API for this project's releases:
  `GET https://api.github.com/repos/ilikehamradio/CheapHunterForecast/releases/latest` (see
  `src/chforecast/updates.py`). GitHub documents "latest" as "the most recent non-prerelease, non-draft release";
  the server also ignores any answer that is a draft, a pre-release or not a plain version tag.
- **When:** only with **Check for new versions** on (Settings → Status → Updates, **Server tools** on the CheapHunter app's
  Server screen for the admin, or `UPDATE_CHECK=true`). **Off by default.** Then: once about a minute and a half after
  the server starts or the setting is turned on (not again within an hour of the last check, so restarts don't add
  requests), and then once a day. Off, the server never contacts it (tests/test_updates.py checks this).
- **Terms:** the [GitHub Terms of Service](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service),
  section H "API Terms": "Abuse or excessively frequent requests to GitHub via the API may result in the temporary
  or permanent suspension" of access; all API use is under those terms and the GitHub Privacy Statement. No
  account or token is used.
- **User-Agent:** GitHub says "All API requests must include a valid `User-Agent` header". The server sends
  `CheapHunterForecast/<version> (update check; +https://github.com/ilikehamradio/CheapHunterForecast)`.
- **Rate limits:** "The primary rate limit for unauthenticated requests is 60 requests per hour", per IP address
  ([rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)). The server
  makes about one a day. On a `403` or `429` it waits as GitHub's docs ask: the `retry-after` seconds, or until
  `x-ratelimit-reset` when `x-ratelimit-remaining` is `0`, and at least an hour, doubling each time it happens
  again (at most a week). Timeouts (10 seconds) and other failures wait an hour, then longer, up to a day. Nothing is
  shown to the user for a failure; it's logged at debug level only.
- **Conditional requests:** after the first answer it sends `If-None-Match` with that answer's `ETag`, and GitHub
  answers a short `304` when nothing changed. (GitHub says a `304` doesn't count against the limit only for requests
  with a token; without one it counts like any request, which at one a day doesn't matter.)
- **What we send:** that one GET, with the User-Agent above, `Accept: application/vnd.github+json` and
  `X-GitHub-Api-Version`, and from the second check on the ETag GitHub itself sent. GitHub sees your server's IP
  address, as with any web request. No token, no cookies, no install id, no counts or statistics, nothing about you,
  your location, cameras or photos.
- **What we keep (caching):** in the server's database (meta `update_check`): the newest version seen, its release
  page address (only ever `https://github.com/ilikehamradio/CheapHunterForecast/releases/...`), when it was checked,
  the ETag and the backoff. Only the version, the release link and the time are shown, to the admin only
  (`/api/v1/status` and `/api/v1/admin/update-check`; share keys get 403). Nothing from GitHub is passed on to anyone
  else. The release notes are this project's own; the link opens them in the admin's browser.
- **It changes nothing:** the server never downloads or installs an update by itself. The notice links to the steps
  ([Update the server](howto/update-the-server.md)).

## Docker Hub (Caddy image)

- **Who:** Docker, Inc. Image: the official `caddy:2` (Apache-2.0), only with built-in HTTPS.
- **Terms:** [Docker Terms of Service](https://www.docker.com/legal/docker-terms-service/).
- **Rate limits:** anonymous pulls are limited to 100 per 6 hours per IPv4 address (or IPv6 /64)
  ([Docker docs](https://docs.docker.com/docker-hub/usage/)). An install pulls one image.
- **What we send:** an anonymous pull. The server image's own base, `python:3.12-slim-bookworm`, is pulled from
  Docker Hub only when the image is built (CI or `compose.dev.yml`), not on your server.

## get.docker.com (installer only)

- **Who:** Docker, Inc. The script's source is <https://github.com/docker/docker-install> (Apache-2.0).
- **When:** only if Docker isn't installed, on Debian, Ubuntu, Raspberry Pi OS, Fedora, CentOS or RHEL, and only
  after you answer yes (`CHF_INSTALL_DOCKER`). The script adds Docker's package repository
  (`download.docker.com`) and installs the `docker-ce` packages from it.
- **Terms:** the Docker Engine packages are open source (Apache-2.0); [Docker Terms of
  Service](https://www.docker.com/legal/docker-terms-service/) cover Docker's sites. Docker says the script is
  meant for quick installs and recommends its [manual install steps](https://docs.docker.com/engine/install/)
  for production systems; you can always install Docker yourself first.
- **Rate limits:** none published that we found.
- **What we send:** plain downloads (your IP address, curl's and apt's or dnf's User-Agents).

The installer may instead offer the compose plugin from your system's own package repository (`apt-get` or `dnf`),
again only after asking.

## api.ipify.org (installer only)

- **Who:** ipify (<https://www.ipify.org/>), an open-source service by Randall Degges
  (<https://github.com/rdegges/ipify-api>, MIT/Unlicense).
- **Where and why:** `deploy/install.sh`, only on a fresh install when you answer **`sslip`** at the HTTPS
  question: one `curl -fsS4 https://api.ipify.org` to learn this machine's public IPv4 address, which becomes the
  name `<ip-with-dashes>.sslip.io` (`DOMAIN` in `.env`). Answer with your own domain or `none` and it's never
  contacted.
- **Terms:** its site publishes no terms of use; it says it can be used "without limit" and that "no visitor
  information is ever logged". We couldn't verify either claim, or who runs the service today.
- **What we send:** one anonymous request (your IP address, which is the answer; curl's User-Agent).

## sslip.io

- **Who:** sslip.io, a free wildcard DNS service (<https://sslip.io/>); its server code is
  <https://github.com/cunnie/sslip.io> (Apache-2.0). Its website didn't load when this was checked, so we couldn't
  read any terms, rate limits or privacy statement for it.
- **What it does:** answers DNS lookups: `203-0-113-5.sslip.io` resolves to `203.0.113.5`. It only answers DNS;
  your traffic goes straight to your server.
- **When:** only with an `<ip>.sslip.io` name (the installer's `sslip` answer). With your own domain, your own DNS
  provider answers instead.
- **What it sees:** the lookups for your name, from whoever looks it up (the app, browsers, Let's Encrypt), which
  contain your server's IP address. Nothing else.

## Let's Encrypt, via Caddy

- **Who:** Let's Encrypt, run by the non-profit Internet Security Research Group (ISRG).
- **When:** only with built-in HTTPS (`docker compose --profile https`). Caddy (Apache-2.0) gets and renews the
  certificate for `DOMAIN` with the ACME protocol.
- **Terms:** the [Let's Encrypt Subscriber Agreement](https://letsencrypt.org/repository/) (v1.8 at the time of
  writing) and the [privacy policy](https://letsencrypt.org/privacy/). By starting the https profile, you (the
  server's owner) are the subscriber and accept that agreement. Caddy is set up without an email address, so
  none is sent.
- **Fallback:** if Let's Encrypt fails, Caddy by default tries **ZeroSSL**, another free certificate authority
  ([Caddy docs](https://caddyserver.com/docs/automatic-https)). ZeroSSL's terms page refused automated requests,
  so we couldn't check it; see <https://zerossl.com/>.
- **Rate limits:** Let's Encrypt allows 50 certificates per registered domain per 7 days, 5 duplicate
  certificates per exact name per 7 days and 5 failed validations per name per hour
  ([rate limits](https://letsencrypt.org/docs/rate-limits/)). One server needs one certificate, renewed about
  every two months. Whether sslip.io is on the Public Suffix List (so that each `<ip>.sslip.io` name counts as its
  own registered domain) we couldn't confirm; sslip.io says Let's Encrypt has raised its limits.
- **Public record:** every certificate is published in public Certificate Transparency logs, so the host name
  becomes public, and with an sslip.io name that includes your server's IP address. Use Tailscale or your own
  proxy ([reverse-proxy.md](reverse-proxy.md)) if that matters to you.
- **What we send:** the host name, the ACME account key Caddy makes, and the validation answers on ports 80/443.

## Build and release (CI only)

Not contacted by your server, listed for completeness. Building the image (`.github/workflows/image.yml`, or
`compose.dev.yml` on your own machine) downloads the `python:3.12-slim-bookworm` base from Docker Hub, Debian
packages (Tesseract OCR) from Debian's mirrors, rclone from `downloads.rclone.org`, and the Python packages from
PyPI. The release workflow pushes the image to ghcr.io and the release files to GitHub.

## Rut dates (built into the server)

Every property gets a **typical peak of the rut** for its state or province. Nothing is fetched for it and nothing
is sent: the dates are a small table inside the server (`src/chforecast/data/rut_presets.json`), and the state is
found from the property's latitude and longitude on your server, with a state outline that ships with it
(`src/chforecast/data/us_states.json.gz`). See `src/chforecast/rut.py`.

- **What the table holds:** one month-and-day per US state and Canadian province (table version 2026-12): the typical
  peak of **breeding** (conception) for white-tailed deer. No county table, no dates per property, and nothing about
  any landowner. A property gets a date only from **its own** location: one without a location gets none (never the
  server's location or its cameras' spots, which may be in another state), and the card says to set the location
  or enter a date.
- **Where the dates come from:** state wildlife agencies' own pages and reports and published studies, listed
  below, each with its link. Only the **dates** were written down by hand, as facts: no agency map, picture, table
  layout or text is copied or shipped (dates are facts, which copyright doesn't cover; the maps and wording belong
  to their publishers). No commercial or compiled "rut by state" list is a source, and no number is credited to a
  publisher we didn't read.
- **Terms:** nothing is requested at run time, so no rate limit, API key or usage policy applies. Each source is
  named beside the date in the web app, in the README's Credits and here. Naming an agency or a university doesn't
  mean it endorses this project.
- **Tennessee is a rough estimate (Nov 24).** The Tennessee Wildlife Resources Agency publishes no rut or breeding
  date that we could find (a web search of its site, tn.gov, on December 26, 2026 found none). The date is the mean
  conception date in a University of Tennessee master's thesis (Basinger 2013, "Rutting behavior and factors
  influencing vehicle collisions of white-tailed deer in Middle Tennessee", read December 26, 2026 in the
  university's public repository): 16 does collected by the agency at one site in Middle Tennessee after the 2010
  rut, conception from Nov 11 to Jan 8, mean Nov 24, peak Nov 18 to Dec 6. All three (the 16 does, the mean and
  the peak window) are in the thesis PDF under "Timing of Conception", on the page numbered 28 (page 42 of the
  file); the repository's summary page, which the card links to, doesn't give the dates. One place and one season, so the card
  says "rough estimate" and that the rut can differ by region. Only those dates were taken; the thesis is its
  author's copyright and nothing else of it is copied.
- **No state date where one date would mislead.** Where an agency's own map spans more than about six weeks
  (Florida, Alabama, Georgia, Mississippi, North Carolina, Texas), the table stores **no date**: the card says
  "enter yours", gives the range in plain words and names the agency's map to look the county up on. South Carolina
  keeps a date because its agency publishes a statewide one: the 2022 Deer Harvest Report (Figure 3) gives the
  average conception date, Oct 30, and peak breeding from Oct 6 to Nov 16. The card says just that.
- **Louisiana and Arkansas have no date.** The Louisiana Department of Wildlife and Fisheries publishes a parish
  map ("Deer Breeding Periods", wlf.louisiana.gov), but its site turned our automated request away, so we didn't
  read it. The Arkansas Game and Fish Commission publishes a rut map by zone (agfc.com) that we didn't read
  first-hand, so no number is stored or credited to it. Both cards say "enter yours" and link to the agency's site under "Where to look" (a plain link: the server requests nothing).
- **Rules of thumb** fill the states with no published date (most of the North, the Plains and the West): deer north
  of about 36° N breed in a tight mid-November window set by day length, as the Pennsylvania, Virginia, Illinois
  and Wisconsin sources agree. Every state on a rule of thumb says "rough estimate" and that the date
  isn't one published for that state. Canada has no source of its own here: its provinces borrow that northern date and
  say "rough estimate" too. Illinois also says "rough estimate": its source file didn't open when the date was
  re-checked on December 26, 2026 (no answer; not retried or worked around), so the date stands as cited, unread.
  The USGS page behind the northern rule turns automated clients away and was not re-read either. Arizona and southwestern New Mexico have no date (Coues white-tailed deer breed around
  January and mule deer earlier; we have no source to credit a date to). Alaska, Hawaii, Puerto Rico, Newfoundland
  and Labrador and northern Canada have no date.
- **The state outline** is made from the US Census Bureau's cartographic boundary file of states (1:20,000,000,
  2023), a work of the US government in the public domain (17 U.S.C. 105). `tools/build_us_states.py` converts it
  once (standard library only); the server needs no new package for it. The borders with Canada and Mexico and
  Canada's provinces are rough lines written for this project. Within about a mile of a border the neighbor may be
  named (the state is shown on the card, so a wrong one is easy to see).
- **Every date is an estimate**, shown as "typical for <state>, estimate" or "rough estimate", and the owner
  fine-tunes it. It only shapes the odds, and only if the forecast's check against your own photos finds it helps.
  It says nothing about when you may hunt: check your state's regulations.

| Source | Used for | What was taken |
|---|---|---|
| [Northern rule of thumb](https://pubs.usgs.gov/publication/70269587) | California, Colorado, Connecticut, Idaho, Indiana, Iowa, Kansas, Maine, Massachusetts, Michigan, Minnesota, Montana, Nebraska, Nevada, New Hampshire, New Jersey, New Mexico, New York, North Dakota, Ohio, Oregon, Rhode Island, South Dakota, Utah, Vermont, Washington, Wisconsin, Wyoming, British Columbia, Alberta, Saskatchewan, Manitoba, Ontario, Quebec, New Brunswick, Nova Scotia, Prince Edward Island | Deer north of about 36 degrees N breed in a tight mid-November window, set by day length: Pennsylvania Game Commission (mid-November), Virginia DWR (Nov 16), Illinois Natural History Survey (Green et al. 2017, Nov 10), and the linked USGS and Wisconsin DNR GPS study (2025, Oct 23 to Nov 12). Also used for Canada, which has no source of its own here. |
| [Upper South rule of thumb](https://dwr.virginia.gov/blog/virginias-deer-with-justin-folks-fawning-dates-are-key-to-rut-timing/) | Delaware, District of Columbia, Kentucky, Maryland, Missouri, Oklahoma, West Virginia | States between the northern band and the Deep South with no published statewide date: mid-November, next to the linked Virginia DWR date (Nov 16) and the northern band. |
| [Pennsylvania Game Commission](https://www.pa.gov/agencies/pgc/wildlife/discover-pa-wildlife/white-tailed-deer/when-is-the-rut) | Pennsylvania | "When is the rut?": median conception in mid-November. |
| [Virginia DWR](https://dwr.virginia.gov/blog/virginias-deer-with-justin-folks-fawning-dates-are-key-to-rut-timing/) | Virginia | Peak conception about Nov 16, back-dated from the early-June fawn drop. |
| [Illinois Natural History Survey](https://wwv.inhs.illinois.edu/files/9714/9012/4498/Reproductive_characteristics_of_female_white-tailed_deer_Odocoileus_virginianus_in_the_Midwestern_USA..pdf) | Illinois | Green et al. 2017: mean conception Nov 10 (3,884 does, 2003-2013), as cited; the file did not open when the date was re-checked (December 26, 2026), so it is a rough estimate. |
| [NC Wildlife Resources Commission](https://www.ncwildlife.gov/media/4373/download?attachment=) | No date stored: North Carolina reads "enter yours" and points here | Estimated Peak Conception Dates by county, updated 2025 (early October to mid-December). Pointed to only: too wide for one state date. |
| [South Carolina DNR](https://www.dnr.sc.gov/wildlife/deer/pdf/2022harvest/2022DeerHarvestReport.pdf) | South Carolina | 2022 Deer Harvest Report, Figure 3: average conception date Oct 30 statewide; peak breeding Oct 6 to Nov 16. |
| [Georgia DNR](https://georgiawildlife.com/rut-map) | No date stored: Georgia reads "enter yours" and points here | Peak Deer Movement rut map by county (mid-October to late December). Pointed to only: too wide for one state date. |
| [Florida FWC](https://myfwc.com/media/18766/statewide-rut-map.pdf) | No date stored: Florida reads "enter yours" and points here | White-Tailed Deer Breeding Chronology in Florida (2018): from August in the south to February in the panhandle. Pointed to only: too wide for one state date. |
| [Alabama DCNR](https://www.outdooralabama.com/node/3171) | No date stored: Alabama reads "enter yours" and points here | Alabama rut map (2019): mid-November to early February, and weeks apart inside one county. Pointed to only: too wide for one state date. |
| [Mississippi DWFP](https://www.mdwfp.com/wildlife-hunting/wildlife-species-program/deer-program/deer-breeding-date-map) | No date stored: Mississippi reads "enter yours" and points here | Deer Breeding Date Map (mean conception, mid-December to early February). Pointed to only: too wide for one state date. |
| [Texas Parks and Wildlife](https://tpwd.texas.gov/huntwild/hunt/planning/rut_whitetailed_deer/) | No date stored: Texas reads "enter yours" and points here | The Rut in White-tailed Deer (1996 study of 2,436 does): regional peaks from late September on the upper coast to late December in South Texas. Pointed to only: too wide for one state date. |
| [Arkansas Game and Fish Commission](https://www.agfc.com/) | No date stored: Arkansas reads "enter yours" and points here | Publishes a rut map by zone. Pointed to only: not read first-hand, so no number is stored or credited to it. |
| [Louisiana Wildlife and Fisheries](https://www.wlf.louisiana.gov/) | No date stored: Louisiana reads "enter yours" and points here | Publishes a parish map, Deer Breeding Periods. Pointed to only: its site turned our automated request away, so it was not read and no number is stored. |
| [University of Tennessee study](https://trace.tennessee.edu/entities/publication/fc99392a-66c3-4c88-bb26-0350c0be94aa) | Tennessee | Basinger 2013 (M.S. thesis): 16 does collected by the Tennessee Wildlife Resources Agency in Middle Tennessee after the 2010 rut; mean conception Nov 24, peak Nov 18 to Dec 6. One place and one season. |

Checked in December 2026 (Tennessee: December 26, 2026).

## Keeping this page current

A change that adds an outside service, or changes what is sent to one, updates this page, the README's Privacy
and Credits sections and, when the web app shows the data, its attribution (CLAUDE.md, rules 2, 3 and 6).
