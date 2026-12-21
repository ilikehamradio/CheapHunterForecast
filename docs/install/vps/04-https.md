<!-- nav -->
[Start](../start.md) › [Cloud server](README.md) › **Step 4 of 5**
<!-- /nav -->

# The HTTPS question: `sslip` or your domain

At **HTTPS address**, press **Enter** for **`sslip`**: a free name like `203-0-113-5.sslip.io`, made from the
server's address. Or type your own domain, e.g. `forecast.example.com`, if its DNS already points at the server.

![The installer asking: HTTPS address: your domain, 'sslip' for a free name, or 'none' [sslip]](../images/linux-04-https-question.webp)

**What you'll see:** this question. Then it lists what it will do (start the server and Caddy on ports 80 and
443): press Enter at **Go ahead?**, and Enter again to download the models.

<details>
<summary>What is sslip.io?</summary>

A free public DNS service that turns `203-0-113-5.sslip.io` into `203.0.113.5`. Your traffic goes straight to your
server. To learn its address the installer asks `api.ipify.org` once. Rather not use either? Use your own domain.
Details: [data-sources.md](../../data-sources.md).
</details>

<!-- nav-bottom -->
---

[← Back](03-run.md) · [Next →](05-link.md)
<!-- /nav-bottom -->
