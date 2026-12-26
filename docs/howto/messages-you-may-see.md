---
title: What the messages on the page mean
summary: Notices under the tabs say when something needs you; each one says what to do.
keywords: messages, notices, banner, error, warning, couldn't load, can't reach your server, try now, no location set, waiting
synonyms: what does this message mean, red message, error on page, warning at the top, banner won't go away, couldn't load
section: Messages and problems
order: 10
image: web-banner-progress.webp
disclaimers: none
---
1. **The animal-spotting models aren't installed yet: new photos wait in line.** [Download the
   models](download-the-detection-models.md).
2. **… photos waiting · about … left (≈…/min).** Nothing to do: the page updates as they finish
   ([progress](check-that-photos-are-being-read.md)).
3. **Photos can't be shown: the photo source isn't connected.** Check the [photo source](fix-cant-read-the-photo-source.md).
4. **Can't read the photo source: …** A sign-in may have expired, or the folder moved
   ([fix it](fix-cant-read-the-photo-source.md)).
5. **N photos were labeled by a different species model than this server has.**
   [Install that model, or relabel](fix-photos-labelled-by-another-model.md).
6. **No location set (or No location for** *a property***), so there are no sun times, dawn/dusk or weather
   there.** [Set the location](set-the-location-and-time-zone.md).
7. **Your server's address starts with http://, so the connection isn't encrypted …** Fine at home; away from
   home, [use https](use-https-away-from-home.md).
8. **Your phone can't reach this address: localhost only works on the computer running the server.** The address
   is the server's own name. Use the one other devices on your home network reach it on (the message suggests
   one when it can): [change the address](change-the-server-address.md).
9. **Wrong access key** (sign-in screen). [Find your admin access key](find-a-lost-admin-token.md).
10. **Couldn't load: …** The page couldn't reach the server: check it's running and the address is right, then
    reload.
11. **Can't reach your server right now. What you see was loaded at …** Your connection dropped, or the server
    is restarting or down. What's on the page is from that time. The page tries again every 30 seconds, or press
    **Try now**; once the server answers, the notice goes and the page loads again. A Settings card that couldn't
    load says **Couldn't load this: the server isn't answering**, with **Try again**.
12. **Version X.Y.Z is out (you have …).** Only if you turned on Check for new versions: [update when it suits
    you](update-the-server.md), or press ✕ to hide it until the next version.
13. **Not saved, and nothing was changed: the server is busy with "…". Try again in a minute.** A long job (bringing
    in results, counting everything again) had the database. The page tried a few times first. What you typed or
    picked is still there: save it again. A **Wrong animal?** fix has **Try again** right under its photo.

![The page banner: photos waiting, about how long is left and the speed, with a thin progress bar](../images/web-banner-progress.webp)

After a button press, a short message (a toast) says it's saved, or why not, in plain words.
