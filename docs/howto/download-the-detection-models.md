---
title: Download the animal-spotting models
summary: Settings → Advanced → Detection models → Download models (about 390 MB, once); photos start being processed by themselves.
keywords: models, download models, detection, megadetector, bioclip, 390 MB, animal spotting, check the files
synonyms: models aren't installed, animal spotting not ready, photos waiting, nothing being detected, download the ai, models missing
section: Models and counting
order: 10
image: settings-models-download.webp
disclaimers: privacy
---
The server needs two AI models to find animals in photos. If you did this in the setup wizard, there's nothing to
do here.

1. Open **Settings** and tap **Download the animal models** under **Needs a look**, or open
   **Settings → Advanced → Detection models**.
2. Tap **Download models**.
3. Wait. A bar shows how far along it is and about how long is left. You can leave the page: the server keeps going.
4. When it's done it says **Ready**: "Your server can spot animals and tell species apart." **Settings → Status** says
   **Animal detector: Ready**. No restart is needed.

![The Detection models screen on a server without them: Not installed, a one-time download of about 390 MB, the Download models button, and the two files marked Not installed](../images/settings-models-download.webp)

- Stopped or the connection dropped? Tap **Try again**: it carries on where it stopped.
- It's an ordinary anonymous download from this project's GitHub release, with nothing about you, your location or
  your photos.

<details>
<summary>Check the files, and offline servers</summary>

![The Detection models screen once installed: Ready, both files marked Installed, Check the files, the credits, and the Species model and re-check row](../images/settings-models.webp)

**The files** shows each file's name and size and whether it's installed, with the credits below (MegaDetector,
Apache-2.0; BioCLIP 2, MIT). **Check the files** compares them with the release's. Files you copied in yourself are
found within a minute and show as **Your own copy**. A server with no internet access can be given the files by
hand: [build or copy them yourself](../setup-guide.md#instead-build-or-copy-them-yourself-offline-servers). From a
terminal: `chforecast models download`.

</details>
