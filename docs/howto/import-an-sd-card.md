---
title: Copy a camera's SD card into the server
summary: Turn on SD-card import, put the card in the server, say which camera it's from, and wait for Safe to take the card out.
keywords: sd card, memory card, card reader, import, usb, copy card, safe to remove
synonyms: put my sd card in, card reader, import card, copy memory card, how to get photos off the card, sd card not copying
section: Adding photos
order: 30
image: import-card-found.webp
disclaimers: file-moves
---
1. Open **Settings → Photos → Keep photos on this server → SD-card import** and turn on **Copy camera SD cards by
   themselves**.
2. Put the card (in a USB card reader, or the computer's own slot) into the server.
3. The first time, the **Import** card asks which camera it's from. Pick it and press **Copy the card** (or
   **Don't copy this card**).
4. Wait for **Safe to take the card out**.

![A card seen the first time: which camera is it from?](../images/import-card-found.webp)

- Nothing on the card is ever changed or deleted. Format it in the camera as usual.
- Next time the same card is copied by itself (recognised by its serial number), and only new photos are copied.
- **Stop** ends a copy cleanly and keeps every file already checked. **Forget** makes it ask about a card again.

<details>
<summary>More detail</summary>

![Copying a card](../images/import-copying.webp)

![Done: safe to take the card out](../images/import-done.webp)

It needs the **SD-card add-on**: start the server with `docker compose --profile sdcard up -d` (Portainer:
`COMPOSE_PROFILES=sdcard`). It says "The SD-card add-on isn't running" otherwise. Only FAT32 and exFAT cards are
read, mounted read-only; every file is checked by size and SHA-256 before it counts. Photos go to your default
storage ([several storages](use-several-storages.md)). On a computer with a desktop that opens cards by itself,
turn that off. What the add-on may do, and why: [SD-card import](../setup-guide.md#sd-card-import).

![Settings, SD-card import](../images/settings-sdcard.webp)

</details>
