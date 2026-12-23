## What the forecast means, and its limits

**What it is.** For each animal with enough history, the server fits a small statistical model of "the chance a
visit starts in this hour". It looks at the time of day, light (dawn, day, dusk, night), the air temperature, the
moon, how long since people were at the spot, and the feeder. Then it applies that model to the hourly weather
forecast from Open-Meteo for each property. The forecast is rebuilt every hour and after new photos.

**How to read it.** The ratings compare an hour or a 2-hour sit with a usual stretch of shooting light this season.
"Much better than usual ×2" means the model expects about twice the usual chance of a visit. The percentages
themselves are rough; trust the comparisons more than the exact numbers.

**Its limits:**

- **It only knows what your cameras saw, where they are.** A deer that passes 50 yards from the camera doesn't
  count. More cameras and more months of photos make it better.
- **It needs history.** An animal needs about a dozen visits before it gets a forecast at all. With a few months of
  data, differences of a few tenths (×1.2 against ×1.4) are noise.
- **It doesn't know** about the rut, crops being cut, hunting pressure next door, predators, or anything else your
  cameras and the weather can't show.
- **Weather forecasts get less reliable** the further out they go, and the forecast inherits that.
- **Camera clocks matter.** A camera whose clock is an hour off shifts every visit
  ([fix a camera's clock](fix-a-camera-clock.md)).
- **Shooting light is an approximation** (30 minutes before sunrise to 30 minutes after sunset), not your state's
  legal shooting hours.

It's a guide to help you choose when to sit, not a promise that anything will show up, and not legal advice.

**No live alerts.** The server builds forecasts from photos after the fact. It never sends "animal there now"
alerts. Several states restrict using trail cameras, especially live-transmitting ones, to take game.

## Regulations

**Check your state's regulations.** You're responsible for following your state's and county's hunting rules,
including seasons, bag limits, legal shooting hours, baiting and feeding rules, and rules on trail cameras, as well
as privacy laws covering anyone your cameras record. Some states restrict sharing recent game sightings or
trail-camera photos for hunting: share keys with Activity or photos are your choice and your responsibility. The
forecasts, ratings and shooting-light times are estimates, not legal advice; your state's official rules govern.

CheapHunter Forecast is free software under the GPL-3.0-or-later, provided as is, without warranty. See
[Disclaimers and safety notes](../disclaimers.md) and "Your responsibility" in the [README](../../README.md#your-responsibility).
