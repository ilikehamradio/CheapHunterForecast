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

1. Press **Download models** on the notice at the top of the page (or in the **Getting started** card), or open
   **Settings → Advanced → Detection models**.
2. Click **Download models**.
3. Wait. A bar shows how far along it is and about how long is left. You can close the page: the server keeps going.
4. When it's done: "Ready: your server can spot animals and tell species apart", and **Settings → Status** says
   **Animal spotting: ready**. No restart is needed.

![The Detection models card on a new server: a one-time download of about 390 MB, a big Download models button, the credits and a closed Details section](../images/settings-models-download.webp)

- Stopped or the connection dropped? Click **Try again**: it carries on where it stopped.
- It's an ordinary anonymous download from this project's GitHub release, with nothing about you, your location or
  your photos.

<details>
<summary>Check the files, and offline servers</summary>

![The Detection models card once installed: ready, the credits, and Details open with both files' size, SHA-256 and status, and Check the files](../images/settings-models.webp)

**Details** shows the file names, sizes and SHA-256 hashes, where they come from and the credits (MegaDetector,
Apache-2.0; BioCLIP, MIT). **Check the files** compares them with the release's. If a file isn't the release's,
**Replace with the release's files** downloads it again. Files you copied in yourself are found within a minute and
show as "your own copy". A server with no internet access can be given the files by
hand: [build or copy them yourself](../setup-guide.md#instead-build-or-copy-them-yourself-offline-servers). From a
terminal: `chforecast models download`.

</details>
