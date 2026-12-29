<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 4 of 9**
<!-- /nav -->

# Your server's address

It asks **Where will your phone use it?**

- **Only at home, on my Wi-Fi** is picked for you, with your server's home address filled in (like
  `http://192.168.50.50`). Tap **Continue**.
- Have a web address that starts with `https://`? Pick **Anywhere** and type it.

Not sure? Pick **Only at home**. You can change it later.

<img src="../../images/setup-address.webp" width="320" alt="Step 3 of 7, Where will your phone use it?: Only at home, on my Wi-Fi is picked, below it Anywhere; then the address your phone will use with a Change link, Continue, Back and Set it later">

**What you'll see:** the two choices, and under them the address your phone will use. Wrong address? Tap
**Change** and type the one your phone uses on your Wi-Fi (your router's list of devices shows it).

<details>
<summary>Want the app to work away from home?</summary>

You need an `https://` address: a [rented server with built-in HTTPS](../vps/README.md), your own reverse proxy
([Nginx Proxy Manager](../portainer/07-proxy.md) and others in [reverse-proxy.md](../../reverse-proxy.md)), or
Tailscale. Never forward the server's port on your router. Then pick **Anywhere**: the page
warns you if the address won't work from your phone. You can change the address later in
**Settings → Sharing & access → This server's address**.

<img src="../../images/setup-address-anywhere.webp" width="320" alt="Anywhere picked: the Your web address box with https://forecast.example.com, the note that it should start with https://, Continue, Back and Set it later">
</details>

<!-- nav-bottom -->
---

[← Back](03-time-zone.md) · [Next →](05-drive.md)
<!-- /nav-bottom -->
