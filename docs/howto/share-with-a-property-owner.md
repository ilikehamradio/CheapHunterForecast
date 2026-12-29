---
title: Give a property's owner a Privileged key
summary: Settings → Share your forecast, pick Privileged, pick their property, check what they may see, accept the note once, Make a key to send.
keywords: privileged, privileged key, property owner, landowner, tier, checklist, access, gallery, save photos, camera places, people or vehicles
synonyms: share with the landowner, let the owner of the land see everything, give full read access, one step below admin, choose what they can access
section: Sharing
order: 15
image: settings-share-privileged.webp
disclaimers: privileged-sharing, photos-sharing, activity-sharing, people, not-legal-advice
---
A **Privileged** key is one step below you. It's meant for the owner of the property you hunt: it can look at
everything you check, and it can never change anything or open Settings. Every other key is **Standard** and works as
it always has.

1. Open **Settings → Share your forecast**.
2. Type a name. **Who are they? (optional)** is a short label only you see, e.g. *Property owner*. It changes nothing
   about the key.
3. Under **What kind of key?**, pick **Privileged**.
4. With more than one property, pick theirs under **Which property is theirs?** **All my places** works too, but you
   have to choose it.
5. Under **What can they look at?**, uncheck anything they shouldn't see:
   - **Forecast**, **Season log and activity**, **Photos in the season log** and **Patterns**.
   - **Gallery**: every photo by date, with or without animals.
   - **Save and share photos**: full-size copies from the Gallery, without the hidden details. A copy they saved
     stays with them.
   - **Camera places**: where each camera is, and the way it faces.
   - **Photos with people or vehicles**: starts **off**. Those people may not know they're in your photos, so turn it
     on only for someone with a good reason to see them.
6. The first time on your server, a short note about state laws shows under the list. Read it and check
   *I understand: sharing is my choice and my responsibility.* Nothing is saved until you do.
7. Click **Make a key to send**, then [send it](send-a-share-key.md).

![The form with Privileged picked: Which property is theirs? and What can they look at? with everything checked but Photos with people or vehicles](../images/settings-share-privileged.webp)

- Only the property or cameras you pick show, everywhere: photos, days and counts too.
- They never see Settings, Teach, your notes, your trips to the cameras, when people were at a camera, or your other
  keys.
- Photos never carry the GPS position, the camera's serial number or the file's name. What's printed on the picture
  itself stays.
- **Change your mind?** Tap the key under **Your share keys**, pick the other kind or check different things, and click
  **Save changes**. It works at once, with the same key. [Revoking](change-revoke-or-remake-a-share-key.md) cuts it off.
- They're told the photos are for personal use, and that their state's laws apply to them too.
- **Send them this too:** [the property owner's own guide](look-at-your-property-with-a-key.md) shows how to open the key,
  see the photos and save them.
- Check your state's regulations before you share, and again each season.

<details>
<summary>From the terminal (advanced)</summary>

`chforecast share create "Clear Creek key" --tier privileged --property 2 --relation "Property owner"` gives everything
but photos with people or vehicles. Name each `--scope` yourself to give less (`forecast`, `activity`, `photos`,
`gallery`, `save`, `patterns`, `places`) or to add `people`. With more than one property, name one with `--property` or
say `--all-properties`. The first time it prints the note and needs `--accept-privileged-warning`.

</details>
