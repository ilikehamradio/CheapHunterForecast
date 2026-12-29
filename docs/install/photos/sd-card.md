[Start](../start.md) › [Connect your photos](README.md) › **SD cards**

# Put a camera's SD card into the server

1. Open **Settings → Photos**, and under **SD card import** turn on **Copy cards on their own**.
2. Put the card (in a USB card reader) into the server.
3. Open **Settings → Photos & storage**. The first time, **Copying now** asks which camera the card is from: pick it and tap
   **Copy the card**.
4. Wait for **Done — safe to remove the card**.

<img src="../../images/import-card-found.webp" width="320" alt="Photos & storage with a card just put in: under Copying now, Found card TRAILCAM, Which camera is it from?, a list of cameras and Copy the card">

**What you'll see:** the card found, the question (only once for each card), the copy's progress, then "Done — safe to remove the card". Nothing on the card is
ever changed or deleted.

<details>
<summary>If it doesn't work</summary>

- **"The SD-card add-on isn't running":** start the server with `docker compose --profile sdcard up -d`
  (Portainer: the stack variable `COMPOSE_PROFILES=sdcard`).
- **It doesn't start copying:** look at **Settings → Photos & storage**. It waits there until you pick the camera.
- **Nothing happens:** the card must be FAT32 or exFAT (what cameras use).

All details: [SD-card import](../../setup-guide.md#sd-card-import).
</details>

---

[← Back: other places](README.md) · [Next: pair the app →](../app/README.md)
