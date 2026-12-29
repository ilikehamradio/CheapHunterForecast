---
title: Add a tablet or another phone (its own key)
summary: In Connect your phone, tap Connect a phone or tablet, then scan the code with the other device's app or type it on its sign-in page. Works from the app's Server settings too.
keywords: add device, tablet, second phone, pairing code, sign in another device, own key, remove device
synonyms: sign in on my tablet, connect a tablet, second device, view my admin key, share with my own tablet, log in on another device
section: The CheapHunter app
order: 15
image: settings-add-device.webp
disclaimers: secrets
---
Works from a browser that's signed in, and from the app's **Server settings**.

1. Open **Settings → Connect your phone**. (In the app: **Forecast**, the menu (**☰**), **Server**, then **Server
   settings** first.)
2. Tap **Connect a phone or tablet**. A QR code and a code like `ABCD-EFGH-JKMN` appear. It works once, for 10 minutes.
3. On the other device:
   - **CheapHunter app:** tap **Forecast**, then **Scan the code**. (Or **Type the address**: the server's address,
     and the code in the **Access key or pairing code** box.)
   - **A browser:** open the server's address, type the code in the box and tap **Sign in**. Dashes and capitals
     don't matter.
4. The code closes by itself once it's used, and the device shows under **Added devices**.

![Connect your phone with a code showing: a QR code, the code to type, 10:00 left, works once, the steps for the app and for a browser, and the buttons New code and Stop code](../images/settings-add-device.webp)

- The other device gets **its own key**, never your admin access key. It can do everything the admin can, except
  see or change the admin key.
- Lost the tablet? Tap **Remove** next to it: it's signed out at once. Signing out of that browser, or
  **Disconnect from this server** in its app, removes it too.
- **New key** (your admin access key, in **Sharing & access**) doesn't sign out added devices: remove them one by one.
- The code ran out or was used? Tap **Connect a phone or tablet** (or **New code**) for a fresh one. **Stop code**
  ends one you don't need.

<details>
<summary>More detail</summary>

![The sign-in page on a phone: the box Your access key, pairing code, or the message someone sent you with a code typed in it, the Sign in button and Where do I find it?](../images/web-sign-in-code.webp)

- Only the admin can make codes, at most 10 in 10 minutes. A new code replaces one not used yet.
- After 10 wrong codes in 10 minutes, the waiting code stops working and new tries wait a few minutes.
- The server keeps codes and device keys only as hashes, and never writes them to its log.

</details>
