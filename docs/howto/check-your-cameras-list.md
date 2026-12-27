---
title: Check that every camera is still sending photos
summary: Near the bottom of the report, Cameras lists each camera with its photo count, newest photo and clock setting.
keywords: cameras list, newest photo, photo count, dead battery, full card, camera status, copies, duplicates, delete copies
synonyms: camera stopped working, is my camera dead, no new photos from a camera, battery dead, card full, last photo date, duplicate photos, same photo twice, remove duplicates
section: The forecast
order: 90
image: web-cameras.webp
disclaimers: none
---
1. Scroll to **Cameras** near the bottom of the report.
2. Look at each camera's **newest photo**. One that's days old may have a full card or a dead battery.
3. A camera at **0** that says "all 294 files are copies of photos already counted" isn't broken: the same photos
   are on the server twice (the same card in two folders, say), and each photo counts once. Folders & cameras in
   Settings says the same on the folder's row.
4. To remove such copies, press **Delete copies** next to that count, look at the list, then **Delete … copies** and
   confirm. One file of each photo stays, and no count changes.

![The Cameras list: each camera with its property, folder, number of photos, newest photo and clock setting; Trail has 12 copies, with a Delete copies button](../images/web-cameras.webp)

- With a property or camera picked at the top, the list shows only those cameras. Press **Show all … cameras** to
  see every one. A picked property whose cameras haven't sent anything yet says so, with a button back to all of
  them.
- Deleting copies is final: there's no undo. The server deletes a file only when another file in the same storage,
  the photo it counted, holds exactly the same bytes. It reads and compares both right before.
- Copies in another storage stay, since they may be your backup. So does a photo that only has the same time and
  size: it "looks alike, but isn't the same file".
- **Show copies** instead of **Delete copies**: the server can only read there (a shared link, Google Drive, OneDrive,
  a folder or login that's read-only), or nothing there is safe to delete. The list names the files, so you can
  delete them yourself.
- **In the [new pages](open-the-new-pages.md)**, each camera's photo count and newest photo are on its row in
  **Settings → Cameras & properties**.
- To rename a camera or fix its clock, see [rename a camera](rename-a-camera.md) and
  [fix a camera's clock](fix-a-camera-clock.md).
- No new photos from any camera? [Check that photos are being read](check-that-photos-are-being-read.md).
