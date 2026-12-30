---
title: See when each camera ran, and how good the forecast is
summary: On This week, tap Cameras and accuracy (in the ☰ menu on a phone), or open it from Settings.
keywords: camera coverage, timeline, gaps, last photo, silent camera, dead battery, stopped, moved, accuracy, how good, calibration, backtest, baseline, feeder history
synonyms: is my camera working, camera went dead, battery died, i moved my camera, can i trust the forecast, how accurate is it, was the forecast right
section: The forecast
order: 85
image: forecast-coverage.webp
disclaimers: none
---
The screen has two halves: when each camera ran, and how good the forecast has been. Admin access key only.

**When each camera ran**

1. On **This week**, tap the menu (**☰**) at the top right, then **Cameras and accuracy**. On a wide screen it's the **Cameras** button at the top. It's in **Settings** too.
2. Each camera has a line from its first photo to now. Solid: it ran. Hatched: it was stopped or taken down, as you logged. Pale: not known. A
   dark mark is a change you logged.
3. The word on the right says how it is now: **Running**, **Card not in yet** (its photos may still be on the card), **Silent** (off, or
   nothing came by), **Stopped** or **Taken down** (as you logged), or **No photos yet**.
4. Tap a camera for its last photo, when the server last got one, the hours that don't count and what you logged. **Season log** opens
   its visits.
5. Something happened to it? The buttons at the top of the opened camera log it in two taps, like **It stopped** for a dead battery. The time
   starts at its last photo; change it if you know better, then tap **Save**. **Something else…** has the rest: running again, moved or
   re-aimed, put up, taken down, its card is still in it, no signal, the feeder was serviced.
6. **How it's doing** has its last photo, how much it ran in the last 30 days, its longest gap, how many photos a day it takes and how late they come
   in. **What came in** lists its cards and uploads.
7. Two cameras watching one place? Tap **Same spot as…** in either one, so one visit isn't counted twice.

![Cameras and accuracy: how many cameras are sending photos, then a line for each camera; one is open with buttons to log a change and how it's doing](../images/forecast-coverage.webp)

- A silent camera never counts as "no deer": those hours are left out, unless another camera at the property was running.
- Logged something wrong? **Delete** it under **Trips and changes**.
- **Feeder history** lists what a feeder was set to, newest first, from the first time its settings were changed on this version.

**How good is the forecast?**

- The first line is the short answer. "Could be luck" means just that: wait for more weeks before you trust it.
- **Against plain guesses** compares its error with going by the season's average, the last 2 weeks' average or each time of day's
  average. Smaller is better.
- **When it said a chance, how often did it happen?** The bar is what happened, the mark is what it said. Close together is good.
- **Forecasts it really gave**: each evening's forecast for the next day is kept on your server and checked once a camera has watched
  that day. The score shows after 7 days.
- **Week by week** draws what it said beside what happened, with your camera changes marked. If the last 3 weeks were all off the same way, a line
  at the top says so.
- **What was tested** lists each thing tried (weather, moon, rut, time since people, feeder and more), what it did to the error, and
  whether the forecast uses it. It uses only what came closer on past weeks.
- **Camera by camera** and **Spot by spot** show where it does well and where it doesn't.
- **More numbers** opens the technical ones.

![How good is the forecast: the animal, the short answer, a table against plain guesses, and bars of what happened with a mark for what it said](../images/forecast-accuracy.webp)

How the numbers are made: [the forecast math](../forecast-math.md#the-self-check-when-a-percentage-is-shown). What was decided and why, with the measurements: [the decisions](../roadmap-decisions.md).
