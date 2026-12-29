"""The "Teach it" page: label crops of your own photos, train a correction to the species head, apply it.

Everything here works on the server's own data: crops come from the server's photo source, embeddings and labels
sit in forecast.db (tables embeddings and user_labels), the trained correction in DATA_DIR/trained_classifier.json.
Nothing is sent anywhere. The routes (teach_web.py) are admin-only.

- candidates(): what to label next. Deer first, the ones the current head is least sure is a buck or a doe, one
  crop per camera-hour on a page so a burst of near-identical frames doesn't eat the taps.
- train(): fit the correction (training.py) on every label, estimate accuracy on held-out photos, swap the live
  head, then reclassify() every stored embedding and recount, so sightings, visits and the forecast follow.
- backfill(): boxes processed before embeddings were stored (or before the embedder was installed) get embedded
  from their photo, a few photos at a time on the worker thread, and classified with the current head.

Which head made each label: detections.label_head holds the fingerprint of the species head (models.head_fingerprint:
classes and weights, species mask included). Every head this server has labeled with is remembered in
DATA_DIR/KNOWN_FILE, which isn't in backups, so a restored or merged database's heads aren't taken for this
server's. A box whose label came from a head this server doesn't know (label_head NULL from before it was stored, or
another server's) has "labels from another model": reclassify and backfill never overwrite such a label with a
different guess. They take it on (label_head = the current head) only where the current head agrees with it, or
when the admin asked to relabel them with this server's model (RELABEL_META).
"""
from __future__ import annotations

import io
import json
import logging
import math
import os
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from . import db, labelhist, models, pipeline, recount, training
from .config import Settings
from .models import DEER

log = logging.getLogger(__name__)
SKIP = "skip"
LABEL_CHOICES = ("buck", "doe", "fawn", "deer", training.NOT_DEER, "none", SKIP)
MAX_POOL = 20000               # newest boxes considered for the next page
BATCH = 1000                   # embeddings per reclassify transaction
BACKFILL_PHOTOS = 20           # photos per backfill step
KNOWN_FILE = "label_heads.json"  # in DATA_DIR: every species head this server has labeled with
KNOWN_MAX = 200
LABELS_META = "labels_head"      # the head the stored labels were last brought up to date with
RELABEL_META = "relabel_foreign"  # the head the admin chose to relabel labels from another model with


def unpack(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, np.float16).astype(np.float32)


def has_embedder(classifier) -> bool:
    return hasattr(classifier, "classify_vec") and hasattr(classifier, "head")


def predict(classifier, X: np.ndarray, head=None) -> np.ndarray:
    """Class probabilities as the classifier gives them: its head, plus the owner's lookalikes (models.with_lookalikes)."""
    if head is None and hasattr(classifier, "predict"):
        return classifier.predict(X)
    P = training.predict(X, head if head is not None else classifier.head())
    return models.with_lookalikes(P, X, getattr(classifier, "examples", None), (head or classifier.head())[0])


def valid_label(label: str, classes: list[str]) -> bool:
    return label in LABEL_CHOICES or label in classes


# --------------------------------------------------------------------------- what to label next
def box_of(r) -> tuple[float, float, float, float] | None:
    """A stored box clipped to the photo (0..1 of it, x, y, w, h); None for one with junk values, or that lies outside
    the photo: there's nothing of it to show."""
    try:
        x, y, w, h = (float(r[k]) for k in ("x", "y", "w", "h"))
    except (TypeError, ValueError):
        return None
    if not all(map(math.isfinite, (x, y, w, h))) or w <= 0 or h <= 0:
        return None
    x1, y1, x2, y2 = max(0.0, x), max(0.0, y), min(1.0, x + w), min(1.0, y + h)
    return (x1, y1, x2 - x1, y2 - y1) if x2 - x1 > 1e-4 and y2 - y1 > 1e-4 else None


def one_animal(a, label_a, b, label_b) -> bool:
    """Two boxes on one animal, by the counting rule (pipeline.one_label_per_animal): they overlap heavily and the
    server sees two species there. Two deer standing close, one half behind the other, are two animals: both asked about."""
    return (models.species_group(label_a or "") != models.species_group(label_b or "")
            and pipeline.same_animal(a, b))


def candidates(con, classifier, s: Settings, limit: int = 12, skip_photos=()) -> list[dict]:
    """Unlabeled counted animal boxes with an embedding, deer first, least certain first. skip_photos: photos the page
    is done with, or couldn't show."""
    rows = con.execute(
        "SELECT d.det_id, d.photo_id, d.label, d.conf, d.x, d.y, d.w, d.h, e.vec, p.ts, p.camera, "
        "cam.name AS camera_name FROM detections d "
        "JOIN embeddings e USING (det_id) JOIN photos p USING (photo_id) "
        "LEFT JOIN cameras cam ON cam.camera = p.camera LEFT JOIN user_labels u ON u.det_id = d.det_id "
        "WHERE d.cat = 'animal' AND d.conf >= ? AND d.flag IS NULL AND u.label_id IS NULL AND p.status = 'done' "
        "ORDER BY d.det_id DESC LIMIT ?", (s.min_animal_conf, MAX_POOL)).fetchall()
    # a second box on an animal that's already named isn't asked about ("not an animal" was about that box alone)
    named: dict[int, list] = {}
    for u in con.execute("SELECT d.photo_id, d.label, d.x, d.y, d.w, d.h FROM user_labels u JOIN detections d USING (det_id) "
                         "WHERE u.label != 'none'"):
        if box := box_of(u):
            named.setdefault(u["photo_id"], []).append((box, u["label"]))
    skip = set(skip_photos)
    rows = [r for r in rows if r["photo_id"] not in skip and (box := box_of(r)) is not None
            and not any(one_animal(box, r["label"], *o) for o in named.get(r["photo_id"], ()))]
    if not rows:
        return []
    classes, W, b = classifier.head()
    P = predict(classifier, np.stack([unpack(r["vec"]) for r in rows]))
    di = [classes.index(c) for c in ("buck", "doe", "fawn") if c in classes]
    dd = [classes.index(c) for c in DEER if c in classes]
    deer = P[:, dd].sum(1) if dd else np.zeros(len(rows))
    if len(di) > 1:
        q = P[:, di] / np.maximum(P[:, di].sum(1, keepdims=True), 1e-9)
        qs = np.sort(q, 1)
        margin = qs[:, -1] - (qs[:, -2] if q.shape[1] > 1 else 0)
    else:
        margin = np.ones(len(rows))
    ent = -(P * np.log(np.maximum(P, 1e-12))).sum(1)
    # tiers: 0 = probably deer (sex unsure first), 1 = maybe deer (species check), 2 = the rest (least sure first)
    tier = np.where(deer >= 0.5, 0, np.where(deer >= 0.15, 1, 2))
    # least sure first, in steps of 0.1 so near-ties don't all come from the newest photos; within a step the
    # order is a fixed shuffle (by box id), which spreads the crops over the whole season. Before any training
    # buck, doe and fawn are copies of deer in the starter (margin 0), so this is a plain spread-out sample.
    key = np.round(np.where(tier == 0, margin, -ent), 1)
    shuffle = np.array([(r["det_id"] * 2654435761) % 4294967296 for r in rows])
    order = np.lexsort((shuffle, key, tier))
    out, seen = [], set()
    for i in order:
        r = rows[i]
        bucket = (r["camera"], (r["ts"] or "")[:13])
        if bucket in seen:
            continue
        seen.add(bucket)
        j = int(P[i].argmax())
        out.append({"det_id": r["det_id"], "photo_id": r["photo_id"], "ts": r["ts"], "camera": r["camera"],
                    "camera_name": r["camera_name"] or r["camera"], "guess": classes[j], "guess_prob": round(float(P[i, j]), 2),
                    "deer_prob": round(float(deer[i]), 2)})
        if len(out) >= limit:
            break
    return out


def photo_crops(con, classifier, s: Settings, photo_id: int) -> dict:
    """The counted animal boxes of one photo, for the photo viewer's "Wrong animal?": every box with an embedding
    (labeled ones too, with the label given, so a wrong label can be changed), biggest first, and how many boxes
    are still waiting for theirs (backfill). x, y, w, h: the box, 0..1 of the photo as shown. same: the other boxes on
    the same animal (one_animal), so the page asks about each animal once."""
    rows = con.execute(
        "SELECT d.det_id, d.photo_id, d.label, d.x, d.y, d.w, d.h, d.w * d.h AS area, e.vec, p.ts, p.camera, "
        "cam.name AS camera_name, u.label AS mine FROM detections d "
        "JOIN photos p USING (photo_id) LEFT JOIN embeddings e USING (det_id) "
        "LEFT JOIN user_labels u ON u.det_id = d.det_id LEFT JOIN cameras cam ON cam.camera = p.camera "
        "WHERE d.photo_id = ? AND d.cat = 'animal' AND d.conf >= ? AND d.flag IS NULL AND p.status = 'done' "
        "ORDER BY area DESC, d.det_id", (photo_id, s.min_animal_conf)).fetchall()
    boxes = {r["det_id"]: box_of(r) for r in rows}
    rows = [r for r in rows if boxes[r["det_id"]]]
    ready = [r for r in rows if r["vec"] is not None]
    out = []
    if ready:
        classes, W, b = classifier.head()
        P = predict(classifier, np.stack([unpack(r["vec"]) for r in ready]))
        dd = [classes.index(c) for c in DEER if c in classes]
        for i, r in enumerate(ready):
            j = int(P[i].argmax())
            out.append({"det_id": r["det_id"], "photo_id": r["photo_id"], "ts": r["ts"], "camera": r["camera"],
                        "camera_name": r["camera_name"] or r["camera"], "guess": classes[j], "guess_prob": round(float(P[i, j]), 2),
                        "deer_prob": round(float(P[i, dd].sum()) if dd else 0.0, 2), "label": r["mine"],
                        **{k: round(v, 5) for k, v in zip("xywh", boxes[r["det_id"]])},
                        "same": [o["det_id"] for o in ready if o is not r
                                 and one_animal(boxes[r["det_id"]], r["label"], boxes[o["det_id"]], o["label"])]})
    return {"crops": out, "waiting": len(rows) - len(ready)}


# the pictures: view -> longest side in pixels (docs/api.md, Teach)
VIEWS = {"": 960, "all": 1600, "photo": 1920, "small": 360}
AROUND = 0.4                    # shown around an animal, on every side, as a share of its box
LEAST = 0.25                    # the least of the photo's width and height shown, so a far-off animal has surroundings
WIDEST, NARROWEST, TALL = 16 / 9, 4 / 3, 3 / 4     # the picture's shape; TALL: as narrow as it gets for a tall animal


def crop_row(con, det_id: int):
    """(path, storage id, photo id, box or None) of an animal box; LookupError when there's no such box."""
    r = con.execute("SELECT p.path, p.source_id, p.photo_id, d.x, d.y, d.w, d.h FROM detections d JOIN photos p USING (photo_id) "
                    "WHERE d.det_id = ? AND d.cat = 'animal' AND p.status = 'done'", (det_id,)).fetchone()
    if r is None:
        raise LookupError("no such box")
    return r["path"], r["source_id"], r["photo_id"], box_of(r)


def counted_boxes(con, s: Settings, photo_id: int) -> list[tuple]:
    rows = con.execute("SELECT x, y, w, h FROM detections WHERE photo_id = ? AND cat = 'animal' AND conf >= ? "
                       "AND flag IS NULL", (photo_id, s.min_animal_conf))
    return [b for b in map(box_of, rows) if b]


def view_area(boxes: list[tuple], W: int, H: int) -> tuple[int, int, int, int]:
    """The part of a W x H photo (left, top, right, bottom, in pixels) that shows these boxes whole, each with AROUND of
    its size on every side as far as the photo goes, in about the shape the page has room for."""
    x1 = min(max(0.0, x - AROUND * w) for x, y, w, h in boxes) * W
    y1 = min(max(0.0, y - AROUND * h) for x, y, w, h in boxes) * H
    x2 = max(min(1.0, x + w + AROUND * w) for x, y, w, h in boxes) * W
    y2 = max(min(1.0, y + h + AROUND * h) for x, y, w, h in boxes) * H
    w, h = max(x2 - x1, LEAST * W), max(y2 - y1, LEAST * H)
    narrow = TALL if len(boxes) == 1 and boxes[0][3] * H > 1.2 * boxes[0][2] * W else NARROWEST
    w, h = max(w, h * narrow), max(h, w / WIDEST)
    w, h = min(W, math.ceil(w)), min(H, math.ceil(h))
    # grown around the middle, then moved to stay inside the photo
    left = min(max(0, math.floor((x1 + x2 - w) / 2)), W - w)
    top = min(max(0, math.floor((y1 + y2 - h) / 2)), H - h)
    return left, top, left + w, top + h


def draw_outline(im: Image.Image, box, area) -> None:
    """A thin yellow line with dark edges around the animal, a little outside its box so it covers no antlers."""
    (l, t, r, b), (x, y, w, h) = area, box
    sx, sy = im.width / (r - l), im.height / (b - t)
    gap, line = max(5, round(max(im.size) / 160)), max(2, round(max(im.size) / 400))
    at = [(x - l) * sx - gap, (y - t) * sy - gap, (x + w - l) * sx + gap, (y + h - t) * sy + gap]
    at = [max(line + 1, at[0]), max(line + 1, at[1]), min(im.width - line - 2, at[2]), min(im.height - line - 2, at[3])]
    if at[2] <= at[0] or at[3] <= at[1]:
        return
    d = ImageDraw.Draw(im)
    d.rectangle([at[0] - line, at[1] - line, at[2] + line, at[3] + line], outline=(20, 20, 20), width=line * 2 + 1)
    d.rectangle(at, outline=(255, 210, 74), width=line)     # yellow, as on the Teach page


def crop_jpeg(im: Image.Image, box, boxes=(), view: str = "", outline: bool = True) -> tuple[bytes, tuple]:
    """One of VIEWS of an upright photo, for the animal in box (boxes: every counted one, for "all"), as JPEG, and the
    part of the photo it shows (x, y, w, h, 0..1). Written from the pixels alone: none of the file's hidden details."""
    W, H = im.size
    if view == "small":
        im, area, outline = models.inside_crop(im, box, pad=0.25), None, False
    else:
        px = (box[0] * W, box[1] * H, box[2] * W, box[3] * H)
        area = (0, 0, W, H) if view == "photo" else view_area([box, *(boxes if view == "all" else ())], W, H)
        im = im.crop(area)
    im.thumbnail((VIEWS[view], VIEWS[view]))
    if outline:
        draw_outline(im, px, area)
    im.info = {}
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85, subsampling=0 if outline else -1)      # 0: a thin colored line stays sharp
    return buf.getvalue(), area and (area[0] / W, area[1] / H, (area[2] - area[0]) / W, (area[3] - area[1]) / H)


# --------------------------------------------------------------------------- labels
COUNTS_AS_IS = (SKIP, training.NOT_DEER)   # Teach labels that leave the model's label counting


def add_label(con, det_id: int, label: str, zone) -> None:
    """A Teach-page label. A class (or "none") counts at once (user_labels.counted, "checked by you"); the photo's
    counts follow at the next recount (the web route asks for it). "Not a deer" and "skip" only teach."""
    r = con.execute("SELECT d.photo_id, d.x, d.y, d.w, d.h, COALESCE(u.model_label, d.label) AS label, "
                    "COALESCE(u.model_prob, d.label_prob) AS label_prob, e.vec FROM detections d "
                    "LEFT JOIN user_labels u ON u.det_id = d.det_id "
                    "JOIN embeddings e USING (det_id) WHERE d.det_id = ? AND d.cat = 'animal'", (det_id,)).fetchone()
    if r is None:
        raise LookupError("no such box, or it has no embedding yet")
    with db.transaction(con):
        con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at, counted, correction_id, "
                    "x, y, w, h, model_label, model_prob) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(det_id) DO UPDATE SET label = excluded.label, labeled_at = excluded.labeled_at, "
                    "counted = excluded.counted, correction_id = NULL",
                    (det_id, r["photo_id"], label, r["vec"], db.now_local(zone),
                     None if label in COUNTS_AS_IS else label, r["x"], r["y"], r["w"], r["h"], r["label"],
                     r["label_prob"]))
        if label in COUNTS_AS_IS:
            labelhist.unmark(con, det_id, "teach", zone, (r["label"], r["label_prob"]))
        else:
            labelhist.mark_user(con, det_id, label, "teach", zone)


def undo_label(con, det_id: int, zone=None) -> bool:
    """The owner's label on a box is gone: the model's label from before comes back (labelhist.unmark)."""
    with db.transaction(con):
        u = con.execute("SELECT model_label, model_prob FROM user_labels WHERE det_id = ?", (det_id,)).fetchone()
        labelhist.unmark(con, det_id, "teach", zone, tuple(u) if u else None)
        return con.execute("DELETE FROM user_labels WHERE det_id = ?", (det_id,)).rowcount > 0


def clear_labels(con, zone=None) -> int:
    with db.transaction(con):
        for u in con.execute("SELECT det_id, model_label, model_prob FROM user_labels WHERE det_id IS NOT NULL").fetchall():
            labelhist.unmark(con, u["det_id"], "teach", zone, (u["model_label"], u["model_prob"]))
        return con.execute("DELETE FROM user_labels").rowcount


NOT_TRAINED = ("person", "vehicle", "extra")   # the owner's labels training leaves out (corrections.py)


def counts(con) -> dict:
    return dict(Counter(r[0] for r in con.execute("SELECT label FROM user_labels") if r[0] not in NOT_TRAINED))


def progress(con, classifier, s: Settings) -> dict:
    n = counts(con)
    need = training.RECOMMEND_PER_CLASS
    trained = trained_info(s)
    classes = list(classifier.head()[0])
    return {"counts": n, "labelled": sum(v for k, v in n.items() if k != SKIP),
            "recommend_per_class": need, "min_per_class": training.MIN_PER_CLASS,
            "good_per_class": training.GOOD_PER_CLASS,
            "ready": n.get("buck", 0) >= need and n.get("doe", 0) >= need,
            "good": n.get("buck", 0) >= training.GOOD_PER_CLASS and n.get("doe", 0) >= training.GOOD_PER_CLASS,
            "model": models.EMBEDDERS.get(models.embedder_of(classifier) or "", {}).get("name"),
            # kinds the model has a class for (training leaves the others out: training.usable)
            "can_train": len([k for k, v in n.items() if k != SKIP and v >= training.MIN_PER_CLASS
                              and training.allowed_set(k, classes) is not None]) >= 2,
            "head": getattr(classifier, "kind", None), "classes": list(classifier.head()[0]),
            "species_off": list(getattr(classifier, "species_off", [])),
            "embedded": con.execute("SELECT count(*) FROM embeddings").fetchone()[0],
            "to_embed": missing_count(con, s), "trained": trained,
            "other_model": foreign_counts(con, known_heads(s))}


def trained_info(s: Settings) -> dict | None:
    import json
    p = Path(s.data_dir) / training.TRAINED_FILE
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text())
    except ValueError:
        return None
    return {k: v for k, v in d.items() if k not in ("coef_delta", "intercept_delta", "classes")}


# --------------------------------------------------------------------------- training
def plain_words(ev: dict) -> str:
    if not ev.get("tested"):
        return "Not enough labels yet to test it on photos it hasn't seen."
    t, b = ev["trained"], ev["before"]
    txt = (f"Tested on {ev['tested']} of your labeled crops it didn't train on: it got {t['right']} right "
           f"({round(100 * t['accuracy'])}%), up from {b['right']} ({round(100 * b['accuracy'])}%) before.")
    if t["buck_doe_tested"]:
        txt += (f" Bucks vs does: {t['buck_doe_right']} of {t['buck_doe_tested']} right "
                f"(was {b['buck_doe_right']}).")
    return txt


def anchors(con, n: int = training.ANCHORS) -> np.ndarray | None:
    """Up to n stored embeddings spread over the whole history (every k-th box), as anchors for training."""
    total = con.execute("SELECT count(*) FROM embeddings").fetchone()[0]
    if not total:
        return None
    step = max(1, total // n)
    rows = con.execute("SELECT vec FROM embeddings WHERE det_id % ? = 0 LIMIT ?", (step, n)).fetchall()
    return np.stack([unpack(r[0]) for r in rows]) if rows else None


def train(con, classifier, s: Settings) -> dict:
    """Train the correction on every label, save it, swap the live head. Returns a summary for the web app; the
    caller then reclassifies and recounts (Service.request_reclassify)."""
    rows = con.execute("SELECT label, vec, photo_id FROM user_labels WHERE label != ? AND length(vec) > 0",
                       (SKIP,)).fetchall()
    eid = models.embedder_of(classifier)
    base, kind = models.base_head(s.models_dir, eid)
    C = models.train_c(eid)
    rows = [r for r in rows if len(r["vec"]) == 2 * base[1].shape[1]]     # this embedder's (switch.py)
    labels = [r["label"] for r in rows]
    ok = training.usable(labels, base[0])
    rows = [r for r, k in zip(rows, ok) if k]
    labels = [r["label"] for r in rows]
    if len(set(labels)) < 2:
        raise ValueError(f"label at least {training.MIN_PER_CLASS} crops each of two kinds first "
                         "(for example bucks and does)")
    X = np.stack([unpack(r["vec"]) for r in rows])
    X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-9
    U = anchors(con)
    if U is not None and U.shape[1] != X.shape[1]:
        U = None
    ev = training.evaluate(X, labels, [r["photo_id"] for r in rows], base, C=C, unlabelled=U)
    dW, db_ = training.train(X, labels, base, C=C, unlabelled=U)
    info = {"trained_at": db.now_local(s.zone), "labels": dict(Counter(labels)), "n": len(labels),
            "base_kind": kind, "estimate": ev, "summary": plain_words(ev), "C": C,
            "embedder": eid or "bioclip"}
    training.save(Path(s.data_dir) / training.TRAINED_FILE, base, dW, db_, info)
    classifier.set_head(*training.combine(base, dW, db_), kind=kind + "+trained")
    log.info("trained a correction on %d labels: %s", len(labels), info["summary"])
    return info


def revert(classifier, s: Settings) -> bool:
    """Back to the base head (the starter, or your classifier.json). The labels stay."""
    p = Path(s.data_dir) / training.TRAINED_FILE
    had = p.exists()
    if had:
        p.unlink()
    base, kind = models.base_head(s.models_dir, models.embedder_of(classifier))
    classifier.set_head(*base, kind=kind)
    return had


# --------------------------------------------------------------------------- which head made the labels
def known_heads(s: Settings) -> list[str] | None:
    """The fingerprints of every head this server has labeled with, or None before the file exists."""
    p = Path(s.data_dir) / KNOWN_FILE
    try:
        d = json.loads(p.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        log.warning("%s can't be read: labels from earlier heads count as another model's", KNOWN_FILE)
        return []
    return [str(x) for x in d.get("heads", [])] if isinstance(d, dict) else []


def remember_heads(s: Settings, heads) -> list[str]:
    """Add heads to KNOWN_FILE (written only when something is new). Returns the list."""
    have = known_heads(s)
    old = have or []
    new = [h for h in dict.fromkeys(heads) if h and h not in old]
    if not new and have is not None:
        return old
    out = (old + new)[-KNOWN_MAX:]
    p = Path(s.data_dir) / KNOWN_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"heads": out}))
    os.replace(tmp, p)
    return out


def _foreign_where(known) -> tuple[str, list]:
    """SQL (on detections d) for a classified animal box whose label came from a head this server doesn't know."""
    known = list(known or [])
    q = ("d.cat = 'animal' AND d.label IS NOT NULL "
         "AND COALESCE(d.label_source, '') NOT IN ('unclassified', 'user')")
    if known:
        q += f" AND (d.label_head IS NULL OR d.label_head NOT IN ({','.join('?' * len(known))}))"
    return q, known


def foreign_counts(con, known) -> dict:
    """Boxes (and their photos) labeled by another species model than any this server has used."""
    w, params = _foreign_where(known)
    r = con.execute(f"SELECT count(*), count(DISTINCT d.photo_id) FROM detections d JOIN photos p USING (photo_id) "
                    f"WHERE p.status = 'done' AND {w}", params).fetchone()
    return {"boxes": r[0], "photos": r[1]}


def _own(row, known) -> bool:
    return known is None or row["label_source"] == "unclassified" or row["label_head"] in known


def needs_reclassify(con, known, head: str, head_changed: bool) -> bool:
    """True if stored labels should be brought up to date with the current head: a box with an embedding labeled
    by an earlier head of this server's, or (after the head changed) one labeled by another model, which may now
    agree."""
    known = list(known or [])
    if known:
        q = ",".join("?" * len(known))
        if con.execute(f"SELECT 1 FROM detections d JOIN embeddings e USING (det_id) WHERE d.label_head IN ({q}) "
                       "AND d.label_head != ? LIMIT 1", (*known, head)).fetchone():
            return True
    if head_changed:
        w, params = _foreign_where(known)
        return con.execute(f"SELECT 1 FROM detections d JOIN embeddings e USING (det_id) WHERE {w} LIMIT 1",
                           params).fetchone() is not None
    return False


# --------------------------------------------------------------------------- applying the head
def _immediate(con):
    if con.in_transaction:
        con.commit()
    con.execute("BEGIN IMMEDIATE")


def rescore(con, classifier, rows, known=None, foreign: bool = False, job: str = "reclassify") -> tuple[int, int, set]:
    """Label these boxes again from their stored embeddings (rows: det_id, vec, photo_id, label, alt_label,
    label_prob, label_source, label_head) with the current head and the owner's lookalikes, in one short write.
    Only rows whose label, runner-up, head or model changes are written; the owner's own labels (user_labels) are
    kept apart and always win when counting, so this never overwrites them. A label from another model is kept
    unless the current head agrees with it, or foreign is True. A box the owner labeled (label_source 'user') is
    never relabeled. Label changes go to label_history under job. Returns (changed, kept, photo ids whose label
    moved)."""
    rows = [r for r in rows if r["label_source"] != "user"]
    head = classifier.head()
    classes = head[0]
    fp = getattr(classifier, "fingerprint", None) or models.head_fingerprint(head)
    model = models.model_name(classifier)
    if not rows:
        return 0, 0, set()
    P = predict(classifier, np.stack([unpack(r["vec"]) for r in rows]))
    o = np.argsort(-P, 1)
    up, kept, photos, hist = [], 0, set(), []
    for i, r in enumerate(rows):
        j = int(o[i, 0])
        k = int(o[i, 1]) if P.shape[1] > 1 else None
        lab, alt = classes[j], (classes[k] if k is not None else None)
        p1, p2 = float(P[i, j]), (float(P[i, k]) if k is not None else None)
        if not (foreign or _own(r, known) or r["label"] is None or lab == r["label"]):
            kept += 1                      # another model's label: never overwritten by a different guess
            continue
        moved = (lab, alt) != (r["label"], r["alt_label"]) or abs(p1 - (r["label_prob"] or 0)) > 1e-4
        if moved or r["label_head"] != fp or r["label_model"] != model:
            up.append((lab, p1, alt, p2, fp, model, r["det_id"]))
            if moved:
                photos.add(r["photo_id"])
                if lab != r["label"]:
                    hist.append((r, lab, p1, "model", model))
    if up:
        _immediate(con)
        try:
            # never over a box the owner labeled meanwhile (label_source 'user')
            con.executemany("UPDATE detections SET label = ?, label_prob = ?, label_source = 'model', "
                            "alt_label = ?, alt_prob = ?, label_head = ?, label_model = ? WHERE det_id = ? "
                            "AND COALESCE(label_source, '') != 'user'", up)
            labelhist.record(con, hist, job)
            con.commit()
        except Exception:
            con.rollback()
            raise
    return len(up), kept, photos


RESCORE_COLS = ("e.det_id, e.vec, d.photo_id, d.label, d.alt_label, d.alt_prob, d.label_prob, d.label_source, "
                "d.label_head, d.label_model")
NOT_USER = "COALESCE(d.label_source, '') != 'user'"     # every relabel path skips the boxes the owner labeled


def reclassify(con, classifier, batch: int = BATCH, known=None, foreign: bool = False, on_progress=None) -> dict:
    """Relabel every box with a stored embedding with the current head, in short write transactions (rescore).
    known: the heads this server has used (KNOWN_FILE; None: every label is this server's); a label from another
    model is kept unless the current head agrees with it, or foreign is True (the admin chose to relabel them).
    on_progress(done, total) after each batch. Returns {"boxes", "changed", "kept", "photos": [photo ids changed]}."""
    total_n = con.execute("SELECT count(*) FROM embeddings").fetchone()[0]
    last, total, changed, kept, photos = 0, 0, 0, 0, set()
    while True:
        rows = con.execute(f"SELECT {RESCORE_COLS} FROM embeddings e JOIN detections d USING (det_id) "
                           "WHERE e.det_id > ? ORDER BY e.det_id LIMIT ?", (last, batch)).fetchall()
        if not rows:
            break
        last = rows[-1]["det_id"]
        rows = [r for r in rows if r["label_source"] != "user"]
        total += len(rows)
        c, k, ph = rescore(con, classifier, rows, known, foreign)
        changed, kept = changed + c, kept + k
        photos |= ph
        if on_progress:
            on_progress(total, max(total, total_n))
    return {"boxes": total, "changed": changed, "kept": kept, "photos": sorted(photos)}


def _missing_where(con) -> tuple[str, list]:
    """Boxes backfill embeds: classified animal boxes without an embedding. After an embedder switch the boxes
    from before it are the re-check's (recheck.py embed mode: only the ones the old model was unsure of), except
    the owner's, which are always embedded so what they taught keeps teaching."""
    from . import switch
    w = ("e.det_id IS NULL AND d.cat = 'animal' AND d.label IS NOT NULL AND p.status = 'done'")
    cut = switch.cutoff(con)
    if cut is None:
        return w, []
    return w + " AND (d.det_id > ? OR d.label_source = 'user')", [cut]


def _missing(con, s: Settings, limit: int | None):
    w, args = _missing_where(con)
    q = ("SELECT DISTINCT d.photo_id FROM detections d JOIN photos p USING (photo_id) "
         f"LEFT JOIN embeddings e USING (det_id) WHERE {w} ORDER BY d.photo_id DESC")
    return [r[0] for r in con.execute(q + (f" LIMIT {int(limit)}" if limit else ""), args)]


def missing_count(con, s: Settings) -> int:
    w, args = _missing_where(con)
    return con.execute("SELECT count(DISTINCT d.photo_id) FROM detections d JOIN photos p USING (photo_id) "
                       f"LEFT JOIN embeddings e USING (det_id) WHERE {w}", args).fetchone()[0]


def backfill(con, source, classifier, s: Settings, limit: int = BACKFILL_PHOTOS, failed: set | None = None,
             known=None, foreign: bool = False) -> list:
    """Embed and classify the classified animal boxes of up to `limit` photos that have no embeddings yet, from
    the stored boxes (no detector run). Returns the photo ids done; their sightings need a recount. Photos that
    can't be read are added to `failed` and skipped next time (until a restart). known, foreign: as reclassify; a
    label from another model gets its embedding but keeps its label unless the current head agrees (or foreign)."""
    from .extract import _decode_half
    failed = failed if failed is not None else set()
    fp = getattr(classifier, "fingerprint", None)
    model = models.model_name(classifier)
    done = []
    for pid in [p for p in _missing(con, s, limit + len(failed)) if p not in failed][:limit]:
        row = con.execute("SELECT path, source_id FROM photos WHERE photo_id = ?", (pid,)).fetchone()
        w, args = _missing_where(con)
        dets = con.execute(f"SELECT {', '.join('d.' + c.strip() for c in labelhist._COLS.split(','))}, d.x, d.y, "
                           "d.w, d.h FROM detections d JOIN photos p USING (photo_id) LEFT JOIN embeddings e "
                           f"USING (det_id) WHERE d.photo_id = ? AND {w}", (pid, *args)).fetchall()
        try:
            im, _ = _decode_half(pipeline._reader(source, row["source_id"]).read(row["path"]))
            out = []
            for d in dets:
                lab, p1, src, alt, p2, vec = classifier.classify_embedding(
                    models.square_crop(im, (d["x"], d["y"], d["w"], d["h"])))
                take = d["label_source"] != "user" and (foreign or _own(d, known) or lab == d["label"])
                out.append((d, take, lab, p1, alt, p2, pipeline.pack(vec)))
        except Exception as e:
            log.warning("backfill: photo %s: %s", row["path"], e)
            failed.add(pid)
            continue
        _immediate(con)
        try:
            for d, take, lab, p1, alt, p2, blob in out:
                det_id = d["det_id"]
                if take:
                    if lab != d["label"]:
                        labelhist.record(con, [(d, lab, p1, "model", model)], "backfill")
                    con.execute("UPDATE detections SET label = ?, label_prob = ?, label_source = 'model', "
                                "alt_label = ?, alt_prob = ?, label_head = ?, label_model = ? WHERE det_id = ?",
                                (lab, p1, alt, p2, fp, model, det_id))
                con.execute("INSERT OR REPLACE INTO embeddings (det_id, vec) VALUES (?, ?)", (det_id, blob))
                # an owner's label made before the box had an embedding teaches from now on
                con.execute("UPDATE user_labels SET vec = ? WHERE det_id = ? AND length(vec) = 0", (blob, det_id))
            con.commit()
        except Exception:
            con.rollback()
            raise
        done.append(pid)
    return done


def recount_photos(con, s: Settings, photo_ids) -> dict:
    """Recount just these photos (their labels changed; repeat flags don't depend on labels)."""
    stats = {"photos": 0, "changed": 0, "requeued": 0, "needs_models": 0}
    ids = list(photo_ids)
    for i in range(0, len(ids), recount.BATCH):
        part = ids[i:i + recount.BATCH]
        _immediate(con)
        try:
            recount._recount_batch(con, s, part, True, models.CONTAIN, stats)
            con.commit()
        except Exception:
            con.rollback()
            raise
        stats["photos"] += len(part)
    if stats["changed"]:
        with con:
            db.set_meta(con, "counts_changed_at", db.now_local(s.zone))
    return stats

