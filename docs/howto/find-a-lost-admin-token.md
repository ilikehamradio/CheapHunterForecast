---
title: Find a lost admin access key, or fix "Wrong access key"
summary: On a browser signed in with it, open Settings → Sharing & access, tap Show under Your admin access key, then Copy.
keywords: lost token, forgot token, wrong token, admin token, recover, reset, access key
synonyms: forgot my password, wrong token, can't log in, lost the key, token doesn't work, locked out
section: Getting started
order: 70
image: web-sign-in-error.webp
disclaimers: secrets
---
1. In a browser that's still signed in with the admin access key, open **Settings → Sharing & access**.
2. Under **Your admin access key**, tap **Show**, then **Copy**.
3. Paste it on the sign-in screen. Check you copied all of it.

![The sign-in screen after a wrong access key: the box with the key typed in, and under it in red "That key doesn't work on this server. Check you copied all of it, or ask the owner for a new one."](../images/web-sign-in-error.webp)

- A device you connected with a code has its own key, so **Show** doesn't show the admin access key there. You don't
  need it to sign in one more device: use **Settings → Connect your phone → Connect a phone or tablet**
  ([how](add-another-device.md)).
- **"That key doesn't work on this server"** (a wrong access key) means it was mistyped or cut short, or someone made a
  **New key** since you saved it (that replaces the one before).

<details>
<summary>No device signed in any more</summary>

**Where do I find it?** on the sign-in page gives the short version of this.

- **Portainer:** **Containers →** the forecast container **→ Console → Connect**, type `chforecast pair` and press
  Enter. Copy the `Token:` line: that's the access key.
- **A terminal on the server:** `sudo docker compose exec forecast chforecast pair`, and copy the `Token:` line.

It shows the access key even before the server's public address is set (the QR code for the app only comes
once it is). More in
[sign in to the web app](../setup-guide.md#4-sign-in-to-the-web-app).

</details>
