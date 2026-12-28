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

## Privileged keys

A **Privileged** key is meant for the owner of the property being hunted. The server's owner picks it for one person and
checks what it can read: forecast, season log, the photos in it, the Gallery, saving and sharing copies, patterns,
camera places, and photos with people or vehicles. It's a deliberate, documented, opt-in feature, and this is its
review. A Standard key is as described above, unchanged. What a Privileged key adds, honestly:

| What's new | The risk | What's done about it |
|---|---|---|
| **The Gallery**: every photo of its cameras, not only the visits | More recent game photos in someone else's hands. Some states restrict using or sharing trail-camera photos for hunting | Never on by itself: the owner makes this kind of key for one person and picks the property (with several, it has to be said, "all" is never assumed). Nothing is pushed: no polling, alert or live feed. Any item can be unchecked, and the server refuses its routes |
| **Saving and sharing copies** | A saved copy stays after the key is revoked, and can be passed on, against the state's rules or someone's privacy | The note says so before it's turned on. The person sees a notice with the photos and a line by Save and Share. Copies are always written again from the picture alone: no GPS, camera serial or file name. The untouched file is never sent |
| **Photos with people or vehicles** | Other people's privacy: they haven't agreed, and state privacy laws may apply | Its own box, off on every new key, never part of "everything", with its own line about other people's privacy. Without it those photos are left out of lists, counts, days and zips, and nothing says they exist. No face or plate is recognized. The detector can miss some, and the note says so |
| **Camera places** | Where cameras (and so game) are. A place next to live sightings could matter under rules on live game locations | Only its own cameras, never a property's saved location or the owner's camera spots in the app. The places are of cameras on land the person owns, and nothing is live |
| **"Who are they?"**, on every key | A label about another person | The owner's own words, like the key's name, up to 80 characters. Optional, and only the owner ever sees it: not in what the key gets, its link or its QR code, nor the log. There's no field for a phone number, address or email, nothing is looked up, and there's no export of it. The guide's examples are generic |

- **A note of its own.** The photo note accepted before doesn't cover copies or people, so an owner who accepted it
  hasn't agreed to this. A second short note, with its own version and record (`privileged_ack`), shows on the form the
  first time any of the season log, photos, Gallery, saving or people is checked on a Privileged key. Nothing is saved
  before it's accepted, and the server refuses it whoever asks: the page, the app, the API or the command line. The
  photo note's version didn't change, so nobody who accepted it is asked again.
- **What it never gets.** Settings, status, storage, backups, Teach, corrections, uploads, devices, other keys, the
  owner's notes and trips, when people were at a camera, or anything that changes something. The same central
  allowlist decides, denies by default, and a test walks every route for a Standard key, a Privileged key and the owner.
- **Changing it.** The kind of key and every box can be changed at any time, and count on the next request. A value the
  server doesn't know counts as Standard, the smaller one.
- **Landowners' data.** The server still never asks for, looks up or stores a landowner's name, address or records. A
  key's name and label are what the owner types.

Checked against the project's rules: owner data (label only, admin only), hunting laws (opt-in, documented, nothing
live), privacy (hold-back by default, clean copies), and no new service, data source, dependency or license.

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
isn't part of a Standard share key, and it changes nothing above ([Privileged keys](#privileged-keys) have a review of
their own):

- **The owner, or a key the owner gave it.** Its routes (`/api/v1/gallery`) refuse every Standard share key, with
  **Trail-camera photos** or without, and their shared view doesn't have the page at all.
- **The owner picks, by hand.** Each photo is one the owner tapped (or a day they ticked), at most 50 at once. There is
  no automatic sharing, schedule, feed or alert, and nothing is pushed to anyone.
- **No public links.** Share hands the photos to the share menu of the owner's own device, which sends them the way the
  owner chooses. The server sends them to no one. The one-time address used to download a zip works once, for two
  minutes, and only signed in as the admin.
- **Shared copies carry no hidden details.** They're written again from the picture alone, like the photos for a share
  key. **Save** gives the owner their own untouched file. Unlike a share key's photos, people and vehicles aren't held
  back: these are the owner's own photos, shared one choice at a time by the owner.
- **The filter by animal shows nothing new.** It sorts the photos someone can see already. For a key without **Photos with
  people or vehicles** its choices, counts and answers are worked out without those photos, so nothing tells that there
  are any; **People or vehicles** is a choice for the owner only. It lists what was photographed, by date, like the page
  itself: no alert, no live view, nothing about where animals are now.
- **Fixing an animal on the open photo is the owner's only.** No share key has the button, and the server refuses it one.
- **The state-law line is beside Share**, all the time and with nothing to tap: *Some states limit sharing trail-camera
  photos for hunting: check your state's regulations.*
- **Other websites.** The photo routes under `/web/api` still allow none (no CORS). The Gallery's routes follow the
  API's own rule: only websites the owner lists in `ALLOWED_ORIGINS`, and still only with a key that has the Gallery.

## Outcome

Risk: **low**, with the measures above, for software the owner runs on their own server for their own photos,
viewed on the web page or in the CheapHunter Android app. Photos still go only to a key the owner deliberately
checks them on, after a documented acceptance that's stored with its version and time, and every other guard is
unchanged. The remaining risk is how an owner chooses to use it, which the note puts on them. Revisit this review if
photos are ever pushed live, turned on for keys without the owner checking them, or opened to other websites (CORS), or
if either note's wording is cut further.

**Privileged keys: low**, but closer to the line than Standard ones, because copies can be kept and people can be shown.
It stays low because each is a separate, informed choice by the owner for one person, refused by the server until the note
is accepted, with people held back by default, nothing live, and no hidden details. Revisit if Privileged ever becomes the
default, if people are included without their own box, if untouched files are sent, or if the label grows into contact
details.
