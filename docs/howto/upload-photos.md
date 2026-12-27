---
title: Upload photos from your computer
summary: Settings → Photos → Upload photos: pick photos or a card's folder, pick the camera, accept the warning once, and press Upload.
keywords: upload, add photos, computer, drag and drop, sd card folder, choose photos, choose a folder
synonyms: add pictures, upload my sd card, put photos on the server, drag photos in, copy photos to server, send photos
section: Adding photos
order: 10
image: settings-upload-progress.webp
disclaimers: file-moves, as-is
---
1. Open **Settings → Photos → Upload photos** (or **Upload photos** on the Photos tab).
2. Click **Choose photos**, or **Choose a folder** for a whole SD card's folder (or drag them in).
3. Pick the **camera** they're from. Your default camera is picked already, if you
   [set one](rename-a-camera.md); you can still pick another for this upload.
4. Click **Upload … photos**.
5. The first time for a storage, read the warning, check **I've read this…** and press **Upload**. Photos kept on
   this server itself get a short notice (**Photos are saved on this server**), with the full warning under
   **Details**; a NAS, bucket or cloud storage shows the full warning.
6. Keep the page open until it's done. At the end it says, for example, "42 added, 3 already there, 1 not a photo",
   and a new camera's folder shows up in **Folders & cameras** right away.
   No [animal-spotting models](download-the-detection-models.md) yet? It says the photos wait in line until they're
   downloaded.

![The Upload photos card while 40 photos go to one camera: 12 of 40, an orange bar, the size sent, the speed and the time left, a Stop button and Keep this page open until it's done](../images/settings-upload-progress.webp)

- An upload never overwrites or deletes anything. Pick the same photos again later and only the new ones are sent.
- A photo the server has already (sent before, or from an SD card or another storage, under any name) is
  "already there" and isn't saved or counted again.
- **A photo without a date isn't saved.** The server has to know when it was taken. At the end the page lists these photos by
  name. Edited photos, and ones sent in a message, often lose their date: pick the one from the camera's card.
- **Stop** keeps the photos sent so far.
- With several storages, **Save to** picks where they go.
- Only you, the owner, can upload. A share key never can.

<details>
<summary>If it can't save</summary>

![The Upload photos card when it's done: 40 added. This server has no animal models yet, so the new photos wait in line until they're downloaded](../images/settings-upload-done.webp)

Google Drive, OneDrive, a shared link and a folder on the server's computer are read-only: it says "Your photos
live in a folder this server can only read". Press **Keep uploads on this server**: the server makes its own photo
folder (on its USB drive, or its own disk) and the photo picker opens. Your photos where they are now aren't moved
or changed, and they're still read. **Not now** closes it.

![Upload photos when the photo folder can only be read: the plain words, Keep uploads on this server and Not now](../images/web-upload-read-only.webp)

With a read-only login or key on your own storage it says it can't save there: give it read, write and delete
in that folder only ([write access](../sources.md#write-access-for-upload-photos)), or keep photos on this server.
Step by step: [Upload photos](../install/upload/README.md). The full warning:
[Giving the server write access](../write-access.md).

</details>
