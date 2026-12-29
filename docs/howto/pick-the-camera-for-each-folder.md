---
title: Pick the camera for each folder (Folders & cameras)
summary: Settings → Photos & storage → Folders and cameras: turn on the folders to read, pick each one's camera, then press Save.
keywords: folders and cameras, assign camera, check folders, no camera yet, main camera, save changes, renamed folder
synonyms: folder shows no camera yet, assign photos to a camera, two folders one camera, camera folder renamed, photos not counted, stop reading a folder
section: Photo source
order: 110
image: settings-folders.webp
disclaimers: none
---
1. Open **Settings → Photos & storage → Folders and cameras**. Each storage has its own list of folders.
2. **Turn on the switch** of each folder that holds trail-camera photos. A folder that's off isn't read.
3. **Pick the camera** for each folder: one that's here, or **New camera "…"** named like the folder. For another
   name, type it in the box under it.
4. Press **Save**. Nothing changes before that.

![Folders and cameras: three storages, each folder with its photo count, a switch and the camera picked for it, a new camera being named, loose photos waiting for their camera, and Save and Look again](../images/settings-folders.webp)

- Photos that move to another camera keep their results.
- **Loose photos at the top** say **waiting for its camera** and aren't read until you turn them on, pick their camera
  and save, or [move them into a folder](move-loose-photos-into-a-folder.md).
- Just added a folder to your storage? Press **Look again**.

<details>
<summary>More detail</summary>

- **Moved your photos inside a storage?** They keep their results and count once: the server finds each by its
  file name and size, or by its content when your file manager renamed it (`IMG_0002 (1).JPG`). Photos read by an
  older version are read once more, slowly, to make a fingerprint ("Fingerprinting older photos so moved ones are
  recognized: 12,300 of 37,000"). Your files are never touched.
- **Renamed a camera folder?** It stays the same camera, with its name, property, location, clock and share keys.
- **A storage that can't be read** (a drive unplugged, a share not mounted) says so, and nothing is taken for
  deleted meanwhile.
- **The same folder on two storages** (a cloud copy of your NAS) is one camera, and a photo in both counts once.
- **The same photo in two folders** (an SD card imported into one, and the camera's uploads in another) counts once
  too, whichever cameras the folders are: the server knows it by its content.
- A real folder named `main` is a camera folder like any other. Hidden files (a Mac's `._IMG_0001.JPG`) are left out.

</details>
