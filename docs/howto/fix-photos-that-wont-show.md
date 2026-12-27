---
title: Fix photos that won't show or load slowly
summary: "Photo not available" or "Photos can't be shown" means the server can't read your photo source right now.
keywords: photo not available, loading, slow, broken image, can't be shown, thumbnails, cache
synonyms: photos not showing, pictures won't load, gray boxes, photos missing, slow photos, can't see photos, images broken
section: Season log and photos
order: 50
image: web-photo-loading.webp
disclaimers: privacy
---
1. **Loading…** or **Loading photo…**: the first time, your server fetches the photo from your photo source, which
   can take a few seconds (an older NAS, say). Once seen, a thumbnail shows at once.
2. **Photo not available** (a gray picture): the file was moved or deleted, or the photo source isn't reachable.
3. **Photos can't be shown: the photo source isn't connected.** Open **Settings → Photos → Photo source** and check
   it ([how](check-that-photos-are-being-read.md)). Photos show again as soon as the server can read them.
4. Thumbnails look wrong? [Sync photos with storage](sync-photos-with-storage.md) empties the thumbnail cache.

![The photo viewer while a photo loads: a spinner, Loading photo…, the caption, the small pictures of the visit, a close button and a next button](../images/web-photo-loading.webp)

<details>
<summary>More detail</summary>

Thumbnails are kept on your server (a cache). The server also makes the thumbnails of every sighting ahead, in the
background, newest first: the banner shows **Making thumbnails: 120 of 2,400 · about 40 min left** with a
**Cancel** button. It goes gently: one photo at a time, only while no page is loading photos and no new photos wait
for the detector, and no faster than **Background thumbnails speed (MB/s)** in the
[expert settings](tune-reading-from-a-slow-nas.md). If the server restarts, it carries on where it was.

With a NAS or other connected storage, the server keeps one connection open (it closes after 15 minutes without use)
and reads only a few photos at once (2 for SFTP, 4 for the others). Photos you're looking at go first, then new
photos for the detector, then the background thumbnails.

</details>
