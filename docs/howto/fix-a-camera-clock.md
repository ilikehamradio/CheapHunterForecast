---
title: Fix a camera's clock (daylight saving or wrong time)
summary: In the Cameras card, open the camera and Photo times wrong?, pick the Clock setting that matches the camera, add an Offset if it's simply off, and click Save.
keywords: clock, time, daylight saving, DST, offset, wrong time, standard time
synonyms: camera time is wrong, photos an hour off, daylight savings, wrong timestamp, camera clock off, time zone wrong on photos
section: Cameras and properties
order: 60
image: settings-cameras.webp
disclaimers: forecast-limits
---
Trail cameras are often wrong about the time, and that shifts every visit.

1. Open **Settings → Cameras & properties → Cameras**, click the camera to open it, then **Photo times wrong?**.
2. Pick the **Clock** setting that matches the camera:
   - *Follows daylight saving*: it changes with the clocks in spring and fall.
   - *Stays on daylight time* or *stays on standard time*: it never changes (many trail cameras do this).
3. If it's simply off, put the hours to add or subtract in **Offset** (`-1`, `0.5`, ...).
4. Click **Save**.

![The Cameras card with one camera open: name, note, location and facing, and Photo times wrong? open with its Clock setting and Offset](../images/settings-cameras.webp)

- **In the [new pages](open-the-new-pages.md)**, click the camera in **Settings → Cameras & properties**. The offset is
  a list there, named **Photo times wrong?**: pick how many hours to add or take off.
- To check a camera's clock: take a photo of your phone's clock with it, and compare the time on the photo.
- Photos dated in the future (a camera whose date was never set, or set to 2099) are left out of the forecast
  and [Patterns](see-the-patterns.md) until the date is right. Patterns names the camera, and so do the forecast's notes
  in the Cheap Hunter app.
- Photos dated before 1970, or in 2200 or later, have a date no camera has: the date in the file is broken. A new one
  isn't processed ("no time in EXIF or file name"). Ones a server processed before it had this rule are left out of
  the season and the forecast, and a notice at the top of the page says once how many, from which cameras, and where
  one of them is in your photo folder. Nothing is deleted.
- Photo times update in seconds; photos aren't processed again. Visits, dawn, day, dusk and night and the forecast
  follow. The Photo source card shows the progress.
- New cameras start with **Clock for new cameras** in [Location & time](set-the-location-and-time-zone.md).
