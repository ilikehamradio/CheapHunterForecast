[Start](../start.md) › [Connect your photos](README.md) › **Storage bucket**

# A storage bucket: S3, Backblaze B2, Cloudflare R2

1. In your storage provider's console, make a **key that can only read** the bucket with the photos. That's the
   safest choice. Want to [upload photos](../upload/README.md) into it, or let the server move loose photos into
   folders? Give the key read, write and delete on that bucket only (S3 and Wasabi `s3:PutObject` and
   `s3:DeleteObject`, a B2 **Read and Write** key, an R2 **Object Read & Write** token), and keep your own backup
   ([how](../../sources.md#write-access-for-upload-photos)).
2. **Settings → Photos & storage → Add photo storage**. Under **Bucket storage (S3)** pick **S3-compatible** or **Backblaze B2**,
   and enter the key, its secret and the bucket.
3. Tap **Connect**, then [choose the folder](choose-folder.md) that holds your camera folders.

<img src="../../images/settings-storage-picker-more.webp" width="420" alt="The lower half of Add photo storage: Nextcloud or ownCloud, Bucket storage (S3) with S3-compatible and Backblaze B2, and Cloud sign-in, read-only with Google Drive and OneDrive">

**What you'll see:** the form for your bucket, then your folders.

<details>
<summary>What to enter</summary>

[S3-compatible storage](../../sources.md#s3-compatible-storage) · [Amazon S3](../../sources.md#amazon-s3-aws) ·
[Wasabi](../../sources.md#wasabi) · [Cloudflare R2](../../sources.md#cloudflare-r2) ·
[Backblaze B2](../../sources.md#backblaze-b2)
</details>

---

[← Back: other places](README.md) · [Next: choose the folder →](choose-folder.md)
