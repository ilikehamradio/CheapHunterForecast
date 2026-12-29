---
title: What the messages on the page mean
summary: Notices at the top of This week and Settings say when something needs you; tap one to go fix it.
keywords: messages, notices, banner, error, warning, couldn't load, can't reach your server, try now, no location set, waiting
synonyms: what does this message mean, red message, error on page, warning at the top, banner won't go away, couldn't load
section: Messages and problems
order: 10
image: web-new-server-settings.webp
disclaimers: none
---
1. **Download the animal models** (in Settings, under **Needs a look**). Photos wait in line until you do.
   [Download the models](download-the-detection-models.md).
2. **Your cameras need a location**, **Set your location** or **No location set …** There are no sun times or weather
   until it's set. [Set the location](set-the-location-and-time-zone.md).
3. **… photos need a camera** or **Pick a camera for some photos**. Photos at the top of a storage wait until you say
   which camera took them. [Pick the camera](pick-the-camera-for-each-folder.md).
4. **Update your server to …** or **A new version is out**. Only if you turned on Check for new versions: [update when
   it suits you](update-the-server.md). On This week, ✕ hides it until the next version.
5. **Checking photos for animals** (**Settings → Status**). Nothing to do: the bar shows how far it is
   ([progress](check-that-photos-are-being-read.md)).
6. **Couldn't check for new photos** or **Paused: …** (**Settings → Status**). The server can't read your photos: a
   sign-in may have expired, or the folder moved ([fix it](fix-cant-read-the-photo-source.md)).
7. **Your photos aren't on a lasting volume …** or **Your photos are on a Docker volume without a name …**
   (**Settings → Photos & storage**; in Settings it says **Your photos could be lost**). An update could lose them: [keep your photos](keep-your-photos-when-you-update.md).
   **Some photos are kept on this server itself …** means only those: the ones in your other storage are safe.

   ![Settings, Needs a look: Your photos could be lost, with the reason](../images/settings-photos-at-risk.webp)

8. **N photos were labeled by a different species model than this server has** (the **Species model** screen).
   [Install that model, or relabel](fix-photos-labelled-by-another-model.md).
9. **This address starts with http://, so the connection isn't encrypted** (**Settings → Sharing & access**). Fine at
   home; away from home, [use https](use-https-away-from-home.md).
10. **Your phone can't reach this address: localhost only works on the computer running the server.** Use the address
    other devices on your home network reach it on (the message suggests one when it can):
    [change the address](change-the-server-address.md).
11. **That key doesn't work on this server** (the sign-in page). Check you copied all of it, or
    [find your admin access key](find-a-lost-admin-token.md). With a share key, ask the owner for another one.
12. **Offline: showing the forecast saved at …** or **Can't reach your server**. Your connection dropped, or the server
    is restarting or off. What's on the page is from the time it says. Check that the server is on: the forecast
    loads again when it's back.
13. **Not saved, and nothing was changed: the server is busy with "…". Try again in a minute.** A long job (bringing in
    results, counting everything again) is running. Wait a minute and save it again. An animal fix in the Season log
    has **Try again** right on its card.

![The Settings screen with Needs a look at the top: Download the animal models, a one-time download, and new photos wait until then](../images/web-new-server-settings.webp)

After you change something, a short message says it's saved, or why not, in plain words.
