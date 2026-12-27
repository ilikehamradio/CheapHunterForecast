<!-- nav -->
[Start](../start.md) › [Docker Compose](README.md) › **Step 4 of 6**
<!-- /nav -->

# Settings (optional)

Every setting is optional: the browser asks for the important ones. To have the setup link and its QR code show
your server's address, set `PUBLIC_URL`:

```sh
sudo nano .env
```

Find `PUBLIC_URL=` (Ctrl+W searches), add the address, e.g. `http://192.168.50.50`, then save with **Ctrl+O**,
**Enter**, and leave with **Ctrl+X**.

![The nano editor with .env open: comments explaining each setting, and PUBLIC_URL=http://192.168.50.50 filled in](../images/compose-04-env.webp)

**What you'll see:** the settings file, with a comment above each setting.

<details>
<summary>Other useful settings</summary>

- `PHOTO_DIR=/srv/trailcam`: a photo folder on this computer, one subfolder per camera.
- `HTTP_PORT=8080`: if port 80 is taken.
- `BIND_ADDR=127.0.0.1`: if a reverse proxy runs on this same computer.

Every setting: [Settings in the README](../../../README.md#settings).
</details>

<!-- nav-bottom -->
---

[← Back](03-files.md) · [Next →](05-start.md)
<!-- /nav-bottom -->
