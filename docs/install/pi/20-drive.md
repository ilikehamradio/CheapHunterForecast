<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 20 of 23**
<!-- /nav -->

# Get the photo drive ready

The server finds the drive by its **name: `CHFPHOTOS`**. Rename it on your computer (no screenshots here: these
are your computer's own menus, and they're text-only in this guide):

- **Windows:** plug it in, open **File Explorer → This PC**, right-click the drive → **Rename**, type `CHFPHOTOS`.
- **Mac:** click the drive's name in the Finder sidebar, press Return, type `CHFPHOTOS`.

Then plug it into a blue USB 3 port on the Pi, and check that the Pi sees it:

```sh
lsblk -o NAME,LABEL,FSTYPE,SIZE
```

![The terminal on the Pi: lsblk lists sda with the label CHFPHOTOS, type exfat, and the microSD card with its bootfs and rootfs parts](../images/pi-drive-check.webp)

**What you'll see:** a line with `CHFPHOTOS` and its type: `exfat` (most drives), `vfat` (FAT32), `ntfs` or
`ext4`. Remember the type for the next step.

<details>
<summary>If it doesn't work</summary>

- **The drive is NTFS or Mac-only (APFS, Mac OS Extended):** format it as **exFAT** with the name `CHFPHOTOS`,
  which **erases it**. Windows: right-click → **Format** → File system **exFAT**. Mac: **Disk Utility → Erase →
  ExFAT**.
- **No `CHFPHOTOS` line:** unplug and replug the drive; a big disk may need its own power supply on a Pi 4.
- **No drive at all?** Skip this step and leave the `DRIVE` lines out in the next step: photos then go on the
  microSD card, which fills up quickly.

More: [The photo drive](../../setup-guide.md#the-photo-drive).
</details>

<!-- nav-bottom -->
---

[← Back](19-docker-group.md) · [Next →](21-files.md)
<!-- /nav-bottom -->
