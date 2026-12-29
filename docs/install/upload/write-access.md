[Start](../start.md) › [Upload photos](README.md) › **Your own storage**

# Your NAS, server or cloud storage

Uploads are saved **into that storage**, in a folder for each camera. That means the server needs permission to
**write** there, and the login you connected with may only be allowed to read (that's what we recommended).

1. **Make a backup** of the photo folder first.
2. Either give that login write access to the photo folder, **or** connect the same folder a second time with a
   login that can write (**Settings → Photos & storage → Add photo storage**, then **Read this folder too**), then pick it under
   **Upload photos → Save to**.

<details>
<summary>How to give write access, in that one place only</summary>

Read, write and delete, limited to the photo folder, share or bucket (the server also moves loose photos, which
deletes each original after its copy is checked). Never your main account. Unsure? Give the server a separate folder
or bucket of its own, and keep a backup.

- **S3, Wasabi, MinIO:** add `s3:PutObject` and `s3:DeleteObject` on that bucket only to the key's policy.
- **Backblaze B2:** a **Read and Write** key for that bucket only.
- **Cloudflare R2:** an **Object Read & Write** token for that bucket only.
- **SFTP, SMB, WebDAV, Nextcloud, ownCloud:** a user with read and write (including delete) permission on the photo
  folder only.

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
