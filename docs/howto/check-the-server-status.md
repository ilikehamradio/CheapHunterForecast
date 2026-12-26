---
title: Check what the server is doing (Status)
summary: Settings → Status shows the version, photo source, last check, photo counts, whether animal spotting is ready, and the forecast's age.
keywords: status, server card, version, photo counts, animal spotting ready, forecast built, source error
synonyms: is my server ok, server health, what version am i on, is it running, how many photos, server status
section: Server and security
order: 10
image: settings-server-status.webp
disclaimers: none
---
1. Open **Settings → Status**.
2. Read the **Server** card:
   - **Version**: compare it with the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page,
     or let the **Updates** card below it tell you ([how](get-told-when-a-new-version-is-out.md)).
   - **Photo source** and **Last check**: where photos come from, and when it last looked (every 5 minutes by default).
   - **Source error**: only when the server can't read the photo source ([fix it](fix-cant-read-the-photo-source.md)).
   - **Photos**: how many are done, waiting, failed and duplicates (copies counted once).
   - **Animal spotting**: **ready** once the [models](download-the-detection-models.md) are installed.
   - **Species**: the **built-in species list** or **your own species model**, plus what you taught it (Teach).
   - **Forecast built**: when it was last rebuilt (every hour, and after new photos).

![The Server card: version, photo source, last check, photo counts, animal spotting ready, species from the built-in species list, forecast built, and a sign-out button](../images/settings-server-status.webp)

From a terminal: `docker compose exec forecast chforecast status`.
