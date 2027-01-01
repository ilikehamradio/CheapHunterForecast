---
title: Check that the server is reading your photos
summary: Settings → Status: Right now says what the server is doing, and Photos counts what's checked and waiting.
keywords: status, progress, working, spotting animals, up to date, waiting, failed, banner, time left
synonyms: is it working, nothing is happening, how long will it take, photos stuck, progress bar, is it processing, how many left
section: Photo source
order: 100
image: web-banner-jobs.webp
disclaimers: none
---
1. Open **Settings → Status**. **Right now** updates by itself every few seconds:
   - **Looking for new photos.** It's listing your storage (a minute or two on a big one).
   - **Copying photos.** An SD card or SFTP upload is being copied.
   - **Checking photos for animals.** The models are going through the photos.
   - **Up to date: checked 3 min ago, next check in 2 min.** Every photo is done.
   - **… photos wait until the animal models are downloaded.** Press **Get the animal models**
     ([how](download-the-detection-models.md)).
   - **Paused: …** or **Couldn't check for new photos.** Look at **Photos come from** below it: tap it to go fix it
     ([how](fix-cant-read-the-photo-source.md)).
2. Each running job has its own bar, with how many are done and about how long is left.
3. Under **Photos**, see **Photos checked**, **Waiting to be checked** and, if there are any, **Photos it couldn't
   read**.

![Status while the server works: Checking photos for animals, with bars for Spotting animals, Checking storage and Bringing in results, and under them the photos checked and waiting](../images/web-banner-jobs.webp)

- Photos it couldn't read (after three tries) are tried again when the server starts, when you choose
  another folder, and when your storage answers again.

<details>
<summary>More detail</summary>

![Status with photos waiting: Checking photos for animals, photos checked, waiting to be checked, the newest photo, when the forecast was updated, where the photos come from and the animal detector, Ready](../images/settings-photo-source-working.webp)

![Status on a server without the models: photos wait until the animal models are downloaded, with a Get the animal models button, and Animal detector: Not yet](../images/settings-photo-source-models.webp)

Other jobs you may see: making small pictures ahead, checking storage and syncing
([sync](sync-photos-with-storage.md)), **Bringing in results** ([bring in
results](bring-in-results-from-another-server.md)), **Updating animal labels**, photo times being updated (after a
[clock fix](fix-a-camera-clock.md)), and photos being checked again with what you taught it (after you [fix a
wrong animal](fix-a-wrong-animal.md)). Some have a **Cancel** button. The time left is a rough guess from the last few
minutes. The server looks for new photos every 5 minutes by default ([change
it](change-how-photos-are-counted.md)). A photo already done never turns failed because its file can't be read: it
keeps its results.

</details>

Photos copied directly into a configured source are discovered on the normal scan schedule. To reconcile missing, removed or replaced files, use [Sync photos with storage](sync-photos-with-storage.md) and review the proposed changes before confirming.
