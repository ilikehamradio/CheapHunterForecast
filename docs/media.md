# Images in this repository

Where the pictures in this repo come from, and under which license. Back to the [README](../README.md).

## Screenshots

The screenshots in [docs/images/](images/) and [docs/install/images/](install/images/) are made by the tools in
[tools/screenshots/](../tools/screenshots/README.md) from **made-up demo data**: made-up properties, cameras,
weather, share keys and tokens, at a demo location on public land (the Gila Wilderness, New Mexico). They're part
of the project's documentation, under the project's license (GPL-3.0-or-later).

## Demo trail-camera photos

The animal photos the demo data shows (in the screenshots' Season log, Photos, Gallery, Teach and photo viewer) are
in [tools/screenshots/demo-photos/](../tools/screenshots/demo-photos/): **trail-cam photos by the project author**,
of deer, turkeys, coyotes and raccoons, by day and by infrared at night.

**License: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).** Credit: "Trail-cam photos by the project
author, CheapHunter Forecast". CC BY 4.0 is used for the photos, rather than the GPL that covers the code, because
it's the usual license for photos: it says plainly what reuse needs (credit and a link to the license), without
the GPL's source-code terms, which don't fit a picture. The Free Software Foundation lists CC BY 4.0 as compatible
with GPL-3.0, so the photos can travel with the rest of the repo.

How they were prepared, so nothing in them points to a place, a camera or a person:

- Only clear photos of animals were picked: no people, vehicles, buildings, signs, roads or anything else that
  could identify the place. Frames with a feed bucket or bait in view were left out or cropped
  so none shows.
- The info bar the camera burns into each photo (date, time, temperature, moon, camera name, the maker's logo) was
  cropped off.
- Each photo was re-encoded to a new, smaller WebP file (800 px wide) holding only the picture: no EXIF, GPS, maker
  notes, comments, ICC profile or other metadata, which was checked file by file.
- The files have generic names (`buck-01.webp`, `doe-01.webp`, ...). [photos.json](../tools/screenshots/demo-photos/photos.json)
  lists each one's animal, whether it's a night (infrared) photo, and where the animals are in it, which is all the
  demo needs.

In the Gallery's pictures, a photo with no animal is the bare ground beside one, cut from these same photos.

The demo's dates, times, places and weather around the photos are made up; they're not when or where the photos
were taken.
