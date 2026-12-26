---
title: Find a lost admin access key, or fix "Wrong access key"
summary: On a signed-in device, click Connect your phone, open Type the address instead and click Copy.
keywords: lost token, forgot token, wrong token, admin token, recover, reset, access key
synonyms: forgot my password, wrong token, can't log in, lost the key, token doesn't work, locked out
section: Getting started
order: 70
image: web-sign-in-error.webp
disclaimers: secrets
---
1. On a device that's still signed in, click **Connect your phone** at the top of the page (or **Settings → Connect
   your phone**), then open **Type the address instead**.
2. Click **Copy** next to **Access key** (or **Show** to see it first).
3. Paste it on the sign-in screen. Check you didn't copy a space at either end.

![The sign-in screen after a wrong access key: This is my server (paste the key you saved at setup, or type a pairing code), the key box, the Sign in button and the message Wrong access key in red](../images/web-sign-in-error.webp)

- Only signed in on your phone's app? You don't need the key to sign in a tablet: use **Add another device**
  ([how](add-another-device.md)).
- **"Wrong access key"** means it was mistyped, or someone pressed **New access key** since you saved it (that replaces the
  old one).

<details>
<summary>No device signed in any more</summary>

The sign-in page's **Lost your key?** link opens this page.

- **Portainer:** **Containers →** the forecast container **→ Console → Connect**, type `chforecast pair` and press
  Enter. Copy the `Token:` line: that's the access key.
- **A terminal on the server:** `sudo docker compose exec forecast chforecast pair`, and copy the `Token:` line.

It shows the access key even before the server's public address is set (the QR code for the app only comes
once it is). More in
[sign in to the web app](../setup-guide.md#4-sign-in-to-the-web-app).

</details>
