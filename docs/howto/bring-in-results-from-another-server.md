---
title: Bring in results from another server (skip reprocessing)
summary: Settings → Backup & restore → Bring in results from another server: pick that server's backup, Check the file, then Bring in the results.
keywords: merge, bring in results, other server, reprocess, results only, skip processing
synonyms: don't want to process all photos again, copy results, merge servers, reuse old results, import detections
section: Backup and moving
order: 40
image: settings-merge-preview.webp
disclaimers: none
---
Only the results come in (the animals, species and times). This server keeps its own settings, admin access key, app
pairing, share keys, storage sign-ins and photo source.

1. First let this server find your photos: [connect its photo source](connect-your-photos.md) and wait until
   **Settings → Status** shows them as waiting or checked.
2. On the other server, [download a backup](download-a-backup.md).
3. On this server, open **Settings → Backup & restore** and tap **Bring in results from another server**.
4. Choose that server's backup file, type its password if it has one, and tap **Check the file**. Checking changes
   nothing.
5. Read the preview ("1,812 photos match", and anything that won't come in), then tap **Bring in the results**.
6. Wait for "Done: 1,812 photos got their results". Visits and the forecast follow within a minute or two.

![The preview: 1,812 photos match and get their results from the file; 28 photos aren't in this server's list yet and are skipped unless the switch is turned on; and the Bring in the results and Cancel buttons](../images/settings-merge-preview.webp)

<details>
<summary>More detail</summary>

![Bring in results: the backup file chosen, its password typed, and Check the file](../images/settings-merge-file.webp)

A photo is matched by its path inside the photo source and its size, and only if this server hasn't processed it
yet. Photos this server hasn't found yet are skipped, unless you turn on **Also add the photos this server hasn't
found yet** (only if your photo source really holds the very same files). Cameras and properties are added only if
this server doesn't have them; yours are never renamed or moved. Running it twice changes nothing the second time.
*No photos match*: this server hasn't found the photos yet, they're processed here already, or the file is from
other photos. *this file has values a CheapHunter Forecast server never writes*: the file was edited by hand or is
damaged (for example, text where a camera's facing should be a number, or a photo time that isn't a time), so
nothing was brought in. The message names what is wrong, such as *a photo's camera time*. Use an unchanged backup
from the other server. Bringing in results is all or nothing: if anything stops it, the message says *nothing was
brought in* and this server's data is exactly as it was, so check the file again and bring it in once more. If the
server itself stops halfway (a power cut), it takes the half back by itself when it starts again. You can go on using
the server meanwhile: visits you log and other changes are saved as usual, the photos turn up as processed bit by
bit, and their animals are counted once all of it is in. A photo
stamped with a year no camera has (before 1970, or 2200 and later) is left for this server to read itself. From a
terminal: `chforecast merge-results FILE`.

![Bringing in the results: Working, 600 of 1,812, with a progress bar and a note that you can leave the page](../images/settings-merge-progress.webp)

![Done: 1,812 photos got their results, above the boxes for another backup file](../images/settings-merge-done.webp)

</details>
