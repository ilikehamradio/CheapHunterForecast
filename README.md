# CheapHunter Forecast

A self-hosted server that watches a folder of trail-camera photos, finds and labels the animals in them, and
builds an hourly hunting forecast that the [CheapHunter](https://github.com/ilikehamradio/cheapHunter) app shows
on its Forecast screen.

You run it on your own machine: a home PC, a NAS, a Raspberry Pi 5 or a $5 cloud VM. Your photos stay in your own
storage. Nothing is sent to the authors of this project.

> **Status: early development (phase 0).** Expect breaking changes.

## How it works

```
your photo folder (local, NAS, or any rclone remote: Dropbox, Google Drive, OneDrive, S3...)
        │  listed every POLL_MINUTES, read-only
        ▼
poller ─► queue (SQLite) ─► worker: time + temperature + IR from the photo
                                    → MegaDetector (animal / person / vehicle)
                                    → species classifier (buck, doe, fawn, turkey...)
                                    → sightings and visits, updated incrementally
        hourly and after new photos: Open-Meteo weather + forecast rebuild
        ▼
REST API (/api/v1, bearer token) + status dashboard ─► CheapHunter
```

- **One folder per camera.** The top folder name is the camera id (`feeder/`, `creek/`). Card dumps named by date
  (`10-03-2026/`) or files at the top level belong to camera `main`.
- **Properties** group cameras by where they are ("Home farm", "River farm"). Each camera belongs to one property;
  new cameras land on the first one, and you move them in Settings. A property has its own location (for weather
  and sun times; without one it uses the default `LAT`/`LON`), its own automatic feeder and its own refill log. With
  a single property you can ignore properties entirely (with several cameras the web app still offers a camera picker).
- **Visits:** photos with animals no more than `VISIT_GAP_MINUTES` apart form one visit. Photos can arrive in any
  order; visits merge and split as needed. A visit never spans two properties.
- **The forecast** is a small per-animal model of "chance a visit starts this hour", using time of day, light,
  temperature band, moon and time since people were last at the spot (person detections and logged feeder
  refills). It's applied to the 16-day weather forecast. It works for any **selection** of cameras: everything, one
  property, one camera, or a mix. One model per animal is fitted on every selected property's history, then each
  property gets its own hourly odds from its own weather, sun times and feeder. The web app has a picker for this
  (shown once there are two cameras; with one property it lists "All cameras" and each camera), and the API takes `cameras=` and `properties=`.
- **The API always serves the latest data.** SQLite runs in WAL mode, so the API reads while the worker writes.
  Every response reflects the last processed photo, and `/api/v1/status` shows how many are still queued.

## Quick start (Docker Compose)

```sh
git clone https://github.com/ilikehamradio/CheapHunterForecast && cd CheapHunterForecast
cp .env.example .env        # set LAT, LON, TZ, PUBLIC_URL and PHOTO_DIR
docker compose up -d
docker compose exec forecast chforecast pair     # QR code to scan in CheapHunter
```

Then open `http://<host>:8080/` for the web app: the forecast, season log, patterns and photo galleries (a live
version of the DeerCam report), plus settings: the photo source (connect Dropbox, Google Drive, OneDrive, S3 or B2 from the browser), server
settings (location, public address, polling, visit gap, weather), properties, cameras, the feeder, logged visits,
pairing and share keys. Sign in with the
API token. See [docs/reverse-proxy.md](docs/reverse-proxy.md) if you
already run Nginx Proxy Manager, Traefik, Caddy or similar, and [docs/sources.md](docs/sources.md) for reading
photos from Dropbox, Google Drive or another cloud instead of a local folder.

For a fresh VM with no proxy, `docker compose --profile https up -d` adds Caddy with automatic HTTPS (set `DOMAIN`
in `.env`). Or let the installer do all of it (Docker, `.env`, HTTPS with a free sslip.io name, the QR code):

```sh
curl -fsSL https://raw.githubusercontent.com/ilikehamradio/CheapHunterForecast/master/deploy/install.sh | sudo bash
```

### Data and backups

Docker Compose keeps the server's state in named volumes, not in the install folder:

| Volume | What |
|---|---|
| `cheaphunter-forecast-data` | SQLite database, API token, models, rclone config |
| `cheaphunter-caddy-data`, `cheaphunter-caddy-config` | Caddy's certificates (https profile only) |

Your photo folder (`PHOTO_DIR`) stays a read-only bind mount of your own folder. Back up the data volume with:

```sh
docker compose stop forecast
docker run --rm -v cheaphunter-forecast-data:/data -v "$PWD":/out alpine tar czf /out/forecast-data.tgz -C /data .
docker compose start forecast
```

`docker compose down` keeps the volumes. Only `docker compose down -v` deletes them.

## Models

Models aren't bundled yet. They live in `/data/models/` inside the `cheaphunter-forecast-data` volume. Copy them in
with `docker compose cp ./models/. forecast:/data/models/` (or into `$DATA_DIR/models/` when running without
Docker):

| File | What | Required |
|---|---|---|
| `megadetector.onnx` | MegaDetector exported to ONNX | Yes. Without it, photos wait in the queue. |
| `embedder.onnx` + `classifier.json` | Image encoder and a linear species classifier | No. Without them every animal is labeled "animal" and the forecast covers "any animal" only. |

Build them with the export tool in [tools/export/](tools/export/README.md). It runs in its own environment
(PyTorch CPU); the server itself needs only ONNX Runtime. The default detector is MegaDetector v6
`MDV6-apa-rtdetr-c` (Apache-2.0); the embedder is BioCLIP (MIT). The classifier is trained on your own labeled
crops.

## Settings

All settings are environment variables; see [.env.example](.env.example) for the full list.

| Variable | Default | Meaning |
|---|---|---|
| `PHOTO_SOURCE` | `local:/photos` | `local:<path>` or `rclone:<remote>:<path>` |
| `LAT`, `LON` | none | Rough location of your cameras, for weather and sunrise. Rounded to ~10 km before any weather request. |
| `TZ` | `America/Denver` | Time zone of your cameras |
| `POLL_MINUTES` | `5` | How often the source is checked for new photos |
| `PUBLIC_URL` | none | The address CheapHunter uses to reach this server; goes into the pairing QR code. Use `https://`. Plain `http://` still pairs (the app tries https first and asks before using http) but the web app, `chforecast pair` and the settings warn, more strongly when the host isn't a private/local IP (10.x, 172.16-31.x, 192.168.x, 127.x, 169.254.x, `localhost`, IPv6 `::1`, `fe80::`, `fc00::/7`). No QR code while it's unset |
| `ALLOWED_ORIGINS` | none | Browser origins (comma-separated) allowed to call `/api/v1` cross-origin (CORS), for a browser build of CheapHunter. Off by default; the phone app doesn't need it. The web app itself stays same-origin |
| `TRUSTED_PROXIES` | `127.0.0.1` | Proxy IPs or subnets whose `X-Forwarded-*` headers are trusted |
| `API_TOKEN` | generated | The admin token. Leave empty: one is generated on first start and kept in `/data/api_token` |
| `CAMERA_CLOCK` | `local` | Default clock mode for new cameras: `local`, `always_dst` (never falls back) or `always_std` |

## Commands

```
chforecast serve             run the API, poller and worker (what the container runs)
chforecast pair [--rotate]   show the admin pairing QR code and token; --rotate issues a new admin token
chforecast share [list]      list read-only share keys
chforecast share create LABEL [--scope forecast|activity ...] [--property ID ...] [--camera ID ...]
                             make a share key and show it (and its QR code) once; --property covers every
                             camera on that property, including ones added later; neither: all cameras
chforecast share revoke ID   stop a share key working
chforecast run-once          poll, process and forecast once, then exit
chforecast status            queue, properties and their cameras, forecast summary
chforecast retry             requeue photos that failed
```

## API

Interactive docs at `/api/docs`. Every route except `/api/v1/health` needs `Authorization: Bearer <token>` (or
`X-API-Token: <token>`). The token is one of two kinds:

- **The admin token** can do everything: every route below, the browser web app, pairing and share keys.
- **A share key** (starts with `chs_`) is read-only. The admin makes one per person in the web app (Settings >
  Share read-only access) or with `chforecast share create`, ticks what it can read, can change that at any time,
  and can revoke it. A share key never reaches settings, pairing, share-key management, photos, the web app or any
  route that changes something. That limit is built in, not a per-key setting. The key is shown once; the server
  stores only its hash.

| Route | Who | |
|---|---|---|
| `GET /api/v1/whoami` | any key | `{"role": "admin"}` or `{"role": "share", "key_id", "label", "scopes", "properties", "cameras"}` (`null` = no limit), so a client can show the right screens |
| `GET /api/v1/properties` | any key | `[{"property_id", "name", "cameras": [{"camera", "name"}]}]`, only what the key can see (a share key sees a property only if it can see one of its cameras). The admin also gets `note`, `lat`, `lon`, `default` and each camera's `lat`/`lon` |
| `POST /api/v1/properties`, `PATCH/DELETE /api/v1/properties/{id}` | admin | add `{name, note?, lat?, lon?}` (lat and lon together or neither), rename or relocate (both `null`: back to the default location), delete (refused for the first property, one with cameras, or one a share key uses) |
| `GET /api/v1/forecast?days=7&animal=buck&cameras=&properties=` | admin, `forecast` | hourly chance per animal, hot/cold heat, best sit windows, weather, for a camera selection (see below) |
| `GET /api/v1/visits`, `/api/v1/sightings` | admin, `activity` | history, filter with `from`, `to`, `cameras`, `properties`, `label` (`camera=` still works); visits carry `property_id` |
| `GET /api/v1/status` | admin | version, `data_as_of`, queue counts, cameras (with `property_id`), source health |
| `GET /api/v1/cameras`, `PATCH /api/v1/cameras/{id}` | admin | rename, notes, `property_id` (move it), `lat`/`lon`, clock fixes (a clock or offset change reprocesses that camera) |
| `GET /api/v1/refills?property=`, `POST/DELETE /api/v1/refills` | admin | feeder refills and other trips to the spot; `POST` takes `property_id` (default 1) |
| `GET/PUT /api/v1/feeder?property=` | admin | one property's automatic feeder schedule (default property 1) |
| `GET/POST /api/v1/share-keys`, `PATCH/DELETE /api/v1/share-keys/{id}` | admin | list, make, edit and revoke share keys, with optional `properties` and `cameras` limits; the key itself is only in the `POST` response |

**Camera selections.** `cameras=a,b` and `properties=1,2` (comma-separated ids) select the union of the cameras
named and every camera on the properties named. With neither, the selection is everything the key can see. An
unknown id gives 404; an id outside a share key's limits gives 403 (not an empty result). A share key limited to
some cameras sees only those, even when it names their property.

**Forecast response.** The top level keeps its original shape (`status`, `built_at`, `data_as_of`, `hours`,
`animals{g: {name, n_visits, usual, season_per_day, recent_per_day, effects, hours, windows}}`, `notes`,
`fit_hours`, `fit_days`, `weather_hours_used`). `hours` and each animal's `hours` are for the **first property** in
the selection. Each animal's `windows` are the best five sits across **all** selected properties, each with
`property_id` and `property` (its name). Also included: `selection{all, cameras, properties}` and
`properties[{property_id, name, location_set, cameras, fit_hours, fit_days, weather_hours_used, notes, hours,
animals{g: {hours, windows}}}]`. Before the first build: `{"status": "building", "animals": {}, "hours": [],
"properties": []}`.

The pairing QR code holds `{"v": 1, "kind": "cheaphunter-forecast", "url", "token", "role"}`, where `role` is
`admin` or `share`. There's no QR code while `PUBLIC_URL` is unset: a share key made then comes back with `pairing` and `qr_svg` set
to `null` and a `pairing_error` message. With a plain `http://` address the pairing is made, and the response's
`pairing_warning` explains the risk.

**Database.** Schema version 2 (properties) is applied on start. An existing version-1 database is migrated in
place: every camera, visit and refill goes to property 1 ("Main property", renamed freely), the single feeder
row becomes property 1's feeder, and the weather cache is dropped and refetched per location on the next forecast
rebuild (needs network access and `WEATHER_ENABLED`).

The CheapHunter API never serves photos. The browser web app's own routes (`/web/api/...`, admin token or its sign-in
cookie only) do, so you can look at your photos on your own server.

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
- **Sharing is your choice.** A share key with the **activity** scope lets someone else read your visit and sighting
  history (never photos). Some states restrict sharing recent game sightings or trail-camera data during hunting
  season. Whether, when and with whom you share is up to you, and you're responsible for it. The web app and
  `chforecast share create` show this reminder when you give a key that scope; activity is off by default.

## Legal and safety notes

- **Forecast only.** This software doesn't send live "animal there now" alerts. Several states restrict using
  trail cameras, especially live-transmitting ones, to take game.
- **Baiting and feeding** are illegal for hunting in some states and counties, and in many CWD zones. The feeder
  and refill features are for record keeping. Check your state's regulations.
- **Shooting hours** shown are approximate (sunrise−30 min to sunset+30 min). Your state's rules govern.
- **People in photos** are detected only so their trips can count as disturbance. No faces are recognized and
  nothing about them leaves your server.
- Weather data from [Open-Meteo](https://open-meteo.com/) (CC BY 4.0), fetched directly by your server for
  personal, non-commercial use.
- Models aren't shipped in this repo. The export tool downloads MegaDetector v6 (Microsoft AI for Good Lab,
  `MDV6-apa-rtdetr` weights under Apache-2.0, RT-DETRv2 code under Apache-2.0) and BioCLIP (Imageomics, MIT).
  No Ultralytics (AGPL) code or weights are used. See [tools/export/README.md](tools/export/README.md).

## License

GPL-3.0-or-later, the same license as CheapHunter. Provided as is, without warranty. See [LICENSE](LICENSE).
