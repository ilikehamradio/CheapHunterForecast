---
title: Set the location, time zone and weather
summary: Settings → Location & time: set where your cameras are (latitude and longitude), the time zone, the clock for new cameras and weather, then Save.
keywords: location, use my location, time zone, latitude, longitude, weather, open-meteo, clock for new cameras, sun times
synonyms: no sunrise, weather not showing, wrong time zone, set my location, turn off weather, no location set, no sun times, no weather forecast yet
section: Location, weather and animals
order: 10
image: settings-location-time.webp
disclaimers: privacy, weather-credit
---
1. Open **Settings → Location & time**.
2. **Where your cameras are**: the latitude and longitude for sunrise, sunset and weather, used by properties
   without their own location. Tap **Use mine** to fill it in from this device (it shows on a secure
   https:// page), or paste the two numbers ([how to find them](find-your-latitude-and-longitude.md)). **This one is
   needed:** without a location there's no sunrise, sunset, weather or week forecast, and This week shows a banner
   with **Set the location**.
3. **Time zone**: where the cameras are. Change it only if it's wrong. The US zones (Eastern, Central, Mountain,
   Arizona, Pacific, Alaska, Hawaii) are at the top of the list; every other zone is under **All time zones**.
4. **Clock for new cameras**: the clock setting new cameras start with ([camera clocks](fix-a-camera-clock.md)).
5. **Use the weather forecast**: leave it on. Without it, the week ahead has no weather.
6. Optional: **Deer season opens** ([add your season dates](add-your-season-dates.md)). **Peak of the rut** here
   is only a fallback: each property has [its own rut date](fine-tune-the-rut-date.md).
7. Tap **Save** at the bottom. It says "Saved. The forecast updates shortly."

![The Location & time page: where your cameras are with a Use mine button, the time zone, the clock for new cameras, the weather switch, the two season dates, and Save](../images/settings-location-time.webp)

- The location is rounded to about 10 km before any weather request. Only that, the time zone and a date range
  are sent to Open-Meteo.
- No location saved? The server uses the middle of your camera spots instead (spots you set on the map, or filled
  in from your photos' GPS tags), and the page says it **uses its cameras' location**. That middle point, rounded
  to about 10 km, is then what goes to Open-Meteo. Only you (the admin) see it. To send nothing, turn off **Use
  the weather forecast**.
- Changing the time zone fetches the weather again and updates photo times in seconds; photos aren't processed again.

<details>
<summary>More detail</summary>

What you save here is kept on the server and applies right away, overriding `.env` (which only gives the starting values:
`LAT`, `LON`, `TZ`, `CAMERA_CLOCK`). Open-Meteo's terms, limits and attribution:
[data sources](../data-sources.md#open-meteo-weather).

</details>
