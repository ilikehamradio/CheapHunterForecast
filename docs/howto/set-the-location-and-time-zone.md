---
title: Set the location, time zone and weather
summary: Settings → Location & time: set the time zone, where your cameras are (latitude and longitude), the clock for new cameras and weather, then Save.
keywords: location, use my location, time zone, latitude, longitude, weather, open-meteo, clock for new cameras, sun times
synonyms: no sunrise, weather not showing, wrong time zone, set my location, turn off weather, no location set, no sun times, no weather forecast yet
section: Location, weather and animals
order: 10
image: settings-location-time.webp
disclaimers: privacy, weather-credit
---
1. Open **Settings → Location & time**.
2. **Time zone**: where the cameras are. Change it only if it's wrong. The US zones (Eastern, Central, Mountain,
   Arizona, Pacific, Alaska, Hawaii) are at the top of the list; every other zone is under **All time zones**.
3. **Where your cameras are**: the latitude and longitude for sunrise, sunset and weather, used by properties
   without their own location. Press **📍 Use my location** to fill both from this device (it shows on a secure
   https:// page or on the server itself), or type them ([how to find them](find-your-latitude-and-longitude.md)).
4. **Clock for new cameras**: the clock setting new cameras start with ([camera clocks](fix-a-camera-clock.md)).
5. **Use the weather forecast**: leave it checked. Without weather there's no week forecast.
6. Optional: **Deer season opens** and **Peak of the rut** ([add your season dates](add-your-season-dates.md)).
7. Click **Save**.

![The Location and time zone card: time zone, where your cameras are with a Use my location button, clock for new cameras, use the weather forecast, and a Save button](../images/settings-location-time.webp)

- The location is rounded to about 10 km before any weather request. Only that, the time zone and a date range
  are sent to Open-Meteo.
- Changing the time zone fetches the weather again and updates photo times in seconds; photos aren't processed again.

<details>
<summary>More detail</summary>

Settings here are saved on the server and apply right away, overriding `.env` (which only gives the starting values:
`LAT`, `LON`, `TZ`, `CAMERA_CLOCK`). Open-Meteo's terms, limits and attribution:
[data sources](../data-sources.md#open-meteo-weather).

</details>
