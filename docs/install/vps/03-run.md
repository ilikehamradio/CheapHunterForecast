<!-- nav -->
[Start](../start.md) › [Cloud server](README.md) › **Step 3 of 5**
<!-- /nav -->

# Sign in and run the installer

From your computer: `ssh root@203.0.113.5` (your server's address and user). Then:

```sh
curl -fsSL https://github.com/ilikehamradio/CheapHunterForecast/releases/latest/download/install.sh | sudo bash
```

![A terminal with the installer command typed in](../images/linux-01-command.webp)

**What you'll see:** "Checking this machine", then the offer to install Docker: press Enter. The photo questions:
press Enter. It's the same as the [Linux steps 2 and 3](../linux/02-docker.md).

<!-- nav-bottom -->
---

[← Back](02-ports.md) · [Next →](04-https.md)
<!-- /nav-bottom -->
