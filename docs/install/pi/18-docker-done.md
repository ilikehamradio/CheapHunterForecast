<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 18 of 23**
<!-- /nav -->

# Docker is installed

Wait until the lines stop and the prompt `hunter@trailcam:~ $` is back.

![The end of the Docker install: the versions of containerd, runc and docker-init, notes about rootless mode, and the prompt again](../images/pi-docker-done.webp)

**What you'll see:** version numbers, a note about "rootless mode" and a warning about the Docker daemon. You can
ignore both.

<details>
<summary>If it doesn't work</summary>

- **"E: Unable to locate package" or "Could not resolve host":** the Pi isn't online. Check the Wi-Fi name and
  password (write the card again with Imager), or use a network cable.
- **It stopped with an error about the architecture:** you picked a 32-bit system. Write the card again with
  **Lite (64-bit)**.
</details>

<!-- nav-bottom -->
---

[← Back](17-docker.md) · [Next →](19-docker-group.md)
<!-- /nav-bottom -->
