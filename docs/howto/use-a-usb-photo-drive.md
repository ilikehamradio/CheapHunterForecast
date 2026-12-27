---
title: Keep photos on a USB drive plugged into the server
summary: Settings → Photos → Keep photos on this server → Storage shows the drive; press Read photos from the drive to use it.
keywords: usb drive, external drive, photo drive, storage, free space, CHFPHOTOS, raspberry pi, disk
synonyms: plug in a hard drive, external hard drive, drive full, drive not found, read only drive, use my usb stick
section: Adding photos
order: 50
image: settings-storage.webp
disclaimers: none
---
On a new Raspberry Pi with a photo drive, do this right after setup: setup doesn't ask about the drive.

1. Open **Settings → Photos** and unfold **Keep photos on this server**.
2. The **Storage** card shows the drive's name and format, how much space is free, and whether it's healthy.
3. Press **Read photos from the drive** (or **from here**, the server's own disk) to make it a storage and the
   default for SD cards, the SFTP inbox and uploads. In the new pages the button is **Keep photos on this server**.

![Settings, Storage: the drive, its free space and health](../images/settings-storage.webp)

- **"Read-only"** or **"Not responding"**: unplug the drive, check it on a computer, plug it back in, and restart
  the server.
- Under 2 GB or 5% free you get a warning: move old photos off it, or use a bigger drive.

<details>
<summary>Adding a drive later</summary>

Rename the drive `CHFPHOTOS`, plug it in, add `DRIVE=photo-drive` and `DRIVE_FS=...` to `.env` (Portainer: the
stack's environment variables) and run `docker compose up -d` again. The Storage card shows the lines to add for the
format you pick. Details: [The photo drive](../setup-guide.md#the-photo-drive).

</details>
