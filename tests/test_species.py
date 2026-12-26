"""Species that don't live where the cameras are (SPECIES_OFF): masked out of every kind of species head, deer and
"not an animal" always on, the stored boxes relabeled and recounted when the choice changes, saved like any other
web-app setting (over .env), and offered in the setup wizard, Settings and the Teach page."""
import json
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from chforecast import models, service as service_mod, settings_store, species, training
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.models import Classifier
from chforecast.service import Service
from tests.test_teach import BLUE, CLASSES, ColorSession, labels, unit  # noqa: F401  (fixtures below reuse them)
from tests.test_teach import clf, svc  # noqa: F401

A = {"X-API-Token": "test-token"}
WEBAPP = Path(models.__file__).parent / "webapp"


def classifier(head, kind="custom"):
    return Classifier(None, session=ColorSession(), head=head, kind=kind)


def masked_top(c, v, off):
    before = c.classify_vec(v)
    c.set_species_off(off)
    after = c.classify_vec(v)
    P = training.predict(v[None], c.head())[0]
    return before, after, P


# --------------------------------------------------------------------------- masking, in all three head types
def test_starter_head_never_picks_a_species_turned_off():
    head = models.read_head(models.STARTER)
    classes, W, _ = head
    v = W[classes.index("bear")] / np.linalg.norm(W[classes.index("bear")])
    c = classifier(head, "starter")
    before, after, P = masked_top(c, v, ["bear", "elk"])
    assert before[0] == "bear"
    assert after[0] != "bear" and after[3] not in ("bear", "elk")
    assert P[classes.index("bear")] == 0 and P[classes.index("elk")] == 0 and abs(P.sum() - 1) < 1e-6
    assert after[0] == before[3] or before[3] == "elk"        # the runner-up takes over
    c.set_species_off([])
    assert c.classify_vec(v)[0] == "bear"                     # and back


def test_own_classifier_json_is_masked(settings):
    settings.models_dir.mkdir(parents=True)
    W = np.stack([unit(BLUE) * 0, unit(BLUE) * 1, -unit(BLUE) * 3, unit(BLUE) * 8])
    (settings.models_dir / "classifier.json").write_text(json.dumps(
        {"classes": CLASSES, "coef": W.tolist(), "intercept": [0, 0, 0, 0]}))
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    assert kind == "custom"
    before, after, P = masked_top(classifier(head), unit(BLUE), ["raccoon"])
    assert before[0] == "raccoon" and after[0] == "doe" and P[3] == 0


def test_trained_correction_head_is_masked_and_keeps_the_mask_when_swapped(settings):
    settings.models_dir.mkdir(parents=True)
    W = np.zeros((4, 3))
    (settings.models_dir / "classifier.json").write_text(json.dumps(
        {"classes": CLASSES, "coef": W.tolist(), "intercept": [0, 0, 0, 0]}))
    base, _ = models.base_head(settings.models_dir)
    dW = np.zeros((4, 3))
    db = np.array([0, 1, 0, 5.0])                              # the correction makes everything a raccoon
    training.save(settings.data_dir / training.TRAINED_FILE, base, dW, db, {})
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    assert kind == "custom+trained"
    c = classifier(head, kind)
    before, after, P = masked_top(c, unit(BLUE), ["raccoon"])
    assert before[0] == "raccoon" and after[0] == "doe" and P[3] == 0
    c.set_head(*head, kind=kind)                                # training or revert swaps the head: mask stays
    assert c.classify_vec(unit(BLUE))[0] == "doe" and c.species_off == ["raccoon"]
    assert c.raw_head()[2][3] == 5.0                            # the unmasked head is kept for training


def test_deer_and_none_cannot_be_turned_off():
    assert models.clean_species_off(["deer", "buck", "doe", "fawn", "none", "animal", "other", "Bear", " elk "]) \
        == ["bear", "elk"]
    assert models.clean_species_off("bear, deer,,skunk") == ["bear", "skunk"]
    head = (["deer", "none", "bear"], np.eye(3, dtype=np.float32), np.zeros(3, np.float32))
    assert models.mask_head(head, ["deer", "none"]) is head
    c = classifier(head)
    c.set_species_off(["deer", "bear"])
    assert c.species_off == ["bear"] and c.classify_vec(np.array([1.0, 0, 0]))[0] == "deer"
    assert c.classify_vec(np.array([0, 0, 1.0]))[0] in ("deer", "none")


# --------------------------------------------------------------------------- relabel on change
def test_changing_species_relabels_stored_boxes_and_recounts_only_changed_photos(svc):
    client = TestClient(create_app(svc))
    assert labels(svc) == {"doe": 24, "raccoon": 1}
    r = client.put("/web/api/admin/settings", headers=A, json={"species_off": ["raccoon"]})
    assert r.status_code == 200, r.text
    assert svc.reclassify_pending and svc.classifier.species_off == ["raccoon"]
    svc.work_once()                                             # relabel + recount on the worker thread
    assert labels(svc) == {"doe": 24, "buck": 1}                # the blue box goes to its runner-up
    # every box's probabilities move a little (the softmax loses a class), only the blue one changes its label
    assert svc.last_reclassify["boxes"] == 25 and svc.last_reclassify["photos_recounted"] >= 1
    con = svc.reader()
    assert con.execute("SELECT count(*) FROM detections WHERE label = 'raccoon'").fetchone()[0] == 0
    # the labels changed: the forecast's self-check runs on them again (it had scored the old ones)
    assert svc._selfcheck_wanted.is_set()
    assert json.loads(con.execute("SELECT value FROM meta WHERE key = ?",
                                  (service_mod.SPECIES_META,)).fetchone()[0]) == ["raccoon"]
    # a box without a stored embedding is classified with the mask by the backfill
    con.execute("DELETE FROM embeddings WHERE det_id = (SELECT det_id FROM detections ORDER BY det_id DESC LIMIT 1)")
    con.commit()
    svc.work_once()
    assert "raccoon" not in labels(svc)
    assert con.execute("SELECT count(*) FROM embeddings").fetchone()[0] == 25
    # and back on
    client.put("/web/api/admin/settings", headers=A, json={"species_off": []})
    svc.work_once()
    assert labels(svc) == {"doe": 24, "raccoon": 1}


def test_species_off_changed_while_stopped_relabels_on_start(svc, settings, source, clf):  # noqa: F811
    assert not svc.check_species_mask(svc.reader())             # nothing changed: no relabel on every start
    settings.species_off = ["raccoon"]                          # as if SPECIES_OFF had been put in .env
    sv = Service(settings, detector=svc.detector, classifier=clf, source=source)
    assert sv.classifier.species_off == ["raccoon"]
    assert sv.check_species_mask(sv.reader()) and sv.reclassify_pending
    sv.work_once()
    assert "raccoon" not in labels(sv) and not sv.check_species_mask(sv.reader())


# --------------------------------------------------------------------------- settings
def test_settings_precedence_env_then_saved(monkeypatch, tmp_path, service):
    monkeypatch.setenv("SPECIES_OFF", "bear,elk,deer")
    assert Settings.from_env().species_off == ["bear", "elk"]
    monkeypatch.delenv("SPECIES_OFF")
    assert Settings.from_env().species_off == []

    s = service.settings
    service.env_settings.species_off = ["bear"]
    client = TestClient(create_app(service))
    r = client.put("/web/api/admin/settings", headers=A, json={"species_off": ["skunk", "armadillo"]})
    assert r.status_code == 200 and r.json()["values"]["species_off"] == ["armadillo", "skunk"]
    assert "species_off" in r.json()["overridden"]
    fresh = Settings(data_dir=s.data_dir, source=s.source, tz=s.tz, weather_enabled=False, api_token="test-token",
                     species_off=["bear"])
    settings_store.apply_saved(fresh)
    assert fresh.species_off == ["armadillo", "skunk"]          # saved beats .env
    r = client.delete("/web/api/admin/settings/species_off", headers=A).json()
    assert s.species_off == ["bear"] and "species_off" not in r["overridden"]


def test_settings_api_refuses_deer_and_bad_names(service):
    client = TestClient(create_app(service))
    for bad in (["deer"], ["buck"], ["none"], ["Bear!"], ["x" * 40], ["a"] * 65):
        assert client.put("/web/api/admin/settings", headers=A, json={"species_off": bad}).status_code == 422, bad


def test_species_checklist_and_auth(service):
    client = TestClient(create_app(service))
    d = client.get("/web/api/admin/species", headers=A).json()
    keys = [x["key"] for x in d["species"]]
    assert keys[0] == "turkey" and "bear" in keys and not {"deer", "buck", "doe", "fawn", "none"} & set(keys)
    bear = next(x for x in d["species"] if x["key"] == "bear")
    assert bear["on"] and "bears live in your area" in bear["hint"] and bear["name"] == "Black bear"
    assert [x["key"] for x in d["always_on"]] == ["deer", "none"]
    assert d["classified"] is False                             # FakeClassifier: no embedder
    client.put("/web/api/admin/settings", headers=A, json={"species_off": ["bear", "wolverine"]})
    d = client.get("/web/api/admin/species", headers=A).json()
    assert {x["key"]: x["on"] for x in d["species"]}["bear"] is False
    assert {x["key"]: x["on"] for x in d["species"]}["wolverine"] is False     # kept, so it can be turned on
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "n", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    assert client.get("/web/api/admin/species", headers=h).status_code == 403
    assert client.put("/web/api/admin/settings", headers=h, json={"species_off": []}).status_code == 403
    assert client.get("/web/api/admin/species").status_code == 401
    assert service.settings.species_off == ["bear", "wolverine"]


def test_choices_orders_known_species_first():
    d = species.choices(["zebu", "bear", "deer", "turkey", "none"], ["elk"])
    assert [x["key"] for x in d["species"]] == ["turkey", "bear", "elk", "zebu"]
    assert d["species"][-1]["name"] == "Zebu" and not d["species"][2]["on"]


# --------------------------------------------------------------------------- web app
def test_teach_state_lists_species_off_and_the_page_hides_them(svc):
    client = TestClient(create_app(svc))
    client.put("/web/api/admin/settings", headers=A, json={"species_off": ["raccoon"]})
    st = client.get("/web/api/teach", headers=A).json()
    assert st["species_off"] == ["raccoon"] and "raccoon" in st["classes"]
    js = (WEBAPP / "teach.js").read_text()
    assert "!off.has(c)" in js and "T.species_off" in js


def test_wizard_has_the_species_step_after_photos_and_settings_has_the_card(service):
    client = TestClient(create_app(service))
    js = client.get("/static/setup.js").text
    steps = json.loads(js.split("const ALL_STEPS = ")[1].split(";")[0])
    assert steps.index("species") == steps.index("photos") + 1
    assert "Which animals live where your cameras are?" in js and "change this later in Settings" in js
    assert client.get("/static/species.js").status_code == 200
    page = client.get("/").text
    assert page.index("static/species.js") < page.index("static/setup.js")
    app = client.get("/static/app.js").text
    assert "Animals in your area" in app and "web/api/admin/species" in app


def test_wizard_offers_the_drive_on_a_pi(service):
    js = TestClient(create_app(service)).get("/static/setup.js").text
    steps = json.loads(js.split("const ALL_STEPS = ")[1].split(";")[0])
    assert steps.index("storage") == steps.index("photos") - 1
    assert "Use an external drive for photos" in js and "is_pi" in js
