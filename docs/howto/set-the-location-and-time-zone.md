---
title: Set the location, time zone and weather
summary: Settings → Location & time: set the time zone, the default latitude and longitude, the clock for new cameras and weather, then Save.
keywords: location, time zone, latitude, longitude, weather, open-meteo, clock for new cameras, sun times
synonyms: no sunrise, weather not showing, wrong time zone, set my location, turn off weather, LAT and LON aren't set, no weather forecast yet
section: Location, weather and animals
order: 10
image: settings-location-time.webp
disclaimers: privacy, weather-credit
---
1. Open **Settings → Location & time**.
2. **Time zone**: where the cameras are. Change it only if it's wrong. The US zones (Eastern, Central, Mountain,
   Arizona, Pacific, Alaska, Hawaii) are at the top of the list; every other zone is under **All time zones**.
3. **Default latitude / longitude**: weather and sun times for properties without their own location
   ([how to find them](find-your-latitude-and-longitude.md)).
4. **Clock for new cameras**: the clock setting new cameras start with ([camera clocks](fix-a-camera-clock.md)).
5. **Fetch weather (Open-Meteo)**: leave it on. Without weather there's no week forecast.
6. Click **Save**.

![The Location and time zone card: time zone, default latitude and longitude, clock for new cameras and fetch weather, and a Save button](../images/settings-location-time.webp)

- The location is rounded to about 10 km before any weather request. Only that, the time zone and a date range
  are sent to Open-Meteo.
- Changing the time zone fetches the weather again and updates photo times in seconds; photos aren't processed again.

<details>
<summary>More detail</summary>

Settings here are saved on the server and apply right away, overriding `.env` (which only gives the starting values:
`LAT`, `LON`, `TZ`, `CAMERA_CLOCK`). Open-Meteo's terms, limits and attribution:
[data sources](../data-sources.md#open-meteo-weather).

</details>
