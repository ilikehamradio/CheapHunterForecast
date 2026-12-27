---
title: Choose the animals that live where your cameras are
summary: Settings → Animals: uncheck the animals that don't live there and click Save; it never picks them again.
keywords: animals in your area, species list, uncheck, bear, armadillo, skunk, wrong animal, classifier
synonyms: says bear but it's a raccoon, wrong species, no bears here, remove an animal, armadillo in the north, misidentified animal
section: Location, weather and animals
order: 20
image: settings-species.webp
disclaimers: regs
---
The starter classifier mixes up animals it sees badly at night, so a raccoon can come out as a bear, a skunk or an
armadillo. Turn off the animals that don't live there.

1. Open **Settings → Animals**.
2. **Uncheck** the animals that don't live where your cameras are. Deer (bucks, does and fawns) and "not an animal"
   are always on.
3. Click **Save**. It says **Animals saved: relabeling your photos**. Leaving the page before you save asks first.

![The Animals in your area card: deer and not an animal always on, a checklist of other animals with short hints, two unchecked, and a Save button](../images/settings-species.webp)

- Every stored animal box is relabeled in the background (no models needed); boxes those animals had get the
  next-best guess.
- **Only uncheck what you're sure of:** an animal turned off that does live there is counted as something else. Not
  sure? Leave it checked.
- No range map is looked up anywhere: the list is yours to set.
- Sorting photos is all it does: whether an animal is legal to hunt is for you and your state's regulations.

<details>
<summary>More detail</summary>

It works the same for the starter, your own `classifier.json` and what you taught on the Teach page. Older boxes
without an embedding get the new choice when they are embedded. `SPECIES_OFF` in `.env` only gives the starting
value.

</details>
