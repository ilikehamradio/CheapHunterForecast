"""Things that aren't animals (statics.py, statics_web.py): what the owner marks "Not an animal" is remembered on that
camera and left out of new photos, older photos are only cleared after the owner looked, and an animal at that very
spot always counts."""
import json
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from chforecast import corrections, db, models, pipeline, recount, repeats, statics
from chforecast.api import create_app
from chforecast.service import Service

A = {"X-API-Token": "test-token"}
SPOT = (0.30, 0.40, 0.10, 0.12)                 # where the salt block is
T0 = datetime(2026, 10, 1, 8, 0)
RNG = np.random.default_rng(7)
BASE = RNG.normal(size=512)
BASE /= np.linalg.norm(BASE)
SIDE = RNG.normal(size=(40, 512))
SIDE -= np.outer(SIDE @ BASE, BASE)
SIDE /= np.linalg.norm(SIDE, axis=1, keepdims=True)


def look(cos, k=0):
    """An embedding exactly this alike (cosine) with the salt block's."""
    return pipeline.pack(cos * BASE + np.sqrt(1 - cos ** 2) * SIDE[k])


class Shots:
    """Photos with one box each, put straight in the database."""
    def __init__(self, con):
        self.con, self.n = con, 0

    def add(self, t, box=SPOT, vec=None, conf=0.8, label="doe", cam="cam", ir=0, flag=None):
        self.n += 1
        with self.con:
            self.con.execute("INSERT OR IGNORE INTO cameras (camera, name, created_at) VALUES (?, ?, '2026-01-01')",
                             (cam, cam.title()))
            pid = self.con.execute("INSERT INTO photos (path, size, status, camera, ts, ir, queued_at) VALUES "
                                   "(?, 1, 'done', ?, ?, ?, '')",
                                   (f"{cam}/{self.n}.jpg", cam, t.strftime(pipeline.ISO), ir)).lastrowid
            det = self.con.execute(
                "INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source, flag) VALUES "
                "(?, 'animal', ?, ?, ?, ?, ?, ?, 0.8, 'model', ?)", (pid, conf, *box, label, flag)).lastrowid
            if vec is not None:
                self.con.execute("INSERT INTO embeddings VALUES (?, ?)", (det, vec))
        return pid, det


@pytest.fixture
def svc(settings, source):
    settings.repeat_filter = False                # what the owner taught, on its own
    return Service(settings, source=source)


@pytest.fixture
def shots(svc):
    return Shots(svc.reader())


@pytest.fixture
def client(svc):
    return TestClient(create_app(svc))


def count(svc):
    recount.recount(svc.reader(), svc.settings, requeue=False)


def animals(svc):
    return {r[0] for r in svc.reader().execute("SELECT DISTINCT photo_id FROM sightings")}


def mark(client, pid):
    r = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": pid}, "label": "none"})
    assert r.status_code == 201, r.text
    return r.json()


def offer(client, **body):
    r = client.post("/api/v1/objects/offer", headers=A, json=body)
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------------------------ new photos
def found(client, c, wait=20):
    """What the page is offered after fix c, asking as it does."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        r = client.get(f"/api/v1/objects/offers/{c['same_id']}", headers=A).json()
        if r["state"] != "working":
            return r
        time.sleep(0.02)
    raise AssertionError("still working")


def marked(svc, shots, client, **kw):
    first = shots.add(T0, vec=look(1), **kw)
    count(svc)
    c = mark(client, first[0])
    svc.objects_now()
    return first, c


def test_new_photos_of_it_are_left_out(svc, shots, client):
    (pid, _), _ = marked(svc, shots, client)
    same = shots.add(T0 + timedelta(days=1), vec=look(0.97))
    count(svc)
    assert animals(svc) == set()
    flags = dict(svc.reader().execute("SELECT photo_id, flag FROM detections").fetchall())
    assert flags == {pid: None, same[0]: "object"}


@pytest.mark.parametrize("what", [
    {"vec": look(0.93, 1)},                                                  # beside it: as alike as a real raccoon got
    {"vec": look(0.90, 2)},                                                  # partly covering it
    {"vec": look(0.5, 3)},                                                   # bedded where it stands
    {"vec": look(0.99), "box": (0.24, 0.34, 0.24, 0.30)},                    # a box around both: much bigger
    {"vec": look(0.99), "box": (0.36, 0.40, 0.10, 0.12)},                    # next to it
    {"vec": look(0.99), "ir": 1},                                            # at night: only marked by day
    {"vec": look(0.99), "cam": "other"},                                     # another camera
    {"vec": None},                                                           # nothing to compare
    {"vec": b"\x00" * 1024}, {"vec": b"abc"}, {"vec": b"\xff\x7f" * 512},    # junk: zeros, cut short, infinite
    {"vec": pipeline.pack(np.ones(768))},                                    # from another model
])
def test_anything_less_than_certain_still_counts(svc, shots, client, what):
    marked(svc, shots, client)
    pid, _ = shots.add(T0 + timedelta(days=1), **what)
    count(svc)
    assert animals(svc) == {pid}


def test_night_asks_for_more(svc, shots, client):
    # real photos: a raccoon's tail in the dark is 0.944 alike with the bare ground there
    marked(svc, shots, client, ir=1)
    tail = shots.add(T0 + timedelta(days=1), vec=look(0.955, 1), ir=1)
    same = shots.add(T0 + timedelta(days=1), vec=look(0.97, 2), ir=1)
    count(svc)
    assert animals(svc) == {tail[0]} and same[0] not in animals(svc)


def test_a_deer_beside_it_in_the_same_photo_counts(svc, shots, client):
    marked(svc, shots, client)
    pid, _ = shots.add(T0 + timedelta(days=1), vec=look(0.98))
    con = svc.reader()
    with con:
        con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) VALUES "
                    "(?, 'animal', 0.9, 0.32, 0.2, 0.3, 0.5, 'buck', 0.9, 'model')", (pid,))
    count(svc)
    assert con.execute("SELECT label, count FROM sightings WHERE photo_id = ?", (pid,)).fetchall()[0][:] == ("buck", 1)


def test_an_animal_the_owner_pointed_out_there_wins(svc, shots, client):
    marked(svc, shots, client)
    con = svc.reader()
    v = 0.95 * BASE + np.sqrt(1 - 0.95 ** 2) * SIDE[4]
    deer, _ = shots.add(T0 + timedelta(days=1), vec=pipeline.pack(v))
    count(svc)
    assert animals(svc) == set()                          # wrongly left out: the owner says it's a doe
    r = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": deer}, "label": "doe"})
    assert r.status_code == 201
    like_it, _ = shots.add(T0 + timedelta(days=2), vec=pipeline.pack(v))
    count(svc)
    assert animals(svc) == {deer, like_it}
    assert con.execute("SELECT count(*) FROM static_objects").fetchone()[0] == 1


def test_none_never_spreads_by_look_alone():
    # the lookalikes (models.py) would call any box this alike "none", on every camera, without asking
    P = np.array([[0.9, 0.1]])
    E = models.make_examples([BASE], ["none"], ["doe", "none"])
    assert E is None and models.with_lookalikes(P, BASE[None], E, ["doe", "none"])[0, 0] == 0.9
    assert models.make_examples([BASE], ["doe"], ["doe", "none"]) is not None


def test_the_other_embedder_never_hides_by_itself(svc, shots, client):
    v = pipeline.pack(np.ones(768))
    first, _ = shots.add(T0, vec=v)
    older, _ = shots.add(T0 + timedelta(hours=5), vec=v)
    count(svc)
    c = mark(client, first)
    o = offer(client, correction_id=c["correction_id"])
    assert [x["photo_id"] for x in o["photos"]] == [older] and not o["photos"][0]["sure"]
    new, _ = shots.add(T0 + timedelta(days=1), vec=v)
    count(svc)
    assert animals(svc) == {older, new}


# ------------------------------------------------------------------------------------ the memory ends
def test_the_memory_runs_out_when_it_isnt_seen(svc, shots, client):
    marked(svc, shots, client)
    seen = [shots.add(T0 + timedelta(days=d), vec=look(0.98))[0] for d in (20, 40)]        # each within 30 days of one
    late = shots.add(T0 + timedelta(days=40 + statics.STALE_DAYS + 1), vec=look(0.98))[0]
    count(svc)
    assert animals(svc) == {late} and not set(seen) & animals(svc)


def test_a_moved_camera_starts_fresh_and_keeps_what_was_left_out(svc, shots, client):
    marked(svc, shots, client)
    before = shots.add(T0 + timedelta(days=1), vec=look(0.98))[0]
    count(svc)
    patch = lambda **kw: client.patch("/api/v1/cameras/cam", headers=A, json=kw).raise_for_status()  # noqa: E731
    ended = lambda: svc.reader().execute("SELECT ended_at FROM static_objects").fetchone()[0]        # noqa: E731
    patch(lat=36.07, lon=-84.87, facing=90)               # said for the first time: it was always there
    patch(lat=36.07001, lon=-84.87001, name="Creek")      # a step on the map, a new name
    assert ended() is None
    patch(facing=180)
    assert ended()
    after = shots.add(T0 + timedelta(days=2), vec=look(0.98))[0]
    count(svc)
    assert animals(svc) == {after} and before not in animals(svc)
    c = mark(client, after)                               # marked again: a new thing
    offer(client, correction_id=c["correction_id"])
    assert svc.reader().execute("SELECT count(*) FROM static_objects").fetchone()[0] == 2


def test_i_moved_this_camera(svc, shots, client):
    marked(svc, shots, client)
    assert client.post("/api/v1/objects/camera/cam/moved", headers=A).json() == {"ended": 1}
    assert client.post("/api/v1/objects/camera/cam/moved", headers=A).json() == {"ended": 0}
    assert client.post("/api/v1/objects/camera/nope/moved", headers=A).status_code == 404
    pid = shots.add(T0 + timedelta(days=1), vec=look(0.98))[0]
    count(svc)
    assert animals(svc) == {pid}


# ------------------------------------------------------------------------------------ older photos
def season(shots):
    """Three photos of the salt block, one with a raccoon at it, one of a deer bedded there; the first is marked."""
    first = shots.add(T0, vec=look(1))
    sure = shots.add(T0 + timedelta(days=1), vec=look(0.97))
    maybe = shots.add(T0 + timedelta(days=2), vec=look(0.89, 1))
    raccoon = shots.add(T0 + timedelta(days=3), vec=look(0.92, 2), label="raccoon")
    deer = shots.add(T0 + timedelta(days=4), vec=look(0.6, 3))
    return first, sure, maybe, raccoon, deer


def test_older_photos_are_offered_cleared_and_put_back(svc, shots, client):
    first, sure, maybe, raccoon, deer = season(shots)
    count(svc)
    c = mark(client, first[0])
    svc.objects_now()
    rest = {sure[0], maybe[0], raccoon[0], deer[0]}
    assert animals(svc) == rest                                            # nothing older goes without the owner
    o = offer(client, correction_id=c["correction_id"])
    assert o["total"] == 3 and [(x["photo_id"], x["sure"]) for x in o["photos"]] == [
        (sure[0], True), (raccoon[0], False), (maybe[0], False)]           # only the sure one is picked for the owner
    oid = o["photos"][0]["object_id"]
    r = client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": [sure[1], maybe[1]]})
    assert r.status_code == 201 and r.json()["photos"] == 2
    svc.objects_now()
    assert animals(svc) == {raccoon[0], deer[0]}
    count(svc)                                                             # a whole recount agrees
    assert animals(svc) == {raccoon[0], deer[0]}
    assert offer(client, object_id=oid)["total"] == 1                      # the raccoon, still not picked
    assert client.delete(f"/api/v1/objects/cleared/{r.json()['batch']}", headers=A).status_code == 204
    svc.objects_now()
    assert animals(svc) == rest
    assert client.delete(f"/api/v1/objects/cleared/{r.json()['batch']}", headers=A).status_code == 404


def test_the_fix_itself_remembers_and_offers(svc, shots, client):
    first, sure, *_ = season(shots)
    count(svc)
    t = time.monotonic()
    c = mark(client, first[0])
    assert time.monotonic() - t < 1
    assert "same" not in c
    r = found(client, c)
    assert r["state"] == "ready" and r["same"] == offer(client, correction_id=c["correction_id"])
    assert r["same"]["total"] == 3
    new = shots.add(T0 + timedelta(days=5), vec=look(0.98))[0]             # known at once: nothing ran in between
    count(svc)
    assert new not in animals(svc)
    r = client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": sure[0]}, "label": "doe"}).json()
    assert r["same_id"] is None and "same" not in r
    assert found(client, c) == {"state": "none"}                           # another fix came: not offered any more


def test_the_save_never_waits_for_the_search(svc, shots, client, monkeypatch):
    first, sure, *_ = season(shots)
    count(svc)
    go, stopped, real = threading.Event(), [], statics.offer

    def slow(con, s, ids, stop):
        go.wait(20)
        stopped.append(stop())
        return real(con, s, ids, stop)
    monkeypatch.setattr(statics, "offer", slow)
    t = time.monotonic()
    a = mark(client, first[0])
    b = mark(client, sure[0])
    assert time.monotonic() - t < 1
    get = lambda c: client.get(f"/api/v1/objects/offers/{c['same_id']}", headers=A).json()
    assert get(a) == {"state": "none"} and get(b) == {"state": "working"}  # only the newest fix's
    with svc.writer() as con:                                              # and the database is free meanwhile
        con.execute("INSERT INTO meta VALUES ('x', '1')")
    go.set()
    assert found(client, b)["same"]["total"] == 2 and get(a) == {"state": "none"}
    assert stopped[-1] is False and all(stopped[:-1])
    assert get({"same_id": 10 ** 30}) == get({"same_id": -1}) == {"state": "none"}


def test_a_search_that_fails_is_only_no_offer(svc, shots, client, monkeypatch):
    first, *_ = season(shots)
    count(svc)
    monkeypatch.setattr(statics, "offer", lambda *a: 1 / 0)
    assert found(client, mark(client, first[0])) == {"state": "none"}
    monkeypatch.setattr(svc.offers, "start", lambda *a: 1 / 0)
    assert mark(client, first[0])["same_id"] is None                       # saved all the same


def test_the_search_is_bounded_and_the_best_come_first(svc, shots, client, monkeypatch):
    first = shots.add(T0, vec=look(1))
    for i in range(1, 41):
        off = 0.001 * i
        shots.add(T0 + timedelta(hours=3 * i), box=(SPOT[0] + off, *SPOT[1:]), vec=look(0.97))
    count(svc)
    c = mark(client, first[0])
    assert found(client, c)["same"]["total"] == 40
    monkeypatch.setattr(statics, "OFFER_BOXES", 10)
    near = offer(client, correction_id=c["correction_id"])
    assert sorted(x["photo_id"] for x in near["photos"]) == list(range(2, 12))   # the closest to its place
    monkeypatch.setattr(statics, "OFFER_SECONDS", -1)
    assert offer(client, correction_id=c["correction_id"]) == {"total": 0, "photos": []}


def test_a_big_visit_saves_at_once_and_is_one_thing(svc, shots, client):
    rng = np.random.default_rng(1)
    for i in range(600):
        shots.add(T0 + timedelta(seconds=30 * i), box=tuple(np.array(SPOT) + rng.normal(size=4) * 0.002), vec=look(0.97, i % 40))
    old = [shots.add(T0 - timedelta(days=d), vec=look(0.98))[0] for d in (1, 2)]
    count(svc)
    vid = svc.reader().execute("SELECT visit_id FROM visits ORDER BY photos DESC LIMIT 1").fetchone()[0]
    t = time.monotonic()
    c = client.post("/api/v1/corrections", headers=A, json={"target": {"visit_id": vid}, "label": "none"}).json()
    assert time.monotonic() - t < 1 and c["photos"] == 600
    assert sorted(x["photo_id"] for x in found(client, c)["same"]["photos"]) == old
    con = svc.reader()
    assert con.execute("SELECT count(*) FROM static_objects").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM static_looks").fetchone()[0] == 600
    assert animals(svc) == set(old)


def test_places_agree_with_the_plain_overlap():
    rng = np.random.default_rng(2)
    a, b = rng.uniform(0.01, 0.5, (60, 4)), rng.uniform(0.01, 0.5, (300, 4))
    m = statics._ious(a, b)
    assert np.allclose(m, [[statics._iou(x, y) for y in b] for x in a], atol=1e-12)
    p = statics._Places()
    assert p.same(a[0]) is None
    for i, y in enumerate(b):
        p.add(i, y)
    for x in a:
        k = max(range(300), key=lambda i: statics._iou(b[i], x))
        assert p.same(x) == (k if statics._iou(b[k], x) >= statics.SAME_PLACE else None)


def test_rows_read_at_once_are_the_stored_ones(svc):
    con = svc.reader()
    con.execute("CREATE TABLE odd (n INTEGER, v)")
    vals = [None, 0, -7, 2 ** 62, 0.1, 1 / 3, 1e-320, 123456789.12345679, float("inf"), 0.1 + 0.2, "", "r1.5",
            "t'\"\\é\n", "null", b"\x00\xff"]
    con.executemany("INSERT INTO odd VALUES (?, ?)", list(enumerate(vals)))
    con.commit()
    got = [r["v"] for r in sorted(db.at_once(con, "SELECT * FROM odd WHERE n >= ?", (0,)), key=lambda r: r["n"])]
    assert got == vals and [type(x) for x in got] == [type(x) for x in vals]
    assert db.at_once(con, "SELECT * FROM odd WHERE n < 0") == []


def test_remove_counts_everything_again_and_stays_removed(svc, shots, client):
    first, sure, *_ = season(shots)
    count(svc)
    before = animals(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": [sure[1]]})
    svc.objects_now()
    assert client.delete(f"/api/v1/objects/{oid}", headers=A).status_code == 204
    svc.objects_now()
    svc.objects_now()
    assert animals(svc) == before - {first[0]}                             # the owner's own mark stays
    assert client.get("/api/v1/objects", headers=A).json() == {"cameras": []}
    assert client.delete(f"/api/v1/objects/{oid}", headers=A).status_code == 404
    new = shots.add(T0 + timedelta(days=5), vec=look(0.98))[0]
    count(svc)
    assert new in animals(svc)


def test_undoing_or_changing_the_mark_forgets_it(svc, shots, client):
    first, sure, *_ = season(shots)
    count(svc)
    before = animals(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": [sure[1]]})
    svc.objects_now()
    assert sure[0] not in animals(svc)
    assert client.delete(f"/api/v1/corrections/{c['correction_id']}", headers=A).status_code == 200
    svc.objects_now()
    assert animals(svc) == before
    assert svc.reader().execute("SELECT count(*) FROM static_looks").fetchone()[0] == 0
    c = mark(client, first[0])
    client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": first[0]}, "label": "buck"})
    svc.objects_now()
    assert svc.reader().execute("SELECT count(*) FROM static_objects").fetchone()[0] == 0


def test_a_photo_the_owner_fixed_isnt_offered_or_cleared(svc, shots, client):
    first, sure, *_ = season(shots)
    count(svc)
    client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": sure[0]}, "label": "doe"})
    c = mark(client, first[0])
    o = offer(client, correction_id=c["correction_id"])
    assert sure[0] not in {x["photo_id"] for x in o["photos"]}
    oid = o["photos"][0]["object_id"]
    assert client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": [sure[1]]}).status_code == 404


def test_clear_only_takes_boxes_at_that_spot_on_that_camera(svc, shots, client):
    first, *_ = season(shots)
    far = shots.add(T0 + timedelta(days=1), vec=look(0.99), box=(0.7, 0.1, 0.1, 0.12))
    other = shots.add(T0 + timedelta(days=1), vec=look(0.99), cam="other")
    count(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    url = f"/api/v1/objects/{oid}/clear"
    for ids, code in (([far[1]], 404), ([other[1]], 404), ([999999], 404), ([], 422), (["x"], 422),
                      ([10 ** 30], 422), (list(range(statics.MAX_CLEAR + 1)), 422)):
        assert client.post(url, headers=A, json={"det_ids": ids}).status_code == code, ids[:2]
    assert client.post("/api/v1/objects/9999/clear", headers=A, json={"det_ids": [1]}).status_code == 404
    assert offer(client, object_id=9999) == {"total": 0, "photos": []}
    assert client.post("/api/v1/objects/offer", headers=A, json={}).status_code == 422


def test_a_photo_processed_again_stays_cleared(svc, shots, client):
    first, sure, *_ = season(shots)
    count(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": [sure[1]]})
    con = svc.reader()
    with con:                                                              # its boxes are made anew
        con.execute("DELETE FROM detections WHERE photo_id = ?", (sure[0],))
        con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) VALUES "
                    "(?, 'animal', 0.8, ?, ?, ?, ?, 'doe', 0.8, 'model')", (sure[0], *SPOT))
    count(svc)
    assert sure[0] not in animals(svc)


# ------------------------------------------------------------------------------------ sparse and junk data
def test_a_photo_that_is_another_file_now_isnt_cleared(svc, shots, client):
    old = shots.add(T0 - timedelta(days=1), vec=look(0.99))
    marked(svc, shots, client)
    o = svc.reader().execute("SELECT object_id FROM static_objects").fetchone()[0]
    assert client.post(f"/api/v1/objects/{o}/clear", headers=A, json={"det_ids": [old[1]]}).status_code == 201
    svc.objects_now()
    assert old[0] not in animals(svc)
    with svc.reader() as con:
        pipeline.forget_labels(con, old[0], changed=True)
    count(svc)
    assert old[0] in animals(svc)                 # what was cleared was in the old file


@pytest.mark.parametrize("ts", ["0000-13-45T99:99:99", "9999-12-31T23:59:59", "junk", "1969-01-01T00:00:00"])
def test_a_date_no_camera_has_never_stops_the_counting(svc, shots, client, ts):
    (pid, _), c = marked(svc, shots, client)
    odd, new = shots.add(T0 + timedelta(days=1), vec=look(0.97)), shots.add(T0 + timedelta(days=2), vec=look(0.97))
    with svc.reader() as con:
        con.execute("UPDATE photos SET ts = ? WHERE photo_id = ?", (ts, odd[0]))
        con.execute("UPDATE static_looks SET ts = ?", (ts,))
    count(svc)
    offer(client, correction_id=c["correction_id"])
    with svc.reader() as con:
        con.execute("UPDATE static_looks SET ts = ?", (T0.strftime(pipeline.ISO),))
    count(svc)
    assert animals(svc) == set()
    assert dict(svc.reader().execute("SELECT photo_id, flag FROM detections"))[new[0]] == "object"


def test_no_look_or_no_size_never_hides_or_offers(svc, shots, client):
    bare = shots.add(T0, vec=None)
    flat = shots.add(T0 + timedelta(hours=3), box=(0.3, 0.4, 0.0, 0.0), vec=look(1))
    rest = shots.add(T0 + timedelta(days=1), vec=look(1))
    count(svc)
    for pid in (bare[0], flat[0]):
        assert offer(client, correction_id=mark(client, pid)["correction_id"]) == {"total": 0, "photos": []}
    svc.objects_now()
    assert animals(svc) == {rest[0]}
    con = svc.reader()
    with con:                                                              # a box with nothing in it (an old import)
        con.execute("UPDATE user_labels SET x = NULL, y = NULL, w = NULL, h = NULL")
        con.execute("DELETE FROM static_objects")
        con.execute("DELETE FROM static_looks")
    svc.objects_now()
    assert client.get("/api/v1/objects", headers=A).json()["cameras"] == []


def test_one_photo_on_the_camera(svc, shots, client):
    pid = shots.add(T0, vec=look(1), cam="solo")[0]
    count(svc)
    c = mark(client, pid)
    assert offer(client, correction_id=c["correction_id"])["total"] == 0
    cams = client.get("/api/v1/objects", headers=A).json()["cameras"]
    assert [(x["camera"], len(x["objects"])) for x in cams] == [("solo", 1)]
    o = cams[0]["objects"][0]
    assert (o["marked"], o["left_out"], o["more"], o["night"]) == (1, 0, 0, False)


def test_two_threads_remember_a_mark_once(svc, shots, client):
    pids = [shots.add(T0 + timedelta(hours=i), vec=look(1), box=(0.05 + 0.15 * (i % 6), 0.1 + 0.3 * (i // 6), 0.1, 0.1))[0] for i in range(12)]
    count(svc)
    for pid in pids:
        mark(client, pid)
    go = threading.Barrier(6)

    def run():
        con = db.connect(svc.settings.db_path)
        go.wait()
        statics.remember(con, svc.settings)
        con.close()
    ts = [threading.Thread(target=run) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    con = svc.reader()
    assert con.execute("SELECT count(*), count(DISTINCT label_id) FROM static_looks").fetchone()[:] == (12, 12)
    assert con.execute("SELECT count(*) FROM static_objects").fetchone()[0] == 12


def test_a_mark_on_something_else_is_another_thing(svc, shots, client):
    a = shots.add(T0, vec=look(1))
    b = shots.add(T0 + timedelta(days=1), vec=look(0.3), box=(0.7, 0.6, 0.1, 0.1))
    count(svc)
    for x in (a, b):
        mark(client, x[0])
    svc.objects_now()
    assert len(client.get("/api/v1/objects", headers=A).json()["cameras"][0]["objects"]) == 2


def test_the_photo_goes_away(svc, shots, client):
    first, sure, *_ = season(shots)
    count(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": [sure[1]]})
    con = svc.reader()
    with con:
        con.execute("DELETE FROM sightings")
        con.execute("DELETE FROM visits")
        con.execute("DELETE FROM photos WHERE photo_id IN (?, ?)", (first[0], sure[0]))
    svc.objects_now()
    o = client.get("/api/v1/objects", headers=A).json()["cameras"][0]["objects"][0]
    assert o["det_id"] is None
    new = shots.add(T0 + timedelta(days=5), vec=look(0.98))[0]             # what it looks like is still known
    count(svc)
    assert new not in animals(svc)


def test_share_keys_and_no_key_get_nothing(client):
    k = client.post("/api/v1/share-keys", headers=A, json={"label": "buddy", "scopes": ["forecast", "activity"]}).json()
    h = {"Authorization": "Bearer " + k["token"]}
    for method, path, body in [("get", "", None), ("post", "/offer", {"object_id": 1}), ("get", "/offers/1", None), ("post", "/1/clear", {"det_ids": [1]}),
                               ("delete", "/cleared/1", None), ("delete", "/1", None), ("post", "/camera/cam/moved", None)]:
        kw = {"json": body} if body else {}
        assert getattr(client, method)("/api/v1/objects" + path, headers=h, **kw).status_code == 403, path
        assert getattr(client, method)("/api/v1/objects" + path, **kw).status_code == 401, path


# ------------------------------------------------------------------------------------ speed, and the lock
def test_clearing_many_answers_at_once_and_never_holds_the_lock(svc, shots, client):
    first = shots.add(T0, vec=look(1))
    ids = [shots.add(T0 + timedelta(hours=3 * i), vec=look(0.97))[1] for i in range(1, 301)]
    count(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    t = time.monotonic()
    assert client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": ids}).json()["photos"] == 300
    assert time.monotonic() - t < 1
    waits, done = [], threading.Event()

    def other():                                                           # another write, again and again meanwhile
        con = db.connect(svc.settings.db_path)
        while not done.is_set():
            t = time.monotonic()
            with con:
                con.execute("INSERT INTO meta VALUES ('x', '1') ON CONFLICT(key) DO UPDATE SET value = '1'")
            waits.append(time.monotonic() - t)
            time.sleep(0.01)
        con.close()
    th = threading.Thread(target=other)
    th.start()
    try:
        assert svc.objects_now() == 300
    finally:
        done.set()
        th.join()
    assert max(waits) < 1 and animals(svc) == set()


def test_a_restart_goes_on_where_it_stopped(svc, shots, client):
    first = shots.add(T0, vec=look(1))
    ids = [shots.add(T0 + timedelta(days=i), vec=look(0.97))[1] for i in range(1, 60)]
    count(svc)
    c = mark(client, first[0])
    oid = offer(client, correction_id=c["correction_id"])["photos"][0]["object_id"]
    client.post(f"/api/v1/objects/{oid}/clear", headers=A, json={"det_ids": ids})
    con, calls = svc.reader(), []
    statics.settle(con, svc.settings, stop=lambda: calls.append(1) or len(calls) > 2)      # stopped after one batch
    left = json.loads(db.get_meta(con, statics.PENDING_META))
    assert 0 < len(left) < 59 and animals(svc)
    assert svc.objects_now() == len(left) and animals(svc) == set()
    with con:
        db.set_meta(con, statics.PENDING_META, "{broken")
    assert svc.objects_now() == 0


# ------------------------------------------------------------------------------------ upgrades and backups
def test_an_older_database_gets_the_tables(tmp_path):
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("DROP TABLE static_looks")
        con.execute("DROP TABLE static_objects")
        con.execute("UPDATE meta SET value = '18' WHERE key = 'schema_version'")
        Shots(con).add(T0, vec=look(1))
    con.close()
    con = db.init(path)
    assert {"static_looks", "static_objects"} <= db._tables(con) and statics.hidden(con) == set()
    con.close()


# ------------------------------------------------------------------------------------ the automatic filter's second rule
def filler(shots, days, per_day=8, skip=()):
    """Photos with nothing in them, so a share of the camera's photos can be told."""
    for d in range(days):
        for h in range(per_day):
            shots.add(T0 + timedelta(days=d, hours=2 * h, minutes=45), box=(0.8, 0.8, 0.05, 0.05), vec=None, conf=0.2, label=None)


def test_a_stump_boxed_now_and_then_is_a_repeat(svc, shots):
    filler(shots, 5)
    weak = [shots.add(T0 + timedelta(days=d, hours=6), vec=look(0.98, d), conf=0.35) for d in range(5)]
    weak += [shots.add(T0 + timedelta(days=d, hours=10), vec=look(0.98, 9 + d), conf=0.35) for d in range(5)]
    strong = shots.add(T0 + timedelta(days=2, hours=3), vec=look(0.98, 20), conf=0.7)
    raccoon = shots.add(T0 + timedelta(days=2, hours=13), vec=look(0.92, 21), conf=0.7, label="raccoon")
    bare = shots.add(T0 + timedelta(days=2, hours=15), vec=None, conf=0.7)
    found = repeats.find(svc.reader(), svc.settings)
    assert strong[1] in found and not {raccoon[1], bare[1]} & found
    assert weak[0][0]


def test_deer_that_feed_in_one_spot_are_no_repeat(svc, shots):
    filler(shots, 5)
    deer = [shots.add(T0 + timedelta(days=d, hours=h), vec=look(0.98, d), conf=0.85) for d in range(5) for h in (6, 10)]
    assert not {d for _, d in deer} & repeats.find(svc.reader(), svc.settings)


# ------------------------------------------------------------------------------------ the web page (same.js)
def test_only_photos_on_the_screen_are_picked_and_nothing_is_cleared_unseen():
    if not shutil.which("node"):
        pytest.skip("no node")
    web = Path(statics.__file__).parent / "webapp"
    js = ("global.window = {}; global.document = {}; require(" + json.dumps(str(web / "same.js")) + ");"
          "const s = window.chfSame, l = [...Array(9)].map((_, i) => ({det_id: i, photo_id: i, ts: '2026-11-01T06:0' + i + ':00', sure: i < 8}));"
          "const few = s.html({list: l, total: 9, all: false, picked: new Set([0, 1])}, true), all = s.html({list: l, total: 9, all: true, picked: new Set()}, false);"
          "const bad = s.listHtml([{camera: 'a', name: '<b>x</b>', objects: [{object_id: 1, det_id: null, since: null, last: null, marked: 1, left_out: 0, more: 1, night: true, ended_at: null}]}]);"
          "console.log(JSON.stringify([few, all, bad, s.listHtml([])]))")
    few, every, bad, empty = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert few.count("samepick") == 6 and few.count(chr(34) + "btn sameopen") == 6 and "linkbtn" not in few and "Show all 9" in few and "Clear 2 photos" in few and "Not sure" not in few
    assert every.count("samepick") == 9 and "Not sure about these" in every and "Pick photos to clear" in every
    assert "disabled" in every and "sameopen" not in every
    assert "<b>x</b>" not in bad and "1 photo may show it too. See it" in bad and "<img" not in bad and "null" not in bad
    assert "Nothing yet" in empty
    # its small picture opens the whole photo; a thing without one has nothing to open
    assert "samepic" in bad and '<button type="button" class="samepic"' not in bad


def test_a_things_small_picture_opens_the_whole_photo():
    """same.js and teach.js large(): opens on the small picture, the whole one takes its place, a photo that can't be
    opened is said there; closed by its button or by Back, the focus goes back, and the page's own Back isn't touched."""
    if not shutil.which("node"):
        pytest.skip("no node")
    web = Path(statics.__file__).parent / "webapp"
    js = r"""
const vm = require("vm"), fs = require("fs"), log = [], pops = []; let made = [], box = null, steps = 0;
const tip = {textContent: "how", setAttribute() {}}, pic = {src: ""};
const w = {addEventListener: (k, f) => k === "popstate" && pops.push(f), chfToast: {}, chfZoom: {
  open(from) { box = from; pic.src = from.src; }, close() { const b = box; box = null; if (b && b.isConnected) b.focus(); }}};
const pop = () => { let stopped = false; pops.forEach(f => f({stopImmediatePropagation() { stopped = true; }})); return stopped; };
const env = {window: w, document: {getElementById: () => null, querySelector: q => q.includes("zoomtip") ? tip : pic}, setTimeout: f => f(), Image: class { constructor() { made.push(this); } },
  history: {pushState() { steps++; }, back() { steps--; log.push("pop stopped " + pop()); }}};
const c = vm.createContext(env); vm.runInContext(fs.readFileSync(TEACH, "utf8"), c); vm.runInContext(fs.readFileSync(SAME, "utf8"), c);
const back = {isConnected: true, focus() { log.push("focus"); }}, open = () => w.chfTeach.large("small", "whole", "The whole photo", back, "bad");
open(); log.push([pic.src, tip.textContent, steps]); made[0].onload(); log.push([pic.src, tip.textContent]); w.chfZoom.close(); log.push(steps);
open(); made[1].onerror(); log.push([pic.src, tip.textContent]); steps--; log.push("back stopped " + pop(), !!box, tip.textContent);
made[1].onload(); log.push(pic.src, "page back stopped " + pop());
log.push(w.chfSame.listHtml([{camera: "a", name: "x", objects: [{object_id: 1, det_id: 7, marked: 1, left_out: 0, more: 0}]}]).match(/<button[^>]*samepic[^>]*><img[^>]*>/)[0]);
console.log(JSON.stringify(log));
""".replace("TEACH", json.dumps(str(web / "teach.js"))).replace("SAME", json.dumps(str(web / "same.js")))
    log = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert log[:5] == [["small", "Loading…", 1], ["whole", "how"], "focus", "pop stopped true", 0]
    assert log[5:10] == [["small", "bad"], "focus", "back stopped true", False, "how"]
    assert log[10:12] == ["small", "page back stopped false"]                 # a late answer changes nothing
    assert 'aria-label="See the whole photo of thing 1"' in log[12] and "crop/7?view=small" in log[12]


def test_the_page_asks_for_the_offer_behind_the_save():
    """Ready after a while: shown. Another fix, the owner gone, a server that can't say, or never ready: nothing."""
    if not shutil.which("node"):
        pytest.skip("no node")
    web = Path(statics.__file__).parent / "webapp"
    js = """
const vm = require("vm"), src = require("fs").readFileSync(FILE, "utf8");
async function run(answers, saved, opts = {}) {
  let now = 0, asks = 0, shown = 0;
  const host = {isConnected: true, getClientRects: () => opts.hidden ? [] : [1], after() { shown++; }};
  const el = {setAttribute() {}, querySelector: () => ({}), querySelectorAll: () => []};
  const w = {chfFix: {isOpen: () => false}, chfToast: {send: async () => { asks++; if (opts.on) opts.on(asks, w, host);
    const a = answers[Math.min(asks, answers.length) - 1]; if (a === "fail") throw new Error("x"); return a; }}};
  vm.runInNewContext(src, {window: w, document: {createElement: () => el}, Date: class extends Date { static now() { return now; } }, Set, Object, Promise,
    setTimeout: (f, ms) => { now += ms; setImmediate(f); }});
  await w.chfSame.offer(saved, host, {});
  return [asks, shown];
}
const same = {total: 1, photos: [{det_id: 1, photo_id: 1, object_id: 1, ts: "2026-11-01T06:00:00", sure: true}]};
const W = {state: "working"}, R = {state: "ready", same};
(async () => console.log(JSON.stringify([
  await run([W, W, R], {same_id: 5}), await run([W], {same_id: 5}), await run([{state: "none"}], {same_id: 5}),
  await run(["fail"], {same_id: 5}), await run([], {same_id: null}), await run([], {}), await run([], {same}),
  await run([W, R], {same_id: 5}, {on: (n, w) => n === 2 && w.chfSame.cancel()}),
  await run([W, R], {same_id: 5}, {on: (n, w, h) => { if (n === 2) h.isConnected = false; }}),
  await run([R], {same_id: 5}, {hidden: true})])))();
""".replace("FILE", json.dumps(str(web / "same.js")))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [[3, 1], [20, 0], [1, 0], [1, 0], [0, 0], [0, 0], [0, 1], [2, 0], [2, 0], [0, 0]]
    fix = (web / "fixanimal.js").read_text()
    assert fix.index("window.chfSame.cancel()") < fix.index('send("api/v1/corrections"')


# --------------------------------------------------------------------------- many things at once
def _slow_hidden(con):
    """hidden() one thing and one box at a time: what it has to equal."""
    out = set()
    for looks in statics._looks(con).values():
        cam, end = looks[0]["camera"], looks[0]["ended_photo"]
        boxes = con.execute("SELECT d.*, p.ts, p.ir, e.vec FROM detections d JOIN photos p USING (photo_id) LEFT JOIN "
                            f"embeddings e USING (det_id) WHERE p.camera = ? AND p.status = 'done' AND {db.TS_OK} AND "
                            "d.cat = 'animal' AND d.label IS NOT NULL", (cam,)).fetchall()
        for k in looks:
            if k["label_id"] is None:
                out |= {r["det_id"] for r in boxes if r["photo_id"] == k["photo_id"]
                        and statics._iou(statics._box(k), statics._box(r)) >= statics.SAME_BOX}
        seen, same, others = [k for k in looks if k["vec"] is not None], [], statics._animals(con, cam)
        for r in boxes:
            v = statics._vec(r["vec"])
            if v is None or (end is not None and r["photo_id"] > end):
                continue
            c = statics._best(r, v, [k for k in seen if k["after_photo"] < r["photo_id"]], statics.AUTO_PLACE)
            if c >= statics._bars(v, r)[0] and c > statics._like_animal(r, v, others):
                same.append(r)
        out |= {r["det_id"] for r in statics._not_stale(same, [k["ts"] for k in looks if db.usable_ts(k["ts"])])}
    return out


def test_many_things_at_once_are_told_apart_as_one_by_one(svc, shots):
    """A long visit marked "Not an animal" leaves hundreds of things: all are looked for in one pass, with the answer
    each would get by itself."""
    con, s, rnd = svc.reader(), svc.settings, np.random.default_rng(3)
    spots = [(float(x), float(y), 0.1, 0.12) for x, y in rnd.uniform(0, 0.8, (30, 2))]

    def shoot(n, day):
        out = []
        for i in range(n):
            x, y, w, h = spots[rnd.integers(30)]
            box = (x + float(rnd.normal(0, 0.012)), y + float(rnd.normal(0, 0.012)), w, h)
            t = T0 + timedelta(days=day, minutes=int(rnd.integers(0, 40 * 1440)) if day else i)
            vec = look(float(rnd.choice([1, 0.999, 0.99, 0.985, 0.97, 0.9])), int(rnd.integers(3)))
            out.append(shots.add(t, box, None if rnd.random() < 0.05 else vec, cam=str(rnd.choice(["cam", "two"])),
                                 ir=int(rnd.random() < 0.4)))
        return out
    first = shoot(120, 0)
    for i in range(0, 120, 8):
        corrections.apply(con, s, svc.classifier, {"photo_id": first[i][0]}, "raccoon" if i % 40 == 0 else "none")
    with con:
        statics.end_camera(con, s, "two")
    for i in range(4, 60, 8):
        corrections.apply(con, s, svc.classifier, {"photo_id": first[i][0]}, "none")
    shoot(900, 1)
    shots.add(T0 + timedelta(days=9), spots[0], look(0.99))
    with con:                                    # junk: a time no camera has, an embedding of another size
        con.execute("UPDATE photos SET ts = '0001-01-01T00:00:00' WHERE photo_id = 500")
        con.execute("UPDATE embeddings SET vec = ? WHERE det_id = 510", (look(0.99)[:512],))
    things = [r[0] for r in con.execute("SELECT object_id FROM static_objects")]
    offered = [statics.offer(con, s, [o]) for o in things]
    clear = next((o, f["photos"]) for o, f in zip(things, offered) if f["total"] > 3)
    statics.clear(con, s, clear[0], [p["det_id"] for p in clear[1][:3]])
    want = _slow_hidden(con)
    assert len(things) > 15 and len(want) > 40
    assert statics.hidden(con) == want
    some = set(range(300, 800))
    of = {r[0] for r in con.execute("SELECT det_id FROM detections WHERE photo_id BETWEEN 300 AND 799")}
    assert statics.hidden(con, some) == want & of
    count(svc)                                   # the whole recount flags the very same boxes
    assert {r[0] for r in con.execute("SELECT det_id FROM detections WHERE flag = 'object'")} == want
    rows = {o["object_id"]: o for c in statics.listing(con, s) for o in c["objects"]}
    assert {o: rows[o]["more"] for o in things} == {o: statics.offer(con, s, [o])["total"] for o in things}
    assert sum(o["more"] for o in rows.values()) > 0 and sum(o["left_out"] for o in rows.values()) > 40


def test_a_whole_recount_looks_for_the_things_once_unless_the_owner_changes_them(svc, shots, monkeypatch):
    con, s = svc.reader(), svc.settings
    pid, _ = shots.add(T0, vec=look(0.99))
    corrections.apply(con, s, svc.classifier, {"photo_id": pid}, "none")
    for i in range(1600):
        shots.add(T0 + timedelta(minutes=30 * (i + 1)), vec=look(0.99) if i % 2 else None)
    n, real = [], statics.hidden
    monkeypatch.setattr(statics, "hidden", lambda *a: n.append(1) or real(*a))
    count(svc)
    assert len(n) == 1
    # the owner takes the thing back while a recount is on its way: the photos after that count
    chunks, marks = recount._chunks, statics.stamp

    def taken_back(con):
        if len(n) == 2 and not con.execute("SELECT 1 FROM static_objects WHERE removed_at IS NOT NULL").fetchone():
            statics.remove(con, s, 1)
        return marks(con)
    monkeypatch.setattr(statics, "stamp", taken_back)
    assert chunks is recount._chunks
    count(svc)
    assert len(n) == 3
    count(svc)
    assert not con.execute("SELECT 1 FROM detections WHERE flag = 'object'").fetchone()
