"""Teach the classifier on the server: numpy-only logistic regression on stored BioCLIP embeddings.

The species classifier is a linear head on L2-normalized embeddings (models.Classifier). The base head is the
user's own exported classifier.json if there is one, else the starter that ships with the server
(starter_classifier.json, zero-shot from BioCLIP's text encoder). What the user teaches in the web app is a
correction on top of the base: the same multinomial logistic regression the export tool trains (C=4, square-root
class weights), but with the base head's logits as a fixed offset, so

    logits = (W_base + dW) x + (b_base + db)

and only dW, db are learned, with an L2 penalty that keeps them small. With few labels the result stays close to
the base; classes the user never labels keep the base's behavior (their rows only move to make room for the
labeled ones). The combined head has the same format as any classifier.json, so nothing else changes at runtime.

A label may name one class ("buck") or a set of classes ("not a deer" = any class except buck, doe, fawn, deer):
the loss is -log of the probability of the set.

The correction lives in DATA_DIR/trained_classifier.json (the user's own, in backups, never sent anywhere).
Deleting it ("revert to the starter") gives the base head back.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import numpy as np

from .models import DEER

C = 4.0                        # BioCLIP's; each embedder has its own (models.EMBEDDERS train_c: BioCLIP 2 16)
MAX_ITER = 500
TRAINED_FILE = "trained_classifier.json"
NOT_DEER = "notdeer"           # label meaning "an animal, not a deer" (any class except DEER and none)
MIN_PER_CLASS = 3              # a class needs this many labels before it is trained on
VALID_SHARE = 0.2              # held out for the accuracy estimate
ANCHOR_SHARE = 0.5             # weight of the unlabeled anchors vs the labels (train())
ANCHORS = 2000                 # unlabeled boxes sampled as anchors
RECOMMEND_PER_CLASS = 30       # buck and doe labels each to start training (see docs/user-guide.md)
GOOD_PER_CLASS = 100           # ...and for good results: on a 2,700-crop test, 30 of each got about 74% of bucks vs
                               # does right, 100 about 80%, 300 about 83% (either BioCLIP)


# --------------------------------------------------------------------------- the optimizer
def _lbfgs(f, x0: np.ndarray, max_iter: int = MAX_ITER, m: int = 10, tol: float = 1e-6):
    """Minimize a smooth convex f (returns value, gradient) with L-BFGS and a backtracking line search."""
    x = x0.copy()
    fx, g = f(x)
    S, Y = [], []
    for _ in range(max_iter):
        if np.linalg.norm(g) <= tol * max(1.0, np.linalg.norm(x)):
            break
        q = g.copy()
        al = []
        for s, y in reversed(list(zip(S, Y))):
            a = (s @ q) / (y @ s)
            al.append(a)
            q -= a * y
        if S:
            q *= (S[-1] @ Y[-1]) / (Y[-1] @ Y[-1])
        for (s, y), a in zip(zip(S, Y), reversed(al)):
            q += s * (a - (y @ q) / (y @ s))
        d = -q
        if g @ d >= 0:                     # not a descent direction: restart from the gradient
            d, S, Y = -g, [], []
        t, gd = 1.0, g @ d
        while True:
            xn = x + t * d
            fn, gn = f(xn)
            if fn <= fx + 1e-4 * t * gd or t < 1e-10:
                break
            t *= 0.5
        s, y = xn - x, gn - g
        if y @ s > 1e-12:
            S.append(s)
            Y.append(y)
            if len(S) > m:
                S.pop(0)
                Y.pop(0)
        if abs(fx - fn) <= 1e-10 * max(1.0, abs(fx)):
            x, fx, g = xn, fn, gn
            break
        x, fx, g = xn, fn, gn
    return x


def _softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(1, keepdims=True)
    p = np.exp(z)
    return p / p.sum(1, keepdims=True)


def fit(X: np.ndarray, allowed: np.ndarray, weights: np.ndarray | None = None, offset: np.ndarray | None = None,
        C: float = C, max_iter: int = MAX_ITER, anchors: dict | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Multinomial logistic regression with partial labels. X [n, d]; allowed [n, k] bool (the classes each
    label allows); weights [n] per sample; offset [n, k] fixed logits added (the base head). Minimizes
    C * sum_i w_i * -log(sum_{c allowed} p_ic) + |W|^2 / 2, as scikit-learn's LogisticRegression(C) does (the
    intercept is not penalized).

    anchors (optional): unlabeled samples that keep the base head's view of them, {"X" [m, d], "offset" [m, k],
    "groups" [k, g] bool (class -> group), "target" [m, g] (the base's group probabilities), "weights" [m]}; adds
    C * sum_j w_j * -sum_g target_jg log(sum_{c in g} p_jc). Returns (W [k, d], b [k])."""
    n, d = X.shape
    k = allowed.shape[1]
    w = np.ones(n) if weights is None else np.asarray(weights, float)
    off = np.zeros((n, k)) if offset is None else np.asarray(offset, float)
    X = np.asarray(X, float)
    A = allowed.astype(bool)
    if anchors is not None and len(anchors["X"]):
        Xa, offa = np.asarray(anchors["X"], float), np.asarray(anchors["offset"], float)
        G, Q, wa = np.asarray(anchors["groups"], float), np.asarray(anchors["target"], float), \
            np.asarray(anchors["weights"], float)
    else:
        Xa = None

    def f(theta):
        W, b = theta[:k * d].reshape(k, d), theta[k * d:]
        p = _softmax(X @ W.T + b + off)
        pa = np.where(A, p, 0.0)
        ps = pa.sum(1)
        loss = C * float(w @ -np.log(np.maximum(ps, 1e-300))) + 0.5 * float((W * W).sum())
        r = (p - pa / np.maximum(ps, 1e-300)[:, None]) * (C * w)[:, None]     # d loss / d logits
        gW = r.T @ X + W
        gb = r.sum(0)
        if Xa is not None:
            pq = _softmax(Xa @ W.T + b + offa)
            Pg = np.maximum(pq @ G, 1e-300)                                   # [m, g]
            loss += C * float(wa @ -(Q * np.log(Pg)).sum(1))
            ra = (pq - pq * ((Q / Pg) @ G.T)) * (C * wa)[:, None]
            gW += ra.T @ Xa
            gb += ra.sum(0)
        return loss, np.concatenate([gW.ravel(), gb])
    theta = _lbfgs(f, np.zeros(k * d + k), max_iter=max_iter)
    return theta[:k * d].reshape(k, d), theta[k * d:]


# --------------------------------------------------------------------------- labels -> training data
def allowed_set(label: str, classes: list[str]) -> np.ndarray | None:
    """The classes a label allows, as a bool row; None if the label means nothing for these classes."""
    if label == NOT_DEER:
        row = np.array([c not in DEER and c != "none" for c in classes])
    elif label in classes:
        row = np.array([c == label for c in classes])
    else:
        return None
    return row if row.any() else None


def sqrt_weights(labels: list[str]) -> np.ndarray:
    """Square-root class weights, as the export tool's make_clf: sqrt(n / (k * count))."""
    n = Counter(labels)
    return np.array([np.sqrt(len(labels) / (len(n) * n[lab])) for lab in labels])


def usable(labels: list[str], classes: list[str]) -> list[bool]:
    """Labels that can train: known to the head and with at least MIN_PER_CLASS of their kind."""
    n = Counter(labels)
    return [n[lab] >= MIN_PER_CLASS and allowed_set(lab, classes) is not None for lab in labels]


def species_groups(classes: list[str]) -> np.ndarray:
    """[k, g] bool: buck, doe, fawn and deer are one group, every other class its own."""
    names = sorted({("deer" if c in DEER else c) for c in classes})
    return np.array([[("deer" if c in DEER else c) == g for g in names] for c in classes])


def train(X: np.ndarray, labels: list[str], base: tuple[list[str], np.ndarray, np.ndarray],
          C: float = C, unlabelled: np.ndarray | None = None,
          anchor_share: float = ANCHOR_SHARE) -> tuple[np.ndarray, np.ndarray]:
    """The correction (dW, db) for base = (classes, W, b) from embeddings X and their labels (all usable).
    unlabelled: embeddings of other boxes; the correction is kept from changing the base's species-level view of
    them (deer vs raccoon vs ...; buck vs doe within deer is free), with anchor_share of the labels' total
    weight, so teaching bucks and does doesn't quietly turn raccoons into bucks."""
    classes, W0, b0 = base
    W0, b0 = np.asarray(W0, float), np.asarray(b0, float)
    A = np.stack([allowed_set(lab, classes) for lab in labels])
    off = np.asarray(X, float) @ W0.T + b0
    w = sqrt_weights(labels)
    anchors = None
    if unlabelled is not None and len(unlabelled) and anchor_share > 0:
        G = species_groups(classes)
        offa = np.asarray(unlabelled, float) @ W0.T + b0
        anchors = {"X": unlabelled, "offset": offa, "groups": G, "target": _softmax(offa) @ G,
                   "weights": np.full(len(unlabelled), anchor_share * w.sum() / len(unlabelled))}
    return fit(X, A, w, off, C, anchors=anchors)


def predict(X: np.ndarray, head: tuple[list[str], np.ndarray, np.ndarray]) -> np.ndarray:
    classes, W, b = head
    return _softmax(np.asarray(X, float) @ np.asarray(W, float).T + np.asarray(b, float))


def correct(pred: str, label: str) -> bool:
    if label == NOT_DEER:
        return pred not in DEER and pred != "none"
    return pred == label


def split(groups: list, share: float = VALID_SHARE, seed: int = 0) -> np.ndarray:
    """A validation mask that keeps every group (a photo or visit) on one side, so near-identical burst frames
    don't land on both sides and flatter the estimate."""
    keys = sorted(set(groups), key=str)
    rng = np.random.default_rng(seed)
    rng.shuffle(keys)
    held = set(keys[:max(1, round(len(keys) * share))]) if len(keys) > 1 else set()
    return np.array([g in held for g in groups])


def evaluate(X, labels, groups, base, C: float = C, unlabelled: np.ndarray | None = None) -> dict:
    """Train on 80% (by group), test on the rest: how often the trained head and the base head get the held-out
    labels right, overall and for buck vs doe."""
    labels = list(labels)
    val = split(groups)
    tr = ~val
    if val.sum() == 0 or tr.sum() == 0 or len(set(np.array(labels)[tr])) < 2:
        return {"tested": 0}
    trl = [lab for lab, t in zip(labels, tr) if t]
    keep = np.array(usable(trl, base[0]))
    dW, db = train(X[tr][keep], [lab for lab, k in zip(trl, keep) if k], base, C, unlabelled)
    head = combine(base, dW, db)
    out = {"tested": int(val.sum())}
    for name, h in (("trained", head), ("before", base)):
        P = predict(X[val], h)
        pred = [h[0][j] for j in P.argmax(1)]
        vl = [lab for lab, v in zip(labels, val) if v]
        ok = [correct(p, lab) for p, lab in zip(pred, vl)]
        sex = [(p, lab) for p, lab in zip(pred, vl) if lab in ("buck", "doe")]
        out[name] = {"right": int(sum(ok)), "accuracy": round(float(np.mean(ok)), 3),
                     "by_sex": {label: {"tested": sum(lab == label for _, lab in sex),
                                        "right": sum(p == lab == label for p, lab in sex)}
                                for label in ("buck", "doe")},
                     "buck_doe_tested": len(sex),
                     "buck_doe_right": sum(p == lab for p, lab in sex)}
    return out


# --------------------------------------------------------------------------- the stored correction
def combine(base, dW, db):
    classes, W0, b0 = base
    return classes, np.asarray(W0, np.float32) + np.asarray(dW, np.float32), \
        np.asarray(b0, np.float32) + np.asarray(db, np.float32)


def fingerprint(classes, W, b) -> str:
    h = hashlib.sha256(json.dumps(list(classes)).encode())
    h.update(np.asarray(W, np.float32).tobytes())
    h.update(np.asarray(b, np.float32).tobytes())
    return h.hexdigest()[:16]


def save(path: Path, base, dW, db, info: dict):
    data = {"kind": "chforecast-trained-correction", "classes": list(base[0]),
            "coef_delta": np.asarray(dW, float).round(7).tolist(),
            "intercept_delta": np.asarray(db, float).round(7).tolist(),
            "base": fingerprint(*base), **info}
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data) + "\n")
    tmp.replace(path)


def load_correction(path: Path, base) -> tuple[np.ndarray, np.ndarray, dict] | None:
    """(dW, db, info) aligned to the base's classes, or None without a file. A correction trained on another
    base is still applied (its classes are matched by name); info["base_changed"] says so."""
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    classes = list(base[0])
    d = np.asarray(base[1]).shape[1]
    if data.get("coef_delta") and len(data["coef_delta"][0]) != d:
        return None                       # trained for another embedder (switch.py keeps it for that one)
    dW = np.zeros((len(classes), d), np.float32)
    db = np.zeros(len(classes), np.float32)
    for i, c in enumerate(data["classes"]):
        if c in classes:
            j = classes.index(c)
            dW[j] = data["coef_delta"][i]
            db[j] = data["intercept_delta"][i]
    info = {k: v for k, v in data.items() if k not in ("coef_delta", "intercept_delta")}
    info["base_changed"] = data.get("base") != fingerprint(*base)
    return dW, db, info
