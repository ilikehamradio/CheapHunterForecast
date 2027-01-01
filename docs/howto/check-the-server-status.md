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
   checking photos for animals. Longer jobs show progress, elapsed time, and estimated time left and processing rate when known. Some have a **Cancel** button.
3. **Photos**:
   - **Photos on file** includes waiting, unreadable and duplicate copies; **Cameras** and **Duplicate copies** (when present) show library totals.
   - **Photos checked**, and **Waiting to be checked** when some are in line.
   - **Photos it couldn't read**: only when there are some. They're damaged, or not a photo.
   - **Newest photo**, and **Forecast updated**: when the forecast was last rebuilt (every hour, and after new photos).
   - **Photos come from**: **OK**, or **Problem** with the reason ([fix it](fix-cant-read-the-photo-source.md)). Tap it to
     open Settings › Photos & storage.
   - **Animal detector**: **Ready** once the [models](download-the-detection-models.md) are installed.
4. **Job history** lists the latest 100 recorded jobs, with outcome, details, finish time in device time and duration. Use **Only problems and cancellations** or **Show older jobs**.
5. **This server** shows the **Version**. Compare it with the
   [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page, or let **Updates** below it tell you
   ([how](get-told-when-a-new-version-is-out.md)).

![Current Status with up-to-date scan, photo and camera totals, latest photo and forecast, source health and model setup status](../images/settings-server-status.webp)

![Earlier example of Status while the server works: Right now with a bar and the time left for each job, a Cancel button, and Waiting to be checked in the Photos list](../images/web-banner-jobs.webp)

![Current Job history: real example jobs on a disposable demo server, with outcomes, duration and problems-only filter](../images/settings-job-history.webp)

- A row with a warning sign needs something from you, such as a missing location or animal models. Tap it to fix it.
- From a terminal: `docker compose exec forecast chforecast status`.
