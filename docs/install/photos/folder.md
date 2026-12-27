[Start](../start.md) › [Connect your photos](README.md) › **Folder**

# A folder on the server's computer

The photos are in a folder on the same computer, one subfolder per camera (`water/`, `creek/`, `ridge/`).

- **Installer:** it asked for this folder and mounted it already: the setup page listed your cameras. Add photos to
  that folder (`/opt/cheaphunter-forecast/photos` by default).
- **Docker Compose:** set `PHOTO_DIR=/path/to/photos` in `.env`, then `docker compose up -d`.
- **Portainer:** use Stack 2, which mounts the folder:
  [Stack 2](../../setup-guide.md#stack-2-a-photo-folder-behind-a-reverse-proxy).

<img src="../../images/settings-photo-source.webp" width="420" alt="Settings, Photo source: up to date, how many photos are done, now reading Folder on this server: /photos, and the Choose your storage button below">

**What you'll see:** in **Settings → Photos → Photo source**, "Now reading Folder on this server: /photos" and how many photos are done.

<details>
<summary>More</summary>

[How to lay out the folders](../../sources.md#how-to-lay-out-the-folders) ·
[A folder on the machine, or a NAS share](../../setup-guide.md#a-folder-on-the-machine-or-a-nas-share).
</details>

---

[← Back: other places](README.md) · [Next: pair the app →](../app/README.md)
