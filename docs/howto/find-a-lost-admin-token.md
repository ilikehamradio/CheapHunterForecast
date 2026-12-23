---
title: Find a lost admin token, or fix "Wrong token"
summary: On a signed-in device, open Settings → Sharing & access → Pair CheapHunter (admin) and click Copy.
keywords: lost token, forgot token, wrong token, admin token, recover, reset
synonyms: forgot my password, wrong token, can't log in, lost the key, token doesn't work, locked out
section: Getting started
order: 70
image: web-sign-in-error.webp
disclaimers: secrets
---
1. On a device that's still signed in, open **Settings → Sharing & access → Pair CheapHunter (admin)**.
2. Click **Copy** under **Token** (or **Show** to see it first).
3. Paste it on the sign-in screen. Check you didn't copy a space at either end.

![The sign-in screen after a wrong token: the token box, the Sign in button and the message Wrong token in red](../images/web-sign-in-error.webp)

- **"Wrong token"** means it was mistyped, or someone pressed **New token** since you saved it (that replaces the
  old one).

<details>
<summary>No device signed in any more</summary>

Run this on the server and copy the `Token:` line:

```sh
sudo docker compose exec forecast chforecast pair
```

It shows the token once the server's public address is set. Before that,
`sudo docker compose exec forecast cat /data/api_token` prints it. In Portainer: the container's **Console**, then
`chforecast pair`. More in [sign in to the web app](../setup-guide.md#4-sign-in-to-the-web-app).

</details>
