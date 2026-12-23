---
title: Fix "photos were labelled by a different species model"
summary: After a restore or bringing in results, install that model's classifier.json, or press Relabel with this server's model.
keywords: different species model, relabel, labels, restore, merge, classifier
synonyms: labelled by a different model, species labels wrong after restore, relabel photos, mismatched labels
section: Models and counting
order: 30
image: settings-models.webp
disclaimers: none
---
Every label remembers which species model made it. Labels from a model this server doesn't have are kept as they
were, and the Detection models card says **N photos were labelled by a different species model than this server
has.**

1. Open **Settings → Advanced → Detection models**.
2. Have the old model's `classifier.json`? [Install it](install-your-own-species-model.md). The photos it agrees
   with stop counting as "another model".
3. Don't have it any more? Press **Relabel with this server's model**: every one of those photos gets this server's
   label.

![The Detection models card with its Details](../images/settings-models.webp)

The labels from the old model are replaced when you relabel; a backup made before keeps them.
