---
title: Train it on your labels, or go back to the starter
summary: Tap Train now on the Teach page; it says how it did, then relabels every photo. Revert to the starter undoes it.
keywords: train now, revert, starter, test result, relabel, classifier, accuracy
synonyms: train the model, undo training, it got worse, start over, reset teach, how accurate is it
section: Teach
order: 20
image: web-teach-train.webp
disclaimers: forecast-limits
---
1. On the **Teach** page, once the bars show enough labels, tap **Train now**.
2. It takes a few seconds and tells you, in plain words, how it did on some of your labels it didn't train on.
3. Every stored photo is relabeled (but the ones you labeled or [fixed](fix-a-wrong-animal.md): they keep your
   answer), and the visits, the season log and the forecast are recounted in the background.
4. **Buck** and **Doe** get their own forecasts, and [buck photos](see-when-bucks-come-by.md) lead the Photos tab.

![The Train card after training: species now come from the starter plus what you taught it, the test result in plain words, and the Revert to the starter button](../images/web-teach-train.webp)

- **Revert to the starter** throws away what it learned. Your labels and fixes stay (and keep counting), so you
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
