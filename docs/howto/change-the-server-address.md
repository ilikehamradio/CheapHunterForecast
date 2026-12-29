---
title: Change the server's address (for the app)
summary: Settings → Sharing & access → This server's address: type the address, tap Save, then connect the app again.
keywords: server address, public address, public url, domain, qr code, https
synonyms: new domain, localhost, 127.0.0.1, phone can't reach, changed ip address, app can't find server, moved the server, no qr code, change url
section: Server and security
order: 20
image: settings-server-address.webp
disclaimers: http
---
1. Open **Settings → Sharing & access** and find **This server's address**.
2. Type the address your phone uses to reach the server. It goes into the QR code. Change it only if your server's
   address changes.
3. Use `https://` where you can. Never `localhost` or `127.0.0.1`: those only work on the server itself, so the
   page warns and suggests your server's home-network address when it can see one (on Docker Desktop, use the
   computer's address, like `http://192.168.50.50:8080`).
4. Tap **Save**. It says **Saved.** Then [connect the app again](pair-your-phone.md).

![This server's address, with a box for the address and a Save button, and Your admin access key below it with Show and New key](../images/settings-server-address.webp)

A plain `http://` address works, with a warning: fine at home; for use away from home, set up https
([how](use-https-away-from-home.md)).
