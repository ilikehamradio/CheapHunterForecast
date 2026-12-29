---
title: Teach it bucks and does
summary: Open Settings → Teach and tap Buck, Doe, Fawn or another answer for each animal it outlines; 30 of each to start, 100+ for good results, then train.
keywords: teach, label, buck, doe, fawn, train, classifier, antlers, outline, several animals
synonyms: it can't tell bucks from does, every deer says deer, no buck forecast, label my photos, train the ai, mark bucks
section: Teach
order: 10
image: web-teach-label.webp
disclaimers: privacy, regs
---
The only way to get bucks and does apart: the built-in starter calls every deer just "deer". Before you start, the
[detection models](download-the-detection-models.md) must be installed and your photos processed.

1. Open **Settings**, then **Teach** under **Photos and help**. It shows your own photos, the ones it's least sure about first, with a yellow outline around the animal it's asking about.
2. Tap what the outlined animal is: **Buck** (any antlers, spikes too), **Doe** (head visible, no antlers), **Fawn** (spots),
   **Deer, can't tell**, **Not a deer**, **Not an animal** (leaves, a shadow, the feeder), or pick the right animal
   in **Another animal…**.
3. Several animals in the photo? It says **Animal 1 of 5 in this photo**, and after each answer the outline moves to
   the next one. Tap another animal to name that one next, or one with a check mark to change your answer. **Next photo**
   leaves the rest of them unlabeled. Two deer standing close together are two animals: it asks about both.
4. **Skip** if you're not sure: a wrong label hurts more than a missing one. **Undo** takes back your last taps, one at a time.
5. Watch the bars under **Labeled so far**: **30 of each to start, 100+ for good results.** Label at least 30 bucks and 30 does, then
   [train it](train-it-or-go-back-to-the-starter.md); keep going to 100 or more of each and train again.

![Teach on a phone: What is the outlined animal?, a photo with a yellow outline around a small deer and that deer close up beside it, Animal 2 of 2 in this photo, its guess, and big Buck, Doe, Fawn, Deer can't tell, Not a deer and Not an animal buttons, with Skip, Next photo, Another animal… and Undo](../images/web-teach-label.webp)

- An animal that's small in the photo gets a **close-up** beside it, with the same yellow edge. Tap the close-up to see it
  large. Other animals behind it get their turn next.
- Can't see enough? Tap the photo to see all of it, large, then zoom in. **✕**, Esc or Back closes it.
- A photo that can't be opened (its file is gone or damaged) is left out by itself, and nothing is saved for it.
  *"Your photos can’t be opened right now"*: check that the [photo storage](check-the-server-status.md) is on and
  connected, then tap **Try again**.
- Spotted a wrong animal while looking at a photo? Tap **Wrong animal?** under it and tap what it really is, right
  there ([fix a wrong animal](fix-a-wrong-animal.md)). It counts at once, and it's a label for training too.
- Every label here (but **Skip** and **Not a deer**) counts right away too: that animal counts as what you said.
  Photos that come in later and look the same follow. The ones you have already change only when it trains.
- Only one photo per camera per hour is shown, so a burst of near-identical frames doesn't use up your taps.
- **Another animal…** lists only the animals turned on in [Animals in your area](choose-the-animals-in-your-area.md).
- *"The animal models aren’t installed"*: tap **Detection models** there and [download them](download-the-detection-models.md).
- *"Nothing to label yet"*: no photos are ready yet. It says how many older ones are still being prepared; see
  **Settings → Status** too.
- *"Nothing left to label right now"*: you've seen every animal. New photos bring more.

<details>
<summary>More detail</summary>

In our test on one archive, with the BioCLIP 2 animal model, 30 bucks and 30 does got about 74% of bucks vs does
right, 100 of each about 80%, and 300 of each about 83% (about 90% at night, where the infrared shows antlers well,
and about 76% by day). With the older BioCLIP model the same taps got a little less. Yours may do better or worse:
every camera is different.

Everything stays on your server: the photos are only shown to you (the admin); share keys and the CheapHunter app
never see them. Your labels (in `forecast.db`) and what it learned (`/data/trained_classifier.json`) are in your
backups and never sent anywhere.

</details>
