"""Switching the species embedder (BioCLIP to BioCLIP 2, switch.py) and the re-check that reads the photos again
(recheck.py embed mode): the stored vectors never mix, what the owner taught is trained again on the new model,
the photos the old model was unsure of are checked again (only those), the owner's labels are never touched, the
run can be paused, resumed, listed and undone, and switching back takes the old model's vectors back."""
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import labelhist, models, recheck, switch, teach, training
from chforecast.api import create_app
from chforecast.models import Classifier
from chforecast.service import Service

A = {"Authorization": "Bearer test-token"}
SURE = (40, 160, 60)         # the old model: a doe, sure of it
UNSURE = (130, 110, 100)     # the old model: a raccoon, unsure (it's a doe; the new model says so)
CLASSES = ["doe", "none", "raccoon"]


class OldSession:
    """BioCLIP stand-in: the crop's mean color (3 values)."""
    def get_inputs(self):
        return [SimpleNamespace(name="pixels")]

    def run(self, _names, feeds):
        return [feeds["pixels"].mean(axis=(2, 3))]


class NewSession(OldSession):
    """BioCLIP 2 stand-in: 6 values (the color, twice)."""
    def run(self, _names, feeds):
        m = feeds["pixels"].mean(axis=(2, 3))
        return [np.concatenate([m, m], axis=1)]


def unit3(rgb):
    v = (np.array(rgb) / 255 - Classifier.MEAN) / Classifier.STD
    return v / np.linalg.norm(v)


def head_json(path: Path, W, b=(0, 0, 0)):
    path.write_text(json.dumps({"classes": CLASSES, "coef": np.asarray(W).tolist(), "intercept": list(b)}))
    return path


@pytest.fixture
def small_models(tmp_path, monkeypatch):
    """Two embedders of 3 and 6 values, with starter heads: the old one sure of SURE (doe), unsure of UNSURE
    (raccoon, about 0.5); the new one sure UNSURE is a doe too."""
    s, u = unit3(SURE), unit3(UNSURE)
    # rows that give these logits (doe, none, raccoon) for the two colors (least squares, exact here)
    old = np.array([[6, 0, 0], [0, -3, -0.35]], float).T @ np.linalg.pinv(np.stack([s, u])).T
    s6, u6 = (np.concatenate([v, v]) / np.sqrt(2) for v in (s, u))
    new = np.array([[6, 0, 0], [5, 0, 0]], float).T @ np.linalg.pinv(np.stack([s6, u6])).T
    monkeypatch.setattr(models, "STARTER", head_json(tmp_path / "s1.json", old))
    monkeypatch.setattr(models, "STARTER2", head_json(tmp_path / "s2.json", new))
    emb = {"bioclip2": {**models.EMBEDDERS["bioclip2"], "dim": 6}, "bioclip": {**models.EMBEDDERS["bioclip"], "dim": 3}}
    monkeypatch.setattr(models, "EMBEDDERS", emb)
    return old, new


def classifier(settings, which):
    head, kind = models.head_for(settings.models_dir, settings.data_dir, which)
    return Classifier(None, session=OldSession() if which == "bioclip" else NewSession(), head=head, kind=kind,
                      embedder_id=which)


class OneBox:
    def detect(self, im):
        return [models.Det("animal", 0.9, (0.1, 0.2, 0.3, 0.4))]


T0 = datetime(2026, 11, 1, 6, 0)


@pytest.fixture
def svc(settings, source, small_models):
    for i in range(6):
        source.add(f"cam/s{i:02d}.jpg", T0 + timedelta(days=i), color=SURE)
    for i in range(6):
        source.add(f"cam/u{i:02d}.jpg", T0 + timedelta(days=i, hours=6), color=UNSURE)
    sv = Service(settings, detector=OneBox(), classifier=classifier(settings, "bioclip"), source=source)
    sv.poll_once()
    sv.work_once()
    assert sv.ensure_embedder() is None            # the first model: nothing to switch
    return sv


def boxes(sv):
    return {r["path"]: dict(r) for r in sv.reader().execute(
        "SELECT p.path, d.det_id, d.label, d.label_prob, d.label_source, length(e.vec) AS n FROM detections d "
        "JOIN photos p USING (photo_id) LEFT JOIN embeddings e USING (det_id) WHERE d.cat = 'animal'")}


def det(sv, name):
    return boxes(sv)[f"cam/{name}.jpg"]["det_id"]


def switch_to_new(sv):
    sv.classifier = classifier(sv.settings, "bioclip2")
    return sv.ensure_embedder()


def test_the_old_model_is_sure_of_some_and_unsure_of_others(svc):
    b = boxes(svc)
    assert {b[f"cam/s{i:02d}.jpg"]["label"] for i in range(6)} == {"doe"}
    assert all(b[f"cam/s{i:02d}.jpg"]["label_prob"] > 0.9 for i in range(6))
    assert {b[f"cam/u{i:02d}.jpg"]["label"] for i in range(6)} == {"raccoon"}
    assert all(b[f"cam/u{i:02d}.jpg"]["label_prob"] < 0.6 for i in range(6))
    assert {x["n"] for x in b.values()} == {6}                 # 3 float16 values
    assert switch.stored(svc.reader()) == "bioclip"


def test_threshold_count_before_starting(svc):
    con = svc.reader()
    c = recheck.counts(con, 0.6, fresh=True)            # what a switch now would read
    assert (c["boxes"], c["photos"], c["owner"], c["below"]) == (6, 6, 0, 0.6) and c["minutes"] >= 0
    assert recheck.counts(con, 0.3, fresh=True)["boxes"] == 0
    assert recheck.counts(con, 1.0, fresh=True)["boxes"] == 12            # every photo
    teach.add_label(con, det(svc, "s00"), "doe", svc.settings.zone)
    c = recheck.counts(con, 0.3, fresh=True)
    assert c["owner"] == 1 and c["boxes"] == 1          # the owner's are always read again
    assert recheck.counts(con, 0.6)["boxes"] == 0        # not now: every box has this model's embedding
    # after the switch, the same numbers, and the route says so before a change of the threshold
    switch_to_new(svc)
    assert recheck.counts(con, 0.6, switch.cutoff(con))["boxes"] == 7


def test_switch_keeps_vectors_apart_and_checks_only_the_unsure(svc):
    con = svc.reader()
    res = switch_to_new(svc)
    assert res["from"] == "bioclip" and res["to"] == "bioclip2" and res["boxes"] == 6
    assert con.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM embeddings_stash WHERE model = 'bioclip'").fetchone()[0] == 12
    job = recheck.state(con)
    assert job["embed"] and job["phase"] == "owner" and job["total"] == 6
    assert switch.notice(con)["name"] == "BioCLIP 2"
    svc.recheck_now()
    assert recheck.state(con) is None
    b = boxes(svc)
    for i in range(6):
        s, u = b[f"cam/s{i:02d}.jpg"], b[f"cam/u{i:02d}.jpg"]
        assert s["label"] == "doe" and s["n"] is None              # it was sure: kept, not read again
        assert u["label"] == "doe" and u["n"] == 12                # unsure: read with the new model, now a doe
    hist = con.execute("SELECT job, old_label, new_label FROM label_history WHERE job LIKE 'recheck:%'").fetchall()
    assert len(hist) == 6 and {(h["old_label"], h["new_label"]) for h in hist} == {("raccoon", "doe")}
    # the sightings follow
    assert dict(con.execute("SELECT label, sum(count) FROM sightings GROUP BY label").fetchall()) == {"doe": 12}
    # the backfill leaves the sure ones from before the switch alone
    assert teach.missing_count(con, svc.settings) == 0


def test_owner_labels_survive_the_recheck_and_are_trained_again(svc):
    con, s = svc.reader(), svc.settings
    # the owner says two unsure ones are raccoons after all, and labels 3 does: enough of two kinds to train
    for name in ("u00", "u01", "u02"):
        teach.add_label(con, det(svc, name), "raccoon", s.zone)
    for name in ("s00", "s01", "s02"):
        teach.add_label(con, det(svc, name), "doe", s.zone)
    teach.train(con, svc.classifier, s)
    assert (Path(s.data_dir) / training.TRAINED_FILE).exists()
    switch_to_new(svc)
    # the old model's correction is put aside (512-value heads can't take 768-value embeddings)
    assert (Path(s.data_dir) / "trained_classifier.bioclip.json").exists()
    assert not (Path(s.data_dir) / training.TRAINED_FILE).exists()
    assert con.execute("SELECT count(*) FROM user_labels WHERE length(vec) > 0").fetchone()[0] == 0
    svc.recheck_now()
    b = boxes(svc)
    for name in ("u00", "u01", "u02"):
        x = b[f"cam/{name}.jpg"]
        assert x["label"] == "raccoon" and x["label_source"] == "user" and x["n"] == 12   # never changed
    # what the owner taught, trained again on the new embeddings, automatically, with the new model's C
    info = json.loads((Path(s.data_dir) / training.TRAINED_FILE).read_text())
    assert info["embedder"] == "bioclip2" and info["C"] == 16.0 and len(info["coef_delta"][0]) == 6
    assert svc.classifier.kind.endswith("+trained")
    assert con.execute("SELECT count(*) FROM user_labels WHERE length(vec) = 12").fetchone()[0] == 6
    # the other unsure ones follow what the owner taught (trained again before they were read): raccoons, so the
    # run changed nothing, and nothing is in its history
    b = boxes(svc)
    assert {b[f"cam/u{i:02d}.jpg"]["label"] for i in range(3, 6)} == {"raccoon"}
    assert {b[f"cam/u{i:02d}.jpg"]["label_source"] for i in range(3, 6)} == {"model"}


def test_undo_puts_the_run_back_and_leaves_the_owner(svc):
    con, s = svc.reader(), svc.settings
    teach.add_label(con, det(svc, "s00"), "none", s.zone)             # one fix only: no training
    switch_to_new(svc)
    svc.recheck_now()
    b = boxes(svc)
    assert b["cam/s00.jpg"]["label"] == "none" and b["cam/s00.jpg"]["n"] == 12     # read again, never changed
    assert {b[f"cam/u{i:02d}.jpg"]["label"] for i in range(6)} == {"doe"}
    run = recheck.last_jobs(con)[0]
    assert run["boxes"] == 6 and not run["undone"]
    ch = recheck.changes(con, run["job"])
    assert ch["total"] == 6 and all(x["old"] == "raccoon" and x["new"] == "doe" and not x["owner"] for x in ch["items"])
    assert labelhist.undo_job(con, run["job"], s.zone)
    b = boxes(svc)
    assert {b[f"cam/u{i:02d}.jpg"]["label"] for i in range(6)} == {"raccoon"}
    assert b["cam/s00.jpg"]["label"] == "none" and b["cam/s00.jpg"]["label_source"] == "user"
    assert recheck.last_jobs(con)[0]["undone"]


def test_pause_and_resume_carry_on_where_it_stopped(svc, settings, source):
    con = svc.reader()
    switch_to_new(svc)
    svc.recheck_now(max_steps=2)                       # the owner phase (none), then 10 photos at most
    job = recheck.state(con)
    assert job["phase"] == "below" and 0 < job["done"] <= job["total"]
    svc.recheck_pause(True)
    done = recheck.state(con)["done"]
    assert recheck.state(con)["paused"]
    svc.recheck_now()
    assert recheck.state(con)["done"] == done           # paused: nothing moves
    # a restart: a new service on the same database still has the job, paused, where it was
    sv2 = Service(settings, detector=OneBox(), classifier=svc.classifier, source=source)
    assert recheck.state(sv2.reader())["paused"] and recheck.state(sv2.reader())["done"] == done
    sv2.recheck_pause(False)
    sv2.recheck_now()
    assert recheck.state(sv2.reader()) is None
    assert {boxes(sv2)[f"cam/u{i:02d}.jpg"]["label"] for i in range(6)} == {"doe"}


def test_batches_are_small_and_resumable(svc):
    con = svc.reader()
    switch_to_new(svc)
    svc.recheck_now(max_steps=1)                       # owner phase: ends at once
    job = recheck.step(con, svc.classifier, svc.settings, source=svc.storages, batch_photos=2)
    assert job["done"] == 2 and job["after"] > 0
    assert recheck.state(con)["done"] == 2              # saved: a restart goes on from here


def test_switching_back_takes_the_old_vectors_back(svc):
    con = svc.reader()
    switch_to_new(svc)
    svc.recheck_now()
    svc.classifier = classifier(svc.settings, "bioclip")
    res = svc.ensure_embedder()
    assert res["from"] == "bioclip2" and res["to"] == "bioclip"
    assert {r[0] for r in con.execute("SELECT length(vec) FROM embeddings")} == {6}
    assert con.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 12
    assert con.execute("SELECT count(*) FROM embeddings_stash WHERE model = 'bioclip2'").fetchone()[0] == 6


def test_a_correction_during_the_embed_recheck_waits_for_it(svc):
    con = svc.reader()
    switch_to_new(svc)
    j = recheck.request(con, recheck.EVERY, "Checking your photos again with what you taught it", svc.settings.zone)
    assert j["embed"] and j["then_every"] == recheck.EVERY      # the photo re-read goes on first
    svc.recheck_now()
    assert recheck.state(con) is None


def test_routes_progress_pause_estimate_changes_undo_and_share_keys(svc):
    c = TestClient(create_app(svc))
    switch_to_new(svc)
    d = c.get("/api/v1/recheck", headers=A).json()
    assert d["job"]["embed"] and d["job"]["total"] == 6 and d["notice"]["name"] == "BioCLIP 2"
    assert d["model"] == {"id": "bioclip2", "name": "BioCLIP 2"} and d["below"] == 0.6
    assert c.get("/api/v1/recheck/estimate?below=1.0", headers=A).json()["boxes"] == 12
    assert c.post("/api/v1/recheck/pause", headers=A).json()["job"]["paused"]
    assert not c.post("/api/v1/recheck/resume", headers=A).json()["job"]["paused"]
    svc.recheck_now()
    d = c.get("/api/v1/recheck", headers=A).json()
    assert d["job"] is None and d["runs"][0]["boxes"] == 6
    ch = c.get("/api/v1/recheck/changes", params={"job": d["runs"][0]["job"]}, headers=A).json()
    assert ch["total"] == 6 and {(x["old"], x["new"]) for x in ch["items"]} == {("raccoon", "doe")}
    u = c.post("/api/v1/recheck/undo", headers=A, json={"job": d["runs"][0]["job"]}).json()
    assert u["photos"] == 6 and u["runs"][0]["undone"]
    assert c.post("/api/v1/recheck/undo", headers=A, json={"job": "recheck:1"}).status_code == 404
    assert c.post("/api/v1/recheck/notice/dismiss", headers=A).json()["notice"] is None
    # the threshold is a setting; changing it during a check goes on with the new one
    assert c.put("/web/api/admin/settings", headers=A, json={"recheck_below": 0.9}).status_code == 200
    assert svc.settings.recheck_below == 0.9
    k = c.post("/api/v1/share-keys", headers=A, json={"label": "buddy", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    for method, path, body in [("get", "/api/v1/recheck", None), ("get", "/api/v1/recheck/estimate?below=0.6", None),
                               ("post", "/api/v1/recheck/pause", {}), ("post", "/api/v1/recheck/resume", {}),
                               ("get", "/api/v1/recheck/changes?job=recheck:1", None),
                               ("post", "/api/v1/recheck/undo", {"job": "recheck:1"}),
                               ("post", "/api/v1/recheck/notice/dismiss", {})]:
        kw = {"json": body} if body is not None else {}
        assert getattr(c, method)(path, headers=h, **kw).status_code == 403, path
        assert getattr(c, method)(path, **kw).status_code == 401, path


def test_merged_vectors_of_another_model_are_kept_apart(svc):
    con = svc.reader()
    assert switch.model_of_len(6) == "bioclip" and switch.model_of_len(12) == "bioclip2"
    assert switch.model_of_len(7) is None


def test_schema_17_marks_stored_vectors_as_bioclip(tmp_path):
    import sqlite3
    from chforecast import db
    con = sqlite3.connect(tmp_path / "f.db")
    con.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    con.execute("CREATE TABLE embeddings (det_id INTEGER PRIMARY KEY, vec BLOB NOT NULL)")
    db._migrate_16_to_17(con)
    assert con.execute("SELECT count(*) FROM meta").fetchone()[0] == 0     # nothing stored: nothing to say
    con.execute("INSERT INTO embeddings VALUES (1, ?)", (b"\0" * 1024,))
    db._migrate_16_to_17(con)
    db._migrate_16_to_17(con)                                               # safe to run again
    assert con.execute("SELECT value FROM meta WHERE key = 'embedder'").fetchone()[0] == "bioclip"
    con.close()
    c2 = db.init(tmp_path / "g.db")
    assert db.get_meta(c2, "schema_version") == str(db.SCHEMA_VERSION) == "17"
    assert {"embeddings_stash", "label_vec_stash"} <= {r[0] for r in c2.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_the_best_installed_embedder_is_used(tmp_path):
    assert models.embedder_path(tmp_path) is None
    (tmp_path / "embedder.onnx").write_bytes(b"x")
    assert models.embedder_path(tmp_path)[0] == "bioclip"
    (tmp_path / "embedder-bioclip2.onnx").write_bytes(b"x")
    assert models.embedder_path(tmp_path)[0] == "bioclip2"
    assert models.train_c("bioclip2") == 16.0 and models.train_c("bioclip") == 4.0


def test_shipped_bioclip2_starter():
    classes, W, b = models.read_head(models.STARTER2)
    assert W.shape == (len(classes), 768) and {"deer", "buck", "doe", "raccoon", "none"} <= set(classes)
    meta = json.loads(models.STARTER2.read_text())
    assert meta["embedder"] == "bioclip2" and "BioCLIP 2" in meta["source"] and "MIT" in meta["license"]
    assert "no photos and no labels" in meta["source"]


INT8 = Path(__import__("os").environ.get("CHF_TEST_MODELS", "/data/models")) / "embedder-bioclip2.onnx"


@pytest.mark.skipif(not INT8.exists(), reason="BioCLIP 2 weights not here (set CHF_TEST_MODELS)")
def test_the_int8_bioclip2_model_loads_on_cpu():
    from PIL import Image
    c = Classifier(INT8, head=models.read_head(models.STARTER2), kind="starter")
    assert c.embedder_id == "bioclip2"
    meta = c.sess.get_modelmeta().custom_metadata_map
    assert meta["chf.precision"] == "int8" and meta["chf.dim"] == "768"
    V = c.embed_many([Image.new("RGB", (300, 200), (90, 120, 60)), Image.new("RGB", (64, 64), (30, 30, 30))])
    assert V.shape == (2, 768) and np.allclose(np.linalg.norm(V, axis=1), 1, atol=1e-3)
    assert np.allclose(V[0], c.embed(Image.new("RGB", (300, 200), (90, 120, 60))), atol=1e-3)
