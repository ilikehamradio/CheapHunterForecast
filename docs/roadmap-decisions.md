# Forecast roadmap: what was decided, and why

This goes with the audit and roadmap the work came from. It says, item by item, what was built, the reasoning, what else was tried, the
numbers behind it, and where the roadmap was read one way when it could be read another. How the formulas work is in [forecast-math.md](forecast-math.md); this
file is only about the choices.

**How to check a claim here.** Every number labeled *measured* comes from one real season: 19,066 photos, 3 cameras at one property, 102 days with a camera running,
2,362 watched hours, 11 checked weeks (each predicted from earlier weeks only). The database had no location, so sun and moon times used a stand-in spot in the
same time zone: read sun and moon results as approximate. Tests named here are in `tests/`.

## Rules used throughout

1. **The roadmap's text decides.** Where it states a choice, that choice is what's built. Where it leaves one open, its stated principles decide: weather and moon are
   candidates, not proven influences; the regularized logistic regression stays; simpler wins ties; uncertainty is by weeks, not hours; never more precise than
   the evidence.
2. **Nothing is adopted because it sounds right.** A change to the model has to lower the error on past weeks it hadn't seen.
3. **A camera's silence is never "no deer".**
4. **Additive.** Older apps, older servers and older databases keep working.

## Decisions that deserve a second look

These are the judgment calls most worth checking.

| # | Decision | Why | What would change it |
|---|---|---|---|
| D1 | A factor is adopted only if its error is at least 0.5% lower, in more than half of the weeks, and still lower at the 10th percentile when whole weeks are resampled | The roadmap says "evaluate individually before incorporating" but gives no threshold. One season has about 11 weeks, so a 95% bar would reject everything, and no bar would adopt noise | With several seasons, raise it to 95% |
| D2 | 17 factors are tried, so one or two will pass by luck | The reported skill is therefore **not** the picked version's own. It's a nested one: each week is predicted by the version that was best on the weeks before it, always starting from the default | See "Selection and evaluation" for how the choice is replayed |
| D3 | Temperature was taken out of the default model | It was there already, but the roadmap treats all weather as unproven until tested by itself. Measured alone it changed the error by −0.1% (7 of 11 weeks): no clear help | It comes back on any server where it passes D1 |
| D4 | The moon's position was taken out of the default model | "Include lunar variables only when they improve validated performance." Measured: +0.3% error, better in 4 of 11 weeks. Phase: +1.3%, 3 of 11. The times stay on the screens | Same as D3 |
| D5 | Bucks or does alone get no % until the photo sorter has been tested on at least 10 unseen examples of each and got 70% right in each group | "Only when sufficient classification accuracy … exist." Not tested is not sufficient. Before, only a failed test hid them. Any deer isn't affected, and the plain counts stay | 10 per group and 70% are thresholds chosen here; the roadmap gives none |
| D6 | The hourly chance falls back to plain history when the model isn't clearly better | "Automatically fall back to simpler models when they perform better", applied to the hourly card too. The card says which one it is | — |
| D7 | Visit gaps are measured in UTC, but a row in the model is still one local clock hour | The forecast is about the hour of the day. The cost: on the night the clocks go back, the repeated hour is one row with both passes in it (1 hour a year) | Splitting it needs hour keys in UTC everywhere |
| D8 | Not built: gradient boosting | The roadmap keeps logistic regression as the primary model and puts complex ones last, "when sufficient evidence accumulates" | More seasons |

## Selection and evaluation

**What's done.** The start is the best of three versions (weeks fading over 28 or 14 days, or a simple one). Each factor is then tried by itself, the ones that pass are
used together only if together they also beat the start, and the result is calibrated. Three things are kept apart:

- *Selection*: errors on replayed weeks.
- *Calibration*: for each replayed week, fitted on the weeks before it only.
- *Evaluation*: `honest()` in `selfcheck.py`, the nested score described in D2, with a 95% range from resampling whole weeks. A % is shown only if this is above 0 too.

**Review update, model version 10.** Starting with the third checked week, the replay chooses the starting model,
individual and combined factors, weighting after camera changes, and calibration using earlier weeks only. It reuses
each candidate’s walk-forward predictions. The combined factors also have to pass D1 together. The first two weeks use
the default. Recorded weather can still make a replay optimistic when archived forecasts are missing.

The hourly confidence label now uses the selected source’s errors for presence, including when that source is plain
history. The seven-day minimum for issued scores counts distinct calendar dates across properties. Older classifier
reports need retraining before separate buck and doe percentages return because their pooled counts cannot establish
accuracy for each group. These thresholds are minimum safeguards, not a guarantee of accuracy.

The measurements below predate this review. The original replay chose its starting model across all weeks and did
not replay the full combination or calibration choice. The new procedure has not been measured on that season.

**Measured, any deer:**

| | Brier skill against the season's average |
|---|---|
| The default (weeks fading over 28 days) | +3.9% |
| Old weeks fading over 14 days | +4.4% |
| ... with the rut's curve and pressure: the version in use | +8.4% (its own score: read it as optimistic) |
| Nested score, temperature still in the default | +5.3%, 95% range −4.0% to +15.5% |
| Nested score, as built (temperature a candidate, D3) | +4.0%, 95% range −6.4% to +15.8% |

The last two differ by less than either range is wide, so they don't say D3 cost anything. **What can be claimed:** probably better than the season's
average; not proven by one season. The accuracy screen says it in those terms.

## Item by item

### Phase 1: bug fixes

| Roadmap item | What was done | Notes for the reviewer |
|---|---|---|
| Probabilities over 100% | The linked second hour is capped at 100% before it's combined | The audit also said "preferably estimate multi-hour probabilities directly", so that was tried: a logistic model trained on the 2-hour sits themselves, with and without its own calibration. *Measured* on 358 sits: 2.7% to 4.4% higher error for any deer with the version in use (range −7% to +14%); with the plain default 1.1% to 1.7% lower (−8% to +6%). For does and bucks between −2.9% and +2.3%. Nothing clear either way, so the simpler form stays: one model, and the sit always agrees with its two hours |
| AUC with ties | Tied predictions get their average rank | Checked against the audit's three cases |
| SD card cutoff | Hours after the cutoff are dropped before anything is computed from them | |
| Adjacent windows | Real overlap is tested | |
| Clock changes | Weather is asked for in UTC. Cameras that never change their clock are converted through UTC. Every photo's exact moment is stored (`photos.ts_utc`), and visit gaps and the 72-hour rule are measured in it | See D7. For a camera that follows the clock change, the repeated hour is told apart by the order of its files, and only when the stamps jump back exactly once; otherwise the first pass is assumed. `tests/test_moments.py` |
| Stale calibration | After any setup change the old calibration, range and verdict aren't used until the next check, which runs at once | |
| Uptime in long gaps | A silence over 72 hours counts none of its hours | |
| Regression tests | One or more for each bug | `tests/test_forecast_phase1.py` |

### Phase 2: cameras and observations

| Roadmap item | What was done | Why this way |
|---|---|---|
| Same area = one site | The existing "Same spot as" groups are the observation sites. Coverage, statistics and diagnostics are now worked out per site | A second grouping beside it would let the two disagree |
| Reliability statistics | Outages, longest gap, unknown and logged-off hours, photos a day, last 30 days, delivery delay, per camera | |
| Bridging outages | A property is watched while any of its cameras runs. Hours bridged by another camera are counted and shown | |
| Offline / operational / unknown / awaiting a card | Its own state each, plus "no signal" | Offline is only ever *logged* by the owner. A silent camera is "unknown": photos can't tell a dead battery from no deer |
| Keep unreliable cameras' detections | Kept in full; their silent hours are unknown | |
| Cross-camera deduplication | A photo at another camera joins a visit if it comes within the visit gap plus the walking time (map distance at 0.5 m/s, 5 minutes if unknown), 30 minutes at most | Measured: 560 visits became 558. It can't recognize an individual deer, and doesn't claim to. The speed and the cap are assumptions, chosen low so separate deer aren't merged. The season log uses the same rule, so the totals agree |
| Event history | Stopped, running again, moved, put up, taken down, card still in it, lost signal, feeder serviced. Card and upload imports come from the import log | "Stopped" and "running again" cover battery failure and replacement, with a note for the reason |
| Feeder history | Every change of its settings is kept from now on; maintenance is logged as a visit | History from before the log is dated by the feeder's own start date, or shown as "before that" |
| Delayed delivery and batches | A main camera whose photos usually arrive 12 hours or more late, or one marked as awaiting its card, holds back the hours after its last photo at once, not only after 72 silent hours | Otherwise another camera's hours would count as "nothing came" while the visits are still on their way |
| Migrations keep history | Only new tables and one new column. No row is rewritten or removed, and the previous version can still open the database | `tests/test_moments.py`, `tests/test_forecast_phases.py` |

### Phase 3: statistics

| Roadmap item | What was done | Evidence and reasoning |
|---|---|---|
| Keep logistic regression | Kept as the only hourly model | |
| Separate daily model | Recency-weighted share of watched days with a visit, leaning on the season; the season's share where that did better | The audit found recent activity best among daily models and warned against multiplying hours. Measured: Brier 0.219 against 0.231 for the season's share, 75 days |
| Presence or new visits | Both are modeled. The hour-by-hour card is "at least one on camera in the hour"; the best sits are "a visit begins". Each screen says which | The audit preferred the first for forecasting. The sits keep the second because "times better than usual" and their past record were built and checked on it |
| Sunrise and sunset | A smooth clock counted from the nearer of the two, as a factor | Measured: −0.1%, 6 of 11 weeks. Not adopted on this season. In place of the clock blocks it was worse. Light (dawn, day, dusk, night) already follows the sun and is always in |
| Recent activity | Weeks fade over 28 or 14 days, whichever did better | 14 was picked: Brier 0.1367 against 0.1374 |
| Season and rut | A smooth curve around the peak of the rut, with day and night apart near it, and a smooth time of year | The rut's curve is the clearest gain: −3.0% error, 8 of 11 weeks. The time of year: −2.4%, but only 6 of 11, so not adopted. The old stretches: +0.4% |
| Weather one by one | Temperature, change against the week before, wind, rain, clouds, pressure, pressure trend: each its own factor | Table in [forecast-math.md](forecast-math.md#how-well-it-does). None clearly helps with the first start. With temperature out of the default (D3), pressure passes D1 on this season (−1.3%, 7 of 11). Treat that one with suspicion: it's the kind of pass D2 is about |
| Lunar only if it helps | Position and phase are factors, out by default | D4 |
| People and feeder | Time since people, visits in the last 7 days, and the feeder (on, feeding hour, first 2 weeks) as factors | Time since people: −2.3%, 7 of 11. The feeder had 17 days of history: nothing can be said yet. As the audit says, this is a pattern, not a cause. The forecast still assumes the hunter is there in shooting light; that assumption can't be tested with this data |
| Changing detection | Each camera, and each position of it, can have its own level (factor "each camera") | Measured: −2.5%, 8 of 11, but not clear when whole weeks are drawn again. Not adopted yet: the likeliest next one |
| Recalibration after changes | For 14 days the forecast says so and confidence is limited. Hours before a change can count 25% (measured: skill +5.6% against +4.4% by itself, but the rut's curve did better still), and the calibration can lean on the latest weeks, each only where it came out closer | A new camera's first photos count as a change even if nobody logged it: that was this property's real case. 14 days and 25% are assumptions |
| Buck and doe | D5 | |
| Ranges | Hourly: spread between weeks with luck taken out. Daily: an 80% interval on the effective number of days | A first version used raw percentiles of the weekly misses. It gave ranges like 1–70%, because it counted luck in small samples as real change. Replaced. The ranges now held 35 of 42 times when replayed; 80% was the aim |
| No false precision | The range leads and the single number is secondary | |

### Phase 4: validation

| Roadmap item | What was done | Notes |
|---|---|---|
| Walk-forward | Train on everything before a date, predict the next 7 days, step a week; 28 days to start | |
| Selection, calibration, evaluation apart | See "Selection and evaluation" | Three leaks are listed there |
| Simple baselines | The season's share, the last 2 weeks' share, each 2 hours' share, on the same hours | Shown next to the forecast's error |
| Uncertainty by weeks | Whole weeks are resampled everywhere a range of the skill is given | |
| Archive issued forecasts | Each evening's last forecast for the next day is kept 400 days and scored later | It begins empty: nothing can be claimed from it until about a week after the upgrade |
| Weather as it was forecast | Each day's 7-day weather forecast is kept, and past weeks are replayed with it where it exists | Also begins empty. Until then the replay uses recorded weather, which flatters any weather factor. The screen says how many hours used which |
| Predicted against observed | By chance band, by week, by camera and by site | |
| Deterioration | Drift: the last 3 checked weeks all off the same way, by 2 standard errors, with the variance doubled because visits come in spells | The doubling is an assumption |
| Fall back to simpler | A simple version competes in the hourly model; the season's share in the daily one; history in the hourly card | D6 |
| Calibration plots, metrics over time | On the "Cameras and accuracy" screen | |
| Sanitized export | Column by column, only what an audit needs: no names, notes, file names, places, keys | The time zone and hourly weather stay in, and could hint at the region. Say so if you share it |

### CheapHunter: the shared screens

The screens are the app's own and the server shows the same ones, so everything here is in both. Owner only, unless noted.

| Roadmap item | Where it is | Notes |
|---|---|---|
| Several cameras, one site | Cameras and accuracy › a camera › **Same spot as…** | Also in the server's Settings, as before |
| Reliability and coverage | Cameras and accuracy: a line per camera, its state in a word, **How it's doing** | |
| Last photo, last successful import | In the opened camera, with **What came in** | |
| Outages and gaps | Hatched and pale parts of the line, and **Hours that don't count** with the reason for each | |
| Maintenance events; mark offline, removed, moved, awaiting a card | Buttons in the opened camera, and **I was at a camera** on the forecast | "Offline" is worded "It stopped": what an owner finds |
| Coverage timeline for each camera and site | Same screen | A site with one camera isn't repeated under the camera |
| Hourly probabilities | Forecast › **Hour by hour** | Shared with guests too, without the setup details |
| Daily probabilities | Forecast › **Chance for a day** | |
| Ranges and confidence | On both cards; hourly has a confidence word with its reasons | |
| History and prediction kept apart | Hourly: green is the model, gray is plain history and says so. Daily: "Seen: x of y days" stands beside the forecast. The charts screen says "What your cameras saw, not a forecast" | |
| Baseline for comparison | The dotted "usual" line on each hour | |
| Too little data | A reason in place of the number, never an empty card | |
| Recalibrating | A line at the top of the forecast | Names the kind of change, never a camera, and isn't sent to guests |
| Site coverage and freshness | **How fresh are the photos?** on the forecast | Not sent to guests: it would show camera activity |
| Weather, moon, sun without overstating | All stay on the screens. **What was tested** says for each whether it helped on past weeks | |
| Hourly heatmap; daily and weekly charts | **Activity charts**, a new screen | Unwatched hours are hatched, never 0 |
| Per-camera detection statistics | Same screen, for cameras and sites | Percentages only from 24 watched hours |
| Predicted against observed; accuracy dashboard | Cameras and accuracy: by chance, by week, by camera, by site | |
| Sample sizes and confidence | On every chart, with a table of the numbers | |
| Technical numbers, tucked away | **More numbers** | |
| Feeder installation and schedule history | Cameras and accuracy › **Feeder history** | |
| Disturbance and maintenance log | Same screen › **Trips and changes** | |
| Changes shown on the charts | Marks on each chart, with a list | |

### Implementation and release

| Roadmap item | What was done |
|---|---|
| Existing functions and databases | The API only gained fields. Tables are only added. The one new column on an old table can be ignored by an older version |
| No needless dependencies, CPU or memory | No new dependency in either repo. The weekly check of all factors takes about 5 seconds on the real season; rebuilding a forecast doesn't repeat it |
| Docker and Portainer | No new setting, port or volume |
| The 19,066-photo database | Used for every number here, as a copy. Camera names, notes and keys aren't quoted anywhere |

## Behavior that changes for an owner who upgrades

- The first start checks the forecast again (the model's version went up). Until it's done the cards say "Checking".
- Temperature and the moon's position no longer count unless they help on that owner's own photos.
- Bucks and does alone may lose their % (D5). Any deer keeps it if it passes.
- A camera with a logged card still out makes the forecast wait for its photos.
- The app's old link to recent activity (`/forecast/activity`) opens the new charts. Recent visits are in the season log.

## Known limits

- One season, one property. No threshold here has been tested on anyone else's photos.
- The archive of issued forecasts and of weather as it was forecast begins empty at the upgrade. They're the only real test of the future; everything else is replay.
- The demo season is made up, so it proves that the code holds together, not that the forecast is good.
- A silent camera's reason is never guessed. An outage nobody logs is only seen as a gap of over 72 hours.

## How it was checked

- **Tests:** both repos' whole suites. The server's also run on the made-up demo season at 8 dates, among them both clock changes, the new year and a leap day.
- **The app's commit:** the shared screens are CheapHunter `e3f3567159b1`, which the Dockerfile's `APP_COMMIT` names. Its suite: 3,744 tests passed, 6 skipped.
- **The image:** built from the Dockerfile, with the app fetched from GitHub as for a release, and run with no network at all: a fresh start, and an upgrade of a database made by the version released before the roadmap changes (commit `a683b68`) from the 19,066-photo
  history. Every photo, detection, visit and camera was kept, the database's integrity check passed, and the released version could still open the upgraded file. The first check
  of the forecast was done in well under a minute, and the server used about 195 MB of memory.
- **The screens:** the server's real pages with demo data, at 360, 390, 1024, 1280, 1440 and 1920 pixels wide, the new screens in light and dark.
- **Two reviews of the finished work** by reviewers who hadn't built it, one for each repo. What they found and what was done is below.

### What the reviews found: the app

| Found | Fixed |
|---|---|
| A share key could tell from the hourly card that something changed at the cameras, and about when | The server no longer sends a share key those two fields |
| A camera that (almost) never saw the animal read "too few hours to tell", hiding the biggest misses | The range takes in what was seen, past its 1% floor |
| "30 of 36 past weeks" counted 4-hour stretches, not weeks | Reworded |
| The charts said "your server needs an update" for an animal that's gone | They fall back to any deer, and say so |

### What the reviews found: the server

| Found | Fixed |
|---|---|
| The season log compared a new photo's local time with older ones' UTC time until the next rebuild, and joined or split visits wrongly | Every row gets a moment of the same kind first (`web.in_order`) |
| A feeder switched off and on again counted as off, because the form sends its old start date back | A start from before it was switched off is dated by the switch (`events.feeder_began`) |
| A share key got the owner's note about the photo sorter, on the hourly card | Reworded for guests, like the other notes |
| A time corrected while the exact moments were being filled in could keep the wrong one for good | It's written only if the time is still the one that was read |
| "By camera" compared the chance that a visit *begins* with every hour one was *there*, so good forecasts looked far too low | Both are about visits that began |
| Replayed weeks saw two things from after their start: recorded temperatures (in "warmer or colder than the week before") and cameras put up later | Both stop at the week's start. Measured again after: "each camera" went from −1.0% to −2.5%, nothing else moved, and the version in use is the same |
| Changing the feeder's times, or a camera's place on the map, didn't run the check again | Both are in the setup mark now |
| A camera's changed clock setting left the old moment for the hour the clocks repeat | It's worked out again |
| "Hours before a change count 25%" passed a looser test than the documents said | One test for both (`selfcheck.proven`) |
| The API document listed the wrong kinds of change | Corrected |

Each has a test in `tests/test_forecast_factors.py` or `tests/test_moments.py`. **Left as it is:** with 199,000 photos and 30 cameras, the charts took 5.0 seconds and the coverage 3.5 to load
(measured while the test suite was running). With the 19,066-photo history they take under half a second. A cache would fix it for very large archives.

## Where to start when checking this

1. D1 to D5 above: the thresholds and defaults are judgment calls.
2. "Selection and evaluation": whether the nested score supports what the accuracy screen claims.
3. `selfcheck.py`: `factors()`, `honest()`, `drift_check()`; `hourly.py`: `between()` and `widen()`; `fcmodel.py`: `visit_runs()` and `gather()`; `moments.py` for the clock changes.
4. `python -m pytest tests/test_forecast_factors.py tests/test_moments.py tests/test_forecast_phases.py tests/test_activity.py` covers most of it in about a minute.
