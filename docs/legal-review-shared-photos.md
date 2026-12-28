# Legal review: share keys that include photos

Back to the [README](../README.md) · [API](api.md#share-keys-with-photos) ·
[User guide](howto/share-photos-with-a-key.md)

This is the review the project's rules ask for before trail-camera images are shown to anyone other than the server's
owner. It explains what the feature does, which laws it touches, and why it's built the way it is. **It isn't legal
advice, and the examples below aren't a complete or authoritative list.** Laws change, and they differ by state,
season, species and land type. Check your state wildlife agency's current regulations.

> **Names on screen now:** the share form calls these choices **Best times to hunt** (the forecast scope), **Which days
> animals came** (Activity) and **Trail-camera photos** (Include photos).

## What the feature does

- A share key is a read-only key the owner gives to one person. Until now it could read the forecast and, if
  allowed, recent activity as text, and never a photo.
- **Trail-camera photos** is a permission for one key at a time. It's off for every key, including every key made
  before it existed, and every new key starts with it off. When it's on, the person with that key sees a small photo
  per visit in the web page's shared view and can open the full photo.
- **Before any key gets photos, the owner accepts a short note once for the server.** The note is one or two plain
  sentences (*Some states limit sharing trail-camera photos and recent game sightings for hunting. Who you share
  with, and following your state's rules, is up to you: check your state's regulations.*) and a box (*I understand:
  sharing is my choice and my responsibility.*), with the details folded under **More about this**. After that,
  photos are a normal checkbox on each key, in the web page and in the CheapHunter app.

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
| **Off by default, opt-in per key** | Sharing photos is the owner's deliberate choice for one named person, not a server-wide switch: each key needs its own **Trail-camera photos** box checked, and new keys start with it off. Keys made before the feature never get photos. |
| **A short note the owner accepts once per server** | The first time the owner checks **Trail-camera photos**, the note shows on the form, not in a pop-up, with its own box, and nothing is saved until that box is checked. The server refuses photos without it (422) and stores one acceptance for the server, with the version and the time (a setting, `photos_ack` in its meta table). It replaced a long warning on every key: long warnings repeated on every key tend to be clicked through unread, and one short, plain note read once says what matters more clearly. The details (what's removed from the files, people and vehicles held back, nothing pushed, revoke to stop, no warranty, not legal advice) stay one tap away under **More about this**. If the note changes in substance its version goes up, every key loses photos, and the note asks again. The command line works the same way (`--accept-photo-warning`, needed only the first time). |
| **One note, not two** | The note names recent game sightings as well as photos, so it stands in for the season log's state-law note when photos are checked (photos always bring the season log). Turning on the season log alone still shows its own note, as before. |
| **Keys from before keep working** | On older servers the owner accepted the full eight-point warning on each key. That warning said more than the short note, so a key accepted that way counts as the server's acceptance (recorded as such, with the earliest time), and its photos stay on. Until the server has an acceptance, no key gets photos, whatever its row says. |
| **Responsibility sits with the owner** | The owner decides whether, when and with whom to share, and is told plainly that following their state's laws is their responsibility. The person they share with sees a banner saying the photos are for personal viewing and that they must follow their state's laws. |
| **No live push** | Nothing is sent to anyone. The shared view loads what's there when it's opened or reloaded: no polling, no notifications, no live feed. That keeps it a photo album, not a real-time game alert. |
| **No hidden details** | Every photo and thumbnail is re-encoded from its pixels, so no GPS position, camera make or serial, saved times, comment or color profile from the original file goes out. A test checks this. Text printed on the picture itself stays, and the note's details say so. |
| **No people or vehicles** | Photos where the detector spotted a person or vehicle are never sent to a share key (with a lower threshold than the person count, to lean toward holding back). The note's details say the detector can miss things. |
| **Only the key's cameras** | A key reaches only photos of the cameras it can see. Any other photo id is 403 with no data. The server checks this twice: in the central allowlist before every route, and in the photo routes themselves. Hiding things on the page is never the only guard. |
| **Revocable, not cached** | Photos to a share key are sent with `Cache-Control: no-store`, so revoking the key cuts off what the browser can show. The key travels in a header, never in a link. |
| **Not authoritative** | The forecast, shooting hours and this feature never claim to say what's legal. The "check your state's regulations" notes stay. |

## The CheapHunter Android app

The CheapHunter Android app's **Season log** shows photos too, for the admin key and for a share key with
**Trail-camera photos**. Its **Share with a buddy** page can turn photos on for a key, with the same short note and
box (the text comes from the server, so the web page and the app never differ). Against an older server, which has
no once-per-server note, the app doesn't turn photos on itself: it sends the owner to the server's web page. It adds
no new way in:

- **Same routes, same checks.** It uses the same `/web/api` photo routes as the web page, so the server applies the
  same rules: the per-key opt-in and the server's accepted note, the people and vehicle hold-back, re-encoded photos with no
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

## The Gallery (the owner's own photos)

The **Gallery** shows the owner every photo by date, with **Save** and **Share**, for one photo or up to 50 at once. It
isn't part of any share key, and it changes nothing above:

- **Admin only.** Its routes (`/api/v1/gallery`) refuse every share key, with **Trail-camera photos** or without. The
  shared view doesn't have the page at all.
- **The owner picks, by hand.** Each photo is one the owner tapped (or a day they ticked), at most 50 at once. There is
  no automatic sharing, schedule, feed or alert, and nothing is pushed to anyone.
- **No public links.** Share hands the photos to the share menu of the owner's own device, which sends them the way the
  owner chooses. The server sends them to no one. The one-time address used to download a zip works once, for two
  minutes, and only signed in as the admin.
- **Shared copies carry no hidden details.** They're written again from the picture alone, like the photos for a share
  key. **Save** gives the owner their own untouched file. Unlike a share key's photos, people and vehicles aren't held
  back: these are the owner's own photos, shared one choice at a time by the owner.
- **The state-law line is beside Share**, all the time and with nothing to tap: *Some states limit sharing trail-camera
  photos for hunting: check your state's regulations.*
- **Other websites.** The photo routes under `/web/api` still allow none (no CORS). The Gallery's routes follow the
  API's own rule: only websites the owner lists in `ALLOWED_ORIGINS`, and still only with the admin key.

## Outcome

Risk: **low**, with the measures above, for software the owner runs on their own server for their own photos,
viewed on the web page or in the CheapHunter Android app. Photos still go only to a key the owner deliberately
checks them on, after a documented acceptance that's stored with its version and time, and every other guard is
unchanged. The remaining risk is how an owner chooses to use it, which the note puts on them. Revisit this review if
photos are ever pushed live, turned on for keys without the owner checking them, saved or cached on the phone, or
opened to other websites (CORS), or if the note's wording is cut further.
