<!-- nav -->
[Start](../start.md) › [Linux computer](README.md) › **Step 4 of 7**
<!-- /nav -->

# The HTTPS question: type `none` at home

At home, type **`none`** and press Enter. The server is then reached on your home network.

![The installer: the photo questions answered, and the question HTTPS address: your domain, 'sslip' for a free name, or 'none' (own proxy, Tailscale, home network) [sslip]](../images/linux-04-https-question.webp)

**What you'll see:** "HTTPS address ... [sslip]".

<details>
<summary>Which answer?</summary>

- **`none`:** at home, behind your own reverse proxy, or with Tailscale.
- **`sslip`** or **your domain:** a rented server with ports 80 and 443 open; see the
  [cloud server steps](../vps/README.md).
</details>

<!-- nav-bottom -->
---

[← Back](03-photos.md) · [Next →](05-address.md)
<!-- /nav-bottom -->
