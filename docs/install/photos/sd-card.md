[Start](../start.md) › [Connect your photos](README.md) › **SD cards**

# Put a camera's SD card into the server

1. **Settings → Photos → Keep photos on this server → SD-card import → Copy camera SD cards by themselves.**
2. Put the card (in a USB card reader) into the server.
3. The first time, say which camera it's from. Then wait for **Safe to take the card out**.

<img src="../../images/import-card-found.webp" width="420" alt="A card seen the first time: which camera is it from?">

**What you'll see:** the card found, the copy's progress, then "Safe to take the card out". Nothing on the card is
ever changed or deleted.

<details>
<summary>If it doesn't work</summary>

- **"The SD-card add-on isn't running":** start the server with `docker compose --profile sdcard up -d`
  (Portainer: the stack variable `COMPOSE_PROFILES=sdcard`).
- **Nothing happens:** the card must be FAT32 or exFAT (what cameras use).

All details: [SD-card import](../../setup-guide.md#sd-card-import).
</details>

---

[← Back: other places](README.md) · [Next: pair the app →](../app/README.md)
