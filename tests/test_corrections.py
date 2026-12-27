""""Wrong animal?" (corrections.py, corrections_web.py): admin only, the owner's label wins in every count (season
log, visits, calendar, forecast), it's kept apart from the model's, Undo puts back what it replaced, a photo marked
person or vehicle is held back from share keys, and the server learns from it (lookalikes and the re-check job)."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import access, corrections, labelhist, db, forecast, models, pipeline, recheck, web
from chforecast.api import create_app
from chforecast.models import Classifier
from chforecast.service import Service

A = {"X-API-Token": "test-token"}
CLASSES = ["buck", "doe", "none", "raccoon"]
DOE_LIKE = (40, 40, 200)        # the does at this camera: the model calls them raccoons
DOE_LIKE2 = (60, 40, 210)       # the same does in another light (cosine 0.99 with the first)
RACCOON = (120, 60, 200)        # a real raccoon: also "raccoon" to the model, but only 0.83 like the does
DEER = (200, 40, 40)            # what the model calls a doe


class ColorSession:
    """A fake embedder: the embedding is the crop's mean (normalized) color."""
    def get_inputs(self):
        return [SimpleNamespace(name="pixels")]

    def run(self, _names, feeds):
        return [feeds["pixels"].mean(axis=(2, 3))]


def unit(rgb):
    v = (np.array(rgb) / 255 - Classifier.MEAN) / Classifier.STD
    return v / np.linalg.norm(v)


BASE_W = np.stack([unit(DEER) * 0 - 2, unit(DEER) * 6, -unit(DOE_LIKE) * 3, unit(DOE_LIKE) * 8])


@pytest.fixture
def clf(settings):
    settings.models_dir.mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "classifier.json").write_text(json.dumps(
        {"classes": CLASSES, "coef": BASE_W.tolist(), "intercept": [0, 0, 0, 0]}))
    head, kind = models.head_for(settings.models_dir, settings.data_dir)
    return Classifier(None, session=ColorSession(), head=head, kind=kind)


class Detector:
    def detect(self, im):
        return [models.Det("animal", 0.9, (0.1, 0.2, 0.3, 0.4))]


T0 = datetime(2026, 11, 1, 6, 0)


@pytest.fixture
def svc(settings, source, clf):
    # 14 mornings of "raccoons" that are does, 2 nights of a real raccoon, 3 deer the model gets right
    for i in range(14):
        source.add(f"cam/d{i:02d}.jpg", T0 + timedelta(days=i), color=DOE_LIKE if i % 2 else DOE_LIKE2)
    for i in range(2):
        source.add(f"cam/r{i:02d}.jpg", T0 + timedelta(days=i, hours=15), color=RACCOON)
    for i in range(3):
        source.add(f"cam/g{i:02d}.jpg", T0 + timedelta(days=i, hours=4), color=DEER)
    sv = Service(settings, detector=Detector(), classifier=clf, source=source)
    sv.poll_once()
    sv.work_once()
    return sv


@pytest.fixture
def client(svc):
    return TestClient(create_app(svc))


def counted(sv):
    return dict(sv.reader().execute("SELECT label, sum(count) FROM sightings GROUP BY label").fetchall())


def pid_of(sv, name):
    return sv.reader().execute("SELECT photo_id FROM photos WHERE path = ?", (f"cam/{name}.jpg",)).fetchone()[0]


def season_log(sv):
    con = sv.reader()
    return web.season(con, sv.settings)


def n_visits(fc, g):
    return (fc["animals"].get(g) or fc["skipped"].get(g) or {}).get("n_visits", 0)


def test_the_model_starts_wrong(svc):
    assert counted(svc) == {"raccoon": 16, "doe": 3}


def test_share_keys_and_no_key_get_nothing(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "buddy", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    calls = [("get", "/api/v1/corrections/choices", None), ("get", "/api/v1/corrections", None),
             ("post", "/api/v1/corrections", {"target": {"photo_id": 1}, "label": "doe"}),
             ("delete", "/api/v1/corrections/1", None)]
    for method, path, body in calls:
        kw = {"json": body} if body else {}
        assert getattr(client, method)(path, headers=h, **kw).status_code == 403, path
        assert getattr(client, method)(path, **kw).status_code == 401, path


def test_choices_are_the_picker(client):
    r = client.get("/api/v1/corrections/choices", headers=A).json()
    labels = [c["label"] for c in r["choices"]]
    assert labels[:5] == ["none", "buck", "doe", "deer", "fawn"] and labels[5:10] == ["turkey", "raccoon", "coyote", "squirrel", "rabbit"]
    assert labels[-3:] == ["other", "person", "vehicle"] and r["learns"] and len(labels) == len(set(labels))
    assert r["choices"][0] == {"label": "none", "name": "Not an animal", "group": "none",
                               "hint": "stump, salt block, branch"}
    # the usual ones first; the rest, all at the end, are marked for a "More animals" button
    assert [c["label"] for c in r["choices"] if not c.get("more")] == labels[:10]
    assert {"other", "person", "vehicle", "bear", "dog"} <= {c["label"] for c in r["choices"] if c.get("more")}


def test_photo_fix_counts_at_once_and_undo_puts_it_back(client, svc):
    pid = pid_of(svc, "d00")
    con = svc.reader()
    r = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid, "from": "raccoon"},
                                                            "label": "doe"})
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["photos"] == 1 and c["boxes"] == 1 and c["name"] == "Doe" and "learns" in c["message"]
    assert counted(svc) == {"raccoon": 15, "doe": 4}
    # checked by you, everywhere the season log shows it
    s = season_log(svc)
    doe_day = [v for v in s["log"]["doe"] if v[4] == pid]
    assert doe_day and doe_day[0][6] == "user" and web.checked(doe_day[0][6])
    # the box says the owner labeled it; what the model said is kept (user_labels, label_history)
    det = con.execute("SELECT det_id, label, label_source FROM detections WHERE photo_id = ?", (pid,)).fetchone()
    assert (det["label"], det["label_source"]) == ("doe", "user")
    assert con.execute("SELECT model_label FROM user_labels WHERE det_id = ?", (det["det_id"],)).fetchone()[0] == "raccoon"
    h = con.execute("SELECT old_label, old_source, new_label, new_source, job FROM label_history WHERE det_id = ?",
                    (det["det_id"],)).fetchall()
    assert [tuple(x) for x in h] == [("raccoon", "model", "doe", "user", f"correction:{c['correction_id']}")]
    v = con.execute("SELECT v.does, v.animals_max FROM visits v JOIN sightings s USING (visit_id) "
                    "WHERE s.photo_id = ?", (pid,)).fetchone()
    assert v["does"] == 1 and json.loads(v["animals_max"]) == {"doe": 1}
    lst = client.get("/api/v1/corrections", headers=A).json()["corrections"]
    assert lst[0]["correction_id"] == c["correction_id"] and lst[0]["made_by"] == "web"

    u = client.delete(f"/api/v1/corrections/{c['correction_id']}", headers=A)
    assert u.status_code == 200 and u.json()["undone"]
    assert counted(svc) == {"raccoon": 16, "doe": 3}
    assert tuple(con.execute("SELECT label, label_source FROM detections WHERE photo_id = ?", (pid,)).fetchone()) == ("raccoon", "model")
    assert client.delete(f"/api/v1/corrections/{c['correction_id']}", headers=A).status_code == 404


def test_bad_requests_change_nothing(client, svc):
    pid = pid_of(svc, "d00")
    bad = [{"target": {"photo_id": pid}, "label": "unicorn"},
           {"target": {"photo_id": pid, "visit_id": 1}, "label": "doe"},
           {"target": {}, "label": "doe"},
           {"target": {"photo_id": pid}, "label": "doe", "count": 0}]
    for body in bad:
        assert client.post("/api/v1/corrections", headers=A, json=body).status_code == 422, body
    assert client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": 99999}, "label": "doe"}
                       ).status_code == 404
    assert counted(svc) == {"raccoon": 16, "doe": 3}
    assert svc.reader().execute("SELECT count(*) FROM corrections").fetchone()[0] == 0


def test_day_card_fix_covers_its_photos(client, svc):
    s = season_log(svc)
    day = (T0 + timedelta(days=1)).date().isoformat()
    cards = [v for v in s["log"]["raccoon"] if v[0].startswith(day)]
    assert len(cards) == 2                                        # the morning "raccoon" and the real one at night
    morning = min(cards, key=lambda v: v[0])
    body = {"target": {"card": {"group": "raccoon", "start": morning[0], "end": morning[1],
                                "cameras": morning[3].split(",")}}, "label": "doe"}
    c = client.post("/api/v1/corrections", headers=A, json=body).json()
    assert c["photos"] == 1
    s2 = season_log(svc)
    assert [v for v in s2["log"]["raccoon"] if v[0].startswith(day)] == [max(cards, key=lambda v: v[0])]
    assert s2["tiles"]["doe"] == s["tiles"]["doe"] + 1


def test_visit_fix_and_no_animal(client, svc):
    con = svc.reader()
    pid = pid_of(svc, "r00")
    vid = con.execute("SELECT visit_id FROM sightings WHERE photo_id = ?", (pid,)).fetchone()[0]
    c = client.post("/api/v1/corrections", headers=A, json={"target": {"visit_id": vid, "from": "raccoon"},
                                                            "label": "none"}).json()
    assert c["photos"] == 1 and c["name"] == "Not an animal"
    assert not con.execute("SELECT 1 FROM sightings WHERE photo_id = ?", (pid,)).fetchone()   # not counted at all
    assert counted(svc) == {"raccoon": 15, "doe": 3}


def test_count_keeps_the_biggest_boxes(client, svc, source):
    con = svc.reader()
    pid = pid_of(svc, "d03")
    # the model put two boxes on one doe: two "raccoons at once"
    con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                "VALUES (?, 'animal', 0.8, 0.6, 0.25, 0.2, 0.3, 'raccoon', 0.9, 'model')", (pid,))
    con.commit()
    corrections.recount_around(con, svc.settings, [pid])
    assert con.execute("SELECT count FROM sightings WHERE photo_id = ?", (pid,)).fetchone()[0] == 2
    c = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "doe",
                                                            "count": 1}).json()
    assert c["boxes"] == 2
    rows = con.execute("SELECT label, count FROM sightings WHERE photo_id = ?", (pid,)).fetchall()
    assert [tuple(r) for r in rows] == [("doe", 1)]
    kept = dict(con.execute("SELECT d.w * d.h, u.counted FROM user_labels u JOIN detections d USING (det_id) "
                            "WHERE u.photo_id = ?", (pid,)).fetchall())
    assert kept[max(kept)] == "doe" and kept[min(kept)] == "extra"


def test_person_fix_is_held_back_from_share_keys(client, svc):
    pid = pid_of(svc, "g00")
    con = svc.reader()
    key = client.post("/api/v1/share-keys", headers=A,
                      json={"label": "buddy", "scopes": ["forecast", "activity", "photos"],
                            "photos_ack": {"accept": True, "version": access.PHOTOS_DISCLAIMER_VERSION}}).json()
    h = {"Authorization": "Bearer " + key["token"]}
    seen = lambda: client.get(f"/web/api/photos/{pid}/thumb", headers=h).status_code
    before = seen()
    assert before == 200
    c = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "person"}).json()
    assert c["name"] == "Person"
    assert seen() == 403
    assert not con.execute("SELECT 1 FROM sightings WHERE photo_id = ?", (pid,)).fetchone()
    # and the season log's people list has it (people at the camera move the odds)
    s = season_log(svc)
    assert any(t.startswith(T0.date().isoformat()) for t in s["people"])
    client.delete(f"/api/v1/corrections/{c['correction_id']}", headers=A)
    assert seen() == before


def later(svc, source, n=13):
    """n more mornings of the same does, photographed after the fix. Returns their photo ids."""
    for i in range(n):
        source.add(f"cam/l{i:02d}.jpg", T0 + timedelta(days=20 + i), color=DOE_LIKE if i % 2 else DOE_LIKE2)
    svc.poll_once()
    svc.work_once()
    return [pid_of(svc, f"l{i:02d}") for i in range(n)]


def test_later_lookalikes_follow_and_real_raccoons_stay(client, svc, source):
    """One fix teaches it: the does that come in later and look the same follow, a real raccoon doesn't. The photos it
    has already keep their labels: the fix was made on one photo."""
    con = svc.reader()
    pid = pid_of(svc, "d01")
    client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "doe"})
    assert counted(svc) == {"raccoon": 15, "doe": 4}             # only that photo, at once
    assert recheck.state(con) is None                             # the learning runs on its own thread
    job = svc.learn_now()
    assert job and job["finished"] and job["done"] == con.execute("SELECT count(*) FROM embeddings").fetchone()[0] - 1
    assert counted(svc) == {"raccoon": 15, "doe": 4}
    assert not con.execute("SELECT 1 FROM label_history WHERE job LIKE 'recheck:%'").fetchone()
    later(svc, source)
    source.add("cam/r09.jpg", T0 + timedelta(days=40), color=RACCOON)
    svc.poll_once()
    svc.work_once()
    assert counted(svc) == {"raccoon": 16, "doe": 17}
    model = con.execute("SELECT label_model FROM detections d JOIN photos p USING (photo_id) "
                        "WHERE p.path = 'cam/l02.jpg'").fetchone()[0]
    assert model == "custom+lookalikes"
    # each label a re-check changes is in the history under its job, and the whole run can be put back
    con.execute("UPDATE detections SET label = 'buck' WHERE photo_id = ?", (pid_of(svc, "l03"),))
    con.execute("UPDATE photos SET processed_at = '2098-01-01T00:00:00' WHERE path LIKE 'cam/l%'")   # (all in one second here)
    con.commit()
    job = recheck.request(con, recheck.EVERY, "test", svc.settings.zone)
    svc.recheck_now()
    assert counted(svc) == {"raccoon": 16, "doe": 17}
    pids = labelhist.undo_job(con, f"recheck:{job['id']}")
    corrections.recount_around(con, svc.settings, pids)
    assert counted(svc) == {"raccoon": 16, "doe": 16, "buck": 1}
    assert svc.classifier.classify_vec(unit(DOE_LIKE2))[0] == "doe"
    assert svc.classifier.classify_vec(unit(RACCOON))[0] == "raccoon"


def test_forecast_inputs_follow_a_correction(client, svc, source):
    con = svc.reader()
    before = forecast.build(con, svc.settings)
    assert n_visits(before, "raccoon") == 16 and n_visits(before, "doe") == 3
    assert "raccoon" in before["animals"]                       # enough visits for raccoon odds
    for i in range(14):
        client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid_of(svc, f"d{i:02d}")}, "label": "doe"})
    after = forecast.build(con, svc.settings)
    assert n_visits(after, "raccoon") == 2 and n_visits(after, "doe") == 17
    assert "raccoon" not in after["animals"] and "doe" in after["animals"]     # the odds are now the does'
    assert after["animals"]["doe"]["usual"] > 0


def test_a_recheck_never_overwrites_the_owner(client, svc):
    con = svc.reader()
    pid = pid_of(svc, "r01")
    client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "buck"})
    svc.learn_now()
    recheck.request(con, recheck.EVERY, "test", svc.settings.zone)
    while recheck.state(con):
        recheck.step(con, svc.classifier, svc.settings)
    assert con.execute("SELECT label FROM sightings WHERE photo_id = ?", (pid,)).fetchone()[0] == "buck"


def test_recheck_below_a_confidence_is_batched_and_resumable(svc):
    con = svc.reader()
    con.execute("UPDATE detections SET label_prob = 0.4 WHERE det_id IN (SELECT det_id FROM detections LIMIT 5)")
    con.commit()
    job = recheck.request(con, 0.5, "a new model", svc.settings.zone)
    assert job["total"] == 5
    s1 = recheck.step(con, svc.classifier, svc.settings, batch=2)
    assert s1["done"] == 2 and recheck.state(con)["after"] == s1["after"]          # saved: a restart goes on here
    while not (st := recheck.step(con, svc.classifier, svc.settings, batch=2)).get("finished"):
        pass
    assert recheck.state(con) is None and st["done"] == 5


def test_reprocessed_photo_keeps_the_owner_label(client, svc):
    con = svc.reader()
    pid = pid_of(svc, "d05")
    client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "doe"})
    pipeline.requeue(con, pid)
    con.commit()
    svc.work_once()
    assert con.execute("SELECT status FROM photos WHERE photo_id = ?", (pid,)).fetchone()[0] == "done"
    assert con.execute("SELECT label FROM sightings WHERE photo_id = ?", (pid,)).fetchone()[0] == "doe"
    assert con.execute("SELECT count(*) FROM user_labels WHERE photo_id = ? AND det_id IS NOT NULL",
                       (pid,)).fetchone()[0] == 1


def test_migration_15_to_16_makes_teach_labels_count(tmp_path):
    path = tmp_path / "f.db"
    con = db.init(path)
    con.execute("INSERT INTO photos (photo_id, path, size, status, queued_at) VALUES (1, 'a.jpg', 1, 'done', 'x')")
    con.execute("INSERT INTO detections (det_id, photo_id, cat, conf, x, y, w, h, label) "
                "VALUES (1, 1, 'animal', 0.9, 0.1, 0.1, 0.2, 0.2, 'raccoon')")
    con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at) VALUES (1, 1, 'doe', x'00', 'x')")
    con.execute("INSERT INTO detections (det_id, photo_id, cat, conf, x, y, w, h, label) "
                "VALUES (2, 1, 'animal', 0.9, 0.5, 0.5, 0.2, 0.2, 'raccoon')")
    con.execute("INSERT INTO user_labels (det_id, photo_id, label, vec, labeled_at) VALUES (2, 1, 'skip', x'00', 'x')")
    con.execute("UPDATE user_labels SET counted = NULL, x = NULL")
    con.execute("UPDATE meta SET value = '15' WHERE key = 'schema_version'")
    con.commit()
    con.close()
    con = db.init(path)
    rows = {r[0]: tuple(r[1:]) for r in con.execute("SELECT det_id, counted, x, model_label FROM user_labels")}
    assert rows == {1: ("doe", 0.1, "raccoon"), 2: (None, 0.5, "raccoon")}
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)


def test_a_correction_survives_retrain_recheck_backfill_and_reprocessing(client, svc, settings):
    """Every relabel path leaves a box the owner labeled alone: a retrain (Train now and the worker's relabel), the
    re-check job, backfill (the box's embedding dropped and made again) and the photo processed again."""
    con = svc.reader()
    pid = pid_of(svc, "d04")
    det = con.execute("SELECT det_id FROM detections WHERE photo_id = ?", (pid,)).fetchone()[0]
    client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "buck"})
    is_buck = lambda: (tuple(con.execute("SELECT label, label_source FROM detections WHERE photo_id = ?", (pid,)).fetchone())
                       == ("buck", "user") and con.execute("SELECT label FROM sightings WHERE photo_id = ?", (pid,)).fetchone()[0] == "buck")
    # a retrain: enough labels of two kinds, Train now, then the worker relabels every box
    for name, lab in (("d00", "doe"), ("d01", "doe"), ("d02", "doe"), ("r00", "buck"), ("r01", "buck")):
        client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid_of(svc, name)}, "label": lab})
    r = client.post("/web/api/teach/train", headers=A)
    assert r.status_code == 200, r.text
    svc.work_once()
    assert svc.last_reclassify is not None and is_buck()
    # the re-check job
    recheck.request(con, recheck.EVERY, "test", settings.zone)
    while recheck.state(con):
        recheck.step(con, svc.classifier, settings)
    assert is_buck()
    # backfill: the box has no embedding any more, so backfill reads the photo and embeds it again
    con.execute("DELETE FROM embeddings WHERE det_id = ?", (det,))
    con.commit()
    from chforecast import teach
    done = teach.backfill(con, svc.storages, svc.classifier, settings)
    assert pid in done and is_buck()
    assert con.execute("SELECT count(*) FROM embeddings WHERE det_id = ?", (det,)).fetchone()[0] == 1
    # the photo processed again: a new box, the owner's label found again on it
    pipeline.requeue(con, pid)
    con.commit()
    svc.work_once()
    assert is_buck()
    assert not con.execute("SELECT 1 FROM label_history h JOIN detections d USING (det_id) WHERE d.photo_id = ? "
                           "AND h.new_source != 'user'", (pid,)).fetchone()      # no model run ever relabeled it


def test_choices_without_a_species_model_still_list_the_usual_species():
    labels = [c["label"] for c in corrections.choices(models.Unclassified())]
    assert labels[:8] == ["none", "buck", "doe", "deer", "fawn", "turkey", "raccoon", "coyote"] and "bear" in labels
    assert labels[-3:] == ["other", "person", "vehicle"]


def test_buck_and_doe_card_fixes_one_kind_or_the_whole_visit(client, svc):
    """A season-log card "Buck + Doe" (one deer visit, both kinds): Wrong animal? fixes the Buck (its group "buck":
    only the buck boxes in that visit), the Doe, or the whole visit (group "deer_all": every deer box)."""
    con = svc.reader()
    pid = pid_of(svc, "g01")                                      # a deer the model calls a doe
    con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                "VALUES (?, 'animal', 0.8, 0.6, 0.25, 0.2, 0.3, 'buck', 0.7, 'model')", (pid,))
    con.commit()
    corrections.recount_around(con, svc.settings, [pid])
    ts, cam = con.execute("SELECT ts, camera FROM photos WHERE photo_id = ?", (pid,)).fetchone()
    kinds = lambda: sorted(r[0] for r in con.execute("SELECT label FROM sightings WHERE photo_id = ?", (pid,)))
    assert kinds() == ["buck", "doe"]
    card = lambda g: {"card": {"group": g, "start": ts[:19], "end": ts[:19], "cameras": [cam]}}
    # the Buck in it was a doe: only that box changes
    c = client.post("/api/v1/corrections", headers=A, json={"target": card("buck"), "label": "doe"}).json()
    assert c["boxes"] == 1
    assert kinds() == ["doe"] and con.execute("SELECT count FROM sightings WHERE photo_id = ?", (pid,)).fetchone()[0] == 2
    client.delete(f"/api/v1/corrections/{c['correction_id']}", headers=A)
    assert kinds() == ["buck", "doe"]
    # the whole visit was a raccoon pair
    c = client.post("/api/v1/corrections", headers=A, json={"target": card("deer_all"), "label": "raccoon"}).json()
    assert c["boxes"] == 2 and kinds() == ["raccoon"]
