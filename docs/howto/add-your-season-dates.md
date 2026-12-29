---
title: Add your season dates
summary: Settings → Location & time: optionally pick the day deer season opens and click Save. Each property's rut date is set on the property itself; the Peak of the rut here is only a fallback. The forecast uses them only if its check against your photos finds they help.
keywords: season opener, opening day, rut, peak rut, pre-rut, post-rut, season dates, buck odds
synonyms: when is the rut, add the rut, opening day, season start, rut dates, better buck forecast
section: Location, weather and animals
order: 15
image: settings-location-time.webp
disclaimers: regs, forecast-limits
---
1. Open **Settings → Location & time** and go to **Season dates (optional)**.
2. **Deer season opens**: pick the month, then the day.
3. **Peak of the rut** is only a fallback. Every property has its own rut date, filled in from its
   location ([fine-tune the rut date](fine-tune-the-rut-date.md)), and this one is used only for a property that
   has none. Most people leave it **Not set**.
4. Tap **Save** at the bottom of the page. It says "Saved. The forecast updates shortly."

![The Location & time page: where your cameras are, Weather, and Season dates (optional) with Deer season opens and Peak of the rut, both Not set, above the Save button](../images/settings-location-time.webp)

- The dates repeat every year: only the month and day count.
- As soon as you save a date, the server builds the forecast again and checks it against your own photos, with and
  without the dates (seconds on a small server, a few minutes on a big one, even while new photos are still being
  read). It uses them only if the forecast comes out clearly better. A date that doesn't fit your photos is simply
  not used.
- To stop using a date, pick **Not set** as its month and tap **Save**.
- The dates only shape the odds. They don't tell you when you may hunt: **check your state's regulations**.

<details>
<summary>More detail</summary>

Around the rut peak the forecast tells three stretches apart: pre-rut (3 to 1 weeks before), peak rut (a week either
side) and post-rut (1 to 3 weeks after). After the opener: the opening days, the first two weeks and the rest of the
season. Hunting pressure and the rut change when deer move, bucks most of all. The formulas are in
[how the forecast's odds are worked out](../forecast-math.md#what-the-model-knows-about-each-hour). The same settings
are `SEASON_OPENER` and `RUT_PEAK` in `.env`.

</details>
