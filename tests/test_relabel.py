"""Which species head made each label: labels from another model (a restored or merged database) are never
overwritten by this server's guess, the Detection models notice and its "Relabel with this server's model" button,
a head change (a classifier.json dropped in, uploaded, or found at start) relabels, and the upload's checks.
Made-up 3-value heads and color "embeddings" only (tests/test_teach.py)."""
import json
import shutil
import subprocess
from datetime import datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import db, models, teach
from chforecast.api import create_app
from chforecast.models import Classifier
from chforecast.service import Service
from tests.test_teach import BASE_W, BLUE, CLASSES, GREEN, RED, ColorSession, OneBox, labels, unit  # noqa: F401
from tests.test_teach import clf, svc  # noqa: F401  (fixtures)
from tests.oldschema import drop_columns

A = {"X-API-Token": "test-token"}
# a weaker "starter": agrees that red and green are does, calls blue a skunk
SKUNK = (["doe", "none", "skunk"], np.stack([unit(RED) * 4 + unit(GREEN) * 4, -unit(BLUE) * 3, unit(BLUE) * 8]),
         np.zeros(3, np.float32))
# another own model: red is a buck
HEAD2 = {"classes": CLASSES, "coef": np.stack([unit(RED) * 8, unit(GREEN) * 8, -unit(BLUE) * 3,
                                               unit(BLUE) * 8]).tolist(), "intercept": [0, 0, 0, 0]}


def service_with(settings, source, head, kind="starter"):
    return Service(settings, detector=OneBox(), classifier=Classifier(None, session=ColorSession(), head=head,
                                                                      kind=kind), source=source)


def restore_legacy(sv, keep_embeddings=False, head=None):
    """The database as an old backup restored it: labels from the owner's own model, no embeddings (schema 2), no
    label_head (or another server's)."""
    con = sv.reader()
    with con:
        if not keep_embeddings:
            con.execute("DELETE FROM embeddings")
        con.execute("UPDATE detections SET label_head = ?", (head,))
        con.execute("DELETE FROM meta WHERE key = ?", (teach.LABELS_META,))


def other(sv):
    return teach.foreign_counts(sv.reader(), teach.known_heads(sv.settings))


def test_new_photos_record_the_head_that_labeled_them(svc):
    heads = {r[0] for r in svc.reader().execute("SELECT label_head FROM detections")}
    assert heads == {svc.classifier.fingerprint}
    assert svc.classifier.fingerprint in teach.known_heads(svc.settings)
    assert other(svc) == {"boxes": 0, "photos": 0}


def test_restored_legacy_db_keeps_its_labels_with_the_starter_and_shows_the_notice(svc, settings, source):
    restore_legacy(svc)
    sv = service_with(settings, source, SKUNK)
    sv.check_species_mask(sv.reader())
    sv.work_once()                                              # the backfill embeds the old boxes
    con = sv.reader()
    assert con.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 25
    assert labels(sv) == {"doe": 24, "raccoon": 1}              # not "skunk"
    assert con.execute("SELECT count(*) FROM detections WHERE label = 'skunk'").fetchone()[0] == 0
    # where the starter agrees, the box takes it on; the raccoon stays "labels from another model"
    assert other(sv) == {"boxes": 1, "photos": 1}
    st = TestClient(create_app(sv)).get("/web/api/admin/models", headers=A).json()["labels"]
    assert st["other_model"] == {"boxes": 1, "photos": 1} and st["classified"] and not st["relabel_chosen"]
    assert st["head"] == "starter" and st["own_model"]          # the old classifier.json is still in models/
    # a head change later still doesn't overwrite it
    sv.classifier.set_species_off(["none"])
    assert sv.check_species_mask(con)
    sv.work_once()
    assert labels(sv) == {"doe": 24, "raccoon": 1} and other(sv)["boxes"] == 1


def test_another_servers_labels_with_embeddings_are_kept_by_the_relabel(svc, settings, source):
    restore_legacy(svc, keep_embeddings=True, head="0123456789abcdef")
    sv = service_with(settings, source, SKUNK)
    assert sv.check_species_mask(sv.reader()) and sv.reclassify_pending
    sv.work_once()
    assert labels(sv) == {"doe": 24, "raccoon": 1}
    assert sv.last_reclassify["kept"] == 1 and other(sv)["boxes"] == 1
    assert not sv.check_species_mask(sv.reader())               # not again on every start


def test_relabel_button_relabels_other_models_labels_with_this_servers(svc, settings, source):
    restore_legacy(svc)
    sv = service_with(settings, source, SKUNK)
    sv.work_once()
    c = TestClient(create_app(sv))
    st = c.post("/web/api/admin/models/relabel", headers=A).json()["labels"]
    assert st["relabel_pending"] and st["relabel_chosen"]
    sv.work_once()
    assert labels(sv) == {"doe": 24, "skunk": 1}
    assert other(sv) == {"boxes": 0, "photos": 0}
    # labels from another model found later (not embedded yet) follow the choice too
    con = sv.reader()
    with con:
        con.execute("DELETE FROM embeddings")
        con.execute("UPDATE detections SET label = 'raccoon', label_head = NULL WHERE label = 'skunk'")
    sv.work_once()
    assert labels(sv) == {"doe": 24, "skunk": 1}


def test_relabel_needs_the_embedder(service):
    r = TestClient(create_app(service)).post("/web/api/admin/models/relabel", headers=A)
    assert r.status_code == 409


def test_a_head_change_at_start_relabels(svc, settings, source):
    assert labels(svc) == {"doe": 24, "raccoon": 1}
    (settings.models_dir / "classifier.json").write_text(json.dumps(HEAD2))
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    sv = Service(settings, detector=OneBox(), classifier=Classifier(None, session=ColorSession(), head=head,
                                                                    kind=kind), source=source)
    assert sv.check_species_mask(sv.reader()) and sv.reclassify_pending
    sv.work_once()
    assert labels(sv) == {"buck": 12, "doe": 12, "raccoon": 1}
    assert not sv.check_species_mask(sv.reader())


def test_a_classifier_json_dropped_in_relabels_without_a_restart(settings, source, monkeypatch):
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "classifier.json").write_text(json.dumps(
        {"classes": CLASSES, "coef": BASE_W.tolist(), "intercept": [0, 0, 0, 0]}))

    def fake_load(models_dir, data_dir=None, species_off=()):
        head, kind = models.head_for(models_dir, data_dir)
        c = Classifier(None, session=ColorSession(), head=head, kind=kind)
        c.set_species_off(species_off)
        return OneBox(), c

    monkeypatch.setattr(models, "load", fake_load)
    t = datetime(2026, 11, 1, 6, 0)
    for i in range(12):
        source.add(f"cam/r{i:02d}.jpg", t + timedelta(hours=2 * i), color=RED)
        source.add(f"cam/g{i:02d}.jpg", t + timedelta(hours=2 * i, minutes=40), color=GREEN)
    source.add("cam/b00.jpg", t + timedelta(days=3), color=BLUE)
    sv = Service(settings, source=source)                       # no models given: it loads (and watches) its own
    sv.poll_once()
    sv.work_once()
    assert sv._own_models and labels(sv) == {"doe": 24, "raccoon": 1}
    (settings.models_dir / "classifier.json").write_text(json.dumps(HEAD2) + "\n")
    sv.work_once()                                              # finds the new file, relabels
    assert sv.classifier.kind == "custom"
    assert labels(sv) == {"buck": 12, "doe": 12, "raccoon": 1}


def test_upload_installs_keeps_a_backup_and_relabels(svc, settings):
    c = TestClient(create_app(svc))
    old = (settings.models_dir / "classifier.json").read_text()
    jobs = []
    begin = svc.jobs.begin
    svc.jobs.begin = lambda kind, label, total=None, **kw: jobs.append((kind, label, total)) or begin(
        kind, label, total, **kw)
    r = c.post("/web/api/admin/models/classifier", headers=A, content=json.dumps(HEAD2))
    assert r.status_code == 200, r.text
    st = r.json()["labels"]
    assert st["own_model"] and st["own_model_backup"] and st["relabel_pending"]
    assert (settings.models_dir / "classifier.json.bak").read_text() == old
    assert json.loads((settings.models_dir / "classifier.json").read_text()) == HEAD2
    svc.work_once()
    assert labels(svc) == {"buck": 12, "doe": 12, "raccoon": 1}
    assert ("relabel", "Updating animal labels", 25) in jobs and svc.jobs.list() == []


@pytest.mark.parametrize("body, code, words", [
    (b"not json {", 400, "isn't JSON"),
    (json.dumps({"classes": ["doe", "buck"], "coef": [[1, 2, 3]] * 2}), 400, "intercept"),
    (json.dumps({"classes": ["doe", "buck"], "coef": [[1, 2, 3, 4]] * 2, "intercept": [0, 0]}), 400, "embedder"),
    (json.dumps({"classes": ["doe", "Bad Name!"], "coef": [[1, 2, 3]] * 2, "intercept": [0, 0]}), 400, "lowercase"),
    (json.dumps({"classes": ["doe", "doe"], "coef": [[1, 2, 3]] * 2, "intercept": [0, 0]}), 400, "twice"),
    (json.dumps({"classes": ["doe"], "coef": [[1, 2, 3]], "intercept": [0]}), 400, "2 to"),
    (json.dumps({"classes": ["doe", "buck"], "coef": [[1, 2, 3], [1, 2]], "intercept": [0, 0]}), 400, "numbers"),
    ('{"classes": ["doe", "buck"], "coef": [[1, 2, NaN], [1, 2, 3]], "intercept": [0, 0]}', 400, "finite"),
    (b"", 400, "choose"),
])
def test_upload_validation(svc, settings, body, code, words):
    old = (settings.models_dir / "classifier.json").read_text()
    r = TestClient(create_app(svc)).post("/web/api/admin/models/classifier", headers=A, content=body)
    assert r.status_code == code and words in r.json()["detail"], r.text
    assert (settings.models_dir / "classifier.json").read_text() == old
    assert not (settings.models_dir / "classifier.json.bak").exists() and not svc.reclassify_pending


def test_upload_too_big_and_contents_never_echoed_or_logged(svc, settings, monkeypatch, caplog):
    c = TestClient(create_app(svc))
    secret = "zzprivatezz"
    bad = json.dumps({"classes": ["doe", secret], "coef": [[1, 2, 3, 4]] * 2, "intercept": [0, 0]})
    r = c.post("/web/api/admin/models/classifier", headers=A, content=bad)
    assert r.status_code == 400 and secret not in r.text
    monkeypatch.setattr(models, "MAX_HEAD_BYTES", 100)
    r = c.post("/web/api/admin/models/classifier", headers=A, content=json.dumps(HEAD2))
    assert r.status_code == 413 and "too large" in r.json()["detail"]
    monkeypatch.setattr(models, "MAX_HEAD_BYTES", 8 * 1024 * 1024)
    with caplog.at_level("DEBUG"):
        assert c.post("/web/api/admin/models/classifier", headers=A, content=json.dumps(
            {**HEAD2, "classes": ["buck", "doe", "none", secret]})).status_code == 200
    assert secret not in caplog.text


@pytest.fixture
def client(svc):  # noqa: F811
    return TestClient(create_app(svc))


def test_share_keys_get_403_on_the_model_routes(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    for path in ("/web/api/admin/models/classifier", "/web/api/admin/models/relabel"):
        assert client.post(path, headers=h, content=json.dumps(HEAD2)).status_code == 403, path
        assert client.post(path, content=json.dumps(HEAD2)).status_code == 401, path
    assert client.get("/web/api/admin/models", headers=h).status_code == 403


# --------------------------------------------------------------------------- upgrades and restores
def _as_schema_6(con):
    with con:
        drop_columns(con, "detections", "label_head")
        con.execute("UPDATE meta SET value = '6' WHERE key = 'schema_version'")
        con.execute("DELETE FROM meta WHERE key = ?", (teach.LABELS_META,))


def test_upgrade_in_place_takes_its_own_labels_as_its_own(svc, settings, source):
    con = svc.reader()
    first = con.execute("SELECT det_id FROM detections ORDER BY det_id LIMIT 1").fetchone()[0]
    with con:
        con.execute("DELETE FROM embeddings WHERE det_id = ?", (first,))
    _as_schema_6(con)
    (settings.data_dir / teach.KNOWN_FILE).unlink()             # a server from before label_head
    c2 = db.init(settings.db_path)
    marks = dict(c2.execute("SELECT det_id, label_head FROM detections"))
    assert marks[first] is None and set(marks.values()) == {None, db.PRE7}
    c2.close()
    (settings.models_dir / "classifier.json").write_text(json.dumps(HEAD2))
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    sv = service_with(settings, source, head, kind)
    assert db.PRE7 in teach.known_heads(settings)
    assert sv.check_species_mask(sv.reader())
    sv.work_once()
    assert labels(sv)["buck"] >= 11                             # its own labels follow the new head


def test_a_restored_schema_6_db_is_another_models(svc, settings, source):
    _as_schema_6(svc.reader())
    db.init(settings.db_path).close()
    sv = service_with(settings, source, SKUNK)                  # this server has run before: KNOWN_FILE is there
    assert db.PRE7 not in teach.known_heads(settings)
    sv.check_species_mask(sv.reader())
    sv.work_once()
    assert labels(sv) == {"doe": 24, "raccoon": 1} and other(sv)["boxes"] == 1


# --------------------------------------------------------------------------- the web page's notice
@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_notice_and_install_button_render():
    from chforecast.web import WEB_DIR
    js = ("globalThis.window = globalThis; globalThis.document = {}; require(%s); const M = window.chfModels;"
          "console.log(JSON.stringify([M.speciesModel({classified: true, head: 'starter', own_model: false,"
          " other_model: {photos: 1234, boxes: 2000}}), M.speciesModel({classified: true, head: 'custom+trained',"
          " own_model: true, other_model: {photos: 3}, relabel_chosen: true, relabel_pending: true})]))"
          % json.dumps(str(WEB_DIR / "models.js")))
    a, b = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert "1,234 photos were labeled by a different species model than this server has" in a
    assert 'data-m="relabel"' in a and "Install your own species model" in a
    # a real button opens the file picker (hidden input), never a label or text that secretly does
    assert '<button class="btn" type="button" data-for="headfile"' in a and ">Upload classifier.json…</button>" in a
    assert 'id="headfile"' in a and ' hidden tabindex="-1"' in a and '<label class="btn"' not in a
    assert "built-in species list" in a
    assert 'data-m="relabel"' not in b and "your own (classifier.json)" in b and "Updating animal labels" in b



@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_card_names_the_model_in_use_not_the_file():
    # a classifier.json in the models folder that the server isn't using (it couldn't be loaded): the card says the
    # built-in list labels new photos, never "your own"
    from chforecast.web import WEB_DIR
    js = ("globalThis.window = globalThis; globalThis.document = {}; require(%s); const M = window.chfModels;"
          "console.log(JSON.stringify([M.speciesModel({classified: true, head: 'starter', own_model: true,"
          " own_model_error: 'bad <json>', other_model: {}}), M.speciesModel({classified: true, head: 'custom',"
          " own_model: true, other_model: {}})]))" % json.dumps(str(WEB_DIR / "models.js")))
    a, b = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert "your own (classifier.json)" not in a and "built-in species list" in a
    assert "isn’t using it" in a and "bad &lt;json&gt;" in a
    assert "your own (classifier.json)" in b and "isn’t using it" not in b


def test_a_classifier_json_that_cant_be_loaded_is_reported(settings, source, monkeypatch):
    def fake_load(models_dir, data_dir=None, species_off=()):
        head, kind = models.head_for(models_dir, data_dir)
        return OneBox(), Classifier(None, session=ColorSession(), head=head, kind=kind)

    monkeypatch.setattr(models, "STARTER", settings.data_dir / "starter.json")
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "starter.json").write_text(json.dumps(
        {"classes": SKUNK[0], "coef": SKUNK[1].tolist(), "intercept": SKUNK[2].tolist()}))
    monkeypatch.setattr(models, "load", fake_load)
    sv = Service(settings, source=source)
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "classifier.json").write_text('{"classes": ["doe"]}')     # copied in by hand, broken
    sv.work_once()
    st = sv.labels_status()
    assert st["head"] == "starter" and st["own_model"] and "coef" in st["own_model_error"]
    (settings.models_dir / "classifier.json").write_text(json.dumps(HEAD2))
    sv.work_once()
    st = sv.labels_status()
    assert st["head"] == "custom" and st["own_model_error"] is None


def test_a_new_photo_after_an_upload_is_labeled_by_the_uploaded_model(settings, source, monkeypatch):
    # the server on the starter (no classifier.json), loading and watching its own models, as in production. The
    # owner uploads a classifier.json; a photo that comes in afterward, no restart, is labeled by it, and so is
    # one that comes in while the relabel is still to run.
    def fake_load(models_dir, data_dir=None, species_off=()):
        head, kind = models.head_for(models_dir, data_dir)
        c = Classifier(None, session=ColorSession(), head=head, kind=kind)
        c.set_species_off(species_off)
        return OneBox(), c

    monkeypatch.setattr(models, "STARTER", settings.data_dir / "starter.json")
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    (settings.data_dir / "starter.json").write_text(json.dumps(
        {"classes": SKUNK[0], "coef": SKUNK[1].tolist(), "intercept": SKUNK[2].tolist()}))
    monkeypatch.setattr(models, "load", fake_load)
    t = datetime(2026, 11, 1, 6, 0)
    source.add("cam/b00.jpg", t, color=BLUE)
    sv = Service(settings, source=source)
    sv.poll_once()
    sv.work_once()
    assert sv._own_models and sv.classifier.kind == "starter" and labels(sv) == {"skunk": 1}
    starter = sv.classifier.fingerprint
    c = TestClient(create_app(sv))
    assert c.post("/web/api/admin/models/classifier", headers=A, content=json.dumps(HEAD2)).status_code == 200
    source.add("cam/b01.jpg", t + timedelta(days=1), color=BLUE)       # before the worker's next pass
    sv.poll_once()
    sv.work_once()
    source.add("cam/b02.jpg", t + timedelta(days=2), color=BLUE)       # after it
    sv.poll_once()
    sv.work_once()
    assert sv.classifier.kind == "custom" and sv.classifier.fingerprint != starter
    rows = sv.reader().execute("SELECT p.path, d.label, d.label_head FROM detections d JOIN photos p "
                               "USING (photo_id) ORDER BY p.path").fetchall()
    assert [(r[0], r[1]) for r in rows] == [("cam/b00.jpg", "raccoon"), ("cam/b01.jpg", "raccoon"),
                                            ("cam/b02.jpg", "raccoon")]
    assert {r[2] for r in rows} == {sv.classifier.fingerprint}
    assert labels(sv) == {"raccoon": 3}
