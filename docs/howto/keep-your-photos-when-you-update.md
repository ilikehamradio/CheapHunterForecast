---
title: Keep your photos when you update
summary: Photos kept on the server (uploads, the SFTP inbox, SD cards) need a photos volume, or an update deletes them. Copy them first, then add two photos lines to your stack.
keywords: photos volume, lasting volume, lost photos, update, upgrade, portainer, stack, docker desktop, nas, drive
synonyms: photos gone after update, my photos disappeared, lost uploads, photos aren't on a lasting volume, add a photos volume, keep photos when updating
section: Backup and moving
order: 15
image: web-photos-at-risk.webp
disclaimers: as-is
---
You need this if the server shows **"Your photos aren't on a lasting volume"** or **"Your photos are on a Docker
volume without a name"**, or if your stack has no `/drive` line.
That's the stacks from v0.1.24 or older in the Portainer, NAS and Windows-or-Mac guides. Photos from
cloud storage, or from a photo folder of your own, aren't affected. The one-line installer, the Raspberry Pi guide
and Docker Compose with the project's `docker-compose.yml` already keep them: nothing to do.

![The red warning at the top of the web app: Your photos aren't on a lasting volume and will be lost when the server updates. Add a photos volume, with a link and an I understand button](../images/web-photos-at-risk.webp)

1. **Before you update, keep a copy** of the photos you uploaded, sent to the SFTP inbox or copied from SD cards.
   They are usually still on the SD card or your phone: keep those, and that's enough. Other ways: see below.
2. Open your stack. Portainer: **Stacks → cheaphunter-forecast → Editor**. Windows or Mac: open
   `docker-compose.yml` in a text editor.
3. Under the line `- forecast-data:/data`, add this line, lined up with it:

   ```yaml
         - photos:/drive
   ```

4. At the bottom, under `name: cheaphunter-forecast-data`, add these two lines:

   ```yaml
     photos:
       name: cheaphunter-internal-storage
   ```

5. Update. Portainer: **Update the stack**. Windows or Mac: `docker compose up -d` in that folder.
6. Put the photos back: [upload them](upload-photos.md) or [copy the SD card](import-an-sd-card.md) again.
   Photos already there are skipped.

The warning is gone once the photos are on the volume. **Settings → Photos → Keep photos on this server → Storage**
says it too.

<details>
<summary>Other ways to keep a copy first</summary>

- **Windows or Mac (Docker Desktop):** **Containers →** the forecast container **→ Files**. Open
  `/drive/CheapHunter/photos`, right-click it and choose **Save**, then pick a folder on your computer.
- **Portainer:** it has no button to download files from a container, and its **Console** can't copy files to
  your computer. In a terminal on the server (the container name is the one in your stack):
  `docker cp cheaphunter-forecast:/drive/CheapHunter/photos ./cheaphunter-photos`
- The web app has no "download all photos" button.

Don't remove the stack or the container before you have the copy.
</details>

<details>
<summary>Why this happens</summary>

An update replaces the container. Whatever the server keeps outside a Docker volume is inside the container, and
goes with it. Photos kept on the server go to `/drive`, so `/drive` needs a volume. The image now gives `/drive` a
volume by itself if the stack doesn't, but that one has no name: Portainer's **Update the stack**, or removing the
stack, starts an empty one. The old one stays under **Volumes** (unused, with a long number for a name) until
someone removes it, so photos lost that way can still be copied off it. Give the volume a name, as above, and
updates keep it. The server's settings, results and models are in `cheaphunter-forecast-data`, which every guide
already names.
</details>
