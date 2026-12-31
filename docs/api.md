# API

The REST API the CheapHunter app (and anything else you write) uses. Back to the [README](../README.md).

The OpenAPI schema is at `GET /api/openapi.json` (admin token only; there is no built-in docs page, since those load
from an outside CDN). A new server answers almost nothing until it's set up: see
[First-run setup](#first-run-setup). A request body is at most 16 MB (413 otherwise, before any sign-in check),
except the routes that stream a file with limits of their own (photo uploads, a backup to restore, a species model,
a database to merge). Errors are `{"detail": "<one line in plain words>"}`: a malformed request is 422 with where
and what (`"days: should be a whole number"`, `"from: that isn't a date: use YYYY-MM-DD, or YYYY-MM-DDTHH:MM"`),
never the value sent; the photo-source and backup routes answer 400 instead. Names and labels (cameras, properties,
share keys) are trimmed and up to 80 characters; a blank one, or only spaces, is 422 (`"name: can't be empty"`). Every route except `/api/v1/health` (and the pages and sign-in routes that say "no token" below) needs `Authorization: Bearer <token>` (or
`X-API-Token: <token>`). Every `GET` route also answers `HEAD` the same way (the same status and headers, no body),
so an uptime monitor can check `/` or `/api/v1/health` with either. The token is one of two kinds:

- **The admin token** can do everything: every route below, the browser web app, pairing and share keys.
- **A share key** (starts with `chs_`) is read-only. It's **Standard** or, for a property's owner, **Privileged**
  ([below](#privileged-share-keys)): the same limits, with more it can be given to read. The admin makes one per person in the web app (Settings >
  Share read-only access), in the CheapHunter app (Share with someone, admin pairing only) or with
  `chforecast share create`, checks what it can read, can change that at any time,
  and can revoke it. A share key never reaches settings, pairing, share-key management, the web app's admin routes or any
  route that changes something. That limit is built in, not a per-key setting: one central allowlist
  (`access.SHARE_ROUTES`) is checked before every route, so a share key gets 403 on anything not in the table
  below as "any key" or under a scope it has (`forecast`, `activity`, `photos`; on a Privileged key also `gallery` and `save`), even a route added later. A key limited to properties or cameras
  that no longer have any camera sees nothing (never every camera). The key is shown once; the server stores
  only its hash. The web page's read-only shared view (the owner's page without Settings, Teach or any button that
  changes something) uses only these same routes, with the key in the header.
- **Photos are off for every share key** unless the owner turns on the opt-in `photos` scope for that one key
  (it needs `activity` too), after the owner has accepted the short photos note once for the server
  (`photos_disclaimer` and `photos_accepted` in `GET /api/v1/share-keys`).
  See [Share keys with photos](#share-keys-with-photos) and the
  [legal review](legal-review-shared-photos.md).
- **Clients show the state-law notes.** Whenever activity is on screen, or a key is given the `activity` scope, a
  client shows the same notice as the web app and the CheapHunter app: *Some states restrict sharing recent game
  sightings or trail-camera data during hunting season. You're responsible for following your state's laws.*
  Forecasts and shooting-light times are estimates, not legal advice ([disclaimers](disclaimers.md)).

| Route | Who | |
|---|---|---|
| `GET /api/v1/whoami` | any key | `{"role": "admin"}` or `{"role": "share", "tier", "key_id", "label", "scopes", "properties", "cameras"}` (`null` = no limit; `tier` *(addition)* is `standard` or `privileged`, and `role` stays `share` for both; the owner's `relation` label is never here), so a client can show the right screens |
| `GET /api/v1/properties` | any key | `[{"property_id", "name", "cameras": [{"camera", "name"}]}]`, only what the key can see (a share key sees a property only if it can see one of its cameras). The admin also gets `note`, `lat`, `lon`, `default`, `delete_blocked` (why it can't be deleted, or `null`), `location_from` *(addition)* (whose location the property uses: `own`, `default` for the server's, `cameras` for its cameras' own, `null` for none, the only case where one is needed) and each camera's `lat`, `lon`, `facing`, `fov` and `range_m` |
| `POST /api/v1/properties`, `PATCH/DELETE /api/v1/properties/{id}` | admin | add `{name, note?, lat, lon}` (**lat and lon are required**: sun times, weather and the typical rut date come from them; `0, 0` is refused), rename or relocate (a location can't be removed: `null` is a 422), set `rut_peak` (`"11-15"`: the owner's own peak of the rut) or `rut_reset: true` (back to the typical date for its location; `rut_peak: ""` does the same), delete (refused for the first property, one with cameras, or one a share key uses) |
| `GET /api/v1/forecast?days=7&animal=buck&cameras=&properties=` | admin, `forecast` | hourly chance per animal, hot/cold heat, best sit windows, weather, for a camera selection (see below) |
| `GET /api/v1/coverage?property=&camera=&cameras=&properties=` | admin | *(addition)* when each camera ran, and when each property and spot was watched (see "Coverage" below). Everything by default. `property` and `camera` narrow it to one (both: cameras that fit both; an unknown one: an empty answer); `cameras` and `properties` pick several, as for the forecast (an unknown one: 404) |
| `GET /api/v1/activity?animal=&property=&camera=&spot=` | admin | *(addition)* when an animal came, straight from the photos: by clock hour, day and week, by camera and by spot, next to the hours a camera watched (see "Activity" below). `animal`: a group's key, default `deer_all`; `spot`: a `key` of the coverage's `spots`. Several filters: cameras that fit them all, maybe none. An unknown animal, property, camera or spot: 404 |
| `GET /api/v1/forecast/check` | admin | *(addition)* how good the forecast is: the self-check's scores beside plain guesses, and how the forecasts it kept as they were given did (see "The check" below) |
| `GET /api/v1/admin/audit-export` | admin | *(addition)* the history as a SQLite file (`application/vnd.sqlite3`, `Cache-Control: no-store`), to look into the numbers elsewhere: photo times, what was found, visits, weather, trips, feeder times and the kept forecasts. Cameras and properties are numbered (`camera_1`), and there are no names, notes, file names, locations, pictures, keys or passwords in it |
| `GET /api/v1/visits`, `/api/v1/sightings` | admin, `activity` | history, filter with `from`, `to`, `cameras`, `properties`, `label` (`camera=` still works); visits carry `property_id`. The admin also gets each one's `photo_id`, and how many `photos` a visit has. A share key learns nothing of the photos held back from it (a person or a vehicle in them). With `photos` it gets the same fields worked out from the photos it may open: a sighting in any other photo isn't listed, a visit's times, animals, `photos` and `photo_id` leave them out, and a visit with nothing else isn't listed. Without `photos` it gets no `photo_id` and no `photos` count |
| `GET /web/api/season?cameras=&properties=` | any key | the season statistics behind the web page (week, season log, patterns, photos). The admin gets all of it. A share key gets only its own cameras and their properties (naming any other camera or property, even one that doesn't exist, is 403), and never notes, clocks, offsets, camera or property locations, the server version or when people were at the camera (`people` is always `[]`). Without `activity` it gets only what the week needs (`week`, sun times and daily weather from today, feeder times); with `activity` also `log`, `summary`, `tod`, `tiles`, `first`, `last`, `newest`, `season_start` and the past `days`. `season_start` is the first day of "this season": July 1 before the newest photo (a season runs from July 1 to June 30), or the "Deer season opens" date if that's in March through June. `tiles`, `summary` and `tod` count from it, without photos dated in the future (a wrong camera clock); `log`, `days`, `first` and `last` cover every photo. `newest` *(addition)* is the day of the newest photo not dated in the future, or `null`: what the pages call the newest photo. `future_note` *(addition, admin only)* names the cameras with such photos in a plain sentence, or is `null`. Each visit's photo is the best one the key may open (its cameras, no person or vehicle), and `null` when there is none or the key has no `photos`; `tiles.photos` counts only photos the key may open, and is left out without `photos`; how it was labeled says only `checked` or `model`. A `log` row is `[start, end, most at once, cameras, photo_id, confidence, id_source, camera temp, photos]`; `photos` is how many photos are counted in the visit. A key with `photos` gets the number it may open (`null` when there is none), and a key without gets rows that end before it. List a visit's photos with `GET /api/v1/sightings?from=&to=&cameras=` (its start, a second past its end, its cameras) and keep the group's labels. `visit_gap_minutes` is the longest gap inside a visit |
| `GET /web/api/photos/{id}/thumb`, `GET /web/api/photos/{id}` | admin, `photos` | a thumbnail (360 px, cropped to the animal) or the photo (up to 1600 px) as a JPEG, re-encoded with no EXIF, GPS or other hidden details. A share key gets only photos of cameras it can see with no person or vehicle spotted in them, sent `Cache-Control: no-store`; any other id is 403 with no data. No CORS, on purpose: the CheapHunter Android app and this server's own page load them, other websites (such as the CheapHunter web app) can't |
| `GET /web/api/teach/photo/{id}` | admin | (for Teach; the viewer's **Wrong animal?** uses `/api/v1/corrections`) `{"crops": [{det_id, photo_id, ts, camera, guess, guess_prob, deer_prob, label, x, y, w, h, same}], "waiting": n}`, that photo's counted animal boxes ready to label (`label` = the one you already gave, or `null`; `x, y, w, h`: the box, 0 to 1 of the photo as shown; `same`: the other boxes on the same animal, to ask about each animal once), biggest first, and how many still wait for their fingerprint. 409 until the detector and embedder are installed. Like every Teach route, never a share key's |
| `GET /api/v1/corrections/choices` | admin | **Wrong animal?**'s picker, in order: `{"choices": [{label, name, group, hint?, more?}], "max_count": 50, "learns", "recheck", "last"}`. `group` is `deer`, `animal`, `none` or `people`; `label` is `buck`, `doe`, `deer`, `fawn`, a species, `none` (Not an animal: first, with a `hint` of what's usually taken for one), `other` (something else), `person` or `vehicle`. Every animal there's a name for is in it, also one unchecked in Animals in your area or one the model has no class for: such a fix counts under its own name and teaches the model nothing. `more: true` marks the less usual ones, all at the end, which a picker can keep behind a "More animals" button; without the mark, or in a client that doesn't know it, list them all. `learns`: the server has an embedder and can learn from fixes; `recheck`: the background re-check's progress (`{below, done, total, changed, reason}` or `null`). 404 on older servers, so a client hides the button or says the server needs an update |
| `POST /api/v1/corrections/look` | admin | what a fix would change, before it's made; changes nothing: `{"target": T}` (as below) gives `{photos, start, end, boxes, most, labels: [{label, name, boxes}], now, others: [{label, name, most}]}`. `most`: how many at once in one photo; `labels`: what those boxes count as now; `now`: the one label all of it has, so picking it again changes nothing (`null` when they differ or it isn't known: every choice makes sense); `others`: other animals in the same photos, which a fix leaves alone. 404 when there's nothing to fix any more |
| `POST /api/v1/corrections` | admin | fix what a photo, a visit or a season-log day card shows: `{"target": T, "label": L, "count"?: n}`. `T` is exactly one of `{"photo_id", "det_ids"?, "from"?}`, `{"visit_id", "from"?}`, `{"card": {group, start, end?, cameras}}` or `{"correction_id"}` (the boxes an earlier fix holds: fixing that fix again) (`from` = the animal it shows now, so only those boxes change; `group` and `from` are a species label, `deer_all` for every kind of deer or `any`, and a label that is itself named `deer_all` or `any` in your species list is written `label:deer_all`, `label:any`, as the season log lists it). `count` (1 to 50): how many at once; the biggest boxes count, the rest are left out. The answer never waits for a search: `same_id` (`null` unless the label is `none`) asks for the older photos that may show the same stump or salt block, with `GET /api/v1/objects/offers/{same_id}` below. 201 with the correction: `{correction_id, made_at, made_by ("web" or "app"), label, name, count, target, photos, photo_ids, boxes, undone, message, same_id}`. It counts at once (visits, season log, forecast inputs), wins over every later model run, and `person`/`vehicle` photos are then never served to a share key. The fix and its counts are saved together or not at all. 404 for an unknown photo, visit or fix, or nothing to fix there any more; 422 for an unknown label |
| `GET /api/v1/corrections?limit=50`, `DELETE /api/v1/corrections/{id}` | admin | the newest fixes; Undo, kept for older clients (the web app now fixes again instead; the boxes go back to what they said before, recounted at once; 404 for an unknown id). Share keys get 403 on every corrections route |
| `GET /api/v1/objects` | admin | the things in a camera's view the owner said are no animals: `{"cameras": [{camera, name, objects: [{object_id, det_id, photo_id, since, last, marked, left_out, more, night, ended_at}]}]}`. `left_out`: photos left out besides the `marked` ones; `more`: photos that may show it too; `det_id`: a box to show (`GET /web/api/teach/crop/{det_id}`), `null` when its photo is gone. 404 on older servers |
| `POST /api/v1/objects/offer` | admin | `{"correction_id"}` (right after a correction to `none`) or `{"object_id"}`: the counted boxes that may show the same thing, `{"total", "photos": [{det_id, photo_id, object_id, ts, sure}]}`, at most 60. Show them to the owner before clearing any; preselect only `sure` ones. The search is bounded (about 4 seconds, the boxes closest to the thing first), so `total` is what was found in that time |
| `GET /api/v1/objects/offers/{same_id}` | admin | the same after a fix to `none`, looked for in the background: `{"state": "working"}`, `{"state": "ready", "same": {total, photos}}` or `{"state": "none"}` (nothing found, not the newest fix, or the server restarted). Answers at once: ask about every second, for 20 seconds at most, and show nothing if it isn't ready by then. The next fix, by any client, ends the search for the one before. 404 on older servers |
| `POST /api/v1/objects/{id}/clear` | admin | `{"det_ids": [...]}`: the owner looked and there's no animal in these boxes. 201 with `{"batch", "photos"}` at once; the photos are counted again in the background. 404 when nothing is left to clear |
| `DELETE /api/v1/objects/cleared/{batch}`, `DELETE /api/v1/objects/{id}` | admin | Undo one clear; forget a thing, so its photos count again. 204, or 404 when it's done already |
| `POST /api/v1/objects/camera/{camera}/moved` | admin | the camera was moved or turned: new photos aren't compared with what it saw before. `{"ended": n}`. Share keys get 403 on every objects route |
| `GET /api/v1/recheck` | admin | the background re-check of unsure photos (after **Wrong animal?** fixes, or after the server moved to a better animal model): `{"job", "notice", "below", "model", "learns", "runs"}`. `job` is `null` or `{job ("recheck:<id>"), embed (true: every unsure photo is read again with the new model, not only re-sorted), phase ("owner": your labeled boxes first, then "below"), below, done, total (boxes), photos_total, changed, failed, paused, minutes_left (an estimate, embed jobs only), started_at}`. `notice`: `{from, to, name, from_name, at}` after a model switch, until closed. `below`: the threshold setting (`recheck_below`, photos under it are checked). `model`: `{id, name}` of the image model in use. `runs`: the newest runs that changed labels, `[{job, boxes, photos, at, undone}]`. 404 on older servers |
| `GET /api/v1/recheck/estimate?below=0.6` | admin | how many a re-check at this threshold (0.3 to 1) would read: `{"boxes", "photos", "owner", "below", "minutes", "if_switched"?}` (`owner`: your own labeled boxes, read again first and never relabeled; `minutes`: an estimate) (`if_switched`: nothing running, so it's what a switch to a new model would read) |
| `POST /api/v1/recheck/pause`, `POST /api/v1/recheck/resume` | admin | stop the re-check where it is (also across a restart) or carry on; both answer like `GET /api/v1/recheck` |
| `GET /api/v1/recheck/changes?job=recheck:<id>&limit=100&offset=0` | admin | what a run changed, old against new: `{"total", "items": [{det_id, photo_id, old, old_prob, new, new_prob, now, owner}]}` (`now`: the label today; `owner`: you labeled it since, so an Undo of the run leaves it) |
| `POST /api/v1/recheck/undo`, `POST /api/v1/recheck/notice/dismiss` | admin | `{"job": "recheck:<id>"}`: put back what a run changed (your own labels stay; 404 for an unknown run), answering `{"photos", ...GET}`; close the switch notice. Share keys get 403 on every re-check route |
| `GET /api/v1/status` | admin | version, `data_as_of` (the newest photo not dated in the future), `future_photos` (`[{camera, name, photos, newest}]`: cameras with photos dated more than a day ahead, a wrong clock; left out of the forecast and Patterns), `odd_times` (`{photos, cameras, example, note}`: processed photos with a date no camera has, before 1970 or from 2200 on, left out of the season and the forecast; `null` when there are none or the owner closed the notice), `fixes_to_check` (below) and `future_note` (a plain sentence, or null), queue counts, cameras (with `property_id`, `photos` counted, `copies`: files left out because they hold the same bytes as a photo counted already, and `copies_deletable`: whether some can be deleted here), source health, and `activity` (below) |
| `POST /api/v1/status/fixes-to-check/seen` | admin | `{"photo_ids": [...]}`: the owner looked at these photos of the status's `fixes_to_check` (`{photos, list: [{photo_id, path}], note}` or `null`: photos fixed with **Wrong animal?** that were read again when their file had changed, or may have), so they go off the list. `{"fixes_to_check"}` with what's left |
| `POST /api/v1/status/odd-times/seen` | admin | the owner closed the `odd_times` notice: it comes back only if there are more such photos. `{"odd_times": null}` |
| `GET /api/v1/cameras`, `PATCH /api/v1/cameras/{id}` | admin | `[{camera, name, note, clock, offset_hours, property_id, lat, lon, facing, fov, range_m, view, default}]`; rename, notes, `property_id` (move it), `lat`/`lon`, `facing`, `fov` and `range_m` (below), clock fixes (a clock or offset change works that camera's photo times out again from the stored camera times; no photo is processed again). `PATCH` answers with the camera in the same shape |
| `GET /api/v1/refills?property=`, `POST /api/v1/refills`, `DELETE /api/v1/refills/{id}` | admin | your own trips to the cameras ("I was at a camera": a card pull, a refill, a check), which count toward "since people were there" in the forecast. `POST` takes `ts` (local time, required), `note`, and optionally `camera` (which camera; the visit is then on that camera's property, 422 if a different `property_id` is sent too, 404 for an unknown camera), `kind` (`card`, `refill`, `check`, `removed`, `off`, `on`, `moved`, `installed`, `awaiting`, `signal`, `feeder`, `other`, or `""`: not said; `removed` means the camera was taken down: it needs `camera`, 422 without, and the forecast stops waiting for that camera's photos, built and checked again at once; deleting the visit undoes it. *(additions, a camera needed too)* `off`: it stopped then, a dead battery or a full card, so its silence isn't "no deer", until its next photo or `on`; it isn't a trip, so it doesn't count toward "since people were there"; `on`: it runs again; `moved`: moved or aimed differently; `installed`: put up. A server takes these four when its forecast has the field `setup_changed`. Three more, taken when the forecast's `event_kinds` lists them: `awaiting` (a camera needed): its card is still in it, so its hours since its last photo aren't known until a photo taken after that comes in, or `on`, `off`, `installed` or `removed`; `signal` (a camera needed): a cellular camera lost its signal, so its hours without photos aren't known from then to the next photo taken, or `on`; what it took meanwhile still counts when it comes; `feeder`: the feeder was fixed or serviced, a trip like `refill`, `camera` optional) and `property_id` (default 1, used when no `camera` is sent). Older apps that send only `ts`, `note` and `property_id` still work. `GET` rows are `{refill_id, property_id, ts, note, camera, kind}`; older entries have `camera: null` and `kind: ""`. The forecast counts each visit for its whole property |
| `GET/PUT /api/v1/feeder?property=` | admin | one property's automatic feeder schedule (default property 1). What it was before each change is kept (`feeders` in the coverage) |
| `GET/POST /api/v1/share-keys`, `PATCH/DELETE /api/v1/share-keys/{id}`, `POST /api/v1/share-keys/{id}/revoke`, `/restore`, `/rotate`, `POST /api/v1/share-keys/sharing-note` | admin | list, make, edit and delete share keys (`sharing-note`: accept the photos note once for the server), with optional `properties` and `cameras` limits. Turning on `photos` needs the server's one acceptance of the photos note, or `"photos_ack": {"accept": true, "version": N}` in the same request (422 without either, and for a string or number in place of the JSON `true` or a whole-number version; see below). `revoke` cuts a key off at once but keeps it listed (`revoked_at` set) until `restore` (the same key works again) or `DELETE`. `rotate` gives a key a new secret with the same label and access, and the old secret stops working at once (409 for a revoked key). The key itself is only in the `POST /api/v1/share-keys` and `rotate` responses; only its hash is stored |

### The default camera

`default` (`true` or `false`) is the owner's camera for new uploads, at most one. It's on each camera in
`GET /api/v1/admin/uploads`, `GET /api/v1/cameras`, the admin's `GET /api/v1/properties` and the admin's season; share
keys never see it. `PATCH /api/v1/cameras/{id}` with `{"default": true}` makes it this camera (and no longer the one
before), `{"default": false}` leaves none (or another camera, if that's the default). A deleted camera takes it along:
there's no default then. Schema 21 adds `cameras.is_default`.

### A camera's facing and field of view

Two optional records of where a camera looks, both whole degrees and both `null` when not known (every camera
starts that way):

- `facing`: the way the camera points, clockwise from true north, `0`–`359` (`0` north, `90` east, `180` south,
  `270` west).
- `fov`: its field of view, how wide it sees, `1`–`360` (most trail cameras: about 40–60; the CheapHunter app
  draws about 50 when it isn't set).

`PATCH /api/v1/cameras/{id}` takes either or both: `facing` an integer `0`–`359` or `360` (saved as `0`); `fov` an
integer `1`–`360`; `null` clears one; leaving one out keeps it. Anything else (a fraction such as `45.5` or `45.0`, a
string such as `"45"` or `"NE"`, `true`, out of range, `fov` `0`) is `422` and nothing in that request is saved. They
process no photo. Schema 14 adds both (`cameras.facing`, `cameras.fov`; `NULL` for every camera an older database
has). With a camera's `lat`/`lon` they say which cameras watch the same spot (below): a change that alters the
groups builds the forecast again and reruns its self-check.

Admin only, like the camera's location. `GET /api/v1/cameras`, the admin's `GET /api/v1/properties` (each camera) and
the admin's `GET /web/api/season` (`cameras[]`) **always** carry both keys, `null` when not set, so a client can tell
this server supports them by the keys being there:

```json
GET /api/v1/cameras
[{"camera": "creek", "name": "Creek crossing", "note": "", "clock": "local", "offset_hours": 0.0, "property_id": 2,
  "lat": null, "lon": null, "facing": 135, "fov": 50, "range_m": null, "view": "auto"}]

GET /api/v1/properties (admin)
[{"property_id": 2, "name": "Clear Creek", "cameras": [{"camera": "creek", "name": "Creek crossing", "lat": null,
  "lon": null, "facing": 135, "fov": 50, "range_m": null}], "note": "", "lat": 33.32, "lon": -108.42, "rut_peak": "01-15",
  "rut": {"peak": "01-15", "peak_text": "Jan 15", "source": "manual", "preset": null, "preset_text": null,
          "region": "NM-SW", "region_name": "southwestern New Mexico", "from": null, "from_url": null, "confidence": null,
          "varies": null, "note": "...", "label": "your own date", "advice": null, "problem": null, "fallback": ""},
  "default": false, "delete_blocked": "move this property's cameras to another property first"}]
```

`rut` (admin only) is the property's rut date for the Properties card. `source`: `preset` (the typical date for its
state or province, from the table built into the server, see [data sources](data-sources.md#rut-dates-built-into-the-server)),
`manual` (the owner's own) or `""` (none). `preset` is the typical date behind **Reset to typical** (`null`: none
for that place, such as Louisiana or Florida, a location outside the US and Canada, or a property with no location
of its own: nothing is borrowed from the server's location or the cameras' spots). `label` and `advice` are the
card's plain words ("typical for Virginia, estimate", "typical for Tennessee, rough estimate", "your own date",
"enter yours", "no date yet"); `varies` is no longer used (always `null`); `fallback` is
the server-wide `RUT_PEAK`, used while the property has no date. Adding or moving a property looks its typical date
up again; the owner's own date is kept. A changed date runs the forecast's self-check again at once, and the
forecast's `self_check.pending` is true until it has run. Share keys never get `rut`, `lat` or `lon`.

### Cameras that watch the same spot (admin)

Sightings from cameras that watch the same spot count as one visit (within the visit gap), and their running hours
count once, in a view's combined numbers, even across properties; every property keeps its own visits and forecast
(`properties[]`) (docs/forecast-math.md). The server works the groups out from each camera's
`lat`/`lon`, `facing`, `fov` and `range_m`; the owner's setting by hand always wins. Schema 18 adds
`cameras.range_m` and `cameras.view_group`.

- `range_m` (on `PATCH /api/v1/cameras/{id}`): how far the camera sees, an integer `3`–`150` meters; `null` is the
  default (30). `GET /api/v1/cameras` and the admin's `GET /api/v1/properties` always carry it (`null` when not set),
  so a client can tell this server has same-spot groups by the key being there.
- `view` (`GET /api/v1/cameras`, the admin's season `cameras[]`): `"auto"` (from the map), `"own"` (on its own, by
  hand) or `"hand"` (with other cameras, by hand).
- `GET /api/v1/camera-views`: `{default_range_m, min_overlap, groups: [{cameras, names, how ("map" | "hand"), overlap,
  text}], cameras: {id: {view, group (index in groups or null), placed (has a location and facing), range_m}}}`. The
  admin's `GET /web/api/season` has the same object as `views`.
- `PUT /api/v1/cameras/{id}/view` with `{"view": "auto"}`, `{"view": "own"}` or `{"view": "same", "with": ["id", ...]}`:
  the list is the whole group besides this camera, set in one write. A listed camera that's in another group brings
  that group along; one of this camera's group that isn't listed leaves (back to `auto`), and the rest stay together.
  `"with": "id"` (one camera, not a list) still works as before: this camera joins that one and whatever it's grouped
  with now. Answers with the `camera-views` object; the forecast is built again in the background. `404` for an unknown
  camera, `422` for anything else (an empty list, a camera with itself). A group set by hand left with one camera goes
  back to the map.

```json
GET /api/v1/camera-views
{"default_range_m": 30, "min_overlap": 0.2,
 "groups": [{"cameras": ["creek", "meadow"], "names": ["Creek crossing", "Meadow"], "how": "map", "overlap": 0.33,
             "text": "Creek crossing and Meadow watch the same spot"}],
 "cameras": {"creek": {"view": "auto", "group": 0, "placed": true, "range_m": null}, ...}}
```

**A share key never gets `facing`, `fov`, `range_m`, `view`, `views`, `lat` or `lon`** of any camera or property, in
any response (but a Privileged key with `places`: its own cameras' `lat`, `lon`, `facing`, `fov` and `range_m`, in
`/api/v1/properties` and `/web/api/season`; never `view`, `views` or a property's), and can't read or change the groups (`401`/`403`):
`/api/v1/properties` (cameras are `{camera, name}` only), `/web/api/season`, `/api/v1/visits`, `/api/v1/sightings` and
`/api/v1/forecast` leave the fields out altogether (not `null`).

### Share keys with photos

Off by default, for every key, including every key made before this existed (schema 8 adds the acceptance
columns; old keys have none, so no photos).

- **The note, once per server.** `GET /api/v1/share-keys` returns `photos_disclaimer` (`version`, `title`, `text`: the
  short note, `accept`: the box's words, `once`, and `points`: the details shown under *More about this*) and
  `photos_accepted`: `null`, or `{"version", "at", "by"}` (`by` is `owner`, or `key` for an acceptance carried over
  from an older server's per-key warning). The owner accepts it with `POST /api/v1/share-keys/sharing-note`
  `{"accept": true, "version": <photos_disclaimer.version>}` (admin only; 422 otherwise; accepting again keeps the
  first record), or by sending the same object as `photos_ack` with the first key that gets photos. Clients show
  `text`, `accept` and `points` word for word.
- **Turning it on.** `POST /api/v1/share-keys` or `PATCH /api/v1/share-keys/{id}` with `photos` in `scopes` (and `activity`, or
  422). Before the server's acceptance, the request needs `"photos_ack": {"accept": true, "version": N}`, or the
  server answers 422 and changes nothing; after it, `photos` is a plain scope, on and off, on any key. New keys
  still start without it. `photos_accepted_at` in the key list says when that key got photos.
- **Older clients.** Clients from before the once-per-server note send `photos_ack` with version `1` (the old
  per-key warning) with each key: it's still accepted, and the first one is recorded as the server's acceptance.
  Keys accepted one by one on an older server keep their photos: that acceptance becomes the server's on upgrade.
- **A new version.** If the note's version goes up past what was accepted, every key loses photos (their `photos`
  scope is kept, but doesn't work), `photos_accepted` reads `null`, and the note must be accepted again.
- **Command line.** `chforecast share create LABEL --scope forecast --scope activity --scope photos
  --accept-photo-warning` prints the note and records the acceptance; once the server has it, the flag isn't needed.
- **What a photos key reaches.** Only the two image routes above, for photos of cameras the key can see, with no
  person or vehicle spotted in them. Checked twice: by the central allowlist before the route, then by the route.
  Any other photo id (another camera's, one that doesn't exist, one with a person) is 403 with no data. Never
  `/web/api/photos/{id}/info` (file paths), never anything else under `/web/api`.
- **Hidden details.** Every photo and thumbnail is re-encoded from its pixels: no EXIF (GPS, camera make, serial,
  times), JPEG comment or ICC profile from the original file is sent. Anything printed on the picture itself stays.
- **No live push.** Nothing is sent to anyone: a client reads photos when it opens or reloads, like the rest of
  the share routes.

### Privileged share keys

*(addition, schema 23)* Every share key has a `tier`: `standard` (every key made before, and the default) or
`privileged`, one step below the admin, meant for the owner of a property. A Privileged key is read-only like any
share key: no settings, status, Teach, corrections, uploads, trips or other keys. The owner picks what it can read:

| Scope | Default | What it opens |
|---|---|---|
| `forecast` | on | the forecast |
| `activity` | on | the season log, visits and sightings |
| `photos` | on | the photos of those visits (needs `activity`) |
| `gallery` | on | the [Gallery](#gallery)'s list, days, animals, `thumb` and `full` |
| `save` | on | the Gallery's `clean`, `original` and zip (needs `gallery`) |
| `patterns` | on | `summary` and `tod` in `/web/api/season` (needs `activity`; a Standard key with `activity` has them) |
| `places` | on | where its cameras are and how they face |
| `people` | off | photos where a person or vehicle was spotted, held back otherwise (needs `photos` or `gallery`) |

A scope that isn't on is 403 on its routes and left out of the answers that cover several. `gallery`, `save`,
`patterns`, `places` and `people` on a Standard key are a 422.

- **For the forms.** `GET /api/v1/share-keys` also returns `tiers` (`[{"id", "name", "text", "items": [{"id", "name",
  "text", "default", "needs"}]}]`), `people_notice`, `relations` (suggestions), `privileged_note` and
  `privileged_accepted`; each key has `tier` and `relation`. `scopes` there stays the three Standard ones. A server
  without `tiers` has no Privileged keys: hide the choice.
- **Make one:** `POST /api/v1/share-keys` `{"label", "tier": "privileged", "scopes", "properties"|"cameras", "relation"?, "privileged_ack"?}`.
  With more than one property, `properties` or `cameras` must be in the request (`null` in both: all of them), or 422.
- **Change the tier:** `PATCH` with `tier`, at once, with the same key. Without `scopes` the key keeps what the new
  tier can have. To Standard with nothing left to see is a 422.
- **The note, once per server.** `activity`, `photos`, `gallery`, `save` and `people` on a Privileged key need the
  owner's acceptance of `privileged_note` (its own version, apart from the photos note): `"privileged_ack": {"accept":
  true, "version": <privileged_note.version>}` in the request, or 422 and nothing is saved. It says all the photos note
  says, so it's recorded as that acceptance too when there's none. If its version goes up past what was accepted, those
  scopes stop working until it's accepted again. Clients show its `text`, `accept` and `points` word for word, and
  `people_notice` whenever `people` is checked.
- **What the holder is told.** Clients show the state-law and personal-use notice with the photos, the Gallery and the
  season log, and by Save and Share: *For personal use. Before you share a photo, check your state's regulations and
  other people's privacy.*
- **`relation`:** the owner's own words for who has the key (`"Property owner"`), up to 80 characters, on any key. A
  label only: it changes nothing, and only the admin ever gets it.

**Status totals and history** (admin only). `photo_total` counts all indexed photo records across cameras and
queue states, including duplicates and errors. `job_history` contains up to 100 recent jobs, newest first.
Each has a `label`, UTC `finished_at`, elapsed `seconds`, `state` (done, partial, stopped, failed or cancelled)
and nullable `done` and `total` counts. Source checks report photos queued and spotting reports processing
attempts, including retries. For imports, `done` counts files copied, with separate `skipped` and `failed`
counts. Import history includes previous imports. Other entries start accumulating after the upgrade.
The log omits file paths, exception text and camera identifiers.

**Status `activity`** (admin only; the web app's Photo source card shows it). What the server is doing with photos
right now: `phase` is one of `paused`, `copying` (an SD-card or SFTP import), `waiting_models` (Animal spotting isn't
installed), `spotting`, `starting`, `looking` (listing the source), `error` (the last check failed) or `idle`.
Also `paused_reason`, `error`, `pass{done, total, percent}` (the current run through the queue, or `null`),
`copy{done, total, percent, eta_seconds, source, state}` (or `null`), `rate_per_min` and `eta_seconds` (rough, over
the last five minutes; `null` until there are a few photos), `counts{done, waiting, failed, duplicates}`,
`last_check`, `last_check_ago_s`, `next_check_in_s`, `checking` and `last_pass{photos, seconds, finished_at}`.
`duplicates` are photos counted through another one: the same camera time and size on one camera, or the same
content (SHA-256) anywhere (see **How photos are counted**).
`jobs` lists every background job running now, one entry each, for stacked progress lines:
`{kind, label, note, done, total, percent, rate_per_min, elapsed_seconds, eta_seconds, cancel}`. `kind` is `spotting`, `copying`
(one per import), `scan`, `linkcheck`, `thumbnails`, `sync`, `merge`, `retime`, `relabel`, `label-backfill`,
`recheck`, `recount`, `fingerprints`, `forecast` or `selfcheck`; `total` is `null` while unknown; `cancel` is
the admin route (POST) that stops the job, or `null`. `linkcheck` is the last or current "Sync photos with
storage" check or sync, counts only (`state` idle, listing, comparing, thumbnails, done, syncing, synced, cancelled
or failed; `can_sync` is true when a sync can use it; `sync` is the last sync's result, see below).

**Photos in the web app.** `GET /web/api/photos/{id}` and `/web/api/photos/{id}/thumb` (admin) are read from the
photo source by the server and passed through: the browser never links to the source. A photo the server can't read
answers `200` with a small "Photo not available" JPEG, the header `X-CHF-Photo: unavailable` and
`Cache-Control: no-store`; an unknown id is `404`. The status's `photos_unavailable` is `{message, detail}` when no
photo can be shown (the source isn't connected or doesn't answer), else `null`. Its `photos_at_risk` is
`{message, fix, howto, howto_title}` when photos kept on this server could be lost on the next update (in a
container, with no volume at `/drive` or an anonymous one, and the photo library there is the default storage or photo
files are there), else `null`: photos on SFTP, a cloud or a folder of your own aren't at risk. `howto` is the How-to's slug
(`/howto#keep-your-photos-when-you-update`). `/web/api/admin/storage`'s `drive` adds `keeping`: `lasting`,
`anonymous` (a Docker volume without a name: `docker compose up` keeps it, Portainer's Update the stack and removing
the stack don't), `layer` (inside the container) or `null` (can't tell), with `keeping_text` and `keeping_howto`
(null when `lasting`; with no photos there, `keeping_text` only says what to do before keeping some). `photos_here` is true when
photos really are at risk there.
`GET/POST /web/api/admin/photos/check` (admin) shows or starts the storage check of "Sync photos with storage"
(`{"prebuild": true}` also makes the first thumbnails, throttled; `{"storage": id}` checks that storage instead of the default one, 404 for one that isn't read now). It lists the source (names and sizes) and compares
every photo the server has: `in_storage`, `checked`, `found`, `missing`, `changed` and `new`. The `GET` adds
`missing_paths` and `changed_paths` (relative to the source, the first 500), `folders` (each top folder:
`{folder, name, files, found, changed, new, cameras{camera: photos}, camera}`, `camera` being the one it's read as
now; the first 500, `folders_more` the rest) and `cameras` (`{camera, name, property, photos, sd_card}`).
`POST /web/api/admin/photos/check/cancel` stops a check. A second start while one runs is `409`.
`POST /web/api/admin/photos/sync` (admin) applies the last check to the database: `{"cameras": {"folder": "camera
id" or "+new"}, "remove_all": false}` (folders left out keep their `camera`). It removes the photos the listing
hasn't (with their results; not those added after the check), queues new and changed photos, moves photos to the
camera picked for their folder, and removes cameras left without photos (not one an SD card is assigned to). The
storage is never written to. It answers `202`; the `GET` then has `state` `synced` and `sync{removed, queued, moved,
cameras_added, cameras_removed}`. Without a check of this source from the last 30 minutes it's `409`. A pick that
doesn't fit, or removing every photo without `remove_all`, leaves `state` `done` with the reason in `error`.

**Camera selections.** `cameras=a,b` and `properties=1,2` (comma-separated ids) select the union of the cameras
named and every camera on the properties named. With neither, the selection is everything the key can see. An
unknown id gives 404; an id outside a share key's limits gives 403 (not an empty result). A share key limited to
some cameras sees only those, even when it names their property.

**How photos are counted** (visits, sightings, the season log and the forecast all follow these, so a photo
never counts twice). A photo whose file holds the same bytes as one already processed (another name, folder,
camera folder or storage) is `duplicate` and has no sightings. In one photo, two animal boxes of different species
that cover one animal (IoU at least 0.4, or the smaller at least 80% inside the bigger and at least 40% of its
area) are one animal with the label of the better box (label probability x box confidence); both boxes stay
stored. A burst, one camera's photos with animals each at most 60 s after the one before, is counted together: a
species group (buck, doe, fawn and deer are one) only some frames show, never in one frame with the burst's main
group (checked by eye, else in the most frames, else the best score), in no more frames than it, and that the
model gave under 0.75 and less than the main group, is counted as the main group's label in those frames (the
sighting keeps its `confidence` and `id_source`; such a frame is never a visit's best photo). A species checked by
eye is never changed. A correction of one photo (`photo_id`) changes only that photo: the burst goes by what it
counted as before, so the photos beside it keep their counts; a correction of a visit or a day card does count as
checked by eye for the frames beside it. A recount (`POST /web/api/admin/recount`, the CLI's `chforecast recount`, and once by
itself after an update that changes these rules) applies them to photos processed before, from the stored boxes;
its `last_recount` adds `copies`, the photos it found to be duplicates.

**Forecast response.** The top level keeps its original shape (`status`, `api_version`, `built_at`, `data_as_of`, `hours`,
`animals{g: {name, n_visits, visits, usual, season_per_day, recent_per_day, effects, hours, windows}}`, `notes`,
`fit_hours`, `fit_days`, `weather_hours_used`; `fit_days` counts calendar days with a camera running, while each
property's own `fit_days` counts that property's). `n_visits` is the hours with a visit (what the model fits on);
`visits` is this season's visits as the season log counts them, and `season_per_day` and `recent_per_day` (the last 14 days) are
visits a day over the calendar days the selected cameras ran, the first over this season's (older servers sent hours with a visit per property-day). Groups tried but not forecast are in
`skipped{g: {name, n_visits, reason, note}}`: `reason` is `few_visits` (under about a dozen) or `every_hour` (a
visit started in every running hour, nothing to compare), and `note` says so in plain words. `hours` and each animal's `hours` are for the **first property** in
the selection. Each animal's `windows` are the best five sits across **all** selected properties, each with
`property_id` and `property` (its name). Also included: `selection{all, cameras, properties}` and
`properties[{property_id, name, location_set, cameras, fit_hours, fit_days, weather_hours_used, notes, hours,
animals{g: {hours, windows}}}]`.

**What the forecast is checked through** (newer servers; absent on older ones and when `status` is `no_data`).
`data_as_of` is the newest photo, but when a property's busy camera hasn't sent photos for more than 72 hours
(most often an SD card not pulled yet) the fit and the self-check stop at that camera's last photo, so the hours
other cameras ran after it don't count yet:

| Field | Type | Meaning |
|---|---|---|
| `fit_through` | `"YYYY-MM-DDTHH:00:00"` or `null` | The hour the forecast learns from and is checked through (the earliest such cutoff among the selection's properties). `null`: nothing waits, every running hour through `data_as_of` counts |
| `fit_hours_left_out` | integer | Running hours after the cutoff, left out for now (0: none). `fit_hours` still counts every running hour, so the hours used are `fit_hours - fit_hours_left_out` |
| `cameras_left_out` | integer | Cameras whose newer photos wait (cameras that watch the same spot count once) |
| `fit_note` | string or `null` | The same in plain words, to show as sent: "Checked through Nov 9, when one camera’s photos stop. Newer photos from 1 camera count after its next card pull." With several properties in the selection each sentence starts with the property's name. Also in `notes[]` |

Each of `properties[]` has its own `fit_through`, `fit_hours_left_out` and `cameras_left_out`. These are dates and
counts only: no camera is named and no location is sent, for share keys too.

**Cameras that are behind** *(addition; admin only, absent for share keys and when `status` is `no_data`)*. Cameras in
the selection whose newest photo is more than 72 hours and at most 120 days old, and that aren't logged as taken down.
The server only knows that no newer photo is in, never why, so don't word it as "saw nothing".

| Field | Type | Meaning |
|---|---|---|
| `cameras_behind` | list | `[{"camera", "name", "property_id", "last_photo"}]`, the oldest first; `last_photo` is the local time of its newest photo (none dated in the future). `[]`: none |
| `behind_note` | string or `null` | The same in plain words, to show beside the counts as sent: "Creek’s newest photo is from Nov 9. Any photos it took since aren’t in yet, so these counts leave them out." At most 3 cameras are named |

Before the first build: `{"status": "building", "animals": {}, "hours": [],
"properties": []}`.

**The odds by time of day** (newer servers; absent on older ones). Each animal, at the top level and in
`properties[].animals{g}`, also has `odds`: on how many of the last 3 weeks' days one came in the first 2 hours of
shooting light, in the last 2, and in between. The % **is** that count, so anyone can check it against the photos. It's
what was seen, not a forecast: no coming day gets a % of its own. At the top level each part of
the day is the best one across the selected properties (`property_id` and `property` name it); in `properties[]` it's
that property's own. Scoped to a share key's cameras exactly like `windows`. The odds don't wait for the self-check
(`show_pct`, `pct_note` and `pct_reason` don't apply to them) or for an SD card: they use every camera's newest photos.

```json
"odds": {
  "morning": {"start": "2026-12-27T06:45:00", "end": "2026-12-27T08:45:00", "pct": 40, "low": 25, "high": 56,
              "hits": 6, "days": 15,
              "basis": "Deer came in the first 2 hours of shooting light on 6 of the 15 days a camera ran, in the 3 weeks through Dec 26.",
              "trend": "steady", "before_hits": 9, "before_days": 21, "trend_basis": null,
              "property_id": 1, "property": "Main property"},
  "midday": null,
  "evening": {"start": "2026-12-27T15:30:00", "end": "2026-12-27T17:30:00", "pct": 0, "low": 1, "high": 8,
              "hits": 0, "days": 15,
              "basis": "Deer came in the last 2 hours of shooting light on 0 of the 15 days a camera ran, in the 3 weeks through Dec 26.",
              "trend": "down", "before_hits": 12, "before_days": 21,
              "trend_basis": "0 of the last 15 evenings, 12 of 21 before that.",
              "property_id": 1, "property": "Main property"}
},
"by_hour": [{"hour": 6, "hits": 3, "days": 16}, {"hour": 7, "hits": 5, "days": 15}],
"odds_note": "Mornings are clearly better right now.",
"odds_reason": null,
"odds_through": "2026-12-26",
"recent": [
  {"date": "2026-12-26", "light_start": "2026-12-26T06:44:00", "light_end": "2026-12-26T17:29:00", "running": [[0, 18]],
   "visits": [{"ts": "2026-12-26T07:12:40", "daylight": true, "property_id": 1}]}
],
"last_daylight": {"ts": "2026-12-26T07:12:40", "property_id": 1},
"days": [
  {"date": "2026-12-27", "light_start": "2026-12-27T06:45:00", "light_end": "2026-12-27T17:30:00",
   "temp_low": 31, "temp_high": 46, "wind_mph": 6, "wind_dir": "NW", "sky": "Mostly cloudy", "flag": null, "rank": 2,
   "moon": {"phase": "Waning gibbous", "overhead": "2026-12-27T03:02:00", "underfoot": "2026-12-27T15:27:00", "rise": "2026-12-27T21:45:00", "set": "2026-12-27T10:16:00"},
   "best": {"start": "2026-12-27T07:00:00", "end": "2026-12-27T09:00:00", "property_id": 1, "property": "West Fork"}}
]
```

| Field | Type | Meaning |
|---|---|---|
| `odds` | object | Always the three keys `morning`, `midday` and `evening`, each an object or `null`. `null`: a camera ran through those hours on fewer than 7 days (or there's too little light): leave the part out. All three `null`: show `odds_reason` |
| `start`, `end` | local times | The part's hours on the next day they haven't started yet. Morning: first shooting light and the 2 hours after. Evening: the last 2 hours of shooting light. Midday: all the time between, **far longer than 2 hours, so don't set its % beside the others as if it were one sit** |
| `pct` | 0..100 | `hits` out of `days`, in whole percent. Nothing is weighted or scaled |
| `hits`, `days` | integers | A visit started in those hours on `hits` of the `days` days a camera ran through all of them, in the 3 weeks (21 days) up to the newest photo. With several cameras, a visit at any of them counts. Fewer than 7 such days: the last 8 weeks, and `basis` says so |
| `low`, `high` | 1..99 | For the opened row: how far luck alone can move a count of so few days, 8 times out of 10. Not a forecast. **Not the same distance from `pct`** on both sides. `low` can be 1 over a `pct` of 0, and `high` 99 under 100 |
| `basis` | string | The count in words, to show as sent. Also says when one often came in the hour just before or after |
| `trend` | `up`, `down`, `steady` or `null` | That count against the 3 weeks before it. `up` and `down` only when chance alone would do it less than 1 time in 20; `steady` means no clear change, not proof of none; `null`: fewer than 7 days to compare with |
| `before_hits`, `before_days` | integers or `null` | The count for those 3 weeks before |
| `trend_basis` | string or `null` | Both counts in words, to show as sent with `up` or `down`; else `null`. Says so when the cameras changed in between |
| `property_id`, `property` | integer, string | Where |
| `by_hour[]` | list, by `hour` | For a chart of the day: `hour` 0 to 23 on the server's clock; `days`: the days a camera ran through that whole hour, counted like `odds`: the same 3 weeks, or 8 for an hour with fewer than 7 days in those; `hits`: on how many of them a visit started in it. Hours no camera ran are left out; `[]` without photos, or with photos too old. The top level counts every property in the selection together. An hour isn't a part of the day: hits of single hours don't add up to the part's, since one day can have several |
| `odds_note` | string or `null` | One plain line: "Mornings are clearly better right now." or "Morning and evening are about even.", only when the counts support it. Also says when the newest photo is more than 3 days old, and when no location is set (daylight is then 6 AM to 6 PM) |
| `odds_reason` | string or `null` | Why there are no odds at all, in plain words (too few days with cameras running, or photos too old). `null` when there are some |
| `odds_through` | `YYYY-MM-DD` or `null` | The day of the newest photo used |
| `recent[]` | list, newest first | The last 14 days, today included. `[]` for a share key without the `activity` scope |
| `recent[].running` | list of `[from, to]` | The clock hours any camera ran, `to` not included: `[[0, 24]]` is the whole day, `[]` is none (not "no deer") |
| `recent[].visits[]` | list, in time order | `ts`: when each visit of this animal started; `daylight`: it was in shooting light; `property_id`. No camera is named |
| `last_daylight` | `{ts, property_id}` or `null` | The newest visit that started in shooting light. `null` for a share key without the `activity` scope |
| `days[]` | list, in date order | The next 7 days (fewer with a smaller `days` parameter), from today while there's shooting light left, else from tomorrow. No %. The top level has the first property's |
| `light_start`, `light_end` | local times or `null` | First and last shooting light: 30 minutes before sunrise, 30 after sunset. `null`: no sunrise that day (the far north) |
| `temp_low`, `temp_high`, `wind_mph` | integers or `null` | Forecast over those hours: °F, and the average wind. `null` without weather |
| `wind_dir` | `N`, `NE`, `E`, `SE`, `S`, `SW`, `W`, `NW` or `null` | Where the wind blows **from**, on average. `null`: not known, no wind, or it turns too much for one direction |
| `sky` | string or `null` | `Clear`, `Partly cloudy`, `Mostly cloudy`, `Cloudy`, `Rain` or `Snow` (some in those hours) |
| `flag` | string or `null` | Always `null` today |
| `rank` | integer or `null` | 1 = best: the hourly model's chance for the day's best 2 hours in shooting light, the score behind `windows`, set against the other days (of the 7, before `days` cuts the list). Days that score the same share a rank (1, 2, 2, 4). `null` without a score: an animal in `skipped`, no weather for the day, or no 2 hours of light left today. At the top level each day has its best property's score. For a "Best first" order only: call it a rough guess, show no % with it, and when no two ranks differ say that no day stands out. Absent on older servers |
| `moon` (also on each `recent[]` day) | object | `phase` (`New`, `Waxing crescent`, `First quarter`, `Waxing gibbous`, `Full`, `Waning gibbous`, `Last quarter`, `Waning crescent`), and the local times it's `overhead`, `underfoot`, `rise` and `set`: `null` when it doesn't that day, or without a location. Absent on older servers |
| `best` | object or `null` | The day's best 2 hours, the ones behind `rank`: `start` and `end` (cut to the shooting light, so it can be shorter), `property_id`, `property`. `null` with `rank`. Call it a rough guess. Absent on older servers |
| `conditions` (per animal, in `animals{g}` only) | object or `null` | How often it came by the moon and weather, counted from all the photos: `from`, `through` (days), `hours` (a camera ran), `moon_cycles`, and `factors[]`: `factor` (`moonpos`, `moon`, `temp`, `sky`, `wind`) with `levels[]`: `value`, `hits` of `hours` had a visit, `daylight_hits` of those in shooting light, `ratio` (to the usual of the same clock hours) and `clear` (more than luck explains: only then say it matters). `null` without a visit |

Animals with too few visits for the hourly forecast have the same fields in `skipped{g}` (a low % is an answer
too). **Share keys:** `recent` and `last_daylight` need the `activity` scope, the one that opens the season log, and hold
nothing newer than that log does; the counts are there with `forecast` alone, like `record_hits`. How it's
counted: [forecast-math.md](forecast-math.md#the-odds-by-time-of-day).

The shooting light is approximate, as everywhere: keep the "check your state's regulations" note on the screen.

**Percentages and the self-check** (added; older clients ignore the new fields). The web app and the CheapHunter
app both show these values as sent, so they always show the same sits and numbers.

Per animal (`animals{g}`, and per property in `properties[].animals{g}` for `hours` and `windows`):

| Field | Type | Meaning |
|---|---|---|
| `windows[]` | list, best first (top 5) | The best 2-hour sits in shooting light, no two sharing an hour |
| `windows[].start`, `.end` | local time | The sit |
| `windows[].p` | 0..1 or `null` | Calibrated chance of at least one visit in the 2 hours (the hours linked by `sit_k`); `null` while `show_pct` is false |
| `windows[].pct` | 1..99 or `null` | `p` as the whole percent to show; `null` with `p` |
| `windows[].pct_low`, `.pct_high` | 1..99 or `null` | With `show_range`: the honest range to show instead ("about 15–43%"); else `null` |
| `windows[].record_hits`, `.record_sits` | int or `null` | The headline record at the sit's property: a visit started in the sit's clock hours on `record_hits` of the `record_sits` past days the selection's cameras ran through them. Which days: `record_period`. Photos only. Both `null` when there's no record (`record_reason`) |
| `windows[].record_period` | `"recent"`, `"season"` or `null` | What the headline counts. `recent`: the last 4 weeks, i.e. the 28 days ending at `record_through` (at least 7 countable days, and that day within 28 days of the sit). `season`: the whole season so far, used when the recent days are too few; at least 3 days. `null`: no record. Word the number from this, never call a `season` count "the last 4 weeks" |
| `windows[].record_through` | `YYYY-MM-DD` or `null` | The last day the headline counts. Not always yesterday: a camera whose card hasn't been pulled ends it at its last photo (later days aren't counted as "no visit"), and so does the day the cameras stopped |
| `windows[].record_basis` | string or `null` | The headline in words, to show as sent: "Seen on 2 of the 28 days your cameras ran 6–8 AM in the 4 weeks through Dec 19." or "Seen on 4 of the 12 past days your cameras ran 6–8 AM this season, through Nov 12." |
| `windows[].season_hits`, `.season_sits` | int or `null` | The whole-season count, from the season's first day (`season_start`, above) (the same as the headline when `record_period` is `season`), for the small print. Both `null` with fewer than 3 countable days |
| `windows[].season_basis` | string or `null` | The season count in words: "This season: 48 of 110 days." Every countable day this season, whether or not the property has a rut date |
| `windows[].record_reason` | string or `null` | Why there's no record ("Only 2 past days with your cameras running 5–7 PM this season: a record takes 3."); set exactly when `record_period` is `null` |
| `windows[].headline` | `pct`, `record` or `reason` | What the card leads with. **The rule (web app and phone app alike):** the card follows `headline`. `reason` shows the plain reason (`pct_note` / `record_reason`) and no number. `record` tries the record ("4 of 12", with `pct_low`–`pct_high` small under it when sent), then the %, then the range; `pct` (and an older server's none, or an unknown kind) tries the % ("seen 4 of 12 past days" small under it), then the record, then the range. A range alone leads big ("15–43%", "rough chance"). A kind whose numbers are unusable (a % that isn't a whole 1..99, a record with more hits than days or over 9999 days, a range outside 1..99 or not low under high) falls through to the next; nothing usable left shows the reason. A reason and a number never share the column. With `record_period` `recent` the record line is the last 4 weeks ("14 of 28", the animal's caption) with `season_hits` of `season_sits` small under it ("36 of 85 this season"; the range gives way to it, three short lines at most); `season` puts "this season" in the caption and no second line; one plain note under the cards says once that the counts are what the cameras saw through `record_through`, not next week’s odds |
| `windows[].ratio` | number | Times a usual 2-hour sit: (P / `usual_sit`) ^ `ratio_power`. Always sent; it ranks the sits when `p` is `null` |
| `windows[].property_id`, `.property` | | The sit's property (top-level `windows` only) |
| `hours[]` | list | `ts`, `p` (calibrated hourly chance, or `null` like the windows), `ratio` (times a usual hour, shrunk the same way), `q` (color band 1-5, the web's cut points), `heat` (`cold` for q 1-2, `usual`, `warm`, `hot`, for older apps) |
| `hours[].wind_dir` (the shared `hours[]` with the weather, at the top level and in `properties[]`) | string or `null` | Where the wind blows from that hour: `N`, `NE`, `E`, `SE`, `S`, `SW`, `W` or `NW`; `null`: not known |
| `show_pct` | bool | The self-check found the percentages reliable; false: every `p` and `pct` is `null` |
| `pct_note` | string or `null` | Why there's no percentage, in plain words ("No % yet: checking it takes a few more weeks of your photos.", "No % yet: on your photos, the forecast’s percentages were too far off.", "Checking the forecast…"); `null` when `show_pct`. With several properties and only some without a location it names them ("No location for Back forty: set it in Settings → Location & time …") and, when the located ones were checked, says which to pick to see their percentages (the check leaves a property without a location out and scores the others together). A selection of part of the located cameras, while a property outside it has no location, is told so without that property's name |
| `show_range` | bool | One % isn't reliable but a range is (it held week by week and is at most 40 points wide): the windows carry `pct_low`/`pct_high`, and `pct_note` explains it. `pct_reason` stays `not_reliable` for older apps |
| `range` | object or `null` | With `show_range`: `half_pts` (give or take, in points), `weeks` and `held` (how many checked weeks a range that wide held) |
| `pct_reason` | string or `null` | The same in a word, for a card: `no_location` (no location for sunrise, sunset and weather: the owner sets it in Settings → Location & time; it comes first, before `checking`), `checking`, `more_weeks` or `not_reliable`; `null` when `show_pct` `part`: the check passed and a % is shown for all the cameras together only; this selection is a part of them (a camera or a property picked alone, a share key for one property), which gets no % by design. Say that (the web app: "All cameras only"), not "not reliable" |
| `usual` | 0..1 | How often a usual hour in shooting light had a visit (recency-weighted) |
| `usual_sit` | 0..1 | The same for a usual 2-hour sit |
| `sit_k` | 0.5..1.5 | How the two hours of a sit are linked |
| `ratio_power` | 0.7..1 | The self-check's shrink of "times better" |
| `calibrated` | bool | A Platt calibration from the self-check is applied |
| `accuracy` | object or `null` | From the self-check's replay: `weeks`, `best_hit` (how often its best fifth of sits had a visit), `all_hit` (every sit), `sits`, `top_hit`, `top_sits` |
| `accuracy_note` | string or `null` | "How often it was right", to show under the best sits: "Checked against your last 9 weeks of photos: the sits it rated best had a deer visit 35% of the time, against 21% for a usual sit." When the check left newer photos out (`hours_left_out` above 0) and ended before the newest photo's day it starts "Checked against 9 weeks of your photos:" instead (not "your last"; `fit_note`, shown right after it, has the day). `null` while `show_pct` is false |
| `model` | object | `version`, `feats`, `half_life_days`, `c`, `checked_at` |

At the top level, `self_check` is `{checked_at, checked_through, hours_left_out, groups{g: {show_pct,
checked_hours, accuracy, bss}}}`: `checked_through` is the latest hour the check scored (`null` from a check stored
before the field existed) and `hours_left_out` the running hours after a waiting camera's last photo it left out. Both are the whole server's, so they're sent only with the selection the check scored (every camera, or every camera of the properties that have a location); any other selection (one camera, a share key's cameras) gets `null` and 0, and its own `fit_through`. Before the
first check (a new server, or the first start after an upgrade; it runs within seconds) it's `{checked_at: null,
pending: true, eta_minutes}`, and every animal has `show_pct: false` with a `pct_note` that says "Checking the forecast
against your photos… (about N min)". A forecast stored by an older version is sent the same way until it's rebuilt,
so its uncalibrated percentages are never shown.

`pending: true` is also there (with the last `checked_at` and `groups`) whenever the stored check is out of date:
after a setup change (a location, the time zone, a season date, a camera moved or logged as taken down) and after
photos came in that it didn't see (an SD card pulled late, a first import). The check then starts within seconds.
Only when it's due because of new photos and more are still being read does it wait for those first, 10 minutes
at most: then `waiting_for_photos` is how many are queued, `eta_minutes` is the most it can take (the wait and the
run), and the note says "Checking the forecast against your photos once 34 photos still being read are in (within
about 11 min)". Photos that never leave the queue aren't waited for.

`location_missing` (newer servers) is `true` when some property in the selection has no location to use: none of its
own, no default in Settings → Location & time and no camera spot (a property without the first two uses the middle of
its cameras' spots, else of every camera's). Then there's no sunrise, sunset or weather there, and animals without a
percentage say `pct_reason: "no_location"`. Which properties: `properties[].location_set`. Coordinates are never
sent; share keys see the same flag and no locations. No range is sent then either (`show_range: false`, `range`,
`pct_low` and `pct_high` null), even if the stored check's range held: no numbers next to "set the location".

`weather_off` (newer servers) is `true` when the owner turned **Use the weather forecast** off: a property with a
location then has no hours for the coming week, and its note says so with where to turn it on ("The weather
forecast is turned off, so there are no odds for the coming week: turn on Use the weather forecast in Settings →
Location & time."), not that a fetch failed. With the weather on and nothing fetched the note is "No weather
forecast available, so no odds for the coming week: the server couldn't fetch it and tries again by itself."

`notes` are said once each. The owner's to-do note about the peak of the rut ("No rut date, so the
forecast leaves the rut out. Enter one in Settings → Cameras & properties → Properties if you know it.", or naming the properties
without one when others have it) goes to the admin only, never to a share key. While a check is pending
`pct_reason` is `checking` whatever the selection (the stored verdict isn't this setup's). A selection of part of
the cameras then gets a checking note that doesn't promise it a percentage of its own; afterwards it gets the note
that percentages are checked on all cameras together.

Each window also carries its own `pct_reason` (string or `null`, the same words): with several properties in the
selection, only a window at a property that has no location says `no_location`; the others carry the reason they
would have without it. A card should prefer the window's.

`fit_hint` (string or `null`, top level, admin only): beside `fit_note`, what the owner can do when that card will
never come: "Took that camera down? Log it and the check catches up." Show it with a way to the visit log.
A share key always gets `null`, and its notes never send it to Settings or mention properties outside its view:
the reason stays, in words for someone who can't fix it.

`setup_changed` *(addition)* (object or `null`, top level): a camera was moved or put up, or a feeder's settings changed, in the last 14 days, so older counts
may not fit yet: `{date, kind, text}`; `kind` is `moved`, `installed`, `new_camera` (its first photos, with nothing logged), `feeder_on`, `feeder_off` or `feeder_times`. Show `text` as sent; no camera is named. Admin only, like the next three.

- `recalibrating` *(addition)* (object or `null`, top level): what the forecast is doing about that change: `{since, kind, days_in, days_needed (14), until, text}`; `days_in` counts days watched since.
- `freshness` *(addition)* (list, top level): how current the photos are, a row for each property: `{property_id, property, cameras, running, watched_7d_pct, last_photo, last_received, text}`.
- `event_kinds` *(addition)* (list, top level): the camera and feeder events `POST /api/v1/refills` takes here.

`hourly` *(addition)* (beside `day_chance`; object or `null`, then `hourly_note` says why): the chance of `outcome` (at least one on camera in the hour, just come or already there: not
the same as `hours[].p`, a visit beginning): `hours[{ts, pct, low, high, usual}]` in whole percents, `low` to `high` 8 times out of 10, `usual` how often that clock hour had one all season
(or `null`); `source`: `model`, or `history` when plain history did better on past weeks, with `source_text`; `confidence` (`good`, `fair`, `limited`); `usual_days`; and `held{held, of}`: how
often each 4 hours of the day in past weeks landed in the range. The owner also gets `confidence_why[]`, `current_days` (days watched since the newest change) and `changed`; a share key gets
an empty `confidence_why` and not the other two, since they'd tell when someone was at a camera.

`day_chance` *(addition)* (per animal, in `animals{g}`, `skipped{g}` and each property's `animals{g}`): the chance of at least one visit in a day, one of
the coming ones, not a certain date. `{daylight, all_day}`, each an object or `null` (under 14 days a camera ran through, or photos too old):
`pct` with `low` and `high` (8 times out of 10, from so few days), `hits` of the last `days` days (at most 21) and `season_hits` of `season_days`: what was
counted; `basis`: the same in a sentence; `property_id`, `property` (with several properties, the one where it's likeliest); and `check`: `{tested_days, method
("recent" or "season"), brier, season_brier, said, seen}`, each past day predicted from the days before it. `show_pct` doesn't rule it: it's a
separate, simpler number. Both are `null` for bucks and does alone when the owner's sorter mixes them up, and `day_note` (string or `null`, beside `day_chance`) says so. How it's made: [forecast-math.md](forecast-math.md#the-chance-for-a-day).

**Coverage** (`GET /api/v1/coverage`): `{from, to, gap_hours, cameras[], properties[], feeders[], spots[], changes[]}`. Each camera: `camera`, `name`, `property_id`, `group` (cameras
that watch the same spot share it), `state` (`running`, `waiting`: its photos may still be on the card, `signal`: no signal, as logged, `quiet`: off, or nothing came by, `off`, `removed`:
as logged, `none`: no photos) with `state_text`, `photos`, `first_photo`, `last_photo`, `last_received` (when the server got its newest one), `hours`,
`covered_pct` (of the time since its first photo), `animal_hours`, `segments[{start, end, hours}]` (running), `gaps[{start, end, hours, why ("off", "card", "signal", "unknown")}]` and
`events[{ts, kind}]`. Each property: `cameras`, `spots`, `hours`, `covered_pct`, `through`, `bridged_hours` (watched only by a camera other than its
busiest one), `segments` and `gaps`. `feeders[{property_id, changed_at, enabled, since, times, seconds}]`, newest first (`changed_at: null`: as it is now, never changed; `""`: how it was before the first change kept, since when isn't known).

*(additions)* Each camera also has:

- `reliability{outages, off_hours, unknown_hours, longest_gap_hours, photos_per_day, last_30d_pct, delay_hours, delay_p90_hours}`: its gaps, whatever the reason; their
  hours, logged as off or not known; photos for each day it ran; the share of the last 30 days it ran; and how many hours its photos took to get here (half
  of them, and 9 in 10, took no longer), for those that came in the last 4 weeks. Photos from before its first ones got here don't count for that. Too little to say: `null`.
- `delivery`: `live` (9 in 10 within 3 hours), `batches` (half take over 3 days, or most come from SD cards, or from uploads that don't follow right away), `late` (in between) or `unknown`.
- `imports[{at, photos, source, text, first, last}]`: the newest 10 ways its photos came in, newest first; `source` is `sd`, `upload`, `sftp` or `sync` (read from
  the photo folder); `first` and `last`: the oldest and newest photo in it, or `null`. `last_import{at, photos, skipped, source, text}`: the newest one that worked, or `null`.

`spots[{key, name, property_id, cameras[], hours, covered_pct, bridged_hours, last_photo, last_received, state, state_text, segments, gaps}]`: the places watched: each
group of cameras on the same spot as one, and every other camera by itself. A gap says why only when it's the same for all of its cameras.

`changes[{date, kind, camera, name, property_id, text}]`: what changed, oldest first: the cameras' events, `feeder` (fixed or serviced) and, from the feeder's
settings, `feeder_on`, `feeder_off` and `feeder_times`. Show `text` as sent. `camera` and `name` are `null` for the feeder's.

**Activity** (`GET /api/v1/activity`): what was photographed, not a forecast. `watched` hours are those at least one of the cameras ran; an hour nobody watched is never
"none came", so show `watched: 0` as not known. `pct` is the share of the watched hours with at least one such animal (`outcome` says it in words), with `low` and
`high` (8 times out of 10; `range_note` says how), all whole percents and all `null` when too few hours were watched (14 for a clock hour, 24 for the rest). Fields:

- `from`, `to`, `animal`, `name`, `animals[{key, name, visits}]` (what can be picked), `outcome`, `range_note`. What's before a year or more without a watched hour is left out.
- `clock[{hour, hit, watched, pct, low, high}]`: the 24 clock hours.
- `heatmap[{start, hits[24], watched[24]}]`: every week by clock hour; `start` is its Monday.
- `days[{date, visits, hit_hours, watched_hours}]`: every calendar day; `weeks[{start, visits, hit_hours, watched_hours, pct, low, high}]`.
- `sample{watched_hours, hit_hours, visits, days, confidence ("good", "fair", "limited"), text}`.
- `cameras[{camera, name, property_id, photos, watched_hours, hit_hours, pct, low, high, visits, photos_per_visit, night_pct, last_seen}]`: `photos`, `night_pct` (the share
  of them taken at night) and `last_seen` are of this animal. `spots[{key, name, cameras[], watched_hours, hit_hours, pct, low, high, visits}]`: cameras on one spot count once.
- `changes[]`: as in the coverage. `encounters{single, across, text}`: visits one camera saw, and those several did, which count once.

**The check** (`GET /api/v1/forecast/check`): `{checked_at, checked_through, hours_left_out, keep_days, issued_min_days, animals{g}}`. Each animal: `name`,
`show_pct`, `pct_note`, `model{feats, half_life_days}`, `weeks`, `scores` (`brier`, `bss`, `log_loss`, `auc`, ...), `honest{brier, bss, low, high, weeks}` (the skill with
the version picked on earlier weeks only, and its 95% range), `baselines{season, recent, clock}` (Brier scores of plain guesses on the same hours),
`calibration[]` (what was said against what was seen), `recent`, `day{daylight, all_day}` (each `day_chance`'s `check`) and `issued` (or `null`):
`{days, hours, enough, said, seen, brier, usual_brier, calibration[], day}`: the forecasts for the next day as they were given, scored once a camera watched it.

*(additions)* Each animal also has:

- `factors[{key, name, group, in_use, change_pct, better_weeks, weeks, verdict ("helps", "no_help", "unclear", "no_data"), text}]`: each thing tried by itself. `change_pct` is the error with
  it against without it, in percent: below 0 is better.
- `weekly[{start, said, seen, hours, error, usual_error}]`: each replayed week; `issued_weekly[{start, said, seen, hours}]`: the same for the forecasts really given.
- `by_camera[{camera, name, hours, said, seen, low, high, error, usual_error}]` and `by_spot[{key, name, cameras, ...}]`: shares, not percents; `low` and `high` are `null` with too few hours.
- `drift{state ("steady", "drifting", "unknown"), text}`; `adapted{text}` or `null`: how it adjusted after a change; `weather_tested{as_forecast_hours, as_recorded_hours}`.
- `presence{scores, honest, calibration[]}` or `null`: the same checks for "at least one on camera in the hour".

`POST /api/v1/refills` with a `ts` after now (more than a day ahead) answers 422, whatever the kind: "That date
is in the future. A visit is logged once it has happened: check the year." (for `kind: "removed"`: "That date is
in the future, so the camera can’t have been taken down then. Check the year.")

What a share key gets is worded for someone who can't change the server: "the owner’s last 9 weeks of photos",
not "your". The texts to swap are marked where the server writes them, never found by their words, so a property
named "Settings Creek" keeps its notes.

**`p: null`.** While the self-check hasn't found an animal's percentages reliable (`show_pct: false`, for example on a
new server, before about 4 weeks of photos, or for an animal whose percentages didn't come close to what happened),
its hours and windows have `p: null` and `pct: null`, and `pct_note` says why in plain words (`pct_reason` in a word). `ratio`, `q` and `heat` are still sent and the windows are still ranked best first, so a client
can show the comparison words. Older CheapHunter apps skip hours and windows without a number. The formulas:
[forecast-math.md](forecast-math.md).

**Weather attribution.** The weather in forecast responses (temperature, wind, rain, pressure, clouds) is
[Open-Meteo](https://open-meteo.com/) data under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). A
client that shows it must credit it next to it, e.g. "Weather data by Open-Meteo.com" with a link. See
[data-sources.md](data-sources.md#open-meteo-weather).

The pairing QR code holds `{"v": 1, "kind": "cheaphunter-forecast", "url", "token", "role"}`, where `role` is
`admin` or `share`. There's no QR code while `PUBLIC_URL` is unset: a share key made then comes back with `pairing` and `qr_svg` set
to `null` and a `pairing_error` message. With a plain `http://` address the pairing is made, and the response's
`pairing_warning` explains the risk.

## Storage and imports (admin only)

What the server is, its photo drive, the SFTP inbox, SD-card import, and imports as they happen. **Admin token
only**: a share key gets 403, no or a wrong token 401. These shapes are a contract with the CheapHunter app: they
don't change without a new API version. Nothing here returns a photo, a location, a password or a key (one
exception: a new SFTP inbox password, once, in the answer that makes it; see the web app's cards below).

| Route | |
|---|---|
| `GET /api/v1/admin/storage` | `{"hardware":{"model":str\|null,"is_pi":bool},"drive":{"present":bool,"label":str\|null,"fs":str\|null,"total_bytes":int\|null,"free_bytes":int\|null,"low_space":bool},"sftp":{"enabled":bool,"port":int,"user":str\|null,"fingerprint":str\|null},"auto_import":{"enabled":bool,"supported":bool,"reason":str\|null}}` |
| `GET /api/v1/admin/imports` | `{"active":Import\|null,"recent":[Import,...]}`: the import in progress (or `null`) and the 20 most recent, newest first, the active one included |
| `GET /api/v1/admin/imports/events` | Server-Sent Events, below |
| `POST /api/v1/admin/imports/{id}/cancel` | **202** with the Import: it stops cleanly at the next file and keeps every file already copied and checked. 404 unknown id, 409 already finished |
| `POST /api/v1/admin/imports/{id}/camera` | *(addition, not needed by the app)* `{"camera": "North feeder", "remember": true}` for an SD card seen the first time (state `detected`, `camera` null): which camera it belongs to. Starts the copy, and with `remember` (the default) later inserts of that card copy by themselves. 409 if the import isn't waiting for a camera, 422 for a camera name that isn't letters, numbers, spaces, dots, dashes or underscores |

**`hardware.model`** is the board or computer model (`Raspberry Pi 5 Model B Rev 1.0`, or the PC's maker and
model), never a serial number. **`drive`**: `present` is true only for a real external drive (a device-backed
volume, see the setup guide); then `label` is its name (`CHFPHOTOS` unless `DRIVE_LABEL` says otherwise), `fs` its
format as people know it (`exFAT`, `FAT32`, `NTFS`, `ext4`), and `low_space` is true under 2 GB or 5 % free. Without
a drive every field but `present` and `low_space` is `null`. **`sftp`**: `port` is the port people connect to
(`SFTP_PORT`, 2222), `user` is `upload` once a password or key is set (else `null`), `fingerprint` the server's
host key as `SHA256:...`, the same string SFTP apps show. **`auto_import.supported`** is false while the SD-card
add-on isn't running or lacks its permissions; `reason` then says so in plain words.

**Import:**

```json
{"id": "imp_1a2b3c4d5e6f", "source": "sd", "card_label": "TRAILCAM", "camera": "North feeder",
 "state": "copying", "files_total": 240, "files_done": 51, "files_skipped": 12, "files_failed": 0,
 "bytes_total": 812000000, "bytes_done": 201000000, "rate_bps": 21000000, "eta_s": 29,
 "started_at": "2026-10-03T14:02:11+00:00", "finished_at": null, "error": null, "safe_to_remove": false}
```

- `source`: `sd` (a card in the server), `sftp` (uploads over the SFTP inbox; one connection is one import) or
  `upload` (a batch from Upload photos, below; `card_label` then says where the photos are saved).
- `state`: `detected` (an SD card is in; if `camera` is `null` it waits for the camera to be picked) → `copying` →
  `verifying` → `done`, or `failed` / `cancelled`. An SFTP import is `copying` while files arrive, `verifying` while
  they are sorted into the library after the connection closes, then `done`.
- `files_done`: new files copied and checked (size and SHA-256 read back from the drive); `files_skipped`: files
  the library had already (same content); `files_failed` *(addition)*: uploads only, files that weren't added
  (not a photo, too big, or not saved). `files_total` and `bytes_total` are `null` until known (an SFTP upload
  in progress). `rate_bps` and `eta_s` only while `copying`, else `null`.
- `started_at`, `finished_at`: ISO 8601, UTC.
- `error`: plain words for the user, never a path or a secret. A `cancelled` import may carry one too (a card
  taken out before it was copied).
- `safe_to_remove`: for SD cards, true when the card isn't mounted (before the copy starts, and after it ends and
  the card was let go). Always false for SFTP.

**Server-Sent Events.** `GET /api/v1/admin/imports/events` (`text/event-stream`, `Cache-Control: no-cache`,
`X-Accel-Buffering: no`, so it works behind Nginx Proxy Manager and other proxies) sends:

```
retry: 5000

event: import
data: {Import}

event: ping
data: {}
```

An `import` event comes on every state change of any import, and at most once a second per import while it copies.
The import in progress, if any, is sent right after connecting. `ping` comes every 15 seconds when nothing else
does. Send the token in `Authorization` (or the web app's cookie: the browser's `EventSource` sends it on the same
origin).

**CORS.** These routes (`/api/v1/admin/storage`, `/api/v1/admin/imports...`) answer browsers on the CheapHunter
app's own WebView origins, `https://localhost` (Android) and `capacitor://localhost` (iOS), plus any in
`ALLOWED_ORIGINS`: the preflight (`OPTIONS`) is answered, `Access-Control-Allow-Origin` echoes the exact origin
(never `*`), `Access-Control-Allow-Headers: Authorization`, `Vary: Origin`, and no `Access-Control-Allow-Credentials`
(the API uses the bearer token, not cookies). Any other origin gets no CORS headers. The token is still required.

**The web app's cards** (Settings → Photos & storage → Keep photos on this server: Storage, SFTP inbox, SD-card import).
Admin only like the rest; not part of the app's contract, so they may change with the web app.

| Route | |
|---|---|
| `GET /web/api/admin/storage` | `{"hardware", "drive", "sftp":Sftp, "sd":Sd, "cameras":[camera ids], "source", "upload_reminder"}`: `hardware` as above; `drive` as above plus `health`, `health_text`, `where_total_bytes`, `where_free_bytes`, `where_low_space`, `library`, `inbox`, `library_source`, `uses_library` and `keeping` (see **Photos in the web app**); `source` is the photo source's spec |
| `PUT /web/api/admin/sftp` | `{"enabled": bool?, "mode": "upload"\|"readwrite"?}` (either or both; any other `mode` is 422): turn the SFTP inbox on or off, and say whether it's upload-only or can also read and delete inside the inbox. Answers Sftp. Turning it on the first time (no password and no key yet) makes a password and returns it once as `password`. If the inbox is on but didn't start, `error` says why |
| `POST /web/api/admin/sftp/password` | Make a new password (the old one stops working, and open SFTP connections are closed). Answers Sftp with `password`, shown this once |
| `DELETE /web/api/admin/sftp/password` | Remove the password, so only keys sign in (open connections are closed). 409 while no key is saved ("add a key first, or there would be no way to sign in"). Answers Sftp |
| `POST /web/api/admin/sftp/keys` | `{"key": "ssh-ed25519 AAAA… name"}`: add one public key (one line, at most 16,384 characters; ten keys at most; the same key again replaces itself). 400 with the reason for anything that isn't a public key, or an eleventh key. Answers Sftp |
| `POST /web/api/admin/sftp/keys/remove` | `{"fingerprint": "SHA256:…"}`: remove that key (open connections are closed). 404 "no such key". Answers Sftp |
| `PUT /web/api/admin/sdcard` | `{"enabled": bool}`: turn SD-card import on or off (the `sd_import` setting). Answers Sd |
| `POST /web/api/admin/sdcard/forget` | `{"card_key": str}` (from `cards`): forget which camera a card belongs to, so its next insert asks again. 404 "no such card". Answers Sd |

**Sftp:** `{"enabled", "mode", "port", "user": "upload", "has_password", "keys": [{"fingerprint", "type",
"comment"}], "set_up" (a password or a key exists), "fingerprint" (the server's host key, `SHA256:...`), "running",
"error", "warning" (the home-network-only note), "folder": "/"}`, and `"password"` only in the answer that made it.
The password's hash, and the keys themselves, are never returned. **Sd:** `{"enabled", "supported", "reason",
"cards": [{"card_key", "camera", "label"}]}` (`supported` and `reason` as `auto_import` above; `cards`: the cards
whose camera is remembered).

## Storages, folders and cameras (admin only)

The web app's **Folders & cameras** card. The server reads every storage at the same time; a photo is known by its
storage and its path there. **Admin token only**: a share key gets 403 from every one of these routes (they aren't
on the share allowlist), no or a wrong token 401. No answer holds a password, key or sign-in: a storage is named in
plain words (`where`, `name`, `detail`); `GET /web/api/admin/sources` also gives each one's `spec` (`local:/folder` or
`rclone:<connection>:<folder>`).

| Route | |
|---|---|
| `GET /web/api/admin/folders?fresh=false` | `{"storages":[Storage], "cameras":[{camera, name, property, photos, sd_card}], "show_default":bool, "default":id, "default_note":Note\|null, "imports_waiting":Waiting\|null, "fingerprints":{…}, "library":{spec, added}}` (`fingerprints` as in `GET /api/v1/status`). Top folders are listed at most once a minute (`fresh=true` lists again). The top of a storage (folder `"/"`, `"top":true`: loose photos, dated folders and a memory card's DCIM/100MEDIA folders there; a real folder named `main` is a camera folder like any other) has no row when it holds no photos now, and `"waiting":true` (with `camera` null, `read` false) while its photos wait for the owner to pick their camera. Each storage's top waits for its own pick |
| `POST /web/api/admin/folders` | `{"folders":[{"storage":id, "folder":"creek", "read":true, "camera":"water"\|null, "new_name":"Back forty"\|null}]}`: check or uncheck folders and pick each one's camera (`camera` null: the one named like the folder; `new_name`: a new camera with that name). Photos already here move to the camera picked and keep their results. `{"moved", "cameras_added", "cameras_removed", "read_on", "read_off", "overview"}`; 409 with the reason for an unknown storage, folder or camera, or for the top of a storage checked with no camera; 503 "Not saved: …" when a sync or a storage change keeps it from starting within 30 s (nothing changed) |
| `POST /web/api/admin/storages` | `{"source":"rclone:nas:trailcam", "default":false}`: read one more storage too; its folders start read. Tested first (422 like `sources/test`) |
| `POST /web/api/admin/storages/{id}/stop` · `/start` | Stop reading a storage (its photos stay), or read it again. 409 for the only one read |
| `POST /web/api/admin/storages/{id}/default` | Make it the default storage |
| `POST /web/api/admin/storages/{id}/remove` | `{"photos":"keep"\|"remove"}`: stop reading it for good, keeping its photos and results here or removing them. 409 for the only one read |
| `POST /web/api/admin/storages/note/seen` | The owner has read the note about the default moving: it goes |
| `GET /web/api/admin/storages/{id}/tidy` | The offer to move loose photos at the top into a folder (tidy.py): `{"scan":Scan\|null, "scanning", "writable", "problem", "where", "accepted", "warning":Warning\|null, "default_folder", "cameras", "job":Job\|null, "dismissed"}`. `warning` is the write warning (as for uploads) while it isn't accepted for that storage |
| `POST /web/api/admin/storages/{id}/tidy/scan` | Look at the top again (reads only); answers like `GET …/tidy` |
| `POST /web/api/admin/storages/{id}/tidy/start` | The owner's yes: `{"folder":"Unsorted 2026-12-22", "camera":id\|null, "new_name":str\|null, "existing":false, "warning":{"accept":true,"version":N}\|null}`. `existing:true` moves them into a camera folder that's already at the top (they join its camera; `camera`/`new_name` are ignored; 409 for a folder that isn't there or isn't read). Writes to the storage: each photo and trail-cam video (`.mp4`, `.avi`, `.mov`… any case; videos aren't analyzed) copied into the folder, checked (size and SHA-256), then the original deleted; never over a file that's there. `{"job":Job, "overview"}`; 409 `{"detail", "needs_ack":true, "warning"}` until the write warning is accepted, 409 `{"detail", "read_only":true}` where the server can't write, 409 for a new folder whose name is taken, a date or card folder name, or another move not finished; 422 for a name that can't be a folder |
| `POST /web/api/admin/storages/{id}/tidy/stop` · `/resume` | Stop after the photo being moved (`{"job", "overview"}`), or go on (`{"warning":…\|null}` → `{"job"}`). A move cut short by a restart goes on by itself |
| `POST /web/api/admin/storages/{id}/tidy/dismiss` | Leave them where they are: the offer isn't shown by itself again |
| `GET /web/api/admin/copies?camera=id` | A camera's files that are copies of photos already counted: `{"camera", "total", "items":[{"id", "path", "name", "size", "ts", "kept":{"id", "path", "name"}}], "more", "waiting":[str], "stays":[{"path", "name", "reason"}], "read_only":[{"message", "files":[path]}], "warning":Warning\|null}`. `items` can be deleted (the same SHA-256 as `kept`, in the same storage, and the server can write there; 500 at most, `more` counts the rest). `stays`: in another storage, not compared yet, or only the same time and size. `waiting`: files that may still have a passing name (`*.chf-copy`) because the storage stopped answering, in plain words |
| `POST /web/api/admin/copies/delete` | The owner's yes: `{"ids":[1 to 20 photo ids], "warning":{"accept":true,"version":N}\|null}` → `{"deleted":[ids], "skipped":[{"id", "name", "reason"}], "problem":str\|null}`. Each pair is read again and compared byte for byte, and anything that isn't exactly right is skipped (copies.py). Final: there's no undo. 409 `{"detail", "needs_ack":true, "warning"}` until the write warning is accepted, 409 while photos are being moved |

Each answers `{..., "overview"}` (as `GET /web/api/admin/folders`); 404 for an unknown storage.

**Storage:** `{"id", "kind", "short", "where", "name", "detail", "default", "enabled", "state", "last_ok",
"down_since", "error", "photos", "writable", "folders", "folders_more", "listed", "list_error"}` (and `"spec"` in
`GET /web/api/admin/sources`). `kind` is
`library`, `local`, `smb`, `sftp`, `webdav`, `nextcloud`, `owncloud`, `s3`, `b2`, `drive`, `onedrive` or `link`;
`short` is the name in front of each folder (`NAS`, `NAS 2`), `where` the box's heading (`On your NAS (SMB)`);
`state` is `ok`, `waiting` (not read yet), `down` (not answering since `down_since`, `error` in plain words),
`paused` or `stopped`; `writable` whether imports and uploads can go there. Each folder:
`{"folder", "top", "name", "place", "photos", "copies", "read", "camera", "camera_exists", "waiting",
"new_camera_name", "in_storage", "new"}` (`place` like `NAS › creek`; `copies`: files left out as the same bytes as a
photo counted already; `in_storage` false for a folder that's only in the database now). Each storage also has
`"top_there"` (its top holds photos now) and `"tidy"` (`{"scan", "scanning", "dismissed", "writable", "problem",
"accepted", "warning", "default_folder", "job"}`, null for a stopped storage). **Scan:** `{"photos", "videos", "bytes", "loose",
"dated":[names], "card":[names], "other_files", "first", "last", "cut", "error", "scanned_at"}` (dates by file date).
**Job:** `{"id", "storage", "folder", "camera", "state":"running"|"stopped"|"done"|"failed", "error", "total", "done",
"skipped", "failed", "left", "videos", "videos_done", "bytes_total", "bytes_done", "failures":[{"path", "error"}], "created_at",
"finished_at"}`.

**The default storage.** Exactly one storage is the default; with one storage it's that one (`show_default` false).
New SD-card imports, SFTP-inbox photos and uploads with no `storage` go there. When it's removed or stopped, the next
storage that can take writes becomes the default, and **Note** `{"message", ...}` says so until it's seen.
Imports are held on the server only until they're sent there (`rclone copyto --ignore-existing`, the size checked on
the storage, then the server's copy deleted). **Waiting** `{"waiting": files, "problem": str|null, "sent": int,
"where": str|null}`: `problem` in plain words when the default can only be read, isn't answering, its write warning
isn't accepted yet, or a send failed. Nothing is deleted until it's on the storage.

`GET /api/v1/status` adds `storages` (each Storage without `spec` and its folders), `imports_waiting` (Waiting, or null),
`default_note` (Note, or null) and `waiting_for_camera` `{"total": photos, "storages": [{"storage": id, "photos": n}]}`:
photos at the top of a storage (loose there, or in dated folders there) that aren't read until the owner picks their
camera in Folders & cameras, counted from each storage's last listing (only storages with some; `total` 0 when none).
`fingerprints` `{"total", "done", "left", "waiting", "finished"}`: the one-time job that reads photos processed before
the server kept a fingerprint (SHA-256) of each, so one moved and renamed in a storage is still known: processed photos
of the storages there (`total`), those with a fingerprint or left out after a few failed reads (`done`), `left`, and of
those, `waiting` on a storage that can't be read now. `finished` true once `left` is 0 (new photos get theirs when
they're processed). It reads only while the server is otherwise idle, slowly, and never writes to a storage.
All additive: an older app ignores them. `GET /web/api/admin/sources` adds `storages` the same way. Removing a saved
connection a storage reads from is 409.

## Upload photos (admin only)

The owner's **Upload photos** button in the web app (Settings → Photos & storage, and the Photos tab) and in the CheapHunter
app (admin pairing only). **Admin token only**: a share key gets 403 from every one of these routes (none is on the
server's share allowlist, so the central guard refuses it before the route runs; the routes check for the admin
token again), no or a wrong token 401. Users' guide: [Upload photos](install/upload/README.md). Before the first
upload to a storage the owner must accept a warning: [Giving the server write access](write-access.md).

| Route | |
|---|---|
| `GET /api/v1/admin/uploads` | Where uploads go and what's needed: `{"target":Target,"accepted":bool,"accepted_at":str\|null,"warning":Warning,"reminder":str,"limits":{"max_file_bytes":int,"max_files":int,"max_batch_bytes":int,"types":["image/jpeg"]},"cameras":[{"camera":str,"name":str,"default":bool}],"detector_installed":bool,"connections":[{"name":str,"label":str,"detail":str}],"choices":Choices}`. `detector_installed` false: no animal models yet, so new photos are saved and wait in line. `?storage=id` answers for that storage |
| `POST /api/v1/admin/uploads` | Start a batch: `{"camera": "North feeder", "storage": 2, "files": 42, "bytes": 210000000, "warning": {"accept": true, "version": 1}}` (`warning` only needed until it's accepted for this storage). `camera`: any camera the server has, by its id (even a folder name like `Ridge Cam (2)`); else the camera whose id or name is the same apart from case, spaces and underscores (`North Feeder` is `north_feeder`), so no second camera of that name is made; else a new camera of that name. The Import's `camera` says which. **201** with an Import (`source` `upload`, state `copying`). 409 `{"detail", "needs_ack": true, "warning"}` until the warning is accepted, 409 `{"detail", "problem": true}` when uploads can't be saved (see Target), 422 for a new camera name that isn't letters, numbers, spaces, dots, dashes or underscores (or looks like a date, or is the reserved `main`), or more than `max_files` / `max_batch_bytes`, 507 when the drive is full |
| `POST /api/v1/admin/uploads/{id}/have` | Before sending: `{"files": [[name, size], ...]}` (up to `max_files`) -> `{"have": [indexes]}`, the photos this batch's camera has already (the same name and size). Leave those out: they're counted as skipped in the batch. Optional; a photo sent anyway is still skipped |
| `PUT /api/v1/admin/uploads/{id}/files?name=IMG_0001.JPG` | One photo: the file itself is the request body (`Content-Type: application/octet-stream`; no multipart). Answer: `{"name", "result", "saved_as", "message"}`, `result` one of `added`, `already`, `not_photo`, `too_big`, `failed`. 413 `{"result": "too_big"}` when `Content-Length` is over `max_file_bytes`; 400 `{"incomplete": true, "result": "failed"}` when the body isn't the `Content-Length` it announced (a connection that ended mid-photo: nothing is kept, send it again); `result` `failed` for a JPEG with no end marker (the file itself cut short, not saved); 409 `{"finished": true}` when the batch has ended (start a new one and carry on); 409 `{"read_only": true}` when the storage refused to write (the batch ends as `failed`); 507 when full |
| `POST /api/v1/admin/uploads/{id}/finish` | All sent: the Import, now `done`. The photos are already queued for the detector |
| `POST /api/v1/admin/uploads/connection` | Save with another connection (`{"name": "nas2"}`), or the photo source's own (`{"name": ""}`): one that can write to the same folder. 409 with the reason for a read-only one or one that doesn't show the same folders. Answers like `GET` |

Cancel a batch, and follow it live, like any import: `POST /api/v1/admin/imports/{id}/cancel` and the event stream
above. A batch nobody sends a photo to for 30 minutes is closed (`done` if anything arrived, else `cancelled`).

**Choices** (for "Save to"): `{"storages":[{"id", "short", "where", "name", "default", "ok", "problem"}],
"camera_storage":{"camera": id}, "default": id}`. Without `storage`, photos go to the default storage. The web app
picks the storage a camera's photos are on already (`camera_storage`, only storages that can take uploads) when
the owner picks that camera, else the default; the owner can change it.

**Target:** `{"ok", "kind", "key", "where", "problem", "becomes_source", "connection", "source_connection"}`.
Photos are saved into the photo source itself, in a folder per camera and a dated folder inside it
(`<camera>/<YYYY-MM-DD>/<name>`, like SD cards), so they're read and checked like every other photo:

- `kind` `library`: the photo source is this server's photo library (the USB drive or its own disk). If the photo
  source is an empty or missing folder (nothing set up yet), `becomes_source` is true: the library becomes the photo
  source with the first batch.
- `kind` `remote`: connected storage that can be written (SFTP, SMB, WebDAV, Nextcloud, ownCloud, S3, B2), through
  the source's connection or the one picked to save with (`connection`). The server writes with its own `rclone
  copyto` per photo, never through the read-only connection it reads photos with.
- `ok` false (`kind` null): `problem` says why in plain words: a folder the server can only read, a read-only
  Google Drive or OneDrive sign-in, a shared link, or a connection that isn't usable. Photos are never saved
  somewhere else instead.
- *(Addition)* `fix`: `null`, or for a folder the server can only read, a read-only sign-in or a shared link,
  `{"kind":"use_library", "message", "button"}`: plain words ("Your photos live in a folder this server can only
  read. To add photos from this computer, the server needs its own place to keep them.") and the button's words
  ("Keep uploads on this server"). The button is `POST /web/api/admin/storage/use-library` (the same as Settings →
  Photos → Keep photos on this server → Storage → Read photos from here): the photo library on the USB drive or the
  server's own disk becomes the default storage, and every other storage is still read, unchanged. It checks first
  that the library can be written; if not, 500 (507 when full) with a plain `detail` and nothing changed. `problem`
  keeps its words.

**Warning:** `{"version", "title", "points": [str], "accept"}`, shown word for word, with a checkbox, before the
first upload to each storage (`key`). The server refuses every upload to that storage until it's accepted, and
records the version and when. A new version must be accepted again. *(Addition)* For the photo library on the
server's own disk (`target.kind` `library`) it also has `"short": {"title", "points": [str]}`: a short notice to show
first, with the full `points` folded under Details; the same `accept` is checked and recorded.

**Each photo:** checked by its content (a JPEG image, whatever its name; anything else is `not_photo`), at most
`max_file_bytes` (64 MB), streamed to the server's own disk and never held in memory. Its name is made safe (no
folders or `..`, no hidden or odd characters, ending `.jpg`/`.jpeg`). It's kept byte for byte, so its EXIF date
becomes the photo's time as for any other photo. Nothing is ever overwritten or deleted: a name that's taken gets
a new one (`IMG_0001~2.JPG`). `already`: the same content was uploaded to this storage before, or is in the
library from an SD card or the SFTP inbox, or the server has read a photo with the same content from any storage
(under any name or camera), or a photo of that camera with the same name and size is known. An
`added` photo is queued for the detector at once. *(Addition)* `failed` with `"reason": "no_date"`: the photo has no
usable date in its EXIF or file name, so the server can't tell when it was taken. It isn't saved and sending it again
won't help; `message` says so in plain words. Show these by file name.

## Server settings in the CheapHunter app (admin only)

The app shows this web app's Settings in a screen of its own, signed in without the admin token ever reaching the
page (`appsignin.py`):

| Route | What it does |
|---|---|
| `POST /api/v1/admin/web-signin` | Admin token **in a header** (`Authorization: Bearer` or `X-API-Token`; not the web app's cookie). Answers `{"code": str, "expires_in": 60, "path": "/app-signin"}` with `Cache-Control: no-store`. The code is random (256 bits), works once, for 60 seconds; only its SHA-256 hash is kept, in memory, and a new code replaces an unused one. At most 10 codes in 10 minutes (then 429 with `Retry-After`). Share keys: 403. |
| `POST /web/api/pairing/code` | Admin (any admin sign-in, the app's Server settings included). Add another device: `{"code": "XXXX-XXXX-XXXX", "expires_in": 600, "url", "svg"}` with `Cache-Control: no-store`; `svg` is a QR code of `{"v": 1, "kind": "cheaphunter-forecast", "url", "code", "role": "admin"}` (null without a usable `PUBLIC_URL`). 12 characters of Crockford's base32 (60 bits), works once, for 10 minutes; only its hash is kept, in memory; a new code replaces an unused one. At most 10 codes in 10 minutes (429 with `Retry-After`). `DELETE /web/api/pairing/code` (admin) cancels a waiting code: `{"ok": true}`. |
| `POST /api/v1/pair/redeem` | No token. Body `{"code": str, "name": str?}` (JSON only). Swaps a pairing code for this device's own admin key: `{"token": "chd_…", "role": "admin", "device_id"}`, `no-store`. Wrong, used or expired: 400. After 10 wrong codes in 10 minutes for the whole server: 429, and the waiting code stops working. 20 devices at most (409). A device key is the admin, but is never shown the admin key and can't change it. The web app's sign-in (`POST /web/api/login`) also takes a pairing code and puts the new device key in its httpOnly cookie. |
| `DELETE /api/v1/pair` | A device key removes itself (the app disconnecting): 204. With the admin key nothing happens. |
| `GET /web/api/devices`, `DELETE /web/api/devices/{id}` | Admin. The added devices (`device_id`, `label`, `created_at`, `last_used_at`, `this`; never the key) and `code_left` (seconds the waiting code still works). Remove one: it stops working at once, its Server settings sessions too. |
| `DELETE /api/v1/admin/web-signin` | Ends every app session and any unused code: `{"ended": n}`. The app calls it when the screen closes, when it disconnects and when it connects with another key. |
| `POST /app-signin` | No token. Form body `code=...` (never a query string), optionally `&section=location` (a plain lowercase word: the Settings section to open; anything else is ignored). A good code: 303 to `./#settings` or `./#settings/<section>` (no code in it) and an httpOnly, SameSite=Strict cookie `chf_app` (Secure over https) holding a new session id, kept on the server only as a hash, for at most an hour. Anything else: 400 with a short "sign-in has expired" page. |

An app session is the admin for the web app and the API it calls, with two exceptions: `GET /web/api/pairing` sends
no token and no QR code (`{"token": null, "svg": null, "in_app": true, ...}`), and `POST /web/api/pairing/rotate` is
409. `GET /web/api/config` says `"in_app": true` for an app session (false otherwise), so the web app leaves out its
**Connect your phone** button there. The session id works only as that cookie, never as a header token. A new admin token, signing out of the web app
and restarting the server end app sessions too. Codes and session ids are never logged.

## Check for new versions (admin only)

The setting `update_check` (`UPDATE_CHECK`, off by default; `updates.py`). While it's on, the server asks GitHub's
releases API for the newest version once shortly after it starts and then once a day ([data-sources.md](data-sources.md#github-releases-api-update-check));
off, it contacts nothing. It never installs anything.

| Route | What it does |
|---|---|
| `GET /api/v1/status` | Also: `update_check` (bool, the setting), `update_available` (bool: a release newer than `version`), `latest_version` (`"X.Y.Z"` or null), `checked_at` (local time of the last good answer, or null) and `release_url` (that release's page on GitHub, or null). With the setting off, all but `update_check` are false or null. |
| `GET /api/v1/admin/update-check` | The same five fields and `version`: for the CheapHunter app's switch. |
| `PUT /api/v1/admin/update-check` | `{"enabled": bool}`: turns the setting on or off (saved like any web-app setting, also `PUT /web/api/admin/settings {"update_check": bool}`). Answers the same fields. |

Share keys get 403 on all three. The ETag and backoff the server keeps are never returned.

## First-run setup

A new server is **closed until it's set up**. Until the first setup step is done (or `API_TOKEN` is set, or an
`api_token` file or data from an older version exists), it answers only:

| Route | |
|---|---|
| `GET /api/v1/health` | as always |
| `GET /setup` | the setup page (no data); `GET /` redirects here, keeping the query string |
| `GET /web/api/setup/status` | `{"claimed": false, "home_network": bool, "why": str|null, "locked_seconds": int, "version"}`; once claimed: `{"claimed": true, "signed_in": bool, "owner": bool, "finished": bool|null}` (`owner`: this browser opens the owner's page, with the admin key or the CheapHunter app's session; the web app goes straight to sign-in when it's false) |
| `POST /web/api/setup/claim` | `{"code": "XXX-XXX-XXX"}`, or `{}` from the home network. 200 `{"ok": true, "how": "code"|"home network"}` makes the admin token, sets the web app's sign-in cookie and opens the server. 403 wrong code (with tries left) or not the home network; 429 locked out (`Retry-After`); 409 already set up |
| `GET /static/...`, `GET /favicon.ico`, `GET /assets/{name}`, `GET /third-party-licenses.txt` | the pages' files (no data) |
| `GET /`, `GET /account`, `GET /forecast`, `GET /forecast/{path}`, `GET /how-it-works`, `GET /howto`, `GET /howto/{path}`, `GET /patterns`, `GET /photos`, `GET /settings`, `GET /settings/{path}`, `GET /signin`, `GET /teach` | the web pages, when the build has them (`ui_build` in `/api/v1/health`): each address gives the same page, which shows that screen (no data) |
| `GET /next`, `GET /next/{path}`, `GET /old` | 307 to the plain address (`/next/settings` to `/settings`), for older bookmarks (no data) |

Everything else, `/api/v1/*` included, returns **503** with
`{"detail": "This server isn't set up yet. ...", "setup_required": true, "setup_url": "/setup"}`, whatever token
is sent. A client that gets this should send its user to the setup page. After the claim, the setup page uses these
admin-only routes besides the usual ones: `GET /web/api/setup/info` (current time zone, the zone list, location,
address, photo source, model status), `GET /web/api/setup/check-url?url=` (`{problem, warning}` for an address) and
`POST /web/api/setup/finish`. `GET /web/api/admin/timezones` lists the zones the `tz` setting accepts.
`GET /web/api/admin/species` gives the "which animals live where your cameras are" checklist
(`{"species": [{"key", "name", "hint", "on"}], "always_on": [...], "overridden", "classified", "reclassify_pending",
"last_reclassify"}`); it is saved with `PUT /web/api/admin/settings` `{"species_off": ["bear", ...]}` (deer, buck,
doe, fawn and `none` give 422), after which the server relabels the stored boxes and recounts. Admin only: share
keys get 403.

**A busy database.** Any route that changes something can also answer **503** with `{"detail": "Not saved, and nothing
was changed: the server is busy with \"Bringing in results\". Try again in a minute.", "busy": true}`, `X-Busy: 1` and
`Retry-After`: another job kept the database for the 15 seconds a request waits. Nothing of the request was saved, so
the same request can be sent again as it is. (Without `setup_required`, it has nothing to do with setup.)

**Detection models** (admin only; share keys get 403, and an unclaimed server answers 503 as above):
`GET /web/api/admin/models` gives `{"release", "title", "total_size", "source", "hosts", "installed", "files":
[{"name", "size", "sha256", "url", "what", "state", "partial"}], "job": {"state", "files": {name: {"done", "total",
"state"}}, "error"}, "detector_installed", "embedder", "classifier", "labels", "models_dir"}`, where a file's `state` is `missing`, `ok` (the
release's file), `unchecked` (right size, not hashed yet) or `other` (not the release's: your own export, or
damaged) and the job's is `idle`, `running`, `done`, `error` or `cancelled`. `POST /web/api/admin/models/download`
`{"replace": false}` starts the download from the GitHub release in the background (409 if one is running; with
`replace`, files in state `other` are replaced too); poll `GET /web/api/admin/models` for progress. The server
loads the files as soon as they're in place, with no restart. `POST /web/api/admin/models/check` hashes the files
(a few seconds) and answers the same; `POST /web/api/admin/models/cancel` stops a download (the partial file is
kept, so the next one resumes). `labels` in the answer is `{"head", "classified", "own_model", "own_model_error", "own_model_backup",
"other_model": {"boxes", "photos"}, "relabel_pending", "relabel_chosen", "max_bytes", "last_reclassify"}`:
`other_model` counts the labels made by a species head this server has never used (a restored or merged database),
which are kept as they are. `POST /web/api/admin/models/classifier` with a `classifier.json` as the request body
installs your own species model (400 with what's wrong, never the file's contents: not `{"classes", "coef",
"intercept"}`, the wrong size for the embedder, a class name that isn't plain lowercase words; 413 over
`max_bytes`); the photos are relabeled with it. `POST /web/api/admin/models/relabel` relabels the `other_model`
photos with this server's head too (409 without the embedder).

**The setup link** is stable, for clients that want to accept it (scanned from a QR code, or pasted):

```
<server address>/setup?code=<CODE>
```

- `<server address>` is the server's base URL, `PUBLIC_URL` when it's set (`https://forecast.example.com`, or
  `http://192.168.50.50:8080`), with no trailing slash and possibly a port. The path is always `/setup` at the root.
- `<CODE>` is 9 characters in three groups of 3, joined by `-`, from Crockford's base32 alphabet
  `0123456789ABCDEFGHJKMNPQRSTVWXYZ` (no I, L, O, U): 45 bits. The server ignores case, dashes and spaces, and reads
  `O` as `0` and `I`/`L` as `1`. Regex for a link: `^(https?://[^/?#]+)/setup\?code=([0-9A-Za-z]{3}-?[0-9A-Za-z]{3}-?[0-9A-Za-z]{3})$`.
- To claim from another client: `POST <server address>/web/api/setup/claim` with `{"code": "<CODE>"}`. The 200
  response doesn't include the token; it's in the `chf_token` cookie it sets (HttpOnly, SameSite=Strict, Secure on
  https). A client that keeps that cookie can then read `GET /web/api/pairing` for the pairing payload
  (`url`, `token`, `role`) the same way the setup page does.
  A change (anything but GET, HEAD and OPTIONS) signed in only by the `chf_token` or `chf_app` cookie must come
  from the server's own page: a browser request whose `Sec-Fetch-Site` is anything but `same-origin` or `none`
  (`same-site`, `cross-site`) gets 403 ("This change came from another page..."). Browsers leave that header out on
  plain `http://` to a home-network address, and old ones always do: then `Origin` (or `Referer` without it) is compared
  with the host and port the request came to (`Host`), and a change gets the same 403 only when the server is certain:
  `Origin: null` (a form on a page that hides its address), its own host name with another port, or, when it knows its address (`PUBLIC_URL`, or a proxy's
  `X-Forwarded-Host`), a page that is neither there nor on `Host`. When it can't tell (no `PUBLIC_URL`, and a proxy
  that hides the address or drops the port), the change is let through; the cookies are SameSite=Strict, so other
  sites are kept out either way. Set `PUBLIC_URL` to the address you open, and pass `Host` on, for the full check. A
  request with none of the three headers (a script) is let through. A request that carries its key in a header,
  `X-API-Token: <key>` or
  `Authorization: Bearer <key>`, isn't affected: the cookie isn't used for it. Any other `Authorization` header
  (a proxy's HTTP Basic sign-in, `Bearer` with nothing after it) carries no key, so the cookie signs the request
  in and the check applies. `/web/api/login`, `/web/api/setup/claim` and `/app-signin` aren't affected either:
  their body holds the key or code. `/web/api/logout` is always checked, since it acts on the cookie itself.
- The code works once: after a claim (or any other way of setting the server up) it is deleted, and the claim route
  answers 409.
- Wrong codes: 5 from one address or 10 from anywhere within 15 minutes lock the code for 5 minutes (429). The
  home-network claim isn't affected by the lock.

## Choosing the photo folder (admin only)

The web app's folder picker. `GET /web/api/admin/sources/browse?remote=local|<connection>&path=` lists one folder
(`{"path", "dirs", "jpgs"}`). `POST /web/api/admin/sources/test` `{"source": "local:/photos/x" | "rclone:<connection>:<folder>"}`
previews a folder without saving anything, from a quick listing (at most 60,000 files, 5 folders deep, 90 seconds):
`{"ok", "photos", "cameras": {id: photos}, "cut": bool, "camera_list": [{"id", "name", "photos", "date_folders",
"loose"}], "wrapper": null | {"folder", "source", "cameras": [...]}, "change": null | {"processed", "remap": null |
{"kind": "strip"|"add", "folder", "photos", "processed", "not_found", "clash", "cut", "mixed": [{"camera",
"from": [{"camera", "name", "property"}]}], "reason": null | "..."}}}`. `cut` means the listing
stopped early (counts are "at least"). `wrapper` is the "did you mean the folder inside?" check: no photos right in
the folder and everything inside one subfolder that holds two or more cameras. `change` is null for the current
source; `remap` is offered when the new folder is one level below (`strip`) or above (`add`) the current one.
`mixed` lists the cameras the re-map would fill from cameras on different properties, and `reason` says why it
can't be done in plain words; the web app then offers only "Process them again".
`POST /web/api/admin/sources/use` `{"source", "remap": bool}` makes it the photo source. Without `remap`, processed
photos keep their results (also ones queued to be processed again), and photos the old folder queued but never
processed are dropped (with cameras left empty by that): the next check queues what the new folder holds. With
`remap`, the photos already known are first moved to their paths in the new folder (matched by path and size, ids
kept, cameras following the new folders, empty cameras removed) and none is processed again: `{"ok", "current",
"remap": null | {"moved", "processed", "cameras_added", "cameras_removed"}}`. 400 when it can't, with nothing changed: not one
level apart, a re-mapped path would land on another photo's, or cameras on different properties would become one
camera (so a share key for one property never sees another's photos; `detail` is the preview's `reason`).

**Changing a saved connection** (Settings → Photos & storage → Photo source → Change). The connection keeps its name, so a
photo source that uses it keeps working with the new settings (it's reopened). Nothing secret is ever returned.
- Password and key connections (SFTP, SMB, WebDAV, Nextcloud, ownCloud, S3, B2; `edit: "form"` in
  `GET /web/api/admin/sources`): `GET /web/api/admin/sources/remotes/{name}` gives `{"name", "provider", "values":
  {...}, "saved": ["pass", ...]}` (the form's values that aren't secret, and which secrets are saved).
  `PUT /web/api/admin/sources/remotes/{name}` `{"provider", "fields": {...}, "clear": ["pass", ...]}` changes it: a
  secret left blank keeps the saved one, one in `clear` is removed. SFTP to another host or port needs
  `host_key_fingerprint`, as when adding. It's tested with one listing first; on failure (400) everything is put back.
  Answers `{"name", "start", "changed": [option names]}`.
- Share links (`edit: "link"`): `POST /web/api/admin/sources/sharelink/change` `{"name", "url", "password",
  "plain_ok", "accept", "disclaimer_version"}`. A new `url` (tested before the saved link is replaced) needs the
  warning accepted again; a blank `url` changes only the password. Answers `{"name", "ok", "changed", "link_changed",
  "start"}`.
- Google Drive and OneDrive (`edit: "oauth"`, with `provider`): `POST /web/api/admin/sources/oauth/start`
  `{"provider", "replace": "<name>"}` signs in again beside the saved sign-in; when `oauth/finish` succeeds, the new
  sign-in replaces it (`{"name": "<name>", "changed": true}`). Canceling leaves the saved one.

**Adding and removing a connection** (Settings → Photos & storage → Photo source; admin only, share keys get 403). Every
failure here is 400 with the reason in plain words, and never quotes a password, key, link or token. Nothing secret
is returned.

| Route | |
|---|---|
| `POST /web/api/admin/sources/remotes` | `{"provider", "name"?, "fields": {...}}`: check the form, save the connection and list its first folder as the test. `{"name", "start", "listing": {"path", "dirs", "jpgs"}}` (`start`: the folder the picker opens in). On failure nothing is kept. A name that's taken, or one kept for share links, is 400 |
| `DELETE /web/api/admin/sources/remotes/{name}` | Remove a connection with its saved sign-in, password or key: `{"ok": true}`. 409 when it's the photo source's own and still supported ("switch source first"), or when a storage reads from it (remove that in Folders & cameras first) |
| `GET /web/api/admin/sources/plain-warning?host=&kind=` | How strongly to warn about a plain `http://` address, before a password is sent to it: `{"level": "lan"\|"public", "warning"}` (`lan`: a private or local address). `kind` is kept for older pages and changes nothing. Contacts nothing |
| `POST /web/api/admin/sources/sftp/hostkey` | `{"host", "port": 22}`: the SFTP server's host key, for the owner to compare before it's trusted: `{"host", "port", "fingerprint": "SHA256:…", "key_type"}`. Only the start of the SSH handshake is made; nothing is signed in to. 400 when the address is wrong, can't be reached or isn't an SSH server |
| `POST /web/api/admin/sources/sharelink/check` | `{"url"}`: what a pasted share link is, worked out from the link alone (nothing is contacted, and the link is never echoed). A link that can be read: `{"host", "plain", "ok": true, "kind": "nextcloud", "label", "password": true}`. One that can't: `{"host", "plain", "ok": false, "kind": "signin"\|"unsupported"\|"unknown", "service", "offer": {"kind", "key"}\|null, "message"}` (`signin`: sign in to that service instead, `offer` says which). `plain`: the link is `http://`. 400 for something that isn't a whole web link |
| `POST /web/api/admin/sources/sharelink` | `{"url", "password"?, "plain_ok"?, "accept": true, "disclaimer_version": N}`: connect a public share link, only with the public-link warning accepted in its current version (`disclaimer.version` in `GET /web/api/admin/sources`; 400 otherwise). The acceptance is recorded with the connection. `{"name", "start", "listing", "kind", "label", "host"}`. 400 for an `http://` link without `plain_ok`, a wrong or missing link password, or a link that can't be read |
| `POST /web/api/admin/sources/sharelink/password` | `{"name", "password"}`: a new password for a saved Nextcloud or ownCloud share link, tested before it's kept: `{"ok": true, "changed": true}`; a blank password changes nothing (`"changed": false`). 400 when `name` isn't a share link, the link has no password, or the password doesn't work (the saved one is kept) |
| `POST /web/api/admin/sources/sharelink/accept` | `{"name", "accept": true, "disclaimer_version": N}`: accept the public-link warning (again, after a new version) for a saved share link: `{"ok": true, "accepted_at", "version"}`. A photo source paused for it starts reading again. 404 "not a share link"; 400 without `accept` or with another version |
| `POST /web/api/admin/sources/oauth/finish` | `{"url"}` (at most 4,000 characters): the address the owner's browser landed on after approving the sign-in started with `oauth/start` (`http://localhost:53682/?code=…&state=…`, pasted). `{"step": "done", "name", "provider", "start": ""}`, plus `"changed": true` when it replaced a saved sign-in (`replace`). 400 when no sign-in is waiting, the address isn't that sign-in's, the service said no, or it didn't finish in 60 seconds: start again |
| `POST /web/api/admin/sources/oauth/cancel` | Stop a sign-in that's waiting; nothing is saved. `{"ok": true}`, also when none was waiting |

## Backup, restore and results from another server (admin only)

The web app's **Backup & restore** card. **Admin only**: share keys get 403. The two uploads (`restore` and
`merge/check`) take the file itself as the request body, up to 2 GB (413 over that; 400 "choose a backup file" for
an empty body), and the backup's password, if it has one, base64-encoded in the header `X-Backup-Password`, never in
the URL. A password is used for that one request and never logged or kept. A backup that needs a password and got
none, or got the wrong one, is 400 `{"detail", "password": "needed"|"wrong"}`; a file that isn't a backup of this
server is 400 with the reason.

| Route | |
|---|---|
| `POST /web/api/admin/backup` | `{"password": ""}`: a backup as a download (`application/octet-stream`, `Content-Disposition: attachment`, `Cache-Control: no-store`), the same file as `chforecast backup` without the models: `forecast-backup-<date>-<time>.tar.gz`, or `.tar.gz.enc` encrypted with the password. 400 for a password under 8 characters or over 1,024; 500 "couldn't make the backup: …" |
| `POST /web/api/admin/restore` | Replace everything on this server with an uploaded backup. Needs the header `X-Restore-Confirm: replace-everything` (400 without it). The file is checked completely first; nothing of the running server is touched until it restarts and puts the backup in place. `{"ok": true, "restarting": bool, "run": text, "files": [names], "token_changes": bool, "env_token": bool}` (`restarting`: the server restarts by itself now; `run`: this run of the server, as in `/api/v1/health`, which says another one after the restart; `token_changes`: the backup's admin token replaces this server's; `env_token`: `API_TOKEN` is set, so the token stays). 409 while another restore runs or one waits for the restart |
| `GET /web/api/admin/merge` | Bringing in results from another server: Merge, `{"state": "idle"\|"running"\|"done"\|"failed", "id", "done", "total", "preview":Preview\|null, "summary":Summary\|null, "error"}`. `idle` with a `preview` is a checked file waiting; `done` and `total` count photos while `running` |
| `POST /web/api/admin/merge/check` | Upload another server's backup and see what it would bring in. Nothing changes yet. Answers Merge with `id` and `preview`. 409 while a merge runs. A checked file is forgotten when the server restarts |
| `POST /web/api/admin/merge/apply` | `{"id": "<32 hex characters, from the check>", "add_unseen": false}`: bring the checked file's results in, in the background (poll `GET /web/api/admin/merge`; it's also a `merge` job in the status's `jobs`). `add_unseen` also adds photos this server hasn't found yet, as processed. Answers Merge (`running`). 409 while one runs, or when `id` isn't the checked file's ("check the file again first"); 400 for a malformed `id` (not 32 lowercase hex characters) or one that's missing |
| `DELETE /web/api/admin/merge` | Forget the checked file (it's deleted) and the last result. Answers Merge (`idle`). 409 while a merge runs |

**Preview:** `{"photos_in_file", "match" (photos here that are queued or failed, with the same path and size: their results come in), "already" (processed
here already), "different" (the same path, another size: left alone), "unseen" (not found here yet),
"not_processed", "add_unseen", "path_change": {"kind", "folder"}|null, "cameras_to_add": [{"id", "name"}],
"properties_to_add": [names], "camera_locations_to_fill": [camera ids], "schema", "with_unseen":
{"cameras_to_add", "properties_to_add"}}` (`with_unseen`: what `add_unseen` would add). **Summary:** the preview's
counts plus `{"merged", "duplicates", "boxes", "embeddings", "needs_models", "changed_meanwhile", "cameras_added",
"properties_added", "at"}`. A merge never brings in settings, tokens, share keys or sign-ins. If it fails, `error`
says so in plain words; what was brought in before stays, and checking the file again and applying it finishes the
rest.

## Gallery

Every processed photo, animals or not, newest first. Exact copies and files that couldn't be read are left out. A
Standard share key gets 403 on every route here, with the `photos` scope or without
([legal review](legal-review-shared-photos.md)). The routes only read: none changes or deletes a photo.

A [Privileged share key](#privileged-share-keys) with `gallery` reads the list, the days, the animals, `thumb` and `full`; with
`save` also `clean`, `original` and `POST /api/v1/gallery/zip`. It gets only its own cameras' photos, without the ones
with a person or vehicle (unless it has `people`), and the days, totals and animals count only those. Any other photo's id is a
403 (a zip leaves it out, and is a 404 with nothing to put in it), and another camera's name in `camera` matches
nothing. `size` is `null`. Everything is sent `no-store`, and
`original` and the zip hold the clean copies, named for the time (`trail-photo 2026-11-02 06.41.jpg`), never the untouched file. The one-use
zip address is the admin's only: a share key sends the POST.

| Route | |
|---|---|
| `GET /api/v1/gallery?limit=120&cursor=&camera=&until=&animal=` | A page: `{"photos": [{"id", "ts", "camera", "size", "w", "h"}], "next": "<cursor>"\|null}`, by time and then id, newest first. `ts` is `null` for a photo without a usable date: those come after every dated one. `camera` can be `null`; `size` is the file's size in bytes; `w` and `h` (the picture's size) are `null` for now. `limit` is 1 to 200. `cursor` is the `next` of the page before, and nothing else. Repeat `camera` for several cameras (one that doesn't exist matches nothing). `until` (`YYYY-MM-DD`) starts at that day and goes older, then the undated ones. `animal` is a `key` from `/gallery/animals`: only its photos, and the answer repeats it as `"animal"` (a server from before it ignores the parameter and doesn't); a `cursor` works with any filter. Anything else, also an animal this server doesn't know, is a 422 with a plain message |
| `GET /api/v1/gallery/days?camera=&animal=` | `{"days": [["2026-11-02", 37], …], "undated": 4, "total": 12345}`, newest first: how many photos `GET /api/v1/gallery` lists for each day |
| `GET /api/v1/gallery/animals?camera=` | The choices for `animal`, with their photos: `{"animals": [{"key": "buck", "name": "Buck", "photos": 212}, …]}`. What a photo counts as is the season log's: corrections win, false detections and repeats don't count, a photo with two animals is in both. All deer (`deer_all`) and the deer kinds first, then the others with the most photos; `none` (No animal); for the admin only, `people` (People or vehicles). One with no photos is left out |
| `GET /api/v1/gallery/{id}/animals` | The admin only. For **Wrong animal?** on the open photo: `{"animals": [{"label", "name", "count", "confidence", "id_source"}], "said": "Not an animal"\|null, "fixable": true, "visit": {"group", "start", "end", "cameras", "photos"}\|null}`. `fixable`: the detector found something `POST /api/v1/corrections` can work on. `visit`: its season log card, when that has more photos (send it as a `card` target). A share key gets a 403 |
| `GET /api/v1/gallery/{id}/thumb` | The whole photo as a small JPEG, 360 px on its long side. Kept on the server's data volume (at most 500 MB, the least seen go first) |
| `GET /api/v1/gallery/{id}/full` | The whole photo, at most 1600 px on its long side |
| `GET /api/v1/gallery/{id}/clean` | The photo at full size (one over 64 megapixels at half), written again from its pixels: no GPS, camera serial number or other hidden details. For sharing, and for zooming in |
| `GET /api/v1/gallery/{id}/original` | The untouched file, hidden details included, as a download under its own name |
| `POST /api/v1/gallery/zip` `{"ids": [1, 2]}` | The untouched files of 1 to 50 photos the owner picked as one zip, made while it's sent. Two with the same name become `IMG_0001.JPG` and `IMG_0001 (2).JPG`. Photos that couldn't be read are listed in `Photos not included.txt` inside it. Two zips at once at most: a third is a 503 |
| `POST /api/v1/gallery/zip/link` `{"ids": [1, 2]}` | `{"url"}`: an address a browser can download that zip from by itself, once, within 2 minutes |
| `GET /api/v1/gallery/zip/{key}` | That download. It needs the admin's sign-in like every route here: the address alone opens nothing. 404 when it's used or too old |

`thumb`, `full` and `clean` are re-encoded, so they carry nothing hidden. A photo that can't be shown is an error with a
plain `detail`, never a stand-in picture: 404 when it isn't in the gallery or its file is gone, 415 when the file is
damaged, 503 when its storage can't be reached now (or more than 300 small pictures wait: try again).

## Teach (admin only)

The web app's **Teach it** page: the owner labels cropped animals, and the server trains a correction on top of its
species model. **Admin only**: share keys get 403 on every route, and the photos go only to the owner's own browser.
Every route but the crop image answers 409 until the detector and embedder are installed.

| Route | |
|---|---|
| `GET /web/api/teach` | Teach: `{"counts": {label: n}, "labelled" (all but skips), "recommend_per_class": 30, "min_per_class": 3, "good_per_class": 100, "ready", "good", "can_train" (two kinds the model has a class for, with at least `min_per_class` labels each), "model" (the image model's name), "head", "classes", "species_off", "embedded", "to_embed", "trained": {…}\|null (the last training: `trained_at`, `labels`, `n`, `summary`, `estimate`…), "other_model": {"boxes", "photos"}, "reclassify_pending", "last_reclassify"}` |
| `GET /web/api/teach/next?limit=12&skip_photos=12,57` | The next animals to label (1 to 48), deer first and the least sure first, one per camera and hour: `{"crops": [{det_id, photo_id, ts, camera, guess, guess_prob, deer_prob}]}`. `skip_photos` (optional): photos to leave out, such as ones passed over or that couldn't be opened; anything in it that isn't a number is ignored. A second box on an animal already labeled isn't offered |
| `GET /web/api/teach/crop/{det_id}?view=…&outline=1` | That animal in its photo, as a JPEG without the file's hidden details, never scaled up. The box is always whole, with 40% of its size around it as far as the photo goes. `view`: left out, that animal (longest side up to 960 px); `all`, every counted animal of the photo (1600); `photo`, the whole photo (1920); `small`, a small square for lists, never outlined (360). A light outline marks the animal; `outline=0` leaves it out. Header `X-CHF-Area: x,y,w,h` (not with `small`): the part of the photo the picture shows, 0 to 1, so a page can draw the outlines itself: a box is at `(x - area.x) / area.w` across the picture. `Cache-Control: private`. 404 "no such box"; 503 with `detail` in plain words when the photo can't be opened now (gone, damaged, its storage offline, or the box is outside the photo): neither is kept by the browser, and a page moves on to the next photo |
| `POST /web/api/teach/label` | `{"det_id": n, "label": L}`: `L` is `buck`, `doe`, `fawn`, `deer`, `notdeer` (an animal, not a deer), `none`, `skip`, or one of `classes`. A species or `none` counts at once (the photo is counted again); `notdeer` and `skip` only teach. A second label for the same box replaces the first. Answers Teach. 422 for an unknown label, 404 for a box that doesn't exist or has no fingerprint yet |
| `DELETE /web/api/teach/label/{det_id}` | Take a label back: the box says what the model said before, and the photo is counted again. Answers Teach (also when the box had no label) |
| `DELETE /web/api/teach/labels` | Take every label back, the same way. Answers Teach |
| `POST /web/api/teach/train` | Train on every label, use the result at once, and relabel the stored boxes in the background. Answers Teach plus `"result": {"trained_at", "labels", "n", "base_kind", "estimate", "summary" (how it did on labels it didn't train on, in plain words), "C", "embedder"}`. 400 with fewer than 3 labels each of two kinds |
| `POST /web/api/teach/revert` | Back to the model as it was before any training (the starter, or your own `classifier.json`); the labels stay, and the stored boxes are relabeled in the background. Answers Teach |

`GET /web/api/teach/photo/{id}` (one photo's animals, asked about one after the other) is in the first table.

## Settings, signing out and thumbnails (the web app)

| Route | Who | |
|---|---|---|
| `GET /web/api/admin/settings` | admin | Settings: `{"values": {setting: value}, "env": {setting: value from the environment}, "overridden": [settings saved here], "env_names": {setting: "ENV_NAME"}, "tz", "location_used": {"source" (`"cameras"`: the middle of the camera spots), "lat", "lon"} (the location properties without their own use, rounded to 0.01°), "warnings": {"public_url": str\|null, "env": […] (settings in the environment that can't be used)}, "recount": {"pending", "last"}}`. `PUT /web/api/admin/settings` with any of the settings saves them and answers the same |
| `DELETE /web/api/admin/settings/{key}` | admin | Put one setting back to what the environment (or the default) says, and act on it like any change. Answers Settings. 404 "not an editable setting" for a `key` that isn't in `env_names` |
| `POST /web/api/logout` | no token | Sign this browser out of the web app: its sign-in cookies are deleted, `{"ok": true}`, also when it wasn't signed in. A browser added with a pairing code has its device key removed from the server too, and an app session (Server settings in the CheapHunter app) is ended. The admin token itself keeps working |
| `POST /web/api/thumbs/warmup/cancel` | admin | Stop the background thumbnail job (the `thumbnails` job in the status's `jobs`): `{"cancelled": bool}`, false when none was running |
| `GET /web/api/photos/{id}/info` | admin | One photo's details: `{photo_id, path, camera, cam_time, ts, temp_f, ir, persons, sightings: [{label, count, confidence, id_source}]}`. 404 "no such photo". Never for a share key (403), whatever its scopes |

## Database

The database is brought up to the current schema (version 20) on start, one step at a time, in place. The
version-2 step (properties) migrates a version-1 database: every camera, visit and refill goes to property 1 ("Main property", renamed freely), the single feeder
row becomes property 1's feeder, and the weather cache is dropped and refetched per location on the next forecast
rebuild (needs network access and `WEATHER_ENABLED`).

The only `/api/v1` routes that serve photos are the [Gallery's](#gallery), for the admin and a Privileged share key that has it. The web app's own photo routes (`/web/api/photos/...`) do, so you can look
at your photos on your own server: for the admin (the token or the web app's sign-in cookie), and for a share key only
with the opt-in `photos` scope ([Share keys with photos](#share-keys-with-photos)).

