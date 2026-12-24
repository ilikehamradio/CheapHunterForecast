---
title: Get told when a new version is out
summary: Settings → Status → Updates → check "Check for new versions". Once a day the server asks GitHub for the newest version number; off by default.
keywords: check for new versions, update check, new version, notify, notice, banner, release, updates card, github
synonyms: tell me about updates, update notification, is there a new version, automatic update check, turn off update check, version is out notice
section: Server and security
order: 45
image: settings-updates.webp
disclaimers: privacy
---
1. Open **Settings → Status**.
2. In the **Updates** card, check **Check for new versions**. It's saved right away.
3. Within a few minutes, and then once a day, the server looks up the newest version. When there's a newer one,
   you see **"Version X.Y.Z is out (you have ...)"** at the top of the web app, with **How to update** and
   **Release notes**.
4. Press **✕** on that notice to hide it until the next version. The Updates card still shows it.

![The Updates card in Settings → Status: Check for new versions checked, what it sends, and Version 0.1.30 is out (you have 0.1.29) with How to update and Release notes](../images/settings-updates.webp)

- **What it sends:** one request a day to GitHub (`api.github.com`), asking for this project's newest release.
  GitHub sees your server's IP address and a line naming the server and its version, as with any download.
  Nothing about you, your cameras, your location or your photos.
- **It never updates by itself.** You pick when: [Update the server](update-the-server.md).
- **Only you see it.** The notice is for the admin. Share keys and the shared view never see it.
- **Off by default.** Uncheck it to stop: then the server doesn't contact GitHub at all.
- Paired as admin, the CheapHunter app has the same switch: [in the app](turn-on-update-check-in-the-app.md).

<details>
<summary>More detail</summary>

Without internet, or if GitHub is busy, it keeps trying quietly later; nothing breaks. In `.env`, the same setting
is `UPDATE_CHECK=true`. What's sent, GitHub's terms and limits: [GitHub releases
API](../data-sources.md#github-releases-api-update-check).

</details>
