---
title: Find a lost admin access key, or fix "Wrong access key"
summary: On a signed-in device, open Settings → Sharing & access → Pair CheapHunter (admin) and click Copy.
keywords: lost token, forgot token, wrong token, admin token, recover, reset, access key
synonyms: forgot my password, wrong token, can't log in, lost the key, token doesn't work, locked out
section: Getting started
order: 70
image: web-sign-in-error.webp
disclaimers: secrets
---
1. On a device that's still signed in, open **Settings → Sharing & access → Pair CheapHunter (admin)**.
2. Click **Copy** under **Access key** (or **Show** to see it first).
3. Paste it on the sign-in screen. Check you didn't copy a space at either end.

![The sign-in screen after a wrong access key: the access key box, the Sign in button and the message Wrong access key in red](../images/web-sign-in-error.webp)

- **"Wrong access key"** means it was mistyped, or someone pressed **New access key** since you saved it (that replaces the
  old one).

<details>
<summary>No device signed in any more</summary>

The sign-in page shows these too, under **Lost your admin access key?**

- **Portainer:** **Containers →** the forecast container **→ Console → Connect**, type `chforecast pair` and press
  Enter. Copy the `Token:` line: that's the access key.
- **A terminal on the server:** `sudo docker compose exec forecast chforecast pair`, and copy the `Token:` line.

It shows the access key once the server's public address is set. Before that,
`sudo docker compose exec forecast cat /data/api_token` prints it. More in
[sign in to the web app](../setup-guide.md#4-sign-in-to-the-web-app).

</details>
