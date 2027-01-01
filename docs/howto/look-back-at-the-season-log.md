---
title: Look back at what your cameras saw (season log)
summary: Open Season log. It shows the last 14 days, newest first; tap Last 7 days, Last 30 days, Whole season or Custom for other days, or Calendar to pick a month and a day.
keywords: season log, photos by day, last 14 days, last 7 days, last 30 days, whole season, custom, date range, from, to, calendar, month, year, history, day, visits, animals spotted, people marks, people tag, cameras
synonyms: photos between two dates, all season, what came in yesterday, see past days, history, calendar, what did my camera see, last week's deer, daily log, see photos from a day, photos for a date, last month's photos, pick a month
section: Season log and photos
order: 10
image: web-season-log.webp
disclaimers: people
---
1. Open **Season log**. It opens on **Last 14 days**: the
   animals spotted in those days, counted in visits the way the calendar counts them, then each visit newest first,
   under its day. Tap an animal to see only its visits (**All** brings the rest back). **See this day** opens that day on the calendar.
2. For other days, tap one button: **Last 7 days**, **Last 30 days**, **Whole season** (a season runs
   from July 1 to June 30) or **Custom**. With **Custom**, pick **From** and **To**, in an earlier season too: the
   list changes as soon as you pick a date (no Apply button). A long range shows more photos as you scroll.
3. Tap **Calendar** for one month at a time. It opens on this month, marked **This month**. Use **‹** and **›**
   for the month before or after, or pick a **Month** and a **Year** from the two lists. **Back to this month** brings you
   back. A month marked **(none)** has no photos. Months after this one can't be picked.
4. To see one camera only, pick it in **Cameras:** near the top (it starts on **All cameras** or **All
   properties**). **This week** and **Patterns** follow the same pick.
5. **Animals spotted** lists every animal that came that month, most visits first (**More** shows the rest). **All** is
   picked at first. Tap an animal, and everything below it counts that animal only: the calendar's numbers and colors,
   the line above it, and the photos of the day you pick. Your pick stays as you change days, months and
   ranges.
6. Read the calendar: each square is a day, colored by its visits (the number at the bottom right; red = busiest). A
   plain **0** means a camera was on but the animal didn't come. Striped gray means no photos for 3 days or more around
   that day (none came in, or they haven't been added to the server yet). A small walking figure marks a day when
   someone was at a camera (a card pull, a refill, a check). Today's date is in a dark circle.
7. The line above the calendar sums up the month, for example "23 doe visits on 11 of the 24 days a camera was on in
   December 2026".
8. Tap a day. Under the calendar it says **Photos from** that day and shows how long the cameras ran, the weather, the
   moon, sunrise and sunset, the visits by hour, and the photos of that day's visits. The day you picked has a thick outline. With **All**, the line above the
   photos adds up the day: for example "2 deer visits · 1 other animal visit". A buck and a doe that came together are
   one visit, on one photo marked **Buck + Doe**; **Buck** and **Doe** each still count it.
9. Tap a photo to [see it full size](look-at-a-photo-full-size.md).

![The Season log on Last 14 days: the Cameras list, the Last 7 days, Last 14 days, Last 30 days, Whole season, Custom and Calendar buttons, the animals spotted counted in visits, and the newest visits with their photos under each day, with See this day](../images/web-season-range.webp)

![Custom: From and To under the buttons, the days they pick, the animals spotted in them and their photos, newest first](../images/web-season-custom.webp)

![The Season log's calendar: the month and year lists, Back to this month between ‹ and ›, the animals spotted that month with All picked and Deer (All) available, a calendar with one square per day colored by its visits, walking figures on days someone was at a camera, and the color key](../images/web-season-log.webp)

- Before you tap a day, it shows today, or the latest day with photos in that month if today has none. It
  says which (for example "Today is picked to start").
- If the animal you picked didn't come that day, it says so (for example "No doe on this day"), with **All
  animals** right there.
  "No animal photos found" means none came in for that day. The cameras may still have been running.
- A month with no photos says so ("No photos came in this month, or they haven't been added to the server yet") and
  offers buttons to the nearest months that have some.
- No visits in the days picked? It says so, with **Whole season** and **Open the calendar** right there.
- The page doesn't remember the range: it opens on **Last 14 days** each time. The range you pick shows in the
  page's address (for example `?range=30`, or `?range=custom&from=2026-10-01&to=2026-10-31`; `?view=calendar` for
  the calendar), so a bookmark or a link opens it.
- With a keyboard: the arrow keys move between days, Enter opens one, and Page Up or Page Down change the month.

- **Deer (All)** combines deer visits (including buck, doe, fawn and unclassified deer); a visit with multiple deer kinds counts only once in the combined filter. **All** includes other animals as well.

<details>
<summary>More detail</summary>

The walking figures come from people the cameras saw, and from [trips you logged](log-your-trips-to-the-spot.md). A visit
is a run of photos of the same animal no more than 10 minutes apart (the **Visit gap** in
[Settings → Advanced](change-how-photos-are-counted.md)).

One photo is never two visits. A copy of a photo counts once, and a quick burst of photos counts as one animal
even when the model guessed differently on one frame (a deer frame it called a raccoon). A second animal shows as
its own visit only when it's beside the first in the same photo, the model is sure of it, or you
[taught it](teach-it-bucks-and-does.md).

The server can't tell when a camera was switched on: it only knows when photos came in. "Camera likely on" and the
days the cameras were on in the summary count the hours inside stretches with a photo at least every 3 days.

The month you pick lasts while the page is open. Reloading the page goes back to this month.

</details>
