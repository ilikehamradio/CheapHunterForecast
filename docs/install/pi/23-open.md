<!-- nav -->
[Start](../start.md) › [Raspberry Pi](README.md) › **Step 23 of 23**
<!-- /nav -->

# Open the setup page

On a phone or computer **on the same Wi-Fi**, open a web browser and go to the Pi's address:

```
http://trailcam.local
```

(or `http://192.168.50.50`, its address on your network).

![A browser at http://192.168.50.50/setup: Welcome. You're on the same home network as the server, so you don't need a setup code. A Set up this server button](../images/pi-setup-page.webp)

**What you'll see:** "Welcome" and a **Set up this server** button. From your home
network, no code is needed. Setup doesn't ask about
the photo drive: right after it, [tell the server to use the drive](../photos/drive.md).

<details>
<summary>If it doesn't work</summary>

- **"This site can't be reached":** wait a minute (the first start takes a while on a Pi), and check the address.
- **It asks for a setup code:** get the setup link from the Pi: `docker compose logs forecast | grep setup`.
</details>

<!-- nav-bottom -->
---

[← Back](22-start.md) · [Next →](../setup/01-open.md)
<!-- /nav-bottom -->
