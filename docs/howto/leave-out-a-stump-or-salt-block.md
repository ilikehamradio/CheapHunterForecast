---
title: Leave out a stump or a salt block it takes for an animal
summary: Say Not an animal once and the server remembers that thing on that camera, leaves it out of new photos, and shows you older photos of it to clear.
keywords: stump, tree stump, salt block, mineral block, bucket, feeder, log, root, false animal, not an animal, clear, remove, moved camera
synonyms: it thinks a stump is a deer, salt block counted as a deer, keeps seeing the same thing, bucket counted as a raccoon, stop counting a rock, clear many photos at once
section: Season log and photos
order: 26
image: web-same-offer.webp
disclaimers: privacy, forecast-limits
---
1. Under a photo of the stump or salt block, tap **Wrong animal?** and pick **Not an animal**. It's fixed at once.
2. Older photos of the same thing? They open right there in a few seconds: **10 more photos may show the same thing. Clear them
   too?** Each picture shows just that spot. **Whole photo** opens it large.
3. Photos that are almost certainly the same are picked already. Under **Not sure about these**, tap the ones with no
   animal. Is there an animal on one that's picked? Tap it to leave it as it is.
4. Tap **Clear … photos**. They stop counting as an animal. Changed your mind? Tap **Undo** on the message.
   **✕ No** leaves them all as they are.

![More photos of the same thing in the Season log on a phone: pictures of a stump with check marks, each with its date and Whole photo, then Show all 10 and Clear 6 photos](../images/web-same-offer.webp)

**See or remove what it remembers**: **Settings → Cameras & properties → Things that aren't animals** lists them by
camera, with how many photos are left out. Tap a thing's picture to see the whole photo. **See … more photos** shows
others that may be the same thing, to clear.

![Things that aren't animals: a stump on the Water hole camera, called Thing 1, with 7 photos left out, See 4 more photos, Remove, and I moved this camera](../images/settings-same.webp)

- **Remove** forgets a thing, and its photos count again. Your own **Not an animal** answers stay.
- **Moved or turned the camera?** Tap **I moved this camera**. New photos start fresh; what was left out stays left
  out. Changing the camera's spot, its facing or its property in Settings does the same by itself.
- **An animal standing there still counts.** The server leaves a new photo out only when that spot looks just like it
  does without an animal. When it isn't sure, the photo counts, so now and then you may still see the stump: say **Not
  an animal** again, and it knows it better.
- Day and night photos look different, so say it once for a day photo and once for a night photo.
- A thing it hasn't seen for 30 days isn't looked for any more.

<details>
<summary>How it decides</summary>

A new photo is left out when a box is on the same spot, about the same size, at the same time of day or night, and
its fingerprint (the BioCLIP embedding) is almost the same as in a photo you marked or cleared. On one season of real
photos, a raccoon right beside a bucket never looked that much like the bucket alone. If you pointed out an animal on
that spot and the box looks more like that, it counts. Servers that use BioCLIP 2 never leave a photo out by
themselves this way: they only show you the ones that may match. Boxes without a fingerprint always count.

Nothing is deleted: the photos and their boxes stay, and only the counting changes. It all stays on your server, and
share keys can't see or change it.

</details>
