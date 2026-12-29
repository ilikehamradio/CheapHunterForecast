---
title: See what the server sends out, and what stays private
summary: Photos and data stay on your server; it contacts only your storage, Open-Meteo (rounded location), and GitHub for models and the optional update check.
keywords: privacy, data, what is sent, telemetry, analytics, open-meteo, github, photos stay
synonyms: is my data private, who sees my photos, does it phone home, tracking, where does my data go, privacy policy
section: Server and security
order: 70
image: web-method.webp
disclaimers: privacy, weather-credit, owner-data, people
---
1. **Your photos and data stay on your server** and in your own storage. No analytics, no telemetry, no account.
2. **Your photo storages**: listed and read with a login, key or read-only sign-in you can cancel. Written only
   when you upload, import or move photos, after you accept a warning.
3. **Open-Meteo** for weather: only coordinates rounded to about 10 km, the time zone and a date range. With no
   location saved, that point is the middle of your camera spots (set on the map, or filled in from your photos'
   GPS tags), rounded the same way.
4. **GitHub**, only when you tap **Download models**: an anonymous download with nothing about you or your photos.
5. **A share link's host**, only if you paste one and accept its warning.
6. **GitHub**, once a day, only if you turn on **Check for new versions** (off by default): it asks for the newest
   version number and sends nothing about you ([how](get-told-when-a-new-version-is-out.md)).

![The How it works screen: how the forecast is made from your own photos, how visits are counted, and where dawn and dusk come from](../images/web-method.webp)

**Settings → How it works** says where the weather comes from, too.

- The web app's pages load nothing from outside your server: no CDN, web fonts or outside scripts.
- Passwords and sign-ins stay on the server and are never shown again or written to logs.

Every outside service, its terms and exactly what is sent: [Outside services and data
sources](../data-sources.md). The full privacy notes: [Privacy in the README](../../README.md#privacy).
