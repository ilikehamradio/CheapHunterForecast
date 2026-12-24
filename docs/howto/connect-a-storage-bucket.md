---
title: Connect S3, Backblaze B2 or another storage bucket
summary: Pick S3-compatible or Backblaze B2, paste a key that can only read that one bucket, and click Test connection.
keywords: S3, bucket, Backblaze, B2, Wasabi, Cloudflare R2, MinIO, AWS, access key
synonyms: photos in s3, amazon bucket, backblaze, wasabi, r2 bucket, cloud bucket, access key
section: Photo source
order: 60
image: settings-photo-source.webp
disclaimers: secrets, privacy
---
1. In your storage service, make a key that can **only read** the bucket with your photos.
2. In the web app, open **Settings → Photos → Photo source → Choose your storage**, then **More choices for tech folks**.
3. Under **Bucket storage (S3)**, pick **S3-compatible (AWS, R2, Wasabi, MinIO, ...)** or **Backblaze B2**.
4. Fill in the key (**Access key ID** and **Secret access key**, or for B2 **Key ID** and **Application key**) and,
   optionally, the **Bucket**. For S3-compatible, also pick the **Provider** and paste its **Storage address**.
5. Click **Test connection**, then [choose the folder](choose-the-photo-folder.md).

![Settings, Photo source: up to date, photos done, the storage in use, and the Choose your storage button below](../images/settings-photo-source.webp)

The server never tries to create the bucket, and with a read-only key it can't change anything.

Step by step for each service: [Amazon S3](../sources.md#amazon-s3-aws), [Wasabi](../sources.md#wasabi),
[Backblaze B2](../sources.md#backblaze-b2-key), [Cloudflare R2](../sources.md#cloudflare-r2).
