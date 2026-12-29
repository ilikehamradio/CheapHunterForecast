---
title: Make the server's photos match your storage (Sync)
summary: Settings → Advanced → Sync photos with storage: press Check my storage, pick each folder's camera, then press Sync now.
keywords: sync, photos deleted, moved storage, thumbnails wrong, missing photos, remove photos, check storage
synonyms: deleted photos still showing, moved to a new nas, drive died, thumbnails look wrong, clean up old photos, photos out of date
section: Photo source
order: 140
image: settings-photo-check.webp
disclaimers: delete
---
Use it when photos were deleted or lost, after you move to other storage, after a restore, or when thumbnails look
wrong. Nothing changes until you press **Sync now**.

1. Open **Settings → Advanced** and tap **Sync photos with storage**. With several storages, pick
   **Which storage to check**.
2. Press **Check my storage** (**Check again** after the first time). It only reads your storage. **Stop** ends it.
3. Read **What the check found**: the photos in your storage, already on the server, new, changed size, and **On the
   server, no longer in storage**. Press **Which are no longer in storage?** to see the file names.
4. Next to each folder, pick its camera: one that's here (to keep its name, property and clock), or **New camera
   "…"**.
5. Read **Sync now will do this**, then press **Sync now**. If photos or cameras would be removed, it asks first:
   press **Yes, sync now**.

![Sync photos with storage after a check: what the check found, each folder with its camera, what Sync now will do, and Sync now](../images/settings-photo-check.webp)

- Photos no longer in your storage are removed from the server, with their sightings. New and changed photos are
  added and checked for animals. Cameras left empty are removed (they leave share keys too).
- It never removes anything when the storage couldn't be listed. If your storage has none of the photos the server
  knows (an empty or wrong folder looks just like that), you must also turn on **Remove them all**.
- Your storage itself is never changed.

<details>
<summary>More detail</summary>

With **Also make small pictures of the newest photos now** checked, the check then makes small pictures of the photos the
pages show first (a few dozen at most, slowly). Photos are matched by their place in the folder and their size:
photos put under other folder names look new, so their old entries are removed and they're checked again. A check
is good for 30 minutes, and for the photo storage it was made of.

</details>
