---
title: Change the photo folder
summary: Choose the new folder; the page says first which processed photos it finds there and what will be processed again.
keywords: change folder, switch folder, move photos, keep their results, reprocess, wrapper
synonyms: moved my photos, use a different folder, switch folders, photos in a new place, change photo location
section: Photo source
order: 90
image: settings-folder-picker-preview.webp
disclaimers: none
---
1. Click **Choose folder** and go to the new folder.
2. Press **Use '…' (this folder)** and read what happens to the photos already processed:
   - "All … processed photos are found in this folder; nothing will be processed again."
   - "… processed photos aren't in this folder (their results stay, but their photos won't show). … new photos will
     be processed."
3. If the new folder is one level above or below the old one, keep **Keep their results** checked to move the
   results over, or pick **Process them again from this folder**.
4. Press **Use '…' instead of the default storage**. (**Also read '…' (add it as a storage)** reads the new folder
   as well as the old one instead: see [use several storages](use-several-storages.md).)

![The folder picker on the folder inside: 2 cameras found, the note that processed photos aren't in this folder, and the choice to keep their results](../images/settings-folder-picker-preview.webp)

<details>
<summary>More detail</summary>

The server stores each photo by its place inside the photo folder and its size, and matches the new folder's photos
the same way. On a big cloud folder the numbers say "at least".

With **Keep their results**, the photos already processed move to their place in the new folder, matched by name
and size, and nothing is processed again. Their cameras follow the new folders, sightings and visits are kept, and
cameras left empty are removed. A new camera keeps the settings of the camera its photos came from.

Results can't be kept when the move would put cameras from **different properties** into one camera: a camera
belongs to one property, and anyone you shared only one property with could otherwise see the other's photos. The
page grays out **Keep their results** and says which cameras clash.

Moved photos to other storage by hand? Use [Sync photos with storage](sync-photos-with-storage.md).

</details>
