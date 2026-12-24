---
title: Read photos from several storages, and pick the default
summary: Add a storage in Folders & cameras; the one marked Default gets new SD-card, SFTP-inbox and uploaded photos.
keywords: several storages, multiple storages, default storage, add a storage, make default, stop reading, remove storage
synonyms: two nas, cloud and nas, more than one place, where do uploads go, default storage, add another drive, stop reading storage
section: Photo source
order: 130
image: settings-folders.webp
disclaimers: file-moves, delete
---
1. Open **Settings → Photos → Folders & cameras**.
2. Press **Add a storage** to read one more place too. Its folders start checked.
3. In a storage's box, press **Make default** to send new photos there.
4. **Stop reading** pauses a storage (**Read again** resumes it). **Remove…** takes it off, and asks whether to keep
   or remove the photos already here.

![Folders & cameras: three storages, one marked Default, one not answering, each with its folders and cameras](../images/settings-folders.webp)

- New SD-card imports, SFTP-inbox photos and uploads go to the **default** storage, into a folder per camera and
  date, as if you had copied them yourself.
- If the default can't take them (read-only, not answering, or its write warning isn't accepted yet), they wait
  safely on this server and the card says why.
- If the default is removed or stopped, the next storage that can take writes becomes the default, and a note says so.

Removing a storage, or photos in Sync, keeps the copies of those photos on another storage counted: each counts
there now.

More: [Several storages at once](../sources.md#several-storages-at-once).
