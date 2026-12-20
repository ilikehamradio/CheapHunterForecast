"""Detection and species classification, on ONNX Runtime (CPU).

Model files live in MODELS_DIR (default /data/models) and are produced by tools/export/export_models.py:
  megadetector.onnx      MegaDetector exported to ONNX (YOLO output layout, 3 classes: animal, person, vehicle;
                         MegaDetector v6 RT-DETR by default, which carries chf.resize=stretch in its metadata)
  embedder.onnx          BioCLIP image encoder (224x224 input, 512-d output)
  classifier.json        linear probe on the embeddings: {"classes": [...], "coef": [[...]], "intercept": [...]}

Without megadetector.onnx the worker doesn't process photos (they wait in the queue). Without the embedder or
classifier, animal boxes are labeled "animal" (unclassified): the forecast then covers "any animal" only.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

log = logging.getLogger(__name__)
CATS = {0: "animal", 1: "person", 2: "vehicle"}
MD_SIZE = 640
MD_KEEP = 0.10
CONTAIN = 0.9          # nested-box suppression (see suppress_contained): share of the inner box inside the outer
CONTAIN_RATIO = 0.25   # ...and the inner box at most this share of the outer box's area
NONE_OVERRIDE_CONF = 0.8  # a box the detector is this sure of is only "none" (false trigger)...
NONE_MIN_PROB = 0.5       # ...when the classifier is at least this sure of "none" (counted_label)


@dataclass
class Det:
    cat: str
    conf: float
    bbox: tuple[float, float, float, float]   # normalized x, y, w, h (top-left origin)


def square_crop(im: Image.Image, bbox, pad=0.08) -> Image.Image:
    x, y, w, h = bbox
    W, H = im.size
    cx, cy = (x + w / 2) * W, (y + h / 2) * H
    half = max(w * W, h * H) * (1 + 2 * pad) / 2
    return im.crop((int(cx - half), int(cy - half), int(cx + half), int(cy + half)))


def _session(path: Path):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(path), opts, providers=["CPUExecutionProvider"])


def _nms(boxes, scores, iou=0.45):
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(i)
        xx1 = np.maximum(boxes[i, 0], boxes[order[1:], 0])
        yy1 = np.maximum(boxes[i, 1], boxes[order[1:], 1])
        xx2 = np.minimum(boxes[i, 2], boxes[order[1:], 2])
        yy2 = np.minimum(boxes[i, 3], boxes[order[1:], 3])
        inter = np.clip(xx2 - xx1, 0, None) * np.clip(yy2 - yy1, 0, None)
        area = lambda b: (b[..., 2] - b[..., 0]) * (b[..., 3] - b[..., 1])
        ov = inter / (area(boxes[i]) + area(boxes[order[1:]]) - inter + 1e-9)
        order = order[1:][ov < iou]
    return keep


def _area(b):
    return max(0.0, b[2]) * max(0.0, b[3])


def suppress_contained(items: list, thr: float | None = CONTAIN, ratio: float | None = CONTAIN_RATIO,
                       det=lambda x: x, kind=lambda x: x.cat) -> list:
    """Drop boxes nested in a higher-scoring box of the same kind: at least thr of the inner box lies inside the
    outer one, and the inner box is at most ratio of the outer box's area (None: any size). RT-DETR sometimes adds
    a small box (a head, the legs, eye-shine) inside the box for the whole animal; their IoU is small, so NMS keeps
    both and the animal is counted twice. The size limit and the kind keep real animals that overlap (a raccoon in
    front of a deer, turkeys in a flock, raccoons in a pile): on the validation archive, dropping every nested box
    removed about as many real animals as duplicates. items: anything det() turns into a Det; kind(item): what
    must match (the detector class, or a species group). thr None or <= 0: no suppression. Keeps the input order."""
    if not thr or thr <= 0 or len(items) < 2:
        return list(items)
    kept: list = []
    for it in sorted(items, key=lambda it: -det(it).conf):
        x, y, w, h = det(it).bbox
        drop = False
        for k in kept:
            if kind(k) != kind(it):
                continue
            kx, ky, kw, kh = det(k).bbox
            iw = min(x + w, kx + kw) - max(x, kx)
            ih = min(y + h, ky + kh) - max(y, ky)
            if iw <= 0 or ih <= 0:
                continue
            small, big = sorted((_area(det(it).bbox), _area(det(k).bbox)))
            if small > 0 and iw * ih / small >= thr and (ratio is None or small <= ratio * big):
                drop = True
                break
        if not drop:
            kept.append(it)
    order = {id(it): i for i, it in enumerate(items)}
    return sorted(kept, key=lambda it: order[id(it)])


def species_group(label: str) -> str:
    """Labels that may be the same animal for nested-box suppression: buck, doe, fawn and deer are one group."""
    return "deer" if label in DEER else label


class Detector:
    """MegaDetector on ONNX Runtime. Accepts YOLOv5-style output [1, N, 5+nc] (with objectness) and
    YOLOv8/v9-style output [1, 4+nc, N] (no objectness)."""

    def __init__(self, path: Path | None, size: int = MD_SIZE, session=None):
        self.sess = session if session is not None else _session(path)
        self.input = self.sess.get_inputs()[0].name
        self.size = size
        # Models trained on plain resizes (MegaDetector v6 RT-DETR) say so in their ONNX metadata
        # (chf.resize=stretch, written by tools/export/export_models.py); YOLO exports letterbox.
        meta = self.sess.get_modelmeta().custom_metadata_map or {}
        self.stretch = meta.get("chf.resize") == "stretch"
        self.layout = meta.get("chf.layout")                     # "xywh_scores" = [1, 4+nc, N]

    def _channels_first(self, out: np.ndarray) -> bool:
        """True for the YOLOv8/v9 (and our RT-DETR export) layout [4+nc, N], False for YOLOv5 [N, 5+nc].
        MegaDetector has 3 classes, so rows hold 7 values in one layout and 8 in the other. The old
        shape-only guess misread a [7, N] output with fewer than 7 boxes as YOLOv5."""
        if self.layout:
            return self.layout == "xywh_scores"
        nc = len(CATS)
        if out.shape[0] == 4 + nc and out.shape[1] != 5 + nc:
            return True
        if out.shape[1] == 5 + nc:
            return False
        return out.shape[0] < out.shape[1] and out.shape[0] <= 8

    def _input(self, im: Image.Image):
        """Returns the input tensor and the mapping back: (x, px, py, sx, sy)."""
        W, H = im.size
        if self.stretch:
            canvas = im.resize((self.size, self.size), Image.BILINEAR)
            px = py = 0
            sx, sy = self.size / W, self.size / H
        else:
            s = self.size / max(W, H)
            nw, nh = int(round(W * s)), int(round(H * s))
            canvas = Image.new("RGB", (self.size, self.size), (114, 114, 114))
            px, py = (self.size - nw) // 2, (self.size - nh) // 2
            canvas.paste(im.resize((nw, nh), Image.BILINEAR), (px, py))
            sx = sy = s
        x = np.asarray(canvas, dtype=np.float32).transpose(2, 0, 1)[None] / 255.0
        return x, px, py, sx, sy

    def detect(self, im: Image.Image, threshold: float = MD_KEEP) -> list[Det]:
        im = im.convert("RGB")
        W, H = im.size
        x, px, py, sx, sy = self._input(im)
        out = self.sess.run(None, {self.input: x})[0][0]
        if self._channels_first(out):                            # [4+nc, N] -> [N, 4+nc]
            out = out.T
            xywh, cls = out[:, :4], out[:, 4:]
        else:                                                    # [N, 5+nc]
            xywh, cls = out[:, :4], out[:, 5:] * out[:, 4:5]
        if not len(cls):
            return []
        cid = cls.argmax(1)
        conf = cls[np.arange(len(cls)), cid]
        m = conf >= threshold
        if not m.any():
            return []
        xywh, conf, cid = xywh[m], conf[m], cid[m]
        boxes = np.stack([xywh[:, 0] - xywh[:, 2] / 2, xywh[:, 1] - xywh[:, 3] / 2,
                          xywh[:, 0] + xywh[:, 2] / 2, xywh[:, 1] + xywh[:, 3] / 2], 1)
        dets = []
        for c in np.unique(cid):
            idx = np.where(cid == c)[0]
            for k in _nms(boxes[idx], conf[idx]):
                b = boxes[idx[k]]
                x0, y0 = (b[0] - px) / sx / W, (b[1] - py) / sy / H
                x1, y1 = (b[2] - px) / sx / W, (b[3] - py) / sy / H
                x0, y0, x1, y1 = (float(np.clip(v, 0, 1)) for v in (x0, y0, x1, y1))
                if x1 > x0 and y1 > y0:
                    dets.append(Det(CATS.get(int(c), "animal"), round(float(conf[idx[k]]), 3),
                                    (round(x0, 4), round(y0, 4), round(x1 - x0, 4), round(y1 - y0, 4))))
        return dets


class Classifier:
    """BioCLIP embedding + linear probe. Labels: buck, doe, fawn, deer, turkey, ... (see LABELS)."""
    MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
    STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)

    def __init__(self, embedder: Path | None, probe: Path, session=None):
        self.sess = session if session is not None else _session(embedder)
        self.input = self.sess.get_inputs()[0].name
        p = json.loads(probe.read_text())
        self.classes = p["classes"]
        self.W = np.asarray(p["coef"], np.float32)
        self.b = np.asarray(p["intercept"], np.float32)

    def embed(self, crop: Image.Image) -> np.ndarray:
        crop = crop.convert("RGB")
        w, h = crop.size
        s = 224 / min(w, h)
        crop = crop.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BICUBIC)
        l, t = (crop.width - 224) // 2, (crop.height - 224) // 2
        a = (np.asarray(crop.crop((l, t, l + 224, t + 224)), np.float32) / 255 - self.MEAN) / self.STD
        v = self.sess.run(None, {self.input: a.transpose(2, 0, 1)[None]})[0][0]
        return v / (np.linalg.norm(v) + 1e-9)

    def classify(self, crop: Image.Image) -> tuple[str, float, str]:
        return self.classify_full(crop)[:3]

    def classify_full(self, crop: Image.Image) -> tuple[str, float, str, str | None, float | None]:
        """The top class and the runner-up: (label, prob, "model", alt_label, alt_prob)."""
        z = self.W @ self.embed(crop) + self.b
        p = np.exp(z - z.max())
        p /= p.sum()
        j, k = (int(i) for i in np.argsort(p)[::-1][:2]) if len(p) > 1 else (int(p.argmax()), None)
        return (self.classes[j], float(p[j]), "model",
                None if k is None else self.classes[k], None if k is None else float(p[k]))


class Unclassified:
    def classify(self, crop) -> tuple[str, float, str]:
        return "animal", 1.0, "unclassified"


def classify_full(classifier, crop) -> tuple:
    """(label, prob, source, alt_label, alt_prob) from any classifier; alt is None when it gives only one."""
    if hasattr(classifier, "classify_full"):
        return tuple(classifier.classify_full(crop))
    return (*classifier.classify(crop), None, None)


def counted_label(conf: float, label: str | None, prob: float | None, alt_label: str | None = None,
                  alt_prob: float | None = None) -> tuple[str | None, float | None]:
    """The label a box counts as. The classifier's "none" (not an animal) wins unless the detector is sure it's an
    animal (conf >= NONE_OVERRIDE_CONF) and the classifier isn't (P(none) < NONE_MIN_PROB): then the box takes the
    runner-up label. On the validation archive "none" was right for most boxes, but close-ups (a turkey's back, a
    raccoon filling the frame) and legs at the frame edge were the usual mistakes at high detector scores."""
    if (label == "none" and alt_label and alt_label != "none" and conf >= NONE_OVERRIDE_CONF
            and prob is not None and prob < NONE_MIN_PROB):
        return alt_label, alt_prob
    return label, prob


LABELS = {
    "buck": "Buck", "doe": "Doe", "fawn": "Fawn (spotted)", "deer": "Deer (sex unknown)",
    "turkey": "Turkey", "bear": "Black bear", "coyote": "Coyote", "raccoon": "Raccoon",
    "rabbit": "Rabbit", "bird": "Bird (other)", "squirrel": "Squirrel", "opossum": "Opossum",
    "fox": "Fox", "bobcat": "Bobcat", "hog": "Feral hog", "skunk": "Skunk", "armadillo": "Armadillo",
    "dog": "Dog", "cat": "Cat", "other": "Other animal", "animal": "Animal (unclassified)",
    "none": "Not an animal (false trigger)",
}
DEER = ("buck", "doe", "fawn", "deer")


def load(models_dir: Path):
    """Returns (detector or None, classifier)."""
    det = None
    md = models_dir / "megadetector.onnx"
    if md.exists():
        det = Detector(md)
    else:
        log.warning("no %s: photos will wait in the queue until a detector model is installed", md)
    emb, probe = models_dir / "embedder.onnx", models_dir / "classifier.json"
    if emb.exists() and probe.exists():
        cls = Classifier(emb, probe)
    else:
        log.warning("no species classifier in %s: animals are labeled 'animal' (unclassified)", models_dir)
        cls = Unclassified()
    return det, cls
