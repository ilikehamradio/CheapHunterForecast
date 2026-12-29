---
title: Train it on your labels, or go back to the starter
summary: Tap Train now on the Teach page; it says how it did, then labels every photo again. Undo training goes back to the starter.
keywords: train now, revert, starter, test result, relabel, classifier, accuracy
synonyms: train the model, undo training, it got worse, start over, reset teach, how accurate is it
section: Teach
order: 20
image: web-teach-train.webp
disclaimers: forecast-limits
---
1. Open **Settings → Teach**. Once the bars under **Labeled so far** show enough labels, tap **Train now** under **Train**.
2. It takes a few seconds. **Last training** then tells you, in plain words, how it did on some of your labels it didn't
   train on.
3. Every stored photo is relabeled (but the ones you labeled or [fixed](fix-a-wrong-animal.md): they keep your
   answer), and the visits, the season log and the forecast are recounted in the background.
4. **Buck** and **Doe** get their own forecasts, and [buck photos](see-when-bucks-come-by.md) come first in **Settings → Photos**.

![Teach after training: the Labeled so far bars with 37 bucks and 36 does, and under Train where the species come from, the test result in plain words, and the Train now and Undo training buttons](../images/web-teach-train.webp)

- **Undo training**, then **Go back**, throws away what it learned and returns to the built-in starter. Your labels and fixes stay (and keep counting), so you
  can train again.
- Every few [fixes](fix-a-wrong-animal.md) it trains itself again, and keeps that only if it doesn't do worse.
- *The test result is poor?* Label more, especially the side you have fewer of (often bucks), and **Skip** anything
  unclear.
- Come back now and then: new photos bring new crops, and more labels make it better.
- Moved to a better animal model (BioCLIP 2)? It trains itself again on your labels, by itself, once your labeled
  animals have been read with the new model ([see the photos checked again](see-photos-checked-again.md)).

<details>
<summary>How it works</summary>

The classifier is a small linear layer on BioCLIP 2 image embeddings (or BioCLIP's, on a server that hasn't moved
yet). Training fits a correction to that layer on your labels (logistic regression, regularization C = 16 for
BioCLIP 2 and 4 for BioCLIP), with the starter kept as the baseline, so animals you never label keep the starter's
answer. The server stores each crop's embedding (1.5 KB per animal box with BioCLIP 2, 1 KB with BioCLIP), so
relabeling needs no models. What it learned on one model can't be used on the other, so a switch trains it again
from your labels; the old one is kept, and comes back if you go back to the old model.

</details>
