# How the forecast's odds are worked out

Every number the forecast shows, from your photos to "28%" and "2 times better than usual": what goes in, every
formula, a worked example with made-up numbers, what the model assumes, and how well it does. Back to the
[README](../README.md). For how to read the screens, see the [user guide](user-guide.md).

> **A rough guide, not a promise.** The odds are statistical estimates from your own photos and model weather.
> They help you pick when to sit. They don't promise that anything will show up, and they aren't legal advice.
> Shooting hours shown are approximate (sunrise − 30 min to sunset + 30 min): **check your state's regulations**
> for shooting hours, baiting, trail cameras and seasons. See [the disclaimers](disclaimers.md).

The code is in `src/chforecast/fcmodel.py` (the model's pieces), `src/chforecast/forecast.py` (the coming week),
`src/chforecast/selfcheck.py` (the self-check against your photos), `src/chforecast/odds.py` (the odds by time of day), `src/chforecast/astro.py` (sun, shooting light),
`src/chforecast/pipeline.py` (photos to sightings and visits) and `src/chforecast/webapp/app.js` and `plain.js` (the
words and colors). The CheapHunter app uses the same formulas (`src/lib/forecastServer.ts`, `plainWords.ts`).

## Contents

1. [The short version](#the-short-version)
2. [From photos to visits](#from-photos-to-visits)
3. [Which hours count: camera-on time](#which-hours-count-camera-on-time)
4. [What the model knows about each hour](#what-the-model-knows-about-each-hour)
5. [The model](#the-model)
6. [From the model to the screens](#from-the-model-to-the-screens)
7. [The odds by time of day](#the-odds-by-time-of-day), and [the chance for a day](#the-chance-for-a-day)
8. [A worked example](#a-worked-example)
9. [What it assumes, and its limits](#what-it-assumes-and-its-limits)
10. [The self-check: when a percentage is shown](#the-self-check-when-a-percentage-is-shown)
11. [How well it does](#how-well-it-does)
12. [Research behind the choices](#research-behind-the-choices)

## The short version

In plain words:

1. Your photos become **visits**: a run of photos of the same kind of animal, no more than 10 minutes apart
   (`VISIT_GAP_MINUTES`), at one property.
2. Every hour a property's cameras were running becomes one row: **did a visit start in this hour, yes or no?**
3. Each row gets its facts: the 2-hour block of the clock, the light (dawn, day, dusk, night), how long since people were at the spot, the property, and whatever else the self-check found helps on your own photos: the hours from sunrise and
   sunset, each weather measure, the moon, the time of year, the rut, the feeder, or which camera ran and where it was aimed.
4. A **logistic regression** learns how much each fact raises or lowers the chance of a yes. Recent weeks count more
   than old ones (a 4-week half-life, or 2 weeks where that did better).
5. For each hour of the coming week it plugs in the forecast weather and sun times. In shooting light it assumes
   **you're there for the sit** (people at the spot under 12 hours).
6. The chances are **calibrated**: a fit on how the model's past forecasts turned out moves them to match what
   happened ("it said 30%, it happened 20%" pulls 30% down).
7. A **best sit** is the best 2 hours in shooting light. Its chance is "at least one visit in either hour", with the
   two hours linked (a visit in the first makes one in the second less of a separate chance).
8. **"2 times better than usual"** compares a sit with what a usual 2 hours in shooting light really had.
9. A **self-check** runs once a day: it replays the past weeks as if each were the coming week and scores the
   forecast against what your cameras saw. Percentages are shown only for animals where they came out close to what
   happened. Elsewhere the server sends no percentage (`p: null`) and the screens say why: "More weeks needed",
   or "Not reliable yet" when the check found them off.
10. The **odds by time of day** are separate and simpler: on how many of the last 3 weeks' days an animal came in the
    first 2 hours of shooting light, in the last 2, and in between. A plain count; it doesn't wait for the self-check.
    **These counts are what the screens show now.** The best sits and percentages above are still in the API, for older
    apps, and put the days in their rough **Best first** order.
11. The **chance for a day** is one more small model: how likely at least one visit is on one of the coming days, from the days
    your cameras watched, with recent ones counting more. It's checked day by day against what happened.
12. **Hour by hour** is the chance of at least one on camera in each hour, always with a range and what's usual for that hour. It comes from the model only
    where that did clearly better on past weeks; else from how often that hour had one lately.

## From photos to visits

1. **Animals in a photo.** MegaDetector finds boxes (animal, person, vehicle). An animal box counts if the detector's
   confidence is at least `MIN_ANIMAL_CONF` (0.6 by default). The species classifier labels it (buck, doe, turkey...).
   If the classifier says "none" (not an animal) but the detector is very sure (0.8 or more) and the classifier isn't
   (P(none) < 0.5), the box takes the classifier's runner-up label. Boxes flagged as a repeat detection (the same
   stump every night) don't count, and neither do boxes of a thing you said is no animal: those you cleared, and in
   later photos those on the same spot that look the same beyond doubt (a stump, a salt block).
2. **Your fixes win.** A box you labeled ("Wrong animal?" or Teach) counts as your label, whatever the model, the
   threshold or the repeat filter says. A box you called a person, a vehicle or "not a separate animal" doesn't count
   as an animal; one you called a person counts as people at the spot.
3. **One animal counted once.** Two boxes over the same animal count once (the higher label × box score keeps its
   label).
4. **Bursts.** Photos on one camera no more than 60 s apart are one burst. A species the model saw in only some
   frames of a burst, never beside the main species, and with low confidence (below 0.75) is counted as the main
   species.
5. **Visits.** For each animal group (any deer, doe, buck, fawn, turkey...), the sighting times at one property,
   sorted, are split wherever two are more than 10 minutes apart. Each run is one visit; its start is its first
   photo. Cameras at the same property share visits; two properties never do.
   A deer that walks from one camera to the next is still one visit: a photo at **another** camera joins it when it comes within the 10 minutes plus the time to
   walk there (the distance on the map at 0.5 m a second, or 5 minutes when a camera isn't on it), 30 minutes at most.
6. **Cameras that watch the same spot.** Cameras looking at the same ground are one **view group**
   (`src/chforecast/views.py`). Every property keeps its own visits and its own forecast, from its own cameras,
   whatever the groups. When a group's cameras are on different properties, one of those properties is the group's
   **home** (the one whose selected cameras in the group took the most photos; the lower property id on a tie). In a
   view with both, a visit at another property is a **copy** when every camera in it is in such a group and the
   home has a visit within the 10-minute gap with a camera of the same group: the view's combined counts (the
   Season log, visits a day, the forecast's visit totals) leave copies out, so one deer past two cameras counts
   once. A view of one property alone is never changed.

**Which cameras watch the same spot.** A camera with a location and a facing sees a cone on the ground: its field of
view wide (50° when not set), centered on its facing, `range_m` long (30 m when not set: a trail camera's trigger
and flash). For cameras a and b, with A(c) the cone's ground:

```
overlap(a, b) = area(A(a) ∩ A(b)) / min(area(A(a)), area(A(b)))      estimated on an even grid over the smaller cone
same spot     if overlap(a, b) ≥ 0.2  (MIN_OVERLAP)
```

Groups are the connected sets of that relation (a and c are grouped through b). The owner's **Same spot as** always
wins: a camera set by hand is never grouped from the map; "no other camera" keeps it alone, and "the same spot as"
another camera puts it with that camera and whatever that one was grouped with.

Formally, with sighting times t₁ ≤ t₂ ≤ … for one group at one property and gap g = 10 min:

```
visit starts = { t_i : i = 1, or t_i − t_(i−1) > g }
```

**People at the spot** ("trips"): photos with a person box at confidence 0.5 or more, or a box you marked as a person.
Person photos less than 1 hour after the previous person photo are the same trip. Trips you log yourself (card pulls,
refills, checks) are added.

## Which hours count: camera-on time

A camera can't see visits while it's off, full or dead, so the model learns only from hours a camera was **running**.
For one camera with photo times sorted, a clock hour h counts as running if:

```
(the last photo before h and the next photo at or after h are at most 72 h apart)
OR the next photo is less than 1 hour after h
```

A longer silence is unknown from end to end: none of its hours count, neither as watched nor as "no visit".

A camera you logged as **stopped** (a dead battery) or **taken down** counts as off from that time to its next photo, or to when you logged it running again,
however short that was. Another camera at the property still counts for those hours: the ground was watched. **Cameras and accuracy** shows each
camera's hours (`src/chforecast/coverage.py`), from the same calculation the forecast learns from.

A property's running hours are the union of its cameras' running hours. Cameras in one view group count as one
camera: the spot was running in an hour if any of them was (the union of their hours), and it adds one, not one per
camera, to the cameras running that hour. An hour at a property run only by cameras of groups whose home is
another property, while the home's cameras of those groups ran too, is a copied hour: the property's own rows keep
it, and the view's combined running hours (`fit_hours`) count it once. Each running hour of each property is one
row. The row's answer is:

```
y(h) = 1 if at least one visit of the group started in clock hour h at that property, else 0
```

## What the model knows about each hour

Each fact is a category. Each category is a 0/1 column (one-hot encoding).

| Fact | Categories | How it's worked out |
|---|---|---|
| Time block | 00, 02, 04 ... 22 (12 blocks) | The hour of the clock, in 2-hour blocks: block = 2 × ⌊hour / 2⌋ |
| Light | Dawn, Day, Dusk, Night | At the middle of the hour (h + 30 min): Dawn if within 1 h of sunrise, Dusk if within 1 h of sunset, else Day or Night. Sun times: the NOAA approximation for the property's location. Without a location: Night outside 06:00–18:00 |
| Temperature (optional) | below 30°F, 30s, 40s, 50s, 60s, 70s, 80°F+ | Open-Meteo hourly air temperature at the property's point (rounded to 0.1°). For past hours, recorded weather; for the coming week, the forecast. With no weather stored for an hour (no location, weather off, a failed fetch) the temperature is unknown, the same for every such hour. The camera's own temperature stamp is never used: a camera reads it only when it takes a photo, so "temperature known" would mean "something walked by this hour" and give the model the answer |
| Moon position (optional) | overhead, underfoot, rising or setting, in between | At the middle of the hour, from the moon's orbit (its main terms, within a few minutes) and the property's location: overhead or underfoot within about an hour of its highest or lowest point, rising or setting within 45 minutes. Without a location: unknown |
| Moon phase (optional) | new, waxing, full, waning | From the date. Only for an animal where the self-check finds it helps |
| Since people | under 12 h, 12–48 h, 2–5 days, 5+ days | Hours from the start of the last trip (people seen or logged) that began **before this hour started**, to the start of the hour. A person later in the same hour doesn't count for it: the forecast can't know that at the start of the hour, and counting it made a person who came after the deer look like the cause |
| Property | one per property | Only with more than one property in the selection: each property's own baseline (a busy spot and a quiet one no longer share one) |
| Rut (optional) | pre-rut (21 to 8 days before the peak), peak rut (7 before to 7 after), post-rut (8 to 21 after), not rut | Days from the nearest peak of the rut: the property's own date (`rut_peak`), else the server-wide "Peak of the rut" in Settings. The property's date is the **peak of breeding** (conception): the typical one for its state or province from the table built into the server ([sources](data-sources.md#rut-dates-built-into-the-server)), or the owner's own. Where a state's rut spans months (the Deep South, Texas) or the property has no location, there is no typical date and the owner enters one. A property with neither date gets no rut stretch, and the forecast's notes say so, naming the screen that sets it. Only if the self-check finds it helps |
| Hours from sunrise and sunset (optional) | 9 knots around each, an hour apart | At the middle of the hour, from the nearer of the two. No steps: 20 minutes after sunrise is ⅔ "sunrise" and ⅓ "an hour after". It moves with the season; the clock hour doesn't |
| Wind, rain, clouds, air pressure, pressure rising or falling, warmer or colder than the week before (each optional, each by itself) | 3 to 5 bands each | Open-Meteo's hour at the property's point; the pressure change is over 6 hours |
| Time of year (optional) | 18 knots around the year | No steps, and the last knot runs into the first, so January 1 is like December 31 |
| The rut, day by day (optional) | 7 knots, 2 weeks apart around the peak, and day or night within 10 days of it | Needs the peak of the rut, like the stretches above |
| People visits in the last 7 days (optional) | none, 1–2, 3+ | A trip or a person on camera. For the coming week: those known now |
| Feeder (optional) | on, feeding in this hour or the one before, its first 2 weeks | From the log of its settings, so hours before it was there count as without one |
| Each camera, and where it was aimed (optional) | one per camera and per move | Cameras see more or less than one another, and a moved one sees something else: its hours from before the move are another camera's to the model |
| Season opener (optional) | opening days (days 0–2), first two weeks (3–14), later season (15–89), before the opener (the rest of the year) | Days since the last "Deer season opens" date you entered. Same rule |

**"Since people" for the coming week.** The forecast can't know when you'll go in, so it counts **your sit itself**:
every shooting-light hour of the coming week gets "under 12 h", because you're there. Hours outside shooting light count
on from the last trip known, as if nobody goes there meanwhile. With an automatic feeder in, those hours from its start
date use the average of the three "fed" buckets (under 5 days). To match, the model learns from the past shooting-light
hours the same way when it works out "usual" and the self-check's scores (`fcmodel.future_since`).

**Optional facts have to earn their place** ([how](#one-factor-at-a-time)): each is tried by itself on your own past weeks, and left out unless it made the
forecast better. Not used at all: how many cameras were running (1, 2, 3+; slightly worse on a real season) and the day of the week. The weather, moon and sun
times shown beside a sit are for you to read; they change the odds only where the check found they help.

## The model

One model per animal group, fitted on every running hour of every property in the camera selection: an
**L2-regularized, recency-weighted logistic regression** (the objective of scikit-learn's `LogisticRegression(C=0.5)`
with sample weights).

In plain words: every category gets a weight. Add up the weights of the hour's categories and an intercept, then
squash the sum into a chance between 0 and 1.

```
z(h)  = b₀ + Σ_j w_j · x_j(h)            x_j(h) = 1 if hour h is in category j, else 0
p(h)  = 1 / (1 + e^(−z(h)))              the chance a visit starts in hour h
```

The weights minimize the weighted log loss plus a penalty that pulls them toward 0 (the intercept isn't penalized).
Each row's weight halves every 28 days back from the newest hour, so this season's pattern counts more than last
month's:

```
ω(h)      = 0.5 ^ (age of h in days / 28)
minimize  Σ_rows −ω·[ y·ln p + (1 − y)·ln(1 − p) ]  +  (1 / (2C)) · Σ_j w_j²      C = 0.5
```

It's solved with Newton's method (up to 50 steps, stopping when no weight moves more than 10⁻⁸). A step that would make the fit worse is halved until it doesn't (a rare animal's calibration, starting far off, used to overshoot and never come back); an ordinary fit never needs it. The half-life and C
were picked by the backtest (half-life tried: none, 14, 21, 28, 42, 56 days; C tried: 0.1, 0.2, 0.5, 1.0).

**Calibration (Platt scaling).** A logistic regression fitted on few, bunched-up visits is often over-sure: on the
real season, hours it put at 30–50% had a deer visit about 15% of the time. So the self-check keeps a 2-number fix,
fitted on its out-of-sample forecasts (what the model, trained only on earlier weeks, said for each later week) and
what happened:

```
p_cal(h) = 1 / (1 + e^−(a + b · logit p(h)))        logit p = ln(p / (1 − p))
```

b < 1 pulls the chances toward the middle (an over-sure model), b > 1 spreads them, a moves them all up or down. On
the real season b was about 0.3–0.4 (very over-sure); on the demo data about 1.2. Every chance below is p_cal; without
a self-check yet, a = 0 and b = 1 (no change).

- **No forecast** for a group with fewer than 12 visit hours (`MIN_VISITS`), or one with a visit in every running
  hour.
- **Several properties:** one model for the selection, so the weights and the intercept are shared. Each property
  then gets its own hourly odds from its own weather, sun times and feeder.

## From the model to the screens

**Hourly chance (the week grid).** For each future hour h with forecast weather, p_cal(h) as above. Where the
self-check found the percentages reliable, the grid shows it as a whole percent, capped to 1–99%, on the good hours
(orange and red) in shooting light:

```
shown % = min(99, max(1, round(100 · p_cal(h))))
```

**"Usual".** How often a past running hour in shooting light really had a visit start, recent weeks weighted as in the
fit. A usual sit is the same for the 2-hour sits starting on an even hour (6–8, 8–10 ...), both hours in shooting light:

```
u  = Σ ω(h)·y(h) / Σ ω(h)                    over past running hours h in shooting light
u₂ = Σ ω(h)·max(y(h), y(h+1)) / Σ ω(h)       over past even-hour sits h, h+1 in shooting light
```

(Older servers used the model's own average chance, which made "times better" read too high on the best sits.)

Shooting light: the middle of the hour is between sunrise − 30 min and sunset + 30 min. That's a common rule, not
your state's: check your state's regulations.

**An hour's color and words.** With β the self-check's shrink (below; 1 = none):

```
r(h) = (p_cal(h) / u) ^ β
```

Colors and bands q (the API sends both `ratio` and `q`, so the web app and the CheapHunter app read the same):

| q | Color | r | Lead word | `heat` (older apps) |
|---|---|---|---|---|
| 1 | dark blue | below 0.6 | Slow | cold |
| 2 | light blue | 0.6 to 0.87 | Slow | cold |
| 3 | gray | 0.87 to 1.15 | (none) | usual |
| 4 | orange | 1.15 to 2 | Good time | warm |
| 5 | red | 2 and up | Best time | hot |

(Older servers sent a `heat` with its own cut points, cold < 0.67, usual < 1.5, warm < 2.5, so the app could call an
hour "Best time" that the web called "Good time". Now `heat` follows the web's cut points.)

**A best sit (2 hours).** The chance of at least one visit in either hour. Visits come in runs: with no visit in the
first hour, the second is less likely than its own chance says (the animals that came at 7 also explain some of 8). So
the second hour is scaled by k, learned from your photos:

```
k      = P(visit in hour 2 | none in hour 1) / P(visit in hour 2)     over past back-to-back shooting-light hours
         clamped to 0.5 – 1.5
P(sit) = 1 − (1 − p₁) · (1 − min(1, k · p₂))
```

k = 1 is the old "independent hours" formula. On the real season k was about 0.72–0.80, and the sit scores improved
for every animal; on the demo data k is about 0.93–1.02 (its made-up visits don't come in runs).

The best sits are the highest P(sit) among 2-hour windows in shooting light that haven't started, with no two
sharing an hour (top 3 on the cards, top 5 in the API). Where a sit's percentage is shown, it's P(sit) (`p` and `pct`
in the API).

**"Times better than usual"** compares a sit with a usual 2 hours in shooting light, shrunk by β:

```
r = (P(sit) / u₂) ^ β
```

**The shrink β.** The sits a model rates far above usual are the ones most likely to be overrated (regression to the
mean). The self-check bins its out-of-sample sits by r (below 0.6, 0.6–0.87, 1.15–1.75, 1.75–2.5, 2.5 and up; bins of
at least 20 sits), and fits β so that r^β matches the seen ratio (the bin's visit rate over every sit's), in log terms,
weighted by the bins' sizes:

```
β = Σ n_b · ln r_b · ln s_b / Σ n_b · (ln r_b)²       clamped to 0.7 – 1
```

On the real season β was 0.81 for any deer (a sit said to be 2.1 times usual had been 1.4 times), 0.7 for bucks and
1 for does; on the demo data 1 (no shrink) for deer.

| r | Words |
|---|---|
| 1.75 and up | "N times better than usual", N = round(r) |
| 1.15 to 1.75 | better than usual |
| 0.87 to 1.15 | about usual |
| 0.6 to 0.87 | a bit worse than usual |
| 0.35 to 0.6 | about half as good as usual |
| below 0.35 | much worse than usual |

**A day's word (the grid's Day column).** The day's expected visit starts against usual hours:

```
r_day = (Σ p_cal(h) / (u · n)) ^ β      over the day's n shooting-light hours
```

**No percentage yet.** For an animal whose percentages the self-check hasn't found reliable (below), the API sends
`p: null` and `pct: null` for its hours and best sits, with `show_pct: false` and a `pct_note`. `ratio` and `q` are
still sent, so the sits are still ranked and the grid still colored; the screens say why instead of a number
(`pct_reason`: "Location needed", "Checking…", "More weeks needed" or "Not reliable yet"). "Location needed"
comes first: with no location (none of the property's own, no default in Location & time, no camera spot to fall
back on) light falls back to a fixed 6 am to 6 pm and there's no weather, so the check never shows a percentage for it, whatever its scores (and the forecast shows none while a location is missing, even with an older check stored). The check runs
again at once when a location, the time zone, the visit gap, a camera's property or a view group changes, and at its
next look when its stored setup (a hash, `setup`) no longer matches. (Older CheapHunter apps skip hours and sits without a number, so they show the forecast for those animals
again once the self-check passes.) Where a number is needed for drawing, the web app works it back from the ratio:
p = u · r^(1/β).

**What moves the odds (Patterns).** For each fact, the categories seen for at least 24 running hours, at least 2 of
them. With w_v the weight of category v and m the mean weight of those categories:

```
x_v = e^(w_v − m)            shown as words (the table above) and (x_v − 1) to the nearest 10%
```

x_v is an odds ratio against the fact's average category. For small chances it's close to "times as likely".

**Visits a day.** Season: all visits over the calendar days with a camera running. Last 2 weeks: the same over the
last 14 such days.

## The odds by time of day

"Mornings 40%: deer came on 6 of the 15 days a camera ran." The % is a plain count, so you can check it against your own
photos. It doesn't use the hourly model or the self-check, and it waits for nothing: every camera's newest photos
count at once, also while an SD card is still out there.

**The hours** are the same for everyone: the **morning** is the first 2 hours of shooting light, the **evening** the last 2
(sunrise − 30 min, sunset + 30 min: approximate, as everywhere, so check your state's regulations), and **midday** is
all the time between. Midday is far longer than 2 hours, so its % isn't compared with the other two. The server doesn't look for
the best-looking 2 hours: with many to pick from, the best one looks better than it is. When an animal often came in
the hour just before or after, the sentence under the % says so.

**The count.** For each part of the day, over the 3 weeks (21 days) up to the newest photo:

```
days = days a camera ran through all of those hours
hits = the ones among them on which a visit started in those hours
%    = hits / days
```

A day no camera ran is no day, not a "no deer" day. With fewer than 7 days it counts 8 weeks and says so; with fewer than 7
in those too, or when the newest photo is more than 28 days old, there's no % and a plain reason. With several cameras a
visit at any of them counts, so a new camera on a second trail can raise the %.

The chart by the hour counts the same days, hour by hour.

**The trend** sets that count against the 3 weeks before it, with Fisher's exact test: "up" or "down" only when chance alone
would part the two so far less than 1 time in 20. When the camera that ran most of one stretch ran less than two
thirds of the other, it says that the cameras changed. "Mornings are clearly better" uses the same test.

**The range** (for the opened row) says how far luck alone can move a count of so few days: the 10% and 90% points of

```
Beta(hits + 0.5, days − hits + 0.5)
```

It isn't a forecast of the coming week. Deer change their habits, and no count of past days sees that coming: on one real
season evenings went from 15 of 21 days to 1 of 15 after the rut. A low count means "hardly any lately", not "it won't
happen".

**Why 3 weeks.** Two weeks swing by 10 points or more on one visit when a camera was down for a few days; six weeks
still show a busy stretch long after it ended.

**The coming days** carry their light and weather, and a `rank` for the "Best first" order: the days sorted by the hourly
model's chance for each day's best 2 hours in shooting light, the same score the [best sits](#from-the-model-to-the-screens)
use, and those 2 hours (`best`), cut to the day's shooting light. It's a rough guess. On that season, before the moon was in, days rated best were no better than the rest of their week, so no day gets a %, and
the list starts in date order.

### The chance for a day

"60%, likely 48 to 71%" for a deer in shooting light on one of the coming days. It is **not** the hourly chances multiplied together: visits come in
runs, so treating the hours as separate says far too much. It's its own model (`src/chforecast/daily.py`):

- A day counts only when a camera ran through **all** its hours of that kind (shooting light, or all 24). At least 14 such days are needed.
- The chance is the share of those days with a visit. A day 14 days ago counts half of today's; the whole season's share counts as 3 more days, so a
  few odd days can't make it 0 or 100%.
- The range is how far luck alone moves a share resting on so few days, 8 times out of 10.
- **The check:** every day after the first 21 is predicted from the days before it only. Where the plain season share did better (Brier score) over at least 14
  such days, the season share is what's shown. The API sends both scores.

On the screens the count ("Seen: 10 of the last 21 days a camera ran") and the forecast ("Chance: 56%") are always two separate things.

## A worked example

Made-up numbers. The model learned an intercept b₀ = −2.6 and these weights: block 06 +0.9, Dawn +0.5, Day 0.0,
30s +0.2, under 12 h since people +0.1. The self-check found a = −0.3, b = 0.7, β = 0.9, k = 0.8. Usual: u = 12%,
u₂ = 20%.

Saturday, 6–7 AM: 34°F, dawn, and you're there (under 12 h since people).

```
z₁     = −2.6 + 0.9 + 0.5 + 0.2 + 0.1 = −0.9
p₁     = 1 / (1 + e^0.9) = 0.289                         the model's own chance
p_cal₁ = 1 / (1 + e^−(−0.3 + 0.7 · (−0.9))) = 1 / (1 + e^0.93) = 0.283      the grid shows 28%
r      = (0.283 / 0.12) ^ 0.9 = 2.36 ^ 0.9 = 2.16        red: "Best time"
```

(logit p₁ is z₁ itself: −0.9.)

7–8 AM: the same, but in daylight.

```
z₂     = −2.6 + 0.9 + 0.0 + 0.2 + 0.1 = −1.4
p_cal₂ = 1 / (1 + e^−(−0.3 + 0.7 · (−1.4))) = 1 / (1 + e^1.28) = 0.218      22%
```

The sit, 6–8 AM:

```
P(sit) = 1 − (1 − 0.283)(1 − 0.8 · 0.218) = 1 − 0.717 · 0.826 = 0.408      41%
r      = (0.408 / 0.20) ^ 0.9 = 2.04 ^ 0.9 = 1.90         "2 times better than usual"
```

With independent hours (k = 1) it would have said 44%, and without the shrink 2.04 times.

Patterns: if the temperature weights were below 30°F +0.3, 30s +0.2, 40s 0.0, 50s −0.2, 60s −0.3 (mean 0), the 30s
chip reads x = e^0.2 = 1.22: "When it's in the 30s: better than usual (+20%)". (Patterns shows the model's own
weights, before calibration.)

## What it assumes, and its limits

- **It only knows what the cameras saw.** A visit is "a camera took a photo", not "a deer was within range of your
  stand". Cameras miss animals (trigger delay, range, the angle, night range), and a camera's view is a few yards.
- **More cameras, more visits.** Rows are property-hours. An hour with two cameras running has more chances of a
  photo than one with one camera. A camera-count fact was tried and made it worse, so it isn't used. Two cameras on
  the same spot don't double it: a view group counts as one camera (set the locations and facings, or **Same spot
  as**). The groups need a location and facing for each camera; without them, cameras on different properties that
  see the same deer are counted twice.
- **The season moves.** Recent weeks count more (the 28-day half-life), so the model follows the season, but it
  only learns a change after the cameras see it. The rut and opener facts help only if you enter the dates, and only
  if the self-check finds they do: on the real season, a rut peak of Nov 1 or Nov 10 helped deer a lot (skill +3.3%
  to +6.4%), while Nov 20 or Dec 1 made it worse. A wrong date is dropped by the self-check, not used. With one
  season of photos the rut fact helps only a little: the model can't know how big the burst will be before it has
  seen one, so it still misses the rut week and the quiet weeks after it. A second season gives it a past rut to
  learn from.
- **Your sit counts as people at the spot.** In shooting light the coming week assumes you're there. Where people
  mostly come to fill a feeder, "under 12 h since people" can look like a good thing (the deer come for the fresh
  feed, not the person); the model learns whatever your photos show.
- **The percentages need history.** Calibration and the self-check need at least 300 checked hours, 30 visit hours and
  2 checked weeks before they're used, and the percentages are shown only after they've come close to what happened
  on at least 2 weeks. Until then you get the comparison words only.
- **Photos that come in late.** A camera whose photos stop more than 72 h before the property's last photo, but less
  than 120 days (`PENDING_DAYS`, about a season), and that took at least half the property's photos in its last 4
  weeks (`MAIN_SHARE`: the busy camera, not a sparse motion-only one that goes quiet), is taken to be waiting (most
  often an SD card that hasn't been pulled yet). The forecast says so in plain words (`fit_note`, also in its notes: "Checked through Dec 12, when one camera's
  photos stop. Newer photos from 1 camera count after its next card pull.") and in
  fields: `fit_through` (the cutoff; `data_as_of` stays the newest photo), `fit_hours_left_out` and
  `cameras_left_out`; the self-check stores the latest hour it scored (`checked_through`) and the hours it left
  out. A camera whose photos all come after the cutoff counts for nothing until the card is pulled. The
  property's hours after its last photo would look watched by the other cameras only, with its visits still on the
  card, so they're left out of the fit (weight 0) and the self-check until its photos arrive. Silent for longer, it
  counts as taken down. A motion-only camera counts the quiet hours between two photos up to 72 h apart as watched
  with no visit, and nothing after its last photo. When photos come in that were taken before the check's newest
  photo (a card pulled late), the check runs again as soon as they're processed, not the next day.
  A property's peak of the rut is part of the setup the check remembers: when it changes (you fine-tune it, a
  property moves to another state, or an upgrade fills in the typical date), the check runs again at once.
  The check keeps how many photos it saw, so this works for photos that keep an older row too (queued before the
  check and processed after it, queued again, or brought in by a merge), and its newest row, so a late card is
  still seen after photos it had counted went away (a duplicate found, a camera reset). So does a batch of new photos at least as
  big as what it checked (and 200 or more, `GROW_MIN`): a new server's
  first check runs on no photos at all, and its first import would otherwise wait a day with every card saying
  "More weeks needed". Until it has run, animals without a percentage say "Checking…"; a percentage the last check
  found reliable stays. A whole recount (the minimum animal confidence, the repeat filter, a merge, Recount) or new
  labels (which animals live there, a new species model) run it again too, once the counts are done. The day is
  counted in UTC (`checked_utc`), so the server's time zone setting and the
  container's own clock zone can't make it run early or at every look, and a clock change doesn't stretch or
  shrink it. A check stored before `checked_utc` existed has only `checked_at` (the wall clock in the time zone
  picked in Settings): it's read in that zone, not the container's.
- **Forecast weather is a forecast.** The model learned from recorded weather and is applied to forecast weather.
  The point is rounded to about 10 km.
- **A newer camera never ends the wait by itself.** The wait above is for a card that will come in, and only
  the owner knows when it won't. A common setup is an SD-card camera plus a cellular camera put up after the
  card's last photo: the card is still out there, so however busy the newer camera is and however long it has
  run, the wait stays (an earlier version guessed "clearly replaced" from a busy newer camera; that guess is
  gone). Three things end it: the card's photos come in; the owner logs a visit **Took the camera down** for that
  camera (`kind: removed`), at or after its last photo (or up to 72 h before), or deletes the camera; or 120 days
  pass (`PENDING_DAYS`). So that a camera that really is gone isn't a silent 120-day wait, the forecast says what
  to do beside the cutoff (`fit_hint`: "Took that camera down? Log it and the check catches up.", with the
  way to the visit log; the owner only, never a share key). A taken-down visit dated after now (a typo'd year)
  is refused when it's entered and never believed if it's stored anyway. Photos the camera takes later count as
  usual, and it's waited for again. For a camera logged as taken down nothing is held back and no note speaks of
  a next card pull: the notes say what's true ("One camera’s photos stop on Nov 20, and it was logged as taken
  down: no card pull is waited for, and the forecast learns from the cameras running since."). No camera is
  named. A camera moved to another property, or removed with its photos, holds nothing.
- **A weather fetch that fails is tried again in 10 minutes** (`WEATHER_RETRY`), not at the next hourly rebuild,
  and an answer without usable hours counts as a failed fetch: lists that don't line up, a time that isn't a plain
  local time (words, a number, an offset, the same hour twice) or a word where a number belongs. Nothing from
  such an answer is stored, and a stored row like that (an older server's, a hand edit) is skipped when read. Until it works the forecast says so ("No weather
  forecast available, so no odds for the coming week: the server couldn’t fetch it and tries again by itself."),
  also with several properties (named when it isn't all of them). A time zone change drops the stored weather
  (its hours were in the old zone's local time) and fetches it again at once.
- **A stored visit time that isn't a time** (a hand edit, an odd restore) is skipped: it never stops the forecast,
  the self-check or the season log.
- **Clock time.** The time block is clock time, which moves against sunrise at the daylight-saving change; the light
  fact follows the sun.
- **Small samples.** It forecasts from about 12 visit hours, and categories seen for less than a day are noise. Trust
  "better than usual" more than the exact percentage.
- **"Any animal"** mixes animals with very different habits, so its percentages often don't pass the self-check.

## The self-check: when a percentage is shown

Once a day (and soon after you change the season dates), at low priority, the server checks its own forecast against
your photos (`selfcheck.py`). It waits while photos are being processed. The **first** check (a new server, or the
first start after an upgrade that changed the check, its `MODEL_VERSION`, now 9) starts 15 seconds after the server does and doesn't wait: on a year of photos from 40
cameras at 3 properties (85,600 photos) it took about 33 seconds. Until it's done, the forecast has no percentages
(the note says "Checking the forecast against your photos… (about N min)"), and a forecast stored by an older version
is sent without its old, uncalibrated percentages.

**When it runs, and what it waits for.** Its loop looks every 10 minutes, and at once whenever the forecast is built
again (new photos, a setting, a logged visit). A check that's due because of a setup change (a location, the time
zone, the visit gap, a season date, a camera moved or logged as taken down; the stored check keeps a hash of them)
runs at once, whatever is queued, also after a restart. One that's due because of photos (a late card, a batch as
big as what it checked, the daily one) waits while photos are still being read, so a card is checked once and not
after every photo, but only while the queue is getting shorter and for 10 minutes at most (`QUEUE_WAIT_S`); while
photos stay queued, checks are at least 10 minutes apart. Photos that never leave the queue (no detection models,
a storage that's away) hold it for one 20-second look. The forecast's note says which: "Checking… (about 1 min)",
or "Checking the forecast against your photos once 34 photos still being read are in (within about 11 min)". After
a restart, a check that's already due starts 15 seconds in; otherwise the loop first looks after 2 minutes, or at
once for a setup change.

1. **Replay.** For each animal it walks the stored history week by week (rolling origin): train on everything before
   a date (at least 28 days), forecast the next 7 days the way the real forecast would (your sit counts in shooting
   light, the feeder as on the coming week), then move on a week. Up to 26 weeks back.
2. **Pick the model**: how fast old weeks fade, whether the simple version does as well, then [one factor at a time](#one-factor-at-a-time). A challenger
   is taken only if its Brier score is at least 0.5% lower and its log loss is no higher.
3. **Calibrate.** The Platt fix (a, b) is fitted on all the replayed weeks' forecasts, with its slope b pulled
   toward 1 (L2 strength 25 on b − 1, "shrunk"; the same in the replay), so a few odd weeks can't stretch or squash
   every percentage. It needs at least 300
   checked hours, 30 visit hours and 2 weeks. During the replay each week's forecasts are calibrated with a fit on the
   earlier weeks only, so the scores below are honest.
4. **The gate.** A percentage is shown for an animal only if all of these hold:
   - the calibration exists (step 3);
   - on at least 2 replayed weeks with a calibration from earlier weeks only, in shooting light, the hourly
     percentages were within 6 points of what happened on average (ECE ≤ 0.06) and the 2-hour sits' within 8 points
     (ECE ≤ 0.08), or within the chance bound if that is higher: the error a forecast that is exactly right would
     still get by chance on that few hours or sits (the 95th percentile of 400 draws of outcomes from its own
     percentages, a fixed seed). On one season's few hundred sits that bound is 7-12 points; on a long history it
     falls below 8 and the fixed limits apply;
   - with the final calibration, the same holds over every replayed week;
   - the forecast beat a flat rate (Brier skill above 0);
   - the property has a location to use (its own, the default, or its cameras' spots). A property without one
     is left out of the check, so it doesn't take the percentages away from the others: the check scores the
     located properties together (`checked_props`), a selection of exactly those shows the %, and a selection
     with the other one says which property needs a location ("No location for Back forty: ...");
   - each of the latest 2 checked weeks came close on its own: its sits' average said chance within 8 points of
     what happened, or within 2 standard errors of that week's average if that's wider. Over a season a burst of
     visits (the rut) and the quiet weeks after it can average out, but the coming week is like the latest weeks:
     on one real season, a check that passed on the pooled weeks said 30-44% for the next weeks' sits while 3-14%
     happened. The note then says what it said and what happened ("over the last 2 weeks the forecast said about 33%
     for a sit and 5% happened, too far off").

   **A range instead.** When there's no single %, each best sit can show a range: its chance give or take the
   largest miss of any checked week (that week's sits' average said vs what happened), so a week like the worst one
   so far still lands inside, in whole percents 1-99 ("about 15–43%"). It's shown only if it would have held week by
   week (each week's range from the weeks before it only) at least 3 times in 4, over at least 3 tested weeks, and
   isn't over 40 points wide (give or take 20). Narrower ranges (the 10th to 90th percentile of the misses) held on
   only 2-3 of 5 weeks of one real season, because the rut's burst is bigger than anything before it. Otherwise
   (too wide to help, didn't hold, too few weeks) there's no range, and the comparison words stay.

   **The past record.** Every best sit also carries its record at its property, from photos only. A past day
   counts when the selection's cameras ran through all of the sit's clock hours; an hour a camera wasn't running
   doesn't count, and nothing is inferred. On how many of those days did a visit start in those hours?

   - **The big number is the last 4 weeks** (`record_hits` of `record_sits`, `record_period: "recent"`): "Seen on
     2 of the 28 days your cameras ran 6–8 AM in the 4 weeks through Dec 19." A whole-season count reads far too
     high once the rut is over (46 of 85 days when the last month had 2), so the season is the small print
     (`season_hits` of `season_sits`, `season_basis`: "This season: 48 of 110 days."): every such day
     this season, with or without a rut date. A season runs from July 1 to June 30 (from your "Deer season opens"
     date if that's in March through June), and "this season" is the newest photo's.
   - **Where the 4 weeks end.** At the last day that counts, not at today: the 28 days (`RECORD_DAYS`) up to and
     including it. When a busy camera's card hasn't been pulled, days after its last photo don't count at all (its
     visits are still on the card, so another camera running there would add "no deer" days that nobody can
     vouch for): the 4 weeks end at that photo's day, and the words say the day ("through Nov 29",
     `record_through`). The same when every camera stopped. Chosen over "the 28 days before today" because that
     window fills with unwatched days exactly when a card is out, and the count would drop for no reason.
   - **Too few recent days.** The 4 weeks lead only with at least 7 countable days in them (`RECORD_MIN_RECENT`:
     a week of evidence; fewer and one visit swings the number by 15 points or more) and only when their last day
     is within 28 days of the sit (older than that isn't "the last 4 weeks"). Otherwise the season's count leads
     (`record_period: "season"`, "Seen on 1 of the 63 past days your cameras ran 6–8 AM this season, through Dec
     19."), which takes 3 days (`RECORD_MIN_SITS`); with fewer there's no record and `record_reason` says why. A
     card words the number from `record_period`, so a season count is never called "the last 4 weeks".
   - The same rule for a selection of cameras (its own days only) and for a shared view.

   The card
   leads with the % when there is one (the record under it), else with the record (the range under it when there is
   one), else with the plain reason (`headline`). On one real season the record was there for every sit, and it
   missed the next week's rate by 22 points on average for any deer (18 for does and bucks): a record, not a
   promise. Keeping it to the rut stretch didn't make it closer with one season.

   A selection of part of the cameras (one camera, or one property of several) gets no percentage: the check
   scores every camera together, not that part alone. Its sits are still ranked. Its note says so while a check
   is pending too, never that a % shows once it passes.

   Otherwise `show_pct` is false and the API sends `p: null` (above).

   On one real season (2 cameras at one property, about 90 days: an SD-card camera and a motion-only one), before
   and after the slope pull, the chance bound and the waiting-camera rule. Copies leave out the SD card's last weeks,
   as if it hadn't been pulled yet. Sit calibration error on the shown weeks / the limit; ✓ = a % is shown:

   | Any deer | Before | After |
   |---|---|---|
   | Full season | 7.7 / 8 ✓ | 7.5 / 8 ✓ (best fifth of sits had a visit 31% of the time, a usual sit 21%) |
   | Card not pulled for 11 days | 9.4 / 8 ✗ | 7.7 / 8 ✓ |
   | ... 3 weeks | 8.0 / 8 ✗ | 7.6 / 8.6 ✓ |
   | ... 4½ weeks | 11.3 / 8 ✗ | hourly 6.7 / 6.7 ✗ (by 0.04): "Not reliable yet" |

   Doe and buck pass in all four, before and after. "Any animal" still fails (sits 13-24 points
   off): its percentages really are off, so they stay hidden.
5. **The shrink β** and the **accuracy note** come from the same replay: the sits it rated best (its top fifth) and
   how often they had a visit, against every sit. Under the best sits (web and app), once the percentages are shown:
   "Checked against your last N weeks of photos: the sits it rated best had a deer visit X% of the time, against Y%
   for a usual sit." (N = the replayed weeks, X = `best_hit`, Y = `all_hit`.) When newer photos were left out (a
   card not pulled yet) the weeks aren't your last ones, so it reads "Checked against N weeks of your photos,
   ..." without "your last"; the cutoff sentence after it has the day.

The **calibration error** (ECE) bins the said chances (0–5%, 5–10%, 10–20%, 20–30%, 30–50%, 50–100%) and averages the
gap between said and seen, weighted by each bin's size:

```
ECE = Σ_bins n_b · |mean said_b − mean seen_b| / Σ_bins n_b
```

### One factor at a time

The start is the best of three: the usual setup, the same with recent weeks counting more (a 2-week half-life), and a simple one (the hour's block, the light and the
property only). Then each factor is put in by itself (or taken out, if it's in), and the same past weeks are predicted again:

- **It helps** when the error (Brier score) is at least 0.5% lower with it, in more than half of the weeks, and still lower at the low end when whole weeks
  are drawn again 1,000 times (the 10th percentile). Then it's put in. One that's in goes only when leaving it out passes the same test.
- The ones that helped are then used together, only if together they pass the same weekly tests and do not increase log loss.
- An animal with under 30 visits, or a factor that never changed while the cameras ran, isn't tried ("no data").
- The factors are tried again once a week and after any change of the setup; on the other days the picked version is checked as it is.

The "Cameras and accuracy" screen lists them all with what came out. With 17 factors, one or two will look good by luck now and then. That's what the
**fair skill** is for: each week predicted by the version that did best on the weeks *before* it, starting from the usual setup, so no week has a say in its own forecast. No percentage is shown unless that's above 0 too. Its range (95%) comes from drawing whole weeks again, 2,000 times: hours of
one week aren't separate evidence. A range that reaches below 0 means "maybe no better than a plain guess", and the accuracy screen says so.

**Plain guesses to beat**, on the same hours: the season's share, the last 2 weeks' share, and each 2 hours' own share.

**Checked against what was said.** The replay predicts days that are already known. From this version on, each evening's last forecast for the next day is kept
in the database (table `issued`, 400 days, on your server only), and once a camera has watched that day it's scored. That's the honest record: nothing about it can be
changed afterwards. It's shown as a score from 7 distinct calendar days on, counting each date once across properties.

**Bucks and does.** Unless your own trained sorter was tested on at least 10 unseen bucks and 10 unseen does and got at least 70% right in each group, no % is shown for
bucks or does alone: a well-made number about the wrong animal is still wrong. **Any deer** isn't affected.

### When something changes

A camera moved or put up, a new camera's first photos, a feeder started, stopped or set to other times: what's counted from then on may not be what was
counted before (`Prop.changes`). So:

- **For the first 14 days** the forecast says it's recalibrating, and the hour-by-hour confidence is "limited".
- **The hours before the change count 25%** if that came out closer on past weeks (the same test as a factor's, each past week knowing only the changes before it).
- **The percentages lean on the latest weeks** (a week's say in the calibration halves every 4 weeks) where that came out closer.
- **Drift.** If the latest 3 checked weeks were all off the same way, by more than luck (2 standard errors, with visits in spells counted as half as
  many), the forecast has drifted, whether or not anyone logged a change. The screen says which way, and the percentages lean on the latest weeks unless that's worse.

**The weather as it was forecast.** The replay used to know what the weather turned out to be. Each day's 7-day weather forecast is now kept
(`weather_issued`, 400 days, on your server only), and a past week is predicted with the forecast there was at its start. For weeks from before that, the recorded
weather is all there is; the screen says how many hours used which.

**By camera and by spot.** The same checked weeks, only the hours one camera (or the cameras of one spot) ran: what was said (the chance a visit begins in the hour), in how many
of those hours a visit it saw began, and the error. With several cameras, said and seen can differ for a good reason: the forecast is for the property, and one camera doesn't see all of it.

### Hour by hour

"Was one there in this hour?" is another question than "did a visit begin in it?": an animal that stays from 6:50 to 8:10 is one visit, and was there in three
hours. The best sits ask about visits. The hour-by-hour card asks whether one was there at all (`hourly.py`):

- **From history**: the share of watched hours at that time of day with one, the hours beside it counting half, an hour 21 days ago counting half, and the whole
  day's share counting as 6 more hours. The same for every day of the week ahead.
- **From the model**: the picked version, fitted on that question, with its own calibration. Used only where it beat history on the same past weeks by the margin
  a factor needs, so where the photos can't support more, the simple way is what you get.
- **The range**: how much the chance itself moves from week to week at the same time of day. Each past week's 4-hour stretches give a miss (hours with one, less
  how many were expected). The part luck would do anyway with so few hours is taken out, and what's left is the spread σ between weeks:
  `σ² = Σ((seen − said)² − v) / Σv²`, with v = Σp(1 − p) (the usual random-effects estimate, on the log-odds scale). The range is
  `logit p ± 1.28σ` (8 times out of 10), never narrower than the few hours the number rests on allow. The check then counts how often a later week was no further
  off than the range drawn from the weeks before it, plus luck: 35 of 42 times (83%) on a real season. With under 4 checked weeks only the second part is known.
- **Usual** is the whole season's share for that hour, to compare with.
- **Confidence**: *good* when it clearly beat the season's average (the selected source’s range for presence skill is above 0) and the ranges held 3 times in 4; *limited* with under 4
  checked weeks, under 28 days of history, a change in the last 14 days, drift, or nothing watched for a week; else *fair*. The reasons are listed.

The result is stored in the database (`meta`, key `forecast_model`), and the API's forecast says per animal which
setup it uses (`model`), whether it's calibrated, `show_pct`, `pct_note`, `usual_sit`, `sit_k`, `ratio_power` (β) and
the replay's `accuracy`; `self_check` at the top says when it last ran.

## How well it does

A backtest trains on the weeks before a date, predicts the next week, then moves on a week (rolling origin). Scores:
the **Brier score** (mean of (p − y)², lower is better), its skill against a flat base rate (BSS = 1 − Brier /
Brier of the base rate, 0 = no better), the **log loss**, the **AUC** (0.5 = guessing, 1 = perfect ranking) and a
calibration table (when it says about 30%, how often did a visit start?). It uses recorded weather for the test week,
so real forecasts do a little worse.

The scores below are the forecast-realistic replay (step 1 of the self-check): your sit counts in shooting light, and
"usual" is the training weeks' base rate. Before = the earlier model (moon in, no recency, no calibration,
independent hours, "since people" counting a person later in the same hour). After = this version.

**Made-up demo data** (`tools/demo_db.py --fake`, 90 days, 3 properties; visits made up by hour of day and property
only, so there's no season to follow):

| Animal | BSS before → after | Sits' calibration error, checked weeks |
|---|---|---|
| Any deer | +11.5% → +14.1% | 4.0 → 1.5 points |
| Doe | +9.0% → +9.5% | |
| Buck | +0.6% → +3.8% | 2.9 → 0.6 points |
| Any animal | +11.7% → +13.8% | |

**One real season** (one property, about 90 days, 2,111 running hours, about 380 deer visit hours; activity moved a
lot through the season):

| Animal | BSS before → after | Log loss | Sit AUC | Best fifth of sits had a visit (all sits) |
|---|---|---|---|---|
| Any deer | −0.7% → +3.3% | 0.440 → 0.427 | 0.600 → 0.645 | 30% → 35% (21%) |
| Doe | +0.5% → +1.8% | | 0.591 → 0.608 | 21% → 21% (15%) |
| Buck | +1.8% → +3.6% | | 0.655 → 0.658 | 25% → 30% (12%) |
| Any animal | +5.4% → +0.6% | | 0.618 → 0.523 | |

How close the percentages came (shooting light, weeks with a calibration from earlier weeks only):

| Animal | Hourly calibration error | 2-hour sits: said / seen on average |
|---|---|---|
| Any deer | 8.5 → 3.9 points | 15% / 22% → 21% / 22% |
| Doe | 5.1 → 2.0 points | 10% / 17% → 17% / 17% |
| Buck | 4.2 → 2.3 points | 8% / 11% → 10% / 11% |
| Any animal | 8.0 → 10.6 points | 26% / 31% → 42% / 31% |

"Any animal" got worse (it mixes deer, birds, raccoons and the rest, and their patterns don't share well), so its
percentage doesn't pass the self-check there and isn't shown; its comparison words still are. With the real "since
people" (the trips that really happened in the test week, which the forecast can't know), deer BSS reached +7.9%: when
you go in matters.

The top 3 sits a week (27 sits on the real season) had a deer visit 41% of the time before and 19% after: from so few
sits that's within chance (both are noisy), and the best fifth of all sits and the AUC improved, but keep an eye on it.

**One factor at a time, on a later copy of that season** (102 days, 11 checked weeks, any deer; error with it against without):

| Factor | Error | Better in | |
|---|---|---|---|
| The rut, day by day | −3.0% | 8 of 11 weeks | helps |
| Each camera | −2.5% | 8 of 11 | could be luck |
| Time of year | −2.4% | 6 of 11 | could be luck |
| Time since people were there | −2.3% | 7 of 11 | helps |
| Air pressure | −1.3% | 7 of 11 | helps, barely |
| People visits that week | −1.1% | 9 of 11 | could be luck |
| Warmer or colder than the week before | −0.8% | 4 of 11 | could be luck |
| Temperature, hours from the sun, the feeder | −0.1% or less | 7, 6 and 5 of 11 | could be luck |
| Clouds, moon position, the rut in stretches, rain | +0.2 to +0.5% | 4, 4, 7 and 6 of 11 | no |
| Pressure rising or falling | +0.6% | 5 of 11 | no |
| Moon phase | +1.3% | 3 of 11 | no |
| Wind | +2.1% | 3 of 11 | no |

(Time since people is in the usual setup: its row is the error with it against without it.) With the rut's curve and pressure the skill went from +4.4% to +8.4%, on
the same weeks that picked them. The earlier replay, before model version 10, estimated +4.0%, with a range from −6.4% to +15.8%: better than the season's average, probably, but one
season can't prove it. With 17 things tried, one or two pass by luck: that's why the fair number is the one the accuracy screen goes by.

**A model for 2-hour sits of its own?** Tried on the same weeks (358 sits): trained on the sits themselves instead of linking two hours. With the version in use its error was 2.7%
higher for any deer (range −7% to +14%), and no variant was clearly better for deer, does or bucks. So the hours stay linked, and capped at 100%.

**Same-spot groups** (the self-check's replay with and without them):

- On the real season (one property, two cameras grouped by hand) nothing changed: the scores were the same to the
  fourth decimal. Two cameras on one property already shared visits; grouping them only stops their shared hours
  counting as two cameras, and no camera-count fact is used.
- On the made-up demo data, with one camera of property 1 grouped with one of property 2, nothing changed either.
  Every property's model rows and visits stay its own; groups change only a view's combined counts, which the
  model doesn't learn from.

So, again: **use the comparison words to pick a sit; treat the percentages as rough.**

### The moon

Many hunters set their clock by where the moon is, so its times are on the screens. In the odds it counts only where it makes the forecast better on
your own photos, like any other factor: neither its position nor its phase is in the usual setup. On the real season (about 3 moon cycles) it neither helped nor hurt much:

| Animal | BSS without the moon | With its position | With its phase too |
|---|---|---|---|
| Any deer | +4.2% | +4.2% | +3.6% |
| Doe | +2.0% | +2.1% | +2.7% |
| Buck | +4.8% | +4.4% | +3.5% |
| Any animal | +1.7% | +1.5% | +3.1% |

Sets of moon times shifted by a random number of days did as well as the real ones, so on that season nothing shows that
deer kept to the moon.

**The "Moon and weather" card** (`conditions.py`) is a count, not the model. For each condition: the hours a camera ran with
it, and in how many of them a visit started. Each is set against what the same clock hours at the same property usually had
(ratio = visits / Σ of those hours' usual rates), so a warm hour isn't "good" only because it's midday. A row is called
clear only when it's at least 20% off, on 10 days or more, with 5 usual visits or more, and more than 2.6 standard errors
off, with a whole day as the unit (for the phase a whole moon cycle, and 4 of them or more). It doesn't take the time of year
out: a full moon in the rut looks like a good moon until there are more seasons.

## Research behind the choices

GPS-collar studies of white-tailed deer agree that the time of day (dawn and dusk) and the time of year (the rut)
matter much more than day-to-day weather or the moon:

- Webb, S. L., Gee, K. L., Strickland, B. K., Demarais, S., DeYoung, R. W. (2010). *Measuring fine-scale white-tailed
  deer movements and environmental influences using GPS collars.* International Journal of Ecology, 459610.
  <https://doi.org/10.1155/2010/459610>: movement mostly crepuscular; weather had minimal, inconsistent effects;
  moon phase had none.
- Goethlich, J. (2019). *Effects of abiotic factors on white-tailed deer activity in South Carolina.* M.S. thesis,
  Auburn University. <https://etd.auburn.edu/handle/10415/7077>: weather, pressure and moon effects were smaller
  than the daily cycle and mostly outside the peak hours.
- Thomas, L., Jr. *Cold fronts may get hunters on their feet, but bucks answer a different call.* National Deer
  Association. <https://deerassociation.com/hunting-cold-fronts/>: no study has shown a strong, consistent link
  between movement and temperature, pressure, wind, rain or the moon; buck movement peaks with the local rut.
- Little, A. R., Webb, S. L., Demarais, S., Gee, K. L., Riffell, S. K., Gaskamp, J. A. (2016). *Hunting intensity
  alters movement behaviour of white-tailed deer.* Basic and Applied Ecology 17(4): 360–369.
  <https://doi.org/10.1016/j.baae.2015.12.003>: high hunter density changed when and how far bucks moved.
- Factors affecting conception date variation in white-tailed deer (Mississippi State University, Wildlife Society
  Bulletin, 2012), summarized at <https://www.academia.edu/23136349/Factors_Affecting_Conception_Date_Variation_in_White_Tailed_Deer>:
  moon phase did not predict breeding dates; photoperiod (day length) sets the rut.

On camera-trap counts and detection:

- Rowcliffe, J. M., Carbone, C., Jansen, P. A., Kays, R., Kranstauber, B. (2011). *Quantifying the sensitivity of
  camera traps: an adapted distance sampling approach.* Methods in Ecology and Evolution 2: 464–476.
  <https://doi.org/10.1111/j.2041-210X.2011.00094.x>: cameras miss animals, especially near and far; detection is
  less than 1.
- Kolowski, J. M., Oley, J., McShea, W. J. (2021). *High-density camera trap grid reveals lack of consistency in
  detection and capture rates across space and time.* Ecosphere 12: e03350. <https://doi.org/10.1002/ecs2.3350>:
  rates differ a lot between nearby cameras and seasons; counts are overdispersed (negative binomial, with camera
  effort as an offset).
- Ridout, M. S., Linkie, M. (2009). *Estimating overlap of daily activity patterns from camera trap data.* Journal of
  Agricultural, Biological and Environmental Statistics 14: 322–337. <https://doi.org/10.1198/jabes.2009.08038>:
  daily activity as a smooth curve over the 24-hour circle.

On checking the percentages:

- Niculescu-Mizil, A., Caruana, R. (2005). *Predicting good probabilities with supervised learning.* ICML 2005.
  <https://www.cs.cornell.edu/~alexn/papers/calibration.icml05.crc.rev3.pdf>: Platt scaling and isotonic regression
  to make predicted chances match what happens.
