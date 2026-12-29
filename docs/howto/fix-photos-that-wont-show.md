---
title: Fix photos that won't show or load slowly
summary: "Photo not available" or "Can’t be opened" means the server can't read your photo storage right now, or the file is gone.
keywords: photo not available, loading, slow, broken image, can't be shown, thumbnails, cache
synonyms: photos not showing, pictures won't load, gray boxes, photos missing, slow photos, can't see photos, images broken
section: Season log and photos
order: 50
image: settings-storages.webp
disclaimers: privacy
---
1. **Loading…** or **Loading photo…**: the first time, your server fetches the photo from your photo storage, which
   can take a few seconds (an older NAS, say). Once seen, a small picture shows at once.
2. **Photo not available** (**Can’t be opened** in the Gallery): the file was moved or deleted, or the photo storage
   can't be reached. On a photo opened large, tap **Try again** (**Retry** in the Gallery).
3. **No connection**: this phone or computer can't reach your server. Check that the server is on and you have a signal.
4. Many photos missing? Open **Settings → Photos & storage** and check your storage under **Where your photos are**
   ([how](check-that-photos-are-being-read.md)). **Settings → Status** says **Problem** beside **Photos come from** when
   the server can't read it. Photos show again as soon as it can.
5. Small pictures look wrong, or you moved photos around? [Sync photos with storage](sync-photos-with-storage.md).

![Photo storage in Settings, Photos: three storages with their photo counts. One can't be reached and says so in red: couldn't list the photos: connection timed out. Under them, Add photo storage and Folders and cameras](../images/settings-storages.webp)

<details>
<summary>More detail</summary>

The small pictures (thumbnails) are kept on your server (a cache). The server also makes the small pictures of every
sighting ahead, in the background, newest first. It goes gently: one photo at a time, only while no page is loading
photos and no new photos wait for the detector, and no faster than **Small pictures speed** in
[Settings → Advanced](tune-reading-from-a-slow-nas.md). **Make small pictures ahead**, there too, turns it off. If the
server restarts, it carries on where it was.

With a NAS or other connected storage, the server keeps one connection open (it closes after 15 minutes without use)
and reads only a few photos at once (2 for SFTP, 4 for the others). Photos you're looking at go first, then new
photos for the detector, then the small pictures made ahead.

</details>
