# Model export

Builds the files the server reads from `data/models/` (or `MODELS_DIR`):

| File | Source | License | Size |
|---|---|---|---|
| `megadetector.onnx` | MegaDetector v6 `MDV6-apa-rtdetr-c` (RT-DETRv2, ResNet-18) | Apache-2.0 weights and code | 80 MB |
| `embedder-bioclip2.onnx` | BioCLIP 2 image encoder (`imageomics/bioclip-2`, ViT-L/14), weights quantized to 8 bits (`--int8`) | MIT | 309 MB |
| `embedder.onnx` | BioCLIP image encoder (`hf-hub:imageomics/bioclip`, ViT-B/16): the older model, still read when BioCLIP 2 isn't there | MIT | 345 MB |
| `classifier.json` | Optional: logistic regression on BioCLIP embeddings of **your** labeled crops | yours | ~150 KB |
| `src/chforecast/starter_classifier.json` | The zero-shot starter head, **in the repo** (`starter` below) | GPL-3.0-or-later, from MIT BioCLIP | ~90 KB |
| `src/chforecast/starter_classifier_bioclip2.json` | The same for BioCLIP 2 (`starter --model bioclip2`) | GPL-3.0-or-later, from MIT BioCLIP 2 | ~130 KB |

Without `classifier.json` the server uses the starter, so species work as soon as the detector and embedder are
installed. Users can then teach it bucks and does in the web app (Teach page), on the server, with no export tool.

The tool runs in its own virtual environment with PyTorch (CPU). None of that reaches the server, which needs only
ONNX Runtime, NumPy and Pillow. No Ultralytics (AGPL) code or weights are involved.

## Run it

```sh
# detector + BioCLIP 2 embedder, 8-bit (about 2 GB of downloads the first time, then cached)
tools/export/export_models.sh

# plus the classifier, from a folder of embedding chunks and a folder of label CSVs
tools/export/export_models.sh --emb /path/to/emb --labels /path/to/labels
```

The first run creates `tools/export/.venv` (gitignored). Single steps:

```sh
tools/export/.venv/bin/python tools/export/export_models.py detector   [--variant c|e] [--out DIR]
tools/export/.venv/bin/python tools/export/export_models.py embedder   [--model bioclip|bioclip2] [--int8] [--out DIR]
tools/export/.venv/bin/python tools/export/export_models.py classifier --emb DIR --labels DIR [--out DIR]
```

Downloads are cached in `$CHF_EXPORT_CACHE` (default `~/.cache/chforecast-export`) and checked against pinned
hashes: the MegaDetector weights come from the Microsoft AI for Good Lab's Zenodo record 15398270, the RT-DETRv2
model code from the PytorchWildlife 1.3.1 wheel on PyPI (only its `rtdetrv2_pytorch` folder is used, and nothing is
installed from it), and BioCLIP and BioCLIP 2 from Hugging Face (anonymous: no token is sent; BioCLIP 2 at the pinned
revision `2957b322090f9cb17ae72c71981c7218a28d81e0`).

**BioCLIP 2** (`--model bioclip2`) is exported the same way (opset 17, one file, ONNX metadata `chf.embedder`,
`chf.dim` 768, `chf.precision`). `--int8` then quantizes its MatMul and Gemm weights to 8 bits (ONNX Runtime's
dynamic quantization, per channel): a quarter of the size, and it runs on any CPU. It was checked against the full-size
export on 1,754 labeled crops of a test archive before it was published (results under the release, below).

`--variant e` exports `MDV6-apa-rtdetr-e` (ResNet-101, 76M parameters, 1.2 GB download): slightly better recall,
several times slower on CPU.

## The starter classifier (zero-shot, in the repo)

```sh
tools/export/.venv/bin/python tools/export/export_models.py starter
```

rebuilds `src/chforecast/starter_classifier.json` from [starter_prompts.json](starter_prompts.json);
`starter --model bioclip2` builds `src/chforecast/starter_classifier_bioclip2.json` from the same prompts with BioCLIP
2's text encoder. It loads the
same official BioCLIP weights as the embedder (`hf-hub:imageomics/bioclip`, anonymous download), embeds every
prompt with BioCLIP's **text** encoder (open_clip's tokenizer, the OpenAI CLIP BPE vocabulary, MIT), averages and
normalizes the prompts of each class, and writes a linear head in the `classifier.json` format:
`coef = logit_scale × class embedding` (BioCLIP's learned logit scale, 100), intercept 0. The prompts follow
BioCLIP's taxonomic + common-name style ("a camera trap photo of Animalia Chordata Mammalia ... Procyon lotor with
common name raccoon."), in four camera-trap templates.

Zero-shot, BioCLIP could not tell bucks, does and fawns apart on camera-trap crops (worse than guessing in our
test), so the shipped starter says "deer" for all of them: `deer_subclasses` adds buck, doe and fawn rows that copy
the deer row 3 logits lower, only so the web app's training has rows to move. (`deer_split`, also supported, gives
the sub-classes their own prompt directions; it didn't work for buck vs doe.) Domestic dog and cat are left out:
zero-shot they took most coyotes and foxes.

It is derived only from BioCLIP and the prompts: no photos, no labels, no user data. The prompts and the class list were
chosen by checking the result against one private, labeled archive (see HANDOFF.md, "Starter classifier"); that
archive and its labels are not in the repo and the head contains nothing from them. Reproducible: the same BioCLIP
revision and prompts give the same file (the `prompts_sha256` field records which prompts; the shipped file was
built from Hugging Face revision `ce901ab3c6a913f9e9ef94ce6d27761069f4f01c` of `imageomics/bioclip`).

## What the files contain

- **megadetector.onnx**: input `images` [1,3,640,640], RGB scaled to 0..1. RT-DETR was trained on plain resizes, so
  the photo is stretched to 640x640, not letterboxed; the ONNX metadata `chf.resize=stretch` tells
  `chforecast.models.Detector`. Output [1,7,300]: cx, cy, w, h in input pixels, then sigmoid scores for animal,
  person, vehicle (the YOLOv8 layout, metadata `chf.layout=xywh_scores`). The export is checked against PyTorch.
- **embedder.onnx**: input `pixels` [N,3,224,224], CLIP mean/std normalized; output [N,512], not normalized
  (`Classifier.embed` L2-normalizes).
- **classifier.json**: `{classes, coef, intercept}` plus notes. Trained like the original pipeline:
  `LogisticRegression(C=4.0, max_iter=3000)` with square-root class weights, on L2-normalized embeddings (the same
  normalization the server applies), classes with at least 3 labels. The tool prints a held-out report (80/20
  split), then fits the shipped model on every label.

Embedding chunks are `*.npz` files with `ids` (crop ids, `photo/path.jpg#k`) and `vecs` (512-d); label CSVs have
`crop_id,label[,source,note]` columns, and files named `user*.csv` load last and win.

## The models-v2 release: BioCLIP 2

Since the server version that added BioCLIP 2 (`models_manifest.json` release `models-v2`), **Download models** fetches `megadetector.onnx`
from `models-v1` (unchanged, below) and `embedder-bioclip2.onnx` from the GitHub release
[`models-v2`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v2) ("Detection models v2"):

| File | Size (bytes) | SHA-256 |
|---|---|---|
| `embedder-bioclip2.onnx` | 309322239 | `31507daebd36dd1b4634d05d123c67db3db9f6a37aac1e87fecc78f5e2cac468` |

How it was made: `export_models.py embedder --model bioclip2 --int8` (Hugging Face `imageomics/bioclip-2` at revision
`2957b322090f9cb17ae72c71981c7218a28d81e0`, PyTorch 2.x, ONNX opset 17, then ONNX Runtime dynamic quantization:
MatMul and Gemm weights in signed 8 bits, per channel; the attention's activation products stay in float).
Metadata `chf.embedder=bioclip2`, `chf.precision=int8`, `chf.dim=768`; checked for local paths and user names like
the v1 files. The server embeds one crop per run with it (dynamic quantization scales each run's activations
together, so a crop must not share a run with others).

**8-bit against full size**, on 1,754 labeled crops of a test archive (9 kinds: bucks, does, raccoons, turkeys,
coyotes, birds, hogs, foxes, opossums; only totals kept), through the server's own preprocessing; grouped 5-fold
cross-validation by camera and day for the trained heads (C = 16):

| | BioCLIP | BioCLIP 2 full size (1,216 MB) | BioCLIP 2 8-bit (309 MB) |
|---|---|---|---|
| Starter (zero-shot) species right | 83.1% | 91.6% | 90.6% |
| Trained head, species right | 94.0% | 95.6% | 95.7% |
| Trained head, all 9 kinds right | 83.8% | 85.5% | 85.7% |
| Trained, buck against doe | 83.4% | 85.4% | 84.9% |
| Seconds per crop (8 CPU threads) | 0.08 | 0.33 | 0.12 |

Mean cosine between the 8-bit and full-size embeddings 0.995 (lowest 0.937). Every difference is within about a point,
so the 8-bit file is the one released: a quarter of the size and nearly three times as fast.

## The models-v1 release

The server's **Download models** button and `chforecast models download` fetch `megadetector.onnx` (and, on servers
older than BioCLIP 2, `embedder.onnx`) from the GitHub release
[`models-v1`](https://github.com/ilikehamradio/CheapHunterForecast/releases/tag/models-v1) ("Detection models v1"),
and accept them only if their size and SHA-256 match `src/chforecast/models_manifest.json`:

| File | Size (bytes) | SHA-256 |
|---|---|---|
| `megadetector.onnx` | 80240969 | `cbbee844f4c44eeeb7ddb2656bec56fec1c53a5939626b5ef0995e5e16c871f8` |
| `embedder.onnx` | 344948909 | `39c69bc3f90edeabd98a3acda64c16bfefb663b2d0048fdb9c3c63f5cdac00b2` |

How they were made: `export_models.sh` (detector variant `c`, the default) with the pinned inputs above
(MegaDetector `MDV6-apa-rtdetr-c.pth` from Zenodo, md5 `3992888e26f627ee5a4ff9f116be97c3`; BioCLIP from Hugging
Face `imageomics/bioclip`), PyTorch 2.x, ONNX opset 17. Before publishing they were checked to load in
`chforecast.models` (metadata `chf.layout=xywh_scores`, `chf.resize=stretch`) and their ONNX metadata, graph names
and strings were checked for local paths and user names (there are none: the exporter writes only the `chf.*`
metadata, and PyTorch's export strips source locations). `classifier.json` is never part of the release: it is
trained from your own labels.

The release assets are collected by [release_assets.sh](release_assets.sh), which refuses files that don't match
the manifest and adds [release/NOTICE.txt](release/NOTICE.txt), the license texts (`release/LICENSE-*.txt`:
Apache-2.0 from apache.org; the BioCLIP, BioCLIP 2, OpenAI CLIP and open_clip MIT licenses from their repositories) and
`SHA256SUMS`:

```sh
tools/export/release_assets.sh data/models /tmp/models-v2       # the files of the manifest's own release only
GH_TOKEN=... gh release create models-v2 /tmp/models-v2/* --repo ilikehamradio/CheapHunterForecast \
    --target <commit on master that has the manifest> --title "Detection models v2" --latest=false --notes-file notes.md
# models-v1, as it was made:
tools/export/release_assets.sh data/models /tmp/models-v1
GH_TOKEN=... gh release create models-v1 /tmp/models-v1/* --repo ilikehamradio/CheapHunterForecast \
    --target <commit on master that has the manifest> --title "Detection models v1" --latest=false --notes-file notes.md
```

`--latest=false` keeps the app's newest `vX.Y.Z` release as GitHub's "latest" (the installer one-liner downloads
`releases/latest/download/install.sh`), and the `models-*` tag doesn't match the image workflow's `v*` trigger.

**Rebuilding.** A rebuild with other library versions gives files that work the same but hash differently, so
they can't replace `models-v1`'s files: a new export is published as `models-v2`, with a new manifest in the server
code (`release`, `base_url`, sizes and hashes; `min_server` if it needs a newer server), so every server version
keeps downloading exactly the files it was released with. A file you exported yourself and copied into
`/data/models` is used as it is; the web app shows it as "your own copy", and **Replace with the release's files**
(or `chforecast models download --replace`) swaps it for the release's.

## Check the exported models

```sh
tools/export/.venv/bin/python tools/export/verify_models.py --archive /path/to/archive --labels /path/to/labels
```

For an archive processed by the older DeerCam pipeline (photos plus `_analysis/data/photos*.jsonl` and
`_analysis/data/emb/`). It only reads the archive. It compares ONNX with PyTorch, the server's preprocessing with
the cached embeddings, the detector's boxes with the archive's MegaDetector v5a boxes, and runs detector -> crop ->
embed -> classify through `chforecast.models` on a few labeled photos.

## Third-party models and tools: licenses and attribution

The ONNX models are not committed to the repo or baked into the Docker image (`data/` is excluded). The project
publishes one export of them as the GitHub releases `models-v1` and `models-v2` (above), which the server's **Download models**
step fetches; the only model files in the repo and the image are the small starter heads, `starter_classifier.json` and `starter_classifier_bioclip2.json`. Whoever
redistributes the `.onnx` files ships the attributions below with them (Apache-2.0 asks for the license text and a
notice of changes; CC BY 4.0 asks for credit, a link to the license and a note of changes; MIT asks for its
notice): [release/NOTICE.txt](release/NOTICE.txt) and the `release/LICENSE-*.txt` files do that.

| Item | Publisher, source | License | Notes |
|---|---|---|---|
| MegaDetector v6 `MDV6-apa-rtdetr-c/e` weights | Microsoft AI for Good Lab, Zenodo record 15398270 | Apache-2.0 (per the MegaDetector model zoo; the Zenodo record as a whole is CC BY 4.0) | Both permit redistribution and are GPL-3.0 compatible. Credit "MegaDetector, Microsoft AI for Good Lab" (Beery, Morris, Yang 2019; Hernandez et al. 2024). |
| RT-DETRv2 model code | lyuwenyu/RT-DETR, taken from the PytorchWildlife 1.3.1 wheel (MIT) on PyPI | Apache-2.0 | Used only while exporting; not installed, not vendored. Nothing from Ultralytics (AGPL-3.0). |
| BioCLIP 2 weights | Imageomics Institute, Hugging Face `imageomics/bioclip-2` (revision pinned) | MIT (Copyright (c) 2023-2026 Imageomics Institute) | Trained from LAION's OpenCLIP ViT-L/14 `laion/CLIP-ViT-L-14-laion2B-s32B-b82K` (MIT) on TreeOfLife-200M (metadata CC0-1.0; the images keep their own licenses and aren't redistributed, nor are any in the weights' release). Released here with 8-bit weights (a change noted in NOTICE.txt). Cite Gu et al. 2025, "BioCLIP 2: Emergent Properties from Scaling Hierarchical Contrastive Learning". |
| `starter_classifier_bioclip2.json` (in the repo) | Built here from the BioCLIP 2 text encoder and the same prompts | GPL-3.0-or-later (this project), derived from MIT-licensed BioCLIP 2 | Ships in the repo and the Docker image. MIT notice: Copyright (c) 2023-2026 Imageomics Institute. |
| BioCLIP weights | Imageomics Institute, Hugging Face `imageomics/bioclip` | MIT | Fine-tuned from OpenAI CLIP ViT-B/16 (MIT). Trained on TreeOfLife-10M (iNat21, BIOSCAN-1M, EOL images under their own licenses; the images aren't redistributed). The authors ask that derivative products be open source; this project is GPL-3.0-or-later. Cite Stevens et al. 2024. |
| open_clip | mlfoundations/open_clip | MIT | Export only. Its tokenizer's BPE vocabulary is OpenAI CLIP's (MIT). |
| `starter_classifier.json` (in the repo) | Built here from the BioCLIP text encoder and this repo's prompts | GPL-3.0-or-later (this project), derived from MIT-licensed BioCLIP | Ships in the repo and the Docker image. Credit: BioCLIP, Imageomics Institute (Stevens et al. 2024); MIT notices: Copyright (c) 2023-2024 Imageomics Institute; open_clip: Copyright (c) 2012-2021 Gabriel Ilharco, Mitchell Wortsman, Nicholas Carlini, Rohan Taori, Achal Dave, Vaishaal Shankar, John Miller, Hongseok Namkoong, Hannaneh Hajishirzi, Ali Farhadi, Ludwig Schmidt. |
| PyTorch, torchvision, ONNX, ONNX Runtime, timm, scikit-learn, NumPy, Pillow, PyYAML, huggingface_hub | PyPI / download.pytorch.org | BSD / Apache-2.0 / MIT / HPND | Export only; the server already depends on ONNX Runtime, NumPy and Pillow. |

The export tool contacts only PyPI, download.pytorch.org (venv setup), Zenodo and Hugging Face (anonymous, telemetry
off). It sends nothing about you or your photos. The species classifier is trained from your own labels and stays
on your machine: keep `classifier.json` out of git. The same goes for what the web app's Teach page learns
(`/data/trained_classifier.json`) and the labels behind it (in `forecast.db`): they stay on your server.
