# User guide

How to use the web app day to day, one task at a time. The web app is the page at your server's address, for
example `https://forecast.example.com/` or `http://192.168.1.50/`. Not set up yet? Start with the
[setup guide](setup-guide.md). The CheapHunter phone app shows the same forecast on its Forecast screen.

Every screenshot here comes from made-up demo data: three properties ("West Fork", "Clear Creek", "North ridge")
and five cameras, placed in the Gila Wilderness (Gila National Forest, New Mexico), which is public land. The photos
are cartoon animals. The app shots come from an Android emulator paired with a demo server.

**Contents**

- **Getting started**
  - [Find your way around](#find-your-way-around)
  - [Sign in and sign out](#sign-in-and-sign-out)
  - [Your first look at a new server](#your-first-look-at-a-new-server)
- **The forecast and your photos**
  - [Choose properties and cameras](#choose-properties-and-cameras)
  - [Choose the animal](#choose-the-animal)
  - [Read today's bar](#read-todays-bar)
  - [Find the best sits this week](#find-the-best-sits-this-week)
  - [Look back at the season log](#look-back-at-the-season-log)
  - [Look at your photos](#look-at-your-photos)
  - [See the patterns](#see-the-patterns)
  - [Check your cameras and how the numbers are made](#check-your-cameras-and-how-the-numbers-are-made)
- [Teach it bucks and does](#teach-it-bucks-and-does)
- **Settings**
  - [Photo source](#photo-source)
    - [Organize your photos](#organize-your-photos)
    - [Choose the folder](#choose-the-folder) and [change it](#change-the-folder)
    - [How do I know it's working?](#how-do-i-know-its-working)
  - [Add and change properties](#properties)
  - [Rename cameras and fix their clocks](#cameras)
  - [Choose the animals in your area](#animals-in-your-area)
  - [Record a feeder](#feeder)
  - [Log your trips to the spot](#visits-to-the-spot)
  - [Pair the CheapHunter app](#pair-cheaphunter)
  - [Share keys](#share-keys), and [what the person you share with sees](#share-with-someone-they-can-use-the-app-or-the-web-page)
    - [Include photos (opt-in)](#include-photos-opt-in)
  - [Server status, location and time, the server's address, models and expert settings](#status-and-server-settings)
  - [Back up and restore your server](#back-up-your-server)
- [Messages you may see](#messages-you-may-see)
- [In the CheapHunter app](#in-the-cheaphunter-app): cameras, map spots, recent activity, share keys, offline
- [What the forecast means, and its limits](#what-the-forecast-means-and-its-limits)
- [Regulations](#regulations)

## Find your way around

![The top of the web app: a banner of hills, trees and a deer at sunrise with the title CheapHunter Forecast, the view All properties, the section tabs with the camera picker and the cold-to-hot key at their right end, the animal buttons, the today bar with sunrise, shooting light, moon and newest photo, then This week with the three best sits for buck at West Fork and Clear Creek and the week grid for West Fork](images/web-report-hero.webp)

The page is one long report with a row of tabs along the top. Tap a tab to jump to that part:

| Tab | What's there |
|---|---|
| **This week** | The best times to sit in the next 7 days, and an hour-by-hour grid. |
| **Season log** | A calendar of what your cameras actually saw, day by day. |
| **Patterns** | The whole season at a glance: when each animal shows up and what brings it in. |
| **Bucks** | Bucks against does by hour, and a buck gallery (only once you have buck photos). |
| **Photos** | The less common visitors, rarest first. |
| **How it works** | A short explanation of how the numbers are made. |
| **Teach** | Teach it bucks and does on your phone. |
| **Settings** | Everything you can set: cameras, properties, pairing the app, the server. |

The small color bar at the right of the tabs is the key for every chart: **blue is quiet, red is busy**.

**Light or dark:** tap **◐ Theme** in the top right corner. The browser remembers your choice.

<img src="images/web-report-dark.webp" width="480" alt="The same report in the dark theme">

The page works on a phone too: the tabs wrap onto more lines, and the week grid scrolls sideways.

## Sign in and sign out

The browser you set the server up with is already signed in. To use the web app in another browser or on another
device:

1. Open your server's address in the browser.
2. You'll see **Trail-cam forecast** with one box for the **admin token or share key**.

   ![The sign-in screen: a small banner of hills at sunrise with the title CheapHunter Forecast, a note for the server owner on finding the admin token, a note for someone given a share key, one box for either, and a Sign in button](images/web-sign-in.webp)

3. Paste your **admin token** (the one you saved at the end of setup) and click **Sign in**.
4. The report opens. The browser remembers the token, so you sign in once per browser.

Someone gave you a **share key** (it starts with `chs_`)? Paste it in the same box: it opens the
[read-only shared view](#share-with-someone-they-can-use-the-app-or-the-web-page), not the admin pages.

**Lost the token?** On a device that's still signed in, open **Settings → Sharing & access → Pair CheapHunter (admin)** and click
**Copy** under Token (or **Show** to see it first). (No device signed in any more? See
[sign in to the web app](setup-guide.md#4-sign-in-to-the-web-app) in the setup guide.)

**If it says "Wrong token":** the token was mistyped, or someone pressed **New token** since you saved it (that
replaces the old one). Copy it again from a signed-in device, and check you didn't copy a space at either end.

<img src="images/web-sign-in-error.webp" width="440" alt="The sign-in screen after a wrong token: the token box and Sign in button, and the message Wrong token in red">

**To sign out** of one browser (a shared computer, say): **Settings → Status → Sign out of this browser**. It only
forgets the token in that browser. To sign out *everywhere*, make a new token instead
([Pair CheapHunter](#pair-cheaphunter)).

## Your first look at a new server

Right after setup, the report is mostly empty. That's normal: nothing has been counted yet.

![A brand-new server's report: a notice that the animal-spotting models aren't installed yet and 1,708 photos are waiting, today's sunrise, shooting light and moon, no newest photo yet, and a note that there aren't enough visits to forecast yet](images/web-new-server.webp)

What you'll see, and what to do:

1. **"The animal-spotting models aren't installed yet: new photos wait in line."** Press **Download models** in
   **Settings → Advanced → Detection models** ([how](#download-the-detection-models)). Until then, photos wait safely.
2. **"… photos waiting to be processed."** The models are in and working through your photos. The page updates by
   itself as they finish. A few thousand photos can take an hour or more on a small server.
3. **"Not enough … visits to forecast yet (… so far; it takes about 12)."** The forecast needs about a dozen visits
   of an animal before it can say anything. Keep the cameras running. (Rarely: "a visit started in every hour the
   cameras were running" means there are no quiet hours to compare against, so there's no forecast for that animal.)
4. **"LAT and LON aren't set."** There are no sunrise, sunset or weather until you set the default location in
   **Settings → Location & time**.

A typical first day: download the models, check the photo count on **Settings → Status**, then come back once the
photos are done.

## Choose properties and cameras

With two or more cameras, a **Showing** list appears at the right end of the row of tabs. That row stays at the
top of the screen as you scroll, so the list is always in reach (on a phone it's the last line of the row, without
the word Showing). Everything on the page follows it: the forecast, the season log, the patterns and the photos.
Settings and Teach cover every camera, so the list isn't shown there.

1. Click the **Showing** list.
2. Pick one of:
   - **All properties** (or **All cameras** with a single property): everything.
   - A property, "(all cameras)": every camera there.
   - One camera.
   - **Custom…**: a mix of your own.
3. For **Custom…**, tick any properties and cameras, then click **Show**.

   ![The Custom camera picker: West Fork with Water hole and Trail, Clear Creek with Creek crossing and Meadow, North ridge with Ridge, each with a checkbox, and Show and Cancel buttons](images/web-camera-picker.webp)

The browser remembers your choice. One model per animal is fitted on all the selected cameras' history together,
then each property gets its own odds from its own weather, sun times and feeder.

## Choose the animal

The buttons under the tabs choose the animal the whole page is about: **All deer**, **Buck**, **Doe**, and
**More…** for the rest (turkey, raccoon, coyote and so on: whatever your cameras have seen).

1. Click **Buck**, **Doe** or **All deer**, or
2. open **More…** and pick another animal.

Species come from the built-in starter classifier as soon as the detection models are installed; without them
there's only "any animal". The starter tells deer from other animals well (about 96% of crops in our test) and knows
common visitors such as raccoon, turkey and hog fairly well. It can't tell bucks from does (every deer is "deer"
until you [teach it](#teach-it-bucks-and-does)), and at night it sometimes calls raccoons a skunk, armadillo or bear
(fix that with [Animals in your area](#animals-in-your-area)).

## Read today's bar

![The animal buttons All deer, Buck (chosen), Doe and More, and under them the today bar: today's date with sunrise and sunset, the approximate shooting light with a reminder to verify with your state, the moon phase, and how long ago the newest photo came in](images/web-today.webp)

The cards under the animal buttons show, for today:

- **Today:** sunrise and sunset.
- **Shooting light (approx.):** 30 minutes before sunrise to 30 minutes after sunset. *This is an estimate, not your
  state's legal shooting hours: verify with your state.*
- **Moon:** tonight's phase.
- **Feeder:** the next drop, if you [recorded a feeder](#feeder).
- **Newest photo:** how fresh it is. More than 3 days old means it's time to pull the cards (or the photo source
  needs a look: see [Messages you may see](#messages-you-may-see)).

## Find the best sits this week

![This week: a note that the odds are a guide and not legal advice, with a reminder to check your state's regulations; the three best sits for buck at West Fork and Clear Creek, each with date, time, rating, chance and weather; and the week grid with tabs for each property](images/web-best-sits-and-week.webp)

1. Choose the [cameras](#choose-properties-and-cameras) and the [animal](#choose-the-animal).
2. Click **This week**.
3. Read the **Best sits**: the best 2-hour windows in the next 7 days, inside shooting light. Each one shows:
   - the property (when your selection covers several),
   - a rating against a usual 2 hours of shooting light this season, from *much worse* to *much better than usual*,
     with the multiple (×4.4 means about four times as likely as usual),
   - the rough chance of at least one visit in those 2 hours,
   - the forecast weather: temperature, air pressure and whether it's rising or falling, wind, rain or clear.
4. For more detail, look at the **week grid** below: every hour of the next 7 days, one square per hour.
   - Colors: dark blue *much worse*, light blue *worse*, yellow *usual*, orange *better*, red *×2 or more*.
   - Outlined squares are the best sits. Faded squares are outside shooting light.
   - **Hover over a square** with the mouse for that hour's rating, chance and weather.
   - A ▼ in the hour labels marks a feeder drop.
   - On the right, each day gets an overall rating and its weather.
5. Optional: tick **show night hours** to rate the hours outside shooting light too.
6. Selected several properties? The tabs above the grid switch between them.

The page leads with "better or worse than usual" rather than raw percentages, because the percentages are rough.
See [what the forecast means](#what-the-forecast-means-and-its-limits).

**If there are no best sits:** "Not enough … visits" means that animal needs about a dozen visits first. "No
weather forecast yet" means the default location isn't set or **Fetch weather** is off (both in
**Settings → Location & time**).

## Look back at the season log

![The season log: a calendar with one square per day shaded by deer visits, people marks and a weekly average, and the day card for one day with an hourly strip, weather, moon, an Animals spotted row with All picked, a heading naming the day, and its photos](images/web-season-log.webp)

What the cameras actually recorded, day by day.

1. Click **Season log**.
2. Read the calendar: each square is a day, colored by the number of visits of the chosen animal (the small number
   is the count).
   - **●** marks a day when people were at the spot (the cameras saw a person, or you [logged a trip](#visits-to-the-spot)).
   - Grey means no camera was running.
   - The column on the right is the average per day for that week.
3. Click a day. The card beside the calendar shows its hours, the weather, the moon, and the photos of that day's
   visits. A small heading over the photos names the day and what's shown, for example "Photos from Tue Dec 22 ·
   5 visits, all animals". Before you click a day, the card shows the newest day with a visit of the chosen animal
   and says so ("Latest day with deer visits: …").
4. **Animals spotted** lists every animal the cameras saw that day, with its number of visits. **All** comes first
   and is picked each time you open a day: the hours and photos of every visit that day, each named, oldest first.
   Click an animal to see only its hours and photos: that also switches the animal picker at the top to it, and the
   whole page follows, the forecast and the calendar colors. If the animal you chose didn't come that day, the card
   says so (for example "No buck photos on Tue Dec 22") and **Animals spotted** still shows what did.
5. Click a photo to [enlarge it](#look-at-your-photos).

A **visit** is a run of photos of the same animal no more than 10 minutes apart (the visit gap, changeable in
[Detection and counting](#change-how-photos-are-checked-and-counted)). "Most at once" is the most of that animal in one photo: a minimum
head count, not a herd size.

## Look at your photos

Photos are shown here, in your own web app, and in the Season log of the CheapHunter **Android** app paired with
your server. A share key gets them only if you turned on [Include photos](#include-photos-opt-in) for that one key.
The CheapHunter web app (the one iPhone users add to their home screen) shows no photos, on purpose: on an iPhone,
open this web page in Safari to see them.

Photos are fetched by your server, so they show anywhere you open the web app, even if your NAS is home-only. The
browser never links to your photo storage itself: every photo and thumbnail comes through your server, and only
after you sign in with the admin token.

**Photos open fast after the first time.** Thumbnails are kept on your server (a cache), so a page shows them
without asking your photo storage again. The server also makes the thumbnails of every sighting ahead, in the
background, newest first: the banner shows **Making thumbnails: 120 of 2,400 · about 40 min left** while it does,
with a **Cancel** button. It goes gently: one photo at a time, only while no page is loading photos and no new photos
wait for the detector, and no faster than **Background thumbnails (MB/s)** in
[the expert settings](#change-how-photos-are-checked-and-counted). If the server restarts, it carries on where it was.

With a NAS or other connected storage, the server keeps **one connection** to it open and reads every photo through
it (it closes after 15 minutes without use and opens again when needed). It reads only a few photos at once (2 for
SFTP, 4 for the others; **Photos read at once** in the expert settings), so an old NAS isn't swamped. Photos you're
looking at go first, then new photos for the detector, then the background thumbnails.

A photo the server can't fetch right now shows a grey **Photo not available** picture instead of a broken image:
the file was moved or deleted, or the photo source isn't reachable. When no photo can be shown because the photo
source isn't connected (its setting was lost, the NAS is off, or the connection was paused), one notice says so
under the tabs: **Photos can't be shown: the photo source isn't connected. Set it in Settings → Photos → Photo source.**

The first time a photo is shown, your server fetches it from your photo source, which can take a few seconds (an
older NAS, say). Until it's there, its box says **Loading…**. Once seen, a thumbnail shows at once.

**Enlarge a photo:**

1. Click any photo: in a season-log day, in **Bucks** or in **Photos**. One click is enough.
2. It opens large, with its time and camera underneath. While the full-size photo is on its way, the viewer says
   **Loading photo…**, and after about 8 seconds **Still fetching from your photo source…**. The next photo is
   fetched ahead while you look.
3. Step through the visit with **‹** and **›** (or the arrow keys). You don't have to wait for a photo to load
   before you step on: the viewer shows the one you stopped at.
4. Close it with **×**, the Escape key, or a click on the dark background.

![The photo viewer over the dimmed page while a photo loads: a spinner, the words Loading photo…, the caption 2:18 am to 2:22 am, Meadow, 1 of 4, a close button and a next button](images/web-photo-loading.webp)

![A photo opened large over the dimmed page: a cartoon buck on grass, with the caption 2:21 am to 2:25 am, Water hole, 1 of 1, and a close button](images/web-lightbox.webp)

"Model guess 90%" on a photo is how sure the species classifier is. Photos marked "checked" were confirmed by eye
on the [Teach](#teach-it-bucks-and-does) page.

**Bucks** shows when bucks and does come by, hour by hour, and a gallery of buck visits, newest first. It appears
once there are buck photos (after you [teach it bucks and does](#teach-it-bucks-and-does)). Click **Show more** under
a gallery for older ones.

![The Bucks section: a bar chart of days with a buck or doe visit starting in each hour, and the first row of buck photos, each with its model guess, date, time and temperature](images/web-bucks.webp)

**Photos** shows the less common visitors, rarest first, a gallery per animal. Every visit of every animal is in
the season log too.

![The Photos section: coyote visits, fourteen cartoon coyote photos with their model guess, date, time and temperature, and a Show more button](images/web-photos.webp)

## See the patterns

![Patterns: tiles with photo, visit and camera-day counts; a When to expect what table with each animal's best 2 hours, light, temperature and moon; a time-of-day table; and What moves the odds cards for each animal](images/web-patterns.webp)

Click **Patterns** for the whole season at a glance:

- **The tiles** at the top: photos, visits and camera days counted so far.
- **When to expect what:** per animal, the number of visits, days seen, the best 2 hours of the day, and the light,
  temperature and moon phase with the highest visit rate. "Best" divides visits by the camera time actually spent
  in each condition, so a common condition doesn't win just by being common.
- **Time of day:** the share of camera days with a visit starting in each hour. 25% at 7a means that animal showed
  up between 7 and 8 am on 1 of every 4 days. Bold is that animal's best hour.
- **What moves the odds:** what the forecast model learned. ×2 means twice as likely as average, ×0.5 half as
  likely. "Since people were there" counts from the last person the cameras saw, or a trip you logged.

## Check your cameras and how the numbers are made

Near the bottom of the report, **Cameras** lists every camera with its property, its folder, its photo count, its
newest photo and its clock setting. A camera whose newest photo is days old may have a full card or a dead
battery. To rename a camera or fix its clock, see [Cameras](#cameras) in Settings.

![The Cameras list: Creek crossing, Meadow, Ridge, Trail and Water hole, with their property, folder, number of photos, newest photo and clock setting](images/web-cameras.webp)

**How it works**, at the very bottom, explains in a few lines how the numbers are made from your own data: how many
camera hours the model was fitted on, how visits are counted, where the weather comes from, and your
responsibilities.

![How it works: a list explaining the model, the season log, photo times and camera clocks, how animals are found, what a visit is, light and moon, weather from Open-Meteo, rates, no live alerts, and your responsibility](images/web-method.webp)

## Teach it bucks and does

The **Teach** tab lets you correct the species classifier for your own cameras, in a few minutes on your phone.
It's the only way to get bucks and does apart: the built-in starter calls every deer just "deer".

**Before you start:** the detection models must be installed (**Settings → Advanced → Detection models**), and your photos
processed.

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

**What you'll see afterwards:** **Buck** and **Doe** get their own forecasts, and the [Bucks](#look-at-your-photos)
section appears.

**Revert to the starter** throws away what it learned (your labels stay, so you can train again). Come back now
and then: new photos bring new crops, and more labels make it better.

**If it doesn't work:**

- *"Nothing to label yet"*: no photos have been processed with the models yet. Check **Settings → Status**: are
  the models installed, and are the photos done?
- *"Nothing left to label right now"*: you've seen every crop. New photos bring more.
- *The test result is poor* (it often mixes up bucks and does): label more, especially the side you have fewer of (often bucks),
  and use **Skip** for anything unclear.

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

The **Settings** tab is one page in sections. The list on the left (on a phone, the row of buttons at the top) jumps
to each section, and the address follows it (`#settings/location`, say), so you can bookmark one. Everything here
needs the admin token.

![Settings on a computer: the list of sections on the left, and the Status and Photos sections, each a column of cards](images/settings-overview.webp)

| Section | What's in it |
|---|---|
| **Status** | What the server is doing: version, photo counts, whether the models are ready, and **Sign out of this browser**. |
| **Photos** | Where the photos come from ([Photo source](#photo-source)). Folded under it, **Keep photos on this server**: a USB drive, the SFTP inbox and SD cards ([setup guide](setup-guide.md)). It opens by itself once one of them is in use, and then an **Import** card shows each copy as it happens. |
| **Cameras & properties** | [Properties](#properties), [Cameras](#cameras), the [Feeder](#feeder) and your [visits to the spot](#visits-to-the-spot). |
| **Location & time** | The [time zone and the default location](#set-the-location-and-time-zone), the clock for new cameras, and weather on or off. |
| **Animals** | [The animals in your area](#animals-in-your-area). |
| **Sharing & access** | The [server's address](#change-the-servers-address), [pairing the CheapHunter app](#pair-cheaphunter) and [share keys](#share-keys). |
| **Backup & restore** | [Back up, restore, or bring in results from another server](#back-up-your-server). |
| **Advanced** | Folded until you open it: [how photos are checked and counted](#change-how-photos-are-checked-and-counted) and the [detection models](#download-the-detection-models). It's open by itself while the models still need downloading. |

### Photo source

Where the photos come from: a folder on the server, your own server or NAS (SFTP, SMB, WebDAV), Nextcloud or
ownCloud (an app password or a share link), S3-compatible or Backblaze B2 storage (a key for one bucket),
or Google Drive or OneDrive (read-only sign-in). Only services where you can give limited, cancellable access are
offered ([why only these?](sources.md#why-only-these)). To find and check photos the server only lists and reads
them; it never changes or deletes anything. A read-only login or key is the default and the safest choice: then
everything works except [Upload photos](#upload-photos) and moving loose photos into a folder, which say why they
can't write there. To use them, give the login or key read, write and delete in that folder or bucket only, keep a
backup, and if you're unsure use a separate folder or bucket ([Write access](sources.md#write-access-for-upload-photos)). Google Drive and
OneDrive stay read-only, so uploads can't be saved there. How to connect each kind is in the [setup guide](setup-guide.md#2-connect-your-photos).

A connection made with an older version to a service that's no longer supported (Dropbox, MEGA, FTP, ...) shows a
notice in this card and on the Server card: it's no longer read from, your photos already on the server stay, and
**Remove its saved sign-in** deletes it. A Google Drive or OneDrive sign-in with more than read access says **needs
reconnecting (read-only)** ([details](sources.md#connections-from-before)).

#### Organize your photos

Put **one folder per camera**, named after the camera, and put that camera's photos (or its dated folders) inside
it. Then choose the folder that **holds** the camera folders as the photo source:

```
Trailcams/            <- choose this one
├── Creek stand/
│   ├── 2026-10-03/
│   └── 2026-10-04/
└── North ridge/
    └── IMG_0001.JPG
```

The folder name becomes the camera's name (you can rename a camera later in [Cameras](#cameras)). Avoid:

- **Loose photos at the top** (right in `Trailcams/`): they aren't a camera's, so they wait, unread, until you
  pick their camera in [Folders & cameras](#folders--cameras).
- **An extra wrapper folder above the camera folders** (`Trailcams/Backup/Creek stand/...` with `Trailcams` chosen):
  everything would be read as one camera named after the wrapper. Choose the wrapper itself instead.
- **Date folders at the top** (`Trailcams/2026-10-03/`): they're not a camera's either, so they wait the same way.

#### Choose the folder

**Choose folder** (or connecting new storage) opens the folder picker. Next to its camera preview it repeats the
rule above.

![The folder picker: the path you're in, "0 photos right in this folder · 1 folder inside", the folder Trailcams with Open ›, and the buttons Use '/photos' (this folder) and Close](images/settings-folder-picker.webp)

1. **Open ›** on a folder's row goes into it. **‹ Up**, or a name in the "You're in" path, goes back.
2. When you're in the folder that holds your camera folders, press **Use '…' (this folder)**. The button always names
   the folder it will use: the one you're in, not one in the list.
3. The page shows how the photos would be read as cameras: "2 cameras found: Creek Stand (10,230 photos) · North
   Ridge (8,610 photos)". Date folders and loose photos at the top show as **Main camera**: they wait until you pick
   their camera in Folders & cameras. On a big cloud folder it
   takes a quick look only, and the numbers end in "+".
4. If everything is inside one more folder, it asks **Did you mean the '…' folder?** and how the photos inside it
   would be read. **Use '…' instead** opens that folder and shows its cameras.
5. If the cameras look right, press **Use '…' as photo source**.

![After pressing Use on the folder above: "Camera found: Trailcams (18,840 photos)" and the question "Did you mean the 'Trailcams' folder?", with a Use 'Trailcams' instead button](images/settings-folder-picker-wrapper.webp)

#### Change the folder

Switching to another folder when photos are already processed first says what happens to them. The server stores
each photo by its place inside the photo folder and its size, and matches the new folder's photos the same way:

- "All 18,840 processed photos are found in this folder; nothing will be processed again." The new folder holds the
  same photos at the same places (for example the same folder reached another way, or after restoring a backup).
- "18,840 processed photos aren't in this folder (their results stay, but their photos won't show). 18,840 new
  photos will be processed." Photos in a new place look new to the server.

On a big cloud folder the page only looks at part of it, and the numbers say "at least".

When the new folder is **exactly one level** above or below the old one (you had chosen a wrapper folder and now
choose the folder inside it, or the other way round), the page offers **Keep their results**, ticked already: the
photos already processed are moved to their place in the new folder, matched by name and size, and nothing is
processed again. Their cameras follow the new folders (a wrapper read as one camera becomes the cameras inside it),
their sightings and visits are kept and regrouped, and cameras left empty are removed. A new camera keeps the
settings (property, location, clock) of the camera its photos came from. **Process them again from this folder**
reads them as new photos instead.

Results can't be kept when the move would put cameras from **different properties** into one camera, for example
"Creek stand" on Home and "Ridge" on Lease both inside a folder that would now be read as one camera. A camera
belongs to one property, and anyone you shared only Home with could otherwise see the Lease photos. The page greys
out **Keep their results** and says which cameras clash. Put each camera's photos in its own folder, or switch and
let the photos be processed again.

![The folder inside, Trailcams, with Creek stand and North ridge: "2 cameras found", the note that 18,840 processed photos aren't in this folder, and the choice to keep their results](images/settings-folder-picker-preview.webp)

#### How do I know it's working?

The top of the **Photo source** card says what the server is doing right now, in one line. It updates by itself
every few seconds while the card is on screen.

![The Photo source card while the server spots animals in new photos: a progress bar, photos done, waiting and failed, the speed, a rough time left and the last and next check](images/settings-photo-source-working.webp)

| The card says | What it means |
|---|---|
| **Looking for new photos on** your storage… | The server is listing your folder or storage for new photos. On a big folder this can take a minute or two. |
| **Copying photos: 1,234 of 18,840** | An SD card or SFTP upload is being copied onto the server (see the Import card). |
| **Spotting animals: 5,600 of 18,840** (about 2 h 10 min left) | The detection models are checking new photos. The bar shows this run. **Speed** is photos a minute, and **Time left** is a rough guess from the last five minutes. Right at the start it says **working out time left…** |
| **Up to date: checked 3 min ago, next check in 2 min.** | Every photo has been checked. The server looks for new ones every 5 minutes (**Check for new photos every** in Settings → Advanced → Detection and counting). |
| **Waiting for Animal spotting** | Photos were found, but the detection models aren't installed yet. Nothing is lost: they wait in line. **Go to Download models** takes you to the [Detection models](#download-the-detection-models) card. |
| **Paused:** … | The server doesn't read this source right now, with the reason (a share link whose warning needs accepting again, or a connection that's no longer supported). |
| **Couldn't check** your storage | The last look failed. **Problem** says why in plain words, with the server's own message after **Details**. It tries again at the next check. |

The **Photos** line counts every photo on the server: **done** (checked), **waiting** (in line) and **failed**
(couldn't be read after three tries, for example a damaged file). Failed photos are tried again when the server
starts, when you choose another photo folder and when your storage answers again after a problem. A photo already
done never turns failed because its file can't be read: it keeps its results.

![The Photo source card while photos wait for the detection models, with the Go to Download models button](images/settings-photo-source-models.webp)

The banner under the tabs shows the same numbers on every page while photos wait, with a thin progress bar:

![The page banner: photos waiting, about how long is left and the speed, with a thin progress bar](images/web-banner-progress.webp)

When more than one thing runs at once, the card and the banner show each on its own line with its own small bar:
what it's doing, how far it is and about how long is left. For example:

- **Spotting animals: 1,240 of 18,840 · about 2 h left (≈95/min)**
- **Rebuilding thumbnails: 32 of 48 · about 1 min left**
- **Making thumbnails: 120 of 2,400 · about 40 min left** (made ahead in the background: [Look at your photos](#look-at-your-photos))
- **Checking storage: 9,000 of 18,840 · about 4 min left** ([Sync photos with storage](#sync-photos-with-storage))
- **Syncing photos with storage**
- **Copying from SD card…** (or **Copying from the SFTP inbox**)
- **Bringing in results: 600 of 2,400 · about 3 min left** ([Bring in results](#bring-in-results-from-another-server))

The time left is a rough guess from the last few minutes. Right at the start a line says **working out time left…**

![The page banner with three lines, each with a thin bar: spotting animals, checking photo links and bringing in results, each with how far it is and about how long is left](images/web-banner-jobs.webp)

#### Folders & cameras

**Settings → Photos → Folders & cameras** shows every storage the server reads (it reads them all at the same
time), each in a box headed with where it is: **On your NAS (SMB)**, **On S3**, **On this server**. Each folder shows
its storage in front of its name (**NAS › creek**), so look-alike folders on two storages aren't mixed up.

- **Tick** the folders that hold trail-camera photos; an unticked folder isn't read.
- **Pick the camera** each folder is from: one that's here, **New camera "…"** named like the folder, or **New
  camera…** with your own name.
- **Save will do this:** lists what **Save changes** will do, with the storage (**NAS › WaterHole2 → Water hole**).
  Photos that move keep their results. Nothing changes until you press **Save changes**: while picks wait, the
  card says **Not saved yet** and the button counts them (**Save 2 changes**). It says **Saving…** while the server
  works, then a message says it's saved, or why not.
- **Loose photos at the top** of a storage (and dated folders there, and a memory card's `DCIM/100MEDIA` folders
  there) aren't a camera of their own: their row says **no camera yet** and they aren't read until you pick their
  camera. Each storage's top waits for its own pick: picking a camera for the top of one storage doesn't decide it
  for another. A real folder named `main` is a camera folder like any other. If the top holds no photos any more
  (you moved them into a camera folder), it has no row.
- **Move loose photos into a folder:** when you add a storage (or press **Look for loose photos** in its box), the
  server counts the loose photos and trail-cam videos at its top and offers to move them into a new folder you
  name (as a camera you pick) or into a camera folder you already have, so you can sort them later. Videos move
  along but aren't checked for animals. Only with your yes, after the write warning; each file is copied, checked,
  then the original deleted (so the login needs delete there), and nothing is lost if it stops partway. Step by step:
  [Loose photos at the top](install/tidy/README.md).
- **Moved your photos?** Photos you move inside a storage (from the top into a camera folder, or from one folder to
  another) keep their results and count once: the server finds each by its file name and size, or, when your file
  manager renamed it on the way (`IMG_0002 (1).JPG`), by its content. Look-alikes (another photo with the same name
  and size) are never taken for it. Only its records change; your files are never touched. Photos read by an older
  version have no fingerprint of their content yet: after an upgrade the server reads them once more to make one,
  slowly and only while it has nothing else to do, and the card says how far it got ("Fingerprinting older photos
  so moved ones are recognized: 12,300 of 37,000"). The line goes when it's done. It only reads your photos.
- **Renamed a camera folder?** (`Ridge` became `Ridge stand` in the storage) It stays the same camera, with its
  name, property, location, clock and share keys; new photos in the renamed folder count there too. A camera you
  never renamed in the app takes the new folder's name (`Ridge Stand`); a name you gave it stays. Photos moved
  into a folder that's already a camera go to that camera.
- **A storage that can't be read** (a drive unplugged, a share not mounted, a folder the server may not open) says
  so, and nothing is taken for deleted meanwhile. Hidden files (a Mac's `._IMG_0001.JPG`) aren't photos and are
  left out.
- **Removing a storage, or photos in Sync,** keeps the copies of those photos on another storage counted: each
  counts there now.
- **The same folder on two storages** (say a cloud copy of your NAS) is one camera: pick a camera for it on one
  storage and the copy follows, and a photo in both is counted once. To keep a copy apart, pick another camera
  for it on its own storage.
- **Add a storage** reads one more place too; its folders start ticked.
- In each box: **Make default**, **Stop reading** (or **Read again**) and **Remove…** (keep or remove the photos
  already here). A storage that isn't answering says so; the others are read as usual.

With more than one storage, one is the **default** (marked **Default**): new SD-card imports, SFTP-inbox photos and
uploads go there, into a folder per camera and date, as if you had copied them yourself. If it's removed or stopped,
the next storage that can take writes becomes the default and a note at the top of the card says so. If the default
can't take the photos (read-only, not answering, or its write warning isn't accepted yet), they wait safely on this
server and the card says why. Details: [Several storages at once](sources.md#several-storages-at-once).

![Folders & cameras: three storages (on this server, a NAS share that is the default, and an S3 bucket that isn't answering), each folder named with its storage and the camera picked for it, the NAS's loose photos at the top with no camera yet, what Save will do, "Not saved yet" and the button Save 2 changes](images/settings-folders.webp)

The offer to move loose photos into a folder, and what it says when it's done:

![A storage box headed On your NAS (SMB): "We found 214 photos and 12 videos at the top of this storage that aren't in a camera folder", what they are and their dates, Move them into a new folder named Unsorted with a new camera of the folder's name, the note that each file is copied, checked and then the original deleted, and the buttons Move 214 photos and 12 videos and Leave them where they are](images/settings-folders-tidy-offer.webp)

![The same box after the move: Done, 211 photos and 12 videos moved into the Unsorted folder and read as that camera, results kept, two photos that couldn't be moved and are still at the top with the reason for each, and an OK button; the new folder now listed with its camera](images/settings-folders-tidy-done.webp)

#### Sync photos with storage

At the bottom of the **Photo source** card, **Sync photos with storage** makes the server's photos match your
storage. Use it when photos were deleted or lost, after you move to other storage (a drive died, so you put the
photos on an SFTP server or a NAS by hand), after you restore a backup or bring in results, or when thumbnails look
wrong. It works in two steps, and nothing changes until you press **Sync now**.

**1. The check.** The server empties the thumbnail cache (pages make thumbnails again as they need them) and lists
your storage for file names and sizes only. No photo is downloaded, so it's quick even on a slow NAS. With **Also
make thumbnails for the newest photos now** ticked, it then makes thumbnails for the photos the pages show first (a
few dozen at most, slowly, so an old NAS isn't swamped). Its progress shows at the top of the card, and **Cancel**
stops it. At the end it says, for example, **18,840 photos in storage: 18,838 already here, 0 new, 0 changed size ·
2 here but no longer in storage**. **Here but no longer in storage** and **Photos that changed size** open lists of
their file names.

**2. The preview.** Each folder at the top of your storage is one camera (loose photos and dated folders, such as
`10-03-2026`, are **Main camera**, which is only read once you pick it). Next to each folder, pick its camera:

- a camera that's here already, to keep its name, property, location and clock (for example the new `RidgeCam`
  folder holds the photos of your old **Ridge stand** camera), or
- **New camera "…"**, named like the folder.

Below the folders the card says what **Sync now** will do, and it follows your picks:

- Photos that are no longer in your storage are removed from the server, with their sightings. Visits are worked
  out again from what's left.
- New photos, and photos whose size changed, are added and checked for animals.
- Photos already here whose folder you gave to another camera move to that camera. Their results stay, and nothing
  is checked again (their times are worked out again if that camera's clock setting differs).
- Cameras left with no photos are removed, unless an SD card is assigned to one. They leave share keys too.

New photos that show up later in a folder you gave to a camera land on that camera, and **Upload photos** saves
that camera's photos into that folder.

Photos are matched by their place in the folder and their size. When the new storage has the same folders and
files as the old one, they're found, and nothing is removed or checked again. Photos put under other folder names
look new: their old entries are removed, and they're checked for animals again.

**Sync now** asks you to confirm before it removes anything. It never removes anything when the storage couldn't
be listed. If your storage has none of the photos the server knows (an empty or wrong folder looks just like that),
you also have to tick **Yes, remove them all**. A check is good for 30 minutes and for the photo source it was
made of: after that, or after you change the photo source, check again. With more than one storage, pick which one to check first (**Storage**). Your storage itself is never changed.

![The Photo source card after a check of the storage: the counts, the list of photos no longer in storage, and each folder with the camera it belongs to](images/settings-photo-check.webp)

### Upload photos

**Settings → Photos → Upload photos** (or **Upload photos** on the Photos tab) adds photos from your computer: pick
photos or a whole SD card's folder (or drag them in), pick the camera, and press **Upload**. They're saved into
your photo storage, in that camera's folder, and checked for animals like every other photo. Each photo shows a
bar while it's sent, and at the end a summary such as "42 added, 3 already there, 1 not a photo". The CheapHunter
app has the same button when it's paired as admin. Share keys can never upload.

While a big batch goes, the card shows how many are done, how much is sent of the total, the speed and about how
long is left. Keep the page open until it's done; **Stop** keeps the photos sent so far. Pick the same photos again
later and only the ones not there yet are sent.

<img src="images/settings-upload-progress.webp" width="600" alt="The Upload photos card while 40 photos go to the camera Creek crossing: Uploading to camera creek, 12 of 40, 12 added, an orange bar, 11 MB of 37 MB at 1.5 MB/s with under 2 min left, the two photos being sent with their own bars, a Stop button and Keep this page open until it's done">

<img src="images/settings-upload-done.webp" width="600" alt="The Upload photos card when it's done: 40 added, and the new photos are being checked for animals now">

With more than one storage, **Save to** picks where they go: each camera's photos go to the storage that
already has them, otherwise to the [default storage](#folders--cameras).

The first time you upload to a storage you're asked to accept a warning: the server will **write** there, so keep a
backup and, if you're unsure, give the server a separate folder or share. An upload never overwrites or deletes anything. If
your storage is read-only (Google Drive, OneDrive, a shared link, a folder on the server's computer), the card says
so instead. With a read-only login or key on your own storage it says so too: give it read, write and delete in that folder only
([Write access for Upload photos](sources.md#write-access-for-upload-photos)). Step by step: [Upload photos](install/upload/README.md). The full warning:
[Giving the server write access](write-access.md).

### Properties

A **property** groups cameras by where they are. Each one has its own name, a note, an optional location (for
weather and sun times), its own feeder and its own trip log. Visits never span two properties. With only one place,
you can ignore properties entirely: everything starts on the first one.

![The Properties card: West Fork, Clear Creek and North ridge, each with a name, note, optional location and its cameras, plus a form for a new property](images/settings-properties.webp)

**Add a property:**

1. Open **Settings → Cameras & properties**. The **Properties** card is the first one.
2. Under **New property**, type a name, like "River farm".
3. Optional: type its latitude and longitude (see below). Leave both empty to use the default location from
   **Settings → Location & time**.
4. Click **Add**. It appears in the list above.
5. Move cameras onto it in the [Cameras](#cameras) card: new cameras always land on the first property.

**Rename it, add a note or change its location:** change the fields on its row and click **Save**.

**Delete it:** click **Delete** on its row and confirm. You can't delete the first property, a property that still
has cameras (move them first), or one a share key is limited to: then **Delete** is greyed out and the row says why.

**Not saved yet:** the Properties, Cameras, Feeder and Location and time zone cards only change things when you
press that row's **Save**. Until then the row says **Not saved yet** and its **Save** is ringed. Going to another
tab, reloading or closing the page with changes not saved asks first.

**Finding the latitude and longitude without any tools:** in your phone's map app, press and hold on the spot (a
point near the middle of your cameras is enough). The app shows two numbers like `33.30, -108.45`: the first is the
latitude, the second the longitude (negative west of Greenwich, so every US longitude starts with `-`). Two
decimals is plenty: weather is fetched for a point rounded to about 10 km anyway.

**Paste both at once:** copy the numbers from Google Maps (or another map app) and paste them into either box:
both boxes fill. It takes `33.30, -108.45`, `33.30 -108.45`, `33.3° N, 108.45° W`, `33°18'00.0"N 108°27'00.0"W`, a
`geo:` link or a Google Maps link with the spot in it. This works for camera locations, properties, the default
location in **Server settings** and the setup wizard. If the numbers look swapped (longitude first), nothing is
filled and the box says so: latitude comes first.

A property is only your own label, note and location. The server doesn't look anything up about land or
landowners.

### Cameras

Every camera folder in your photo source becomes a camera here by itself: there's nothing to add. This card lets
you fix up each one.

![The Cameras card: each camera with its folder id, name, property, note, clock setting, offset in hours, optional location, optional facing and field of view, and a Save button](images/settings-cameras.webp)

**Give a camera a friendly name:**

1. Open **Settings → Cameras & properties → Cameras**. Each camera is listed by its folder name in bold (`water`, `creek`, ...).
2. Type a **Name**, like "Water hole", and an optional **Note** ("on the oak, facing north").
3. Click **Save**. Names and notes change at once. The folder name stays the camera's id.

**Move it to another property:** pick the property in **Property** and click **Save**. Its visits are regrouped
there, and it uses that property's location for sun times and weather.

**Fix its clock:** trail cameras are often wrong about the time, and that shifts every visit.

1. Pick the **Clock** setting that matches the camera:
   - *Follows daylight saving*: it changes with the clocks in spring and fall.
   - *Stays on daylight time* or *stays on standard time*: it never changes (many trail cameras do this).
2. If it's simply off, put the hours to add or subtract in **Offset** (`-1`, `0.5`, ...).
3. Click **Save**. Changing this updates photo times in seconds; photos aren't processed again. The camera's visits,
   dawn/day/dusk/night and the forecast follow the new times; the Photo source card shows the progress.

To check a camera's clock: take a photo of your phone's clock with it, and compare the time on the photo.

**Location (optional):** leave it empty, that's fine. A camera's own location is only a record (it's filled in from
the photos when they carry GPS). Weather and sun times always come from the camera's **property**, or the default
location if the property has none.

**Facing and field of view (optional):** which way the camera looks, and how wide, so you remember what it covers.

- **Facing** is the way it points. Drag its slider, or type the degrees in the box next to it: they move together.
  The number starts at north and turns right (clockwise): `0` is north, `90` east, `180` south and `270` west. A
  phone's compass app gives the number: stand behind the camera and point the phone the way the camera looks.
- **Field of view** is how wide it sees, in degrees (`1` to `360`). Most trail cameras see about 40 to 60 degrees;
  the camera's manual or box usually says.

The small compass next to them shows both as you go: a cone as wide as the field of view, with a line up its middle
pointing the way the camera faces (north is up). The words under each slider (*faces east (E)*, *sees 50° wide*)
say the same. The web app has no map; the compass stands in for one, so nothing is fetched from a map service.

Each starts as *not set* (greyed out). Touching its slider, typing a number or ticking **Set facing** / **Set field of
view** sets it; unticking clears it again. With a facing but no field of view, the cone is drawn dashed at a typical
width. Like the location, these are records only: changing them doesn't process anything again, and a share key
never sees them. In the CheapHunter app, a map spot linked to this camera can copy them, or save its own here
([In the CheapHunter app](#in-the-cheaphunter-app)).

### Animals in your area

<img src="images/settings-species.webp" width="600" alt="The Animals in your area card: deer and not an animal always on, a checklist of turkey, coyote, raccoon, fox, bobcat, opossum, skunk, rabbit, squirrel, bird, feral hog, black bear, elk and armadillo with short hints, black bear and elk unticked, and a Save button">

The species the classifier may choose from. The starter classifier is a zero-shot guesser and mixes up animals it
sees badly at night, so a raccoon can come out as a bear, a skunk or an armadillo. Turn off the animals that don't
live where your cameras are, and it never picks them.

1. Open **Settings → Animals**. It's the same checklist as in the setup wizard.
2. **Untick** the animals that don't live there (no bears, say, or no armadillos). Deer (bucks, does and fawns) and
   "not an animal" are always on.
3. Click **Save**. It says **Saved**.

**What happens next:** every stored animal box is relabelled in the background (no models needed) while the server
keeps running; boxes those animals had get the next-best guess. Older boxes without an embedding get the new
choice when they are embedded. It works the same for the starter, your own `classifier.json` and what you taught
on the Teach page.

**Only untick what you're sure of:** an animal that is turned off but does live there is counted as something
else, while a wrong label at least shows up in the visit log. Not sure? Leave it ticked. No range map is looked up
anywhere; the list is yours to set. (`SPECIES_OFF` in `.env` only gives the starting value.)

### Feeder

![The Feeder card, not in use in the public-land demo: property, an unticked automatic feeder in use box, since date, drop times, burst seconds, and Save](images/settings-feeder.webp)

If a property has an automatic feeder, the forecast can take its drop times into account. **Record keeping only**:
baiting and feeding are illegal for hunting in some states and counties, in many CWD zones and on many public lands.
Check your state's rules before you put one out. (The demo is on public land, so its feeder is off.)

1. Open **Settings → Cameras & properties → Feeder**.
2. Pick the **Property** it's on (with several properties).
3. Tick **Automatic feeder in use**.
4. **Since**: the date you started it.
5. **Drop times**: the times it throws, separated by commas, like `06:30, 17:00`.
6. **Burst**: optional, how many seconds it runs.
7. Click **Save**.

**What you'll see:** the next drop on the [today bar](#read-todays-bar), and ▼ marks in the week grid's hour
labels. To stop, untick **Automatic feeder in use** and **Save**.

### Visits to the spot

![Visits to the spot: a form with property, date and time, and note, and a list of logged trips (SD card swaps, battery changes, camera checks) with Delete buttons](images/settings-visits.webp)

Deer notice when people have been around. The forecast learns from your own photos how visits change in the hours
and days after people were at the spot. People the cameras see count by themselves; log the trips they missed: card
pulls, refills, checking a stand.

1. Open **Settings → Cameras & properties → Visits to the spot**.
2. Pick the property (with several properties).
3. Set the date and time you were there.
4. Optional: a note, like "SD card swap".
5. Click **Add**. It appears in the list below, and the day gets a **●** in the [season log](#look-back-at-the-season-log).

Logged the wrong one? Click **Delete** on its row.

### Pair CheapHunter

The QR code the CheapHunter app scans, with the server address and the admin token (hidden until you click
**Show**). **New token** signs out every app and browser that uses the admin token. When the token is set in the
server's `.env` file (`API_TOKEN`), **New token** is greyed out: change it there and restart the server. See
[pairing in the setup guide](setup-guide.md#5-pair-the-cheaphunter-app).

### Share keys

**Share read-only access** gives someone a key that can only **read** what you tick. They can use it in the
CheapHunter app or on this web page ([below](#share-with-someone-they-can-use-the-app-or-the-web-page)). A share
key can never reach settings, pairing or the admin pages, and it can't change anything. That limit is built
into the server, not a per-key setting. Photos are off unless you turn on [Include photos](#include-photos-opt-in)
for that key. You can make the same keys in the CheapHunter app (below).

For each key you choose:

- **What they can see.** **Forecast**: hourly odds and best sits. **Activity**: the visit and sighting history
  (as text). **Include photos**: the photos of those visits (off unless you tick it and accept its warning; needs
  Activity). New keys get Forecast only.
- **Which cameras.** **All cameras**, or tick properties and cameras. A property covers every camera there,
  including ones you add later. Limits apply to the forecast, visits and sightings.

The key is shown **once**: for safety the server keeps only a scrambled copy (a hash) of it, so it can't show it
again. Lost it? Make a new one for the same person (below).

#### Make a key in the web control panel

The **Share read-only access** card lists every key as one row: its name, what it can see, and when it was last
used. Click a row to open it; one row is open at a time.

1. Open **Settings → Sharing & access**, find **Share read-only access** and click **+ New key**.
2. Under **Who it's for**, type a name, e.g. *Neighbor*.
3. Keep **Forecast** ticked. Tick **Activity** only if you mean to share recent visits and sightings: the state-law
   note opens, and Activity turns on only when you click **Turn on** (**Cancel** leaves it off).
4. Want them to see photos too? Tick **Include photos** (see [below](#include-photos-opt-in)). Most people can
   leave it off.
5. Keep **All cameras**, or untick it and tick properties or cameras.
6. Click **Create key**.

   ![The share keys card: + New key, the new key form open (Who it's for Cousin, Forecast and Activity ticked with the state-law note, All cameras, Create key), and the Hunting buddy and Neighbor rows below](images/settings-share-keys.webp)

7. The row says **Key made for** the name, and shows the key in a big box. Hand it over now: click **Copy key**
   (it says **Copied ✓**), let them scan the QR code in their CheapHunter app (**Settings → Trail-cam forecast**, the
   gear, **Scan QR code**), or click **Copy message to send** and paste it into a text or email to them. Click
   **Done: hide the key** when they have it.

   ![Key made for Cousin: Copy it now, the server keeps only a scrambled copy; the key in a big box (a made-up example here) with a Copy key button; a QR code; the URL; Copy message to send; Done; and the key's settings below](images/settings-new-share-key.webp)

#### Include photos (opt-in)

Like the big trail-camera apps, you can let one person see your photos. It's off for every key until you turn it
on for that key, and it's your call and your responsibility.

<details>
<summary><b>Before you turn it on: read this</b></summary>

Some states restrict or ban using or sharing trail-camera photos, or live information about where game is, to help
hunt, at least during some seasons, and some limit trail cameras on some land. These laws change and differ by state,
season and land. **You're responsible for following your state's laws. This guide isn't legal advice.** Check your
state wildlife agency's current regulations before you turn photos on, and again each season.

</details>

1. Open the key's row (or start a new key) and make sure **Activity** is ticked: photos are of its visits, so
   **Include photos** stays greyed out without it.
2. Tick **Include photos**. A warning opens. Read it, tick *I've read this…*, then click **Turn on photos**.
   **Cancel** leaves photos off.
3. Click **Save** (or **Create key**). The server refuses to turn photos on without that tick, and keeps when you
   accepted it.

What they get, and what they don't:

- Photos of the cameras that key can see, as a small picture per visit; tap one to see it bigger.
- **No hidden details:** the server removes each photo's GPS position, camera make and serial, and saved times
  before sending it. Anything printed on the picture itself (date, temperature, camera name, and on some cameras
  the GPS position) stays visible: look at a few of your photos first.
- **Never photos with a person or vehicle in them**, as far as the detector can tell. It can miss things.
- **Nothing is pushed to them.** The page shows what's there when they open or reload it, like the rest of the
  shared view.
- Their page shows a banner: the photos are for personal viewing, and they must follow their state's laws.

To stop it, untick **Include photos** and click **Save**, or revoke the key. Turning it on again asks again. The
CheapHunter Android app shows them too, on its Season log. The CheapHunter web app (iPhone, or any browser) doesn't:
on an iPhone, they open this web page in Safari to see them.

#### Make a key in the CheapHunter app

With the phone paired as admin: **Settings → Trail-cam forecast**, the gear, **Share with someone**.

1. Type who it's for.
2. **Forecast** is on; turn **Activity** on only if you mean to (the app shows the state-law note and asks you to
   tap **Turn on**).
3. Keep **All cameras**, or choose **Only the ones I pick** and tick properties or cameras.
4. Tap **Make share key**.
5. The key is shown only now: let them scan the QR code, or tap **Share…** and pick the app to send it with (nothing
   is sent until you choose), or **Copy**. Then tap **Done**.

<img src="images/app-share-make.webp" width="320" alt="The app's Make a share key form: Who it's for Hunting buddy, Forecast on, Activity off, All cameras, and a big Make share key button"> <img src="images/app-share-created.webp" width="320" alt="Send this key: shown only now, anyone who has it can read what you ticked; a QR code; Share, Copy and Done buttons">

#### Share with someone: they can use the app or the web page

The same key works in both places. They pick whichever suits them.

<details open>
<summary><b>In the CheapHunter app</b></summary>

**Settings → Trail-cam forecast**, the gear, then **Scan QR code**, or paste the whole message you sent under
**Or paste the key someone sent you** and tap **Pair**.

<img src="images/app-share-paste.webp" width="320" alt="The app's pairing screen with the whole message pasted under Or paste the key someone sent you, and the Pair button">

</details>

<details open>
<summary><b>On the web page</b></summary>

1. Open your server's address in a browser.
2. Paste the share key (the part starting with `chs_`) in the sign-in box and click **Sign in**.
3. The **shared view** opens. It looks like your own page, read-only: *Shared view · read-only* and the key's name
   on the banner, **Sign out**, the notices, the animal buttons, the status cards and a camera picker with only the
   key's cameras. What else they see depends on what you ticked:

   <details open>
   <summary><b>Forecast</b></summary>

   **This week** (best sits and the 7-day grid) and **How it works**.

   </details>
   <details open>
   <summary><b>Activity</b></summary>

   **Season log**, **Patterns** and **Bucks**, with their charts, and the state-law notice. Each day's visits are
   listed as text, without photos.

   </details>
   <details open>
   <summary><b>Include photos</b></summary>

   The day's visits show their photos, and the **Photos** and **Bucks** galleries are there too, with the same
   viewer as yours (a spinner shows while each loads; tap one to see it bigger). A red banner reminds them the
   photos are for personal viewing and to follow their state's laws. Photos with a person or vehicle in them are
   never sent; those visits show as text.

   </details>

   Never there: **Settings**, **Teach**, the Cameras table, camera and property notes or locations, when people
   were at the camera, the server's status, and any button that changes something. The server refuses those to a
   share key, and the page leaves them out.
4. The page loads what's there when it's opened. It doesn't update by itself; they reload to see newer data.
5. The browser remembers the key (apart from any admin sign-in). **Sign out** at the top forgets it.

![The shared view for the Neighbor key: the banner with Shared view, read-only, the key's name and Sign out; the read-only and state-law notices; the animal buttons and status cards; the regulations note; the best sits; and the 7-day grid](images/web-guest-view.webp)

<img src="images/web-guest-phone.webp" width="320" alt="The shared view on a phone: the banner with Sign out; the This week, Season log, Patterns, Bucks and How it works tabs with the camera picker and the cold-to-hot key; the notices and the animal buttons"> <img src="images/web-guest-activity.webp" width="440" alt="The season log in the shared view without photos: the calendar, and the chosen day's hours with its visits listed as text">

<img src="images/web-guest-photos.webp" width="440" alt="The season log in the shared view with Include photos: the calendar, and the chosen day's visits with their photos">

If you revoke the key, the page goes back to sign-in with *This share key was revoked or no longer works*.

</details>

#### Change, revoke or remake a key

In the web control panel, click a key's row to open it:

- **Change it:** change its name, what it can see or its cameras. **Save** turns on once something changed; click it
  and it says **Saved ✓**. The key stays the same, so they don't pair again.
- **Lost the key?** Click **Make a new key for** the name and confirm. They get a new key with the same name and
  access, shown once with **Copy key** as above; the old key stops working at once.
- **Revoke:** cuts the key off at once. Its row stays, greyed and marked **Revoked**, with **Restore** (the same key
  works again) and **Delete** (removes it from the list).

   ![The Neighbor row opened: its name, Forecast and Activity ticked with the state-law note, Clear Creek ticked, Save (off until something changes), Make a new key for Neighbor and Revoke](images/settings-share-key-edit.webp)

In the app, tap the key under **Your share keys**, then **Save changes**, **Make a new key** or **Revoke key**; a
revoked key shows **Restore** and **Delete**. Changes apply right away.

<img src="images/app-share-edit.webp" width="320" alt="Your share keys in the app: Hunting buddy and Neighbor, with Neighbor opened for editing: Forecast and Activity on, the state-law note, Only the ones I pick"> <img src="images/app-share-revoke.webp" width="320" alt="Revoke the key for Neighbor? It stops working right away. Cancel or Revoke">

> **About the Activity scope.** When you tick **Activity**, the web app and the app both ask you to confirm
> (**Turn on**): *Some states restrict sharing recent game sightings or trail-camera data during hunting season. You're
> responsible for following your state's laws.* Whether, when and with whom you share is your choice and your
> responsibility. Activity is off unless you choose it.

Step by step, with every screen: [setup guide, step 6](setup-guide.md#6-share-with-someone-optional).

<details>
<summary>Advanced: from the terminal</summary>

`chforecast share create`, `share list`, `share revoke` and `share delete` do the same (examples in the
[setup guide](setup-guide.md#6-share-with-someone-optional)).

</details>

### Status and server settings

**Check what the server is doing:** open **Settings → Status**.

![The Server card: version, photo source, last check, photo counts, animal spotting ready, species from your own species model, forecast built, and a sign-out button](images/settings-server-status.webp)

| Line | What it tells you |
|---|---|
| **Version** | The server's version. Compare it with the [Releases](https://github.com/ilikehamradio/CheapHunterForecast/releases) page to see if there's an update. |
| **Photo source** and **Last check** | Where photos come from, and when it last looked for new ones (every 5 minutes by default). |
| **Source error** | Only when something's wrong: the server can't read the photo source. See [Messages you may see](#messages-you-may-see). |
| **Photos** | How many are done, waiting and failed. "Waiting" goes down as the models work through them. |
| **Animal spotting** | **ready** once the detection models are installed. |
| **Species** | Where species come from: the starter, what you taught it, or your own `classifier.json`. |
| **Forecast built** | When the forecast was last rebuilt (every hour, and after new photos). |

**Sign out of this browser** forgets the token in this browser only.

#### Download the detection models

The server needs two AI models to find animals in photos. A new server downloads them once (about 425 MB). If you
did that in the setup wizard, there's nothing to do here.

![The Detection models card on a new server: your server needs its animal-spotting brains, a one-time download of about 425 MB, a big Download models button, the credits and a closed Details section](images/settings-models-download.webp)

1. Open **Settings → Advanced → Detection models**.
2. Click **Download models**.
3. Wait. A progress bar shows how far along it is and about how long is left (a few minutes on a fast
   connection). You can close the page: the server keeps going.
4. **What you'll see when it's done:** "Ready: your server can spot animals and tell species apart", and
   **Settings → Status** says **Animal spotting: ready**. No restart is needed: photos start being processed by
   themselves.

<img src="images/setup-models-progress.webp" width="300" alt="The download in progress: a progress bar with the percentage, megabytes done and about how many minutes are left, and a Stop button">

**If it doesn't work:** the connection dropped or **Stop** was pressed: click **Try again**, and it carries on
where it stopped. A server with no internet access can be given the files by hand:
[setup guide, step 3](setup-guide.md#instead-build-or-copy-them-yourself-offline-servers).

![The Detection models card once installed: ready, the credits, and Details opened: both files with their size, SHA-256 and status, where they come from, the credits, the offline way, and a Check the files button](images/settings-models.webp)

**Details** shows the file names, sizes and SHA-256 hashes, where they come from (this project's GitHub release),
and the credits. **Check the files** compares them with the release's (a few seconds). If a file isn't the
release's, **Replace with the release's files** downloads it again. Files you copied in yourself are found within a
minute and show as "your own copy".

#### Your own species model

Out of the box the server tells species apart with its built-in species list (the starter). If you made your own
species model with the [export tool](../tools/export/README.md) (a `classifier.json`), you can install it here.

1. Open **Settings → Advanced → Detection models**.
2. Under **Install your own species model**, click **Upload classifier.json…** and pick the file.
3. **What you'll see:** "Installed your species model", the card says **Species model: your own
   (classifier.json)**, and a progress line at the top of the page says **Updating animal labels: X of Y** while
   every photo is labelled again with it. Sightings, visits and the forecast follow by themselves.

The one it replaces is kept next to it as `classifier.json.bak`. Copying a `classifier.json` into the models folder
by hand works too: the server notices it within a minute, or at the next start, and labels the photos again.

**If it doesn't work:** the message says what's wrong with the file, and nothing is changed. The file must be the
export tool's JSON (`classes`, `coef`, `intercept`), made for this server's embedder (BioCLIP, 512 values), with
class names that are plain lowercase words, and at most 8 MB.

The model stays on your server. You're responsible for the model you install: where it came from, what it was
trained on and its licence. Like every forecast, its labels are a guess, not a fact.

#### Photos labelled by a different species model

Every label remembers which species model made it. When you restore an old backup or bring in results from another
server, their labels may come from a model this server doesn't have (often your own `classifier.json`, which isn't
in backups). The server **keeps those labels**: it never swaps them for its own, weaker guess. Where its model agrees,
nothing changes. Where it doesn't, the card says:

> **N photos were labelled by a different species model than this server has.** Install that model
> (classifier.json) to keep them consistent, or relabel them all with this server's model.

- **Install that model** ([above](#your-own-species-model)): the photos it agrees with stop counting as "another
  model". Any left are ones it now sees differently.
- **Relabel with this server's model**: every one of those photos gets this server's label. Use it when you don't
  have the old model any more. The labels from the old model are replaced (a backup made before keeps them).

#### Set the location and time zone

The settings here are saved on the server and apply right away, overriding `.env` (which only gives the starting
values).

![The Location and time zone card: time zone, default latitude and longitude, clock for new cameras and fetch weather, and a Save button](images/settings-location-time.webp)

1. Open **Settings → Location & time**.
2. Change what you need (each field has a short explanation under its name):

   | Setting | What it does | When to change it |
   |---|---|---|
   | **Time zone** | Where the cameras are. | Only if it's wrong. Changing it fetches the weather again, works out dawn, day, dusk and night again, and updates the times of cameras whose clock is set to always-DST or always-standard time. Changing this updates photo times in seconds; photos aren't processed again. |
   | **Default latitude / longitude** | Weather and sun times for properties without their own location. Rounded to about 10 km before any weather request. | When you set up, or if you move. [How to find the numbers](#properties). |
   | **Clock for new cameras** | The clock setting new cameras start with. | If all your cameras ignore daylight saving time. |
   | **Fetch weather (Open-Meteo)** | Gets the hourly weather forecast and history. | Leave it on: without weather there's no week forecast. |

3. Click **Save**.

#### Change the server's address

![The Server address card: the public address, and a Save button](images/settings-server-address.webp)

1. Open **Settings → Sharing & access → Server address**.
2. Change **Public address**: the address the CheapHunter app uses; it goes into the pairing QR code. Change it
   only if your server's address changes. Use `https://` where you can.
3. Click **Save**, then pair the app again ([Pair CheapHunter](#pair-cheaphunter)).

#### Change how photos are checked and counted

![The Detection and counting card: check interval, visit gap, minimum animal confidence, ignore repeat detections, the folded expert settings, a Save button, and a Recount now button](images/settings-detection.webp)

1. Open **Settings → Advanced** (click **Show**), then **Detection and counting**.
2. Change what you need:

   | Setting | What it does | When to change it |
   |---|---|---|
   | **Check for new photos every (min)** | How often it looks for new photos. | Rarely. |
   | **Visit gap (min)** | Photos of the same animal closer together than this are one visit (default 10). | Rarely. Changing it regroups every visit. |
   | **Minimum animal confidence** | How sure the detector must be before a box counts as an animal (default 0.6). | Raise it if leaves and shadows count as animals; lower it if animals are missed. |
   | **Ignore repeat detections** | Leaves out static objects the camera keeps mistaking for an animal, like a bucket or a stump (default on). | Leave it on. |

   Under **Expert settings** (click to open), for a connected photo source (a NAS or cloud storage):

   | Setting | What it does | When to change it |
   |---|---|---|
   | **Photos read at once** | How many photos the server reads from your storage at the same time, over one shared connection. Everything that reads photos shares it: pages first, then new photos, then background thumbnails. 0 = automatic: 2 for SFTP, 4 for the others. | Set 1 for a very slow NAS; raise it for fast storage. |
   | **Background thumbnails (MB/s)** | How fast the background thumbnails may read from your storage (default 1). 0 turns them off: pages then make thumbnails as they need them. | Lower it if your NAS is busy or slow; 0 to turn it off. |

3. Click **Save**.

Changing the minimum confidence or the repeat filter recounts every photo from the boxes already stored, in the
background (photos with boxes that were never classified at the new value go through the models again).
**Recount now** does the same by hand, and shows when it last ran and what changed.

### Back up your server

Everything the server keeps (settings, properties, cameras, visits, share keys, your Teach labels, the admin token
your app is paired with, and your storage sign-ins) fits in one backup file. Your photos aren't in it: they stay in
your own folder or cloud. Neither are the detection models, which you download again in one click.

#### Download a backup

![The Backup and restore card: Download a backup, with what's in the file, "Protect with a password" ticked, the password typed twice, the warning "This file can unlock your server. Keep it somewhere safe." and the Download a backup button](images/settings-backup.webp)

1. Open **Settings → Backup and restore**.
2. Leave **Protect with a password** ticked, and type a password of at least 8 characters twice. Keep it in a
   password manager or write it down: without it the backup can't be opened, and nobody can get it back for you.
3. Click **Download a backup**. After a few seconds your browser saves a file named like
   `forecast-backup-20261221-120000.tar.gz.enc` (`.tar.gz` without a password).
4. **What you'll see:** "Downloaded forecast-backup-….tar.gz.enc. Copy it off this computer too".
5. Copy the file somewhere safe that isn't the server: a USB stick, another computer, or your cloud storage.

![After the download: "Downloaded forecast-backup-20261221-….tar.gz.enc. Copy it off this computer too, e.g. to a USB stick or your cloud storage."](images/settings-backup-downloaded.webp)

**This file can unlock your server. Keep it somewhere safe.** It holds the admin token and your storage sign-ins.
With a password they're encrypted (AES-256), so a lost USB stick gives nothing away. If you untick the password
box, the warning turns red: anyone who gets that file can sign in to your server and your photo storage.

![Protect with a password unticked: the password boxes are gone and the warning, now red, says that without a password anyone who gets this file can sign in to your server and your photo storage](images/settings-backup-no-password.webp)

Make a new backup after big changes (new cameras, a new storage sign-in, a Teach session), and before an update.

#### Restore from a backup

Restoring **replaces everything on this server** with what's in the backup. Use it to move to a new server, or to
put things back after a problem. Backups made here and with `chforecast backup` both work.

1. Open **Settings → Backup and restore** and scroll to **Restore from a backup**.
2. Click **Choose the backup file…** and pick your backup file. Its name shows next to the button.
3. If the backup has a password, type it in **Backup password**.
4. Click **Restore from a backup…**. A red box asks you to confirm: **This replaces everything on this server**.
   Read it, then click **Replace everything** (or **Cancel**).

   ![The confirm box: "This replaces everything on this server", what is replaced, that photos aren't touched, that the server restarts by itself, and the Replace everything and Cancel buttons](images/settings-restore-confirm.webp)

5. The file uploads and the server checks it completely before anything is changed. **What you'll see:** "The
   backup checks out. Restoring: the server is restarting". The server restarts by itself, which takes a few
   seconds, and the page reloads.

   ![The success message: the backup checks out, the server is restarting and the page reloads by itself; afterwards, sign in with the admin token of the server the backup came from](images/settings-restore-restarting.webp)

6. If the backup came from another server (or from before a **New token**), sign in again with **that** server's
   admin token: the one you saved when you set it up. The page says so when it applies. Share keys and the
   CheapHunter app pairing come back as they were in the backup, so an app paired with that server keeps working.
7. Open **Settings → Advanced → Detection models** and click **Download models** if the models aren't there yet (on a new
   server they aren't). If the old server had your own species model, install its `classifier.json` too
   ([why](#photos-labelled-by-a-different-species-model)).

**If it doesn't work:** nothing on the server was changed, and a message says why:

| Message | What to do |
|---|---|
| This backup is protected with a password | Type its password in **Backup password** and click **Restore** again. |
| That password isn't right for this backup | Check it (capital letters count) and try again. |
| The backup file is damaged, or isn't a CheapHunter Forecast backup | Pick the right file. A file that was cut short while copying can't be used: copy it again. |
| This backup was made by a newer version | Update this server first ([setup guide: Updates](setup-guide.md#updates)), then restore. |
| That file is too large to be a backup of this server | Backups without models are far below the 2 GB limit: pick the right file. |
| The server hasn't come back yet | Wait a minute and reload. Still nothing? Restart it (in Portainer: **Containers → cheaphunter-forecast → Restart**). |

![A wrong password: "That password isn't right for this backup. Check it (it's case-sensitive) and try again."](images/settings-restore-wrong-password.webp)

On a brand-new server, the setup wizard offers the same restore right after you've proved it's yours: see
[setup guide: Moving to a new server](setup-guide.md#move-to-a-new-server).

#### Bring in results from another server

Already went through the same photos on another CheapHunter Forecast server, or on an earlier install? Bring in
what it found (the animals, species and times) so this server doesn't process every photo again. Unlike a
restore, **only the results come in**: this server keeps its own settings, admin token, app pairing, share keys,
storage sign-ins and photo source.

1. First let this server find your photos: connect its photo source (**Settings → Photos → Photo source**) and wait until
   the queue shows your photos (it can already be processing them; that's fine).
2. On the other server, download a backup (see [Download a backup](#download-a-backup)). A password-protected one
   is best. Backups from older versions work too.
3. On this server, open **Settings → Backup and restore** and scroll to **Bring in results from another server**.
4. Click **Choose that server’s backup file…** and pick the other server's backup. Type its password in **Backup password** if it has
   one. Click **Check the file**.

   ![Bring in results from another server: the backup file chosen, its password typed, and the Check the file button](images/settings-merge-file.webp)

5. The file is uploaded and checked as carefully as a restore, and nothing changes yet. **What you'll see:** how
   many photos match ("1,812 photos match"), and anything that won't come in, with the reason. Read it, then click
   **Bring in the results** (or **Cancel**).

   ![The preview: 1,812 photos match and get their results from the file; 28 photos aren't in this server's list yet and are skipped unless the box is ticked; and the Bring in the results and Cancel buttons](images/settings-merge-preview.webp)

6. A bar shows how far it is ("600 of 1,812 photos"). You can keep using the server meanwhile.

   ![Bringing in the results: 600 of 1,812 photos, with a progress bar](images/settings-merge-progress.webp)

7. **What you'll see:** "Done: 1,812 photos got their results". Visits are recounted and the forecast is rebuilt
   by themselves within a minute or two.

   ![Done: 1,812 photos got their results. Visits are recounted and the forecast is rebuilt in the next minute or two.](images/settings-merge-done.webp)

**Which photos get results:** a photo is matched by its path inside the photo source and its file size, and only
if this server hasn't processed it yet. A photo with the same name but a different size is a different file, so
this server processes it itself. If one server reads a folder and the other its parent folder (so every path
differs by that one folder), the matching notices and the preview says so.

**Photos this server hasn't found yet** are skipped, because it can't tell yet whether they'll ever turn up at
those paths. If your photo source really holds the very same files, tick **Also add the … photos this server
hasn't found yet**: they're added as processed, and the server skips them when it finds them. If you're not sure,
leave it unticked and run this again after the server has found them.

**Cameras and properties** the other server had are added only if this server doesn't have them. Yours are never
renamed or moved; a camera location this server doesn't know yet is filled in. Running it twice changes nothing
the second time.

| Message | What to do |
|---|---|
| No photos match | This server hasn't found the photos yet (step 1), they're processed here already, or the file is from other photos. |
| This backup is protected with a password / That password isn't right | Type the backup's password and click **Check the file** again. |
| The backup file is damaged, or isn't a CheapHunter Forecast backup | Pick the right file, or download it again. |
| This backup was made by a newer version | Update this server first, then try again. |

From a terminal: `chforecast merge-results FILE` (see [setup guide: Backups](setup-guide.md#backups)).

Nightly backups, and doing it all from a terminal, are in [Backups in the setup guide](setup-guide.md#backups).

## Messages you may see

Notices appear under the tabs when something needs you. What they mean and what to do:

| Message | What it means | What to do |
|---|---|---|
| The animal-spotting models aren't installed yet: new photos wait in line | The server has no detection models. | [Download the detection models](#download-the-detection-models). |
| … photos waiting · about … left (≈…/min) | The models are working through new photos. It says **working out time left…** until it has a speed. | Nothing: the page updates as they finish. [How do I know it's working?](#how-do-i-know-its-working) |
| Photos can't be shown: the photo source isn't connected. Set it in Settings → Photos → Photo source. | No photo can be fetched: the photo source setting is missing, its folder isn't there, the NAS or cloud storage doesn't answer, or the connection is paused. **Why:** gives the reason. | Check [Photo source](#photo-source). Photos show again as soon as the server can read them. |
| Can't read the photo source: … | The server couldn't list your photo folder or cloud storage. A cloud sign-in may have expired, or the folder moved. | See [Photo source](#photo-source) and [sources.md: Troubleshooting](sources.md#troubleshooting). |
| N photos were labelled by a different species model than this server has (Settings → Advanced → Detection models) | A restored backup or results from another server came with labels from a species model this server doesn't have. They are kept as they were. | [Install that model, or relabel them](#photos-labelled-by-a-different-species-model). |
| LAT and LON aren't set | No default location: no sun times, dawn and dusk, or weather. | Set it in [Settings → Location & time](#set-the-location-and-time-zone). |
| Your server's address starts with http://, so the connection isn't encrypted … (on the pairing card) | The app would talk to the server unencrypted. | Fine on your home network, the app asks once. Over the internet, use `https://` ([reverse proxy guide](reverse-proxy.md)). |
| Wrong token (sign-in screen) | The admin token doesn't match. | See [Sign in and sign out](#sign-in-and-sign-out). |
| Couldn't load: … | The page couldn't reach the server. | Check the server is running and the address is right, then reload the page. |

## In the CheapHunter app

Pairing is in the [setup guide](setup-guide.md#5-pair-the-cheaphunter-app). After that, the app's **Forecast**
screen shows the same forecast as the web app. The forecast and recent activity are text only. Photos show only on the
**Season log**, and only in the Android app (below).

**Properties and cameras.** The top row picks **All properties** or one property. Once a selection holds two or
more cameras, a second row picks **All cameras** or one camera, like the web app's camera picker. Below them are
the animal buttons, the best sits and the coming week.

<img src="images/app-forecast-camera.webp" width="320" alt="The app's Forecast screen with West Fork and its Water hole camera chosen: the best sits for any deer at that camera and the next 7 days as colored hour squares"> <img src="images/app-forecast-dark.webp" width="320" alt="The same screen in the dark theme">

**Spots on the app's map.** In the app's map, a Trail Camera spot can be tied to one of your server's cameras with
**Link to forecast camera** (only when the app is paired, and only cameras its key may see). The spot then shows
that camera's chances and next best sit, with buttons to open its forecast or season log. A camera spot, stand or
blind (any spot, really) can also have an optional facing and field of view: the map draws it as a cone with a line
up the middle pointing the way it faces. Paired as admin, the app can copy the camera's location, facing and field
of view from the server, or save the spot's to the server, asking first each time. A share key never gets them.

**Recent activity.** Further down, **Recent activity** lists the last 14 days for the current selection: sightings
per animal and the visits, newest first, each with its time and camera. It's text only, with no photos. It
always starts with the state-law notice, and it loads only when you open it or pull down to refresh: the app never
checks in the background or sends alerts. Admins see it; a share key sees it only if you ticked **Activity** for
that key.

**Season log.** Admins, and share keys you ticked **Activity** for, can pick a day and see its visits. In the
Android app, the admin key, and a share key you turned on [Include photos](#include-photos-opt-in) for, also see
each visit's photo, shown while the screen is open and never saved on the phone. The CheapHunter web app (iPhone, or
any browser) shows the visits as text only and says where to find the photos: on an iPhone, open this web page in
Safari. Some states restrict using or sharing trail-camera photos for hunting: check your state's regulations.

<img src="images/app-activity.webp" width="320" alt="The app's Recent activity screen: the notice that some states restrict sharing recent game sightings or trail-camera data during hunting season and that you're responsible for following your state's laws, then the last 14 days at Clear Creek (doe 55, buck 22, raccoon 11, coyote 5, turkey 5 sightings) and a list of visits with date, time and camera">

**Upload photos.** Paired as admin, the app can add photos from the phone to your server: **Settings →
Trail-cam forecast → Upload photos** ([step by step](install/upload/README.md)). It sends one or two at a time and
tries again when the signal drops; photos already there are skipped, so you can simply send them again.

**With a share key.** Someone who pairs with a [share key](#share-keys) sees only what that key allows. The
example key "Neighbor" (Forecast and Activity, limited to Clear Creek) gets no property row, only the Clear Creek
cameras, and no Server card, visit logging or web control panel link. The pairing screen names the key and what it
may read.

<img src="images/app-guest.webp" width="320" alt="The app paired with the Neighbor share key: only All cameras, Creek crossing and Meadow to choose from, the animal buttons, the best sits and the next 7 days"> <img src="images/app-guest-key.webp" width="320" alt="The app's Forecast server screen with a share key: key Hunting buddy, forecast, all cameras, Read-only share, connection Not encrypted (http), and no Share with someone row">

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
