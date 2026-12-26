# Handoff: where CheapHunter Forecast stands (2026-12-20)

Read this first when resuming on another machine. The design is in [docs/GAMEPLAN.md](docs/GAMEPLAN.md). The
original personal pipeline this is ported from (DeerCam) is not in the repo: keep a private copy outside any repo
and point the tools at it (`tools/demo_db.py --reference DIR` or `CHF_REFERENCE`, `tools/validate_archive.py
--deercam-db`, `tools/export/export_models.py --labels`).

## Background

- Started from **DeerCamArchive** (a local folder, `/path/to/DeerCamArchive` below): a personal trail-cam pipeline (MegaDetector, OCR of
  the Browning temperature bar, Open-Meteo weather, Claude-assisted labeling, a logistic forecast, an HTML report).
  It now writes `DeerCam.db` (SQLite) instead of CSVs. `bash update export-csv` rebuilds the CSVs.
- Decided: the mass-market version is **self-hosted open-source software only**. A Docker container polls the
  user's own photo folder (local or rclone remote), processes photos, keeps SQLite in WAL mode, and serves a REST
  API that the CheapHunter app shows as a Forecast screen. No hosted service, no liability. The legal pass came
  out **low risk** (see GAMEPLAN "Legal summary").
- The repo is on GitHub as
  `ilikehamradio/CheapHunterForecast`, branch `master`, GPL-3.0-or-later (same as CheapHunter).

## What's built (src/chforecast)

| Module | State |
|---|---|
| `config.py` | Settings from env vars. Done. |
| `db.py` | SQLite schema **v4** (v4 adds `embeddings` and `user_labels`, see below), WAL: properties, cameras (`property_id`, `lat`, `lon`), photos, detections (`alt_label`/`alt_prob` runner-up, `flag`), visits (`property_id`), sightings, weather cached per `point` (lat/lon rounded to 0.1°), refills (`property_id`), `feeders` (one row per property), forecasts (one row per camera `selection`, `''` = all), share keys (`properties`, `cameras` limits), settings. `init()` runs `MIGRATIONS[1]` (`_migrate_1_to_2`, safe to run twice): adds the columns, turns the single `feeder` row into property 1's, drops the weather cache (refetched per point on the next rebuild); `MIGRATIONS[2]` (`_migrate_2_to_3`) adds the detection columns. Every start ensures property 1 ("Main property") and a feeder row per property. |
| `places.py` | Properties and camera selections. `Place` (location falls back to the server's LAT/LON; `point` for weather), `resolve(con, cameras, properties, allowed)`: union of the cameras named and all cameras on the properties named; neither = everything the caller may see; unknown id → `LookupError` (404), outside a share key's limits → `PermissionError` (403); all cameras normalizes to `None`. |
| `access.py` | Admin token vs read-only share keys (`chs_…`, SHA-256 stored), scopes `forecast`/`activity`, optional property and camera limits (a property limit covers cameras added later). |
| `sources/` | `LocalSource`, `RcloneSource` (read-only), camera = top folder, Ubia thumbnail skip. Done. |
| `profiles.py`, `extract.py` | Camera profiles (Browning BTC, Ubia), EXIF/file-name time, tesseract temperature OCR, IR flag. Done. |
| `models.py` | MegaDetector ONNX detector (YOLOv5 and v8 output layouts), BioCLIP embed + linear probe classifier, `Unclassified` fallback (only without `embedder.onnx`). The head is `MODELS_DIR/classifier.json` if present, else the shipped zero-shot `starter_classifier.json`, plus the Teach page's correction (`DATA_DIR/trained_classifier.json`); `head_for`, `base_head`, `Classifier.set_head` (live swap). |
| `training.py`, `teach.py`, `teach_web.py`, `webapp/teach.js` | The Teach page: numpy trainer, labeling, train/apply, backfill. See "Starter classifier and Teach page" below. |
| `recount.py`, `repeats.py` | Recount from stored detections (live-safe batches) and the repeat-detection filter (static false triggers marked `detections.flag = 'repeat'`, kept, not counted). See step 6b. |
| `pipeline.py` | Ingest (queue new/changed files), worker (one photo per commit), incremental visits (merge/split, any order, never across properties: `assign_visit(…, property_id)`), duplicates, retries, `reset_camera`, `move_camera` (regroups both properties, recomputes light), `regroup_property`/`regroup_all`, `relight`. Done. |
| `astro.py`, `weather.py`, `forecast.py` | Sun/moon/clock fixes, Open-Meteo into SQLite per point, the forecast (port of DeerCam `forecast.py`, numpy Newton logistic). `forecast.build(con, s, cameras)` fits one model per animal on the stacked hours of every selected property, then gives each property its own odds from its own weather, sun times, feeder and refills. `rebuild()` is the only network step (`update_weather`); it caches `''` plus one forecast per property; `get()` builds any other selection on first request from cached weather. |
| `service.py` | Poller and worker threads, per-thread connections, wake/forecast signals. Covered by tests. |
| `api.py` | `/api/v1` health, whoami, status, properties (CRUD), forecast/visits/sightings with `cameras=`/`properties=` selections, cameras (PATCH: property, lat/lon; reprocesses only on a real clock/offset change), refills and feeder per property, share keys; web app at `/`. The frozen shapes the mobile app uses (`/whoami`, `/properties`, `/forecast`) are in docs/api.md; don't change them without the PM. Token via `Authorization: Bearer` **or `X-API-Token`** (the latter lets an NPM Access List's Basic auth coexist). |
| `cli.py` | `serve`, `setup-link`, `pair [--rotate]`, `share [list] | create LABEL [--scope] [--property ID] [--camera ID] | revoke ID`, `run-once`, `status` (lists properties and their cameras), `retry`, `recount [--no-requeue]`. Covered by `tests/test_cli.py`. Smoke-tested by hand. Drops to PUID:PGID when run as root (`docker compose exec`). |
| `web.py`, `webapp/` | Browser web app at `/` (replaced `dashboard.html`): a live port of the DeerCam report (today bar, this week, season log + day view, patterns, what moves the odds, bucks vs does, buck and rare-visitor galleries, cameras, how it works) plus Settings (cameras, feeder, logged visits, pairing QR + token rotation, server status and .env values). Cookie sign-in (`/web/api/login`), season stats at `/web/api/season`, thumbnails cached in `data/thumbs/`. Photos are served only under `/web/api`, never `/api/v1`. Checked in headless Chromium against the demo DB. Individual-buck tagging: skipped for now (user's call). |
| `pairing.py` | Token file plus QR payload `{v, kind, url, token, role, fp}`. **User rule (softened 2026-12-20):** plain `http://` still pairs (the app tries https first and asks before using http), but `url_warning` warns in the admin settings, the pairing card, new share keys (`pairing_warning`) and `chforecast pair`/`serve`/`share create`: mildly for a private/local IP literal (parsed with `urlsplit` + `ipaddress`; 10/8, 172.16/12, 192.168/16, 127/8, 169.254/16, ::1, fe80::/10, fc00::/7, `localhost`), strongly otherwise (hostnames, `.local`, public IPs, Tailscale 100.64/10). Only an unset or non-web `PUBLIC_URL` gives no pairing (`url_problem`). |

Tests are in `tests/` (conftest with fake source, detector and classifier; basics, pipeline, API, web, admin,
sharing, properties, pairing, CLI, demo DB). **All pass** (2026-12-20). `uv` isn't installed on this machine, so:

```sh
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/python -m pytest -q
```

Deploy files (reworked 2026-12-20, branch `deploy`): a whole install is `docker-compose.yml` + `.env`.
- `Dockerfile`: python 3.12-slim-bookworm, tesseract, rclone 1.76.1 release binary, PUID/PGID via
  `deploy/entrypoint.sh` + setpriv, healthcheck, OCI labels (source, GPL-3.0-or-later). 674 MB (GAMEPLAN goal was
  300-400 MB, mostly onnxruntime + numpy).
- `docker-compose.yml` (user-facing): image only, `ghcr.io/ilikehamradio/cheaphunter-forecast:${CHF_IMAGE_TAG:-0.1.0}`
  (the exact release version, set by `tools/release.sh`: no surprise upgrades on `docker compose pull`), no `build:`; project `name: cheaphunter-forecast`; `caddy` under `profiles: ["https"]` with its Caddyfile inline
  (top-level `configs:` + `content:`, so **Compose 2.23.1+**; `{$$DOMAIN}` reaches Caddy as `{$DOMAIN}`); a guard in
  Caddy's command refuses an empty DOMAIN (a `:?` interpolation check would break the non-https route, which the old
  file did). Named volumes `cheaphunter-forecast-data`, `cheaphunter-caddy-data`, `cheaphunter-caddy-config`.
  `deploy/Caddyfile` is gone.
- `compose.dev.yml`: adds `build: .` for developers (`docker compose -f docker-compose.yml -f compose.dev.yml up --build`).
- Releases (branch `release`): the version lives in pyproject.toml, `__init__.__version__`, the compose image tag and
  install.sh's `CHF_VERSION`. `tools/release.sh X.Y.Z` sets all four, runs pytest, commits "Release vX.Y.Z" and an
  annotated tag, never pushes (refuses dirty tree, non-semver, existing tag). `tools/check_version.sh [TAG]` checks
  they agree (and match the tag); tested in `tests/test_release_tools.py`.
- `.github/workflows/ci.yml`: version check + pytest on push/PR, and pytest again in python:3.12-slim-bookworm
  (the image's SQLite 3.40; older tables in tests via `tests/oldschema.drop_columns`, never a bare DROP COLUMN). `.github/workflows/image.yml`: on `v*` tags or
  manual dispatch on a tag: `version` (tag vs files) and ci, then `publish` (buildx multi-arch amd64/arm64 to
  ghcr.io, tags X.Y.Z, X.Y, X, latest), then `release` (gh release create, generated notes, assets install.sh,
  docker-compose.yml and env.example, because asset names can't start with a dot; pre-releases not "latest").
  publish and release are guarded by `github.event.repository.private == false`: **nothing is published while the
  repo is private**, and release needs publish, so a release never points at a missing image.
- `deploy/install.sh`: no git. One-liner: `curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash`.
  Detects Docker/Compose (version, v1, Podman, snap, Desktop, rootless, daemon down,
  socket permission), busy ports (offers the own-proxy route when 80/443 are taken), existing install/volumes/
  containers; asks before every system change; downloads only docker-compose.yml + .env.example (asset
  `env.example`, falls back to `.env.example` for git-tree bases) from its own release, `v$CHF_VERSION` (overridable
  with `CHF_REF`); `docker compose pull` (no local build: exits with a message if no image) + `up -d`;
  `chforecast pair`. Re-running the latest installer = update to the latest release (keeps .env and volumes;
  `CHF_IMAGE_TAG` in .env still pins).
  Non-interactive mode via env vars, fail-safe. Test hooks: `CHF_RAW_BASE`, `CHF_REF`, `INSTALL_DIR`, `CHF_TTY`,
  `CHF_SKIP_PULL`, `CHF_OS_RELEASE`, `COMPOSE_PROJECT_NAME`. Reference in docs/setup-guide.md.

Tested on this machine (Docker 29.10, compose plugin v5.8.1 installed user-locally in ~/.docker/cli-plugins):
`docker compose config` (plain and https profile), the stack healthy on demo data in throwaway volumes,
`chforecast pair` via exec, Caddy's rendered Caddyfile + `caddy adapt` with a dummy domain, and full HTTPS through
Caddy with `DOMAIN=localhost` (internal CA, no ACME, loopback ports); the installer end to end against a local HTTP
server (fresh non-interactive, fresh interactive with https, update, and ~25 detection/fail-safe branches with PATH
shims). **Not tested:** a real `docker compose pull` (no image published), the get.docker.com and apt/dnf install
branches (only up to their prompts), a real VM, a real Let's Encrypt certificate, buildx multi-arch, the workflows
on GitHub (actionlint only), the release job and real release-asset downloads (the release flow was tested with
tools/release.sh in a throwaway clone and the installer against a local server laid out like release assets:
fresh v0.1.0, pinned and unpinned update via a v0.2.0 installer, git-tree fallback, missing release).

Scale data: `tools/scale_db.py <dir> --photos 300000` (30 made-up cameras, messy: late SD dumps, motion-only and
sparse cameras, missing locations) and `tools/bench.py <dir>` (timings and peak memory of each server step).

Dev data: `tools/demo_db.py <dir> --fake` builds a made-up database with three properties and five cameras
(tiny solid-color JPEGs under `<dir>/photos`, made-up weather, no network, no archive): the quickest way to see the
multi-property web UI. `tools/demo_db.py <dir>` builds a forecast.db from the DeerCam archive (`--archive /path/to/DeerCamArchive`, read
only): all 18,840 photos with detections, 20,886 sightings, the weather cache and the feeder config, plus a
made-up weather forecast. It reproduces DeerCam's **858 visits exactly** and the report's season table. Serve it with
`PHOTO_SOURCE=local:/path/to/DeerCamArchive` to see real photos; nothing gets requeued (sizes match).

The forecast now applies DeerCam's automatic-feeder rule (from the feeder's `since` date it uses the average "fed"
effect instead of counting days since the last person). Without it every future hour was "much worse". Saving the
feeder in the API now triggers a forecast rebuild.

Admin panel (2026-12-20): `settings_store.py` keeps web-app settings in the `settings` table, overriding `.env`
(which only gives starting values; `DELETE /web/api/admin/settings/{key}` resets one, API only: the web app has no button for it since the wizard sets things up). `Service.update_settings()` applies them live: a new
source is opened and polled at once, a visit-gap change regroups every visit, LAT/LON changes clear cached weather
and rebuild the forecast (weather is cached per point, so a LAT/LON change only recomputes light for cameras on
properties without their own location). Models and the admin token stay `.env`-only (TZ is editable since first-run setup). `connect.py` connects cloud storage from
the browser: `rclone config create … config_is_local=true` waits on 127.0.0.1:53682 on the server, the user opens
the provider URL, and pastes back the localhost address their browser lands on, which the server passes on to rclone.
rclone runs with a PATH holding only itself (it can never open a browser). Tokens never leave `data/rclone/rclone.conf`
(0600). `admin_web.py` holds the `/web/api/admin/*` routes (admin token only). The actual provider sign-in hasn't
been tried end to end: by the user's rule, no real accounts are used in testing.
Password and key sources (2026-12-20): `providers.py` has the form specs and checks for Nextcloud, ownCloud, WebDAV,
Seafile, SFTP, FTP/FTPS, SMB, S3 (custom endpoints) and B2; "Other" takes a pasted rclone section, checked against
`rclone config providers` (no `local`/`alias`/wrappers by path, no `ssh`/`*_command` options). `Rclone.add` runs
`config create --non-interactive --obscure`, then lists the first folder as the connection test and removes the
remote if that fails. SFTP: `hostkey.py` reads the host key (handshake start only, stdlib), the user confirms the
fingerprint, it goes in `data/rclone/ssh/<name>.known_hosts` (+ `<name>.key`), referenced as `${RCLONE_CONFIG_DIR}/ssh/...`
and backed up. Plain FTP/http needs `plain_ok` after a LAN/public-scaled warning. Source-route validation errors are
400 without the input (`admin_web.validation_handler`). Tests: `test_sources_providers.py` (fake rclone, exact command
lines), `test_sources_live.py` (`rclone serve` WebDAV/SFTP/FTP/S3 on 127.0.0.1; CI installs the Dockerfile's rclone),
`tools/test_sources_docker.sh` (Samba, SeaweedFS S3, pure-ftpd FTPS containers). Seafile is covered by mocks only.

Strict photo sources (2026-12-21): only services where the user can give limited, cancelable access, plus own
hardware: SFTP, SMB, WebDAV, Nextcloud/ownCloud (app password, or share link: `sharelink.py` now reads only
Nextcloud/ownCloud links), S3/B2 (read-only bucket key), Google Drive (`drive.readonly`) and OneDrive (read-only
`access_scopes`). Removed: Dropbox, Seafile, FTP/FTPS, the generated forms (`catalog.py`), the question-and-answer
setup and the Expert pasted section. `connect.problem()` marks any other saved connection (or a Drive/OneDrive
with broader scopes, or one with `ssh`/`*_command`): the service pauses it (`PausedSource` with the reason), the
routes refuse to pick, list or test it, and DELETE removes it even while it's the source. Tests:
`test_sources_strict.py`. The notes below describe the earlier, wider list.

Multiple properties (2026-12-20, merged): schema v2, `places.py`, selections in the forecast, visits, sightings
and season stats, per-property feeders and refills, property limits on share keys. Web app: a selection picker in
the header (All properties / a property / a camera / Custom checkbox tree; remembered in localStorage; shown from two cameras
up, hidden with one; a single property gets "All cameras" plus each camera, without the property level), week-grid tabs per property and best sits naming
their property when a selection spans several, and in Settings a Properties card, property and lat/lon on cameras,
property selects on Feeder and Visits, property limits on share keys. `/web/api/season` adds `week` and `feeders`
(each selected property's coming week and feeder) for the tabs. Checked with jsdom against `demo_db.py --fake`.
Known limits: `forecast.get` builds an uncached selection in the request thread (fast for a few cameras, untested at
scale); `/visits` with a camera-limited selection keeps only visits seen entirely by selected cameras (on purpose).

First-run setup and port 80 (2026-12-20, branch `first-run`): zero env vars needed. `firstrun.py` (claim state,
setup code, lockout, home-network detection), `setup_web.py` (routes), `webapp/setup.js` (the wizard). A new server
is unclaimed (no API_TOKEN, no api_token file, no `setup_claimed` meta, no data rows) and `api.SetupGate` answers
only `/setup`, `/web/api/setup/{status,claim}`, `/api/v1/health` and `/static/*` (503 `setup_required` otherwise).
Claim by the code (`<base>/setup?code=XXX-XXX-XXX`, Crockford base32, 45 bits, in `/data/setup_code` 0600, printed
by `serve` and `chforecast setup-link`), from a private address (see `lan_verdict`: Docker gateways never count,
proxied requests need X-Forwarded-For from TRUSTED_PROXIES and every reported client home, hops without XFF don't
count, CGNAT doesn't), or `chforecast pair --rotate`. Poller and worker start only after the claim. Proxy headers
are now read inside the app (`PeerRecorder` -> uvicorn's `ProxyHeadersMiddleware`), `TRUSTED_PROXIES` defaults to
the private ranges. `tz` is an editable setting (DB wins over env like the others; a change drops weather,
relights, reprocesses always_dst/always_std cameras). The container listens on 80 (`LISTEN_PORT`), compose publishes
`${HTTP_PORT:-80}` (8080 when DOMAIN is set), `sysctls` lets uid 1000 bind it; `.env` is optional
(`required: false`, Compose 2.24). `tests/conftest.api_routes` walks included routers: newer FastAPI keeps them as
one lazy entry, so the share-key route test had silently skipped every /web/api route.

## Starter classifier and Teach page (2026-12-20, branch `zero-shot-training`)

**Starter (zero-shot).** `src/chforecast/starter_classifier.json` (about 90 KB, in the repo and the image) is a linear head
in the usual `classifier.json` format: `coef = 100 (BioCLIP's logit scale) x mean text embedding` of each class's
prompts (`tools/export/starter_prompts.json`, BioCLIP taxonomic + common-name style, four camera-trap templates),
intercept 0. Built by `export_models.py starter` from the same BioCLIP weights as the embedder; nothing from any
photo or label is in it. 16 species classes plus placeholder buck/doe/fawn rows (copies of deer, intercept -3):
zero-shot buck/doe failed (flat prompts 46%, deer + antler/sex split directions 13-38% on buck/doe crops, worse
than guessing), so the starter is **collapsed to "deer"** and the rows exist only for training to move. Domestic
dog and cat were dropped (zero-shot they took most coyotes and foxes); elk, bear, skunk, armadillo, bobcat stay for
other regions even though they cost accuracy here.

Checked on the step-6 archive (one location; re-embedded 54,224 crops from the read-only mirror with the server's
own preprocessing, reproducing the stored private-classifier labels 100%). Crop level, 5,178 boxes matched safely
to the private DeerCam label CSVs, split by odd/even day (prompts tuned on one half, reported on the other):

| crops, held-out half | starter | private classifier (trained on these labels) |
|---|---|---|
| species (deer merged) | 0.769 | 0.964 |
| deer vs not deer | 0.962 | 0.991 |
| buck vs doe | none (collapsed) | 0.807 |
| per class (starter) | deer/buck/doe -> deer 0.89-0.99, hog 0.88, bird 0.83, turkey 0.62, raccoon 0.62, coyote 0.54, opossum 0.36, fox 0.17, "other" 0 | |

Whole archive through validate_archive (MIN_ANIMAL_CONF 0.6, containment 0.9, repeat filter, visit gap 10):

| | starter | private | DeerCam |
|---|---|---|---|
| photo precision / recall vs DeerCam | 0.957 / 0.999 | 0.962 / 1.000 | |
| same main label / same deer yes-no | 0.506 / 0.966 | 0.905 / 0.994 | |
| visits | 934 | 919 | 841 |
| all deer visits/days | 481/84 | 451/82 | 434/79 |
| buck, doe visits/days | 0 (collapsed) | 252/65, 316/72 | 232/61, 301/70 |
| deer forecast: hourly corr / top windows overlap vs DeerCam | 0.919 / 0.8 | 0.908 / 0.8 | |

Weak spots: night raccoons become skunk/armadillo/hog/bear (bear 118 "visits" here, a place without bears); a
reject-to-"other" intercept didn't help. Generalization: one location, one camera model, mostly IR nights; the
prompts are generic, but expect different errors elsewhere.

**Teach page.** Admin-only `/web/api/teach/*` (share keys 403, tested). `teach.candidates`: unlabeled counted boxes
with an embedding, deer first (P(deer group) >= 0.5), least sure buck/doe margin first in 0.1 steps with a fixed
shuffle by box id (so before training it's a spread-out sample, not the newest burst), one per camera-hour per
page. Labels: buck, doe, fawn, deer (can't tell), notdeer (set label: any non-deer animal), none, skip, or any
species of the head. `training.py`: multinomial logistic regression in numpy (L-BFGS), C=4, sqrt class weights,
with the base head's logits as a fixed offset (only the correction dW, db is learned and penalized) and 2,000
sampled stored embeddings as **anchors** that keep the base's species-level distribution (deer group vs the rest),
weight 0.5 x the labels'. Without anchors, deer-only labels turned half of all non-deer into deer (deer vs not
0.95 -> 0.41-0.50 on the archive). Held-out estimate: 20% of labels, split by photo. The correction is saved in
`DATA_DIR/trained_classifier.json` (in `chforecast backup`, `backup.FILES`), applied at load and live
(`set_head`), "Revert to the starter" deletes it.

**Storage.** Schema 4: `embeddings(det_id, vec float16 BLOB)` written by the worker for every classified animal
box (1 KB per box: about 50 MB for the 54k-box archive), so relabeling after training needs no models
(`teach.reclassify`, 1,000 boxes per BEGIN IMMEDIATE, only changed rows; then `teach.recount_photos` on the photos
that changed). `user_labels` keeps a copy of the embedding, so labels survive a reprocessed photo. Boxes stored
before v4 (or labeled "animal" before the embedder was installed) are backfilled by the worker when the queue is
empty: 20 photos at a time, stored boxes only (no detector), unreadable photos skipped until restart.

**How many taps** (the real teach.py code on an in-memory copy of the archive, the page order as shown, taps from
the matched private labels, unmatched crops skipped; buck vs doe on all other matched buck/doe crops):

| taps | labels (buck/doe/deer/other) | buck vs doe (pairwise / top label) | deer vs not | buck visits/days | doe visits/days | buck forecast windows overlap |
|---|---|---|---|---|---|---|
| 0 (starter) | | 0.42 / 0 | 0.958 | 0 | 0 | n/a |
| 50 | 17/10/14/9 | 0.72 / 0.54 | 0.92 | 305/69 | 252/63 | 1.0 |
| 100 | 35/22/23/20 | 0.74 / 0.60 | 0.93 | 288/68 | 301/68 | 1.0 |
| 200 | 71/53/45/30 | 0.71 / 0.61 | 0.95 | 302/67 | 340/72 | 0.8 |
| 400 | 104/125/97/71 | 0.76 / 0.67 | 0.96 | 274/61 | 348/70 | 1.0 |

Random deer-only labels (3 seeds) for comparison, pairwise buck vs doe: 50: 0.69, 100: 0.76, 200: 0.79, 400: 0.82,
800: 0.85 (C=16 adds 1-2 points; kept at 4 to mirror the export recipe). The private classifier (about 3,000 deer
labels) gets 0.89 pairwise. The UI says "train when you have at least 30 bucks and 30 does" (`RECOMMEND_PER_CLASS`).

Screenshots `docs/images/web-teach-*.webp` come from `tools/screenshots/teach.sh` (made-up cartoon crops and
embeddings, `teach_demo.py`).

## BioCLIP 2 (2026-12-24, branch `feat/bioclip2`)

- **Model:** `embedder-bioclip2.onnx` (BioCLIP 2, ViT-L/14, 768-d, MIT; HF `imageomics/bioclip-2` pinned), int8
  weights (ORT dynamic quantization, MatMul/Gemm, per channel), 309 MB, release `models-v2`. `models_manifest.json`
  names each file's own `release` (`megadetector.onnx` stays `models-v1`); `embedder.onnx` is no longer downloaded
  but still used when it's the only embedder. Registry: `models.EMBEDDERS` (dim, starter, `lookalike_sim` 0.995 for
  BioCLIP 2 / 0.92 for BioCLIP, `train_c` 16 / 4). An int8 model embeds one crop per run (`Classifier.int8`).
- **int8 against fp32** (1,754 labeled archive crops, 9 kinds): zero-shot species 90.6% vs 91.6%, trained species
  95.7% vs 95.6%, buck/doe 84.9% vs 85.4%, 0.12 vs 0.33 s/crop (8 threads). BioCLIP 1: 83.1%, 94.0%, 83.4%, 0.08 s.
- **Switch** (`switch.py`, schema 17): `ensure()` on start and on model reload. The `embeddings` table holds only the
  embedder in use; the other one's vectors go to `embeddings_stash` / `label_vec_stash`, and its Teach correction to
  `trained_classifier.<id>.json`, so going back restores them. It then starts the re-check in embed mode.
- **Re-check** (`recheck.py`, `recheck_web.py`, `/api/v1/recheck*`): phases `owner` (re-embed the owner's labeled
  boxes, then retrain with C=16) and `below` (boxes under `RECHECK_BELOW`, default 0.6, plus unlabeled ones up to
  the switch's cutoff det_id). Batched (10 photos a step), behind new photos, resumable, Pause/Resume (meta
  `recheck_paused`, survives restarts). Old labels in `label_history` under job `recheck:<id>`; Undo per job; user
  labels (`label_source='user'`) are never touched. Web: Detection models card. App: Server screen, Animal model.

## Next steps, in order

1. ~~Get the tests green.~~ Done: the two failures were test bugs (sun-time bound, visit-gap times).
2. ~~**Deploy files**~~ Done, see above. Still to do: once the repo is public, cut v0.1.0 (`tools/release.sh 0.1.0`, then `git push --atomic origin master v0.1.0`; docs/setup-guide.md "Releasing"), and test the installer on a real VM.
3. ~~**docs/reverse-proxy.md:**~~ Done. NPM step by step (content drafted in GAMEPLAN), plus Traefik, Caddy, nginx/SWAG,
   Cloudflare Tunnel, Tailscale, and a troubleshooting table. Include the NPM answer below.
4. ~~**docs/sources.md:**~~ Done (Dropbox App Folder needs rclone's write scopes enabled; truly read-only needs our own client). rclone setup per provider (Dropbox App Folder first), headless OAuth flow.
5. ~~**Model export**~~ Done (branch `onnx-export`): `tools/export/` exports MegaDetector v6 `MDV6-apa-rtdetr-c`
   (Apache-2.0, no Ultralytics) and BioCLIP to ONNX and trains the probe (held-out 84.5% exact, 94.1% species).
   `verify_models.py` checks them against PyTorch and the archive. RT-DETR scores run higher than MDv5a's and it
   finds more small animals; `MIN_ANIMAL_CONF` is now 0.6 (step 6).
6. ~~**Validate against the real archive**~~ Done (2026-12-20): `tools/validate_archive.py` (`prepare`, `run`,
   `compare [--sweep]`, `sheets`) ran the real pipeline over all 18,840 archive photos and compared with DeerCam.
   Photo-level animal/no-animal agreement 96%, recall 99.9%; the extra detections are mostly real small animals
   MDv5a missed plus some static false triggers. Season: 936 visits vs 858, All deer 452/82 vs 434/79, Buck 251/65
   vs 232/61, Doe 316/72 vs 301/70; forecast top windows match for deer, doe, buck. `MIN_ANIMAL_CONF` 0.4 -> 0.6;
   nested-box suppression (`models.suppress_contained`, applied in `pipeline.counted`); damaged JPEGs are read as
   far as they go.
6b. ~~**Detection follow-ups**~~ Done (2026-12-20, schema 3): counting always works from the stored boxes
   (`pipeline.labeled_from_rows`), so `recount.py` (`chforecast recount`, Settings > Recount now, automatic after a
   `MIN_ANIMAL_CONF`/`REPEAT_FILTER` change and once after an upgrade via meta `count_rules`) re-derives sightings
   and visits without the models, in short `BEGIN IMMEDIATE` batches; photos with never-classified boxes at the new
   threshold (or old "none" boxes without a runner-up) are requeued. `repeats.py`: a box is a static false trigger
   when the camera's other photos within 72 h (same IR mode, outside its own burst) number 10+, half or more have a
   box on that spot (IoU 0.5, any stored score) and they span 3+ days; conf >= 0.9 never marked. Near-identical-box
   rules (MegaDetector RDE style) were tried first and mostly caught deer feeding at the feeder. `models.counted_label`:
   "none" gives way to the stored runner-up (`detections.alt_label`) when detector conf >= 0.8 and P(none) < 0.5.
   Archive: visits 936 -> 919, All deer 452/82 -> 451/82, Buck 251/65 -> 252/65, Doe 316/72 unchanged, photo
   precision 0.960 -> 0.962, recall 0.9994 -> 0.9996.
7. CheapHunter side: the Forecast screen plus QR pairing (React app in the CheapHunter repo).
8. Later: push upload from the CheapHunter app (chunked), a camera clock auto-check (IR switch vs sunrise), more
   camera profiles.
9. Deferred: tell cameras apart from photo data when everything is in one folder (EXIF make/model/serial, or OCR
   of the camera name on the banner; same-model cameras without a serial can't be told apart from EXIF alone).
   `tools/demo_db.py` archive mode works on schema v2 (rerun 2026-12-20: 858 visits, same as DeerCam). It opens the
   archive's DeerCam.db read-only and immutable; the archive is read-only by the user's rule.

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
- The old DeerCam folder (its `DeerCam.db`, `labels/`, `config.json` with a real camera location, and the memory
  note from those sessions) was removed from the repo, and from its history before it goes public. It lives in a
  private folder outside any repo; `reference/` is in `.gitignore` so it can't come back.
- In DeerCamArchive, `update` isn't executable (`chmod +x update`), and its README/STATUS still name an old
  download folder.
