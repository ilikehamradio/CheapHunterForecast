---
title: Connect your phone (the CheapHunter app)
summary: Click Connect your phone at the top of the web app, then in the app tap Forecast and Scan the code.
keywords: pair, qr code, cheaphunter app, phone, connect app, admin, scan, connect your phone
synonyms: connect my phone, link the app, scan qr code, app won't connect, set up the phone app, pair phone, same phone, copy pairing text, can't scan my own screen, type the address
section: The CheapHunter app
order: 10
image: settings-pairing.webp
disclaimers: http, secrets
---
1. In the web app, click **Connect your phone** at the top of the page (it's also the first item in **Settings**).
   It shows a big QR code.
2. Open CheapHunter on your phone, tap **Forecast**, then **Scan the code**, and point the phone at the screen.
3. The app always tries `https://` first. If your server only answers over `http://`, it asks once: on your home
   network tap **Use http**.
4. The Forecast screen opens with when deer are moving and the next 7 days.

![The Connect your phone card: a big QR code, the line Open CheapHunter on your phone, tap Forecast, then Scan the code, and the folded choices Can't scan? Copy a message to send to your phone, Type the address instead, Change the server's address and What is this?](../images/settings-pairing.webp)

- **Can't scan?** (For example, you're reading this on the phone itself: a phone can't scan its own screen.) Open
  **Can't scan? Copy a message to send to your phone**, click **Copy the message** and send it to yourself. In the
  app tap **Forecast**, then **Someone sent me a key**, and paste the whole message. The end of setup has the same
  button.
- **Rather type it?** Open **Type the address instead**: it shows the address and the access key (**Show**,
  **Copy**). In the app tap **Forecast**, then **Type the address**: type the address, put the key in **Access key or
  pairing code** and tap **Connect**.
- The code and the message hold the admin access key: connect only your own phone, and send the message to no one
  else. Give other people a [share key](make-a-share-key.md).
- No QR code? The server's address isn't set: type it under **Change the server's address** in the same card and
  press **Save** ([more](change-the-server-address.md)).
- A tablet or a second phone? Open **Add a tablet or another phone (its own key)** in the same card: it gets its own
  key, which you can remove later ([how](add-another-device.md)).
- The key isn't accepted? Someone pressed **New access key** since: reload the card and scan again.

<details>
<summary>More detail</summary>

![The Connect your phone card with Type the address instead open: the address, the hidden access key with Show and Copy, and the note never to send it to anyone else](../images/settings-pairing-type.webp)

![The card for an http address: Change the server's address open, with a note under the address that the connection isn't encrypted, fine at home](../images/settings-pairing-http.webp)

In the app, the menu (**☰**) at the top right of the Forecast screen, then **Server**, opens the **Forecast server** screen
(on a wide screen, and in older versions of the app, **Server** is a button at the top). Under **Connected**:
the server, whether the key is the admin key or a share key, and the connection (**Home network only**, **Secure** or
**Not secure**). Under **Test or disconnect**: **Test the connection** and **Disconnect from this server**; below
that, **Connect to another server**. It can't reach the server? Is the phone on the
same network (for a home address), or on mobile data for an internet address? Open the same address in the phone's
browser to check. From a terminal: `docker compose exec forecast chforecast pair`. All details:
[pair the app](../setup-guide.md#5-pair-the-cheaphunter-app).

![The app's Forecast screen before connecting: How do you want to connect? with Scan the code, Someone sent me a key and Type the address](../images/app-pair.webp)

</details>
