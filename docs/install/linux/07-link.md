<!-- nav -->
[Start](../start.md) › [Linux computer](README.md) › **Step 7 of 7**
<!-- /nav -->

# Your setup link

The installer ends with the **setup link** and a **QR code** of it. Open the link on a phone or computer, or scan
the QR code with your phone's camera.

![The end of the installer: Installed, This server isn't set up yet, the link http://192.168.50.50/setup?code=WNK-HHA-XCS, a QR code, the setup code, the dashboard address, the folder and how to update](../images/linux-07-setup-link.webp)

**What you'll see:** the link, the QR code, and the setup code. Keep the terminal open until you've opened it.

<details>
<summary>Closed it too soon?</summary>

`cd /opt/cheaphunter-forecast && sudo docker compose exec forecast chforecast setup-link` shows it again. Or just
open `http://192.168.50.50` from your home network: no code needed there.
</details>

<!-- nav-bottom -->
---

[← Back](06-models.md) · [Next →](../setup/01-open.md)
<!-- /nav-bottom -->
