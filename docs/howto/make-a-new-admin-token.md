---
title: Sign out every device (make a new admin access key)
summary: Settings → Sharing & access → New key → Make a new key; remove added devices too, then connect the app and sign in again.
keywords: new token, rotate token, sign out everywhere, lost phone, stolen, leaked token, security, access key
synonyms: lost my phone, someone has my token, kick everyone out, reset admin password, change token, sign out all devices
section: Server and security
order: 30
image: settings-server-address.webp
disclaimers: secrets
---
1. Open **Settings → Sharing & access** and find **Your admin access key**.
2. Tap **New key**, then **Make a new key**. Every phone and browser that used the old access key is signed out. This
   browser stays signed in.
3. Phones and tablets connected with a one-time code have their own keys, which keep working. To sign those out too,
   open **Settings → Connect your phone** and tap **Remove** beside each one under **Added devices**.
4. On your other devices, sign in again or [connect the app again](pair-your-phone.md).

![Sharing & access: This server's address, and Your admin access key with the Show and New key buttons](../images/settings-server-address.webp)

- Tap **Show** to see the new key, and [keep it somewhere safe](save-your-admin-token.md).
- Share keys keep working. To stop one, [revoke it](change-revoke-or-remake-a-share-key.md).
- It says **No new key: the access key is set in the server's settings**? Change `API_TOKEN` in `.env`, or in the
  stack's environment variables in Portainer, and restart the server.
- It says to make the key where you're signed in with the admin access key? This device has its own key: use a browser
  where you signed in with the admin access key itself.
- From a terminal: `docker compose exec forecast chforecast pair --rotate`.
