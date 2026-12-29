---
title: Connect your phone (the CheapHunter app)
summary: In Settings, open Connect your phone and tap Connect a phone or tablet. Then in the app tap Forecast and Scan the code.
keywords: pair, qr code, cheaphunter app, phone, connect app, admin, scan, connect your phone
synonyms: connect my phone, link the app, scan qr code, app won't connect, set up the phone app, pair phone, same phone, copy pairing text, can't scan my own screen, type the address
section: The CheapHunter app
order: 10
image: settings-pairing.webp
disclaimers: http, secrets
---
1. On the server's web page, open **Settings → Connect your phone** and tap **Connect a phone or tablet**. A QR code
   shows. It works once, for 10 minutes.
2. Open CheapHunter on your phone, tap **Forecast**, then **Scan the code**, and point the phone at the screen.
3. The app always tries `https://` first. If your server only answers over `http://`, it asks once: on your home
   network tap **Use http**.
4. The Forecast screen opens with when deer are moving and the next 7 days. On the web page, your phone shows under
   **Added devices**.

![Connect your phone: the button Connect a phone or tablet, Added devices with none yet, and under More the rows Share with a hunting buddy and The server's address and access key](../images/settings-pairing.webp)

- **Can't scan?** (For example, you're reading this on the phone itself: a phone can't scan its own screen.) In the
  app tap **Forecast**, then **Type the address**. Type the server's address, put the code from the web page (like
  `ABCD-EFGH-JKMN`) in **Access key or pairing code** and tap **Connect**. The address and the code both show next
  to the QR code.
- Your phone gets its own key, not your admin access key. It can still change your server, so connect only your own
  devices. Give other people a [share key](make-a-share-key.md).
- No QR code? The server's address isn't set: type it in **Settings → Sharing & access**, under **This server's
  address**, and press **Save** ([more](change-the-server-address.md)).
- A tablet or a second phone? Make another code: every device gets its own key, which you can remove later
  ([how](add-another-device.md)).
- The code isn't accepted? It works once and runs out after 10 minutes. Tap **New code**, or **Connect a phone or
  tablet** again.

<details>
<summary>More detail</summary>

![A code on the Connect your phone page: the QR code, the code to type, 10:00 left, works once, the steps for the app and for a browser, and the buttons New code and Stop code](../images/settings-add-device.webp)

![This server's address in Sharing & access with an http address: a note under it says the connection isn't encrypted, fine at home](../images/settings-pairing-http.webp)

In the app, the menu (**☰**) at the top right of the Forecast screen, then **Server**, opens the **Forecast server** screen
(on a wide screen, **Server** is a button at the top). Under **Connected**:
the server, whether the key is the admin key or a share key, and the connection (**Home network only**, **Secure** or
**Not secure**). Under **Test or disconnect**: **Test the connection** and **Disconnect from this server**; below
that, **Connect to another server**. It can't reach the server? Is the phone on the
same network (for a home address), or on mobile data for an internet address? Open the same address in the phone's
browser to check. From a terminal: `docker compose exec forecast chforecast pair`. All details:
[pair the app](../setup-guide.md#5-pair-the-cheaphunter-app).

![The app's Forecast screen before connecting: How do you want to connect? with Scan the code, Someone sent me a key and Type the address](../images/app-pair.webp)

</details>
