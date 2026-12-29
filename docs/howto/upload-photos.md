---
title: Upload photos from your computer
summary: Settings → Upload photos: pick the camera, choose the photos, press Upload, and accept the warning the first time.
keywords: upload, add photos, computer, drag and drop, sd card folder, choose photos, choose a folder
synonyms: add pictures, upload my sd card, put photos on the server, drag photos in, copy photos to server, send photos
section: Adding photos
order: 10
image: settings-upload-progress.webp
disclaimers: file-moves, as-is
---
1. Open **Settings → Upload photos**. It's also on **This week**: at the top on a computer, in the menu (**☰**) at the
   top right on a phone.
2. Under **Which camera are they from?**, pick the camera (or **New camera…**). Your default camera is picked already,
   if you [set one](rename-a-camera.md); you can still pick another for this upload.
3. Press **Choose photos (one or many)** and pick them. For a whole SD card, open its folder (often called `DCIM`) and
   select them all.
4. Press **Upload … photos**.
5. The first time for a storage, read the warning, check **I've read this…** and press **Upload … photos** again.
6. Keep the page open until **Done**. It says, for example, "42 added, 3 already there, 1 not a photo".
   No [animal-spotting models](download-the-detection-models.md) yet? It says the photos wait in line until they're
   downloaded.

![Upload photos while 6 photos go to one camera: 4 of 6, 4 added, a bar for all of them and one for each photo being sent](../images/settings-upload-progress.webp)

- An upload never overwrites or deletes anything. Pick the same photos again later and only the new ones are sent.
- A photo the server has already (sent before, or from an SD card or another storage, under any name) is
  "already there" and isn't saved or counted again.
- **A photo without a date isn't saved.** The server has to know when it was taken. At the end the page lists these photos by
  name. Edited photos, and ones sent in a message, often lose their date: pick the one from the camera's card.
- Only JPEG photos (`.JPG`) are sent; anything else you pick is left out.
- **Stop** keeps the photos sent so far.
- With several storages, **Save to** picks where they go.
- Only you, the owner, can upload. A share key never can.

<details>
<summary>If it can't save</summary>

![Upload photos when it's done: 6 added, and the photos are being checked for animals now](../images/settings-upload-done.webp)

Google Drive, OneDrive, a shared link and a folder on the server's computer are read-only: it says "Your photos
live in a folder this server can only read". Press **Keep uploads on this server**: the server makes its own photo
folder (on its USB drive, or its own disk), and then you can pick the camera and the photos. Your photos where they are
now aren't moved or changed, and they're still read.

![Upload photos when the photo folder can only be read: the plain words, Keep uploads on this server and Open Settings › Photos & storage](../images/web-upload-read-only.webp)

With a read-only login or key on your own storage it says it can't save there: give it read, write and delete
in that folder only ([write access](../sources.md#write-access-for-upload-photos)), or keep photos on this server.
Step by step: [Upload photos](../install/upload/README.md). The full warning:
[Giving the server write access](../write-access.md).

</details>
