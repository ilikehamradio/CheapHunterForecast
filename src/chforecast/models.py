"""Detection and species classification, on ONNX Runtime (CPU).

Model files live in MODELS_DIR (default /data/models) and are produced by tools/export/export_models.py:
  megadetector.onnx      MegaDetector exported to ONNX (YOLO output layout, 3 classes: animal, person, vehicle;
                         MegaDetector v6 RT-DETR by default, which carries chf.resize=stretch in its metadata)
  embedder-bioclip2.onnx BioCLIP 2 image encoder (224x224 input, 768-d output, 8-bit weights), the one in use when
                         it's there
  embedder.onnx          BioCLIP image encoder (224x224 input, 512-d output): servers that haven't downloaded
                         BioCLIP 2 yet
  classifier.json        optional: your own linear probe on the embeddings, {"classes", "coef", "intercept"}

Each embedder has its own id (EMBEDDERS, the ONNX metadata chf.embedder) and starter head. The species head is
classifier.json if you exported one for the embedder in use, else that embedder's starter that ships with the server
(starter_classifier.json for BioCLIP, starter_classifier_bioclip2.json for BioCLIP 2, next to this file: zero-shot,
built from the model's text encoder by tools/export/export_models.py starter). Embeddings of two embedders are never
mixed: switch.py keeps the stored ones apart when the embedder changes. A correction taught in the web app (training.py,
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


def _session(path: Path, spin: bool = True):
    """spin=False: ONNX Runtime's worker threads sleep between runs instead of busy-waiting for the next one. The
    species model (the embedder) runs once per animal, between the detector, photo decoding and OCR on the worker
    thread: spinning there burned about a third more CPU (more on a busy box) for the same photos per minute, CPU
    that the web pages and a small NAS's other jobs need. The detector keeps the default."""
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    if not spin:
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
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
STARTER2 = Path(__file__).parent / "starter_classifier_bioclip2.json"
# The embedders this server knows, best first: the file in MODELS_DIR, the embedding size, the starter head, the
# name shown to the owner, and how sure a lookalike must be (LOOKALIKE_SIM: cosine similarity to a box the owner
# labeled; each model spreads its embeddings differently, tuned on a labeled archive), and the training strength
# of the Teach correction (training.C). BioCLIP 2's embeddings sit much closer together (median cosine between two
# camera-trap crops about 0.85, against 0.53 for BioCLIP), so its lookalike bar is 0.995: on a labeled test archive
# (1,754 crops, the 8-bit model) the nearest crop above it had the same label 96% of the time, against 93% above
# 0.92 for BioCLIP (0.993 was only 90%).
EMBEDDERS = {
    "bioclip2": {"file": "embedder-bioclip2.onnx", "dim": 768, "starter": "STARTER2", "name": "BioCLIP 2",
                 "lookalike_sim": 0.995, "train_c": 16.0},
    "bioclip": {"file": "embedder.onnx", "dim": 512, "starter": "STARTER", "name": "BioCLIP",
                "lookalike_sim": 0.92, "train_c": 4.0},
}
EMBEDDER_FILES = tuple(e["file"] for e in EMBEDDERS.values())


def embedder_path(models_dir: Path) -> tuple[str, Path] | None:
    """(embedder id, path) of the best embedder in MODELS_DIR, or None."""
    for eid, e in EMBEDDERS.items():
        p = Path(models_dir) / e["file"]
        if p.exists():
            return eid, p
    return None


def embedder_of(classifier) -> str | None:
    """Which embedder a classifier embeds with ("bioclip", "bioclip2"), or None without one."""
    return getattr(classifier, "embedder_id", None)


def starter_for(embedder_id: str | None) -> Path:
    """The starter head of an embedder (the module's STARTER or STARTER2, looked up when asked)."""
    return globals()[EMBEDDERS.get(embedder_id or "bioclip", EMBEDDERS["bioclip"])["starter"]]


def train_c(embedder_id: str | None) -> float:
    return float(EMBEDDERS.get(embedder_id or "bioclip", EMBEDDERS["bioclip"])["train_c"])


def lookalike_sim(embedder_id: str | None) -> float:
    return float(EMBEDDERS.get(embedder_id or "bioclip", EMBEDDERS["bioclip"])["lookalike_sim"])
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


def head_dim(classifier, models_dir: Path | None = None) -> int:
    """The embedding size a species head must take: the loaded head's (it works with the embedder), else that of
    the embedder in models_dir, else BioCLIP's (512)."""
    if hasattr(classifier, "raw_head"):
        return int(np.asarray(classifier.raw_head()[1]).shape[1])
    found = embedder_path(models_dir) if models_dir is not None else None
    return int(EMBEDDERS[found[0]]["dim"]) if found else int(EMBEDDERS["bioclip"]["dim"])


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


def base_head(models_dir: Path, embedder_id: str | None = None) -> tuple[tuple[list[str], np.ndarray, np.ndarray], str]:
    """The species head before any web-app training: your classifier.json in MODELS_DIR if it takes this
    embedder's embeddings, else the embedder's starter (embedder_id None: the embedder in MODELS_DIR). Returns
    (head, "custom" | "starter")."""
    if embedder_id is None:
        found = embedder_path(models_dir)
        embedder_id = found[0] if found else None
    own = Path(models_dir) / OWN_HEAD
    if own.exists():
        head = read_head(own)
        if embedder_id not in EMBEDDERS or head[1].shape[1] == EMBEDDERS[embedder_id]["dim"]:
            return head, "custom"
        dim = EMBEDDERS[embedder_id]["dim"]
        log.warning("%s takes %d values per box, but %s gives %d: using the built-in species list",
                    OWN_HEAD, head[1].shape[1], EMBEDDERS[embedder_id]["name"], dim)
    return read_head(starter_for(embedder_id)), "starter"


def _precision(sess) -> str | None:
    """The chf.precision the export tool wrote ("fp32", "int8"), or None (older exports, fakes)."""
    try:
        return sess.get_modelmeta().custom_metadata_map.get("chf.precision")
    except Exception:
        return None


def onnx_embedder_id(sess, path: Path | None = None) -> str | None:
    """The embedder id an ONNX session is (metadata chf.embedder, else by file name, else by output size), or None
    when it can't be told (a stand-in in the tests)."""
    meta = {}
    try:
        meta = sess.get_modelmeta().custom_metadata_map or {}
    except Exception:
        pass
    if meta.get("chf.embedder") in EMBEDDERS:
        return meta["chf.embedder"]
    if path is not None:
        for eid, e in EMBEDDERS.items():
            if Path(path).name == e["file"]:
                return eid
    try:
        dim = sess.get_outputs()[0].shape[-1]
        for eid, e in EMBEDDERS.items():
            if dim == e["dim"]:
                return eid
    except Exception:
        pass
    return None


class Classifier:
    """BioCLIP (or BioCLIP 2) embedding + linear probe. Labels: buck, doe, fawn, deer, turkey, ... (see LABELS)."""
    MEAN = np.array([0.48145466, 0.4578275, 0.40821073], np.float32)
    STD = np.array([0.26862954, 0.26130258, 0.27577711], np.float32)

    def __init__(self, embedder: Path | None, probe: Path | None = None, session=None, head=None,
                 kind: str = "custom", embedder_id: str | None = None):
        self.sess = session if session is not None else _session(embedder, spin=False)
        self.input = self.sess.get_inputs()[0].name
        self.embedder_id = embedder_id or onnx_embedder_id(self.sess, embedder)
        self.int8 = _precision(self.sess) == "int8"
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
        if getattr(self, "_taught", None) is not None:
            self.set_examples(*self._taught)              # which of them count depends on what's turned off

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

    def _pixels(self, crop: Image.Image) -> np.ndarray:
        crop = crop.convert("RGB")
        w, h = crop.size
        s = 224 / min(w, h)
        crop = crop.resize((max(224, round(w * s)), max(224, round(h * s))), Image.BICUBIC)
        l, t = (crop.width - 224) // 2, (crop.height - 224) // 2
        a = (np.asarray(crop.crop((l, t, l + 224, t + 224)), np.float32) / 255 - self.MEAN) / self.STD
        return a.transpose(2, 0, 1)

    def embed(self, crop: Image.Image) -> np.ndarray:
        v = self.sess.run(None, {self.input: self._pixels(crop)[None]})[0][0]
        return v / (np.linalg.norm(v) + 1e-9)

    def embed_many(self, crops, batch: int = 8) -> np.ndarray:
        """Embeddings [n, d] (L2-normalized) of several crops, a few per model run (faster than one by one). One at
        a time with an 8-bit model: its dynamic quantization scales each run's activations together, so a crop in a
        batch would come out a little differently than alone, and a box's embedding must not depend on its
        neighbors."""
        if self.int8:
            batch = 1
        out = []
        for i in range(0, len(crops), batch):
            V = self.sess.run(None, {self.input: np.stack([self._pixels(c) for c in crops[i:i + batch]])})[0]
            out.append(V / (np.linalg.norm(V, axis=1, keepdims=True) + 1e-9))
        return np.concatenate(out) if out else np.zeros((0, 0), np.float32)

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
        (lookalike) takes its label (with_lookalikes). One assignment, like set_head. A box labeled as a species the
        model has no class for, or one turned off, is no example: the owner's label stays on that box, and the server
        still never picks that species by itself."""
        self._taught = (vecs, labels)
        self._examples = make_examples(vecs, labels, [None if c in self._off else c for c in self._raw[0]])
        self._sim = lookalike_sim(self.embedder_id)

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
        return with_lookalikes(p, X, self.examples, classes, getattr(self, "_sim", None))

    def classify_vec(self, v: np.ndarray) -> tuple[str, float, str, str | None, float | None]:
        classes, W, b = self._head
        z = W @ v + b
        p = np.exp(z - z.max())
        p /= p.sum()
        p = with_lookalikes(p[None], v[None], self.examples, classes, getattr(self, "_sim", None))[0]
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
    """(matrix [m, d] of L2-normalized rows, [class index per row]) of the labels that are classes, or None. Not
    "none" (Not an animal): an animal standing at a stump or a bucket looks as much like it as two photos of the bucket
    do (up to 0.93 on real photos), so that would hide real animals. statics.py compares those by their place too, and
    asks the owner."""
    keep = [(np.asarray(v, np.float32), classes.index(lab)) for v, lab in zip(vecs, labels)
            if lab in classes and lab != "none" and v is not None and len(v)]
    if not keep:
        return None
    E = np.stack([v for v, _ in keep])
    E /= np.linalg.norm(E, axis=1, keepdims=True) + 1e-9
    return E, np.array([j for _, j in keep])


def with_lookalikes(P: np.ndarray, X, examples, classes, sim: float | None = None) -> np.ndarray:
    """P [n, k] with each row whose embedding looks like an owner-labeled box (cosine at least sim, default
    LOOKALIKE_SIM) moved toward that box's label."""
    if examples is None or not len(P):
        return P
    sim = LOOKALIKE_SIM if sim is None else sim
    E, lab = examples
    if E.shape[1] != np.asarray(X).shape[1] or lab.max(initial=-1) >= P.shape[1]:
        return P
    S = np.asarray(X, np.float32) @ E.T
    j = S.argmax(1)
    s = S[np.arange(len(S)), j]
    hit = s >= sim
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
# The Season log's groups are named by their label ("buck", "turkey"), except the two that aren't one animal:
# "deer_all" (every kind of deer) and "any" (every animal). A species list may name a label anything, "deer_all"
# included (models.read_head takes it as it is), so a label with a built-in group's name gets a key of its own
# ("label:deer_all"): the built-in groups always mean what they say, and that animal is still listed, on its own.
BUILT_IN_GROUPS = ("deer_all", "any")
LABEL_PREFIX = "label:"


def group_key(label: str) -> str:
    """The Season log group of one label: the label itself, unless that is a built-in group's name (or would read
    as one of these keys)."""
    return LABEL_PREFIX + label if label in BUILT_IN_GROUPS or label.startswith(LABEL_PREFIX) else label


def group_label(key: str) -> str:
    """The label a one-label group key stands for (group_key, backwards)."""
    return key[len(LABEL_PREFIX):] if key.startswith(LABEL_PREFIX) else key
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


def head_for(models_dir: Path, data_dir: Path | None, embedder_id: str | None = None):
    """The head the server classifies with: base_head() plus the web-app correction if there is one (and it was
    trained for this embedder). Returns (head, kind): kind is "starter", "custom", or either + "+trained"."""
    from . import training
    head, kind = base_head(models_dir, embedder_id)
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
    found = embedder_path(models_dir)
    if found:
        eid, emb = found
        head, kind = head_for(models_dir, data_dir, eid)
        cls = Classifier(emb, head=head, kind=kind, embedder_id=eid)
        cls.set_species_off(species_off)
        log.info("species classifier: %s on %s (%d classes)", kind, EMBEDDERS[eid]["name"], len(head[0]))
    else:
        log.warning("no embedder in %s: animals are labeled 'animal' (unclassified)", models_dir)
        cls = Unclassified()
    return det, cls
