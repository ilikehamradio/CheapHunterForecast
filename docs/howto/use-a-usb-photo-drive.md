---
title: Keep photos on a USB drive plugged into the server
summary: Settings → Photos & storage → This server's disk shows the drive; press Keep uploads on this server to use it.
keywords: usb drive, external drive, photo drive, storage, free space, CHFPHOTOS, raspberry pi, disk
synonyms: plug in a hard drive, external hard drive, drive full, drive not found, read only drive, use my usb stick
section: Adding photos
order: 50
image: settings-storage.webp
disclaimers: none
---
1. Open **Settings → Photos & storage** and find **This server's disk**.
2. It shows the drive's name and format, how much space is free, and whether it's healthy.
3. Press **Keep uploads on this server** (or **… instead**) to make it a storage and the default for SD cards, the SFTP inbox and
   uploads. No button? Then the server reads the photos there already.

![This server's disk: the drive CHFPHOTOS, exFAT, 13 GB of 16 GB free, Healthy: photos can be saved](../images/settings-storage.webp)

- **"Read-only"** or **"Not responding"**: unplug the drive, check it on a computer, plug it back in, and restart
  the server.
- Under 2 GB or 5% free you get a warning: move old photos off it, or use a bigger drive.

<details>
<summary>Adding a drive later</summary>

Press **Use a USB flash drive or hard drive** (on a Raspberry Pi, **Use a USB drive (best on a Raspberry Pi)**) for the
steps: rename the drive `CHFPHOTOS` (nothing on it is erased), plug it in, pick how it's formatted, add the lines it
shows to `.env` (Portainer: the stack's environment variables) and restart the server with `docker compose up -d`.
Details: [The photo drive](../setup-guide.md#the-photo-drive).

</details>
