---
title: Fix a camera's clock (daylight saving or wrong time)
summary: In Settings → Cameras & properties → Cameras, tap the camera, pick the Its clock setting that matches it, pick hours to add or take off under Photo times wrong?, and click Save.
keywords: clock, time, daylight saving, DST, offset, wrong time, standard time
synonyms: camera time is wrong, photos an hour off, daylight savings, wrong timestamp, camera clock off, time zone wrong on photos
section: Cameras and properties
order: 60
image: settings-cameras.webp
disclaimers: forecast-limits
---
Trail cameras are often wrong about the time, and that shifts every visit.

1. Open **Settings → Cameras & properties → Cameras** and tap the camera to open it.
2. **Its clock:** pick what matches the camera:
   - *Follows daylight saving*: it changes with the clocks in spring and fall.
   - *Stays on daylight time* or *Stays on standard time*: it never changes (many trail cameras do this).
3. **Photo times wrong?** If the clock is simply off, pick how much to add or take off, like **Add 1 hour**. Otherwise
   leave **As on the photo**.
4. Tap **Save**.

![A camera open for editing: name, note, property, Its clock set to Follows daylight saving, Photo times wrong? set to As on the photo, and more settings above Save](../images/settings-cameras.webp)

- To check a camera's clock: take a photo of your phone's clock with it, and compare the time on the photo.
- Photos dated in the future (a camera whose date was never set, or set to 2099) are left out of the forecast
  and [Patterns](see-the-patterns.md) until the date is right. Patterns names the camera, and so do the forecast's
  notes.
- Photos dated before 1970, or in 2200 or later, have a date no camera has: the date in the file is broken. One that
  arrives now isn't processed ("no time in EXIF or file name"). Any processed earlier are left out of
  the season and the forecast, and a notice in Settings says once how many, from which cameras, and where
  one of them is in your photo folder. Tap **OK** to close it. Nothing is deleted.
- Photo times update in seconds; photos aren't processed again. Visits, dawn, day, dusk and night and the forecast
  follow.
- New cameras start with **Clock for new cameras** in [Location & time](set-the-location-and-time-zone.md).
