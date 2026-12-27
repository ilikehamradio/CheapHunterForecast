<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 4 of 8**
<!-- /nav -->

# Your server's address

It asks **Where will your phone use it?**

- **Only at home, on my Wi-Fi** is picked for you, with your server's home address (like `http://192.168.50.50`).
  Tap **Continue**.
- Have a web address that starts with `https://`? Pick **Anywhere** and type it.

Not sure? Pick **Only at home**, or tap **Set it later**. You can change it later.

<img src="../../images/setup-address.webp" width="320" alt="Step 3 of 7, Where will your phone use it? Only at home, on my Wi-Fi is picked, with the address your phone will use and a Change link; the other choice is Anywhere, and Set it later is at the bottom">

**What you'll see:** the two choices, and the address your phone will use. Wrong address? Tap **Change** and type the
one your phone uses on your Wi-Fi (your router's list of devices shows it).

<details>
<summary>Want the app to work away from home?</summary>

You need an `https://` address: a [rented server with built-in HTTPS](../vps/README.md), your own reverse proxy
([Nginx Proxy Manager](../portainer/07-proxy.md) and others in [reverse-proxy.md](../../reverse-proxy.md)), or
Tailscale. Never forward the server's port on your router. Then pick **Anywhere**: the page warns you if the address
isn't safe to use. You can change the address later in **Connect your phone** (top of the page) → **Change the
server's address**: it's the **Public address** there.

<img src="../../images/setup-address-anywhere.webp" width="320" alt="Anywhere picked: the Your web address box with an http:// address, and a red warning that it isn't encrypted: set up https before you use it">
</details>

<!-- nav-bottom -->
---

[← Back](03-time-zone.md) · [Next →](06-photos.md)
<!-- /nav-bottom -->
