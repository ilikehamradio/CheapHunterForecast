---
title: Sign out every device (make a new admin access key)
summary: Connect your phone → Type the address instead → New access key; then connect the app and sign in again.
keywords: new token, rotate token, sign out everywhere, lost phone, stolen, leaked token, security, access key
synonyms: lost my phone, someone has my token, kick everyone out, reset admin password, change token, sign out all devices
section: Server and security
order: 30
image: settings-pairing-type.webp
disclaimers: secrets
---
1. Click **Connect your phone** at the top of the page (or **Settings → Connect your phone**).
2. Open **Type the address instead**, click **New access key** and confirm.
3. Every app and browser that used the old access key is signed out. Sign in again here, and
   [connect the app again](pair-your-phone.md).

![The Connect your phone card with Type the address instead open: the address, the hidden access key with Show and Copy, the note never to send it to anyone else, and the Want a new key? line of a server whose key is set where it was installed](../images/settings-pairing-type.webp)

- Share keys keep working. To stop one, [revoke it](change-revoke-or-remake-a-share-key.md).
- No **New access key** button, and the card says **"Want a new key? It's set where the server was installed."**?
  The access key is set in the server's settings (`API_TOKEN` in `.env`, or the stack's environment variables in
  Portainer): change it there and restart the server.
- From a terminal: `docker compose exec forecast chforecast pair --rotate`.
