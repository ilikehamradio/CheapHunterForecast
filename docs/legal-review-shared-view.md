# Legal review: the shared view shows the owner's page

Back to the [README](../README.md) · [API](api.md) · [User guide](howto/open-a-share-key-you-were-given.md) ·
[Legal review of shared photos](legal-review-shared-photos.md)

The review the project's rules ask for when a share key can read more than before. **It isn't legal advice.** Laws
change, and they differ by state, season, species and land type.

> **Names on screen now:** the share form calls these choices **Best times to hunt** (the forecast scope), **Which days
> animals came** (Activity) and **Trail-camera photos** (Include photos). Checking photos also turns on Which days animals
> came, after its own state-law note; photos stay off by default and still need their warning accepted. Nothing
> else about the review changed.

> **Privileged keys:** a key for the property's owner can also be given patterns apart from the season log, camera places,
> the Gallery and photos with people. See [the review of shared photos](legal-review-shared-photos.md#privileged-keys).
> This page describes a Standard key.

## What changed

- A share key signed in on the web page used to get a short page of its own: the forecast and, with Activity, the
  last 14 days of visits as text. It now gets the owner's own page, read-only: the same banner, status cards,
  week grid, and with Activity the season log, patterns and bucks charts for the whole season.
- For that, one more route is open to share keys: `GET /web/api/season` (any valid key), through the same central
  allowlist (`access.SHARE_ROUTES`) checked before every route. Everything else stays 403 for a share key.
- Nothing new is pushed, polled or sent anywhere. Photos are unchanged: opt-in per key, with the owner's accepted
  warning ([legal review](legal-review-shared-photos.md)).

## What a share key gets, and doesn't

| | |
|---|---|
| **Only its own cameras** | The server builds the key's answer from scratch (`web.share_season`): only the key's cameras and the properties they're on. Naming any other camera or property, even one that doesn't exist, is 403. A key whose cameras moved away gets nothing, never every camera. |
| **No owner-only data** | No camera or property notes, clocks, offsets or locations, no server version or status, no photo paths or source, no tokens or other keys. Sun times and daily weather are shown, as the forecast already did (weather points are rounded to about 10 km). |
| **No people** | When people were at the camera (person detections, logged trips) is never sent: `people` is always empty. Photos with a person or vehicle in them are never sent; those visits show as text. |
| **History only with Activity** | Without the Activity scope, the key gets only what the week needs (today on). The season log, patterns and bucks charts need Activity, whose state-law notice the owner confirms when turning it on and the guest sees on the page. These are historical aggregates of the same visits Activity already shared. |
| **Photos only with Include photos** | A visit's photo id is sent only to a key with the opt-in photos permission, and only for a photo it may open: when the visit's best photo is held back, the best one of the rest. The same key gets how many photos a visit has and how many there are in all: only the ones it may open are counted. A visit with none to open stays in the log, without a photo. A key without the permission gets no photo and no count. Opening a visit lists its photos through `GET /api/v1/sightings`, which that key could already read, with the same limits. |
| **Held-back photos stay unknown** | `GET /api/v1/visits` and `/api/v1/sightings` say nothing about a photo held back for a person or a vehicle in it. A key with photos gets sightings and visits worked out from the photos it may open only: no sighting without a photo, no count, time or animal that gives another one away. A key without photos gets no photo count. |
| **Labels kept simple** | How a sighting was labeled says only *checked* or *model*, nothing about the models behind it. |
| **Feeder times** | The feeder's drop times show on the week grid, as on the owner's page; the forecast already told share keys a feeder was in. The page keeps "check your state's rules on baiting". |
| **Read-only, load on open** | Settings, Teach, the Cameras table and every button that changes something are left out of the page, not just hidden, and the server refuses their routes. The page loads once when opened (or when the cameras are changed): no timer, no live updates. |

## Checklist (the project's legal review rules)

1. **No owner data:** no landowner or other people's data is requested, stored or shown. Property and camera names are the owner's own labels; notes and locations are stripped. Low.
2. **Data source terms:** no new source. The Open-Meteo attribution (CC BY 4.0) is in the shared view's footer. Low.
3. **Third-party sites:** none added. Low.
4. **Licenses:** no new dependency. Low.
5. **Service usage:** no new outside service. Low.
6. **Location and personal data:** no coordinates beyond the forecast's sun times; no people at the camera; no secrets in responses (tested). README privacy wording updated. Low.
7. **Hunting laws:** history is behind the Activity scope and its notice, photos behind the opt-in photos permission and its warning, and nothing is live-pushed. The "check your state's regulations" notes stay. Low.
8. **Trademarks:** none. Low.

## Outcome

Risk: **low**. Revisit if the shared view ever updates live, sends notifications, or shows people, locations or
notes.
