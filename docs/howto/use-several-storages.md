---
title: Read photos from several storages, and pick the default
summary: Settings → Photos & storage → Add photo storage, then Read this folder too. The default storage gets the photos from SD cards, the SFTP inbox and uploads.
keywords: several storages, multiple storages, default storage, add a storage, make default, stop reading, remove storage
synonyms: two nas, cloud and nas, more than one place, where do uploads go, default storage, add another drive, stop reading storage
section: Photo source
order: 130
image: settings-storages.webp
disclaimers: file-moves, delete
---
1. Open **Settings → Photos & storage** and tap **Add photo storage**. Connect it and pick its folder
   ([how](connect-your-photos.md)).
2. Press **Read this folder too** to read it as well as the storage you have. **Folders and cameras** opens, so you
   can [pick each folder's camera](pick-the-camera-for-each-folder.md).
3. To send uploads to another storage, tap that storage under **Where your photos are** and press **Make it the default
   storage**.
4. **Stop reading** pauses a storage (**Read it again** resumes it). **Remove** takes it off, and asks: **Keep the
   results** or **Remove the results too**. The photos in the storage are never touched.

![Photo storage with three storages: this server, a NAS marked default storage, and Wasabi, which isn't answering, opened to show Stop reading, Make it the default storage and Remove](../images/settings-storages.webp)

- Photos from SD cards, the SFTP inbox and uploads go to the **default storage**, into a folder per camera and
  date, as if you had copied them yourself.
- If the default can't take them (read-only, not answering, or its write warning isn't accepted yet), they wait
  safely on this server and **Folders and cameras** says so.
- A storage the server can only read can't be the default: the button isn't there.
- If the default is removed or stopped, the next storage that can take writes becomes the default, and a note in
  **Folders and cameras** says so.

Removing a storage, or photos in Sync, keeps the copies of those photos on another storage counted: each counts
there now.

More: [Several storages at once](../sources.md#several-storages-at-once).
