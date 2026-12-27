"""A "Wrong animal?" changes the photo it was made on and no other stored photo: not through the lookalikes (the photo
beside it looks almost the same), not through the training that follows every few fixes, not after a restart. What it
teaches is for the photos that come in after it. Made-up photos only."""
from datetime import timedelta

import pytest

from chforecast import corrections, db, recheck, recount, teach
from tests.test_corrections import (A, DEER, DOE_LIKE, DOE_LIKE2, T0, client, clf, counted,  # noqa: F401
                                    pid_of, svc)

LATER = T0 + timedelta(days=40)


def add(sv, source, name, at, color):
    source.add(f"cam/{name}.jpg", at, color=color)
    sv.poll_once()
    sv.work_once()
    return pid_of(sv, name)


def label(sv, pid):
    return [r[0] for r in sv.reader().execute("SELECT label FROM sightings WHERE photo_id = ?", (pid,))]


def all_labels(sv, but=()):
    return {r[0]: (r[1], r[2], round(r[3], 4), round(r[4], 4)) for r in sv.reader().execute(
        "SELECT photo_id, label, count, confidence, score FROM sightings") if r[0] not in but}


def fix(client, pid, lab):  # noqa: F811
    r = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": lab})
    assert r.status_code == 201, r.text
    return r.json()


def test_the_photo_beside_it_and_every_other_stored_one_stay(client, svc, source):  # noqa: F811
    a = add(svc, source, "n0", LATER, DOE_LIKE)
    b = add(svc, source, "n1", LATER + timedelta(minutes=2), DOE_LIKE2)
    before = all_labels(svc, but=[a])
    assert label(svc, b) == ["raccoon"]
    out = fix(client, a, "doe")
    svc.learn_now()
    assert label(svc, a) == ["doe"] and label(svc, b) == ["raccoon"]
    assert all_labels(svc, but=[a]) == before
    assert "look like" not in out["message"]
    # a photo that comes in later learns from it, and a full check of everything changes nothing more
    c = add(svc, source, "late", LATER + timedelta(days=1), DOE_LIKE2)
    assert label(svc, c) == ["doe"]
    recheck.request(svc.reader(), recheck.EVERY, "test", svc.settings.zone)
    svc.recheck_now()
    assert label(svc, c) == ["doe"] and before == all_labels(svc, but=[a, c])
    # undone: the later photo followed it, and goes back with it
    client.delete(f"/api/v1/corrections/{out['correction_id']}", headers=A)
    svc.learn_now()
    assert label(svc, c) == ["raccoon"] and label(svc, a) == ["raccoon"]
    assert all_labels(svc, but=[a, c]) == before


def test_the_training_after_a_few_fixes_leaves_the_visits_they_were_made_in(client, svc, source, monkeypatch):  # noqa: F811
    con = svc.reader()
    a = add(svc, source, "n0", LATER, DOE_LIKE)
    b = add(svc, source, "n1", LATER + timedelta(minutes=2), DOE_LIKE2)
    gone = add(svc, source, "n2", LATER + timedelta(days=2), DOE_LIKE)             # fixed to no animal: in no visit any more
    near = add(svc, source, "n3", LATER + timedelta(days=2, minutes=3), DOE_LIKE2)
    far = pid_of(svc, "d05")                                       # no fix in its visit
    fix(client, a, "doe")
    fix(client, gone, "none")

    def learn(con, classifier, s):                                 # a training that turned every raccoon here into a doe
        classes, W, b = classifier.raw_head()
        W = W.copy()
        W[[1, 3]] = W[[3, 1]]
        classifier.set_head(classes, W, b, kind="custom+trained")
        return {"trained": True, "why": "made up"}
    with monkeypatch.context() as m:
        m.setattr(corrections, "learn", learn)
        svc.learn_now()
        svc.work_once()                                            # a new head: the worker relabels
    assert label(svc, b) == ["raccoon"] and label(svc, near) == ["raccoon"]
    assert label(svc, far) == ["doe"]                              # the training is for it, as before
    # nor does the check at a restart, or another re-check
    svc.request_reclassify()
    svc.work_once()
    recheck.request(con, recheck.EVERY, "test", svc.settings.zone)
    svc.recheck_now()
    assert label(svc, b) == ["raccoon"] and label(svc, near) == ["raccoon"]
    # a head the owner put in or trained (Teach) is for every photo
    db.set_meta(con, recheck.TRAINED_META, "another head")
    con.commit()
    svc.request_reclassify()
    svc.work_once()
    assert label(svc, b) == ["doe"] and label(svc, near) == ["doe"]


def test_photos_that_followed_a_fix_before_this_version_stay_as_they_are(client, svc):  # noqa: F811
    """An older version spread the fix to stored photos. Neither the next check nor the next fix takes it back."""
    con = svc.reader()
    fix(client, pid_of(svc, "d01"), "doe")
    corrections.refresh_examples(con, svc.classifier)
    teach.reclassify(con, svc.classifier)                          # as before: every stored box
    recount.recount(con, svc.settings, requeue=False)
    was = all_labels(svc)
    assert counted(svc) == {"raccoon": 2, "doe": 17}
    svc.learn_now()
    assert all_labels(svc) == was
    fix(client, pid_of(svc, "g01"), "doe")
    svc.learn_now()
    assert counted(svc) == {"raccoon": 2, "doe": 17}


@pytest.mark.parametrize("junk", [
    "UPDATE photos SET processed_at = NULL",
    "UPDATE photos SET processed_at = 'words'",
    "UPDATE user_labels SET labeled_at = ''",
    "UPDATE user_labels SET vec = X'0102'",
    "UPDATE corrections SET target = '[]', photos = 'junk'",
    "UPDATE corrections SET target = 'null'",
    "UPDATE photos SET ts = 'words'",
])
def test_junk_in_the_database_stops_nothing(client, svc, junk):  # noqa: F811
    con = svc.reader()
    fix(client, pid_of(svc, "d01"), "doe")
    with con:
        con.execute(junk)
    corrections.refresh_examples(con, svc.classifier)
    recheck.request(con, recheck.EVERY, "test", svc.settings.zone)
    job = recheck.step(con, svc.classifier, svc.settings)
    while job and not job.get("finished"):
        job = recheck.step(con, svc.classifier, svc.settings)
    assert recheck.state(con) is None
    assert con.execute("SELECT count(*) FROM detections WHERE label IS NULL").fetchone()[0] == 0


def test_no_fixes_no_photos(svc):  # noqa: F811
    con = svc.reader()
    assert recheck.beside_fixes(con, svc.settings, []) == set()
    assert recheck.beside_fixes(con, svc.settings, [1, 2, 999999]) == set()
    before = all_labels(svc)
    recheck.request(con, recheck.EVERY, "test", svc.settings.zone)
    svc.recheck_now()
    assert all_labels(svc) == before and db.get_meta(con, recheck.META) is None
