---
title: Choose where the server reads your photos
summary: Settings → Photos → Photo source → Choose your storage, then pick your folder, NAS, cloud or bucket.
keywords: photo source, storage, connect, choose your storage, where are your trail-camera photos, more choices for tech folks, NAS, cloud, folder, read-only
synonyms: connect my photos, where are my pictures, add storage, link my cloud, photos location, hook up my NAS, set photo folder
section: Photo source
order: 20
image: settings-storage-picker.webp
disclaimers: privacy, file-moves
---
1. Open **Settings → Photos → Photo source**.
2. Click **Choose your storage** (or **Connect other storage**).
3. It asks **Where are your trail-camera photos?** Pick one of the big tiles:
   - **Google Drive** or **OneDrive**: a read-only sign-in ([how](connect-google-drive-or-onedrive.md)).
   - **On this computer**: then **A USB drive or hard disk**, **A folder on this computer** or **SD cards from the
     cameras**.
   - Anything else? Open **More choices for tech folks (NAS, Nextcloud, SFTP, S3…)**: **Paste a share link**
     ([how](use-a-public-share-link.md)), the SFTP inbox, **Your own server or NAS** (WebDAV, SFTP or SMB,
     [how](connect-a-nas-or-your-own-server.md)), **Nextcloud or ownCloud** ([how](connect-nextcloud-or-owncloud.md))
     and **Bucket storage (S3)** ([how](connect-a-storage-bucket.md)).
4. Fill in the form and click **Test connection**, then [choose the folder](choose-the-photo-folder.md).

![Where are your trail-camera photos? Three big tiles: Google Drive, OneDrive and On this computer, and More choices for tech folks (NAS, Nextcloud, SFTP, S3…) folded below](../images/settings-storage-picker.webp)

- The server only lists and reads photos. A **read-only** login or key is the default and the safest choice.
- Only [Upload photos](upload-photos.md) and [moving loose photos](move-loose-photos-into-a-folder.md) need write
  access, and you're asked first.

<details>
<summary>More detail</summary>

Only services where you can give limited, cancelable access are offered
([why only these?](../sources.md#why-only-these)). What to enter for each is in
[Photo sources](../sources.md#what-to-enter-for-each-provider), and the step-by-step pages are in
[Connect your photos](../install/photos/README.md). A connection made with an older version to a service that's no
longer supported (Dropbox, MEGA, FTP, ...) shows a notice: see
[change or remove a connection](change-or-remove-a-connection.md).

</details>
