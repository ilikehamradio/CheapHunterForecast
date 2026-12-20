# Handoff: where CheapHunter Forecast stands (2026-12-20)

Read this first when resuming on another machine. The design is in [docs/GAMEPLAN.md](docs/GAMEPLAN.md). The
original personal pipeline this is ported from is in [reference/deercam/](reference/deercam/).

## Background

- Started from **DeerCamArchive** (`/path/to/DeerCamArchive`): a personal trail-cam pipeline (MegaDetector, OCR of
  the Browning temperature bar, Open-Meteo weather, Claude-assisted labeling, a logistic forecast, an HTML report).
  It now writes `DeerCam.db` (SQLite) instead of CSVs. `bash update export-csv` rebuilds the CSVs.
- Decided: the mass-market version is **self-hosted open-source software only**. A Docker container polls the
  user's own photo folder (local or rclone remote), processes photos, keeps SQLite in WAL mode, and serves a REST
  API that the CheapHunter app shows as a Forecast screen. No hosted service, no liability. The legal pass came
  out **low risk** (see GAMEPLAN "Legal summary").
- The repo was created at `CheapHunterForecast`, private on GitHub as
  `ilikehamradio/CheapHunterForecast`, branch `master`, GPL-3.0-or-later (same as CheapHunter).

## What's built (src/chforecast)

| Module | State |
|---|---|
| `config.py` | Settings from env vars. Done. |
| `db.py` | SQLite schema v1 (cameras, photos, detections, visits, sightings, weather, refills, feeder, forecasts), WAL. Done. |
| `sources/` | `LocalSource`, `RcloneSource` (read-only), camera = top folder, Ubia thumbnail skip. Done. |
| `profiles.py`, `extract.py` | Camera profiles (Browning BTC, Ubia), EXIF/file-name time, tesseract temperature OCR, IR flag. Done. |
| `models.py` | MegaDetector ONNX detector (YOLOv5 and v8 output layouts), BioCLIP embed + linear probe classifier, `Unclassified` fallback. Code done; **no model files exist yet.** |
| `pipeline.py` | Ingest (queue new/changed files), worker (one photo per commit), incremental visits (merge/split, any order), duplicates, retries, `reset_camera`. Done. |
| `astro.py`, `weather.py`, `forecast.py` | Sun/moon/clock fixes, Open-Meteo into SQLite, the forecast (port of DeerCam `forecast.py`, numpy Newton logistic instead of scikit-learn). Done. |
| `service.py` | Poller and worker threads, per-thread connections, wake/forecast signals. Covered by tests. |
| `api.py` | `/api/v1` health, status, forecast, visits, sightings, cameras (PATCH reprocesses), refills, feeder; dashboard at `/`. Token via `Authorization: Bearer` **or `X-API-Token`** (the latter lets an NPM Access List's Basic auth coexist). |
| `cli.py` | `serve`, `pair [--rotate]`, `run-once`, `status`, `retry`. Smoke-tested by hand. Drops to PUID:PGID when run as root (`docker compose exec`). |
| `web.py`, `webapp/` | Browser web app at `/` (replaced `dashboard.html`): a live port of the DeerCam report (today bar, this week, season log + day view, patterns, what moves the odds, bucks vs does, buck and rare-visitor galleries, cameras, how it works) plus Settings (cameras, feeder, logged visits, pairing QR + token rotation, server status and .env values). Cookie sign-in (`/web/api/login`), season stats at `/web/api/season`, thumbnails cached in `data/thumbs/`. Photos are served only under `/web/api`, never `/api/v1`. Checked in headless Chromium against the demo DB. Individual-buck tagging: skipped for now (user's call). |
| `pairing.py` | Token file plus QR payload `{v, kind, url, token, fp}`. Done. |

Tests are in `tests/` (conftest with fake source, detector and classifier; basics, pipeline, API). **All 15 pass**
(2026-12-20). `uv` isn't installed on this machine, so:

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/python -m pytest -q
```

Deploy files (built 2026-12-20): `Dockerfile` (python 3.12-slim, tesseract, rclone 1.68 release binary, PUID/PGID via
`deploy/entrypoint.sh` + setpriv, healthcheck), `docker-compose.yml` (`forecast` + `caddy` under `profiles: ["https"]`,
`BIND_ADDR`/`HTTP_PORT`/`DOMAIN` in `.env`), `deploy/Caddyfile`, `deploy/install.sh`. The image builds and runs here
with plain `docker build` (674 MB; the GAMEPLAN goal was 300-400 MB, mostly onnxruntime + numpy). **Not yet tested:**
`docker compose` itself (the compose plugin isn't installed on this machine), a buildx multi-arch build, the Caddy
profile, and `install.sh` end to end on a real VM (only `bash -n` and its `.env` helper were tested). The installer
clones the repo, so it needs the repo public (or credentials) and falls back to a local build until an image is
published to ghcr.io.

Dev data: `tools/demo_db.py <dir>` builds a forecast.db from the DeerCam archive (`/path/to/DeerCamArchive`, needs
archive synced): all 18,840 photos with detections, 20,886 sightings, the weather cache and the feeder config, plus a
made-up weather forecast. It reproduces DeerCam's **858 visits exactly** and the report's season table. Serve it with
`PHOTO_SOURCE=local:/path/to/DeerCamArchive` to see real photos; nothing gets requeued (sizes match).

The forecast now applies DeerCam's automatic-feeder rule (from the feeder's `since` date it uses the average "fed"
effect instead of counting days since the last person). Without it every future hour was "much worse". Saving the
feeder in the API now triggers a forecast rebuild.

Admin panel (2026-12-20): `settings_store.py` keeps web-app settings in the `settings` table, overriding `.env`
(which only gives starting values; "Use .env" resets one). `Service.update_settings()` applies them live: a new
source is opened and polled at once, a visit-gap change regroups every visit, LAT/LON changes clear cached weather
and rebuild the forecast. TZ, models and the admin token stay `.env`-only. `connect.py` connects cloud storage from
the browser: `rclone config create … config_is_local=true` waits on 127.0.0.1:53682 on the server, the user opens
the provider URL, and pastes back the localhost address their browser lands on, which the server passes on to rclone.
rclone runs with a PATH holding only itself (it can never open a browser). Tokens never leave `data/rclone/rclone.conf`
(0600). `admin_web.py` holds the `/web/api/admin/*` routes (admin token only). The actual provider sign-in hasn't
been tried end to end: by the user's rule, no real accounts are used in testing.

Working with a second session: multi-property support is in progress on branch `properties` (worktree
a separate worktree), schema v2. It will rebase onto master.

## Next steps, in order

1. ~~Get the tests green.~~ Done: the two failures were test bugs (sun-time bound, visit-gap times).
2. ~~**Deploy files**~~ Done, see above. Still to do: test on a VM with `docker compose`, the https profile and `install.sh`.
3. ~~**docs/reverse-proxy.md:**~~ Done. NPM step by step (content drafted in GAMEPLAN), plus Traefik, Caddy, nginx/SWAG,
   Cloudflare Tunnel, Tailscale, and a troubleshooting table. Include the NPM answer below.
4. ~~**docs/sources.md:**~~ Done (Dropbox App Folder needs rclone's write scopes enabled; truly read-only needs our own client). rclone setup per provider (Dropbox App Folder first), headless OAuth flow.
5. ~~**Model export**~~ Done (branch `onnx-export`): `tools/export/` exports MegaDetector v6 `MDV6-apa-rtdetr-c`
   (Apache-2.0, no Ultralytics) and BioCLIP to ONNX and trains the probe (held-out 84.5% exact, 94.1% species).
   `verify_models.py` checks them against PyTorch and the archive. RT-DETR scores run higher than MDv5a's and it
   finds more small animals, so revisit `MIN_ANIMAL_CONF` (0.4, tuned for v5a) in step 6.
6. **Validate against the real archive** (visits and season stats already match via `tools/demo_db.py`; what's left is running the real pipeline once models exist): point `PHOTO_SOURCE=local:/path/to/DeerCamArchive` at it with
   `TZ=America/Denver`, set cameras `main` (Browning, `always_dst`) and `trail_cam` (Ubia, `local`), and
   compare visits and forecast with `reference/deercam/DeerCam.db` (858 visits, 20,886 sightings).
   Camera id mapping: the old `feed` is the new `main` (date folders); the old `trail2` is the new `trail_cam`.
7. CheapHunter side: the Forecast screen plus QR pairing (React app in the CheapHunter repo).
8. Later: push upload from the CheapHunter app (chunked), a camera clock auto-check (IR switch vs sunrise), more
   camera profiles.

## Open question answered: NPM instead of Caddy, and Access Lists

- **Let's Encrypt via Nginx Proxy Manager is fine and preferred if you already run NPM.** Don't start the
  compose `https` profile. Put the container on NPM's Docker network, proxy to `forecast:8080`, and request the
  certificate on the SSL tab (Force SSL, HTTP/2). Set `PUBLIC_URL=https://your.domain` and `TRUSTED_PROXIES` to
  the Docker network subnet.
- **Access List (username/password) conflicts with the app's token by default.** Basic auth uses the
  `Authorization` header, which is where the bearer token goes. Two ways to handle it:
  1. **Recommended:** apply the Access List to the dashboard only. Add an NPM Custom Location `/api/` forwarding
     to the same `forecast:8080`, with `auth_basic off;` in its advanced config. The API is already protected by
     its own 256-bit token.
  2. **Protect everything:** keep the Access List on the whole host. CheapHunter then sends the Basic credentials
     in `Authorization` and the token in `X-API-Token` (supported now). The pairing payload and app would need
     optional `basic_user`/`basic_pass` fields. Not built yet.

## Things left on the old machine

- Photos (31 GB), `_analysis/data/` (59 MB: `photos.jsonl` MegaDetector results, weather cache) and
  `_analysis/thumbs/` (46 MB) stay in the cloud backup of the archive folder. Sync it to the new machine if needed
  for step 5 or 6.
- `reference/deercam/config.json` contains the real camera location (rounded). This repo is private; strip it
  before ever making the repo public. The same goes for `DeerCam.db` and `labels/`. **Remove `reference/` before
  any public release.**
- `reference/claude-memory-deercam.md` is the Claude memory note from the DeerCam sessions, for context.
- In DeerCamArchive, `update` isn't executable (`chmod +x update`), and its README/STATUS still say
  `/path/to/DeerCamArchive`.
