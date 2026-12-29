[Start](../start.md) › **Connect your photos**

# Connect your photos

Setup is done. Now tell the server where the photos are. Everything is on your server's web page: **Settings → Photos & storage →
Add photo storage** lists every place it can read photos from.

<img src="../../images/settings-storage-picker.webp" width="420" alt="Add photo storage, Where are the photos?: A share link; on this server, a drive plugged in, the SFTP inbox and SD-card import; and your own server or NAS, with WebDAV, SFTP and SMB">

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
