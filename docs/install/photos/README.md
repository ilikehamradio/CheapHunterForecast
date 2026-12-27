[Start](../start.md) › **Connect your photos**

# Connect your photos

Setup is done. Now tell the server where the photos are. Everything is in the web app: **Settings → Photos → Photo source →
Choose your storage**. It asks **Where are your trail-camera photos?**: **Google Drive**, **OneDrive** or **On this
computer** (a USB drive or a folder). Everything else (a NAS, Nextcloud, SFTP, a storage bucket, a share link) is
under **More choices for tech folks**.

<img src="../../images/settings-storage-picker.webp" width="560" alt="Where are your trail-camera photos? Three big tiles: Google Drive, OneDrive and On this computer, and More choices for tech folks (NAS, Nextcloud, SFTP, S3…) folded below">

> These steps and pictures show the server's **older pages**. If your screen looks like the CheapHunter app instead,
> tap **Settings → Open the older pages** first.

## At home

- [A USB drive on the server (Raspberry Pi) →](drive.md)
- [Copy from your phone or computer (SFTP inbox) →](sftp-inbox.md)
- [Put a camera's SD card into the server →](sd-card.md)
- [Upload photos from the web page or the app →](../upload/README.md)
- [A folder on the server's computer →](folder.md)
- [Your own NAS or computer (SFTP, SMB or WebDAV) →](nas.md)

## In the cloud

- [Nextcloud or ownCloud →](nextcloud.md)
- [A storage bucket: S3, Backblaze B2, Cloudflare R2 →](bucket.md)
- [Google Drive or OneDrive →](google-onedrive.md)

<details>
<summary>Photos loose at the top of your storage, not in a folder per camera?</summary>

They wait until you say which camera took them. The server can also move them into a folder of their own for you,
after asking: [Loose photos at the top](../tidy/README.md).
</details>

<details>
<summary>Photos in Dropbox, MEGA, iCloud or something else?</summary>

The server only connects where you can give it limited, cancelable access, so those aren't offered
([why only these](../../sources.md#why-only-these)). Sync the camera folder to one of the places above (a NAS, say)
with that service's own app, and connect that.
</details>

---

[← Back: set it up in the browser](../setup/README.md) · [Skip: pair the app →](../app/README.md)
