[Start](../start.md) › **Raspberry Pi**

# Set up the server on a Raspberry Pi

The simplest server: a Raspberry Pi on your home Wi-Fi, with a USB drive for the photos. 23 short steps; about an
hour, most of it waiting for downloads.

**What you need**

- A **Raspberry Pi 5** (4 GB or 8 GB) or **Pi 4** (4 GB or more), its official power supply, and a case with a fan
  or heatsink.
- A **microSD card**, 32 GB or more, for the Pi's own system, and a way to put it in your computer (a card slot or
  a USB card reader).
- A **USB drive** for the photos (a USB 3 stick of 128 GB or more, or an external disk).
- Optional: a **USB SD-card reader** for the Pi, to copy trail-camera cards by just plugging them in.
- A Windows, Mac or Linux computer for the first steps.

**The steps**

1. Write the system onto the microSD card with Raspberry Pi Imager: [steps 1 to 13](01-get-imager.md).
2. Start the Pi and connect to it from your computer: [steps 14 to 16](14-start-pi.md).
3. Install Docker: [steps 17 to 19](17-docker.md).
4. Get the photo drive ready and start the server: [steps 20 to 23](20-drive.md).
5. Then everyone does the same: [set it up in the browser](../setup/README.md), connect your photos, pair the app.

### [Start with step 1 →](01-get-imager.md)

Already set up? [Update it to a new version](update.md).

<details>
<summary>About the screenshots</summary>

The Raspberry Pi Imager pictures come from the real Imager (version 2.1) running in a virtual machine, writing
to a virtual card reader. The Pi pictures come from an **emulated** Raspberry Pi: the card Imager wrote, booted in
the QEMU emulator as a Raspberry Pi 3 B+ (the emulator can't imitate a Pi 5). Raspberry Pi OS is the same on every
64-bit Pi, so what you type and what you see is the same, only faster on a real Pi 5. Names, passwords and
addresses in them are made up.

Raspberry Pi is a trademark of Raspberry Pi Ltd. This project isn't made by or connected with Raspberry Pi Ltd.
</details>

---

[← Back to the start](../start.md) · All the details on one page:
[Recommended: a Raspberry Pi at home](../../setup-guide.md#recommended-a-raspberry-pi-at-home)
