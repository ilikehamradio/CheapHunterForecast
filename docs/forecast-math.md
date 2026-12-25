# How the forecast's odds are worked out

Every number the forecast shows, from your photos to "28%" and "2 times better than usual": what goes in, every
formula, a worked example with made-up numbers, what the model assumes, and how well it does. Back to the
[README](../README.md). For how to read the screens, see the [user guide](user-guide.md).

> **A rough guide, not a promise.** The odds are statistical estimates from your own photos and model weather.
> They help you pick when to sit. They don't promise that anything will show up, and they aren't legal advice.
> Shooting hours shown are approximate (sunrise − 30 min to sunset + 30 min): **check your state's regulations**
> for shooting hours, baiting, trail cameras and seasons. See [the disclaimers](disclaimers.md).

The code is in `src/chforecast/forecast.py` (the model), `src/chforecast/astro.py` (sun, moon, shooting light),
`src/chforecast/pipeline.py` (photos to sightings and visits) and `src/chforecast/webapp/app.js` and `plain.js` (the
words and colors). The CheapHunter app uses the same formulas (`src/lib/forecastServer.ts`, `plainWords.ts`).

## Contents

1. [The short version](#the-short-version)
2. [From photos to visits](#from-photos-to-visits)
3. [Which hours count: camera-on time](#which-hours-count-camera-on-time)
4. [What the model knows about each hour](#what-the-model-knows-about-each-hour)
5. [The model](#the-model)
6. [From the model to the screens](#from-the-model-to-the-screens)
7. [A worked example](#a-worked-example)
8. [What it assumes, and its limits](#what-it-assumes-and-its-limits)
9. [How well it does](#how-well-it-does)
10. [Research behind the choices](#research-behind-the-choices)

## The short version

In plain words:

1. Your photos become **visits**: a run of photos of the same kind of animal, no more than 10 minutes apart
   (`VISIT_GAP_MINUTES`), at one property.
2. Every hour a property's cameras were running becomes one row: **did a visit start in this hour, yes or no?**
3. Each row gets five facts: the 2-hour block of the clock, the light (dawn, day, dusk, night), the air temperature
   band, the moon (new, waxing, full, waning) and how long since people were at the spot.
4. A **logistic regression** learns how much each fact raises or lowers the chance of a yes.
5. For each hour of the coming week it plugs in the forecast weather and sun times and gives a **chance a visit starts
   that hour** (the grid's percentages).
6. A **best sit** is the best 2 hours in shooting light. Its chance is "at least one visit in either hour".
7. **"2 times better than usual"** divides a sit's chance by the chance of a usual 2 hours in shooting light.

## From photos to visits

1. **Animals in a photo.** MegaDetector finds boxes (animal, person, vehicle). An animal box counts if the detector's
   confidence is at least `MIN_ANIMAL_CONF` (0.6 by default). The species classifier labels it (buck, doe, turkey...).
   If the classifier says "none" (not an animal) but the detector is very sure (0.8 or more) and the classifier isn't
   (P(none) < 0.5), the box takes the classifier's runner-up label. Boxes flagged as a repeat detection (the same
   stump every night) don't count.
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
(the last photo before h is at most 72 h before h  AND  the next photo at or after h is at most 72 h after h)
OR the next photo is less than 1 hour after h
```

A property's running hours are the union of its cameras' running hours. Each running hour of each property is one
row. The row's answer is:

```
y(h) = 1 if at least one visit of the group started in clock hour h at that property, else 0
```

## What the model knows about each hour

Five facts, each a category. Each category is a 0/1 column (one-hot encoding).

| Fact | Categories | How it's worked out |
|---|---|---|
| Time block | 00, 02, 04 ... 22 (12 blocks) | The hour of the clock, in 2-hour blocks: block = 2 × ⌊hour / 2⌋ |
| Light | Dawn, Day, Dusk, Night | At the middle of the hour (h + 30 min): Dawn if within 1 h of sunrise, Dusk if within 1 h of sunset, else Day or Night. Sun times: the NOAA approximation for the property's location. Without a location: Night outside 06:00–18:00 |
| Temperature | below 30°F, 30s, 40s, 50s, 60s, 70s, 80°F+ | Open-Meteo hourly air temperature at the property's point (rounded to 0.1°). For past hours, recorded weather; for the coming week, the forecast. With no weather for a past hour, the median of the cameras' own temperature stamps in that hour |
| Moon | New, Waxing, Full, Waning | Moon age a (days since new moon, at local noon, from a mean synodic month of 29.530589 days): New if a < 3.7 or a ≥ 25.8, Waxing if a < 11.1, Full if a < 18.5, else Waning |
| Since people | under 12 h, 12–48 h, 2–5 days, 5+ days | Hours from the start of the last trip (people seen or logged) that began before the end of this hour, to this hour |

For the coming week, "since people" counts on from the last trip as if **nobody goes there** in the meantime. With an
automatic feeder in, the hours from its start date use the average of the three "fed" buckets (under 5 days)
instead.

Not used, on purpose: wind, rain, cloud, air pressure and the day of the week (a backtest when the forecast was built
found they added noise, not skill; see [how well it does](#how-well-it-does)). The forecast weather shown beside a sit
is for you to read; it doesn't change the odds except through temperature.

## The model

One model per animal group, fitted on every running hour of every property in the camera selection: an
**L2-regularized logistic regression** (the same objective as scikit-learn's `LogisticRegression(C=0.5)`).

In plain words: every category gets a weight. Add up the weights of the hour's categories and an intercept, then
squash the sum into a chance between 0 and 1.

```
z(h)  = b₀ + Σ_j w_j · x_j(h)            x_j(h) = 1 if hour h is in category j, else 0
p(h)  = 1 / (1 + e^(−z(h)))              the chance a visit starts in hour h
```

The weights minimize the log loss plus a penalty that pulls them toward 0 (the intercept isn't penalized):

```
minimize  Σ_rows −[ y·ln p + (1 − y)·ln(1 − p) ]  +  (1 / (2C)) · Σ_j w_j²      C = 0.5
```

It's solved with Newton's method (up to 50 steps, stopping when no weight moves more than 10⁻⁸).

- **No forecast** for a group with fewer than 12 visit hours (`MIN_VISITS`), or one with a visit in every running
  hour.
- **Several properties:** one model for the selection, so the weights and the intercept are shared. Each property
  then gets its own hourly odds from its own weather, sun times and feeder.

## From the model to the screens

**Hourly chance (the week grid).** For each future hour h with forecast weather, p(h) as above. The grid shows it as a
whole percent, capped to 1–99%, on the good hours (orange and red) in shooting light:

```
shown % = min(99, max(1, round(100 · p(h))))
```

**"Usual".** The average fitted chance over the past running hours that were in shooting light:

```
u = mean of p(h) over past running hours h in shooting light
```

Shooting light: the middle of the hour is between sunrise − 30 min and sunset + 30 min. That's a common rule, not
your state's: check your state's regulations.

**An hour's color and words.** r = p(h) / u. Colors (web grid): dark blue r < 0.6, light blue < 0.87, gray < 1.15,
orange < 2, red 2 and up. The server also sends a "heat" with its own cut points (cold < 0.67, usual < 1.5, warm < 2.5,
hot), which the app uses for its lead words.

**A best sit (2 hours).** The chance of at least one visit in either hour, treating the two hours as independent:

```
P(sit) = 1 − (1 − p₁) · (1 − p₂)
```

The best sits are the highest P(sit) among 2-hour windows in shooting light that haven't started, with no two
sharing an hour (top 3 on the cards, top 5 in the API). Where a sit's percentage is shown, it's P(sit).

**"Times better than usual"** compares a sit with a usual 2 hours in shooting light:

```
u₂ = 1 − (1 − u)²
r  = P(sit) / u₂
```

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
r_day = Σ p(h) / (u · n)      over the day's n shooting-light hours
```

**What moves the odds (Patterns).** For each fact, the categories seen for at least 24 running hours, at least 2 of
them. With w_v the weight of category v and m the mean weight of those categories:

```
x_v = e^(w_v − m)            shown as words (the table above) and (x_v − 1) to the nearest 10%
```

x_v is an odds ratio against the fact's average category. For small chances it's close to "times as likely".

**Visits a day.** Season: all visits over the calendar days with a camera running. Last 2 weeks: the same over the
last 14 such days.

## A worked example

Made-up numbers. The model learned an intercept b₀ = −2.6 and these weights: block 06 +0.9, Dawn +0.5, Day 0.0,
30s +0.2, Full moon −0.1, 5+ days since people +0.3. Usual: u = 12%.

Saturday, 6–7 AM: 34°F, dawn, full moon, nobody's been there for a week.

```
z₁ = −2.6 + 0.9 + 0.5 + 0.2 − 0.1 + 0.3 = −0.8
p₁ = 1 / (1 + e^0.8) = 0.310            the grid shows 31%; r = 0.310 / 0.12 = 2.6 (red: "Best time")
```

7–8 AM: the same, but in daylight.

```
z₂ = −2.6 + 0.9 + 0.0 + 0.2 − 0.1 + 0.3 = −1.3
p₂ = 1 / (1 + e^1.3) = 0.214            21%
```

The sit, 6–8 AM:

```
P(sit) = 1 − (1 − 0.310)(1 − 0.214) = 1 − 0.690 · 0.786 = 0.458      46%
u₂     = 1 − (1 − 0.12)² = 0.226
r      = 0.458 / 0.226 = 2.03            "2 times better than usual"
```

Patterns: if the temperature weights were below 30°F +0.3, 30s +0.2, 40s 0.0, 50s −0.2, 60s −0.3 (mean 0), the 30s
chip reads x = e^0.2 = 1.22: "When it's in the 30s: better than usual (+20%)".

## What it assumes, and its limits

- **It only knows what the cameras saw.** A visit is "a camera took a photo", not "a deer was within range of your
  stand". Cameras miss animals (trigger delay, range, the angle, night range), and a camera's view is a few yards.
- **More cameras, more visits.** Rows are property-hours. An hour with two cameras running has more chances of a
  photo than one with one camera, and the model isn't told how many were on.
- **The season moves; the model doesn't.** Every past hour counts the same, and there's no term for the time of year
  (rut, acorn drop, the season opening). The "last 2 weeks" line on Patterns shows the trend, but the odds don't use
  it.
- **Several properties share one baseline.** With one model for the selection, a busy property and a quiet one get
  the same intercept: their odds differ only by weather, sun and feeder. Pick one property for its own odds.
- **The two hours of a sit aren't independent.** An animal seen at 7 is more likely around at 8. Treating them as
  independent makes P(sit) a little too high. The "times better" number divides by a usual sit worked out the same
  way, so it's affected less.
- **The coming week assumes nobody goes there.** Your own sit, a card pull or a refill resets "since people".
- **Forecast weather is a forecast.** The model learned from recorded weather and is applied to forecast weather.
  The point is rounded to about 10 km.
- **Clock time.** The time block is clock time, which moves against sunrise at the daylight-saving change; the light
  fact follows the sun.
- **The moon** is the phase from the date, not whether it's up or behind clouds.
- **Small samples.** It forecasts from about 12 visit hours, and categories seen for less than a day are noise. Trust
  "better than usual" more than the exact percentage.

## How well it does

A backtest trains on the weeks before a date, predicts the next week, then moves on a week (rolling origin). Scores:
the **Brier score** (mean of (p − y)², lower is better), its skill against a flat base rate (BSS = 1 − Brier /
Brier of the base rate, 0 = no better), the **log loss**, the **AUC** (0.5 = guessing, 1 = perfect ranking) and a
calibration table (when it says about 30%, how often did a visit start?). It uses recorded weather for the test week,
so real forecasts do a little worse.

- **Made-up demo data** (`tools/demo_db.py --fake`, 90 days, 3 properties; visits made up by hour of day and
  property only): hour by hour, BSS about +11% for any deer and AUC 0.84; adding the property to the model raised BSS
  to about +14%. The top 3 sits a week had a visit 38–40% of the time, against 12% for all sits.
- **One real season** (one property, about 90 days, about 380 deer visit hours): hour by hour the model
  was close to a flat rate (BSS −1% to +5% by animal, AUC 0.55–0.62), because activity moved a lot through the season
  (the deer visit rate per 2 weeks ranged from 5% to 30% of hours). It was over-sure on its high hours: hours it put at
  30–50% had a deer visit about 15% of the time. Ranking still helped: the top 3 sits a week had a deer visit about
  41% of the time, against 21% for all sits (from only 27 sits, so that's a rough number).

So, again: **use the comparison words to pick a sit; treat the percentages as rough.**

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
