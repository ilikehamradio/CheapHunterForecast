---
title: Add a tablet or another phone (its own key)
summary: In Connect your phone, tap Add another device, then scan the code with the other device's app or type it on its sign-in page. Works from the app's Server settings too.
keywords: add device, tablet, second phone, pairing code, sign in another device, own key, remove device
synonyms: sign in on my tablet, connect a tablet, second device, view my admin key, share with my own tablet, log in on another device
section: The CheapHunter app
order: 15
image: settings-add-device.webp
disclaimers: secrets
---
Works from a browser that's signed in, and from the app's **Server settings** (the admin key isn't shown there, so
this is the way to add a device from your phone).

1. Open **Connect your phone** (in the app: **Forecast → Server → Server settings**). In a browser, open **Add a
   tablet or another phone (its own key)**.
2. Tap **Add another device**. A QR code and a code like `ABCD-EFGH-JKMN` appear. It works once, for 10 minutes.
3. On the other device:
   - **CheapHunter app:** tap **Forecast**, then **Scan the code**. (Or **Type the address**: the server's address,
     and the code in the **Access key or pairing code** box.)
   - **A browser:** open the server's address, pick **This is my server** and type the code. Dashes and capitals
     don't matter.
4. The code closes by itself once it's used, and the device shows under **Added devices**.

![Connect your phone with a pairing code showing: the New code button, a QR code, the code, Works once, for 10:00, the steps for the app and a browser, and Added devices with a Remove button on each](../images/settings-add-device.webp)

- The other device gets **its own key**, never your admin access key. It can do everything the admin can, except
  see or change the admin key.
- Lost the tablet? Tap **Remove** next to it: it's signed out at once. Signing out of that browser, or
  **Disconnect from this server** in its app, removes it too.
- **New access key** doesn't sign out added devices: remove them one by one.
- The code ran out or was used? Tap **Add another device** (or **New code**) for a fresh one.

<details>
<summary>More detail</summary>

![The sign-in page on a tablet: This is my server picked, with the line Paste the key you saved at setup, or type a pairing code, and the code typed in the box](../images/web-sign-in-code.webp)

- Only the admin can make codes, at most 10 in 10 minutes. A new code replaces one not used yet.
- After 10 wrong codes in 10 minutes, the waiting code stops working and new tries wait a few minutes.
- The server keeps codes and device keys only as hashes, and never writes them to its log.

</details>
