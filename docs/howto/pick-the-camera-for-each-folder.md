---
title: Pick the camera for each folder (Folders & cameras)
summary: Settings → Photos → Folders & cameras: check the folders to read, pick each one's camera, then press Save changes.
keywords: folders and cameras, assign camera, check folders, no camera yet, main camera, save changes, renamed folder
synonyms: folder shows no camera yet, assign photos to a camera, two folders one camera, camera folder renamed, photos not counted, stop reading a folder
section: Photo source
order: 110
image: settings-folders.webp
disclaimers: none
---
1. Open **Settings → Photos → Folders & cameras**. Each storage the server reads has its own box.
2. **Check** the folders that hold trail-camera photos. An unchecked folder isn't read.
3. **Pick the camera** for each folder: one that's here, **New camera "…"** named like the folder, or **New
   camera…** with your own name.
4. Read **Save will do this:** it lists what will change (**NAS › WaterHole2 → Water hole**).
5. Press **Save changes** (it counts them: **Save 2 changes**). Nothing changes before that.

![Folders & cameras: three storages, each folder with its storage and the camera picked for it, loose photos at the top with no camera yet, what Save will do, Not saved yet and Save 2 changes](../images/settings-folders.webp)

- Photos that move to another camera keep their results.
- **Loose photos at the top** say **no camera yet** and aren't read until you pick their camera, or
  [move them into a folder](move-loose-photos-into-a-folder.md).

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
