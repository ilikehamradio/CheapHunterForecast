---
title: Copy a camera's SD card into the server
summary: Turn on SD card import, put the card in the server, say which camera it's from, and wait until it says it's safe to remove the card.
keywords: sd card, memory card, card reader, import, usb, copy card, safe to remove
synonyms: put my sd card in, card reader, import card, copy memory card, how to get photos off the card, sd card not copying
section: Adding photos
order: 30
image: import-card-found.webp
disclaimers: file-moves
---
1. Open **Settings → Photos**. Under **SD card import**, turn on **Copy cards on their own**.
2. Put the card (in a USB card reader, or the computer's own slot) into the server.
3. Open **Settings → Photos & storage**. The first time, **Copying now** asks which camera the card is from: pick it (or
   **A new camera…** and type its name) and tap **Copy the card**. After that, the card is copied by itself.
4. Wait for **Done — safe to remove the card** before you take it out.

![Photos & storage with a card just put in: Found card TRAILCAM, Which camera is it from?, a list of cameras, Copy the card, and Asked once: next time, this card is copied by itself](../images/import-card-found.webp)

![The same card being copied: how many files are done, how fast, the time left, Leave the card in until it says it's safe to remove, and Stop copying](../images/import-copying.webp)

![The finished copy under Recent copies: Done, safe to remove the card, with its camera and how many files](../images/import-done.webp)

- Nothing on the card is ever changed or deleted. Format it in the camera as usual.
- The server recognizes the card by its serial number, and only copies the photos it doesn't have yet.
- **Stop copying** ends a copy cleanly and keeps every file already checked. **Forget**, next to a card under **SD card
  import**, makes the server forget which camera it's from.

<details>
<summary>More detail</summary>

![Settings, SD card import: the Copy cards on their own switch, turned on](../images/settings-sdcard.webp)

It needs the **SD-card add-on**: start the server with `docker compose --profile sdcard up -d` (Portainer:
`COMPOSE_PROFILES=sdcard`). It says "The SD-card add-on isn't running" otherwise. Only FAT32 and exFAT cards are
read, mounted read-only; every file is checked by size and SHA-256 before it counts. Photos go to your default
storage ([several storages](use-several-storages.md)). On a computer with a desktop that opens cards by itself,
turn that off. What the add-on may do, and why: [SD-card import](../setup-guide.md#sd-card-import).

</details>
