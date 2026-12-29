<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 22 of 23**
<!-- /nav -->

# Start the server

```sh
docker compose --profile sdcard up -d
```

![The terminal on the Pi: docker compose --profile sdcard up -d, then the network Created and the sdcard and forecast containers Started](../images/pi-up.webp)

**What you'll see:** a download (a few minutes), then a list of lines ending in **Created** and **Started**.

<details>
<summary>What is <code>--profile sdcard</code>?</summary>

It also starts the small helper that copies trail-camera SD cards by itself when you plug them in (you turn that
on later in **Settings → Photos & storage**). Leave `--profile sdcard` out if you never want it. What the helper may and may not do:
[SD-card import](../../setup-guide.md#sd-card-import).
</details>

<details>
<summary>If it doesn't work</summary>

- **"error while mounting volume", "no such file or directory":** the drive isn't plugged in or isn't named
  `CHFPHOTOS`. Fix that, then run the command again.
- **"invalid argument" or "unknown filesystem type":** `DRIVE_FS` doesn't match the drive. Fix `.env`, run
  `docker volume rm cheaphunter-photo-drive`, then the command again.
- **"failed to copy file info ... lchown ... operation not permitted":** your `docker-compose.yml` is from
  v0.1.8 or older. Download it again (step 21), or add `:nocopy` to its two `:/drive` lines
  (`- ${DRIVE:-internal-storage}:/drive:nocopy`), then run the command again.
</details>

<!-- nav-bottom -->
---

[← Back](21-files.md) · [Next →](23-open.md)
<!-- /nav-bottom -->
