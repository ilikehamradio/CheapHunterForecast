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
version of the DeerCam report), plus settings for cameras, the feeder, logged visits and pairing. Sign in with the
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

`tools/export_models.py` (coming) will build these. Use MegaDetector weights under MIT or Apache-2.0 terms.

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
| `API_TOKEN` | generated | Leave empty: a token is generated on first start and kept in `/data/api_token` |
| `CAMERA_CLOCK` | `local` | Default clock mode for new cameras: `local`, `always_dst` (never falls back) or `always_std` |

## Commands

```
chforecast serve             run the API, poller and worker (what the container runs)
chforecast pair [--rotate]   show the pairing QR code and token; --rotate issues a new token
chforecast run-once          poll, process and forecast once, then exit
chforecast status            queue and forecast summary
chforecast retry             requeue photos that failed
```

## API

Interactive docs at `/api/docs`. Every route except `/api/v1/health` needs `Authorization: Bearer <token>`.

| Route | |
|---|---|
| `GET /api/v1/status` | version, `data_as_of`, queue counts, cameras, source health |
| `GET /api/v1/forecast?days=7&animal=buck` | hourly chance per animal, hot/cold heat, best sit windows, weather |
| `GET /api/v1/visits`, `/api/v1/sightings` | history, filter with `from`, `to`, `camera`, `label` |
| `GET /api/v1/cameras`, `PATCH /api/v1/cameras/{id}` | rename, notes, clock fixes (reprocesses that camera) |
| `GET/POST/DELETE /api/v1/refills` | feeder refills and other trips to the spot |
| `GET/PUT /api/v1/feeder` | automatic feeder schedule |

The CheapHunter API never serves photos. The browser web app's own routes (`/web/api/...`, same token or its sign-in
cookie) do, so you can look at your photos on your own server.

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

## License

GPL-3.0-or-later, the same license as CheapHunter. Provided as is, without warranty. See [LICENSE](LICENSE).
