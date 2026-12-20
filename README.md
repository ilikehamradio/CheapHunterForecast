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
- **Visits:** photos with animals no more than `VISIT_GAP_MINUTES` apart form one visit. Photos can arrive in any
  order; visits merge and split as needed.
- **The forecast** is a small per-animal model of "chance a visit starts this hour", using time of day, light,
  temperature band, moon and time since people were last at the spot (person detections and logged feeder
  refills). It's applied to the 16-day weather forecast.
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
settings (location, public address, polling, visit gap, weather), cameras, the feeder, logged visits, pairing and
share keys. Sign in with the
API token. See [docs/reverse-proxy.md](docs/reverse-proxy.md) if you
already run Nginx Proxy Manager, Traefik, Caddy or similar, and [docs/sources.md](docs/sources.md) for reading
photos from Dropbox, Google Drive or another cloud instead of a local folder.

For a fresh VM with no proxy, `docker compose --profile https up -d` adds Caddy with automatic HTTPS (set `DOMAIN`
in `.env`). Or let the installer do all of it (Docker, `.env`, HTTPS with a free sslip.io name, the QR code):

```sh
curl -fsSL https://raw.githubusercontent.com/ilikehamradio/CheapHunterForecast/master/deploy/install.sh | sudo bash
```

## Models

Models aren't bundled yet. Put them in `data/models/`:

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
| `PUBLIC_URL` | none | The address CheapHunter uses to reach this server; goes into the pairing QR code |
| `TRUSTED_PROXIES` | `127.0.0.1` | Proxy IPs or subnets whose `X-Forwarded-*` headers are trusted |
| `API_TOKEN` | generated | The admin token. Leave empty: one is generated on first start and kept in `/data/api_token` |
| `CAMERA_CLOCK` | `local` | Default clock mode for new cameras: `local`, `always_dst` (never falls back) or `always_std` |

## Commands

```
chforecast serve             run the API, poller and worker (what the container runs)
chforecast pair [--rotate]   show the admin pairing QR code and token; --rotate issues a new admin token
chforecast share [list]      list read-only share keys
chforecast share create LABEL [--scope forecast|activity ...] [--camera ID ...]
                             make a share key and show it (and its QR code) once
chforecast share revoke ID   stop a share key working
chforecast run-once          poll, process and forecast once, then exit
chforecast status            queue and forecast summary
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
| `GET /api/v1/whoami` | any key | `{"role": "admin"}` or `{"role": "share", "label", "scopes", "cameras"}`, so a client can show the right screens |
| `GET /api/v1/forecast?days=7&animal=buck` | admin, `forecast` | hourly chance per animal, hot/cold heat, best sit windows, weather |
| `GET /api/v1/visits`, `/api/v1/sightings` | admin, `activity` | history, filter with `from`, `to`, `camera`, `label`; a camera-limited key sees only its cameras |
| `GET /api/v1/status` | admin | version, `data_as_of`, queue counts, cameras, source health |
| `GET /api/v1/cameras`, `PATCH /api/v1/cameras/{id}` | admin | rename, notes, clock fixes (reprocesses that camera) |
| `GET/POST/DELETE /api/v1/refills` | admin | feeder refills and other trips to the spot |
| `GET/PUT /api/v1/feeder` | admin | automatic feeder schedule |
| `GET/POST /api/v1/share-keys`, `PATCH/DELETE /api/v1/share-keys/{id}` | admin | list, make, edit and revoke share keys; the key itself is only in the `POST` response |

The pairing QR code holds `{"v": 1, "kind": "cheaphunter-forecast", "url", "token", "role"}`, where `role` is
`admin` or `share`.

The CheapHunter API never serves photos. The browser web app's own routes (`/web/api/...`, admin token or its sign-in
cookie only) do, so you can look at your photos on your own server.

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
