<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 1 of 9**
<!-- /nav -->

# Open the setup page

Pick **one**:

- **The setup link** from the installer or the server's log, like `http://192.168.50.50/setup?code=VT1-FVK-8RG`.
  Open it, or scan its QR code with your phone's camera. The code is filled in: tap **Continue**.
- **From your home network:** open the server's address (e.g. `http://192.168.50.50`) on a phone or computer on
  the same Wi-Fi, and tap **Set up this server**. No code needed.

![The setup page opened from the setup link: Welcome, the Setup code box filled in, where to find the code, and Continue](../images/browser-setup-code.webp)

![The setup page opened from the home network: Welcome, You're on the same home network as the server, so you don't need a setup code, and a Set up this server button](../images/browser-home-network.webp)

**What you'll see:** "Welcome", with the code filled in or a **Set up this server** button.

<details>
<summary>If it doesn't work</summary>

- **It asks for a code you don't have:** the server couldn't tell you're at home. Use the setup link from its
  log (`docker compose logs forecast`, or in Portainer **Containers → cheaphunter-forecast → Logs**).
- **"Too many wrong codes. Try again in 5 minutes."** Wait until the time it names is up, then open the setup link
  instead of typing the code.
- **"This server is already set up":** tap **Sign in** and use the admin access key you saved at the end of setup.
- **The code works once.** It isn't your admin access key: that comes at the end.
</details>

<!-- nav-bottom -->
---

[← Back](README.md) · [Next →](02-location.md)
<!-- /nav-bottom -->
