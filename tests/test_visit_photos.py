"""Every photo of a visit (the season log's cards): how many a visit has, the list the photo viewer opens, and a fix of
one of them. The case behind it: a buck at 12:24 AM that the model took for a doe, inside a visit of does. Its card
opened only its best photo (a doe), so the buck couldn't be found or fixed, and a fix of the visit made every doe one."""
import json
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import access, corrections, pipeline
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
NIGHT = datetime(2026, 11, 14, 0, 15)
ACK = {"accept": True, "version": access.PHOTOS_DISCLAIMER_VERSION}


def photo(con, name, ts, boxes, cam="creek", persons=0):
    pid = con.execute("INSERT INTO photos (path, size, status, camera, profile, cam_time, ts, ir, persons, queued_at, "
                      "processed_at) VALUES (?, 1, 'done', ?, 'x', ?, ?, 0, ?, '2026-11-14T12:00:00', '2026-11-14T12:00:00')",
                      (name, cam, ts.strftime(pipeline.ISO), ts.strftime(pipeline.ISO), persons)).lastrowid
    for i, (label, prob) in enumerate(boxes):
        con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                    "VALUES (?, 'animal', 0.9, ?, 0.3, ?, 0.1, ?, ?, 'model')",
                    (pid, 0.1 * i, 0.09 - 0.002 * i, label, prob))
    return pid


@pytest.fixture
def sv(service):
    con = service.reader()
    m = lambda n: NIGHT + timedelta(minutes=n)  # noqa: E731
    with con:
        for cam in ("creek", "ridge"):
            con.execute("INSERT INTO cameras (camera, name, created_at) VALUES (?, ?, '2026-11-01T00:00:00')",
                        (cam, cam.title()))
        service.ids = {
            "d1": photo(con, "creek/1.jpg", m(0), [("doe", 0.97)] * 4), "d2": photo(con, "creek/2.jpg", m(3), [("doe", 0.9)] * 2),
            "d3": photo(con, "creek/3.jpg", m(5), [("doe", 0.95)]), "d4": photo(con, "creek/4.jpg", m(7), [("doe", 0.92)]),
            "buck": photo(con, "creek/5.jpg", m(9), [("doe", 0.8)]),
            # in the same minutes, but not of the visit: nothing in it, and a person
            "empty": photo(con, "creek/6.jpg", m(4), [("none", 0.9)]), "person": photo(con, "creek/7.jpg", m(6), [], persons=1)}
    corrections.recount_around(con, service.settings, list(service.ids.values()))
    return service


@pytest.fixture
def client(sv):
    return TestClient(create_app(sv), raise_server_exceptions=False)


def log(client, h=A):
    r = client.get("/web/api/season", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["log"]


def listed(client, v, labels, h=A):
    """What the viewer lists for a season log row, by the page's own rules (plain.js visitQuery)."""
    end = (datetime.fromisoformat(v[1]) + timedelta(seconds=1)).isoformat()
    r = client.get("/api/v1/sightings", headers=h, params={"from": v[0], "to": end, "cameras": v[3], "limit": 10000})
    assert r.status_code == 200, r.text
    return sorted({x["photo_id"] for x in r.json() if x["label"] in labels and x.get("photo_id")})


def fix(client, **body):
    r = client.post("/api/v1/corrections", headers=A, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def key(client, *scopes, **more):
    r = client.post("/api/v1/share-keys", headers=A, json={"label": "buddy", "scopes": ["forecast", *scopes], **more,
                                                           **({"photos_ack": ACK} if "photos" in scopes else {})})
    assert r.status_code in (200, 201), r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


# --------------------------------------------------------------------------- the owner's night
def test_the_owners_buck(client, sv):
    ids = sv.ids
    doe, = log(client)["doe"]
    assert doe[:4] == ["2026-11-14T00:15:00", "2026-11-14T00:24:00", 4, "creek"] and doe[8] == 5
    assert doe[4] != ids["buck"]                                  # all its card ever opened: another photo
    assert listed(client, doe, ["doe"]) == sorted(ids[k] for k in ("d1", "d2", "d3", "d4", "buck"))
    fix(client, target={"photo_id": ids["buck"], "from": "doe"}, label="buck")
    after = log(client)
    (doe,), (buck,), (deer,) = after["doe"], after["buck"], after["deer_all"]
    assert (doe[0], doe[1], doe[2], doe[8]) == ("2026-11-14T00:15:00", "2026-11-14T00:22:00", 4, 4)
    assert (buck[0], buck[2], buck[4], buck[8]) == ("2026-11-14T00:24:00", 1, ids["buck"], 1)
    assert (deer[0], deer[1], deer[8]) == ("2026-11-14T00:15:00", "2026-11-14T00:24:00", 5)
    con = sv.reader()
    assert {r[0] for r in con.execute("SELECT label FROM sightings WHERE photo_id != ?", (ids["buck"],))} == {"doe"}


def test_only_the_visits_photos_are_counted(client, sv):
    v, = log(client)["deer_all"]
    got = listed(client, v, ["buck", "doe", "deer", "fawn"])
    assert len(got) == v[8] == 5 and sv.ids["empty"] not in got and sv.ids["person"] not in got
    # one the owner says is nothing isn't in it any more
    fix(client, target={"photo_id": sv.ids["d2"], "from": "doe"}, label="none")
    v, = log(client)["deer_all"]
    assert v[8] == 4 and sv.ids["d2"] not in listed(client, v, ["doe"])


def test_two_animals_in_one_photo_are_one_photo(client, sv):
    con = sv.reader()
    with con:
        pid = photo(con, "ridge/1.jpg", NIGHT + timedelta(days=1), [("doe", 0.9), ("doe", 0.9), ("buck", 0.9)], "ridge")
    corrections.recount_around(con, sv.settings, [pid])
    got = log(client)
    assert [got[g][-1][8] for g in ("doe", "buck", "deer_all")] == [1, 1, 1]


def test_a_visit_over_two_cameras(client, sv):
    con = sv.reader()
    with con:
        pid = photo(con, "ridge/1.jpg", NIGHT + timedelta(minutes=2), [("doe", 0.9)], "ridge")
    corrections.recount_around(con, sv.settings, [pid])
    v, = log(client)["doe"]
    assert v[3] == "creek,ridge" and v[8] == 6 and pid in listed(client, v, ["doe"])


# --------------------------------------------------------------------------- share keys
def test_a_key_without_photos_learns_nothing_new(client, sv):
    h = key(client, "activity")
    rows = log(client, h)["doe"]
    assert [len(v) for v in rows] == [8] and rows[0][4] is None   # as before: no photo, and no count of them
    r = client.get("/api/v1/sightings", headers=h).json()
    assert r and not any("photo_id" in x for x in r)
    assert not any(log(client, key(client)).values())             # forecast only: no history at all
    assert client.get("/api/v1/sightings", headers=key(client)).status_code == 403


def test_a_key_with_photos_counts_only_what_it_may_open(client, sv):
    ids, h, con = sv.ids, key(client, "activity", "photos"), sv.reader()
    may = lambda pid: client.get(f"/web/api/photos/{pid}/thumb", headers=h).status_code != 403  # noqa: E731
    v, = log(client, h)["doe"]
    assert v[8] == 5 and len(listed(client, v, ["doe"], h)) == 5
    # a person at the edge of one of them: held back, so not counted and not listed, and nothing says one is missing
    with con:
        con.execute("UPDATE photos SET persons = 1 WHERE photo_id = ?", (ids["d2"],))
    v, = log(client, h)["doe"]
    got = listed(client, v, ["doe"], h)
    assert v[8] == len(got) == 4 and ids["d2"] not in got and not may(ids["d2"]) and all(map(may, got))
    assert log(client)["doe"][0][8] == 5                          # the owner still sees all five
    # its best photo held back too: the card shows the best of the rest, with that photo's own numbers
    best = v[4]
    with con:
        con.execute("UPDATE photos SET persons = 1 WHERE photo_id = ?", (best,))
    v, = log(client, h)["doe"]
    got = listed(client, v, ["doe"], h)
    assert best not in got and v[4] in got and may(v[4]) and v[8] == len(got) == 3
    sure = {r["photo_id"]: r["confidence"] for r in rows(client, "sightings", h)}
    assert v[5] == round(max(sure.values()), 2) == round(sure[v[4]], 2) and v[6] == "model"


def test_the_season_log_of_a_key_has_the_visit_but_nothing_of_a_photo_held_back(client, sv):
    ids, h, text = sv.ids, key(client, "activity", "photos"), key(client, "activity")
    season = lambda k: client.get("/web/api/season", headers=k).json()  # noqa: E731
    owner, con = season(A), sv.reader()
    assert owner["tiles"]["photos"] == 7 and season(h)["tiles"]["photos"] == 6      # one has a person in it
    assert "photos" not in season(text)["tiles"] and season(text)["tiles"]["visits"] == owner["tiles"]["visits"]
    assert season(h)["log"] == {g: [[*v[:6], "model", *v[7:]] for v in vs] for g, vs in owner["log"].items()}
    # the owner's word holds its best photo back: another one shows, checked ones first, in every group it's in
    fix(client, target={"photo_id": ids["d4"]}, label="doe")
    assert log(client, h)["doe"][0][4] == ids["d4"] and log(client, h)["doe"][0][6] == "checked"
    with con:
        con.execute("UPDATE photos SET persons = 1 WHERE photo_id = ?", (ids["d4"],))
    now = season(h)
    assert [now["log"][g][0][4] != ids["d4"] and now["log"][g][0][8] for g in ("doe", "deer_all")] == [4, 4]
    assert now["log"]["doe"][0][6] == "model" and now["tiles"]["photos"] == 5
    assert str(ids["d4"]) not in {str(v[4]) for vs in now["log"].values() for v in vs}
    # nothing left to open: the visit stays, without a photo or a count
    before = season(A)
    with con:
        con.execute("UPDATE photos SET persons = 1")
    v, = season(h)["log"]["doe"]
    assert v[:4] == before["log"]["doe"][0][:4] and v[4] is None and v[8] is None and season(h)["tiles"]["photos"] == 0
    assert season(A)["log"] == before["log"] and season(A)["tiles"] == before["tiles"]


def rows(client, what, h=A, **params):
    r = client.get("/api/v1/" + what, headers=h, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_key_cant_tell_that_a_photo_is_held_back(client, sv):
    """What a key gets with a person in some photos is exactly what it would get had those photos never been taken."""
    ids, h, text = sv.ids, key(client, "activity", "photos"), key(client, "activity")
    owner = rows(client, "visits"), rows(client, "sightings")
    assert owner[0][0]["photos"] == 5 and rows(client, "visits", h) == owner[0] and rows(client, "sightings", h) == owner[1]
    assert "photos" not in rows(client, "visits", text)[0] and "photo_id" not in rows(client, "visits", text)[0]
    con = sv.reader()
    best = owner[0][0]["photo_id"]
    held = {best, ids["d1"], ids["buck"]}                  # its best photo, its first (four does at once) and its last
    with con:
        con.executemany("UPDATE photos SET persons = 1 WHERE photo_id = ?", [(x,) for x in held])
    assert (rows(client, "visits"), rows(client, "sightings")) == owner        # the owner's answers: as they were
    v, = rows(client, "visits", h)
    s = rows(client, "sightings", h)
    left = {ids[k] for k in ("d1", "d2", "d3", "d4", "buck")} - held
    assert {x["photo_id"] for x in s} == left and v["photo_id"] in left and v["photos"] == len(left)
    assert (v["start_ts"], v["end_ts"]) == (min(x["ts"] for x in s), max(x["ts"] for x in s))
    assert v["animals_max"] == {"doe": max(x["count"] for x in s)} and v["does"] == v["animals_max"]["doe"]
    # a short list isn't shorter for them either
    assert len(rows(client, "sightings", h, limit=2)) == 2
    # nothing in the text of either answer for a key without photos changed, and no count
    assert all("photos" not in x and "photo_id" not in x for x in rows(client, "visits", text))
    # every photo of the visit held back: neither lists it
    with con:
        con.execute("UPDATE photos SET persons = 1")
    assert rows(client, "visits", h) == rows(client, "sightings", h) == [] and rows(client, "visits", h, limit=1) == []
    assert (rows(client, "visits"), rows(client, "sightings")) == owner


def test_a_vehicle_or_the_owners_word_holds_a_photo_back_too(client, sv):
    ids, h, con = sv.ids, key(client, "activity", "photos"), sv.reader()
    with con:
        con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES (?, 'vehicle', 0.35, .1, .1, .2, .2)",
                    (ids["d2"],))
    det = con.execute("SELECT min(det_id) FROM detections WHERE photo_id = ?", (ids["d1"],)).fetchone()[0]
    fix(client, target={"photo_id": ids["d1"], "det_ids": [det]}, label="person")       # three does are left in it
    assert {ids["d1"], ids["d2"]} <= {x["photo_id"] for x in rows(client, "sightings")}
    assert {x["photo_id"] for x in rows(client, "sightings", h)} == {ids[k] for k in ("d3", "d4", "buck")}
    assert rows(client, "visits", h)[0]["photos"] == 3 and rows(client, "visits")[0]["photos"] == 5


def test_a_photo_fixed_to_a_person_is_gone_for_a_key(client, sv):
    h = key(client, "activity", "photos")
    fix(client, target={"photo_id": sv.ids["d3"]}, label="person")
    v, = log(client, h)["doe"]
    assert v[8] == 4 and sv.ids["d3"] not in listed(client, v, ["doe"], h)


def test_a_key_for_one_property_counts_only_its_cameras(client, sv):
    con = sv.reader()
    r = client.post("/api/v1/properties", headers=A, json={"name": "South place", "lat": 33.30, "lon": -108.45})
    assert r.status_code in (200, 201), r.text
    south = r.json()["property_id"]
    with con:
        con.execute("UPDATE cameras SET property_id = ? WHERE camera = 'ridge'", (south,))
        pid = photo(con, "ridge/1.jpg", NIGHT + timedelta(minutes=2), [("doe", 0.9)], "ridge")
    corrections.recount_around(con, sv.settings, [pid])
    assert sorted((v[3], v[8]) for v in log(client)["doe"]) == [("creek", 5), ("ridge", 1)]     # a visit is one property's
    v, = log(client, key(client, "activity", "photos", properties=[south]))["doe"]
    assert (v[3], v[4], v[8]) == ("ridge", pid, 1)
    v, = log(client, key(client, "activity", "photos", properties=[1]))["doe"]
    assert (v[3], v[8]) == ("creek", 5)


# --------------------------------------------------------------------------- a very long visit
def test_a_visit_of_1200_photos_is_fast(client, sv):
    con, start = sv.reader(), NIGHT + timedelta(days=2)
    with con:
        pids = [photo(con, f"creek/long{i}.jpg", start + timedelta(seconds=20 * i), [("doe", 0.9)]) for i in range(1200)]
    corrections.recount_around(con, sv.settings, pids)
    h = key(client, "activity", "photos")
    v = log(client)["doe"][-1]
    assert v[8] == 1200 and log(client, h)["doe"][-1][8] == 1200
    t = time.monotonic()
    assert listed(client, v, ["doe"]) == sorted(pids)
    fix(client, target={"photo_id": pids[600], "from": "doe"}, label="buck")
    took = time.monotonic() - t
    assert took < 5, took                                         # about 0.1 s each; room for a busy computer
    after = log(client)
    assert (after["doe"][-1][8], after["buck"][-1][8], after["deer_all"][-1][8]) == (1199, 1, 1200)


# --------------------------------------------------------------------------- the page's own part (plain.js)


# --------------------------------------------------------------------------- the viewer and the cards behind it (app.js)


def run_js(js: str):
    if not shutil.which("node"):
        pytest.skip("needs node")
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)
