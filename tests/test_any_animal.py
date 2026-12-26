"""The owner can say a photo shows any animal, also one unchecked in Animals in your area (species_off) or one the model
has no class for: it counts under its own name, nothing changes it back, and it neither makes the server pick that
animal by itself nor teaches it a wrong one."""
import json
from datetime import timedelta

import numpy as np
import pytest

from chforecast import corrections, db, models, recount, teach, training, web
from tests.test_corrections import (A, BASE_W, CLASSES, DOE_LIKE, T0, ColorSession, client, clf, counted, pid_of,  # noqa: F401
                                    svc)


def fix(client, pid, label):
    r = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": label})
    assert r.status_code == 201, r.text
    return r.json()


def picks(client):
    return [c["label"] for c in client.get("/api/v1/corrections/choices", headers=A).json()["choices"]]


def test_every_animal_is_in_the_picker_whatever_the_model_knows(client, svc):
    every = {c for c in models.LABELS if c != "animal"} | {"person", "vehicle"}
    assert "rabbit" not in CLASSES and "squirrel" not in CLASSES
    assert set(picks(client)) == every
    svc.classifier.set_species_off(["raccoon", "squirrel", "rabbit", "turkey"])
    assert set(picks(client)) == every
    for clf in (None, models.Unclassified()):
        assert {c["label"] for c in corrections.choices(clf)} == every


def test_the_models_own_classes_are_there_too():
    class Own:
        classes = ["doe", "none", "javelina", "raccoon", "animal"]
        species_off = ["javelina"]
    got = {c["label"]: c["name"] for c in corrections.choices(Own())}
    assert got["javelina"] == "Javelina" and "animal" not in got and got["squirrel"] == "Squirrel"
    assert corrections.valid("javelina", Own()) and not corrections.valid("animal", Own())
    assert not corrections.valid("unicorn", Own()) and not corrections.valid("", Own())


@pytest.mark.parametrize("label,off", [("squirrel", []), ("rabbit", ["rabbit"]), ("cat", []), ("raccoon", ["raccoon"])])
def test_it_counts_and_nothing_changes_it_back(client, svc, settings, label, off):
    pid = pid_of(svc, "g00")                                     # the model says doe
    with svc.writer() as con:
        db.set_meta(con, "species_off_applied", json.dumps(off))
    svc.classifier.set_species_off(off)
    fix(client, pid, label)
    con = svc.reader()
    now = lambda: con.execute("SELECT label, count, id_source FROM sightings WHERE photo_id = ?", (pid,)).fetchall()  # noqa: E731

    def held(when):
        assert [tuple(r) for r in now()] == [(label, 1, "user")], when
    held("fixed")
    s = web.season(con, svc.settings)
    assert s["names"][label] == models.LABELS[label] and any(v[4] == pid for v in s["log"][label])
    svc.learn_now()                                              # lookalikes and the re-check of every photo
    held("re-checked")
    teach.reclassify(con, svc.classifier, foreign=True)
    recount.recount(con, svc.settings)
    held("relabeled and counted again")
    with svc.writer() as c:                                      # taught enough to train
        for name, lab in [(f"d{i:02d}", "doe") for i in range(5)] + [("r00", "none"), ("r01", "none"), ("g01", "none")]:
            det = c.execute("SELECT det_id FROM detections WHERE photo_id = ?", (pid_of(svc, name),)).fetchone()[0]
            teach.add_label(c, det, lab, svc.settings.zone)
    teach.train(con, svc.classifier, svc.settings)
    teach.reclassify(con, svc.classifier)
    recount.recount(con, svc.settings)
    held("trained")
    svc.classifier.set_species_off(off)
    db.init(settings.db_path).close()                            # the next version starts on it
    con.execute("UPDATE photos SET status = 'queued' WHERE photo_id = ?", (pid,))
    con.commit()
    svc.work_once()                                              # and the photo is read again
    held("read again")


@pytest.mark.parametrize("label,off", [("squirrel", []), ("raccoon", ["raccoon"])])
def test_the_server_still_never_picks_it_by_itself(client, svc, source, label, off):
    """A photo just like the fixed one comes in: an animal the model has no class for, or one turned off, isn't
    spotted by itself, not even as a lookalike."""
    svc.classifier.set_species_off(off)
    fix(client, pid_of(svc, "d00"), label)
    svc.learn_now()
    source.add("cam/new.jpg", T0 + timedelta(days=40), color=DOE_LIKE)
    svc.poll_once()
    svc.work_once()
    con = svc.reader()
    assert con.execute("SELECT count(*) FROM detections WHERE label = ? AND label_source != 'user' "
                       "AND photo_id = ?", (label, pid_of(svc, "new"))).fetchone()[0] == 0
    assert svc.classifier.species_off == off
    # turned on again, what the owner said does count as an example
    if off:
        assert svc.classifier.examples is None
        svc.classifier.set_species_off([])
        assert svc.classifier.examples is not None


def test_training_leaves_out_what_the_model_has_no_class_for(client, svc, settings):
    con = svc.reader()
    for i in range(6):
        fix(client, pid_of(svc, f"d{i:02d}"), "squirrel")
    p = teach.progress(con, svc.classifier, settings)
    assert p["counts"]["squirrel"] == 6 and not p["can_train"]   # one kind it knows nothing about: nothing to train on
    before = svc.classifier.fingerprint
    svc.learn_now()                                              # as after every fix: no crash, the model unchanged
    assert svc.classifier.fingerprint == before and svc.last_learn["trained"] is False
    # with two kinds it knows, it trains on those alone, exactly as if the squirrels weren't there
    X = np.random.default_rng(1).normal(size=(9, 3))
    labels = ["doe"] * 3 + ["none"] * 3 + ["squirrel"] * 3
    ok = training.usable(labels, CLASSES)
    assert ok == [True] * 6 + [False] * 3 and training.allowed_set("squirrel", CLASSES) is None
    # (as lookalikes, "none" is left out too: statics.py compares those by their place, test_statics.py)
    assert models.make_examples(X, labels, CLASSES)[1].tolist() == [1, 1, 1]


def test_examples_follow_what_is_turned_off(clf):
    head = clf.head()
    assert head[0] == CLASSES and BASE_W.shape[0] == len(CLASSES) and ColorSession
    vecs = [np.array([1.0, 0, 0]), np.array([0, 1.0, 0])]
    clf.set_species_off(["raccoon"])
    clf.set_examples(vecs, ["raccoon", "doe"])
    assert clf.examples[1].tolist() == [CLASSES.index("doe")]
    clf.set_species_off([])
    assert sorted(clf.examples[1].tolist()) == sorted([CLASSES.index("doe"), CLASSES.index("raccoon")])
    clf.set_examples([], [])
    assert clf.examples is None
