"""What "Wrong animal?" is about: the card and the picker always mean the same animal, the picker says whether a fix
covers one photo or the whole visit, and a choice is off ("now") only when everything the fix covers counts as it
already (corrections.look, webapp/fixanimal.js). The case behind it: a photo with turkeys in which the model called one
bird a doe makes two season-log cards, "Doe" and "7 turkeys at once", with the same time and camera; the Doe card's
picker showed the turkeys', with Turkey off, so the owner couldn't fix it."""
import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import corrections, db, pipeline, web
from chforecast.api import create_app

A = {"X-API-Token": "test-token"}
WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
T0 = datetime(2026, 11, 7, 8, 0)
T1 = T0 + timedelta(days=1)


def photo(con, name, ts, boxes, cam="creek", status="done"):
    """A processed photo with these boxes: [(label, prob)] side by side, biggest first."""
    pid = con.execute("INSERT INTO photos (path, size, status, camera, profile, cam_time, ts, ir, persons, queued_at, "
                      "processed_at) VALUES (?, 1, ?, ?, 'x', ?, ?, 0, 0, '2026-11-08T00:00:00', '2026-11-08T00:00:00')",
                      (name, status, cam, ts.strftime(pipeline.ISO), ts.strftime(pipeline.ISO))).lastrowid
    for i, (label, prob) in enumerate(boxes):
        con.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source) "
                    "VALUES (?, 'animal', 0.9, ?, 0.3, ?, 0.1, ?, ?, 'model')",
                    (pid, 0.1 * i, 0.09 - 0.002 * i, label, prob))
    return pid


@pytest.fixture
def sv(service):
    con = service.reader()
    with con:
        for cam in ("creek", "ridge"):
            con.execute("INSERT INTO cameras (camera, name, created_at) VALUES (?, ?, '2026-11-01T00:00:00')",
                        (cam, cam.title()))
        service.ids = {
            # turkeys, one of them taken for a doe
            "mixed": photo(con, "creek/a.jpg", T0, [("turkey", 0.9)] * 7 + [("doe", 0.7)]),
            "mixed2": photo(con, "creek/b.jpg", T0 + timedelta(minutes=4), [("turkey", 0.95)] * 3),
            "doe": photo(con, "creek/c.jpg", T0 + timedelta(hours=5), [("doe", 0.8)]),
            "empty": photo(con, "creek/d.jpg", T0 + timedelta(hours=9), []),
            "unknown": photo(con, "creek/e.jpg", T0 + timedelta(hours=11), [(None, None)]),
            "nothing": photo(con, "creek/f.jpg", T0 + timedelta(hours=13), [("none", 0.9)]),
            # a deer visit of three photos: buck and doe together, then the buck alone
            "deer1": photo(con, "ridge/a.jpg", T1, [("buck", 0.9), ("doe", 0.8)], "ridge"),
            "deer2": photo(con, "ridge/b.jpg", T1 + timedelta(minutes=3), [("buck", 0.9)], "ridge"),
            "deer3": photo(con, "ridge/c.jpg", T1 + timedelta(minutes=6), [("buck", 0.9)], "ridge")}
    corrections.recount_around(con, service.settings, list(service.ids.values()))
    return service


@pytest.fixture
def client(sv):
    return TestClient(create_app(sv), raise_server_exceptions=False)


def look(client, status=200, **target):
    r = client.post("/api/v1/corrections/look", headers=A, json={"target": target})
    assert r.status_code == status, r.text
    return r.json()


def fix(client, label, count=None, **target):
    r = client.post("/api/v1/corrections", headers=A, json={"target": target, "label": label, "count": count})
    assert r.status_code == 201, r.text
    return r.json()


def counts(sv, name):
    return dict(sv.reader().execute("SELECT label, count FROM sightings WHERE photo_id = ?", (sv.ids[name],)).fetchall())


def card(group, minutes=0, cam="creek", start=T0):
    return {"group": group, "start": start.strftime(pipeline.ISO), "cameras": [cam],
            "end": (start + timedelta(minutes=minutes)).strftime(pipeline.ISO)}


def brief(x):
    return {"photos": x["photos"], "most": x["most"], "now": x["now"], "labels": {a["label"]: a["boxes"] for a in x["labels"]},
            "others": {a["label"]: a["most"] for a in x["others"]}}


def test_the_season_log_makes_two_cards_of_one_photo(sv):
    log = web.season(sv.reader(), sv.settings)["log"]
    doe, turkey = log["doe"][0], log["turkey"][0]
    assert doe[0] == turkey[0] and doe[3] == turkey[3]            # the same start and camera: only the animal differs
    assert (doe[2], turkey[2]) == (1, 7)


def test_each_card_of_a_mixed_photo_is_about_its_own_animal(client, sv):
    doe = look(client, card=card("doe"))
    assert brief(doe) == {"photos": 1, "most": 1, "now": "doe", "labels": {"doe": 1}, "others": {"turkey": 7}}
    turkey = look(client, card=card("turkey", 4))
    assert brief(turkey) == {"photos": 2, "most": 7, "now": "turkey", "labels": {"turkey": 10}, "others": {"doe": 1}}
    assert (turkey["start"], turkey["end"]) == ("2026-11-07T08:00:00", "2026-11-07T08:04:00")
    fix(client, "turkey", card=card("doe"))
    assert counts(sv, "mixed") == {"turkey": 8} and counts(sv, "mixed2") == {"turkey": 3}


def test_the_whole_photo_with_several_animals_has_no_now(client, sv):
    x = look(client, photo_id=sv.ids["mixed"])
    assert brief(x) == {"photos": 1, "most": 8, "now": None, "labels": {"turkey": 7, "doe": 1}, "others": {}}
    fix(client, "turkey", photo_id=sv.ids["mixed"])               # so either one can be picked for all of it
    assert counts(sv, "mixed") == {"turkey": 8}
    assert look(client, photo_id=sv.ids["mixed"])["now"] == "turkey"


def test_a_visit_or_only_its_photo(client, sv):
    visit = card("deer_all", 6, "ridge", T1)
    assert brief(look(client, card=visit)) == {"photos": 3, "most": 2, "now": None, "labels": {"buck": 3, "doe": 1},
                                               "others": {}}
    assert brief(look(client, card={**visit, "group": "buck"}))["now"] == "buck"
    one = {"photo_id": sv.ids["deer2"], "from": "deer_all"}
    assert brief(look(client, **one)) == {"photos": 1, "most": 1, "now": "buck", "labels": {"buck": 1}, "others": {}}
    fix(client, "raccoon", **one)
    assert [counts(sv, n) for n in ("deer1", "deer2", "deer3")] == [{"buck": 1, "doe": 1}, {"raccoon": 1}, {"buck": 1}]
    fix(client, "elk" if corrections.valid("elk", sv.classifier) else "coyote", card=visit)
    assert "raccoon" in counts(sv, "deer2")                       # not a deer any more: the visit's fix leaves it


def test_a_deer_card_never_touches_the_other_animals_in_its_photo(client, sv):
    x = look(client, **{"photo_id": sv.ids["mixed"], "from": "deer_all"})
    assert brief(x)["labels"] == {"doe": 1} and brief(x)["others"] == {"turkey": 7}


def test_fixing_a_fix_again_changes_only_what_it_changed(client, sv):
    """Doe → Turkey puts that bird among the 7 others. "Wrong animal?" again right after is about that one bird."""
    c = fix(client, "turkey", card=card("doe"))
    again = {"correction_id": c["correction_id"]}
    assert brief(look(client, **again)) == {"photos": 1, "most": 1, "now": "turkey", "labels": {"turkey": 1},
                                            "others": {"turkey": 7}}
    fix(client, "raccoon", **again)
    assert counts(sv, "mixed") == {"turkey": 7, "raccoon": 1}
    assert look(client, 404, **again)["detail"].startswith("nothing to fix there any more")     # the newer fix has it


def test_an_already_corrected_photo_can_always_be_corrected(client, sv):
    pid = sv.ids["doe"]
    for label in ("turkey", "none", "person", "doe", "other", "buck"):
        fix(client, label, photo_id=pid)
        x = look(client, photo_id=pid)
        assert x["now"] == label and x["photos"] == 1, (label, x)
    assert counts(sv, "doe") == {"buck": 1}


def test_only_the_number_was_wrong(client, sv):
    c = fix(client, "turkey", 5, card=card("turkey", 4))
    assert counts(sv, "mixed")["turkey"] == 5 and counts(sv, "mixed2") == {"turkey": 3}
    again = {"correction_id": c["correction_id"]}
    assert look(client, **again)["most"] == 5
    c = fix(client, "coyote", **again)                            # no number said: the ones left out stay left out
    assert counts(sv, "mixed")["coyote"] == 5
    fix(client, "turkey", 7, correction_id=c["correction_id"])    # and they can be counted again
    assert counts(sv, "mixed")["turkey"] == 7


def test_photos_with_nothing_or_no_label(client, sv):
    assert "no animal was found" in look(client, 404, photo_id=sv.ids["empty"])["detail"]
    x = look(client, photo_id=sv.ids["unknown"])                  # a box the model never named
    assert x["now"] is None and x["labels"] == [{"label": None, "name": "Not sure", "boxes": 1}]
    fix(client, "turkey", photo_id=sv.ids["unknown"])
    assert counts(sv, "unknown") == {"turkey": 1}
    x = look(client, photo_id=sv.ids["nothing"])
    assert x["now"] == "none" and x["labels"][0]["name"] == "Not an animal"
    fix(client, "turkey", photo_id=sv.ids["nothing"])
    assert counts(sv, "nothing") == {"turkey": 1}


def test_a_label_the_server_doesnt_know(client, sv):
    with sv.writer() as con:
        con.execute("UPDATE detections SET label = 'jackalope' WHERE photo_id = ?", (sv.ids["doe"],))
    corrections.recount_around(sv.reader(), sv.settings, [sv.ids["doe"]])
    x = look(client, photo_id=sv.ids["doe"])
    assert x["now"] == "jackalope" and x["labels"][0]["name"] == "Jackalope"
    fix(client, "turkey", photo_id=sv.ids["doe"])
    assert counts(sv, "doe") == {"turkey": 1}


def test_a_photo_that_went_meanwhile(client, sv):
    pid = sv.ids["doe"]
    with sv.writer() as con:
        pipeline.remove_photo(con, pid, sv.settings)
        con.execute("DELETE FROM photos WHERE photo_id = ?", (pid,))
    at = T0 + timedelta(hours=5)
    for target in ({"photo_id": pid}, {"card": card("doe", start=at)}, {"visit_id": 10 ** 6}, {"correction_id": 10 ** 6}):
        said = look(client, 404, **target)["detail"]
        assert "isn't on the server any more" in said or "load the page again" in said
        r = client.post("/api/v1/corrections", headers=A, json={"target": target, "label": "turkey"})
        assert r.status_code == 404 and r.json()["detail"] == said
    assert sv.reader().execute("SELECT count(*) FROM corrections").fetchone()[0] == 0


def test_a_burst_frame_counted_as_another_animal_can_be_picked_as_its_own(client, sv):
    """A burst's odd frame counts as the burst's main animal (pipeline.fold_burst). Its own box says turkey, but it
    counts as doe: Turkey isn't off, and picking it makes it one."""
    con, at = sv.reader(), T0 + timedelta(days=2)
    with con:
        ids = [photo(con, f"creek/burst{i}.jpg", at + timedelta(seconds=10 * i), [(lab, p)])
               for i, (lab, p) in enumerate([("doe", 0.95), ("doe", 0.95), ("turkey", 0.5)])]
    corrections.recount_around(con, sv.settings, ids)
    sv.ids["odd"] = ids[2]
    assert counts(sv, "odd") == {"doe": 1}
    assert look(client, photo_id=ids[2])["now"] is None
    fix(client, "turkey", photo_id=ids[2])
    assert counts(sv, "odd") == {"turkey": 1}
    assert look(client, photo_id=ids[2])["now"] == "turkey"


@pytest.mark.parametrize("target", [{}, {"photo_id": 1, "visit_id": 1}, {"photo_id": "abc"}, {"correction_id": None},
                                    {"card": {"group": "doe", "start": "yesterday"}}])
def test_look_refuses_what_makes_no_sense(client, target):
    assert client.post("/api/v1/corrections/look", headers=A, json={"target": target}).status_code == 422


def test_look_is_the_owners_and_changes_nothing(client, sv):
    key = client.post("/api/v1/share-keys", headers=A, json={"label": "A friend", "scopes": ["forecast", "activity"]})
    body = {"target": {"photo_id": sv.ids["doe"]}}
    assert client.post("/api/v1/corrections/look", json=body).status_code == 401
    assert client.post("/api/v1/corrections/look", json=body,
                       headers={"X-API-Token": key.json()["token"]}).status_code == 403
    con = sv.reader()
    changes = con.total_changes
    corrections.look(con, sv.settings, {"photo_id": sv.ids["mixed"]})
    assert con.total_changes == changes and not con.in_transaction


# --------------------------------------------------------------------------- the web app
def node(js: str, *files):
    if not shutil.which("node"):
        pytest.skip("needs node")
    r = subprocess.run(["node", "-e", js, *map(str, files)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


PICKS = [{"label": x, "name": n, "group": g} for x, n, g in (("buck", "Buck", "deer"), ("doe", "Doe", "deer"),
                                                            ("turkey", "Turkey", "animal"), ("none", "Not an animal", "none"))]
PICKS[-1]["hint"] = "stump, salt block, branch"


def off(h):
    return re.findall(r'data-label="(\w+)" disabled', h)


def test_database_times_dont_depend_on_the_picker(sv):
    assert db.REQUEST_WAIT < 20                                  # the app stops waiting for an answer after 20 s
