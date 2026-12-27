---
title: Change the server's address (for the app)
summary: Connect your phone → Change the server's address: change Public address, click Save, then connect the app again.
keywords: server address, public address, public url, domain, qr code, https
synonyms: new domain, localhost, 127.0.0.1, phone can't reach, changed ip address, app can't find server, moved the server, no qr code, change url
section: Server and security
order: 20
image: settings-server-address.webp
disclaimers: http
---
1. Click **Connect your phone** at the top of the page (or **Settings → Connect your phone**), then open
   **Change the server's address** under the QR code.
2. Change **Public address**: the address your phone uses; it goes into the QR code. Change it only
   if your server's address changes.
3. Use `https://` where you can. Never `localhost` or `127.0.0.1`: those only work on the server itself, so the
   page warns and suggests your server's home-network address when it can see one (on Docker Desktop, use the
   computer's address, like `http://192.168.50.50:8080`).
4. Click **Save**, then [connect the app again](pair-your-phone.md). Until you save, it says **Not saved yet**, and
   leaving Settings asks first.

![Change the server's address, opened: the public address and a Save button](../images/settings-server-address.webp)

A plain `http://` address works, with a warning: fine at home; for use away from home, set up https
([how](use-https-away-from-home.md)).
