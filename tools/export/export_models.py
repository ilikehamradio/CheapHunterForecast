#!/usr/bin/env python3
"""Export the detector and species models to ONNX and train the species classifier.

Runs in its own tool environment (PyTorch CPU, open_clip, scikit-learn), never in the server: the server only needs
onnxruntime, numpy and Pillow. See tools/export/README.md.

    tools/export/.venv/bin/python tools/export/export_models.py detector   [--out DIR] [--variant c|e]
    tools/export/.venv/bin/python tools/export/export_models.py embedder   [--out DIR] [--model bioclip2 --int8]
    tools/export/.venv/bin/python tools/export/export_models.py classifier --emb DIR --labels DIR [--out DIR]
    tools/export/.venv/bin/python tools/export/export_models.py starter    [--prompts FILE] [--starter-out FILE] [--model bioclip2]

Outputs (default ./data/models, or $MODELS_DIR):
  megadetector.onnx   MegaDetector v6 "MDV6-apa-rtdetr" (Apache-2.0 weights, Apache-2.0 RT-DETRv2 code).
                      Input [1,3,640,640] RGB 0..1, stretched to 640x640 (no letterbox; ONNX metadata
                      chf.resize=stretch tells models.Detector). Output [1, 4+3, 300]: cx, cy, w, h in input pixels,
                      then per-class sigmoid scores (animal, person, vehicle), the YOLOv8 layout models.py reads.
  embedder.onnx       BioCLIP image encoder (open_clip hf-hub:imageomics/bioclip, ViT-B/16, MIT).
                      Input [N,3,224,224] CLIP-normalized, output [N,512], not normalized (models.py L2-normalizes).
  embedder-bioclip2.onnx  (--model bioclip2 --int8) BioCLIP 2 image encoder (imageomics/bioclip-2, ViT-L/14, MIT),
                      the same input, output [N,768]; weights quantized to 8 bits. Metadata chf.embedder/chf.precision.
  classifier.json     {"classes", "coef", "intercept", ...} logistic regression on L2-normalized embeddings.
  starter_classifier.json  (starter) the zero-shot head the server ships with, in the same format: each class's
                      weights are BioCLIP's logit scale times the mean text embedding of its prompts
                      (tools/export/starter_prompts.json); derived only from BioCLIP, no photos or labels.

Downloads go to $CHF_EXPORT_CACHE (default ~/.cache/chforecast-export) and are checked against pinned hashes.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import types
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np

CACHE = Path(os.environ.get("CHF_EXPORT_CACHE", Path.home() / ".cache" / "chforecast-export"))
# Hugging Face downloads stay anonymous: never send a stored token, no telemetry.
os.environ.setdefault("HF_HUB_DISABLE_IMPLICIT_TOKEN", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

# MegaDetector v6 Apache-2.0 RT-DETRv2 weights (Microsoft AI for Good Lab, Zenodo record 15398270) and the
# RT-DETRv2 model code (lyuwenyu/RT-DETR, Apache-2.0) as shipped with the MegaDetector configs in PytorchWildlife
# 1.3.1 (MIT). Only the rtdetrv2_pytorch subtree of the wheel is used; nothing from Ultralytics.
PW_WHEEL = ("https://files.pythonhosted.org/packages/0c/73/95ed1f0573028e391d81672db0502aa1274b56f2f78bed7d0bab83b04a07/"
            "pytorchwildlife-1.3.1-py3-none-any.whl",
            "sha256", "9c678e5a7f44dce53d0235f541cf3b87e537c1bc107261bb8deda01add4b5ad6")
RTDETR_SUBTREE = "PytorchWildlife/models/detection/rtdetr_apache/rtdetrv2_pytorch/"
MD_VARIANTS = {
    "c": ("MDV6-apa-rtdetr-c.pth", "md5", "3992888e26f627ee5a4ff9f116be97c3", "rtdetrv2_r18vd_120e_megadetector.yml"),
    "e": ("MDV6-apa-rtdetr-e.pth", "md5", "6f8855d147ef17dc123c2f21fcb554b7", "rtdetrv2_r101vd_6x_megadetector.yml"),
}
MD_URL = "https://zenodo.org/records/15398270/files/{}?download=1"
BIOCLIP = "hf-hub:imageomics/bioclip"
# The embedders the server knows (chforecast.models.EMBEDDERS): the ONNX file, its output size, and where the
# weights come from. BioCLIP 2 is pinned to a Hugging Face revision; its files are fetched anonymously.
EMBEDDERS = {
    "bioclip": {"file": "embedder.onnx", "dim": 512, "hub": BIOCLIP,
                "starter": "starter_classifier.json", "title": "BioCLIP (ViT-B/16)"},
    "bioclip2": {"file": "embedder-bioclip2.onnx", "dim": 768, "repo": "imageomics/bioclip-2",
                 "revision": "2957b322090f9cb17ae72c71981c7218a28d81e0",
                 "starter": "starter_classifier_bioclip2.json", "title": "BioCLIP 2 (ViT-L/14)"},
}
MD_SIZE = 640
NUM_CLASSES = 3

# Classifier training, as DeerCam did it (its deercam.py classify()).
C = 4.0
MAX_ITER = 3000
MIN_PER_CLASS = 3
VALID = {"buck", "doe", "fawn", "deer", "turkey", "bear", "coyote", "raccoon", "rabbit", "bird", "squirrel",
         "opossum", "fox", "bobcat", "hog", "skunk", "armadillo", "dog", "cat", "other", "none"}
DEER = ("buck", "doe", "fawn", "deer")


# --------------------------------------------------------------------------- downloads
def file_hash(path: Path, algo: str) -> str:
    h = hashlib.new(algo)
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def fetch(url: str, name: str, algo: str, digest: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    dest = CACHE / name
    if dest.exists() and file_hash(dest, algo) == digest:
        return dest
    print(f"downloading {url}", flush=True)
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "chforecast-export"})
    with urllib.request.urlopen(req) as r, tmp.open("wb") as f:
        while block := r.read(1 << 20):
            f.write(block)
    got = file_hash(tmp, algo)
    if got != digest:
        tmp.unlink()
        sys.exit(f"{name}: {algo} {got} does not match the pinned {digest}")
    tmp.replace(dest)
    return dest


def rtdetr_code() -> Path:
    """Unpacks the RT-DETRv2 subtree of the pinned wheel; returns the directory to put on sys.path."""
    root = CACHE / "rtdetrv2-pw131"
    if not (root / "rtdetrv2_pytorch" / "src").exists():
        url, algo, digest = PW_WHEEL
        whl = fetch(url, url.rsplit("/", 1)[1], algo, digest)
        with zipfile.ZipFile(whl) as z:
            for m in z.namelist():
                if m.startswith(RTDETR_SUBTREE) and not m.endswith("/"):
                    out = root / "rtdetrv2_pytorch" / m[len(RTDETR_SUBTREE):]
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(z.read(m))
    return root


# --------------------------------------------------------------------------- detector
def load_rtdetr(variant: str):
    """Returns the MegaDetector v6 RT-DETRv2 network (deploy mode, eval) with the released weights."""
    import torch
    name, algo, digest, cfg_name = MD_VARIANTS[variant]
    weights = fetch(MD_URL.format(name), name, algo, digest)
    # The RT-DETR config module imports tensorboard only for a type hint; don't require it.
    if "torch.utils.tensorboard" not in sys.modules:
        stub = types.ModuleType("torch.utils.tensorboard")
        stub.SummaryWriter = object
        sys.modules["torch.utils.tensorboard"] = stub
    sys.path.insert(0, str(rtdetr_code()))
    from rtdetrv2_pytorch.src.core import YAMLConfig
    cfg = YAMLConfig(str(rtdetr_code() / "rtdetrv2_pytorch" / "configs" / "rtdetrv2" / cfg_name))
    cfg.yaml_cfg["PResNet"]["pretrained"] = False          # the checkpoint has every weight; skip ImageNet download
    ckpt = torch.load(weights, map_location="cpu", weights_only=False)
    state = ckpt["ema"]["module"] if "ema" in ckpt else ckpt["model"]
    model = cfg.model
    model.load_state_dict(state)
    return model.deploy()


def detector_head(model):
    """Wraps the RT-DETR network so its output is the YOLOv8 layout models.Detector reads."""
    import torch

    class Head(torch.nn.Module):
        def __init__(self, net):
            super().__init__()
            self.net = net

        def forward(self, x):
            out = self.net(x)
            boxes = out["pred_boxes"] * MD_SIZE                 # [1, Q, 4] cx, cy, w, h in input pixels
            scores = torch.sigmoid(out["pred_logits"])           # [1, Q, nc]
            return torch.cat([boxes, scores], -1).transpose(1, 2)   # [1, 4+nc, Q]

    return Head(model).eval()


def export_detector(out_dir: Path, variant: str) -> Path:
    import onnx
    import torch
    head = detector_head(load_rtdetr(variant))
    x = torch.rand(1, 3, MD_SIZE, MD_SIZE)
    path = out_dir / "megadetector.onnx"
    tmp = path.with_name(path.name + ".tmp")
    with torch.no_grad():
        ref = head(x).numpy()
        torch.onnx.export(head, (x,), str(tmp), input_names=["images"], output_names=["output"],
                          opset_version=17, dynamo=False)
    m = onnx.load(str(tmp))
    meta = {"chf.resize": "stretch", "chf.layout": "xywh_scores", "chf.classes": "animal,person,vehicle",
            "chf.source": f"MegaDetector v6 {MD_VARIANTS[variant][0]} (Apache-2.0)"}
    for k, v in meta.items():
        p = m.metadata_props.add()
        p.key, p.value = k, v
    onnx.checker.check_model(m)
    onnx.save(m, str(tmp))
    got = run_onnx(tmp, x.numpy())
    box_err = float(np.abs(got[:, :4] - ref[:, :4]).max()) / MD_SIZE
    score_err = float(np.abs(got[:, 4:] - ref[:, 4:]).max())
    print(f"detector: on a random input, max |onnx - torch| box {box_err:.1e} (fraction of the image), "
          f"score {score_err:.1e}")
    if box_err > 1e-3 or score_err > 1e-3:
        sys.exit("detector export does not match PyTorch")
    tmp.replace(path)
    print(f"wrote {path} ({path.stat().st_size / 1e6:.0f} MB)")
    return path


# --------------------------------------------------------------------------- embedder
def hub_name(which: str = "bioclip") -> str:
    """The open_clip model name for an embedder: hf-hub for BioCLIP, a local folder of the pinned revision's
    files for BioCLIP 2 (downloaded once into the Hugging Face cache)."""
    e = EMBEDDERS[which]
    if "hub" in e:
        return e["hub"]
    from huggingface_hub import snapshot_download
    d = snapshot_download(e["repo"], revision=e["revision"], token=False,
                          allow_patterns=["open_clip_config.json", "open_clip_model.safetensors", "*.txt", "*.json"])
    return "local-dir:" + d


def load_bioclip(which: str = "bioclip"):
    import open_clip
    model, _, preprocess = open_clip.create_model_and_transforms(hub_name(which))
    return model.eval(), preprocess


def export_embedder(out_dir: Path, which: str = "bioclip", int8: bool = False) -> Path:
    """The image encoder to ONNX (and, int8=True, quantized to 8-bit weights: dynamic quantization of the MatMul
    and Gemm weights, per channel). The file's metadata says which embedder it is (chf.embedder) and its
    precision (chf.precision), so the server never mixes embeddings of two models."""
    import torch
    model, _ = load_bioclip(which)

    class Visual(torch.nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, x):
            return self.m.encode_image(x)                        # not normalized; models.Classifier normalizes

    enc = Visual(model).eval()
    x = torch.randn(2, 3, 224, 224)
    path = out_dir / EMBEDDERS[which]["file"]
    tmp = path.with_name(path.name + ".tmp")
    with torch.no_grad():
        ref = enc(x).numpy()
        torch.onnx.export(enc, (x,), str(tmp), input_names=["pixels"], output_names=["embedding"],
                          dynamic_axes={"pixels": {0: "n"}, "embedding": {0: "n"}}, opset_version=17, dynamo=False,
                          external_data=False)
    got = run_onnx(tmp, x.numpy())
    cos = cosine(got, ref).min()
    print(f"embedder: min cosine(onnx, torch) on random inputs = {cos:.6f}")
    if cos < 0.999:
        sys.exit("embedder export does not match PyTorch")
    if int8:
        from onnxruntime.quantization import QuantType, quantize_dynamic
        q = path.with_name(path.name + ".int8.tmp")
        quantize_dynamic(str(tmp), str(q), weight_type=QuantType.QInt8, per_channel=True,
                         op_types_to_quantize=["MatMul", "Gemm"])
        cq = cosine(run_onnx(q, x.numpy()), ref).min()
        print(f"embedder: min cosine(int8, torch) on random inputs = {cq:.4f}")
        tmp.unlink()
        tmp = q
    if which == "bioclip" and not int8:
        tmp.replace(path)                     # byte for byte the models-v1 release file (no metadata added)
        print(f"wrote {path} ({path.stat().st_size / 1e6:.0f} MB)")
        return path
    import onnx
    m = onnx.load(str(tmp))
    for k, v in {"chf.embedder": which, "chf.precision": "int8" if int8 else "fp32",
                 "chf.dim": str(EMBEDDERS[which]["dim"])}.items():
        m.metadata_props.append(onnx.StringStringEntryProto(key=k, value=v))
    onnx.save(m, str(tmp))
    tmp.replace(path)
    print(f"wrote {path} ({path.stat().st_size / 1e6:.0f} MB)")
    return path


def run_onnx(path: Path, x: np.ndarray) -> np.ndarray:
    import onnxruntime as ort
    s = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
    return s.run(None, {s.get_inputs()[0].name: x.astype(np.float32)})[0]


def cosine(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    a = a / np.linalg.norm(a, axis=-1, keepdims=True)
    b = b / np.linalg.norm(b, axis=-1, keepdims=True)
    return (a * b).sum(-1)


# --------------------------------------------------------------------------- classifier
def load_embeddings(emb_dir: Path) -> tuple[dict[str, int], np.ndarray]:
    """DeerCam's cache: *.npz with ids (crop ids) and vecs (float16, already L2-normalized). Last id wins."""
    ids, vecs = [], []
    for f in sorted(emb_dir.glob("*.npz")):
        z = np.load(f)
        ids.extend(z["ids"].tolist())
        vecs.append(z["vecs"])
    if not ids:
        return {}, np.zeros((0, 512), np.float32)
    V = np.concatenate(vecs).astype(np.float32)
    return {k: i for i, k in enumerate(ids)}, V


def load_labels(labels_dir: Path) -> dict[str, str]:
    """crop_id -> label from labels/*.csv (crop_id,label,...). user*.csv load last and win, as in DeerCam."""
    files = sorted(labels_dir.glob("*.csv"))
    files = [f for f in files if not f.name.startswith("user")] + [f for f in files if f.name.startswith("user")]
    out = {}
    for f in files:
        with f.open(newline="") as fh:
            for row in csv.DictReader(fh):
                lab = (row.get("label") or "").strip().lower()
                if lab in VALID:
                    out[row["crop_id"]] = lab
    return out


def l2(X: np.ndarray) -> np.ndarray:
    return X / (np.linalg.norm(X, axis=1, keepdims=True) + 1e-9)


def training_set(index, V, labels):
    ids = [c for c in labels if c in index]
    y = [labels[c] for c in ids]
    n = Counter(y)
    keep = [i for i, lab in enumerate(y) if n[lab] >= MIN_PER_CLASS]
    X = l2(V[[index[ids[i]] for i in keep]])               # inference L2-normalizes; train on the same thing
    return X, np.array([y[i] for i in keep]), [ids[i] for i in keep]


# --------------------------------------------------------------------------- starter (zero-shot) head
def text_embeddings(texts: list[str], which: str = "bioclip") -> tuple[np.ndarray, float]:
    """L2-normalized BioCLIP (or BioCLIP 2) text embeddings [len(texts), dim], and the model's logit scale."""
    import open_clip
    import torch
    model, _ = load_bioclip(which)
    tok = open_clip.get_tokenizer(hub_name(which))
    out = []
    with torch.no_grad():
        for i in range(0, len(texts), 128):
            v = model.encode_text(tok(texts[i:i + 128])).numpy().astype(np.float64)
            out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
    return np.concatenate(out), float(model.logit_scale.exp().item())


def class_texts(spec: dict, templates: list[str]) -> list[str]:
    return [t.format(n) for n in spec.get("names", []) for t in templates] + list(spec.get("texts", []))


def starter_head(prompts: dict, embed=text_embeddings) -> dict:
    """The starter head from a prompts file (see starter_prompts.json). Class c gets coef = scale * e_c, where
    e_c is the normalized mean of its prompts' embeddings. Sub-classes in "deer_split" (buck, doe, fawn) get
    scale * e_deer + split_scale * (e_sub - mean of the e_sub), so deer vs the rest is decided by the deer
    prompts and buck vs doe vs fawn by the split prompts alone. "deer_subclasses" instead adds placeholder rows
    (a copy of the parent's, with the given intercept). Other intercepts are 0."""
    temps = prompts["templates"]
    split = prompts.get("deer_split") or {}
    groups = {c: class_texts(spec, temps) for c, spec in prompts["classes"].items()}
    subs = {c: class_texts(spec, split.get("templates", temps)) for c, spec in split.get("classes", {}).items()}
    texts = sorted({t for v in (*groups.values(), *subs.values()) for t in v})
    V, logit_scale = embed(texts)
    row = {t: V[i] for i, t in enumerate(texts)}
    unit = lambda ts: (lambda m: m / np.linalg.norm(m))(np.mean([row[t] for t in ts], 0))  # noqa: E731
    scale = float(prompts.get("scale", logit_scale))
    E = {c: unit(ts) for c, ts in groups.items()}
    coef = {c: scale * e for c, e in E.items()}
    if subs:
        S = {c: unit(ts) for c, ts in subs.items()}
        mean = np.mean(list(S.values()), 0)
        base = E[split.get("parent", "deer")]
        for c, e in S.items():
            coef[c] = scale * base + float(split["scale"]) * (e - mean)
        if not split.get("keep_parent", False):
            coef.pop(split.get("parent", "deer"))
    intercept = {c: 0.0 for c in coef}
    # Placeholder sub-classes (buck, doe, fawn) that copy the parent's weights with a lower intercept: the starter
    # still answers "deer", but the head has rows the web app's training can move (training.py).
    sub = prompts.get("deer_subclasses") or {}
    for c in sub.get("classes", []):
        coef[c] = coef[sub.get("parent", "deer")].copy()
        intercept[c] = float(sub["intercept"])
    classes = sorted(coef)
    return {"classes": classes, "coef": np.stack([coef[c] for c in classes]).round(6).tolist(),
            "intercept": [intercept[c] for c in classes], "input": "l2-normalized BioCLIP embedding",
            "kind": "zero-shot starter", "scale": scale, "prompts_sha256": hashlib.sha256(
                json.dumps(prompts, sort_keys=True).encode()).hexdigest(),
            "source": "Built from the BioCLIP text encoder (Imageomics Institute, hf-hub:imageomics/bioclip, MIT "
                      "license; Stevens et al. 2024) with tools/export/export_models.py starter and "
                      "tools/export/starter_prompts.json. Contains no photos and no labels.",
            "license": "GPL-3.0-or-later (CheapHunter Forecast). Derived from the BioCLIP weights (MIT, Copyright (c) "
                       "2023-2024 Imageomics Institute) via open_clip and its CLIP tokenizer vocabulary (MIT)."}


def export_starter(prompts_path: Path, out: Path, which: str = "bioclip") -> Path:
    head = starter_head(json.loads(prompts_path.read_text()), embed=lambda t: text_embeddings(t, which))
    if which != "bioclip":
        e = EMBEDDERS[which]
        head.update(embedder=which, input=f"l2-normalized {e['title']} embedding",
                    source=head["source"].replace("BioCLIP text encoder (Imageomics Institute, hf-hub:imageomics/bioclip",
                                                  f"BioCLIP 2 text encoder (Imageomics Institute, {e['repo']} revision "
                                                  f"{e['revision'][:12]}").replace("Stevens et al. 2024", "Gu et al. 2025"),
                    license=head["license"].replace("BioCLIP weights (MIT, Copyright (c) 2023-2024 Imageomics Institute)",
                                                    "BioCLIP 2 weights (MIT, Copyright (c) 2023-2026 Imageomics Institute)"))
    out.write_text(json.dumps(head, separators=(",", ":")) + "\n")
    print(f"wrote {out} ({len(head['classes'])} classes: {', '.join(head['classes'])})")
    return out


def make_clf(y):
    from sklearn.linear_model import LogisticRegression
    n = Counter(y)
    cw = {lab: float(np.sqrt(len(y) / (len(n) * c))) for lab, c in n.items()}   # square-root class weights
    return LogisticRegression(C=C, max_iter=MAX_ITER, class_weight=cw)


def probe_json(clf, n_train: int) -> dict:
    return {"classes": [str(c) for c in clf.classes_], "coef": clf.coef_.astype(float).round(7).tolist(),
            "intercept": clf.intercept_.astype(float).round(7).tolist(), "input": "l2-normalized BioCLIP embedding",
            "trained_on": n_train, "C": C, "class_weight": "sqrt"}


def train_classifier(emb_dir: Path, labels_dir: Path, out_dir: Path, test_size: float = 0.2) -> Path:
    from sklearn.metrics import classification_report
    from sklearn.model_selection import train_test_split
    index, V = load_embeddings(emb_dir)
    labels = load_labels(labels_dir)
    X, y, _ = training_set(index, V, labels)
    print(f"classifier: {len(index)} embeddings, {len(labels)} labels, {len(y)} labeled crops in "
          f"{len(set(y))} classes with >= {MIN_PER_CLASS} examples")
    if len(y) < 30 or len(set(y)) < 2:
        sys.exit("not enough labeled crops to train")
    strat = y if min(Counter(y).values()) >= 2 else None
    Xa, Xb, ya, yb = train_test_split(X, y, test_size=test_size, stratify=strat, random_state=0)
    pred = make_clf(ya).fit(Xa, ya).predict(Xb)
    deer = lambda a: np.where(np.isin(a, DEER), "deer", a)
    sex = np.isin(yb, ["buck", "doe"])
    print(f"held-out ({len(yb)} crops): exact {np.mean(pred == yb):.3f}, species (deer merged) "
          f"{np.mean(deer(pred) == deer(yb)):.3f}, buck/doe {np.mean(pred[sex] == yb[sex]):.3f}")
    print(classification_report(yb, pred, digits=3, zero_division=0))
    clf = make_clf(y).fit(X, y)                            # the shipped model uses every label
    path = out_dir / "classifier.json"
    path.write_text(json.dumps(probe_json(clf, len(y))) + "\n")
    print(f"wrote {path} (trained on all {len(y)} crops)")
    return path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["detector", "embedder", "classifier", "starter"])
    ap.add_argument("--out", type=Path, default=Path(os.environ.get("MODELS_DIR", "data/models")))
    ap.add_argument("--variant", choices=sorted(MD_VARIANTS), default="c",
                    help="MegaDetector v6 RT-DETR size: c (compact, 20M params, default) or e (extra, 76M)")
    ap.add_argument("--emb", type=Path, help="classifier: folder of *.npz embedding chunks (ids, vecs)")
    ap.add_argument("--labels", type=Path, help="classifier: folder of label CSVs (crop_id,label,...)")
    ap.add_argument("--test-size", type=float, default=0.2)
    ap.add_argument("--prompts", type=Path, default=Path(__file__).with_name("starter_prompts.json"),
                    help="starter: the prompts file")
    ap.add_argument("--starter-out", type=Path,
                    help="starter: where to write the head (default: the copy the server ships for --model)")
    ap.add_argument("--model", choices=sorted(EMBEDDERS), default="bioclip",
                    help="embedder, starter: BioCLIP (default, the original) or BioCLIP 2")
    ap.add_argument("--int8", action="store_true", help="embedder: quantize the weights to 8 bits")
    a = ap.parse_args(argv)
    if a.starter_out is None:
        a.starter_out = Path(__file__).resolve().parents[2] / "src" / "chforecast" / EMBEDDERS[a.model]["starter"]
    if a.what != "starter":
        a.out.mkdir(parents=True, exist_ok=True)
    if a.what == "detector":
        export_detector(a.out, a.variant)
    elif a.what == "embedder":
        export_embedder(a.out, a.model, a.int8)
    elif a.what == "starter":
        export_starter(a.prompts, a.starter_out, a.model)
    else:
        if not a.emb or not a.labels:
            ap.error("classifier needs --emb and --labels")
        train_classifier(a.emb, a.labels, a.out, a.test_size)


if __name__ == "__main__":
    main()
