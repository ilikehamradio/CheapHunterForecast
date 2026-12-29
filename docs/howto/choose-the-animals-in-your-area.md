---
title: Choose the animals that live where your cameras are
summary: Settings → Animals: turn off the animals that don't live there; it saves by itself and never picks them again.
keywords: animals in your area, species list, uncheck, bear, armadillo, skunk, wrong animal, classifier
synonyms: says bear but it's a raccoon, wrong species, no bears here, remove an animal, armadillo in the north, misidentified animal, turn off an animal
section: Location, weather and animals
order: 20
image: settings-species.webp
disclaimers: regs
---
The computer mixes up animals it sees badly at night, so a raccoon can come out as a bear, a skunk or an
armadillo. Turn off the animals that don't live there.

1. Open **Settings → Animals**.
2. **Turn off** the switch of each animal that doesn't live where your cameras are. Deer (bucks, does and fawns) and
   "Not an animal" are **Always on**.
3. That's it: each switch saves by itself. A line under the list says when your photos are being relabeled, and then
   how many labels changed.

![The Animals page: deer and Not an animal marked Always on, then a switch for each other animal, like turkey, coyote, raccoon and fox, with a short hint under its name](../images/settings-species.webp)

- Every stored animal is relabeled in the background (no models needed); the ones you turned off get the
  next-best guess.
- **Only turn off what you're sure of:** an animal turned off that does live there is counted as something else. Not
  sure? Leave it on.
- No range map is looked up anywhere: the list is yours to set.
- Sorting photos is all it does: whether an animal is legal to hunt is for you and your state's regulations.

<details>
<summary>More detail</summary>

It works the same for the built-in species model, your own `classifier.json` and what you taught on the Teach page.
Older photos that aren't ready for relabeling get the new choice once they have been prepared. `SPECIES_OFF` in `.env`
only gives the starting value.

</details>
