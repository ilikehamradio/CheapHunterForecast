# User guide

How to use the web app day to day. It's the page at your server's address (see the
[setup guide](setup-guide.md#4-sign-in-to-the-web-app) to sign in). The CheapHunter phone app shows the same
forecast on its Forecast screen.

All screenshots here come from made-up demo data: three properties ("West Fork", "Clear Creek", "North ridge") and
five cameras. The app shots come from an Android emulator paired with a demo server.

- [The report](#the-report): [the header and camera picker](#choosing-properties-and-cameras), [today](#today),
  [this week](#this-week), [season log](#season-log), [patterns](#patterns), [bucks and photos](#bucks-and-photos)
- [Teach it bucks and does](#teach-it-bucks-and-does): label crops on your phone, train on the server
- [Settings](#settings): [photo source](#photo-source), [properties](#properties), [cameras](#cameras),
  [feeder](#feeder), [visits to the spot](#visits-to-the-spot), [pairing](#pair-cheaphunter),
  [share keys](#share-keys), [server](#server-and-server-settings)
- [In the CheapHunter app](#in-the-cheaphunter-app): cameras, recent activity, share keys, offline
- [What the forecast means, and its limits](#what-the-forecast-means-and-its-limits)
- [Regulations](#regulations)

## The report

![The top of the web app: the title All properties, the camera picker, section tabs, the animal buttons, the today bar with sunrise, shooting light, moon and newest photo, then This week with the three best sits for buck at West Fork and Clear Creek and the week grid for West Fork](images/web-report-hero.webp)

The tabs along the top jump to each part of the page: **This week**, **Season log**, **Patterns**, **Bucks**,
**Photos**, **How it works** and **Settings**. The small cold-to-hot color bar is the same on every chart: blue is
quiet, red is busy. **◐ Theme** switches between light and dark.

<img src="images/web-report-dark.webp" width="480" alt="The same report in the dark theme">

### Choosing properties and cameras

With two or more cameras, a **Showing** list appears in the top right. Pick:

- **All properties** (or **All cameras** with a single property): everything.
- A property, "(all cameras)": every camera there.
- One camera.
- **Custom…**: tick any mix of properties and cameras, then **Show**.

![The Custom camera picker: West Fork with Water hole and Trail, Clear Creek with Creek crossing and Meadow, North ridge with Ridge, each with a checkbox, and Show and Cancel buttons](images/web-camera-picker.webp)

Everything on the page follows your choice: the forecast, the season log, the patterns and the photos. The browser
remembers it. One model per animal is fitted on all the selected cameras' history together, then each property gets
its own odds from its own weather, sun times and feeder.

### Animals

The buttons under the tabs choose the animal: **All deer**, **Buck**, **Doe**, and **More…** for the rest (turkey,
raccoon, coyote and so on, whatever your cameras have seen). Species come from the built-in starter classifier as
soon as the detector and embedder are installed; without the embedder there's only "any animal". The starter
tells deer from other animals well (about 96% of crops in our test) and knows common visitors such as raccoon, turkey and hog fairly well, but it can't tell bucks from does (every deer is "deer" until you teach it), and at night it sometimes calls raccoons a skunk, armadillo or bear. See [Teach it bucks and does](#teach-it-bucks-and-does) to fix that for your cameras.

### Today

The cards under the animal buttons: today's sunrise and sunset, the approximate **shooting light** (30 minutes before
sunrise to 30 minutes after sunset; *verify with your state*), the moon, the feeder's next drop if you set one up,
and how fresh the newest photo is (if it's more than 3 days old, it's time to pull the cards).

### This week

![This week: a note that the odds are a guide and not legal advice, with a reminder to check your state's regulations; the three best sits for buck at West Fork and Clear Creek, each with date, time, rating, chance and weather; and the week grid with tabs for each property](images/web-best-sits-and-week.webp)

**Best sits** are the best 2-hour windows in the next 7 days for the chosen animal, inside shooting light. Each
shows:

- the property (when your selection covers several),
- a rating against a usual 2 hours of shooting light this season, from *much worse* to *much better than usual*,
  with the multiple (×4.4 means about four times as likely as usual),
- the rough chance of at least one visit in those 2 hours,
- the forecast weather: temperature, air pressure and whether it's rising or falling, wind, rain or clear.

The **week grid** shows every hour of the next 7 days. Each square is colored by how that hour compares with a usual
hour of shooting light: dark blue *much worse*, light blue *worse*, yellow *usual*, orange *better*, red *×2 or more*.
Outlined squares are the best sits. Faded squares are outside shooting light; tick **show night hours** to rate
those too. A ▼ in the hour labels marks a feeder drop. Hover over a square for its details. On the right, each day
gets an overall rating and its weather.

When your selection spans several properties, the tabs above the grid switch between them.

The page leads with "better or worse than usual" rather than raw percentages, because the percentages are rough.
See [what the forecast means](#what-the-forecast-means-and-its-limits).

### Season log

![The season log: a calendar with one square per day shaded by buck visits, people marks and a weekly average, and the day card for one day with an hourly strip, weather, moon and two photos](images/web-season-log.webp)

What the cameras actually recorded. Each square is a day, colored by the number of visits of the chosen animal (the
small number). A **●** marks a day when people were at the spot (the cameras saw a person, or you logged a trip).
Grey means no camera was running. The right column is the average per day for that week.

Click a day to see its hours, the weather, the moon, and the photos of each visit. Click a photo to enlarge it; the
arrow keys step through them. "Model guess 77%" on a photo means the species classifier's confidence; "checked"
photos were confirmed by eye.

A **visit** is a run of photos of the same animal no more than 10 minutes apart (the visit gap, changeable in
[Server settings](#server-and-server-settings)). "Most at once" is the most of that animal in one photo: a minimum
head count, not a herd size.

### Patterns

![Patterns: tiles with photo, visit and camera-day counts; a When to expect what table with each animal's best 2 hours, light, temperature and moon; a time-of-day table; and What moves the odds cards for each animal](images/web-patterns.webp)

The whole season at a glance:

- **When to expect what:** per animal, the number of visits, days seen, the best 2 hours of the day, and the light,
  temperature and moon phase with the highest visit rate. "Best" divides visits by the camera time actually spent
  in each condition, so a common condition doesn't win just by being common.
- **Time of day:** the share of camera days with a visit starting in each hour. 25% at 7a means that animal showed
  up between 7 and 8 am on 1 of every 4 days.
- **What moves the odds:** what the forecast model learned. ×2 means twice as likely as average, ×0.5 half as
  likely. "Since people were there" counts from the last person the cameras saw, or a trip you logged.

### Bucks and photos

**Bucks** (when you have buck photos) compares bucks and does by hour and shows a buck gallery. **Photos** shows the
less common visitors, rarest first. Photos are only visible here, to you: the CheapHunter app and share keys never
get photos.

**How it works**, at the bottom, explains in short how the numbers are made for your data.

## Teach it bucks and does

The **Teach** tab lets you correct the species classifier for your own cameras, in a few minutes on your phone.

<img src="images/web-teach-label.webp" width="390" alt="The Teach page on a phone: bars for 34 bucks, 38 does and 1 fawn labelled, a note that this is enough to train, a cropped animal from a camera, its guess, and big Buck, Doe, Fawn, Deer can't tell, Not a deer, Not an animal and Skip buttons, with an Other species list and Undo">

1. Open **Teach**. It shows one animal at a time, cropped from your own photos: deer first, the ones it is least
   sure about, and only one crop per camera per hour so a burst of near-identical frames doesn't use up your taps.
2. Tap what it is: **Buck** (any antlers, spikes too), **Doe** (head visible, no antlers), **Fawn** (spots),
   **Deer, can't tell** (head hidden or too dark), **Not a deer**, **Not an animal** (leaves, a shadow, the
   feeder), or pick the right animal under **Other species** (it lists only the animals ticked in
   [Animals in your area](#animals-in-your-area)). **Skip** if you're not sure: a wrong label hurts more than a
   missing one. **Undo** takes back the last few taps.
3. The bars show how far you are. **Label at least 30 bucks and 30 does** before you train (it can train from 3
   of each, but expect mistakes). In our test on one real archive, about 100 taps (30-odd bucks and does, plus some "can't tell" and other animals) got roughly 3 of 4 bucks vs does right, and the buck and doe forecasts already matched those from a classifier trained on thousands of labels; 400 taps got a bit better (about 76%). More labels keep helping slowly, and yours may do better or worse: every camera is different.
4. Tap **Train now**. It takes a few seconds on the server and tells you, in plain words, how it did on some of your
   labels it didn't train on. Then every stored photo is relabelled and the visits, the season log and the forecast
   are recounted, in the background.

<img src="images/web-teach-train.webp" width="390" alt="The Train card after training: species now come from the starter plus what you taught it, the test result in plain words, and the Revert to the starter button">

**Revert to the starter** throws away what it learned (your labels stay, so you can train again). Come back now
and then: new photos bring new crops, and more labels make it better.

How it works: the classifier is a small linear layer on BioCLIP image embeddings. Training fits a correction to
that layer on your labels (logistic regression, the same recipe as the export tool, in plain NumPy), with the
starter kept as the baseline, so animals you never label keep the starter's answer. The server stores each crop's
embedding (1 KB per animal box) so relabelling needs no models; photos processed before this version get their
embeddings in the background, a few at a time, when the server has nothing else to do.

Everything stays on your server: the crops are only shown to you (the admin), share keys and the CheapHunter app
never see them, and your labels (in `forecast.db`) and what it learned (`/data/trained_classifier.json`) are in
your backups and never sent anywhere. Sorting photos is all it does: whether an animal is legal to hunt is for
you and your state's regulations to decide.

## Settings

The **Settings** tab holds a set of cards. Everything here needs the admin token.

### Photo source

Where the photos come from: a folder on the server, or cloud storage (Dropbox, Google Drive, OneDrive,
S3-compatible, Backblaze B2). The server only lists and reads photos; it never changes or deletes anything. How to
connect each kind is in the [setup guide](setup-guide.md#2-connect-your-photos).

### Properties

![The Properties card: West Fork, Clear Creek and North ridge, each with a name, note, optional location and its cameras, plus a form for a new property](images/settings-properties.webp)

A **property** groups cameras by where they are. Each property has its own name, a note, an optional location (for
weather and sun times; empty means the default location from Server settings), its own feeder and its own trip
log. Visits never span two properties. New cameras land on the first property; move them under Cameras.

A property is only your own label, note and location. The server doesn't look anything up about land or
landowners.

You can't delete the first property, a property that still has cameras, or one a share key is limited to.

With one property, you can ignore properties entirely.

### Cameras

![The Cameras card: each camera with its folder id, name, property, note, clock setting, offset in hours, optional location and a Save button](images/settings-cameras.webp)

One entry per camera folder. You can set:

- **Name** and **Note**: change instantly. The folder name stays the camera's id.
- **Property**: moving a camera regroups its visits there and uses that property's location.
- **Clock**: how the camera's clock handles daylight saving time. *Follows daylight saving* (it changes with the
  clocks), *stays on daylight time* or *stays on standard time* (it never changes; many trail cameras do this).
- **Offset**: hours to add or subtract if the camera's clock is simply wrong.
- **Location**: optional; filled from photo GPS when the photos have it.

Changing the clock or offset reprocesses every photo from that camera (the detector runs again), so its visits
disappear from the log until that finishes.

### Animals in your area

<img src="images/settings-species.webp" width="600" alt="The Animals in your area card: deer and not an animal always on, a checklist of turkey, coyote, raccoon, fox, bobcat, opossum, skunk, rabbit, squirrel, bird, feral hog, black bear, elk and armadillo with short hints, black bear and elk unticked, and a Save button">

The species the classifier may choose from. Untick the animals that don't live where your cameras are, the same
checklist as in the setup wizard: the classifier then never picks them. The starter classifier is a zero-shot
guesser and mixes up animals it sees badly at night, so a raccoon can come out as a bear, a skunk or an armadillo;
with those turned off, the box gets its next-best guess instead. Deer (bucks, does and fawns) and "not an animal"
are always on. It works the same for the starter, your own `classifier.json` and what you taught on the Teach page.

**Save** relabels every stored animal box from its stored embedding (no models needed) and recounts the photos
whose labels changed, in the background, while the server keeps running; older boxes without an embedding get the
new choice when they are embedded. Only untick what you're sure of: an animal that is turned off but does live
there is counted as something else, while a wrong label at least shows up in the visit log. No range map is looked
up anywhere; the list is yours to set. `SPECIES_OFF` in `.env` only gives the starting value.

### Feeder

![The Feeder card, not in use in the public-land demo: property, an unticked automatic feeder in use box, since date, drop times, burst seconds, and Save](images/settings-feeder.webp)

If a property has an automatic feeder, enter when it started and its drop times. Drops show on the today bar and as
▼ marks in the week grid, and the forecast takes the feeder into account. **Record keeping only**: baiting and
feeding are illegal for hunting in some states and counties, and in many CWD zones. Check your state's rules.

### Visits to the spot

![Visits to the spot: a form with property, date and time, and note, and a list of logged trips (SD card swaps, battery changes, camera checks) with Delete buttons](images/settings-visits.webp)

Log trips the cameras may have missed: card pulls, refills, checking a stand. They count toward "since people were
there", which the forecast uses: it learns from your own photos how visits change in the hours and days after
people were at the spot. People the cameras see count automatically.

### Pair CheapHunter

The QR code the CheapHunter app scans, with the server address and the admin token (hidden until you click
**Show**). **New token** signs out every app and browser that uses the admin token. See
[pairing in the setup guide](setup-guide.md#5-pair-the-cheaphunter-app).

### Share keys

**Share read-only access** gives someone a key that can only **read** what you tick. A share key can never reach
settings, pairing, photos or this web app, and it can't change anything. That limit is built into the server, not a
per-key setting.

![The share keys card: two existing keys (Hunting buddy with Forecast on all cameras, and Neighbor with Forecast and Activity on Clear Creek, showing the state-law notice), and the New share key form](images/settings-share-keys.webp)

For each key you choose:

- **Scopes.** **Forecast**: hourly odds and best sits. **Activity**: the visit and sighting history (never
  photos). New keys get Forecast only.
- **Which cameras.** **All cameras**, or tick properties and cameras. A property covers every camera there,
  including ones you add later. Limits apply to the forecast, visits and sightings.

Click **Make key**. The key and its QR code are shown **once**: the server keeps only a hash of it. Your partner
scans the QR code in their CheapHunter app (Forecast → Pair server).

![A newly made share key: the warning to copy it now, a QR code, who it is for, the URL and the key itself (a made-up example here)](images/settings-new-share-key.webp)

You can rename a key, change its scopes and cameras at any time (it keeps working with the new limits), or
**Revoke** it to cut it off at once. Each key shows when it was made and last used.

> **About the Activity scope.** When you tick **Activity**, the web app reminds you: *Some states restrict sharing
> recent game sightings or trail-camera data during hunting season. You're responsible for following your state's
> laws.* Whether, when and with whom you share is your choice and your responsibility. Activity is off unless you
> tick it.

The same from the terminal: `chforecast share create`, `share list`, `share revoke` (see the
[setup guide](setup-guide.md#6-share-with-someone-optional)).

### Server and Server settings

![The Server card: version, photo source, last check, photo counts, animal spotting ready, species from your own species model, forecast built, and a sign-out button](images/settings-server-status.webp)

**Server** shows what the server is doing: the photo source and when it last looked, how many photos are done,
waiting or failed, whether the detector and classifier are installed, and when the forecast was last built.
**Sign out of this browser** forgets the token in this browser.

![The Detection models card: ready, the credits, and Details opened: both files with their size, SHA-256 and status, where they come from, the credits, the offline way, and a Check the files button](images/settings-models.webp)

**Detection models** is the same card as the setup page's Animal detection step: whether the animal-spotting
models are installed, and a big **Download models** button (about 425 MB, once) with a progress bar and the time
left if they aren't. **Details** shows the file names, sizes and SHA-256 hashes, where they come from (this
project's GitHub release), the credits, and two actions: **Check the files** (compares them with the release's,
a few seconds) and, if a file isn't the release's, **Replace with the release's files**. Files you copied in
yourself are found within a minute; no restart is needed either way
([setup guide, step 3](setup-guide.md#3-install-the-models)).

**Server settings** changes the server's settings without editing files: the default location, the time zone, the
public address
(used in the QR code), how often to check for new photos, the visit gap, the minimum animal confidence, whether to
ignore repeat detections (a bucket or stump the camera keeps mistaking for an animal), the clock setting for new
cameras, and whether to fetch weather. They're saved on the server and apply right away, overriding `.env`
(which only gives the starting values). Changing the visit gap regroups every visit. Changing the minimum
confidence or the repeat filter recounts every photo from the boxes already stored, in the background (photos with
boxes that were never classified at the new value go through the models again). **Recount now** does the same by
hand and shows when it last ran and what changed. Changing the time zone fetches the weather again, works out
dawn, day, dusk and night again, and reprocesses cameras whose clock is set to always-DST or always-standard time
(cameras on local time keep their times). The models stay in the models folder.

## In the CheapHunter app

Pairing is in the [setup guide](setup-guide.md#5-pair-the-cheaphunter-app). After that, the app's **Forecast**
screen shows the same forecast as the web app. It reads only forecast and activity text: never photos.

**Properties and cameras.** The top row picks **All properties** or one property. Once a selection holds two or
more cameras, a second row picks **All cameras** or one camera, like the web app's camera picker. Below them are
the animal buttons, the best sits and the coming week.

<img src="images/app-forecast-camera.webp" width="320" alt="The app's Forecast screen with West Fork and its Water hole camera chosen: the best sits for any deer at that camera and the next 7 days as colored hour squares"> <img src="images/app-forecast-dark.webp" width="320" alt="The same screen in the dark theme">

**Recent activity.** Further down, **Recent activity** lists the last 14 days for the current selection: sightings
per animal and the visits, newest first, each with its time and camera. It's text only, with no photos. It
always starts with the state-law notice, and it loads only when you open it or pull down to refresh: the app never
checks in the background or sends alerts. Admins see it; a share key sees it only if you ticked **Activity** for
that key.

<img src="images/app-activity.webp" width="320" alt="The app's Recent activity screen: the notice that some states restrict sharing recent game sightings or trail-camera data during hunting season and that you're responsible for following your state's laws, then the last 14 days at Clear Creek (doe 55, buck 22, raccoon 11, coyote 5, turkey 5 sightings) and a list of visits with date, time and camera">

**With a share key.** Someone who pairs with a [share key](#share-keys) sees only what that key allows. The
example key "Neighbor" (Forecast and Activity, limited to Clear Creek) gets no property row, only the Clear Creek
cameras, and no Server card, visit logging or web control panel link. The pairing screen names the key and what it
may read.

<img src="images/app-guest.webp" width="320" alt="The app paired with the Neighbor share key: only All cameras, Creek crossing and Meadow to choose from, the animal buttons, the best sits and the next 7 days"> <img src="images/app-guest-key.webp" width="320" alt="The app's Forecast server screen with a share key: key Neighbor, activity and forecast, limited to 1 property, Read-only share, connection Not encrypted (http)">

**When something's wrong.** If you revoke a key, its app says the server no longer accepts it and offers **Pair
again**; it shows no old forecast. If the server can't be reached, the app shows the forecast it saved last time,
marked **Offline** with the time it was saved, and picks up again once the server answers.

<img src="images/app-revoked.webp" width="320" alt="The app after its share key was revoked: The server didn't accept this key. It may have been changed or revoked: pair again, with a Pair again button"> <img src="images/app-offline.webp" width="320" alt="The app with the server stopped: Offline, showing the forecast saved Dec 20, 2026, 3:00 PM; Couldn't reach the server, check your signal and the address; then the saved best sits">

## What the forecast means, and its limits

**What it is.** For each animal with enough history, the server fits a small statistical model of "the chance a
visit starts in this hour". It looks at the time of day, light (dawn, day, dusk, night), the air temperature, the
moon, how long since people were at the spot, and the feeder. Then it applies that model to the hourly weather
forecast from Open-Meteo for each property. The forecast is rebuilt every hour and after new photos.

**How to read it.** The ratings compare an hour or a 2-hour sit with a usual stretch of shooting light this season.
"Much better than usual ×2" means the model expects about twice the usual chance of a visit. The percentages
themselves are rough; trust the comparisons more than the exact numbers.

**Its limits:**

- **It only knows what your cameras saw, where they are.** A deer that passes 50 yards from the camera doesn't
  count. More cameras and more months of photos make it better.
- **It needs history.** An animal needs about a dozen visits before it gets a forecast at all. With a few months of
  data, differences of a few tenths (×1.2 against ×1.4) are noise.
- **It doesn't know** about the rut, crops being cut, hunting pressure next door, predators, or anything else your
  cameras and the weather can't show.
- **Weather forecasts get less reliable** the further out they go, and the forecast inherits that.
- **Camera clocks matter.** A camera whose clock is an hour off shifts every visit. Check the clock settings under
  [Cameras](#cameras).
- **Shooting light is an approximation** (30 minutes before sunrise to 30 minutes after sunset), not your state's
  legal shooting hours.

It's a guide to help you choose when to sit, not a promise that anything will show up.

**No live alerts.** The server builds forecasts from photos after the fact. It never sends "animal there now"
alerts. Several states restrict using trail cameras, especially live-transmitting ones, to take game.

## Regulations

**Check your state's regulations.** You're responsible for following your state's and county's hunting rules,
including seasons, bag limits, legal shooting hours, baiting and feeding rules, and rules on trail cameras, as well
as privacy laws covering anyone your cameras record. The forecasts, ratings and shooting-light times in this app are
estimates, not legal advice; your state's official rules govern. See "Your responsibility" in the
[README](../README.md#your-responsibility).
