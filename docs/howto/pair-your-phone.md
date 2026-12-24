---
title: Pair the CheapHunter app with your server
summary: Open Settings → Sharing & access → Pair CheapHunter (admin) and scan the QR code in the app (Forecast on the toolbar, the gear).
keywords: pair, qr code, cheaphunter app, phone, connect app, admin, scan
synonyms: connect my phone, link the app, scan qr code, app won't connect, set up the phone app, pair phone, same phone, copy pairing text, can't scan my own screen
section: The CheapHunter app
order: 10
image: settings-pairing.webp
disclaimers: http, secrets
---
1. In the web app, open **Settings → Sharing & access → Pair CheapHunter (admin)**. It shows a QR code.
2. In the CheapHunter app: **Forecast** on the map's toolbar, then the gear at the top right (or **Pair a server**), then **Scan QR code**.
   No camera handy? Use **Read QR code from a photo**, paste the pairing text, or **Enter by hand**.
   **On the same phone as the app?** A phone can't scan its own screen: press **Copy pairing text** under the QR
   code, then in the app paste it under **Or paste the key someone sent you** and tap **Pair**. The end of setup has
   the same button.
3. The app always tries `https://` first. If your server only answers over `http://`, it asks once: on your home
   network tap **Use http**.
4. The Forecast screen opens with your best sits and the coming week.

![The Pair CheapHunter card: the public address with Save, a QR code, the hidden access key, and Show, Copy and New access key buttons](../images/settings-pairing.webp)

- The QR code holds the admin access key: don't show it to anyone else. Give other people a [share key](make-a-share-key.md).
- No QR code? The server's address isn't set: type it in **Public address** at the top of the card and press
  **Save** ([more](change-the-server-address.md)).
- The key isn't accepted? Someone pressed **New access key** since: reload the card and scan again.

<details>
<summary>More detail</summary>

![The pairing card for an http address: the Public address with a note under it that the connection isn't encrypted, fine at home, then the QR code](../images/settings-pairing-http.webp)

The gear on the app's Forecast screen opens the pairing screen again: it shows the server, whether the key is the
admin key or a share key, and whether the connection is encrypted, with **Re-check**, **Stop using http** and
**Unpair**. It can't reach the server? Is the phone on the same network (for a home address), or on mobile data for
an internet address? Open the same address in the phone's browser to check. From a terminal:
`docker compose exec forecast chforecast pair`. All details: [pair the app](../setup-guide.md#5-pair-the-cheaphunter-app).

![The app's pairing screen before pairing: Scan QR code, Read QR code from a photo, a box to paste a key, and Enter by hand](../images/app-pair.webp)

</details>
