<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 1 of 9**
<!-- /nav -->

# Open the setup page

Pick **one**:

- **The setup link** from the installer or the server's log, like `http://192.168.50.50/setup?code=VT1-FVK-8RG`.
  Open it, or scan its QR code with your phone's camera. The code is filled in: click **Continue**.
- **From your home network:** open the server's address (e.g. `http://192.168.50.50`) on a phone or computer on
  the same Wi-Fi, and click **Set up this server**. No code needed.

![A browser at http://192.168.50.50/setup?code=VT1-FVK-8RG: Welcome to CheapHunter Forecast, the setup code filled in, and Continue](../images/browser-setup-code.webp)

![The same page opened from the home network at http://192.168.50.50/setup: no code needed, just a Set up this server button](../images/browser-home-network.webp)

**What you'll see:** "Welcome to CheapHunter Forecast", with the code filled in or a **Set up this server**
button.

<details>
<summary>If it doesn't work</summary>

- **It asks for a code you don't have:** the server couldn't tell you're at home. Use the setup link from its
  log (`docker compose logs forecast`, or in Portainer **Containers → cheaphunter-forecast → Logs**).
- **"Too many wrong codes. Try again in 5 minutes."** Wait until the time it names is up, then open the setup link
  instead of typing the code.
- **The code works once.** It isn't your admin access key: that comes at the end.
</details>

<!-- nav-bottom -->
---

[← Back](README.md) · [Next →](02-location.md)
<!-- /nav-bottom -->
