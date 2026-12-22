# Demo photos

Real trail-camera photos for the demo data (`tools/demo_db.py --fake --photos tools/screenshots/demo-photos`, which
`shoot.sh` and `teach.sh` use): **trail-cam photos by the project author**, under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). How they were prepared (people-free, info bar cropped
off, no metadata) is in [docs/media.md](../../../docs/media.md#demo-trail-camera-photos).

`photos.json` lists each file with its animal (`label`, one of the demo's animals), whether it's an infrared night
photo (`ir`), and its animal boxes (`x, y, w, h`, 0 to 1 of the photo). Each made-up sighting gets the next photo of
its animal, a night one for a night hour where there is one, with that photo's boxes and count.

To add a photo: only an animal, nothing that shows a person or a place, the camera's info bar cropped off, saved as
a new WebP with no metadata (`magick in.jpg -strip -resize 800x -quality 52 out.webp`, then check that the file has
only a `VP8 ` chunk), a generic name, and its entry in `photos.json`.
