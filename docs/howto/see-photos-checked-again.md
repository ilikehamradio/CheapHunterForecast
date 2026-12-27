---
title: Move to the better animal model and see the photos checked again
summary: Download BioCLIP 2 under Settings → Advanced → Detection models; the server moves to it by itself and checks the photos the old model was unsure about again, in the background, with Pause, See what changed and Undo.
keywords: bioclip 2, better animal model, new model, re-check, checking photos again, pause, resume, see what changed, undo, threshold, unsure photos
synonyms: upgrade the species model, my labels changed, why is it checking my photos again, stop the re-check, undo the re-check, better species, new ai model
section: Models and counting
order: 15
image: settings-models-recheck.webp
disclaimers: privacy
---
BioCLIP 2 tells species apart better than the first BioCLIP, and bucks from does a little better once you've taught
it. A server updated from an older version offers it once.

1. Open **Settings → Advanced → Detection models**. **A better animal model is ready for you: BioCLIP 2** shows
   there. Click **Download BioCLIP 2** (a one-time download, like the first models).
2. When it's in, the server moves to it by itself (no restart) and says so: **Your server now tells species apart
   with BioCLIP 2**. Click **OK, got it** when you've read it.
3. In the background, behind any new photos, it reads again with BioCLIP 2 first the animals you labeled (so what
   you taught it carries over: it trains itself again on them), then the ones the old model was less than 60% sure
   of, and any it never sorted. The bar shows how far it is and about how long is left.
4. **Pause** stops it where it is, even across a restart; **Resume** carries on from there.

![The Detection models card after the move to BioCLIP 2: the notice with OK got it, Checking older photos with the new model at 40% with the animals done, changed so far and time left, Pause, the Expert threshold with how many photos it would read, and See what changed with Show them and Undo this check](../images/settings-models-recheck.webp)

- Your own labels and [fixes](fix-a-wrong-animal.md) are never changed by it.
- **See what changed** lists each run: **Show them** shows every animal it relabeled, old against new (click one's
  picture to see the whole photo), and **Undo this check** puts back the labels it replaced. Your fixes made since stay.
- The CheapHunter app shows the same progress, with Pause and Resume, on its Server screen.
- It all runs on your own server: no photo or label is sent anywhere.

<details>
<summary>Expert: which photos are checked again, and how long it takes</summary>

**Expert: which photos are checked again** sets the threshold (40% to every photo; 60% by default,
`RECHECK_BELOW`). Before you click **Use this** it says how many photos and animals that would read, and about how
long. Photos the old model was sure of keep their labels.

Reading an animal again takes BioCLIP 2 about a tenth to a quarter of a second on a typical home server (more on a
Raspberry Pi), so 10,000 animals take about 20 minutes to 1 hour there. New photos always go first.

The old model's file (`embedder.onnx`) can be deleted once the move is done; keep it if you might want to go back.
Going back is copying it in and removing `embedder-bioclip2.onnx`: what it had learned comes back with it. A server
with no internet can be given `embedder-bioclip2.onnx` by hand, like the other models
([build or copy them yourself](../setup-guide.md#instead-build-or-copy-them-yourself-offline-servers)).

</details>
