[Start](../start.md) › [Upload photos](README.md) › **Your own storage**

# Your NAS, server or cloud storage

Uploads are saved **into that storage**, in a folder for each camera. That means the server needs permission to
**write** there, and the login you connected with may only be allowed to read (that's what we recommended).

1. **Make a backup** of the photo folder first.
2. Either give that login write access to the photo folder, **or** connect the same folder a second time with a
   login that can write (Settings → Photos → Photo source → Connect other storage), then pick it under
   **Upload photos → Save with**.

<details>
<summary>How to give write access, but never delete</summary>

- **S3, Wasabi, MinIO:** add `s3:PutObject` to the key's policy, without `s3:DeleteObject`.
- **Backblaze B2:** a key with `writeFiles`, without `deleteFiles`.
- **Cloudflare R2:** its tokens can't write without delete; keep a backup, or keep it read-only.
- **SFTP, SMB, WebDAV, Nextcloud, ownCloud:** a user with write permission on the photo folder.

Step by step, with policy examples: [Write access for Upload photos](../../sources.md#write-access-for-upload-photos).
</details>

**What you'll see:** "Saved to" names your storage. If it says the storage is read-only, the login can't write yet.

<details>
<summary>Why the warning?</summary>

A server that can write could, through a bug or a break-in, change or delete files. Read
[Giving the server write access](../../write-access.md) before you go on: you accept it once per storage.
</details>

---

[← Back](README.md) · [Next: open Upload photos →](01-open.md)
