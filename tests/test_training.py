"""The numpy trainer (training.py): logistic regression with partial labels and a fixed base-head offset."""
import json

import numpy as np
import pytest

from chforecast import training


def blobs(classes, n=40, d=16, noise=0.25, seed=0):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(len(classes), d))
    y = np.repeat(np.arange(len(classes)), n)
    X = centers[y] + rng.normal(scale=noise, size=(len(y), d))
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    return X, [classes[i] for i in y], centers


def test_fit_separates_a_separable_set():
    classes = ["buck", "doe", "raccoon"]
    X, y, _ = blobs(classes)
    A = np.stack([training.allowed_set(lab, classes) for lab in y])
    W, b = training.fit(X, A)
    pred = [classes[i] for i in (X @ W.T + b).argmax(1)]
    assert pred == y
    assert W.shape == (3, X.shape[1]) and b.shape == (3,)


def test_fit_minimizes_the_sklearn_objective():
    """At the optimum the gradient of C * sum(CE) + |W|^2/2 vanishes: W = -C * sum_i r_i x_i."""
    classes = ["a", "b", "c"]
    X, y, _ = blobs(classes, n=20, noise=0.8, seed=3)
    A = np.stack([training.allowed_set(lab, classes) for lab in y])
    W, b = training.fit(X, A, C=4.0)
    P = training._softmax(X @ W.T + b)
    R = (P - A) * 4.0
    assert np.abs(R.T @ X + W).max() < 1e-3 and np.abs(R.sum(0)).max() < 1e-3


def test_sqrt_weights_favor_rare_labels():
    w = training.sqrt_weights(["doe"] * 9 + ["buck"])
    assert w[-1] == pytest.approx(np.sqrt(10 / 2)) and w[0] == pytest.approx(np.sqrt(10 / 18))


def test_not_a_deer_is_a_set_label():
    classes = ["buck", "deer", "doe", "fawn", "none", "raccoon", "turkey"]
    row = training.allowed_set(training.NOT_DEER, classes)
    assert [c for c, a in zip(classes, row) if a] == ["raccoon", "turkey"]
    assert training.allowed_set("elk", classes) is None
    assert training.correct("turkey", training.NOT_DEER) and not training.correct("doe", training.NOT_DEER)


def test_correction_fixes_a_bad_base_and_keeps_unlabeled_classes():
    classes = ["buck", "doe", "raccoon"]
    X, y, centers = blobs(classes, n=30)
    # a base head that knows raccoons but swaps bucks and does
    W0 = np.stack([centers[1], centers[0], centers[2]]) * 5
    b0 = np.zeros(3)
    base = (classes, W0, b0)
    deer = [i for i, lab in enumerate(y) if lab != "raccoon"]
    dW, db = training.train(X[deer], [y[i] for i in deer], base)       # no raccoon labels at all
    head = training.combine(base, dW, db)
    pred = [classes[i] for i in training.predict(X, head).argmax(1)]
    assert np.mean([p == t for p, t in zip(pred, y)]) > 0.95
    assert all(p == "raccoon" for p, t in zip(pred, y) if t == "raccoon")


def test_few_labels_stay_close_to_the_base():
    classes = ["buck", "doe"]
    X, y, centers = blobs(classes, n=30)
    base = (classes, centers * 5, np.zeros(2))
    dW, db = training.train(X[:2], ["buck", "buck"], base, C=0.01)
    assert np.abs(dW).max() < 0.05


def test_evaluate_holds_out_whole_groups():
    classes = ["buck", "doe"]
    X, y, centers = blobs(classes, n=30)
    base = (classes, np.zeros_like(centers), np.zeros(2))
    groups = [i // 3 for i in range(len(y))]              # bursts of 3 frames
    val = training.split(groups)
    held = {g for g, v in zip(groups, val) if v}
    assert all(v == (g in held) for g, v in zip(groups, val))
    ev = training.evaluate(X, y, groups, base)
    assert ev["tested"] == int(val.sum()) and ev["trained"]["accuracy"] > 0.9
    assert ev["trained"]["buck_doe_tested"] == ev["tested"]
    counts = ev["trained"]["by_sex"]
    for label in ("buck", "doe"):
        assert counts[label]["tested"] == sum(v and lab == label for v, lab in zip(val, y))
    assert sum(x["right"] for x in counts.values()) == ev["trained"]["buck_doe_right"]


def test_save_and_load_correction(tmp_path):
    classes = ["buck", "doe", "fox"]
    base = (classes, np.ones((3, 4), np.float32), np.zeros(3, np.float32))
    dW = np.arange(12, dtype=float).reshape(3, 4) / 10
    db = np.array([0.1, -0.1, 0.0])
    p = tmp_path / training.TRAINED_FILE
    training.save(p, base, dW, db, {"n": 5})
    data = json.loads(p.read_text())
    assert data["kind"] == "chforecast-trained-correction" and data["n"] == 5
    got = training.load_correction(p, base)
    assert np.allclose(got[0], dW) and np.allclose(got[1], db) and got[2]["base_changed"] is False
    # a different base with the classes in another order and one class more: matched by name
    base2 = (["fox", "buck", "elk", "doe"], np.zeros((4, 4), np.float32), np.zeros(4, np.float32))
    dW2, db2, info = training.load_correction(p, base2)
    assert np.allclose(dW2[1], dW[0]) and np.allclose(dW2[0], dW[2]) and not dW2[2].any()
    assert info["base_changed"] is True
    assert training.load_correction(tmp_path / "missing.json", base) is None


def test_anchors_keep_unlabeled_species_when_only_deer_are_taught():
    """Labeling only bucks and does must not make every other animal a deer: the unlabeled anchors keep the
    base head's species-level answer (deer vs raccoon vs fox), while buck vs doe is free to move."""
    classes = ["buck", "deer", "doe", "fox", "raccoon"]
    rng = np.random.default_rng(5)
    d = 24
    C = rng.normal(size=(5, d))
    C[0] = C[1] + rng.normal(scale=0.6, size=d)                # buck and doe near the deer center
    C[2] = C[1] - (C[0] - C[1])
    y = np.repeat(np.arange(5), 40)
    X = C[y] + rng.normal(scale=0.3, size=(len(y), d))
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    W0 = np.stack([C[1], C[1], C[1], C[3], C[4]]) * 4.0          # a starter: buck/doe are copies of deer...
    b0 = np.array([-3.0, 0.0, -3.0, 0.0, 0.0])                   # ...a bit lower, as in starter_classifier.json
    base = (classes, W0, b0)
    deer = np.isin(y, [0, 2])
    labs = [classes[i] for i in y[deer]]
    kept = {}
    for name, unl in (("anchored", X), ("plain", None)):
        dW, db = training.train(X[deer], labs, base, unlabelled=unl, anchor_share=0.5)
        pred = np.array(classes)[training.predict(X, training.combine(base, dW, db)).argmax(1)]
        kept[name] = np.mean(np.isin(pred[np.isin(y, [3, 4])], ["fox", "raccoon"]))
        assert np.mean(pred[deer] == np.array(labs)) > 0.9
    assert kept["anchored"] > 0.97 and kept["anchored"] >= kept["plain"]
