---
title: Use the server safely away from home (https)
summary: An http:// address isn't encrypted: fine at home, but set up https before you use the server over the internet.
keywords: https, http, encrypted, unencrypted, reverse proxy, away from home, internet, certificate
synonyms: not encrypted warning, use it from camp, access from outside, is it safe, http warning, connection not secure
section: Server and security
order: 40
image: settings-pairing-http.webp
disclaimers: http
---
1. Look at your server's address. `https://` is encrypted. `http://` isn't.
2. On your home network, `http://` is usually fine: the CheapHunter app asks you to OK it once, and
   **Settings → Sharing & access** shows a note under the address.
3. To use the server away from home, set up `https://` first: the built-in HTTPS on a cloud server, or a reverse
   proxy you already run ([reverse proxy guide](../reverse-proxy.md)), or a private network such as Tailscale.
4. Then [change the server's address](change-the-server-address.md) to the `https://` one and pair the app again.

![This server's address with an http address typed in, and the note under it: the connection isn't encrypted, fine at home, set up https for use away from home](../images/settings-pairing-http.webp)

- An `http://` address that isn't on your home network gets a stronger warning: anyone along the way could read
  your access key and take control of the server.
- The SFTP inbox is never for use away from home ([SFTP inbox](use-the-sftp-inbox.md)).
