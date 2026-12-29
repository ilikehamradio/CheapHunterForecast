---
title: Fix "photos were labeled by a different species model"
summary: After a restore or bringing in results, install that model's classifier.json, or tap Relabel with this server's model.
keywords: different species model, relabel, labels, restore, merge, classifier
synonyms: labeled by a different model, species labels wrong after restore, relabel photos, mismatched labels
section: Models and counting
order: 30
image: settings-species-model.webp
disclaimers: none
---
Every label remembers which species model made it. Labels from a model this server doesn't have are kept as they
were, and the **Species model** screen says **N photos were labeled by a different species model than this server
has.**

1. Open **Settings → Advanced → Detection models → Species model and re-check**.
2. Have the other model's `classifier.json`? [Install it](install-your-own-species-model.md). The photos it agrees
   with stop counting as "another model".
3. Don't have it any more? Tap **Relabel with this server's model**, then **Relabel them**: every one of those photos
   gets this server's label.

![The Species model screen: the model in use, and the Install your own model button](../images/settings-species-model.webp)

The labels from the other model are replaced when you relabel; a backup made before keeps them. Your own fixes stay.
