---
title: Share the forecast with a hunting buddy (share key)
summary: Settings → Sharing & access → Share read-only access → + New key: name it, check what they can see, pick cameras, Create key.
keywords: share key, share, read-only, hunting buddy, partner, guest, forecast scope, new key
synonyms: share with my buddy, let my friend see the forecast, give someone access, share with family, guest access, invite someone
section: Sharing
order: 10
image: settings-share-keys.webp
disclaimers: secrets, activity-sharing, regs
---
A share key lets someone **read** only what you check. It can never reach settings, pairing or the admin pages, and
it can't change anything.

1. Open **Settings → Sharing & access**, find **Share read-only access** and click **+ New key**.
2. Under **Who it's for**, type a name, e.g. *Neighbor*.
3. Keep **Forecast** checked (hourly odds and best sits).
4. Check **Activity** only if you mean to share recent visits and sightings ([read this first](share-recent-activity.md)).
5. Leave **Include photos** off unless you mean it ([read this first](share-photos-with-a-key.md)).
6. Keep **All cameras**, or uncheck it and check properties or cameras. A property covers every camera there,
   including ones you add later.
7. Click **Create key**, then [send it](send-a-share-key.md).

![The share keys card: + New key, the new key form open with Who it's for, Forecast and Activity checked with the state-law note, All cameras and Create key, and two key rows below](../images/settings-share-keys.webp)

- New keys get Forecast only.
- The key is shown **once**: the server keeps only a scrambled copy (a hash). Lost it? [Make a new
  one](change-revoke-or-remake-a-share-key.md).
- You can make the same keys in the [CheapHunter app](make-a-share-key-in-the-app.md).

<details>
<summary>From the terminal (advanced)</summary>

`chforecast share create LABEL [--scope forecast|activity|photos ...] [--property ID ...] [--camera ID ...]`,
`share list`, `share revoke ID` and `share delete ID` do the same. `--scope photos` needs `activity`, prints the
photo-sharing warning and needs `--accept-photo-warning`. Examples:
[share with someone](../setup-guide.md#6-share-with-someone-optional).

</details>
