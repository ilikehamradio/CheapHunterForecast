## What the forecast means, and its limits

**What it is.** **When deer are moving** is a count, not a prediction: on how many of the days a camera ran lately an
animal came in the first 2 hours of shooting light and in the last 2.

**Best first** puts the coming days in a rough order. For each animal with enough history, the server fits a small
statistical model of "the chance a visit starts in this hour". It looks at the time of day, light (dawn, day, dusk,
night), the air temperature, the moon, how long since people were at the spot, and the feeder. Then it applies that model to the hourly weather
forecast from Open-Meteo for each property. The forecast is rebuilt every hour and after new photos.

**How to read it.** *39%, 7 of 18 mornings* is what your cameras saw lately, not the chance for tomorrow. A count of so
few days can be off by a lot: open a row to see how far. **Best first** is a rough guess from the temperature and time of
year, so don't skip a day you can hunt because of it.

**Its limits:**

- **It only knows what your cameras saw, where they are.** A deer that passes 50 yards from the camera doesn't
  count. More cameras and more months of photos make it better.
- **It needs history.** The counts need a camera running on at least 7 days, and **Best first** needs
  about a dozen visits of that animal. Small differences between two hours are noise.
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
