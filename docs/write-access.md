# Giving the server write access

Normally the server only **reads** your photo storage. Three features **write** to it: **Upload photos** (the web
app and the CheapHunter app) saves the photos you upload into your storage, in a folder for each camera;
**moving loose photos into a folder** ([Loose photos at the top](install/tidy/README.md)), only when you say yes,
copies each loose photo and trail-cam video at the top of a storage into a new or existing camera folder, checks
the copy, then deletes the original; and **deleting copies** ([how](howto/check-your-cameras-list.md)), only when
you ask and confirm, removes files that are exact copies of photos already counted. Read this before you use it. The web app and the app show the same warning, and the server refuses to save
anything into a storage until you've accepted it there (it records when, and asks again if the warning changes).

## The warning, in full

- Uploading photos, and moving loose photos into a folder when you ask for it, write to your storage. Until now the
  server only read from it.
- Moving photos (and trail-cam videos) copies each one, checks the copy, then deletes the original. So the login
  needs to be able to delete there. Uploads only add files.
- Giving the server write access means a bug, a wrong setting or a server someone broke into could change or
  delete files there. The server is built never to overwrite anything, and to delete only a photo it has just
  copied and checked, but software can fail.
- Keep your own backup of everything in this storage, and check it now and then.
- Use a login that can read, write and delete only in this folder, share or bucket, never your main account. If
  you're unsure, give the server a separate folder or bucket of its own, and make a backup first.
- You alone are responsible for your storage, your files and your backups.
- CheapHunter Forecast is provided as is, with **NO WARRANTY**, under the GPL-3.0-or-later license
  ([LICENSE](../LICENSE), sections 15 and 16: no warranty, no liability). Its authors aren't responsible for lost,
  changed or damaged files.

Deleting copies asks by itself, every time: "Delete 5 copies from your photo storage? The other copy of each photo
stays. Deleting is final: there's no undo. Software can fail, so keep your own backup."

## What we recommend

1. **Make a backup first** of the folder or share your photos are in.
2. **Give the server a login (or S3/B2/R2 key) that can read, write and delete in the photo folder, share or bucket
   only**, never your main account or admin password. Moving files needs delete: moving a loose photo means copying
   it, checking the copy and deleting the original. If you're unsure, give the server a separate folder, share or
   bucket of its own. How, for each kind of storage (S3, Wasabi, B2, R2, SFTP, SMB, WebDAV):
   [Write access](sources.md#write-access-for-upload-photos).
3. Keep the login the server **reads** with read-only if you like, and add a second connection that can write to
   the same folder for uploads: **Upload photos → Save with**.

## What the server does, and never does

- Uploads write only **new** files, in `<camera>/<date>/` inside your photo folder. A name that's taken gets a new
  one (`IMG_0001~2.JPG`): an upload never overwrites, renames, moves or deletes anything.
- Moving loose photos (only after your yes) touches only the photos and trail-cam videos (`.MP4`, `.AVI`, `.MOV`
  and the like) at the top of the storage and in its dated and memory-card folders there: each is copied into the
  folder you picked, new or an existing camera folder (never over a file that's there: a taken name gets `~2`), the
  copy is read back and compared (size and SHA-256), and only then is the original deleted. Videos move but aren't
  checked for animals. Camera folders, other files and hidden files are left alone; a folder it emptied is removed only if it's empty. If it stops partway
  (a crash, a restart, the storage saying no or being full), every photo is in one place or the other, and it picks up where it
  stopped. A login that can write but not delete stops it at the first photo and says why: give it delete in that folder
  (moving files needs it), or leave the photos where they are.
- Deleting copies (only after your yes) reads both files again, compares every byte, renames the copy for a moment to
  make sure the two names aren't one file, compares once more, and only then deletes it. The counted photo always
  stays. If it stops partway or the storage stops answering, no more copies are deleted, the
  page names the file that may be called `….chf-copy` for now, and the server gives it its name back by itself once
  the storage answers. Copies in another storage, and photos that only have the
  same time and size, are never deleted.
- It writes with its own short-lived connection per photo, never through the read-only connection it reads photos
  with.
- If your storage says no (a read-only login, a full disk), the upload stops and says so in plain words. Photos
  are never quietly saved somewhere else instead.
- Google Drive and OneDrive are connected **read-only** and public share links are read-only too: uploads aren't
  offered for them. Copy photos there yourself, or keep photos on the server (Storage).
- A folder mounted into the server (`PHOTO_DIR`, read-only) is never written either.

Step by step: [Upload photos](install/upload/README.md). For developers: [API](api.md#upload-photos-admin-only).
