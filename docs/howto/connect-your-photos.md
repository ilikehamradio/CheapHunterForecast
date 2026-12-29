---
title: Choose where the server reads your photos
summary: Settings → Photos & storage → Add photo storage, then pick your folder, NAS, cloud or bucket.
keywords: photo source, storage, connect, choose your storage, where are your trail-camera photos, more choices for tech folks, NAS, cloud, folder, read-only, add photo storage
synonyms: connect my photos, where are my pictures, add storage, link my cloud, photos location, hook up my NAS, set photo folder
section: Photo source
order: 20
image: settings-storage-picker.webp
disclaimers: privacy, file-moves
---
1. Open **Settings → Photos & storage** and tap **Add photo storage**.
2. It asks **Where are the photos?** Pick one:
   - **Simple:** **A folder on this server** (photos already in the server's photo folder), or **A share link**
     ([how](use-a-public-share-link.md)).
   - **On this server:** [a drive plugged into it](use-a-usb-photo-drive.md), the
     [SFTP inbox](use-the-sftp-inbox.md) or [SD-card import](import-an-sd-card.md). These take you back to
     **Settings → Photos & storage**, where they're turned on.
   - **Your own server or NAS:** WebDAV, SFTP or a Windows share ([how](connect-a-nas-or-your-own-server.md)).
   - **Nextcloud or ownCloud** ([how](connect-nextcloud-or-owncloud.md)).
   - **Bucket storage (S3)** ([how](connect-a-storage-bucket.md)).
   - **Cloud sign-in, read-only:** Google Drive or OneDrive ([how](connect-google-drive-or-onedrive.md)).
3. Fill in the form and press **Connect** (or sign in), then [choose the folder](choose-the-photo-folder.md).

![Add photo storage: Where are the photos?, with A share link under Simple, a drive, the SFTP inbox and SD-card import under On this server, and WebDAV, SFTP and Windows share under Your own server or NAS](../images/settings-storage-picker.webp)

- The server only lists and reads photos. A **read-only** login or key is the safest choice.
- Only [Upload photos](upload-photos.md), copies from SD cards and the SFTP inbox, and
  [moving loose photos](move-loose-photos-into-a-folder.md) write to a storage.

<details>
<summary>More detail</summary>

![The rest of the list: Nextcloud and ownCloud, bucket storage with S3-compatible and Backblaze B2, and the read-only cloud sign-in with Google Drive and OneDrive](../images/settings-storage-picker-more.webp)

Only services where you can give limited, cancelable access are offered
([why only these?](../sources.md#why-only-these)). What to enter for each is in
[Photo sources](../sources.md#what-to-enter-for-each-provider), and the step-by-step pages are in
[Connect your photos](../install/photos/README.md). A connection to a service that's no
longer supported (Dropbox, MEGA, FTP, ...) shows a notice: see
[change or remove a connection](change-or-remove-a-connection.md).

</details>
