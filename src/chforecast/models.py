"""Detection and species classification, on ONNX Runtime (CPU).

Model files live in MODELS_DIR (default /data/models) and are produced by tools/export/export_models.py:
  megadetector.onnx      MegaDetector exported to ONNX (YOLO output layout, 3 classes: animal, person, vehicle;
                         MegaDetector v6 RT-DETR by default, which carries chf.resize=stretch in its metadata)
  embedder.onnx          BioCLIP image encoder (224x224 input, 512-d output)
  classifier.json        optional: your own linear probe on the embeddings, {"classes", "coef", "intercept"}

The species head is classifier.json if you exported one, else the starter that ships with the server
(starter_classifier.json next to this file: zero-shot, built from BioCLIP's text encoder by
tools/export/export_models.py starter). A correction taught in the web app (training.py,
DATA_DIR/trained_classifier.json) is added on top. Without megadetector.onnx the worker doesn't process photos
(they wait in the queue). Without the embedder, animal boxes are labeled "animal" (unclassified): the forecast then
covers "any animal" only.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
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


def inside_crop(im: Image.Image, bbox, pad=0.08) -> Image.Image:
    """square_crop for showing: the same padded square, moved so it stays inside the photo (no black bands where
    the box is near an edge). Where the photo is smaller than the square, the square shrinks to the photo's short
    side instead. The models keep square_crop, which they were tuned with."""
    x, y, w, h = bbox
    W, H = im.size
    side = max(1, min(round(max(w * W, h * H) * (1 + 2 * pad)), W, H))
    cx, cy = (x + w / 2) * W, (y + h / 2) * H
    left = min(max(round(cx - side / 2), 0), W - side)
    top = min(max(round(cy - side / 2), 0), H - side)
    return im.crop((left, top, left + side, top + side))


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


STARTER = Path(__file__).parent / "starter_classifier.json"
OWN_HEAD = "classifier.json"            # your own species model in MODELS_DIR
MAX_HEAD_BYTES = 8 * 1024 * 1024        # an uploaded classifier.json (the starter is under 100 KB)
MAX_HEAD_CLASSES = 200
_WORD = re.compile(r"[a-z]+(?:[ _-][a-z]+)*")


def head_fingerprint(head) -> str:
    """Which head made a label (detections.label_head): sha256 of the classes and weights as it classifies (the
    species mask included, so turning a species off is a new head), first 16 hex digits."""
    classes, W, b = head
    h = hashlib.sha256(json.dumps(list(classes)).encode())
    h.update(np.asarray(W, np.float32).tobytes())
    h.update(np.asarray(b, np.float32).tobytes())
    return h.hexdigest()[:16]


def head_dim(classifier) -> int:
    """The embedding size a species head must take: the loaded head's (it works with the embedder), else the
    starter's (BioCLIP, 512)."""
    if hasattr(classifier, "raw_head"):
        return int(np.asarray(classifier.raw_head()[1]).shape[1])
    return int(read_head(STARTER)[1].shape[1])


def check_head_json(data: bytes, dim: int) -> tuple[list[str], np.ndarray, np.ndarray]:
    """An uploaded classifier.json, checked: at most MAX_HEAD_BYTES, JSON {"classes", "coef", "intercept"}, coef
    [classes, dim] of finite numbers, 2 to MAX_HEAD_CLASSES distinct classes, each a known label or plain lowercase
    words. Raises ValueError with what's wrong (never the file's contents)."""
    if len(data) > MAX_HEAD_BYTES:
        raise ValueError(f"that file is too large for a species model (at most {MAX_HEAD_BYTES // 1024 ** 2} MB)")
    try:
        p = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        raise ValueError("that file isn't a classifier.json (it isn't JSON)")
    if not isinstance(p, dict) or not {"classes", "coef", "intercept"} <= set(p):
        raise ValueError('a classifier.json needs "classes", "coef" and "intercept"')
    classes = p["classes"]
    if not isinstance(classes, list) or not 2 <= len(classes) <= MAX_HEAD_CLASSES:
        raise ValueError(f'"classes" must be a list of 2 to {MAX_HEAD_CLASSES} names')
    bad = [i for i, c in enumerate(classes) if not isinstance(c, str) or not (c in LABELS or (
        len(c) <= 32 and _WORD.fullmatch(c)))]
    if bad:
        raise ValueError(f"class {bad[0] + 1} isn't a known label or plain lowercase words")
    if len(set(classes)) != len(classes):
        raise ValueError("a class name appears twice")
    try:
        W, b = np.asarray(p["coef"], np.float64), np.asarray(p["intercept"], np.float64)
    except (ValueError, TypeError):
        raise ValueError('"coef" and "intercept" must be numbers')
    if W.dtype.kind not in "fiu" or b.dtype.kind not in "fiu":
        raise ValueError('"coef" and "intercept" must be numbers')
    if W.ndim != 2 or W.shape[0] != len(classes) or b.shape != (len(classes),):
        raise ValueError('"coef" must be [classes, values] and "intercept" [classes]')
    if W.shape[1] != dim:
        raise ValueError(f"this model takes {W.shape[1]} values per photo, but this server's embedder gives {dim}: "
                         "it was made for another embedder")
    if not (np.isfinite(W).all() and np.isfinite(b).all()):
        raise ValueError('"coef" and "intercept" must be finite numbers')
    return list(classes), W.astype(np.float32), b.astype(np.float32)


def install_head(models_dir: Path, data: bytes, dim: int) -> Path:
    """Check an uploaded classifier.json and put it in MODELS_DIR atomically; the one it replaces is kept as
    classifier.json.bak. Returns the path."""
    check_head_json(data, dim)
    d = Path(models_dir)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / OWN_HEAD
    tmp = d / f".{OWN_HEAD}.{os.getpid()}.tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if dst.exists():
            shutil.copy2(dst, d / (OWN_HEAD + ".bak"))
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)
    return dst


def read_head(path: Path) -> tuple[list[str], np.ndarray, np.ndarray]:
    """(classes, W [k, d], b [k]) from a classifier.json."""
    p = json.loads(Path(path).read_text())
    W, b = np.asarray(p["coef"], np.float32), np.asarray(p["intercept"], np.float32)
    if W.ndim != 2 or W.shape[0] != len(p["classes"]) or b.shape != (len(p["classes"]),):
        raise ValueError(f"{path}: coef must be [classes, dim] and intercept [classes]")
    return list(p["classes"]), W, b


def base_head(models_dir: Path) -> tuple[tuple[list[str], np.ndarray, np.ndarray], str]:
    """The species head before any web-app training: your classifier.json in MODELS_DIR, else the starter.
    Returns (head, "custom" | "starter")."""
    own = Path(models_dir) / OWN_HEAD
    if own.exists():
        return read_head(own), "custom"
    return read_head(STARTER), "starter"


class Classifier:
    """BioCLIP embedding + linear probe. Labels: buck, doe, fawn, deer, turkey, ... (see LABELS)."""
    MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
    STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)

    def __init__(self, embedder: Path | None, probe: Path | None = None, session=None, head=None,
                 kind: str = "custom"):
        self.sess = session if session is not None else _session(embedder)
        self.input = self.sess.get_inputs()[0].name
        self._lock = threading.Lock()
        self._off: frozenset[str] = frozenset()
        self.seen: set[str] = set()      # every head fingerprint this classifier has labeled with (teach.KNOWN_FILE)
        self.set_head(*(head if head is not None else read_head(probe)), kind=kind)

    def set_head(self, classes, W, b, kind: str = "custom"):
        """Swap the linear head (after training in the web app). One assignment, so a worker thread in the
        middle of classify_vec sees the old head or the new one, never a mix. The species turned off in Settings
        stay masked (set_species_off)."""
        with self._lock:
            self._raw = (list(classes), np.asarray(W, np.float32), np.asarray(b, np.float32))
            self._head = mask_head(self._raw, self._off)
            self.kind = kind
            self._stamp()

    def set_species_off(self, off) -> None:
        """The species the owner said don't live where the cameras are (SPECIES_OFF): their classes get no
        probability, so the head never picks them, whatever head it is (the starter, your classifier.json, a
        trained correction)."""
        with self._lock:
            self._off = frozenset(clean_species_off(off))
            self._head = mask_head(self._raw, self._off)
            self._stamp()

    def _stamp(self):
        self.fingerprint = head_fingerprint(self._head)
        self.seen.add(self.fingerprint)

    @property
    def species_off(self) -> list[str]:
        return sorted(self._off)

    def raw_head(self):
        """The head without the species mask."""
        return self._raw

    @property
    def classes(self):
        return self._head[0]

    @property
    def W(self):
        return self._head[1]

    @property
    def b(self):
        return self._head[2]

    def head(self):
        """The head as it classifies: species turned off have an intercept of -inf (probability 0)."""
        return self._head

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
        return self.classify_vec(self.embed(crop))

    def classify_embedding(self, crop: Image.Image) -> tuple:
        """classify_full plus the embedding: (label, prob, "model", alt_label, alt_prob, vec)."""
        v = self.embed(crop)
        return (*self.classify_vec(v), v)

    def set_examples(self, vecs, labels) -> None:
        """The owner's own labeled boxes (corrections.examples): a box that looks almost the same as one of them
        (lookalike) takes its label (with_lookalikes). One assignment, like set_head."""
        self._examples = make_examples(vecs, labels, self._raw[0])

    @property
    def examples(self):
        return getattr(self, "_examples", None)

    def predict(self, X: np.ndarray) -> np.ndarray:
        """Class probabilities for embeddings X [n, d] (rows L2-normalized), lookalikes included."""
        classes, W, b = self._head
        z = np.asarray(X, np.float32) @ W.T + b
        z -= z.max(1, keepdims=True)
        p = np.exp(z)
        p /= p.sum(1, keepdims=True)
        return with_lookalikes(p, X, self.examples, classes)

    def classify_vec(self, v: np.ndarray) -> tuple[str, float, str, str | None, float | None]:
        classes, W, b = self._head
        z = W @ v + b
        p = np.exp(z - z.max())
        p /= p.sum()
        p = with_lookalikes(p[None], v[None], self.examples, classes)[0]
        j, k = (int(i) for i in np.argsort(p)[::-1][:2]) if len(p) > 1 else (int(p.argmax()), None)
        return (classes[j], float(p[j]), "model", None if k is None else classes[k], None if k is None else float(p[k]))


# Lookalikes: a box whose embedding is at least LOOKALIKE_SIM (cosine) like a box the owner labeled gets that label
# with LOOKALIKE_WEIGHT of the probability (the rest stays the model's). Bursts of one animal at one camera are far
# above it; another animal of the same kind is usually below, so the owner's label spreads to the frames and near
# copies it's sure of, and the trained correction (training.py) does the rest. Kept high on purpose: a wrong
# lookalike is worse than a missed one.
LOOKALIKE_SIM = 0.92
LOOKALIKE_WEIGHT = 0.85


def make_examples(vecs, labels, classes):
    """(matrix [m, d] of L2-normalized rows, [class index per row]) of the labels that are classes, or None."""
    keep = [(np.asarray(v, np.float32), classes.index(lab)) for v, lab in zip(vecs, labels)
            if lab in classes and v is not None and len(v)]
    if not keep:
        return None
    E = np.stack([v for v, _ in keep])
    E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
    return E, np.array([j for _, j in keep])


def with_lookalikes(P: np.ndarray, X, examples, classes) -> np.ndarray:
    """P [n, k] with each row whose embedding looks like an owner-labeled box moved toward that box's label."""
    if examples is None or not len(P):
        return P
    E, lab = examples
    if E.shape[1] != np.asarray(X).shape[1] or lab.max(initial=-1) >= P.shape[1]:
        return P
    S = np.asarray(X, np.float32) @ E.T
    j = S.argmax(1)
    s = S[np.arange(len(S)), j]
    hit = s >= LOOKALIKE_SIM
    if not hit.any():
        return P
    P = P.copy()
    one = np.zeros((int(hit.sum()), P.shape[1]), P.dtype)
    one[np.arange(len(one)), lab[j[hit]]] = 1.0
    P[hit] = (1 - LOOKALIKE_WEIGHT) * P[hit] + LOOKALIKE_WEIGHT * one
    return P


def model_name(classifier) -> str | None:
    """Which model labels in words, stored with each label (detections.label_model): the head's kind ("starter",
    "custom", either + "+trained"), plus "+lookalikes" with the owner's labeled boxes."""
    kind = getattr(classifier, "kind", None)
    if kind is None:
        return None
    return kind + ("+lookalikes" if getattr(classifier, "examples", None) is not None else "")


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
    "dog": "Dog", "cat": "Cat", "elk": "Elk", "other": "Other animal", "animal": "Animal (unclassified)",
    "none": "Not an animal (false trigger)",
}
DEER = ("buck", "doe", "fawn", "deer")
# never turned off: deer (the point of the forecast; buck, doe and fawn are deer too), "not an animal" (a false
# trigger has to go somewhere), and the catch-alls a classifier.json may have
ALWAYS_ON = (*DEER, "none", "animal", "other")


def clean_species_off(off) -> list[str]:
    """SPECIES_OFF as stored: a sorted list of class names, without the ones that can't be turned off."""
    if isinstance(off, str):
        off = off.split(",")
    return sorted({str(x).strip().lower() for x in (off or ()) if str(x).strip()} - set(ALWAYS_ON))


def mask_head(head, off):
    """The head with the classes in off masked out before the softmax (intercept -inf: probability exactly 0, never
    the top class nor, while two classes are left, the runner-up). Classes the head doesn't have are ignored, and so
    are ALWAYS_ON. The same head comes back when nothing is masked."""
    classes, W, b = head
    drop = [i for i, c in enumerate(classes) if c in set(off) and c not in ALWAYS_ON]
    if not drop or len(drop) >= len(classes):
        return head
    b = np.array(b, np.float32)
    b[drop] = -np.inf
    return list(classes), W, b


def head_for(models_dir: Path, data_dir: Path | None):
    """The head the server classifies with: base_head() plus the web-app correction if there is one.
    Returns (head, kind): kind is "starter", "custom", or either + "+trained"."""
    from . import training
    head, kind = base_head(models_dir)
    if data_dir is not None:
        try:
            corr = training.load_correction(Path(data_dir) / training.TRAINED_FILE, head)
        except (ValueError, KeyError, OSError) as e:
            log.warning("ignoring %s: %s", training.TRAINED_FILE, e)
            corr = None
        if corr is not None:
            head, kind = training.combine(head, corr[0], corr[1]), kind + "+trained"
    return head, kind


def load(models_dir: Path, data_dir: Path | None = None, species_off=()):
    """Returns (detector or None, classifier). data_dir: where the web-app correction lives (training.py);
    species_off: classes never picked (SPECIES_OFF, set in the web app)."""
    det = None
    md = models_dir / "megadetector.onnx"
    if md.exists():
        det = Detector(md)
    else:
        log.warning("no %s: photos will wait in the queue until a detector model is installed", md)
    emb = models_dir / "embedder.onnx"
    if emb.exists():
        head, kind = head_for(models_dir, data_dir)
        cls = Classifier(emb, head=head, kind=kind)
        cls.set_species_off(species_off)
        log.info("species classifier: %s (%d classes)", kind, len(head[0]))
    else:
        log.warning("no embedder.onnx in %s: animals are labeled 'animal' (unclassified)", models_dir)
        cls = Unclassified()
    return det, cls
