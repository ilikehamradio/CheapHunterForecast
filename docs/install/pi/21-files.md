<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 21 of 23**
<!-- /nav -->

# Download the server's settings file

Make a folder for the server, download its `docker-compose.yml` and tell it about the drive:

```sh
mkdir ~/cheaphunter && cd ~/cheaphunter
curl -fsSLO https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/docker-compose.yml
printf 'DRIVE=photo-drive\nDRIVE_FS=exfat\n' > .env
cat .env
```

![The terminal on the Pi: the folder made, docker-compose.yml downloaded, .env written, and cat .env shows DRIVE=photo-drive and DRIVE_FS=exfat](../images/pi-files.webp)

**What you'll see:** the two lines of `.env`. Your prompt now ends in `~/cheaphunter $`.

<details>
<summary>Another drive type?</summary>

Change `exfat` to `vfat` for FAT32, or `ntfs3` for NTFS. For `ext4` use
`printf 'DRIVE=photo-drive\nDRIVE_FS=ext4\nDRIVE_OPTIONS=noatime\n' > .env`.
</details>

<!-- nav-bottom -->
---

[← Back](20-drive.md) · [Next →](22-start.md)
<!-- /nav-bottom -->
