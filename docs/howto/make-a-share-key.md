---
title: Share the forecast with a hunting buddy (share key)
summary: Settings → Share your forecast: type their name, check what they can see, pick the places, Make a key to send.
keywords: share key, share, read-only, hunting buddy, partner, guest, forecast scope, new key, share with a buddy, which places
synonyms: share with my buddy, let my friend see the forecast, give someone access, share with family, guest access, invite someone
section: Sharing
order: 10
image: settings-new-share-form.webp
disclaimers: secrets, activity-sharing, regs
---
Your buddy gets a key that can only **look** at what you check. It can never reach settings, pairing or the admin
pages, and it can't change anything.

1. Open **Settings → Share your forecast**. The form is under **Share with a buddy**.
2. Under **Buddy's name**, type a name, e.g. *Neighbor*. **Who are they? (optional)** is a short label only you see,
   e.g. *Hunting buddy*: tap one or type your own. It doesn't change what they can see.
3. Leave **What kind of key?** on **Standard**. (**Privileged** is for [the property's
   owner](share-with-a-property-owner.md).) Under **What can they see?**, tap the rows you want:
   - **Best times to hunt** (when deer are moving and the next 7 days): checked for you.
   - **Which days animals came** (the season log, without photos): only if you mean to share recent visits and
     sightings ([read this first](share-recent-activity.md)).
   - **Trail-camera photos**: leave it off unless you trust them and mean it
     ([read this first](share-photos-with-a-key.md)).
4. Under **Which places?**, keep **All my places**, pick one property, or pick **Pick cameras…** and check
   properties or single cameras. A whole property covers every camera there, including ones you add later.
5. Click **Make a key to send**, then [send it](send-a-share-key.md).

![The Share with a buddy form: Buddy's name filled in, Who are they? (optional), What kind of key? on Standard, What can they see? with Best times to hunt and Which days animals came checked and Trail-camera photos off, the state-law note, Which places? All my places and Make a key to send](../images/settings-new-share-form.webp)

![Your share keys: a row for each key with its name, its kind, what it can see and where, and when it was made and last used](../images/settings-share-keys.webp)

- Every key you made is listed under **Your share keys**, on the same page.
- A new key gets **Best times to hunt** only. Photos are never on until you check them (the first time on your server, after a short note).
- The key is shown **once**: the server keeps only a scrambled copy (a hash). Lost it? [Make a new
  one](change-revoke-or-remake-a-share-key.md).
- You can make the same keys in the [CheapHunter app](make-a-share-key-in-the-app.md).

<details>
<summary>From the terminal (advanced)</summary>

`chforecast share create LABEL [--scope forecast|activity|photos ...] [--property ID ...] [--camera ID ...] [--relation TEXT]`,
`share list`, `share revoke ID` and `share delete ID` do the same. `forecast` is Best times to hunt, `activity` is
Which days animals came and `photos` is Trail-camera photos. `--scope photos` needs `activity`. The first time on
your server it prints the short photos note and needs `--accept-photo-warning`; after that it doesn't. Examples:
[share with someone](../setup-guide.md#6-share-with-someone-optional).

</details>
