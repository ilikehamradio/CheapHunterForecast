<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 5 of 9**
<!-- /nav -->

# A Raspberry Pi: use the drive for photos

**Only on a Raspberry Pi, or with a drive plugged in.** Don't see this step? Go on to the next one.

- **The page shows your drive?** Tap **Read photos from the drive**, then **Continue**.
- **It says "No external drive is set up"?** Open **Use a USB stick or hard disk for photos** for the steps, or tap
  **Skip for now**: you can add a drive later. (In the new pages that line is **Use a USB flash drive or hard drive**.)

<img src="../../images/setup-storage.webp" width="320" alt="The setup page on a Raspberry Pi with no drive yet: No external drive is set up, the steps to rename a drive CHFPHOTOS and add it, and Skip for now">

**What you'll see:** with a drive, its name, how much space is free and whether it's healthy. The picture shows a Pi
with no drive yet.

<details>
<summary>If it doesn't work</summary>

- **"No external drive is set up", but it's plugged in:** the drive isn't named `CHFPHOTOS`, or `DRIVE=photo-drive` is missing from
  `.env`. See [Pi step 20](../pi/20-drive.md). You can also set it up later in
  **Settings → Photos → Keep photos on this server → Storage**.
</details>

<!-- nav-bottom -->
---

[← Back](04-address.md) · [Next →](06-photos.md)
<!-- /nav-bottom -->
