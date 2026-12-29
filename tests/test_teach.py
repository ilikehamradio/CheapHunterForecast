"""The Teach page: embeddings stored per box, labeling API (admin only), training, reclassify + recount,
revert, backfill of boxes stored without an embedding, and backups that keep it all."""
import json
import tarfile
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import backup, models, teach, training
from chforecast.api import create_app
from chforecast.models import Classifier
from chforecast.service import Service

A = {"X-API-Token": "test-token"}
RED, GREEN, BLUE = (200, 40, 40), (40, 200, 40), (40, 40, 200)
CLASSES = ["buck", "doe", "none", "raccoon"]


class ColorSession:
    """A fake embedder: the embedding is the crop's mean (normalized) color, 3 values."""
    def get_inputs(self):
        return [SimpleNamespace(name="pixels")]

    def run(self, _names, feeds):
        return [feeds["pixels"].mean(axis=(2, 3))]


def unit(rgb):
    v = (np.array(rgb) / 255 - Classifier.MEAN) / Classifier.STD
    return v / np.linalg.norm(v)


# the base head calls red and green "doe" and blue "raccoon": it can't tell bucks
BASE_W = np.stack([unit(RED) * 0 - 2, unit(RED) * 4 + unit(GREEN) * 4, -unit(BLUE) * 3, unit(BLUE) * 8])


@pytest.fixture
def clf(settings):
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "classifier.json").write_text(json.dumps(
        {"classes": CLASSES, "coef": BASE_W.tolist(), "intercept": [0, 0, 0, 0]}))
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    return Classifier(None, session=ColorSession(), head=head, kind=kind)


class OneBox:
    def detect(self, im):
        return [models.Det("animal", 0.9, (0.2, 0.2, 0.4, 0.4))]


@pytest.fixture
def svc(settings, source, clf):
    t = datetime(2026, 11, 1, 6, 0)
    for i in range(12):
        source.add(f"cam/r{i:02d}.jpg", t + timedelta(hours=2 * i), color=RED)
        source.add(f"cam/g{i:02d}.jpg", t + timedelta(hours=2 * i, minutes=40), color=GREEN)
    source.add("cam/b00.jpg", t + timedelta(days=3), color=BLUE)
    sv = Service(settings, detector=OneBox(), classifier=clf, source=source)
    sv.poll_once()
    sv.work_once()
    return sv


@pytest.fixture
def client(svc):
    return TestClient(create_app(svc))


def labels(sv):
    return dict(sv.reader().execute("SELECT label, sum(count) FROM sightings GROUP BY label").fetchall())


def test_pipeline_stores_an_embedding_per_classified_box(svc):
    con = svc.reader()
    n, = con.execute("SELECT count(*) FROM embeddings").fetchone()
    assert n == 25
    blob, = con.execute("SELECT vec FROM embeddings LIMIT 1").fetchone()
    assert len(blob) == 3 * 2                                   # float16
    assert labels(svc) == {"doe": 24, "raccoon": 1}


def test_share_keys_get_403_on_every_teach_route(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    for method, path in [("get", "/web/api/teach"), ("get", "/web/api/teach/next"), ("get", "/web/api/teach/crop/1"), ("get", "/web/api/teach/photo/1"),
                         ("post", "/web/api/teach/label"), ("delete", "/web/api/teach/label/1"),
                         ("delete", "/web/api/teach/labels"), ("post", "/web/api/teach/train"),
                         ("post", "/web/api/teach/revert")]:
        kw = {"json": {"det_id": 1, "label": "buck"}} if path.endswith("/label") and method == "post" else {}
        assert getattr(client, method)(path, headers=h, **kw).status_code == 403, path
        assert getattr(client, method)(path, **kw).status_code == 401, path


def test_teach_flow_train_reclassify_recount_and_revert(client, svc, settings):
    st = client.get("/web/api/teach", headers=A).json()
    assert st["head"] == "custom" and st["counts"] == {} and not st["can_train"] and st["embedded"] == 25
    crops = client.get("/web/api/teach/next?limit=48", headers=A).json()["crops"]
    assert crops and crops[0]["deer_prob"] >= 0.5                   # deer first
    assert len({(c["camera"], c["ts"][:13]) for c in crops}) == len(crops)    # one per camera-hour
    r = client.get(f"/web/api/teach/crop/{crops[0]['det_id']}", headers=A)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert client.post("/web/api/teach/label", headers=A, json={"det_id": 1, "label": "unicorn"}).status_code == 422
    assert client.post("/web/api/teach/label", headers=A, json={"det_id": 9999, "label": "buck"}).status_code == 404

    con = svc.reader()
    boxes = con.execute("SELECT d.det_id, p.path FROM detections d JOIN photos p USING (photo_id)").fetchall()
    for det_id, path in boxes:
        lab = {"r": "buck", "g": "doe", "b": "raccoon"}[path.split("/")[1][0]]
        st = client.post("/web/api/teach/label", headers=A, json={"det_id": det_id, "label": lab}).json()
    assert st["counts"] == {"buck": 12, "doe": 12, "raccoon": 1} and st["can_train"]
    assert client.get("/web/api/teach/next", headers=A).json()["crops"] == []      # all labeled
    # the owner's labels count at once, before any training ("Checked by you")
    assert labels(svc) == {"buck": 12, "doe": 12, "raccoon": 1}
    sources = lambda: dict(con.execute("SELECT label_source, count(*) FROM detections GROUP BY 1").fetchall())
    box_labels = lambda: dict(con.execute("SELECT label, count(*) FROM detections GROUP BY label").fetchall())
    assert sources() == {"user": 25}                                 # each box says the owner labeled it
    # what the model said is kept (user_labels.model_label, label_history)
    assert dict(con.execute("SELECT model_label, count(*) FROM user_labels GROUP BY 1").fetchall()) == {"doe": 24, "raccoon": 1}
    assert con.execute("SELECT count(*) FROM label_history WHERE job = 'teach' AND new_source = 'user'").fetchone()[0] == 25

    r = client.post("/web/api/teach/train", headers=A)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["head"] == "custom+trained" and res["reclassify_pending"]
    assert res["result"]["n"] == 24                                 # raccoon: fewer than MIN_PER_CLASS
    assert "right" in res["result"]["summary"]
    assert (settings.data_dir / training.TRAINED_FILE).exists()
    svc.work_once()                                                 # reclassify + recount on the worker
    assert labels(svc) == {"buck": 12, "doe": 12, "raccoon": 1}
    assert sources() == {"user": 25} and svc.last_reclassify["changed"] == 0     # the owner's boxes are left alone
    v = con.execute("SELECT sum(bucks), sum(does) FROM visits").fetchone()
    assert tuple(v) == (12, 12)
    # and the trained head learned them: it now tells a red crop is a buck
    assert svc.classifier.classify_vec(unit(RED))[0] == "buck"

    # a restart picks the trained head up again
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    assert kind == "custom+trained"

    st = client.post("/web/api/teach/revert", headers=A).json()
    assert st["head"] == "custom" and st["trained"] is None and st["counts"]["buck"] == 12
    svc.work_once()
    assert labels(svc) == {"buck": 12, "doe": 12, "raccoon": 1}     # the owner's labels still win

    red = next(d for d, path in boxes if "/r" in path)
    assert client.delete(f"/web/api/teach/label/{red}", headers=A).json()["counts"]["buck"] == 11
    assert labels(svc) == {"buck": 11, "doe": 13, "raccoon": 1}     # that box: the model's guess from before
    assert con.execute("SELECT label_source FROM detections WHERE det_id = ?", (red,)).fetchone()[0] == "model"
    svc.learn_now()                                                 # but it looks like the other bucks: it follows
    svc.work_once()                                                 # (learning may train again: the worker relabels)
    assert labels(svc) == {"buck": 12, "doe": 12, "raccoon": 1}
    assert client.delete("/web/api/teach/labels", headers=A).json()["counts"] == {}
    client.post("/web/api/teach/revert", headers=A)
    svc.learn_now()                                                 # no labels, no lookalikes: the model's guesses
    svc.work_once()
    assert box_labels() == {"doe": 24, "raccoon": 1} and labels(svc) == {"doe": 24, "raccoon": 1}


def test_teach_needs_the_embedder(service):
    c = TestClient(create_app(service))                             # FakeClassifier: no embeddings
    assert c.get("/web/api/teach", headers=A).status_code == 409
    r = c.get("/web/api/teach/photo/1", headers=A)                  # the photo viewer's "Wrong animal?" says why
    assert r.status_code == 409 and "needs the animal models" in r.json()["detail"]


def test_wrong_animal_gives_that_photos_boxes_labeled_or_not(client, svc):
    con = svc.reader()
    pid, det_id = con.execute("SELECT photo_id, det_id FROM detections d JOIN photos p USING (photo_id) "
                              "WHERE p.path = 'cam/b00.jpg'").fetchone()
    r = client.get(f"/web/api/teach/photo/{pid}", headers=A).json()
    assert r["waiting"] == 0 and [c["det_id"] for c in r["crops"]] == [det_id]
    c = r["crops"][0]
    assert c["photo_id"] == pid and c["guess"] == "raccoon" and c["label"] is None
    # a box already labeled still comes back (with the label), so a wrong label can be changed
    client.post("/web/api/teach/label", headers=A, json={"det_id": det_id, "label": "doe"})
    assert client.get(f"/web/api/teach/photo/{pid}", headers=A).json()["crops"][0]["label"] == "doe"
    assert client.post("/web/api/teach/label", headers=A, json={"det_id": det_id, "label": "buck"}).json()["counts"] == {"buck": 1}
    # a box without its embedding yet is counted as waiting; a photo with no animals has nothing
    with con:
        con.execute("DELETE FROM embeddings WHERE det_id = ?", (det_id,))
    assert client.get(f"/web/api/teach/photo/{pid}", headers=A).json() == {"crops": [], "waiting": 1}
    assert client.get("/web/api/teach/photo/999999", headers=A).json() == {"crops": [], "waiting": 0}


def test_teach_gives_the_cameras_own_name(client, svc):
    with svc.reader() as con:
        cam, pid = con.execute("SELECT camera, photo_id FROM photos WHERE path = 'cam/b00.jpg'").fetchone()
    assert client.patch(f"/api/v1/cameras/{cam}", headers=A, json={"name": "Water hole"}).status_code == 200
    for path in ("next?limit=48", f"photo/{pid}"):
        crops = client.get(f"/web/api/teach/{path}", headers=A).json()["crops"]
        assert crops and {(c["camera"], c["camera_name"]) for c in crops} == {(cam, "Water hole")}, path


def test_train_refuses_too_few_labels(client, svc):
    det_id = svc.reader().execute("SELECT det_id FROM detections LIMIT 1").fetchone()[0]
    client.post("/web/api/teach/label", headers=A, json={"det_id": det_id, "label": "buck"})
    r = client.post("/web/api/teach/train", headers=A)
    assert r.status_code == 400 and "two kinds" in r.json()["detail"]


def test_labels_outlive_a_reprocessed_photo(client, svc):
    con = svc.reader()
    det_id, pid = con.execute("SELECT det_id, photo_id FROM detections LIMIT 1").fetchone()
    client.post("/web/api/teach/label", headers=A, json={"det_id": det_id, "label": "buck"})
    with con:
        con.execute("DELETE FROM detections WHERE photo_id = ?", (pid,))
    row = con.execute("SELECT det_id, photo_id, label, length(vec) FROM user_labels").fetchone()
    assert tuple(row) == (None, pid, "buck", 6)
    assert con.execute("SELECT count(*) FROM embeddings WHERE det_id = ?", (det_id,)).fetchone()[0] == 0


def test_backfill_embeds_boxes_stored_without_one(svc):
    con = svc.reader()
    with con:
        con.execute("DELETE FROM embeddings")
        con.execute("UPDATE detections SET label = 'animal', label_source = 'unclassified', alt_label = NULL")
    svc.request_recount()
    svc.work_once()                                                 # backfill runs when the queue is empty
    assert con.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 25
    assert labels(svc) == {"doe": 24, "raccoon": 1}
    assert teach.missing_count(con, svc.settings) == 0


def test_backfill_skips_unreadable_photos(svc, source):
    con = svc.reader()
    with con:
        con.execute("DELETE FROM embeddings")
    source.files["cam/r00.jpg"] = b"not a jpeg"
    failed = set()
    done = teach.backfill(con, source, svc.classifier, svc.settings, limit=100, failed=failed)
    assert len(done) == 24 and len(failed) == 1
    assert teach.backfill(con, source, svc.classifier, svc.settings, failed=failed) == []


def test_backup_keeps_labels_embeddings_and_the_trained_head(client, svc, settings, tmp_path):
    con = svc.reader()
    for det_id, path in con.execute("SELECT d.det_id, p.path FROM detections d JOIN photos p USING (photo_id)"):
        client.post("/web/api/teach/label", headers=A,
                    json={"det_id": det_id, "label": "buck" if "/r" in path else "doe"})
    client.post("/web/api/teach/train", headers=A)
    out, _ = backup.create(settings, str(tmp_path / "b.tar.gz"))
    with tarfile.open(out) as t:
        assert training.TRAINED_FILE in t.getnames()
        t.extract("forecast.db", tmp_path / "x", filter="data")
    import sqlite3
    c = sqlite3.connect(tmp_path / "x" / "forecast.db")
    assert c.execute("SELECT count(*) FROM user_labels").fetchone()[0] == 25
    assert c.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 25
    (settings.data_dir / training.TRAINED_FILE).unlink()
    assert training.TRAINED_FILE in backup.restore(settings, str(out), force=True)
    assert (settings.data_dir / training.TRAINED_FILE).exists()
