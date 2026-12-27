---
title: Teach it bucks and does
summary: Open Teach on your phone and tap Buck, Doe, Fawn or another answer for each cropped animal; 30 of each to start, 100+ for good results, then train.
keywords: teach, label, buck, doe, fawn, train, classifier, antlers, crops
synonyms: it can't tell bucks from does, every deer says deer, no buck forecast, label my photos, train the ai, mark bucks
section: Teach
order: 10
image: web-teach-label.webp
disclaimers: privacy, regs
---
The only way to get bucks and does apart: the built-in starter calls every deer just "deer". Before you start, the
[detection models](download-the-detection-models.md) must be installed and your photos processed.

1. Open **Teach** (the tab shows up once the server has found animals in your photos). It shows one animal at a time, cropped from your own photos, the ones it's least sure about first.
2. Tap what it is: **Buck** (any antlers, spikes too), **Doe** (head visible, no antlers), **Fawn** (spots),
   **Deer, can't tell**, **Not a deer**, **Not an animal** (leaves, a shadow, the feeder), or pick the right animal
   under **Other species**.
3. **Skip** if you're not sure: a wrong label hurts more than a missing one. **Undo** takes back the last few taps.
4. Watch the bars: **30 of each to start, 100+ for good results.** Label at least 30 bucks and 30 does, then
   [train it](train-it-or-go-back-to-the-starter.md); keep going to 100 or more of each and train again.

![The Teach page on a phone: bars for bucks, does and fawns labeled, a cropped animal, its guess, and big Buck, Doe, Fawn, Deer can't tell, Not a deer, Not an animal and Skip buttons, with Other species and Undo](../images/web-teach-label.webp)

- Spotted a wrong animal while looking at a photo? Click **Wrong animal?** under it and tap what it really is, right
  there ([fix a wrong animal](fix-a-wrong-animal.md)). It counts at once, and it's a label for training too.
- Every label here (but **Skip** and **Not a deer**) counts right away too: that box counts as what you said, and
  photos that look the same follow.
- Only one crop per camera per hour is shown, so a burst of near-identical frames doesn't use up your taps.
- **Other species** lists only the animals checked in [Animals in your area](choose-the-animals-in-your-area.md).
- *"Teaching needs the animal models first"*: [download the models](download-the-detection-models.md) in
  **Settings → Advanced → Detection models**.
- *"Nothing to label yet"*: no photos have been processed with the models yet: check **Settings → Status**.
- *"Nothing left to label right now"*: you've seen every crop. New photos bring more.

<details>
<summary>More detail</summary>

In our test on one archive, with the BioCLIP 2 animal model, 30 bucks and 30 does got about 74% of bucks vs does
right, 100 of each about 80%, and 300 of each about 83% (about 90% at night, where the infrared shows antlers well,
and about 76% by day). With the older BioCLIP model the same taps got a little less. Yours may do better or worse:
every camera is different.

Everything stays on your server: the crops are only shown to you (the admin); share keys and the CheapHunter app
never see them. Your labels (in `forecast.db`) and what it learned (`/data/trained_classifier.json`) are in your
backups and never sent anywhere.

</details>
