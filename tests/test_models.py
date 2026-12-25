"""models.py preprocessing and decoding, with fake ONNX sessions (no model files needed), and the export tool's
classifier helpers."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from chforecast import models
from chforecast.models import Classifier, Detector, Unclassified

ROOT = Path(__file__).resolve().parents[1]


class FakeSession:
    """Stands in for onnxruntime.InferenceSession: records the input, returns a fixed output."""

    def __init__(self, output, meta=None):
        self.output = np.asarray(output, np.float32)
        self.meta = meta or {}
        self.seen = None

    def get_inputs(self):
        return [SimpleNamespace(name="images")]

    def get_modelmeta(self):
        return SimpleNamespace(custom_metadata_map=self.meta)

    def run(self, _names, feeds):
        self.seen = feeds["images"]
        out = self.output(self.seen) if callable(self.output) else self.output
        return [out]


def v8(boxes):
    """[(cx, cy, w, h, animal, person, vehicle), ...] -> [1, 7, N] (YOLOv8 / RT-DETR export layout)."""
    return np.asarray(boxes, np.float32).T[None]


# --------------------------------------------------------------------------- detector input
def test_letterbox_input_is_centered_on_gray():
    sess = FakeSession(v8([(0, 0, 1, 1, 0, 0, 0)]))
    im = Image.new("RGB", (320, 180), (255, 0, 0))
    assert Detector(None, session=sess).detect(im) == []
    x = sess.seen
    assert x.shape == (1, 3, 640, 640) and x.dtype == np.float32
    # 320x180 -> 640x360, padded 140 px top and bottom with gray 114
    assert np.allclose(x[0, :, :140, :], 114 / 255) and np.allclose(x[0, :, 500:, :], 114 / 255)
    assert np.allclose(x[0, 0, 140:500, :], 1.0) and np.allclose(x[0, 1:, 140:500, :], 0.0)


def test_stretch_input_fills_the_square():
    sess = FakeSession(v8([(0, 0, 1, 1, 0, 0, 0)]), meta={"chf.resize": "stretch"})
    det = Detector(None, session=sess)
    assert det.stretch
    det.detect(Image.new("RGB", (320, 180), (0, 255, 0)))
    x = sess.seen
    assert x.shape == (1, 3, 640, 640)
    assert np.allclose(x[0, 1], 1.0) and np.allclose(x[0, 0], 0.0)     # no gray bars anywhere


def test_grayscale_photo_is_accepted():
    sess = FakeSession(v8([(0, 0, 1, 1, 0, 0, 0)]))
    Detector(None, session=sess).detect(Image.new("L", (64, 48), 30))
    assert sess.seen.shape == (1, 3, 640, 640)


# --------------------------------------------------------------------------- detector output
def test_letterbox_boxes_map_back_to_the_photo():
    # photo 320x180 -> scale 2, pad y 140. A box covering x 0.25..0.75, y 0.5..1.0 of the photo is
    # x 160..480, y 140+180..140+360 = 320..500 on the canvas.
    sess = FakeSession(v8([(320, 410, 320, 180, 0.9, 0.05, 0.0)]))
    d, = Detector(None, session=sess).detect(Image.new("RGB", (320, 180)))
    assert d.cat == "animal" and d.conf == pytest.approx(0.9)
    assert d.bbox == pytest.approx((0.25, 0.5, 0.5, 0.5), abs=1e-3)


def test_stretch_boxes_map_back_per_axis():
    # stretched: x scale 2, y scale 640/180. Box x 0.25..0.75 -> 160..480, y 0.5..1.0 -> 320..640.
    sess = FakeSession(v8([(320, 480, 320, 320, 0.0, 0.8, 0.0)]), meta={"chf.resize": "stretch"})
    d, = Detector(None, session=sess).detect(Image.new("RGB", (320, 180)))
    assert d.cat == "person" and d.conf == pytest.approx(0.8)
    assert d.bbox == pytest.approx((0.25, 0.5, 0.5, 0.5), abs=1e-3)


def test_yolov5_layout_multiplies_objectness():
    # [1, N, 5+nc]: cx, cy, w, h, objectness, then class scores
    out = np.array([[[320, 320, 100, 100, 0.5, 0.9, 0.1, 0.0]] * 10], np.float32)
    out[0, 1:, 4] = 0.0                                    # only the first row has objectness
    d, = Detector(None, session=FakeSession(out)).detect(Image.new("RGB", (640, 640)))
    assert d.conf == pytest.approx(0.45)
    assert d.bbox == pytest.approx((270 / 640, 270 / 640, 100 / 640, 100 / 640), abs=1e-3)


def test_threshold_and_nms():
    sess = FakeSession(v8([
        (320, 320, 200, 200, 0.9, 0, 0),
        (325, 322, 200, 200, 0.7, 0, 0),                   # duplicate of the first: suppressed
        (100, 100, 50, 50, 0.6, 0, 0),                     # separate box: kept
        (500, 500, 50, 50, 0.05, 0, 0),                    # below the 0.10 floor: dropped
        (320, 320, 200, 200, 0, 0.5, 0),                   # same place, other class: kept (NMS is per class)
    ]))
    dets = Detector(None, session=sess).detect(Image.new("RGB", (640, 640)))
    assert sorted((d.cat, d.conf) for d in dets) == [("animal", 0.6), ("animal", 0.9), ("person", 0.5)]


# --------------------------------------------------------------------------- containment suppression
def D(conf, bbox, cat="animal"):
    return models.Det(cat, conf, bbox)


def test_nested_box_on_one_animal_is_dropped():
    big, small = D(0.9, (0.2, 0.2, 0.4, 0.4)), D(0.6, (0.3, 0.3, 0.1, 0.1))    # small lies wholly inside big
    assert models.suppress_contained([big, small], 0.9) == [big]


def test_higher_scoring_inner_box_wins_and_order_is_kept():
    big, small = D(0.5, (0.2, 0.2, 0.4, 0.4)), D(0.8, (0.3, 0.3, 0.1, 0.1))
    other = D(0.7, (0.7, 0.7, 0.1, 0.1))
    assert models.suppress_contained([big, other, small], 0.9) == [other, small]


def test_partly_overlapping_boxes_are_both_kept():
    # two animals side by side: 50% of the smaller box overlaps, below the threshold
    a, b = D(0.9, (0.1, 0.1, 0.4, 0.4)), D(0.8, (0.4, 0.1, 0.2, 0.4))
    assert models.suppress_contained([a, b], 0.9) == [a, b]
    assert models.suppress_contained([a, b], 0.45, ratio=None) == [a]


def test_nested_box_of_similar_size_is_kept():
    # a second animal mostly hidden behind the first: nested, but too big to be a head or legs box
    big, behind = D(0.9, (0.2, 0.2, 0.4, 0.4)), D(0.7, (0.3, 0.3, 0.25, 0.25))           # 39% of the area
    assert models.suppress_contained([big, behind]) == [big, behind]
    assert models.suppress_contained([big, behind], ratio=0.5) == [big]
    assert models.suppress_contained([big, behind], ratio=None) == [big]


def test_containment_by_species_group():
    deer, head = D(0.9, (0.2, 0.2, 0.4, 0.4)), D(0.7, (0.25, 0.25, 0.1, 0.1))
    labels = {id(deer): "doe", id(head): "deer"}
    group = lambda d: models.species_group(labels[id(d)])  # noqa: E731
    assert models.suppress_contained([deer, head], kind=group) == [deer]                # doe and deer: one group
    labels[id(head)] = "raccoon"                                                         # a raccoon in front
    assert models.suppress_contained([deer, head], kind=group) == [deer, head]


def test_containment_is_per_class():
    animal, person = D(0.9, (0.2, 0.2, 0.4, 0.4)), D(0.6, (0.3, 0.3, 0.1, 0.1), "person")
    assert models.suppress_contained([animal, person], 0.9) == [animal, person]


def test_containment_off_and_degenerate_boxes():
    big, small = D(0.9, (0.2, 0.2, 0.4, 0.4)), D(0.6, (0.3, 0.3, 0.1, 0.1))
    assert models.suppress_contained([big, small], None) == [big, small]
    assert models.suppress_contained([big, small], 0) == [big, small]
    flat = D(0.5, (0.3, 0.3, 0.0, 0.1))                                           # zero area: no division by 0
    assert models.suppress_contained([big, flat], 0.9) == [big, flat]
    assert models.suppress_contained([], 0.9) == []


def test_detector_keeps_nested_boxes():
    # containment needs species labels, so it runs when sightings are counted (pipeline.counted), not here
    out = v8([(320, 320, 400, 400, 0.9, 0, 0), (300, 300, 80, 80, 0.6, 0, 0)])    # IoU 0.04: NMS keeps both
    dets = Detector(None, session=FakeSession(out)).detect(Image.new("RGB", (640, 640)))
    assert sorted(d.conf for d in dets) == [0.6, 0.9]


@pytest.mark.parametrize("n", [1, 3, 6, 7, 300])
def test_v8_layout_with_few_boxes(n):
    # regression: the old shape guess (rows < cols) read a [7, N<7] output as YOLOv5 [N, 8] and crashed
    sess = FakeSession(v8([(320, 320, 100, 100, 0.9, 0, 0)] + [(0, 0, 1, 1, 0, 0, 0)] * (n - 1)))
    d, = Detector(None, session=sess).detect(Image.new("RGB", (640, 640)))
    assert d.cat == "animal" and d.conf == pytest.approx(0.9)


def test_layout_from_metadata_wins():
    # a [7, 8] output is ambiguous by shape; chf.layout settles it
    out = v8([(320, 320, 100, 100, 0.9, 0, 0)] + [(0, 0, 1, 1, 0, 0, 0)] * 7)
    d, = Detector(None, session=FakeSession(out, meta={"chf.layout": "xywh_scores"})).detect(
        Image.new("RGB", (640, 640)))
    assert d.conf == pytest.approx(0.9)


def test_empty_output():
    assert Detector(None, session=FakeSession(np.zeros((1, 7, 0)))).detect(Image.new("RGB", (64, 64))) == []
    assert Detector(None, session=FakeSession(np.zeros((1, 0, 8)))).detect(Image.new("RGB", (64, 64))) == []


def test_boxes_are_clipped_to_the_photo():
    sess = FakeSession(v8([(0, 0, 200, 200, 0.9, 0, 0)]))
    d, = Detector(None, session=sess).detect(Image.new("RGB", (640, 640)))
    assert d.bbox[:2] == (0.0, 0.0) and d.bbox[2] == pytest.approx(100 / 640, abs=1e-3)


# --------------------------------------------------------------------------- classifier
def probe(tmp_path, classes=("buck", "doe"), coef=((1, 0, 0), (0, 1, 0)), intercept=(0, 0)):
    p = tmp_path / "classifier.json"
    p.write_text(json.dumps({"classes": list(classes), "coef": [list(c) for c in coef],
                             "intercept": list(intercept)}))
    return p


class EmbedSession(FakeSession):
    def get_inputs(self):
        return [SimpleNamespace(name="pixels")]

    def run(self, _names, feeds):
        self.seen = feeds["pixels"]
        return [self.output[None]]


def test_embed_preprocess_and_l2_normalization(tmp_path):
    sess = EmbedSession(np.array([3.0, 4.0, 0.0]))
    clf = Classifier(None, probe(tmp_path), session=sess)
    v = clf.embed(Image.new("RGB", (300, 150), (255, 255, 255)))
    assert np.linalg.norm(v) == pytest.approx(1.0) and v == pytest.approx([0.6, 0.8, 0.0])
    x = sess.seen
    assert x.shape == (1, 3, 224, 224) and x.dtype == np.float32
    assert x[0, :, 0, 0] == pytest.approx((1 - Classifier.MEAN) / Classifier.STD, rel=1e-5)


def test_embed_accepts_grayscale_crops(tmp_path):
    sess = EmbedSession(np.array([1.0, 0.0, 0.0]))
    Classifier(None, probe(tmp_path), session=sess).embed(Image.new("L", (40, 90), 128))
    assert sess.seen.shape == (1, 3, 224, 224)


def test_classify_softmax_over_probe(tmp_path):
    clf = Classifier(None, probe(tmp_path, coef=((5, 0, 0), (0, 5, 0))), session=EmbedSession(np.array([0.0, 2.0, 0.0])))
    lab, p, src = clf.classify(Image.new("RGB", (50, 50)))
    assert lab == "doe" and src == "model" and p == pytest.approx(np.exp(5) / (np.exp(5) + 1))


def test_classify_full_gives_runner_up(tmp_path):
    clf = Classifier(None, probe(tmp_path, classes=("buck", "none", "doe"), coef=((1, 0, 0), (0, 3, 0), (0, 2, 0)),
                                 intercept=(0, 0, 0)), session=EmbedSession(np.array([0.0, 1.0, 0.0])))
    lab, p, src, alt, p2 = clf.classify_full(Image.new("RGB", (50, 50)))
    assert (lab, src, alt) == ("none", "model", "doe") and p > p2 > 0
    assert clf.classify(Image.new("RGB", (50, 50))) == (lab, p, src)
    assert models.classify_full(Unclassified(), None) == ("animal", 1.0, "unclassified", None, None)


def test_counted_label_lets_a_strong_box_override_a_weak_none():
    cl = models.counted_label
    assert cl(0.95, "none", 0.40, "deer", 0.30) == ("deer", 0.30)          # sure box, unsure "none"
    assert cl(0.95, "none", 0.60, "deer", 0.30) == ("none", 0.60)          # "none" sure enough
    assert cl(0.70, "none", 0.40, "deer", 0.30) == ("none", 0.40)          # box not sure enough
    assert cl(0.95, "none", 0.40, None, None) == ("none", 0.40)            # no runner-up stored (old rows)
    assert cl(0.95, "doe", 0.40, "buck", 0.30) == ("doe", 0.40)            # only "none" is overridden
    assert cl(models.NONE_OVERRIDE_CONF, "none", models.NONE_MIN_PROB - 0.01, "fox", 0.2) == ("fox", 0.2)


def test_load_without_models_falls_back(tmp_path):
    det, cls = models.load(tmp_path)
    assert det is None and isinstance(cls, Unclassified)
    assert cls.classify(None) == ("animal", 1.0, "unclassified")


# --------------------------------------------------------------------------- export tool (classifier side)
@pytest.fixture(scope="module")
def export():
    spec = importlib.util.spec_from_file_location("export_models", ROOT / "tools" / "export" / "export_models.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_label_files_user_csv_wins(export, tmp_path):
    (tmp_path / "a.csv").write_text("crop_id,label,source,note\nx#0,doe,a,\ny#0,Buck,a,\nz#0,unicorn,a,\n")
    (tmp_path / "user.csv").write_text("crop_id,label,source,note\nx#0,buck,user,\n")
    (tmp_path / "b.csv").write_text("crop_id,label,source,note\nx#0,raccoon,b,\n")
    assert export.load_labels(tmp_path) == {"x#0": "buck", "y#0": "buck"}


def test_embeddings_last_id_wins(export, tmp_path):
    np.savez(tmp_path / "chunk00000.npz", ids=np.array(["a#0", "b#0"]), vecs=np.eye(2, 512, dtype=np.float16))
    np.savez(tmp_path / "chunk00001.npz", ids=np.array(["a#0"]), vecs=np.full((1, 512), 0.5, np.float16))
    index, V = export.load_embeddings(tmp_path)
    assert V.dtype == np.float32 and V.shape == (3, 512)
    assert index == {"a#0": 2, "b#0": 1}


def test_training_set_is_l2_normalized_and_drops_rare_classes(export):
    rng = np.random.default_rng(0)
    V = rng.normal(size=(8, 512)).astype(np.float32) * 3
    index = {f"c{i}": i for i in range(8)}
    labels = {f"c{i}": lab for i, lab in enumerate(["doe"] * 4 + ["buck"] * 3 + ["fox"])}
    labels["missing"] = "doe"                              # no embedding: ignored
    X, y, ids = export.training_set(index, V, labels)
    assert sorted(set(y)) == ["buck", "doe"] and len(y) == 7 and "c7" not in ids
    assert np.linalg.norm(X, axis=1) == pytest.approx(np.ones(7), rel=1e-5)


def test_probe_json_round_trips_into_classifier(export, tmp_path):
    fake = SimpleNamespace(classes_=np.array(["buck", "doe", "raccoon"]),
                           coef_=np.array([[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]), intercept_=np.zeros(3))
    p = tmp_path / "classifier.json"
    p.write_text(json.dumps(export.probe_json(fake, 3)))
    clf = Classifier(None, p, session=EmbedSession(np.array([0.0, 0.0, 9.0])))
    assert clf.classes == ["buck", "doe", "raccoon"] and clf.W.shape == (3, 3)
    assert clf.classify(Image.new("RGB", (30, 30)))[0] == "raccoon"


def test_trained_probe_matches_sklearn(export, tmp_path):
    pytest.importorskip("sklearn")
    rng = np.random.default_rng(1)
    centers = rng.normal(size=(3, 16))
    y = np.repeat(["buck", "doe", "fox"], [40, 30, 5])
    X = export.l2(centers[np.searchsorted(["buck", "doe", "fox"], y)] + rng.normal(scale=0.3, size=(75, 16)))
    clf = export.make_clf(y).fit(X, y)
    assert clf.class_weight["fox"] > clf.class_weight["buck"]          # sqrt weights favor rare classes
    p = tmp_path / "classifier.json"
    p.write_text(json.dumps(export.probe_json(clf, len(y))))
    data = json.loads(p.read_text())
    z = X @ np.asarray(data["coef"]).T + np.asarray(data["intercept"])
    assert (np.asarray(data["classes"])[z.argmax(1)] == clf.predict(X)).all()


def test_detector_head_layout_decodes_in_models(export):
    torch = pytest.importorskip("torch")

    class Net(torch.nn.Module):                            # RT-DETR output: normalized cxcywh + class logits
        def forward(self, x):
            boxes = torch.tensor([[[0.5, 0.75, 0.5, 0.5], [0.1, 0.1, 0.05, 0.05]]])
            logits = torch.tensor([[[3.0, -5.0, -5.0], [-5.0, -5.0, -5.0]]])
            return {"pred_boxes": boxes, "pred_logits": logits}

    out = export.detector_head(Net())(torch.zeros(1, 3, 640, 640)).numpy()
    assert out.shape == (1, 7, 2)
    assert out[0, :4, 0] == pytest.approx([320, 480, 320, 320])
    d, = Detector(None, session=FakeSession(out, meta={"chf.resize": "stretch"})).detect(Image.new("RGB", (320, 180)))
    assert d.conf == pytest.approx(1 / (1 + np.exp(-3)), abs=1e-3)
    assert d.bbox == pytest.approx((0.25, 0.5, 0.5, 0.5), abs=1e-3)


# --------------------------------------------------------------------------- the starter head
def test_starter_head_from_prompts_with_a_fake_text_encoder(export):
    vocab = {}

    def embed(texts):                                       # one fixed random direction per text
        rng = np.random.default_rng(0)
        V = np.stack([vocab.setdefault(t, rng.normal(size=8)) for t in texts])
        return V / np.linalg.norm(V, axis=1, keepdims=True), 100.0
    prompts = {"templates": ["a photo of {}.", "a trail camera photo of {}."],
               "classes": {"deer": {"names": ["a deer"]}, "raccoon": {"names": ["a raccoon", "Procyon lotor"]},
                           "none": {"names": ["leaves"], "texts": ["an empty photo."]}},
               "deer_split": {"scale": 10, "classes": {"buck": {"names": ["a buck"]}, "doe": {"names": ["a doe"]}}}}
    h2 = export.starter_head({**prompts, "deer_split": None,
                              "deer_subclasses": {"classes": ["fawn"], "intercept": -3}}, embed=embed)
    assert h2["classes"] == ["deer", "fawn", "none", "raccoon"] and h2["intercept"] == [0, -3, 0, 0]
    assert h2["coef"][0] == h2["coef"][1]
    h = export.starter_head(prompts, embed=embed)
    assert h["classes"] == ["buck", "doe", "none", "raccoon"] and h["intercept"] == [0.0] * 4
    W = np.asarray(h["coef"])
    assert np.linalg.norm(W[3]) == pytest.approx(100, rel=1e-4)            # scale x unit class embedding
    # buck and doe share the deer direction: their sum is twice it, their difference only the split prompts'
    e = lambda ts: (lambda m: m / np.linalg.norm(m))(np.mean(embed(ts)[0], 0))  # noqa: E731
    deer = e(["a photo of a deer.", "a trail camera photo of a deer."])
    assert (W[0] + W[1]) / 2 == pytest.approx(100 * deer, abs=1e-4)
    assert "BioCLIP" in h["source"] and "MIT" in h["license"]


def test_shipped_starter_loads_and_is_the_default(tmp_path):
    classes, W, b = models.read_head(models.STARTER)
    assert {"deer", "buck", "doe", "fawn", "turkey", "raccoon", "coyote", "none"} <= set(classes)
    assert W.shape == (len(classes), 512)
    # buck, doe and fawn are placeholders: the deer row, a few logits lower, so the starter says "deer"
    d = classes.index("deer")
    for c in ("buck", "doe", "fawn"):
        assert np.allclose(W[classes.index(c)], W[d]) and b[classes.index(c)] < b[d] - 1
    assert not b[[i for i, c in enumerate(classes) if c not in ("buck", "doe", "fawn")]].any()
    meta = json.loads(models.STARTER.read_text())
    assert "BioCLIP" in meta["source"] and "no photos and no labels" in meta["source"]
    head, kind = models.base_head(tmp_path)
    assert kind == "starter" and head[0] == classes
    (tmp_path / "classifier.json").write_text(json.dumps({"classes": ["a", "b"], "coef": [[1.0] * 512, [2.0] * 512],
                                                          "intercept": [0, 0]}))
    assert models.base_head(tmp_path)[1] == "custom"
    # a classifier.json made for another embedder (here BioCLIP's 512 values, BioCLIP 2 in use) isn't used
    assert models.base_head(tmp_path, "bioclip2")[1] == "starter"
    assert models.base_head(tmp_path, "bioclip2")[0][1].shape[1] == 768
    with pytest.raises(ValueError):
        (tmp_path / "bad.json").write_text(json.dumps({"classes": ["a"], "coef": [[1.0], [2.0]], "intercept": [0]}))
        models.read_head(tmp_path / "bad.json")


def test_load_uses_the_starter_when_only_the_embedder_is_installed(tmp_path, monkeypatch):
    (tmp_path / "embedder.onnx").write_bytes(b"x")
    monkeypatch.setattr(models, "_session", lambda p, spin=True: EmbedSession(np.zeros(512)))
    det, cls = models.load(tmp_path, tmp_path)
    assert det is None and isinstance(cls, Classifier) and cls.kind == "starter"


def test_the_embedder_threads_sleep_between_runs_and_the_detector_keeps_the_default(monkeypatch, tmp_path):
    # P1: the species model's ONNX threads don't busy-wait between crops (same throughput, a third less CPU)
    import onnxruntime as ort
    from chforecast import models as m
    got = {}

    class Fake:
        def __init__(self, path, opts, providers):
            got[Path(path).name] = {k: _entry(opts, k) for k in ("session.intra_op.allow_spinning", "session.inter_op.allow_spinning")}
    monkeypatch.setattr(ort, "InferenceSession", Fake)
    m._session(tmp_path / "embedder.onnx", spin=False)
    m._session(tmp_path / "detector.onnx")
    assert got["embedder.onnx"] == {"session.intra_op.allow_spinning": "0", "session.inter_op.allow_spinning": "0"}
    assert not any(got["detector.onnx"].values())


def _entry(opts, k):
    try:
        return opts.get_session_config_entry(k)
    except Exception:      # not set
        return None
