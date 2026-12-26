"""A photo whose file really changed must not get the owner's old label, a photo that may have changed gets it only on a
box that is clearly the same, and both are listed for the owner to look at. Made-up data only."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import corrections, db, merge, pipeline, recount
from chforecast.api import create_app
from tests.test_merge import A, T0, counts, photos_of, processed_backup, quick_kdf, server, stage  # noqa: F401
from tests.test_sec_review2 import whole

P="10-03-2026/IMG_0000.JPG"
def st(con): return ([tuple(r) for r in con.execute("select s.label,s.id_source from sightings s join photos p using(photo_id) where p.path=?",(P,))],[tuple(r) for r in con.execute("select det_id,counted from user_labels")],[tuple(r) for r in con.execute("select d.conf,d.x,d.label,d.label_source from detections d join photos p using(photo_id) where p.path=?",(P,))])
@pytest.mark.parametrize("hashed",[True,False])
@pytest.mark.parametrize("how",["read","read-nothing","merge"])
def test_changed(tmp_path,how,hashed):
    src=photos_of(); sv=server(tmp_path,"mine",src); sv.poll_once(); sv.work_once(); con=sv.reader()
    pid=con.execute("select photo_id from photos where path=?",(P,)).fetchone()[0]
    corrections.apply(con,sv.settings,sv.classifier,{"photo_id":pid},"turkey")
    if not hashed:
        with con: con.execute("delete from photo_hashes")
    src.add(P,T0+timedelta(days=1),color=(9,200,30)); src.files[P]+=b"changed"
    new=photos_of(); new.files=dict(src.files)
    if how=="merge":
        _,f=processed_backup(tmp_path,new); sv.poll_once(); print(counts(con)); print(merge.apply(sv.settings,stage(sv.settings,f))["merged"]); recount.recount(con,sv.settings)
    else:
        if how=="read-nothing": sv.detector.detect=lambda im:[]
        sv.poll_once(); sv.work_once()
    x=st(con); print(x); assert ("turkey","user") not in x[0]
    assert db.fixes_to_check(con) == [pid]                       # and the owner is told which one


def fixed(tmp_path, hashed):
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    sv.work_once()
    con = sv.reader()
    pid = con.execute("SELECT photo_id FROM photos WHERE path = ?", (P,)).fetchone()[0]
    corrections.apply(con, sv.settings, sv.classifier, {"photo_id": pid}, "turkey")
    with con:
        if not hashed:
            con.execute("DELETE FROM photo_hashes")
        pipeline.requeue(con, pid)
    return sv, con, pid


@pytest.mark.parametrize("how", ["read", "merge"])
@pytest.mark.parametrize("hashed,dx,kept,told", [
    (True, 0, True, False), (True, 0.5, True, False),            # known to be the same: always, its box put back if gone
    (False, 0, True, True), (False, 0.08, False, True), (False, 0.5, False, True)])     # not known: a clear match only
def test_same_or_not_known(tmp_path, how, hashed, dx, kept, told):
    sv, con, pid = fixed(tmp_path, hashed)
    boxes = con.execute("SELECT count(*) FROM detections").fetchone()[0]
    with con:                                                    # the new box is found dx of the old one's width away
        con.execute("UPDATE user_labels SET x = x + ? * w * 4 WHERE photo_id = ?", (dx, pid))
    if how == "merge":
        _, f = processed_backup(tmp_path, photos_of())
        before = whole(sv.settings.db_path)

        def stop(done, total):
            if done:
                raise ZeroDivisionError
        with pytest.raises(ZeroDivisionError):
            merge.apply(sv.settings, stage(sv.settings, f), progress=stop)
        assert whole(sv.settings.db_path) == before              # labels and the list too
        merge.apply(sv.settings, stage(sv.settings, f))
        recount.recount(con, sv.settings)
    else:
        sv.work_once()
    assert (("turkey", "user") in st(con)[0]) == kept
    assert db.fixes_to_check(con) == ([pid] if told else [])
    assert con.execute("SELECT count(*) FROM detections").fetchone()[0] == boxes + (hashed and dx > 0)
    with con:                                                    # and read once more, now with a fingerprint
        pipeline.requeue(con, pid)
    sv.work_once()
    assert (("turkey", "user") in st(con)[0]) == (kept or False)


def test_results_of_another_file_are_not_put_under_the_owners_label(tmp_path):
    sv, con, pid = fixed(tmp_path, True)
    _, f = processed_backup(tmp_path, photos_of(), extra=lambda c: c.execute("UPDATE photo_hashes SET sha256 = 'other'"))
    assert merge.apply(sv.settings, stage(sv.settings, f))["needs_models"] == 1
    assert counts(con)["queued"] == 1
    sv.work_once()
    assert st(con)[0] == [("turkey", "user")] and not db.fixes_to_check(con)


def test_a_person_on_a_replaced_photo_still_keeps_it_from_share_keys(tmp_path):
    sv, con, pid = fixed(tmp_path, True)
    with con:
        con.execute("UPDATE user_labels SET counted = 'person'")
        con.execute("UPDATE photo_hashes SET sha256 = 'other'")
    sv.work_once()
    assert tuple(con.execute("SELECT photo_id, det_id, x FROM user_labels").fetchone()) == (pid, None, None)


def test_the_list_is_the_owners_and_goes_when_done(tmp_path):
    sv, con, pid = fixed(tmp_path, False)
    sv.work_once()
    c = TestClient(create_app(sv))
    n = c.get("/api/v1/status", headers=A).json()["fixes_to_check"]
    assert n["photos"] == 1 and n["list"] == [{"photo_id": pid, "path": P}] and "Look at it" in n["note"]
    url = "/api/v1/status/fixes-to-check/seen"
    assert c.post(url, json={"photo_ids": [pid]}).status_code == 401
    assert c.post(url, headers=A, json={"photo_ids": [pid + 1]}).json()["fixes_to_check"] == n
    assert c.post(url, headers=A, json={"photo_ids": [pid]}).json() == {"fixes_to_check": None}
    assert db.get_meta(con, db.FIXES_META) is None
