---
title: Go easy on a slow NAS (expert settings)
summary: Under Detection and counting → Expert settings, lower Photos read at once and Background thumbnails speed, or turn Background thumbnails off.
keywords: expert settings, slow nas, photos read at once, background thumbnails, bandwidth, throttle
synonyms: nas is slow, server hammers my nas, too much traffic, slow storage, thumbnails use bandwidth, turn off thumbnails
section: Models and counting
order: 50
image: settings-detection.webp
disclaimers: none
---
1. Open **Settings → Advanced → Detection and counting** and unfold **Expert settings**.
2. **Photos read at once**: how many photos the server reads from your storage at the same time, over one shared
   connection. 0 = automatic (2 for SFTP, 4 for the others). Set 1 for a very slow NAS; raise it for fast storage.
3. **Background thumbnails**: uncheck it to stop making thumbnails ahead (pages then make them as they need them).
4. **Background thumbnails speed (MB/s)**: how fast thumbnails made ahead may read. 0 = automatic (1 MB/s), as in
   Photos read at once. Lower it for a busy NAS.
5. Click **Save**.

![The Detection and counting card with the folded expert settings](../images/settings-detection.webp)

Everything that reads photos shares the connection: pages first, then new photos, then background thumbnails.
