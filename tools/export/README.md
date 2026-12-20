# Model export

Builds the three files the server reads from `data/models/` (or `MODELS_DIR`):

| File | Source | License | Size |
|---|---|---|---|
| `megadetector.onnx` | MegaDetector v6 `MDV6-apa-rtdetr-c` (RT-DETRv2, ResNet-18) | Apache-2.0 weights and code | 80 MB |
| `embedder.onnx` | BioCLIP image encoder (`hf-hub:imageomics/bioclip`, ViT-B/16) | MIT | 345 MB |
| `classifier.json` | Logistic regression on BioCLIP embeddings of **your** labeled crops | yours | ~150 KB |

The tool runs in its own virtual environment with PyTorch (CPU). None of that reaches the server, which needs only
ONNX Runtime, NumPy and Pillow. No Ultralytics (AGPL) code or weights are involved.

## Run it

```sh
# detector + embedder (about 1 GB of downloads the first time, then cached)
tools/export/export_models.sh

# plus the classifier, from a folder of embedding chunks and a folder of label CSVs
tools/export/export_models.sh --emb /path/to/emb --labels /path/to/labels
```

The first run creates `tools/export/.venv` (gitignored). Single steps:

```sh
tools/export/.venv/bin/python tools/export/export_models.py detector   [--variant c|e] [--out DIR]
tools/export/.venv/bin/python tools/export/export_models.py embedder   [--out DIR]
tools/export/.venv/bin/python tools/export/export_models.py classifier --emb DIR --labels DIR [--out DIR]
```

Downloads are cached in `$CHF_EXPORT_CACHE` (default `~/.cache/chforecast-export`) and checked against pinned
hashes: the MegaDetector weights come from the Microsoft AI for Good Lab's Zenodo record 15398270, the RT-DETRv2
model code from the PytorchWildlife 1.3.1 wheel on PyPI (only its `rtdetrv2_pytorch` folder is used, and nothing is
installed from it), and BioCLIP from Hugging Face (anonymous: no token is sent).

`--variant e` exports `MDV6-apa-rtdetr-e` (ResNet-101, 76M parameters, 1.2 GB download): slightly better recall,
several times slower on CPU.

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

## Check the exported models

```sh
tools/export/.venv/bin/python tools/export/verify_models.py --archive /path/to/archive --labels /path/to/labels
```

For an archive processed by the older DeerCam pipeline (photos plus `_analysis/data/photos*.jsonl` and
`_analysis/data/emb/`). It only reads the archive. It compares ONNX with PyTorch, the server's preprocessing with
the cached embeddings, the detector's boxes with the archive's MegaDetector v5a boxes, and runs detector -> crop ->
embed -> classify through `chforecast.models` on a few labeled photos.

## Third-party models and tools: licenses and attribution

Nothing here is committed to the repo or baked into the Docker image (`data/` is excluded); each install downloads
and exports its own copy. If you ever redistribute the exported `.onnx` files, ship the attributions below with them
(Apache-2.0 asks for the license text and a notice of changes; CC BY 4.0 asks for credit).

| Item | Publisher, source | License | Notes |
|---|---|---|---|
| MegaDetector v6 `MDV6-apa-rtdetr-c/e` weights | Microsoft AI for Good Lab, Zenodo record 15398270 | Apache-2.0 (per the MegaDetector model zoo; the Zenodo record as a whole is CC BY 4.0) | Both permit redistribution and are GPL-3.0 compatible. Credit "MegaDetector, Microsoft AI for Good Lab" (Beery, Morris, Yang 2019; Hernandez et al. 2024). |
| RT-DETRv2 model code | lyuwenyu/RT-DETR, taken from the PytorchWildlife 1.3.1 wheel (MIT) on PyPI | Apache-2.0 | Used only while exporting; not installed, not vendored. Nothing from Ultralytics (AGPL-3.0). |
| BioCLIP weights | Imageomics Institute, Hugging Face `imageomics/bioclip` | MIT | Fine-tuned from OpenAI CLIP ViT-B/16 (MIT). Trained on TreeOfLife-10M (iNat21, BIOSCAN-1M, EOL images under their own licenses; the images aren't redistributed). The authors ask that derivative products be open source; this project is GPL-3.0-or-later. Cite Stevens et al. 2024. |
| open_clip | mlfoundations/open_clip | MIT | Export only. |
| PyTorch, torchvision, ONNX, ONNX Runtime, timm, scikit-learn, NumPy, Pillow, PyYAML, huggingface_hub | PyPI / download.pytorch.org | BSD / Apache-2.0 / MIT / HPND | Export only; the server already depends on ONNX Runtime, NumPy and Pillow. |

The export tool contacts only PyPI, download.pytorch.org (venv setup), Zenodo and Hugging Face (anonymous, telemetry
off). It sends nothing about you or your photos. The species classifier is trained from your own labels and stays
on your machine: keep `classifier.json` out of git.
