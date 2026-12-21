<!-- nav -->
[Start](../start.md) › [Cloud server](README.md) › **Step 5 of 5**
<!-- /nav -->

# Your setup link

The installer ends with the setup link, now with `https://`, like
`https://203-0-113-5.sslip.io/setup?code=7KQ-M3X-9TD`, and a QR code. Open it.

**What you'll see:** the same ending as on the [Linux steps](../linux/07-link.md), with your `https://` address.

*(Text only: the certificate can't be issued in a virtual machine the internet can't reach.)*

<details>
<summary>If it doesn't work</summary>

- **The browser warns about the certificate, or it doesn't load:** wait a minute (Caddy gets the certificate when
  it starts), and check that ports 80 and 443 are open (step 2).
- `cd /opt/cheaphunter-forecast && sudo docker compose logs caddy` shows what Caddy did.
</details>

<!-- nav-bottom -->
---

[← Back](04-https.md) · [Next →](../setup/01-open.md)
<!-- /nav-bottom -->
