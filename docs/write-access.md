# Giving the server write access

Normally the server only **reads** your photo storage. **Upload photos** (the web app and the CheapHunter app) is
the one feature that **writes** to it: it saves the photos you upload into your storage, in a folder for each
camera. Read this before you use it. The web app and the app show the same warning, and the server refuses to save
anything into a storage until you've accepted it there (it records when, and asks again if the warning changes).

## The warning, in full

- Uploading saves photos into your storage, in a folder for each camera. Until now the server only read from it.
- Giving the server write access means a bug, a wrong setting or a server someone broke into could change or
  delete files there. The server is built never to overwrite or delete anything, but software can fail.
- Keep your own backup of everything in this storage, and check it now and then.
- If you're unsure, use a separate folder or share just for uploads (or a login that can only write there), and
  make a backup first.
- You alone are responsible for your storage, your files and your backups.
- CheapHunter Forecast is provided as is, with **NO WARRANTY**, under the GPL-3.0-or-later license
  ([LICENSE](../LICENSE), sections 15 and 16: no warranty, no liability). Its authors aren't responsible for lost,
  changed or damaged files.

## What we recommend

1. **Make a backup first** of the folder or share your photos are in.
2. **Give uploads their own place if you can:** a separate share or folder on your NAS just for the server, or a
   login (or S3/B2 key) that can write only to the photo folder, and can't delete. Never your main account or admin
   password. How, for each kind of storage (S3, Wasabi, B2, R2, SFTP, SMB, WebDAV):
   [Write access for Upload photos](sources.md#write-access-for-upload-photos).
3. Keep the login the server **reads** with read-only if you like, and add a second connection that can write to
   the same folder for uploads: **Upload photos → Save with**.

## What the server does, and never does

- It writes only **new** files, in `<camera>/<date>/` inside your photo folder. A name that's taken gets a new
  one (`IMG_0001~2.JPG`): it never overwrites, renames, moves or deletes anything.
- It writes with its own short-lived connection per photo, never through the read-only connection it reads photos
  with.
- If your storage says no (a read-only login, a full disk), the upload stops and says so in plain words. Photos
  are never quietly saved somewhere else instead.
- Google Drive and OneDrive are connected **read-only** and public share links are read-only too: uploads aren't
  offered for them. Copy photos there yourself, or keep photos on the server (Storage).
- A folder mounted into the server (`PHOTO_DIR`, read-only) is never written either.

Step by step: [Upload photos](install/upload/README.md). For developers: [API](api.md#upload-photos-admin-only).
