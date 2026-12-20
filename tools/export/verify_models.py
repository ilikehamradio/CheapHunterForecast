#!/usr/bin/env python3
"""Check exported models against PyTorch and against an archive processed by the old DeerCam pipeline.

    tools/export/.venv/bin/python tools/export/verify_models.py --archive /path/to/DeerCamArchive [--models DIR]

The archive is only read. It must hold the photos plus _analysis/data/photos*.jsonl (MegaDetector boxes) and
_analysis/data/emb/*.npz (BioCLIP crop embeddings); labels come from --labels (crop_id,label CSVs).

Checks:
  embedder    ONNX vs PyTorch BioCLIP on the same crops (cosine), and the server's preprocessing + ONNX vs the
              archive's cached embeddings for the same crop ids.
  detector    ONNX vs PyTorch on the same input, and ONNX boxes vs the archive's MegaDetector boxes (IoU, scores,
              photo-level agreement). The archive was made by MegaDetector v5a, so expect close but not equal.
  pipeline    detector -> crop -> embed -> classify through chforecast.models on a few labeled photos.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "src"))
sys.path.insert(0, str(HERE))

import export_models as ex  # noqa: E402
from chforecast import models  # noqa: E402


def load_half(path: Path) -> Image.Image:
    """The decode both pipelines use: half-resolution JPEG draft, RGB."""
    im = Image.open(path)
    im.draft("RGB", (im.width // 2, im.height // 2))
    return im.convert("RGB")


def load_records(data: Path) -> dict[str, dict]:
    recs = {}
    for f in sorted(data.glob("photos*.jsonl")):
        for line in f.open():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            recs[r["path"]] = r
    return recs


def iou(a, b):
    ax1, ay1, ax2, ay2 = a[0], a[1], a[0] + a[2], a[1] + a[3]
    bx1, by1, bx2, by2 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax2, bx2) - max(ax1, bx1)), max(0, min(ay2, by2) - max(ay1, by1))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-12)


def match(ref, got, thr=0.5):
    """Greedy one-to-one matching by IoU. Returns [(ref_i, got_j, iou)]."""
    pairs = sorted(((iou(r["bbox"], g.bbox), i, j) for i, r in enumerate(ref) for j, g in enumerate(got)),
                   reverse=True)
    used_r, used_g, out = set(), set(), []
    for v, i, j in pairs:
        if v >= thr and i not in used_r and j not in used_g:
            used_r.add(i)
            used_g.add(j)
            out.append((i, j, v))
    return out


def check_embedder(root, recs, models_dir, n, rng):
    import torch
    print(f"\n== embedder ({n} crops)")
    index, V = ex.load_embeddings(root / "_analysis" / "data" / "emb")
    crops = [(p, d) for p, r in recs.items() for d in r.get("dets") or [] if d.get("id") in index]
    sample = rng.sample(crops, min(n, len(crops)))
    model, preprocess = ex.load_bioclip()
    clf = models.Classifier(models_dir / "embedder.onnx", models_dir / "classifier.json")
    c_export, c_server, c_cache, c_server_cache, c_torch_cache = [], [], [], [], []
    for path, d in sample:
        crop = models.square_crop(load_half(root / path), d["bbox"])
        t = preprocess(crop)[None]
        with torch.no_grad():
            v_torch = model.encode_image(t).numpy()[0]
        v_onnx = clf.sess.run(None, {clf.input: t.numpy()})[0][0]   # same tensor: export fidelity only
        v_server = clf.embed(crop)                                    # server preprocessing + ONNX
        v_cache = V[index[d["id"]]]
        c_export.append(float(ex.cosine(v_onnx, v_torch)))
        c_server.append(float(ex.cosine(v_server, v_torch)))
        c_server_cache.append(float(ex.cosine(v_server, v_cache)))
        c_torch_cache.append(float(ex.cosine(v_torch, v_cache)))
        c_cache.append(float(np.linalg.norm(v_cache)))
    s = lambda a: f"min {np.min(a):.5f}  mean {np.mean(a):.5f}"
    print(f"cos(ONNX, PyTorch), same input tensor:            {s(c_export)}")
    print(f"cos(server preprocess + ONNX, PyTorch preprocess): {s(c_server)}")
    print(f"cos(PyTorch fp32, archive cache):                  {s(c_torch_cache)}")
    print(f"cos(server preprocess + ONNX, archive cache):      {s(c_server_cache)}")
    print(f"archive cache vector norms:                        min {min(c_cache):.4f} max {max(c_cache):.4f}")
    return min(c_export)


class TorchSession:
    """Runs the PyTorch detector behind the onnxruntime session interface, so both go through the same
    models.Detector decoding (RT-DETR's 300 query slots can come out in a different order, so raw outputs
    aren't comparable slot by slot)."""

    def __init__(self, head, onnx_sess):
        self.head, self.onnx = head, onnx_sess

    def get_inputs(self):
        return self.onnx.get_inputs()

    def get_modelmeta(self):
        return self.onnx.get_modelmeta()

    def run(self, _names, feeds):
        import torch
        with torch.no_grad():
            return [self.head(torch.from_numpy(next(iter(feeds.values())))).numpy()]


def check_detector(root, recs, models_dir, n, rng, variant, conf):
    print(f"\n== detector ({n} photos; reference = archive MegaDetector v5a boxes at conf >= {conf})")
    with_animal = [p for p, r in recs.items() if any(d["cat"] == "animal" and d["conf"] >= conf
                                                       for d in r.get("dets") or [])]
    wa = set(with_animal)
    without = [p for p, r in recs.items() if "dets" in r and p not in wa]
    k = round(n * 0.7)
    sample = rng.sample(with_animal, min(k, len(with_animal))) + rng.sample(without, min(n - k, len(without)))
    det = models.Detector(models_dir / "megadetector.onnx")
    tdet = models.Detector(None, session=TorchSession(ex.detector_head(ex.load_rtdetr(variant)), det.sess))
    worst_box = worst_score = 0.0
    count_mismatch = 0
    runs = []
    for path in sample:
        im = load_half(root / path)
        got, ref_t = det.detect(im), tdet.detect(im)
        if len(got) != len(ref_t):
            count_mismatch += 1
        for i, j, _ in match([{"bbox": d.bbox} for d in ref_t], got, thr=0.0):
            worst_box = max(worst_box, max(abs(a - b) for a, b in zip(ref_t[i].bbox, got[j].bbox)))
            worst_score = max(worst_score, abs(ref_t[i].conf - got[j].conf))
        runs.append((recs[path]["dets"], got))
    print(f"ONNX vs PyTorch (decoded detections >= {models.MD_KEEP}): count differs on {count_mismatch}/{len(sample)} "
          f"photos, max box diff {worst_box:.4f} (fraction of the photo), max score diff {worst_score:.4f}")
    for thr in (conf, 0.5, 0.6, 0.7):
        n_ref = n_got = n_match = agree = pos = seen_low = 0
        ious, pairs = [], []
        for arch, got in runs:
            ref = [d for d in arch if d["conf"] >= conf]
            g = [d for d in got if d.conf >= thr]
            n_ref, n_got = n_ref + len(ref), n_got + len(g)
            m = [(i, j, v) for i, j, v in match(ref, g) if ref[i]["cat"] == g[j].cat]
            n_match += len(m)
            ious += [v for _, _, v in m]
            pairs += [(ref[i]["conf"], g[j].conf) for i, j, _ in m]
            # ONNX boxes the archive also has, but below the reference threshold
            extra = [g[j] for j in range(len(g)) if j not in {j for _, j, _ in m}]
            low = [d for d in arch if d["conf"] < conf]
            seen_low += sum(any(iou(d["bbox"], e.bbox) >= 0.5 for d in low) for e in extra)
            has_r = any(d["cat"] == "animal" for d in ref)
            agree += has_r == any(d.cat == "animal" for d in g)
            pos += has_r
        pc = np.array(pairs)
        print(f"ONNX conf >= {thr}: archive boxes {n_ref}, ONNX {n_got}, matched (IoU >= 0.5, same class) {n_match}"
              f" -> recall {n_match / max(n_ref, 1):.3f}, precision {n_match / max(n_got, 1):.3f}; of the "
              f"{n_got - n_match} unmatched ONNX boxes {seen_low} are archive boxes scored below {conf}")
        print(f"    photo has an animal: agree {agree}/{len(runs)} ({pos} positive in the archive)"
              + (f"; matched IoU mean {np.mean(ious):.3f} median {np.median(ious):.3f}; scores archive "
                 f"{pc[:, 0].mean():.3f} vs ONNX {pc[:, 1].mean():.3f}, corr {np.corrcoef(pc.T)[0, 1]:.2f}"
                 if len(pc) > 1 else ""))
    return worst_box, worst_score


def check_pipeline(root, recs, models_dir, labels, n, rng):
    """Runs the server path on labeled photos. For each animal box that matches a labeled archive box, compares
    the class with the human label and with the same probe applied to the archive's cached embedding (which
    isolates detector/crop/embedding differences from classifier mistakes)."""
    print(f"\n== pipeline: detector -> crop -> embed -> classify ({n} labeled photos)")
    det, clf = models.load(models_dir)
    index, V = ex.load_embeddings(root / "_analysis" / "data" / "emb")
    by_photo = {}
    for cid, lab in labels.items():
        by_photo.setdefault(cid.split("#")[0], []).append((cid, lab))
    photos = [p for p in by_photo if p in recs]
    total = ok = same = 0
    for path in rng.sample(photos, min(n, len(photos))):
        im = load_half(root / path)
        refs = {d["id"]: d for d in recs[path]["dets"] if d.get("id")}
        out = []
        for d in det.detect(im):
            if d.cat != "animal" or d.conf < 0.4:
                continue
            lab, p, _ = clf.classify(models.square_crop(im, d.bbox))
            best = max(((iou(refs[c]["bbox"], d.bbox), c, want) for c, want in by_photo[path]
                        if c in refs and c in index), default=(0, None, None))
            if best[0] >= 0.5:
                z = clf.W @ V[index[best[1]]] + clf.b
                cached = clf.classes[int(z.argmax())]
                total += 1
                ok += lab == best[2]
                same += lab == cached
                out.append(f"{lab} {p:.2f} (label {best[2]}, cached-embedding call {cached})")
            else:
                out.append(f"{lab} {p:.2f} (no labeled box)")
        if n <= 12:
            print(f"  {path}: {'; '.join(out) or 'no animal'}")
    print(f"labeled boxes found again: {total}; server call == label: {ok}/{total}; "
          f"server call == call on the cached embedding: {same}/{total}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--archive", type=Path, required=True)
    ap.add_argument("--labels", type=Path, help="label CSV folder (default ARCHIVE/_analysis/labels)")
    ap.add_argument("--models", type=Path, default=Path("data/models"))
    ap.add_argument("--variant", choices=sorted(ex.MD_VARIANTS), default="c")
    ap.add_argument("--photos", type=int, default=50)
    ap.add_argument("--crops", type=int, default=50)
    ap.add_argument("--pipeline", type=int, default=40)
    ap.add_argument("--conf", type=float, default=0.4)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    recs = load_records(a.archive / "_analysis" / "data")
    labels = ex.load_labels(a.labels or a.archive / "_analysis" / "labels")
    print(f"{len(recs)} photos in the archive records, {len(labels)} labels")
    check_embedder(a.archive, recs, a.models, a.crops, random.Random(a.seed))
    check_detector(a.archive, recs, a.models, a.photos, random.Random(a.seed), a.variant, a.conf)
    check_pipeline(a.archive, recs, a.models, labels, a.pipeline, random.Random(a.seed))


if __name__ == "__main__":
    main()
