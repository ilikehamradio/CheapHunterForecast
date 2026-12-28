---
title: Fix a wrong animal
summary: Click Wrong animal? under a photo, tap what it really is, and it counts as that right away; the server learns from it. Picked the wrong one? Fix it again.
keywords: wrong animal, gallery, fix, correct, relabel, mislabeled, raccoon, doe, buck, no animal, not an animal, stump, tree stump, salt block, branch, squirrel, rabbit, person, undo, learn
synonyms: it says raccoon but it's a deer, wrong label, fix the label, change the animal, that's not a raccoon, correct the ai, teach from a photo, nothing in the photo
section: Season log and photos
order: 25
image: web-fix-animal.webp
disclaimers: privacy, forecast-limits
---
1. Find the photo: in a **Season log** day, in **Photos**, opened [full size](look-at-a-photo-full-size.md), or open in the
   [Gallery](look-through-all-your-photos.md).
2. Click **Wrong animal?** under it. A picker opens right under the photo, in the page (not a pop-up). A visit
   shown without a photo has no **Wrong animal?**: there's nothing to judge the animal from.
3. Tap what it really is. A stump, a salt block, a branch or a shadow? **Not an animal**, the wide button at the top.
   Else **Buck**, **Doe**, **Deer (not sure if buck or doe)**, **Fawn**, **Turkey**, **Raccoon**, **Coyote**,
   **Squirrel** or **Rabbit**. **More animals** opens the rest right there: every other animal, **Something else**,
   **Person** and **Vehicle**. The line above the buttons says exactly what changes: the animal in **this photo only**, or in
   **the whole visit**, with how many photos that is. A button is grayed out (**now**) only when all of that is that
   animal already.
4. More than one at once? Set **How many at once?** first (two does, not one). Only the number was wrong? Change it,
   then tap the same animal again.
5. That's it: the picker closes by itself and the card shows the new animal at once, with **Checked by you** (a small
   spinner on the card until the server has saved it). It counts as that in the season log, the visits and the
   forecast. Picked the wrong one? Click **Wrong animal?** again and tap the right one, as often as you like.
   If the server is busy with a long job, the page keeps trying for a bit. If the save still fails, the card goes back
   to what it showed and says **Not saved**, why, and has **Try again**, which sends the same choice.
   **✕ Close** on the open picker leaves the photo as it is.

![A season-log day card with its Wrong animal? picker open under it: What is it really?, It says: Probably buck, What to change with The whole visit picked and Only this photo beside it, a line saying what this changes, a wide Not an animal button, big buttons for Buck (now), Doe, Deer (not sure if buck or doe), Fawn, Turkey, Raccoon, Coyote, Squirrel, Rabbit and More animals, How many at once? and Close](../images/web-fix-animal.webp)

![After a tap: the picker is gone and the card shows Doe, with a Checked by you badge and the Wrong animal? button](../images/web-fix-animal-saved.webp)

- On a day card, the fix is for that animal in the whole visit, every photo in it. A visit of several photos also
  offers **Only this photo**: the one on the card. In the photo viewer it's always that one photo. In the
  **Gallery** it's that photo too, unless you pick **The whole visit**.
- **One buck among the does?** A visit of does can hold a photo of a buck the server took for a doe. Click the card,
  go to the buck's photo ([look at a photo full size](look-at-a-photo-full-size.md)), click **Wrong animal?** and tap
  **Buck**. The card becomes **Buck + Doe**: the fix changes only that photo.
- **Two animals in one photo** (turkeys, and a bird it took for a doe) are two cards. Each card's **Wrong animal?** is
  for its own animal, and the picker names the others in the photo, which it leaves alone. So on the **Doe** card, tap
  **Turkey**, and that bird counts with the others.
- A **Buck + Doe** card (a buck and a doe that came together) asks **Which one is wrong?** first: **Buck**, **Doe**,
  or **All of them**. Picking Buck changes only the buck in that visit.
- **Every animal is there**, also one you unchecked in [Animals in your
  area](choose-the-animals-in-your-area.md) or one the server can't tell apart yet (a dog, a cat). It counts under its
  own name, and nothing changes it back. The server still never picks an unchecked animal by itself.
- **The server learns from it.** New photos that look a lot like the one you fixed follow your answer. The fix
  itself changes only what you fixed, not the photo right beside it. After every few fixes the server
  [trains itself](train-it-or-go-back-to-the-starter.md) again, keeps the new training unless it does worse on photos it
  didn't train on, and checks your other photos with it in the background (a line at the top of the page, **Checking
  your photos again with what you taught it**, shows how far it got).
- **Your answer always wins.** Training, checking again, or new models never change a photo you fixed. Only
  a new fix does. The one exception: if the photo's file itself is replaced by another one under the same name, your
  answer was about the old photo and isn't put on the new one. The page then says which photos to look at.
- **Person** and **Vehicle** photos are kept from share keys (a [Privileged key](share-with-a-property-owner.md) gets them
  only if you turned them on for it), and they count as people at the camera (the
  forecast's "since people were there").
- Fixes are for the owner only: a share key, even one with photos, has no **Wrong animal?** button, and the server
  refuses it.
- The CheapHunter app has the same button under the photos in its Season log (a day, or Last 14 days), on a
  photo opened full size and in its Gallery, with the same rule: no photo, no button.

<details>
<summary>How it learns, and its limits</summary>

Each fix is stored on your server with who made it (web or app), when, and what the photo said before. Every label change is logged with its old and new label, how sure it was, and which model made it.

Your fix becomes an example. A new animal box whose fingerprint (its BioCLIP 2 embedding, or BioCLIP's on a server that hasn't moved yet) is very close to a fixed one
leans strongly toward your answer. That is for photos that come in after the fix, never for the ones stored before it. Every 5 fixes the server trains on all your answers (the same training as
[Teach](teach-it-bucks-and-does.md)), then checks every stored photo again, a batch at a time, at low priority.
Photos it hasn't fingerprinted yet are checked when the models fill them in.

It learns from what you fix, so a few fixes help with the same camera and the same animal; a different animal or
a very different spot may need more. Forecasts stay estimates either way.

</details>
