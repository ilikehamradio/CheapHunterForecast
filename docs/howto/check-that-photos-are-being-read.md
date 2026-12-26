---
title: Check that the server is reading your photos
summary: The top line of the Photo source card, and the banner under the tabs, say what the server is doing right now.
keywords: status, progress, working, spotting animals, up to date, waiting, failed, banner, time left
synonyms: is it working, nothing is happening, how long will it take, photos stuck, progress bar, is it processing, how many left
section: Photo source
order: 100
image: settings-photo-source-working.webp
disclaimers: none
---
1. Open **Settings → Photos → Photo source**. The top line updates every few seconds:
   - **Looking for new photos on** your storage…: listing your folder (a minute or two on a big one).
   - **Copying photos: 1,234 of 18,840**: an SD card or SFTP upload is being copied.
   - **Spotting animals: 5,600 of 18,840** (about 2 h 10 min left): the models are checking new photos.
   - **Up to date: checked 3 min ago, next check in 2 min.** Every photo is done.
   - **Waiting for Animal spotting**: [download the models](download-the-detection-models.md).
   - **Paused:** …, or **Couldn't check** your storage: **Problem** says why ([fix it](fix-cant-read-the-photo-source.md)).
2. The **Photos** line counts **done**, **waiting** and **failed** photos.

![The Photo source card while the server spots animals: a progress bar, photos done, waiting and failed, the speed, a rough time left and the last and next check](../images/settings-photo-source-working.webp)

- The banner under the tabs shows the same on every page, one line per job, each with a thin bar.
- Failed photos (couldn't be read after three tries) are tried again when the server starts, when you choose
  another folder, and when your storage answers again.

<details>
<summary>More detail</summary>

![The page banner with three lines, each with a thin bar: spotting animals, checking storage and bringing in results](../images/web-banner-jobs.webp)

![The Photo source card on a server without the models: Waiting for Animal spotting, photos wait until the models are downloaded, with a Go to Download models button](../images/settings-photo-source-models.webp)

Other lines you may see: **Rebuilding thumbnails**, **Making thumbnails** (made ahead in the background), **Checking
storage** and **Syncing photos with storage** ([sync](sync-photos-with-storage.md)), **Copying from SD card…** or
**Copying from the SFTP inbox**, **Bringing in results** ([bring in
results](bring-in-results-from-another-server.md)), **Updating animal labels**, **Updating photo times** (after a
[clock fix](fix-a-camera-clock.md)), and **Checking your photos again with what you taught it** (after you [fix a
wrong animal](fix-a-wrong-animal.md)). The time left is a rough guess from the last few minutes; at the start it says
**working out time left…**. The server looks for new photos every 5 minutes by default ([change
it](change-how-photos-are-counted.md)). A photo already done never turns failed because its file can't be read: it
keeps its results.

</details>
