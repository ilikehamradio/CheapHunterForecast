[Start](../start.md) › **Loose photos at the top**

# Loose photos at the top of a storage

Photos right at the top of a storage, in dated card dumps there (`2026-11-03/`) or in a memory card's own folders
there (`DCIM/100MEDIA/`), aren't in a camera folder, so the server doesn't know which camera took them. They wait,
unread, until you decide. When you add a storage (or tap **Look for loose photos** under it in **Settings →
Photos → Folders and cameras**), the server counts them and offers to move them into a folder: a new one of their own, or a camera folder you
already have.

**Can the server write to this storage?** (The offer says so when it can't. So does **Settings → Photos & storage** when you tap the
storage.)

- [Yes: this server's photo library, or my NAS, own server or bucket with a login that can write (SFTP, SMB, WebDAV, S3, B2) →](01-offer.md)
- [No: Google Drive, OneDrive, a shared link, or a folder the server can only read →](read-only.md)
- [I'd rather leave them where they are →](leave.md)

<details>
<summary>What moves, and what never does</summary>

Photos (JPEG, what the server reads) and trail-cam videos (`.MP4`, `.AVI`, `.MOV` and the like) at the top level,
and inside the dated and card folders there. Videos move along but aren't checked for animals. Camera folders,
other files and hidden files (a Mac's `._IMG_0001.JPG`) stay exactly where they are. Moving deletes each original
after its copy is checked, so the login needs to be able to delete in that folder
([write access](../../write-access.md)).
Nothing is ever overwritten: a name that's taken gets a new one (`IMG_0001~2.JPG`).
</details>

---

[← Back: Folders and cameras](../../howto/pick-the-camera-for-each-folder.md)
