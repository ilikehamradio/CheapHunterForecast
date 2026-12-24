---
title: Sign out every device (make a new admin access key)
summary: Settings → Sharing & access → Pair CheapHunter (admin) → New access key; then pair the app and sign in again.
keywords: new token, rotate token, sign out everywhere, lost phone, stolen, leaked token, security, access key
synonyms: lost my phone, someone has my token, kick everyone out, reset admin password, change token, sign out all devices
section: Server and security
order: 30
image: settings-pairing.webp
disclaimers: secrets
---
1. Open **Settings → Sharing & access → Pair CheapHunter (admin)**.
2. Click **New access key** and confirm.
3. Every app and browser that used the old access key is signed out. Sign in again here, and
   [pair the app again](pair-your-phone.md).

![The Pair CheapHunter card with Show, Copy and New access key buttons](../images/settings-pairing.webp)

- Share keys keep working. To stop one, [revoke it](change-revoke-or-remake-a-share-key.md).
- No **New access key** button, and the card says **"Want a new key? It's set where the server was installed."**?
  The access key is set in the server's settings (`API_TOKEN` in `.env`, or the stack's environment variables in
  Portainer): change it there and restart the server.
- From a terminal: `docker compose exec forecast chforecast pair --rotate`.
