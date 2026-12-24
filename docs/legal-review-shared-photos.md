# Legal review: share keys that include photos

Back to the [README](../README.md) · [API](api.md#share-keys-with-photos) ·
[User guide](howto/share-photos-with-a-key.md)

This is the review the project's rules ask for before trail-camera images are shown to anyone other than the server's
owner. It explains what the feature does, which laws it touches, and why it's built the way it is. **It isn't legal
advice, and the examples below aren't a complete or authoritative list.** Laws change, and they differ by state,
season, species and land type. Check your state wildlife agency's current regulations.

> **Names on screen now:** the share form calls these choices **Best times to hunt** (the forecast scope), **Which days
> animals came** (Activity) and **Trail-camera photos** (Include photos). Checking photos also turns on Which days animals
> came, after its own state-law note; photos stay off by default and still need their warning accepted. Nothing
> else about the review changed.

## What the feature does

- A share key is a read-only key the owner gives to one person. Until now it could read the forecast and, if
  allowed, recent activity as text, and never a photo.
- **Include photos** is a new permission for one key at a time. It's off for every key, including every key made
  before it existed. When it's on, the person with that key sees a small photo per visit in the web page's shared
  view and can open the full photo.

## Laws it touches (examples)

- **Trail cameras used to hunt, and sending live game information.** Several western states have limited trail
  cameras, or cameras that send images, for hunting. As we understand it, Arizona bans using trail cameras to take
  or help take wildlife; Nevada and Utah restrict trail cameras (Nevada on public land, Utah for big game during
  part of the year); Montana and others restrict using live or transmitted images or locations to hunt. Other
  states have similar or narrower rules, and some apply only to certain land or seasons.
- **Fair-chase rules.** Some states treat using electronic or real-time information about game locations to hunt
  as unlawful, whoever sends it.
- **Privacy.** Photos can show people, vehicles and number plates, and photo files can hold a GPS position and
  camera serial number. State privacy laws (for example California's CCPA) and protected-person address laws (for
  example New Jersey's Daniel's Law) are about data on other people; this server keeps none and sends none.

## Why it's built this way

| Choice | Why |
|---|---|
| **Off by default, opt-in per key** | Sharing photos is the owner's deliberate choice for one named person, not a server-wide switch. Keys made before the feature, or whose acceptance is missing, never get photos. |
| **A warning the owner must accept** | The web app shows every point and won't turn photos on until the owner checks *I've read this…*; the server refuses the request without it (422) and records when and which version was accepted. A new version of the warning turns photos off for keys accepted under the old one until it's accepted again. The command line works the same way (`--accept-photo-warning`). |
| **Responsibility sits with the owner** | The owner decides whether, when and with whom to share, and is told plainly that following their state's laws is their responsibility. The person they share with sees a banner saying the photos are for personal viewing and that they must follow their state's laws. |
| **No live push** | Nothing is sent to anyone. The shared view loads what's there when it's opened or reloaded: no polling, no notifications, no live feed. That keeps it a photo album, not a real-time game alert. |
| **No hidden details** | Every photo and thumbnail is re-encoded from its pixels, so no GPS position, camera make or serial, saved times, comment or color profile from the original file goes out. A test checks this. Text printed on the picture itself stays, and the warning says so. |
| **No people or vehicles** | Photos where the detector spotted a person or vehicle are never sent to a share key (with a lower threshold than the person count, to lean toward holding back). The warning says the detector can miss things. |
| **Only the key's cameras** | A key reaches only photos of the cameras it can see. Any other photo id is 403 with no data. The server checks this twice: in the central allowlist before every route, and in the photo routes themselves. Hiding things on the page is never the only guard. |
| **Revocable, not cached** | Photos to a share key are sent with `Cache-Control: no-store`, so revoking the key cuts off what the browser can show. The key travels in a header, never in a link. |
| **Not authoritative** | The forecast, shooting hours and this feature never claim to say what's legal. The "check your state's regulations" notes stay. |

## The CheapHunter Android app

The CheapHunter Android app's **Season log** shows photos too, for the admin key and for a share key with
**Include photos**. It adds no new way in:

- **Same routes, same checks.** It uses the same `/web/api` photo routes as the web page, so the server applies the
  same rules: the per-key opt-in and accepted warning, the people and vehicle hold-back, re-encoded photos with no
  hidden details, and only the key's own cameras. A share key with photos sees the same personal-viewing and
  state-law notice in the app.
- **Key in a header.** The key goes in the `Authorization` header, never in a web address.
- **Nothing kept.** Photos to a share key are sent with `Cache-Control: no-store`, and the app asks for no caching
  too. The app keeps photos in memory only while the screen shows them and saves nothing on the phone. Its photo
  viewer has no save or share button.
- **No live push.** Photos load only when someone opens the Season log (or pulls to refresh): no push, no polling,
  no notifications.
- **Not in the web app.** The CheapHunter web app (the PWA, used on iPhones) gets no photos. The photo routes allow
  no other websites (no CORS), on purpose. On an iPhone, the server's own web page in Safari shows them.

## Outcome

Risk: **low**, with the measures above, for software the owner runs on their own server for their own photos,
viewed on the web page or in the CheapHunter Android app. The remaining risk is how an owner chooses to use it,
which the warning puts on them. Revisit this review if photos are ever pushed live, shared without a per-key
opt-in, saved or cached on the phone, or opened to other websites (CORS).
