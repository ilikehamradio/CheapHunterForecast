<!-- nav -->
[Start](../start.md) › [Set it up in the browser](README.md) › **Step 9 of 9**
<!-- /nav -->

# Save your admin access key

1. Tap **Copy** and save the admin access key somewhere safe, like a password manager. It's the key to your server.
2. The QR code is for the CheapHunter app: you'll scan it in a moment.
3. Tap **Open my forecast**.

<img src="../../images/setup-done.webp" width="320" alt="Step 7 of 7, You're all set: the pairing QR code, the admin access key hidden with Show and Copy buttons, Copy pairing text, a note to check your state's regulations, and Open my forecast">

**What you'll see:** "You're all set", the QR code and your hidden access key. This browser is signed in already.

<details>
<summary>Lost the access key later?</summary>

Any browser still signed in shows it in **Settings → Sharing & access → Pair CheapHunter (admin)**. Or on the server:
`docker compose exec forecast chforecast pair` (Portainer: the container's **Console**, then `chforecast pair`).
</details>

<!-- nav-bottom -->
---

[← Back](08-models.md) · [Next →](../photos/README.md)
<!-- /nav-bottom -->
