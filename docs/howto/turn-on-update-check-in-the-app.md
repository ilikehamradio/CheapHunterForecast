---
title: Turn the update check on or off from the CheapHunter app
summary: Paired as admin, the app's Server section has the same Check for new versions switch, and shows "Version X is out" when there's one.
keywords: check for new versions, update check, app, switch, new version, notice, admin
synonyms: update notification on my phone, is there a new version app, turn on updates in app, version is out in the app
section: The CheapHunter app
order: 65
image: app-update-check.webp
disclaimers: privacy
---
Admin access key only.

1. In the app, open the forecast and scroll to **Server**.
2. Turn **Check for new versions** on or off. It's the server's own setting: the same as **Settings → Status →
   Updates** in the web app. Off by default.
3. When the server has found a newer version, **"Version X.Y.Z is out (you have ...)"** shows at the top of the
   Server section. Tap it for the steps: the server's own [Update the server](update-the-server.md) page opens in
   your browser. Tap its **✕** to hide it until the next version is out (the web banner's ✕ is separate).

![The app's Server section: Version 0.1.30 is out (you have 0.1.29) with its X to hide it, tap for the steps, and the Check for new versions switch turned on](../images/app-update-check.webp)

- The app never contacts GitHub. Your server does the checking, once a day, and sends nothing about you
  ([more](get-told-when-a-new-version-is-out.md)).
- Share keys never see the switch or the notice. Offline, neither shows.
- An older server without the setting shows no switch: [update it](update-the-server.md) first.
