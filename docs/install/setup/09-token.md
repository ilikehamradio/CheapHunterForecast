<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 9 of 9**
<!-- /nav -->

# Save your admin access key

1. Tap **Save key as a file** (or **Print it**, or **Copy** it into a password manager). It's the key to your server:
   keep it somewhere safe.
2. **Open my forecast** stays faded until the key is saved: a save or print button does it, or check
   **I saved my key somewhere safe**.
3. The QR code is for the CheapHunter app: you'll scan it in a moment.
4. Tap **Open my forecast**.

<img src="../../images/setup-done.webp" width="320" alt="Step 7 of 7, You're all set: the pairing QR code, the admin access key hidden with Show and Copy, Save key as a file, Print it, the I saved my key somewhere safe box, a note to check your state's regulations, and a faded Open my forecast">

**What you'll see:** "You're all set", the QR code and your hidden access key. The file is made on your device: nothing is sent anywhere. This browser is signed in already.

<details>
<summary>Lost the access key later?</summary>

Any browser still signed in shows it under **Connect your phone** (top of the page) → **Type the address instead**. Or on the server:
`docker compose exec forecast chforecast pair` (Portainer: the container's **Console**, then `chforecast pair`).
</details>

<!-- nav-bottom -->
---

[← Back](08-models.md) · [Next →](../photos/README.md)
<!-- /nav-bottom -->
