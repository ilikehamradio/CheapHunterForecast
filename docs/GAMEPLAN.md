# DeerCam → CheapHunter forecast: loose game plan

> **Historical: don't follow this page.** It's the first plan, written before the server was built, and much of it
> changed (the service name, ports, settings and setup). For installing, settings and the API, see the
> [README](../README.md), the [setup guide](setup-guide.md) and the [API](api.md). Kept only as a record of the
> early decisions.

*Speculative plan, written 2026-12-20. Not legal advice.*

## Goal

Make a private trail-camera pipeline something any hunter can use: they put trail cam photos in a folder, set their
location and an optional feeding schedule, and get a hunting forecast as a screen in CheapHunter.

## Decisions so far

- **Self-hosted only. No hosted service.** It isn't a money-maker, and you want no liability. You publish
  open-source software, and each user runs it on their own hardware, so you never hold anyone's photos or data.
- **SQLite is the store.** Done 2026-12-20: `update` writes `DeerCam.db`, the old CSVs are deleted, and
  `bash update export-csv` rebuilds them when needed. Each install has one user, so SQLite fits.
- **Forecast only.** No live "deer at the feeder now" alerts, because several states restrict real-time camera use.

## Legal summary (first pass): low risk overall

| Issue | Plan |
|---|---|
| Your liability | GPL-3.0-or-later (the same as CheapHunter), with its "as is, no warranty" sections 15 and 16. Run nothing hosted. |
| Bundled licenses | Use the Apache-2.0 MegaDetector v6 (RT-DETR) weights and code, not Ultralytics (AGPL). Credits are in the README ("Credits"); model licenses and attributions in tools/export/README.md; outside services in docs/data-sources.md. |
| Weather (Open-Meteo) | Each install fetches weather for its owner, which counts as personal, non-commercial use. Credit Open-Meteo. |
| Cloud access | Users sign in to their own cloud with rclone. You hold no Google sign-in scope, so no paid security audit. |
| Server exposure | No open ports by default. Tailscale or Cloudflare Tunnel, plus an API token. |
| Baiting and camera laws | State notice in the docs and the app. Present feeding as optional. |
| Shared Dropbox/Google app registration | You become the registered developer: follow Dropbox's developer terms and Google's API user data policy, and publish a short privacy policy ("runs on your server; we receive nothing"). Tokens and data never reach you. |
| Install script | It runs with root access. Done: each release's installer pins that release's files and image version, and asks before every change. Future work, not done yet: signed releases and published checksums. |
| Cellular camera ingest | Real-time camera laws apply. Forecast only, plus the state notice. |
| Claude labeling | Off by default. Users bring their own API key. The local classifier is the default. |
| People in photos | Processing happens on the user's server. Blur or skip "person" detections. No face recognition. |

If this ever becomes a hosted service, the risk goes to **medium**: photos on your servers, data shared across
users, a commercial weather license, and Google's restricted-scope audit. That would need a lawyer first.

## Architecture

```
User's cloud folder (Dropbox / Drive / OneDrive / Filen / SMB / local)
        │  rclone, polled every 5 minutes
        ▼
┌──────────── deercam container ─────────────┐
│ poller → queue (SQLite table) → worker      │
│   download → EXIF/OCR/clock fix → detect    │
│   → classify → upsert visits/sightings      │
│   → drop the local copy (or keep a cache)   │
│ hourly: weather fetch + forecast recompute  │
│ API (FastAPI) + web dashboard (the report)  │
│ SQLite in WAL mode on a mounted volume      │
└─────────────────────────────────────────────┘
        │  Tailscale / Cloudflare Tunnel + token
        ▼
CheapHunter app → "Forecast" screen
```

- **Polling:** `rclone lsjson` lists the folder and compares it with the files already processed (path, size,
  modified time, with a hash as backup). New files go into a queue table.
- **Worker:** processes one photo at a time and commits after each, so it survives reboots and a big card drains in
  the background.
- **Up-to-date answers:** WAL mode lets the API read while the worker writes, so every request gets the latest
  committed data. Responses include `data_as_of`, `forecast_built_at` and `queue.pending`.
- **Required change:** the current build regenerates everything and swaps the file in. Visit grouping has to become
  incremental: a new photo extends an open visit or starts a new one.

## API (versioned)

- `GET /api/v1/status`: version, data_as_of, queue size, camera health (last photo, clock offset)
- `GET /api/v1/forecast?days=7`: hourly grid, hot/cold score, the "why" for each window
- `GET /api/v1/visits`, `GET /api/v1/sightings?from=&to=&camera=`
- `GET /api/v1/cameras`, `POST /api/v1/refills`, `PUT /api/v1/feeder`
- `GET /api/v1/photos/{id}/thumb`: the best shot of a visit, served from the user's own server

## Main deployment: a cheap cloud VM and one command

The user rents a cheap Linux VM and runs one command from the GitHub repo (not created yet):

`curl -fsSL https://<repo>/install.sh | bash`

1. Installs Docker and pulls the image.
2. Sets up a systemd service (restarts on its own, better than cron). It checks every 5 minutes, or reacts almost
   instantly where the provider offers change notifications (Dropbox can push changes to listeners; Google Drive
   has a changes feed).
3. **HTTPS with no domain:** Caddy plus an sslip.io hostname (e.g. `203-0-113-5.sslip.io`) gets a real Let's
   Encrypt certificate automatically. Fallback: a self-signed certificate whose fingerprint goes in the pairing QR
   code, so CheapHunter trusts only that server. (Check Let's Encrypt's rate limits on sslip.io.)
4. **Prints a QR code in the terminal** (`qrencode`) with the URL, API token and certificate fingerprint. The user
   scans it in CheapHunter. The plain text is shown too, for entering by hand.
5. Walks through connecting the photo source (next section).

A "read the script first" option exists (download it, read it, then `sudo bash install.sh`). Publishing checksums
and signing releases is future work, not done yet.

**Speed on a cheap VM: slow is fine, because nobody waits on it.**
- Hetzner CX22 (2 vCPU, 4 GB, ~$4–6/month) with MegaDetector on ONNX CPU: about 1–3 seconds per photo with v5,
  several times faster with v6's compact models. A 500-photo card takes 10–25 minutes. A season is ~2–5
  CPU-hours a month.
- The worker drains the backlog in the background, and the API answers with the latest data and the queue size.
- Speed-ups: a motion check that drops empty frames before detection, a compact v6 model, downscaling, Claude off.
- Minimum 2 GB RAM. 1 GB will struggle to load the model.
- Oracle Cloud Always Free (4 ARM cores, 24 GB, $0) works, but capacity is hard to get and Oracle reclaims idle
  free VMs, which matters for an install that sits idle out of season. Hetzner is the dependable default.
- Off-season: snapshot the VM and delete it February to August, then restore it in the fall.

## Photo sources: read-only without a public link

| Source | How read-only works | Trouble | Verdict |
|---|---|---|---|
| **Dropbox** | An app with the **App Folder** permission and read-only access to file contents; it sees only `/Apps/DeerCam/` | One project-registered app; its key can ship in the code (PKCE sign-in needs no secret). Limited to 500 users until Dropbox approves it for production. | **Best option, start here** |
| **Google Drive** | `drive.file` scope with a folder picker, or `drive.readonly` | `drive.readonly` is restricted: without paid verification, users see an "unverified app" warning and it's capped at 100 users. Test whether `drive.file` plus a picked folder covers photos added later. Fallback (each user creates an OAuth client) is painful. | Works, but test first |
| **OneDrive** | Microsoft Graph with read-only file access, or a "specific people" share read through Graph | Easier app registration than Google | Good second option |
| **B2 / R2 / S3** | A key that can only read one bucket | Not mainstream for hunters | For techie users |
| **Filen** | rclone's Filen backend | No OAuth; needs the account login or an API key; may have no read-only mode | Advanced users only |
| **Public link** | Anyone with the link | Can leak and be forwarded (Dropbox Plus can add a password and expiry) | Fallback, with a warning |

**Signing in from a VM with no browser:** setup prints a sign-in URL. The user opens it on their phone, approves
read-only access, and pastes back the code or the URL the browser lands on (the same method rclone uses). Tokens
stay on the user's VM only. The project's registered app is just a name on the consent screen.

**Push options, with no cloud storage at all:**
- **Upload from CheapHunter:** card reader into the phone, tap "Upload card", and photos go straight to the user's
  own VM. Uploading is light work for a phone; the VM does the heavy processing.
- **Cellular cameras** that can send photos by email or FTP: the VM receives them. Forecast only, because of state
  real-time camera laws.
- **WebDAV or Syncthing** for desktop users.

**Plan:** offer two first-class paths, **Dropbox App Folder (pull)** and **upload from CheapHunter (push)**. Add
OneDrive and S3 next, and Google Drive once its scope behavior is tested.

## Other install options

- **Image:** MegaDetector on ONNX Runtime (CPU), for an image of about 300–400 MB instead of ~2 GB of PyTorch.
  Built for both amd64 and arm64.
- **Runs on:** a home PC; a NAS (Unraid, TrueNAS, Synology); a Raspberry Pi 5 (about 5–10 seconds a photo, so
  roughly an hour per 500-photo card); or a $5–7 VPS (Hetzner or DigitalOcean, 2 vCPU).
- **Install options:** `docker compose up`, a cloud-init script to paste when creating a VPS, Unraid and TrueNAS app
  templates, and maybe a DigitalOcean Marketplace listing. Avoid Railway and Render (CPU and storage get expensive).
- **First-run setup page:** connect the cloud folder through rclone's sign-in, drop a pin, set one
  folder per camera (the folder name is the camera name), and add feeder times. It ends with a **QR code**
  (server URL + token) that CheapHunter scans to pair.
- **Updates:** the dashboard says when a new version is out. No auto-update by default.

## Docker Compose for self-hosters

A `docker-compose.yml` in the repo is the **single source of truth**: the one-command install script just writes
an `.env` file and runs this same compose file. People who already self-host, or simply prefer Docker, use it
directly.

```yaml
services:
  deercam:
    image: ghcr.io/<org>/deercam:1          # pinned major version; multi-arch (amd64 + arm64)
    restart: unless-stopped
    env_file: .env
    ports:
      - "8080:8080"                        # API + dashboard + setup page (plain HTTP)
    volumes:
      - forecast-data:/data                # named volume: SQLite db, rclone config, thumbnails, logs
      - /path/to/photos:/photos:ro         # optional: a local or NAS folder as the photo source, read-only
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:8080/api/v1/health"]
      interval: 1m

  caddy:                                   # built-in HTTPS, only for people WITHOUT their own proxy
    image: caddy:2
    profiles: ["https"]                    # off unless started with: docker compose --profile https up -d
    restart: unless-stopped
    ports: ["80:80", "443:443"]
    volumes: ["./Caddyfile:/etc/caddy/Caddyfile", "caddy-data:/data"]
```

**`.env` settings as first planned** (the real list is in the README's settings table):
- `PUBLIC_URL`: the address CheapHunter will use, e.g. `https://deercam.example.com`. **Required behind a proxy**:
  the pairing QR code and links are built from it, not from what the container sees.
- `TRUSTED_PROXIES`: proxy IPs or subnets, e.g. `172.16.0.0/12`. The app trusts `X-Forwarded-For` and
  `X-Forwarded-Proto` only from these, so it logs real client IPs and knows the request came in over HTTPS.
- `PUID` / `PGID`: file ownership for the mounted folders (the NAS convention).
- `TZ`, `LAT`/`LON`, `POLL_MINUTES=5`.
- The API token is generated on first start and saved in `/data`. Regenerate it from the dashboard.

**Three ways to run it:**
1. **Already behind a reverse proxy** (Nginx Proxy Manager, Traefik, Caddy, nginx, SWAG): run only `deercam`,
   point the proxy at port 8080, and set `PUBLIC_URL`. Don't start the `https` profile.
2. **Fresh VM, no proxy:** `docker compose --profile https up -d`. Caddy handles certificates (sslip.io hostname or
   your domain).
3. **No public exposure:** don't publish any port to the internet. Reach it over Tailscale (add the Tailscale
   sidecar service) or the LAN, with `PUBLIC_URL` set to the Tailscale name.

## Behind a reverse proxy: instructions to ship (docs/reverse-proxy.md)

**Requirements for any proxy:**
- **HTTPS at the proxy.** The container speaks plain HTTP. Never expose port 8080 to the internet directly. Bind it
  to the proxy's Docker network, or to `127.0.0.1:8080`.
- **Pass the forwarding headers:** `Host`, `X-Forwarded-For`, `X-Forwarded-Proto`. Set `TRUSTED_PROXIES` to match.
- **Big uploads:** a phone pushing a whole card sends large requests. Raise the proxy's body-size limit
  (nginx default is 1 MB) and its timeouts. The app also uploads in chunks (e.g. 8 MB per request), so moderate
  limits are enough.
- **WebSockets on**, if the dashboard uses them for live progress (off is fine for the API itself).
- **Single sign-on (Authelia, Authentik):** protect the dashboard if you like, but **bypass `/api/`**. The
  CheapHunter app authenticates with its own bearer token and can't complete an SSO login page.
- **Subpath vs subdomain:** use a subdomain (`deercam.example.com`). Subpaths (`/deercam`) are supported only with
  `BASE_PATH=/deercam` set.

**Nginx Proxy Manager (step by step):**
1. Put NPM and DeerCam on the same Docker network (add an external `networks:` entry to the compose file), so you
   can forward to `deercam:8080` and drop the `ports:` line entirely.
2. **Proxy Hosts → Add Proxy Host.** Domain: `deercam.example.com`. Scheme `http`, forward hostname `deercam`
   (or the host IP), port `8080`. Turn on **Websockets Support** and **Block Common Exploits**.
3. **SSL tab:** request a Let's Encrypt certificate, and turn on **Force SSL** and **HTTP/2**.
4. **Advanced tab**, custom nginx configuration:
   ```nginx
   client_max_body_size 64m;
   proxy_read_timeout 300s;
   proxy_send_timeout 300s;
   proxy_request_buffering off;
   ```
5. In `.env`: `PUBLIC_URL=https://deercam.example.com` and `TRUSTED_PROXIES` set to the Docker network's subnet.
   Restart the container.
6. Check: `https://deercam.example.com/api/v1/health` returns OK. Then open the dashboard and scan the pairing QR
   code with CheapHunter.
7. If you use an NPM **Access List**, don't apply it to this host (it would block the app), or allow `/api/`
   through.

**Also ship short snippets for:**
- **Traefik:** labels on the `deercam` service (router rule, `websecure` entrypoint, certresolver, `loadbalancer.server.port=8080`).
- **Caddy:** `deercam.example.com { reverse_proxy deercam:8080 }` (Caddy passes the headers itself; set
  `request_body max_size` if needed).
- **Plain nginx / SWAG:** a `server` block with `proxy_pass http://deercam:8080`, the forwarding headers and the
  same limits as the NPM Advanced tab.
- **Cloudflare Tunnel:** the free plan caps each request at 100 MB, which chunked upload stays under. Don't let
  Cloudflare cache `/api/`.
- **Tailscale only:** nothing to configure. Set `PUBLIC_URL` to the machine's `https://<name>.<tailnet>.ts.net`
  address (with `tailscale serve` for HTTPS).

**Troubleshooting table in the docs:**
| Symptom | Likely cause |
|---|---|
| QR code or links point to `http://localhost:8080` | `PUBLIC_URL` not set |
| App says "connection not secure" or links go to `http://` | `X-Forwarded-Proto` not passed, or the proxy isn't in `TRUSTED_PROXIES` |
| Card upload fails partway (413) | Proxy body-size limit too small |
| Upload times out on slow connections | Proxy timeouts too short |
| App gets a login page instead of data | SSO or an Access List in front of `/api/` |
| 502 Bad Gateway | Proxy and container not on the same Docker network, or the wrong host or port |

## Handling messy data automatically

- **Camera clocks:** find the offset from when the camera switches between IR and color, compared with the real
  sunrise (verified by hand in Dec 2026). Fix the timestamps and tell the user.
- **Temperature stamps:** OCR templates for the 5–6 biggest camera brands. Fall back to weather-model temperature.
- **Bursts:** the existing visit grouping (photos less than 10 minutes apart are one visit).
- **Empty frames:** a cheap motion check before MegaDetector, and a hash check so the same photo is never
  processed twice.

## Detection and labeling

- MegaDetector finds the animal box, a local buck/doe classifier labels it, and Claude (optional, the user's own
  key) checks only low-confidence crops.
- Train the first classifier on the ~20,900 labeled sightings in this archive. It's biased toward one property,
  so it needs data from other cameras later. User corrections in the app become new training data.
- Later: recognizing individual bucks (`bucks.json`) as an advanced feature.

## Forecast

- **No pooled data across users** (that would need a hosted service). Instead, ship a **regional baseline model**
  in the image (rut timing by region, effects of pressure, temperature, moon and weekend hunting pressure). Each
  install fits only its own offsets on top. A new user gets a reasonable forecast on day one.
- Show forecast accuracy per site: top windows compared with random times.
- Lesson from the Dec 2026 backtest: a few weeks of one camera's data can't support many fitted terms. Keep the
  personal layer small.

## Phases

**Phase 0: you (low risk, can start any time)**
1. Make visit and sighting updates incremental in `deercam.py`, with SQLite in WAL mode. Everything else
   depends on this.
2. Poller: rclone listing and a queue table, with the existing photo folder as the source.
3. API layer (FastAPI) serving the database and the existing report.
4. MegaDetector converted to ONNX. Dockerfile and compose file.
5. CheapHunter Forecast screen with QR pairing.

**Phase 1: 5–10 hunter friends**
- Different camera brands (stamp templates), the automatic clock fix, a correction screen.
- Measure how well the classifier works on other cameras.

**Phase 2: public release**
- Publish the repo with its license and credits, NAS templates and the VPS script, state regulation notices, and
  "not supported, as is" wording in the README.

## Open questions

- Which clouds do target users actually use? Dropbox is planned first. Google Drive needs a test: does
  `drive.file` plus a picked folder see photos added later, or does it need the restricted scope?
- Does sslip.io plus Let's Encrypt hold up at scale, or should self-signed with the fingerprint in the QR code be
  the default?
- Which cellular cameras can actually send by email or FTP?
- Which rclone backends work well enough to recommend beyond Dropbox?
- Regional baseline: where does the training data come from beyond this one property (state agency rut data,
  volunteered counts)?
- Default remote access: Tailscale (easiest) or Cloudflare Tunnel (no app on the phone, but needs a domain)?
- License: decided, GPL-3.0-or-later (the same as CheapHunter).
