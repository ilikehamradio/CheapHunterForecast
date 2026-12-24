---
title: Change the server's address (for the app)
summary: Settings → Sharing & access → Pair CheapHunter (admin): change Public address, click Save, then pair the app again.
keywords: server address, public address, public url, domain, qr code, https
synonyms: new domain, localhost, 127.0.0.1, phone can't reach, changed ip address, app can't find server, moved the server, no qr code, change url
section: Server and security
order: 20
image: settings-server-address.webp
disclaimers: http
---
1. Open **Settings → Sharing & access → Pair CheapHunter (admin)**. The address is at the top of the card.
2. Change **Public address**: the address the CheapHunter app uses; it goes into the pairing QR code. Change it only
   if your server's address changes.
3. Use `https://` where you can. Never `localhost` or `127.0.0.1`: those only work on the server itself, so the
   page warns and suggests your server's home-network address when it can see one (on Docker Desktop, use the
   computer's address, like `http://192.168.1.50:8080`).
4. Click **Save**, then [pair the app again](pair-your-phone.md).

![The top of the Pair CheapHunter card: the public address and a Save button](../images/settings-server-address.webp)

A plain `http://` address works, with a warning: fine at home; for use away from home, set up https
([how](use-https-away-from-home.md)).
