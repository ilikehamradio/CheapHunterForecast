<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 4 of 9**
<!-- /nav -->

# Your server's address

This is the address the CheapHunter app will use. It's filled in from the page you're on, which is usually right.
Tap **Save and continue**.

<img src="../../images/setup-address.webp" width="320" alt="Step 3 of 7, Your server's address: http://192.168.1.50, with a warning that http:// isn't encrypted: fine at home, set up https for use away from home">

**What you'll see:** the address, and on a home network a note that `http://` isn't encrypted. At home that's
fine.

<details>
<summary>Want the app to work away from home?</summary>

You need an `https://` address: a [rented server with built-in HTTPS](../vps/README.md), your own reverse proxy
([Nginx Proxy Manager](../portainer/07-proxy.md) and others in [reverse-proxy.md](../../reverse-proxy.md)), or
Tailscale. Never forward the server's port on your router. You can change the address later in
**Settings → Sharing & access → Pair CheapHunter (admin)**: it's the **Public address** at the top of the card.
</details>

<!-- nav-bottom -->
---

[← Back](03-time-zone.md) · [Next →](05-drive.md)
<!-- /nav-bottom -->
