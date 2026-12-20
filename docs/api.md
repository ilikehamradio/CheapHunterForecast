# API

The REST API the CheapHunter app (and anything else you write) uses. Back to the [README](../README.md).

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

**Weather attribution.** The weather in forecast responses (temperature, wind, rain, pressure, clouds) is
[Open-Meteo](https://open-meteo.com/) data under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). A
client that shows it must credit it next to it, e.g. "Weather data by Open-Meteo.com" with a link. See
[data-sources.md](data-sources.md#open-meteo-weather).

The pairing QR code holds `{"v": 1, "kind": "cheaphunter-forecast", "url", "token", "role"}`, where `role` is
`admin` or `share`. There's no QR code while `PUBLIC_URL` is unset: a share key made then comes back with `pairing` and `qr_svg` set
to `null` and a `pairing_error` message. With a plain `http://` address the pairing is made, and the response's
`pairing_warning` explains the risk.

## Database

Schema version 2 (properties) is applied on start. An existing version-1 database is migrated in
place: every camera, visit and refill goes to property 1 ("Main property", renamed freely), the single feeder
row becomes property 1's feeder, and the weather cache is dropped and refetched per location on the next forecast
rebuild (needs network access and `WEATHER_ENABLED`).

The CheapHunter API never serves photos. The browser web app's own routes (`/web/api/...`, admin token or its sign-in
cookie only) do, so you can look at your photos on your own server.

