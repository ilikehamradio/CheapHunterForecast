<!-- nav -->
[Start](../start.md) › [Docker Compose](README.md) › **Step 6 of 6**
<!-- /nav -->

# Your setup link

```sh
sudo docker compose exec forecast chforecast setup-link
```

![The terminal: This server isn't set up yet, the link http://192.168.50.50/setup?code=VT1-FVK-8RG, a QR code, and the setup code](../images/compose-06-setup-link.webp)

**What you'll see:** the link and a QR code of it. Open the link, or scan the code with your phone's camera.

<details>
<summary>No QR code, or YOUR-SERVER-ADDRESS in the link?</summary>

`PUBLIC_URL` isn't set (step 4). Put your server's address in place of `YOUR-SERVER-ADDRESS`, or just open
`http://192.168.50.50` from your home network: no code needed there.
</details>

<!-- nav-bottom -->
---

[← Back](05-start.md) · [Next →](../setup/01-open.md)
<!-- /nav-bottom -->
