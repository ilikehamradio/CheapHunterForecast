# Disclaimers and safety notes

The short notes the guide, the searchable How-to site and the web app show next to the features they belong to.
Each one keeps the meaning of the wording in the web app, the README ("Your responsibility") and the warnings the
server asks you to accept.

## Check your state's regulations {#regs}

Short: Seasons, bag limits, legal shooting hours, baiting and trail-camera rules are your state's to set: check them; shooting light here is an estimate.

You're responsible for following your state's and county's hunting rules: seasons, bag limits, legal shooting hours,
baiting and feeding rules, and rules on trail cameras, as well as privacy laws covering anyone your cameras record.
Your state's official rules govern.

The **shooting light** shown here (30 minutes before sunrise to 30 minutes after sunset) is an estimate, not your
state's legal shooting hours. Check them with your state.

## The forecast is a guide, not a promise {#forecast-limits}

Short: The counts come from your own photos and the order of the days is a rough guess: a guide to when to sit, not a promise.

The counts say what your own cameras saw lately, and **Best first** is a rough guess from the temperature and time of
year. They help you choose when to sit. They don't promise that anything will show up, and they're not legal advice.
The server only knows what your cameras saw, and a count of a few weeks can be off by a lot.

## Not legal advice {#not-legal-advice}

Short: Nothing here is legal advice: check your state wildlife agency's current regulations.

Nothing in this software or its guides is legal advice. Laws change and differ by state, season and land. Check
your state wildlife agency's current regulations, and ask them if you're unsure.

## No live game locations {#live-locations}

Short: The server never sends live "animal there now" alerts; several states restrict live game information for hunting.

The server builds forecasts from photos after the fact. It never sends live "animal there now" alerts, and nothing
is pushed to anyone. Several states restrict using trail cameras, especially live-transmitting ones, or live
information about where game is, to take game.

## Sharing recent activity {#activity-sharing}

Short: Some states restrict sharing recent sightings during the season; Activity is off for every share key until you turn it on.

Some states restrict sharing recent game sightings or trail-camera data during hunting season. You're responsible
for following your state's laws. Which days animals came (activity) is off for every share key unless you turn it on and confirm.

## Sharing trail-camera photos {#photos-sharing}

Short: Some states restrict sharing trail-camera photos for hunting; Trail-camera photos is off on every key until you check it, after a short note accepted once, and you're responsible for who sees them.

Some states restrict or ban using, sharing or sending trail-camera photos, or live information about where game is,
to help hunt, at least during some seasons, and some limit trail cameras on some land. **Trail-camera photos** is off
for every share key until you check it on that key; the first time, you accept a short note once for the server. You alone decide who sees your photos, and
you're responsible for following your state's laws; the person you share with is responsible for following theirs.
Anyone with the key can save what they see and pass the key on: revoke it to stop it. This isn't legal advice.

## Sharing with a property owner {#privileged-sharing}

Short: A Privileged key can show every photo and let someone keep copies: you accept a short note first, and who you share with is up to you.

A **Privileged** share key can show the season log, every photo in the Gallery and where your cameras are, and it can
let someone save copies, which stay with them after you revoke the key. Some states limit sharing trail-camera photos
and recent game sightings for hunting. You accept a short note once before any Privileged key shows those, and you can
uncheck any of it. Photos with people or vehicles stay out unless you turn them on for that key: those people may not
know they're in the photos, and privacy laws may apply. Check your state's regulations. This isn't legal advice.

## Public share links {#share-link}

Short: Anyone with a public share link can see every photo in that folder, with any hidden GPS details.

Anyone who has a public share link (and its password, if it has one) can see every photo in that folder, including
any locations, people or property in them and their hidden details such as GPS. CheapHunter Forecast doesn't
create, control or protect the link. You decide to use it, you're responsible for who can see the photos and for
following your state's laws, and you must own the photos or have permission to use them. The web app asks you to
accept this before a link is used.

## Baiting and feeding {#baiting}

Short: Baiting and feeding are illegal for hunting in some places; the feeder feature is for record keeping only.

Baiting and feeding are illegal for hunting in some states and counties, in many CWD zones and on many public
lands. The feeder feature is for record keeping only. Check your state's rules before you put a feeder out.

## Your photos and data stay on your server {#privacy}

Short: Your photos and data stay on your server; it only contacts your storage, Open-Meteo (rounded coordinates) and GitHub for models.

Photos, detections, visits, settings and your Teach labels stay on your server and in your own storage. There's no
analytics, no telemetry and no account with this project. The server contacts only what its features need: your
photo storages (to list and read photos, with a login, key or read-only sign-in you can cancel), Open-Meteo for
weather (only coordinates rounded to about 10 km, the time zone and a date range; with no location saved, the
middle of your camera spots, set on the map or filled in from photo GPS tags, rounded the same way), and this project's GitHub
release when you press **Download models**. Everything it contacts is listed in
[Outside services and data sources](https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/data-sources.md).

## Weather data by Open-Meteo {#weather-credit}

Short: Weather data by Open-Meteo.com (CC BY 4.0), under its free non-commercial terms.

Weather data by [Open-Meteo.com](https://open-meteo.com/), under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Your server fetches it directly under Open-Meteo's free,
non-commercial terms; running the server for a business needs an Open-Meteo subscription.

## The server writes to your storage {#file-moves}

Short: Uploads, card copies and moves make the server write to your storage: keep your own backup first.

Uploading photos, copying SD cards and the SFTP inbox into your storage, and moving loose photos into a folder
(only when you say yes) make the server **write** there. Moving copies each file, checks the copy, then deletes the
original. A bug, a wrong setting or a server someone broke into could then change or delete files. Keep your own
backup first, use a login that can only reach that folder, share or bucket (a separate one if you're unsure), and
remember you alone are responsible for your storage and files. A read-only login is the safest: then the server
can only read. See [Giving the server write access](https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/write-access.md).

## Removing and replacing data {#delete}

Short: Sync, Remove and Restore delete or replace things for good; each asks first, and a backup first is wise.

Some buttons remove things for good: **Sync now** removes photos that are no longer in your storage (with their
sightings), **Remove** deletes a connection's saved sign-in, and **Restore** replaces everything on the server with
the backup. Each one asks you to confirm first and says what it will do. Your photo storage itself is never
changed by them. Make a backup before you use them.

## Plain http:// isn't encrypted {#http}

Short: Plain http sends your token, passwords and photos unencrypted: fine at home, not over the internet.

An address that starts with `http://` sends your admin token, passwords and photos unencrypted. That's usually fine
on your own home network. Away from home, anyone along the way could read your token and take control of the
server: set up `https://` first ([reverse proxy guide](https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/reverse-proxy.md)).

## Keep your admin token and keys private {#secrets}

Short: The admin token can do everything: keep it private and give others a share key instead.

The admin token can do everything on your server: keep it to yourself and give other people a share key instead.
Anyone who has a share key can read what it allows, so send it only to the person it's for. A backup file without a
password, and the SFTP inbox password, unlock your server or its inbox too. Lost control of one? Make a new admin
token, revoke the share key, or make a new password.

## The server holds no landowner data {#owner-data}

Short: A property is only your own label, note and location: the server never looks up or asks for anything about landowners.

A property is only your own label, note and optional location. The server never asks for, looks up, stores or
shares anything about landowners or other people (names, addresses, land records or sale data), and it has no
mailing or export features for people. A share key's name and **Who are they?** are your own short labels, seen by you
alone: leave out phone numbers and addresses. That keeps it clear of protected-person address laws such as New Jersey's
Daniel's Law.

## People in your photos {#people}

Short: People in your photos are only counted as disturbance, never recognized; follow privacy laws for anyone your cameras record.

People the cameras see are detected only so their trips count as disturbance. No faces are recognized. Photos of
them leave your server only if you save or share one from the Gallery, or turn on **Photos with people or vehicles** for a
Privileged share key. The detector can miss someone, so look before you share. Privacy laws may cover people your cameras record: follow them.

## Your own species model {#own-model}

Short: You're responsible for a species model you install, its source and its license.

You're responsible for a species model you install: where it came from, what it was trained on and its license.
Like every forecast, its labels are a guess, not a fact.

## SFTP inbox: home network only {#sftp-home}

Short: Never open the SFTP inbox's port to the internet: it's for your own devices at home.

Never forward the SFTP inbox's port (2222) on your router or expose it to the internet. The inbox is for your own
phone and computer at home, and the server refuses connections from outside your home network.

## Provided as is {#as-is}

Short: Free software under the GPL, provided as is, without warranty: you run it at your own risk.

CheapHunter Forecast is free software under the GPL-3.0-or-later license, provided **as is, without warranty of any
kind** (sections 15 and 16 of the license). You run it on your own server, at your own risk.

## Free, with an optional tip {#tips-only}

Short: Free forever; the optional tip link buys no features or support.

CheapHunter Forecast is free and always will be. There are no ads, no paid tiers and no tracking. The tip link in
Settings and on the project's GitHub page is optional and a plain link. The server's pages load nothing from Ko-fi. Tips aren't tax-deductible and don't buy
support or features.
