---
title: Go easy on a slow NAS (expert settings)
summary: Settings → Advanced → For a slow NAS or cloud storage: lower Photos read at once and Small pictures speed, or turn off Make small pictures ahead.
keywords: expert settings, slow nas, photos read at once, small pictures, background thumbnails, bandwidth, throttle
synonyms: nas is slow, server hammers my nas, too much traffic, slow storage, thumbnails use bandwidth, turn off thumbnails
section: Models and counting
order: 50
image: settings-detection.webp
disclaimers: none
---
1. Open **Settings → Advanced** and find **For a slow NAS or cloud storage**. Each change saves by itself.
2. **Photos read at once**: how many photos the server reads from your storage at the same time, over one shared
   connection. **Automatic** is 2 for SFTP and 4 for the others. Pick 1 for a very slow NAS; raise it for fast storage.
3. **Make small pictures ahead**: turn it off to leave your storage alone between checks. Pages then make small
   pictures as they need them, so they open slower.
4. **Small pictures speed**: how fast the ones made ahead may read. **Automatic** is 1 MB/s. Lower it for a busy NAS.

![The Advanced screen: under For a slow NAS or cloud storage are Photos read at once, Make small pictures ahead and Small pictures speed](../images/settings-detection.webp)

Everything that reads photos shares the connection: pages first, then new photos, then small pictures made ahead.
