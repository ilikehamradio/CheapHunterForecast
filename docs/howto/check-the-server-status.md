---
title: Check what the server is doing (Status)
summary: Settings → Status shows what the server is doing right now, photo counts, the newest photo, whether the animal detector is ready, and the version.
keywords: status, right now, version, photo counts, animal detector ready, animal spotting ready, forecast updated, source error
synonyms: is my server ok, server health, what version am i on, is it running, how many photos, server status
section: Server and security
order: 10
image: settings-server-status.webp
disclaimers: none
---
1. Open **Settings → Status**.
2. **Right now** says what the server is doing: up to date (with the last and next check), looking for new photos, or
   checking photos for animals. Longer jobs show a bar and about how long is left. Some have a **Cancel** button.
3. **Photos**:
   - **Photos checked**, and **Waiting to be checked** when some are in line.
   - **Photos it couldn't read**: only when there are some. They're damaged, or not a photo.
   - **Newest photo**, and **Forecast updated**: when the forecast was last rebuilt (every hour, and after new photos).
   - **Photos come from**: **OK**, or **Problem** with the reason ([fix it](fix-cant-read-the-photo-source.md)). Tap it to
     open Settings › Photos & storage.
   - **Animal detector**: **Ready** once the [models](download-the-detection-models.md) are installed.
4. **This server** shows the **Version**. Compare it with the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page, or let **Updates** below it tell you
   ([how](get-told-when-a-new-version-is-out.md)).

![The Status screen: Right now says up to date, then photos checked, newest photo, forecast updated, where photos come from, animal detector ready, the version, and Updates with Check for new versions off](../images/settings-server-status.webp)

![Status while the server works: Right now with a bar and the time left for each job, a Cancel button, and Waiting to be checked in the Photos list](../images/web-banner-jobs.webp)

- A row with a warning sign needs something from you, such as a missing location or animal models. Tap it to fix it.
- From a terminal: `docker compose exec forecast chforecast status`.
