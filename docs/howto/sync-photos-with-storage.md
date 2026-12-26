---
title: Make the server's photos match your storage (Sync)
summary: Settings → Advanced → Sync photos with storage: check the storage, pick each folder's camera, then press Sync now.
keywords: sync, photos deleted, moved storage, thumbnails wrong, missing photos, remove photos, check storage
synonyms: deleted photos still showing, moved to a new nas, drive died, thumbnails look wrong, clean up old photos, photos out of date
section: Photo source
order: 140
image: settings-photo-check.webp
disclaimers: delete
---
Use it when photos were deleted or lost, after you move to other storage, after a restore, or when thumbnails look
wrong. Nothing changes until you press **Sync now**.

1. Open **Settings → Advanced** and find the **Sync photos with storage** card. With several storages, pick
   the **Storage** to check.
2. Press **Sync photos with storage** to check first. It lists file names and sizes only (no photo is downloaded)
   and empties the thumbnail cache.
   **Cancel** stops it.
3. Read the result, for example **Storage checked. 18,840 photos in storage: 18,838 already here, 0 new, 0 changed
   size · 2 here but no longer in storage**. Open **Here but no longer in storage** to see the file names.
4. Next to each folder, pick its camera: one that's here (to keep its name, property and clock), or **New camera
   "…"**.
5. Read what **Sync now** will do, press it, and confirm.

![The Sync photos with storage card after a check: the counts, the list of photos no longer in storage, and each folder with its camera](../images/settings-photo-check.webp)

- Photos no longer in your storage are removed from the server, with their sightings. New and changed photos are
  added and checked for animals. Cameras left empty are removed (they leave share keys too).
- It never removes anything when the storage couldn't be listed. If your storage has none of the photos the server
  knows (an empty or wrong folder looks just like that), you must also check **Yes, remove them all**.
- Your storage itself is never changed.

<details>
<summary>More detail</summary>

With **Also make thumbnails for the newest photos now** checked, the check then makes thumbnails for the photos the
pages show first (a few dozen at most, slowly). Photos are matched by their place in the folder and their size:
photos put under other folder names look new, so their old entries are removed and they're checked again. A check
is good for 30 minutes, and for the photo source it was made of.

</details>
