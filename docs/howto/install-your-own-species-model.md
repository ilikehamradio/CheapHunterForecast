---
title: Install your own species model (classifier.json)
summary: Settings → Advanced → Detection models → Species model and re-check → Install your own model, and pick the file; every photo is relabeled with it.
keywords: classifier.json, own species model, custom model, upload classifier, export tool
synonyms: use my own model, custom classifier, upload model file, replace species model, my trained model
section: Models and counting
order: 20
image: settings-species-model.webp
disclaimers: own-model
---
Out of the box the server tells species apart with its built-in starter. If you made your own species model with
the [export tool](../../tools/export/README.md), install it here.

1. Open **Settings → Advanced → Detection models → Species model and re-check**.
2. Tap **Install your own model** and pick the file.
3. You'll see "Installed your species model", and **In use** says **Your own model**. While every photo is labeled
   again, it says **Updating animal labels in the background…**

![The Species model screen: In use, the built-in species list, and the Install your own model button with what the file must be](../images/settings-species-model.webp)

- The one it replaces is kept as `classifier.json.bak`.
- If the file is wrong, the message says why and nothing changes. It must be the export tool's JSON, made for
  the animal model your server uses (768 values for BioCLIP 2, 512 for BioCLIP), with plain lowercase class names, at
  most 8 MB.
- The model stays on your server. You're responsible for the model you install.
- Copying a `classifier.json` into the models folder by hand works too: the server notices it within a minute, or
  at the next start, and labels the photos again.
