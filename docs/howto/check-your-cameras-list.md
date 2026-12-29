---
title: Check that every camera is still sending photos
summary: Settings → Cameras & properties lists each camera with its photo count and its newest photo. An old date can mean a full card or a dead battery.
keywords: cameras list, newest photo, photo count, dead battery, full card, camera status, copies, duplicates, delete copies
synonyms: camera stopped working, is my camera dead, no new photos from a camera, battery dead, card full, last photo date, duplicate photos, same photo twice, remove duplicates
section: The forecast
order: 90
image: web-cameras.webp
disclaimers: none
---
1. Open **Settings → Cameras & properties** and look at **Cameras**.
2. Under each camera's name are its number of photos and its **newest** photo. One that's days old may have a full
   card or a dead battery. **No photos checked yet** means none has been counted.
3. A line such as **12 files are copies of a photo counted already** isn't a fault: the same photos are on the server
   twice (the same card in two folders, say), and each photo counts once.
4. To remove such copies, tap **Delete copies…** beside that line. Look at the list, tap **Delete … copies…** under it,
   then **Delete … copies** to confirm. One file of each photo stays, and no count changes.

![The Cameras list: five cameras, each with its number of photos, its newest photo and its property. Under Trail it says 12 files are copies of a photo counted already, and that the server can only read that storage, so it can't delete them](../images/web-cameras.webp)

- Deleting copies is final: there's no undo. The server deletes a file only when another file in the same storage,
  the photo it counted, holds exactly the same bytes. It compares both right before. Keep your own backup.
- Copies in another storage stay, since they may be your backup. So does a photo that only has the same time and
  size. The list shows them under **These stay**, each with the reason.
- **The server can only read that storage, so it can't delete them** (a shared link, Google Drive, OneDrive, or a
  folder or login that's read-only): there's no button. Delete them yourself where they're kept, if you like.
- Tap a camera to rename it or fix its clock: see [rename a camera](rename-a-camera.md) and
  [fix a camera's clock](fix-a-camera-clock.md).
- No new photos from any camera? [Check that photos are being read](check-that-photos-are-being-read.md).
