"""The Gallery's filter by animal, and what "Wrong animal?" on its open photo goes by (gallery.py, gallery_web.py). What a
photo counts as is the season's own answer: the first test holds the two together. Everything here is made up."""
import random
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from chforecast import corrections, db, gallery, recount, web
from chforecast.api import create_app
from tests.test_gallery import A, G, add, walk
from tests.test_privileged import ALL, h, make

T0 = datetime(2026, 11, 1, 6)
BOXES = {"buck": (.05, .3, .2, .3), "doe": (.55, .3, .2, .3), "raccoon": (.35, .75, .1, .1), "turkey": (.8, .05, .1, .1)}


class Classes:
    classes = ["buck", "doe", "raccoon", "turkey", "none"]


@pytest.fixture
def sv(service):
    service.classifier = Classes()
    c = service.reader()
    with c:
        for i, cam in enumerate(("north", "creek")):
            c.execute("INSERT INTO cameras (camera, name, created_at) VALUES (?, ?, '')", (cam, cam.title()))
    return service


@pytest.fixture
def client(sv):
    return TestClient(create_app(sv))


def shot(sv, minute, *labels, camera="north", conf=.9, prob=.95, ts=True, cat="animal", flag=None):
    c = sv.reader()
    n = c.execute("SELECT count(*) FROM photos").fetchone()[0]
    pid = add(c, f"{camera}/{n}.jpg", (T0 + timedelta(minutes=minute)).isoformat() if ts is True else ts, camera=camera)
    with c:
        for lab in labels:
            c.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h, label, label_prob, label_source, flag) VALUES "
                      "(?, ?, ?, ?, ?, ?, ?, ?, ?, 'model', ?)", (pid, cat, conf, *BOXES.get(lab, (.4, .1, .1, .1)), lab, prob, flag))
    return pid


def count_all(sv):
    recount.recount(sv.reader(), sv.settings, requeue=False)


def ids(client, animal, hdr=A, **q):
    r = client.get(G, headers=hdr, params={"limit": 200, "animal": animal, **q})
    assert r.status_code == 200, r.text
    assert r.json()["animal"] == animal
    d = client.get(G + "/days", headers=hdr, params={"animal": animal, **q}).json()
    assert d["animal"] == animal and d["total"] == len(r.json()["photos"])
    return {p["id"] for p in r.json()["photos"]}


def choices(client, hdr=A, **q):
    return {x["key"]: x["photos"] for x in client.get(G + "/animals", headers=hdr, params=q).json()["animals"]}


def fix(client, label, **target):
    r = client.post("/api/v1/corrections", headers=A, json={"target": target, "label": label})
    assert r.status_code == 201, r.text
    return r.json()


def agree(client, sv):
    """Every choice against the season's own data: the same animals, names and order rule, and the same photos."""
    c = sv.reader()
    s = web.season(c, sv.settings)
    got = client.get(G + "/animals", headers=A).json()["animals"]
    animals = [x for x in got if x["key"] not in ("none", "people")]
    assert {x["key"]: x["name"] for x in animals} == {g: s["names"][g] for g in s["groups"]}
    assert [x["key"] for x in animals] == web.group_order({x["key"]: x["photos"] for x in animals})
    for x in animals:
        assert x["photos"] == sum(v[8] for v in s["log"][x["key"]]) == len(ids(client, x["key"])), x
    for x in got[len(animals):]:
        assert x["photos"] == len(ids(client, x["key"]))
    any_animal = {r[0] for r in c.execute("SELECT DISTINCT photo_id FROM sightings")}
    assert not any_animal & ids(client, "none")
    assert any_animal | ids(client, "none") == {p["id"] for p in walk(client, 200) if p["ts"]}


def test_the_filter_agrees_with_the_season_whatever_was_corrected(client, sv):
    rnd = random.Random(5)
    kinds = [(), ("none",), ("buck",), ("doe",), ("buck", "doe"), ("doe", "raccoon"), ("raccoon",), ("turkey", "turkey")]
    pids = [shot(sv, i * 7 + rnd.randrange(3), *rnd.choice(kinds), camera=rnd.choice(["north", "creek"]),
                 prob=rnd.choice([.5, .8, .97])) for i in range(120)]
    count_all(sv)
    agree(client, sv)
    for label in ("buck", "none", "person", "turkey", "other", "bobcat"):
        done = 0
        for pid in rnd.sample(pids, len(pids)):
            if client.get(f"{G}/{pid}/animals", headers=A).json()["fixable"]:
                fix(client, label, photo_id=pid)
                done += 1
                if done == 3:
                    break
        agree(client, sv)


def test_a_photo_is_under_each_of_its_animals_and_false_triggers_are_under_none(client, sv):
    two, stump, empty = shot(sv, 0, "doe", "raccoon"), shot(sv, 60, "doe", flag="object"), shot(sv, 120)
    weak = shot(sv, 180, "buck", conf=.01)
    c = sv.reader()
    count_all(sv)
    with c:                                                      # as a repeat or a remembered stump is marked
        c.execute("UPDATE detections SET flag = 'object' WHERE photo_id = ?", (stump,))
        c.execute("DELETE FROM sightings WHERE photo_id = ?", (stump,))
    assert ids(client, "doe") == ids(client, "raccoon") == ids(client, "deer_all") == {two}
    assert ids(client, "none") == {stump, empty, weak}
    assert ids(client, "buck") == set() and "buck" not in choices(client)


def test_a_fix_shows_the_next_time_it_is_asked(client, sv):
    pid, other = shot(sv, 0, "raccoon"), shot(sv, 200, "buck")
    count_all(sv)
    fix(client, "buck", photo_id=pid)
    assert ids(client, "buck") == {pid, other} and choices(client) == {"deer_all": 2, "buck": 2}
    fix(client, "none", photo_id=pid)
    assert ids(client, "buck") == {other} and ids(client, "none") == {pid}


def test_without_the_parameter_the_answer_is_what_it_was(client, sv):
    pid = shot(sv, 0, "buck")
    assert client.get(G, headers=A).json() == {"photos": [
        {"id": pid, "ts": T0.isoformat(), "camera": "north", "size": 1000, "w": None, "h": None}], "next": None}
    assert client.get(G + "/days", headers=A).json() == {"days": [["2026-11-01", 1]], "undated": 0, "total": 1}


@pytest.mark.parametrize("q", ["", "wolverine", "Buck", "any", "animal,buck", "label:buck", "label:none", "x" * 5000, "' OR 1=1 --", "☃"])
def test_an_unknown_animal_is_a_plain_422(client, sv, q):
    shot(sv, 0, "buck")
    for path in (G, G + "/days"):
        r = client.get(path, headers=A, params={"animal": q})
        assert r.status_code == 422 and r.json() == {"detail": "That isn't an animal this server knows."}


def test_a_place_in_the_list_is_good_under_any_filter(client, sv):
    """A cursor is a time and a photo, not a count: with another animal the list goes on from the same moment."""
    all_ = [shot(sv, i * 30, "buck" if i % 3 else "doe") for i in range(30)] + [shot(sv, 0, ts=None) for _ in range(3)]
    count_all(sv)
    bucks = [p for i, p in enumerate(all_[:30]) if i % 3]
    cur = client.get(G, headers=A, params={"limit": 10}).json()["next"]
    r = client.get(G, headers=A, params={"limit": 200, "animal": "buck", "cursor": cur}).json()
    assert [p["id"] for p in r["photos"]] == [p for p in reversed(bucks) if p < all_[20]]
    assert [p["id"] for p in walk(client, 7, animal="buck")] == list(reversed(bucks))
    cur = client.get(G, headers=A, params={"limit": 3, "animal": "doe"}).json()["next"]
    assert client.get(G, headers=A, params={"limit": 1, "cursor": cur}).status_code == 200


def test_a_photo_without_a_date_is_never_called_empty(client, sv):
    seen, blank = shot(sv, 0, "buck", ts=None), shot(sv, 0, ts=None)
    odd = shot(sv, 0, "doe", ts="0099-02-30T00:00:00")
    count_all(sv)
    assert ids(client, "none") == {blank} and ids(client, "buck") == set()
    for pid in (seen, odd, blank):
        assert client.get(f"{G}/{pid}/animals", headers=A).json() == {"animals": [], "said": None, "fixable": False, "visit": None}


def test_labels_named_like_a_choice_keep_their_own(client, sv):
    pids = {lab: shot(sv, i * 60, lab) for i, lab in enumerate(("people", "deer_all", "any", "moose-ish 'x'"))}
    person = shot(sv, 900, "person", cat="person")
    count_all(sv)
    got = choices(client)
    assert got == {"label:people": 1, "label:deer_all": 1, "label:any": 1, "moose-ish 'x'": 1, "none": 1, "people": 1}
    assert ids(client, "label:people") == {pids["people"]} and ids(client, "people") == {person}


def test_the_choices_follow_the_cameras(client, sv):
    a, b = shot(sv, 0, "buck"), shot(sv, 300, "turkey", camera="creek")
    count_all(sv)
    assert choices(client, camera="creek") == {"turkey": 1} and ids(client, "turkey", camera="creek") == {b}
    assert ids(client, "turkey", camera="north") == set() == ids(client, "buck", camera="nowhere")
    assert choices(client, camera="nowhere") == {}


# --------------------------------------------------------------------------- share keys
@pytest.fixture
def held(client, sv):
    """creek: a buck, a buck with a person, a person alone, a truck the owner named on a "raccoon"; north: a turkey."""
    p = {"buck": shot(sv, 0, "buck", camera="creek"), "both": shot(sv, 300, "buck", camera="creek"),
         "alone": shot(sv, 600, "person", cat="person", camera="creek"), "truck": shot(sv, 900, "raccoon", camera="creek"),
         "turkey": shot(sv, 1200, "turkey"), "empty": shot(sv, 1500, camera="creek"), "beast": shot(sv, 1800, "beast")}
    c = sv.reader()
    with c:
        c.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES (?, 'person', .35, .1, .1, .2, .2)", (p["both"],))
    count_all(sv)
    fix(client, "vehicle", photo_id=p["truck"])
    return p


def test_a_key_gets_no_hint_of_people_or_of_other_cameras(client, sv, held):
    key = make(client, ["gallery"], cameras=["creek"])
    assert choices(client, h(key)) == {"deer_all": 1, "buck": 1, "none": 1}
    assert ids(client, "buck", h(key)) == {held["buck"]} and ids(client, "none", h(key)) == {held["empty"]}
    assert ids(client, "raccoon", h(key)) == set() == ids(client, "turkey", h(key))
    assert choices(client, h(key), camera="north") == {}
    # people, and an animal of another camera only, are words like any other to it
    said = [client.get(G + p, headers=h(key), params={"animal": a}) for p in ("", "/days") for a in ("people", "beast", "wolverine")]
    assert {(r.status_code, r.text) for r in said} == {(422, said[0].text)}
    # and the answers are the same, letter for letter, as with those photos gone
    texts = lambda: [client.get(G + p, headers=h(key)).text for p in ("/animals", "/days?animal=buck", "/days?animal=none", "?animal=none", "/days")]
    before = texts()
    with sv.reader() as c:
        c.execute("UPDATE photos SET status = 'duplicate' WHERE photo_id IN (?, ?, ?)", (held["both"], held["alone"], held["truck"]))
    assert texts() == before


def test_a_key_with_people_finds_them_only_among_its_photos_and_no_choice_names_them(client, sv, held):
    key = make(client, ["gallery", "people"], cameras=["creek"])
    assert choices(client, h(key)) == {"deer_all": 2, "buck": 2, "none": 3}
    assert client.get(G, headers=h(key), params={"animal": "people"}).status_code == 422
    assert choices(client) == {"deer_all": 2, "buck": 2, "turkey": 1, "beast": 1, "none": 3, "people": 3}
    assert ids(client, "people") == {held["both"], held["alone"], held["truck"]}


def test_a_key_whose_cameras_are_gone_has_no_choices(client, sv, held):
    key = make(client, ["gallery"], cameras=["creek"])
    with sv.reader() as c:
        c.execute("UPDATE share_keys SET cameras = '[]'")
    assert choices(client, h(key)) == {} and ids(client, "buck", h(key)) == set()


def test_a_standard_key_and_no_key_get_nothing_of_it(client, sv, held):
    std = make(client, ["forecast", "activity", "photos"], tier="standard", photos_ack={"accept": True, "version": 2})
    for path in (G + "/animals", G + "?animal=buck", G + "/days?animal=buck", f"{G}/{held['buck']}/animals"):
        assert client.get(path, headers=h(std)).status_code == 403 and client.get(path).status_code == 401


def test_only_the_owner_gets_or_makes_a_fix(client, sv, held):
    """Every box checked, the photo its own: a Privileged key still learns nothing of a fix and can't make one."""
    key, pid = make(client, ALL), held["buck"]
    assert client.get(f"{G}/{pid}/full", headers=h(key)).status_code != 403
    asks = [client.get(f"{G}/{pid}/animals", headers=h(key)), client.get("/api/v1/corrections/choices", headers=h(key))]
    asks += [client.post(p, headers=h(key), json={"target": {"photo_id": pid}, "label": "doe"})
             for p in ("/api/v1/corrections/look", "/api/v1/corrections")]
    assert [r.status_code for r in asks] == [403] * 4
    assert client.get(f"{G}/{pid}/animals", headers=A).json()["animals"][0]["label"] == "buck"


# --------------------------------------------------------------------------- the open photo
def about(client, pid):
    r = client.get(f"{G}/{pid}/animals", headers=A)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store", r.text
    return r.json()


def test_what_the_open_photo_says_and_the_visit_it_is_on(client, sv):
    a, b = shot(sv, 0, "doe"), shot(sv, 4, "doe", camera="creek")
    c_, lone, two = shot(sv, 8, "raccoon"), shot(sv, 300, "buck"), shot(sv, 600, "doe", "raccoon")
    count_all(sv)
    x = about(client, a)
    assert x == {"animals": [{"label": "doe", "name": "Doe", "count": 1, "confidence": .95, "id_source": "model"}], "said": None,
                 "fixable": True, "visit": {"group": "doe", "start": T0.isoformat(), "end": (T0 + timedelta(minutes=4)).isoformat(),
                                            "cameras": ["creek", "north"], "photos": 2}}
    # the very card of the season log, so a fix of the visit is the same fix
    v = web.season(sv.reader(), sv.settings)["log"]["doe"][0]
    assert [x["visit"]["start"], x["visit"]["end"], ",".join(x["visit"]["cameras"])] == v[:2] + v[3:4]
    assert about(client, lone)["visit"] is None and about(client, c_)["visit"] is None
    assert [r["label"] for r in about(client, two)["animals"]] == ["doe", "raccoon"] and about(client, two)["visit"] is None
    card = {k: v for k, v in x["visit"].items() if k != "photos"}
    assert fix(client, "buck", card=card)["photos"] == 2
    assert ids(client, "buck") == {a, b, lone}
    assert about(client, b)["animals"][0]["id_source"] == "user"


def test_a_visit_of_a_buck_and_does_is_one_deer_visit(client, sv):
    a, _ = shot(sv, 0, "buck", "doe"), shot(sv, 3, "doe")
    count_all(sv)
    assert about(client, a)["visit"]["group"] == "deer_all" and about(client, a)["visit"]["photos"] == 2


def test_a_photo_with_nothing_counted_can_get_an_animal_only_where_something_was_found(client, sv):
    missed, bare = shot(sv, 0, "none"), shot(sv, 300)
    count_all(sv)
    assert about(client, missed) == {"animals": [], "said": None, "fixable": True, "visit": None}
    assert about(client, bare) == {"animals": [], "said": None, "fixable": False, "visit": None}
    assert client.post("/api/v1/corrections", headers=A, json={"target": {"photo_id": bare}, "label": "buck"}).status_code == 404
    fix(client, "buck", photo_id=missed)
    assert about(client, missed)["animals"][0]["label"] == "buck" and ids(client, "buck") == {missed}
    for label, said in (("none", "Not an animal"), ("person", "Person")):
        fix(client, label, photo_id=missed)
        assert about(client, missed) == {"animals": [], "said": said, "fixable": True, "visit": None}
    assert said == corrections.NAMES["person"]


def test_a_photo_that_is_not_there_is_a_404(client, sv):
    for pid in (999, 0, 2 ** 70):
        assert client.get(f"{G}/{pid}/animals", headers=A).status_code in (404, 422)


def test_50000_photos_stay_quick_without_a_new_index(tmp_path):
    """Counted in SQLite's steps, not seconds: a page of a rare animal reads the photos' index once, never once a photo's
    sightings, and the choices read each table once."""
    con, rnd = db.init(tmp_path / "forecast.db"), random.Random(2)
    con.execute("PRAGMA foreign_keys = OFF")
    with con:
        con.executemany("INSERT INTO photos (photo_id, path, size, status, camera, ts, queued_at) VALUES (?, ?, 1, 'done', ?, ?, '')", [
            (i, f"{i}.jpg", f"cam{i % 12}", (datetime(2025, 7, 1) + timedelta(minutes=14 * i)).isoformat()) for i in range(1, 50001)])
        con.executemany("INSERT INTO sightings (photo_id, ts, camera, label, count, confidence, score, id_source, light, moon) VALUES "
                        "(?, ?, 'cam1', ?, 1, .9, .9, 'model', '', '')", [
            (i, (datetime(2025, 7, 1) + timedelta(minutes=14 * i)).isoformat(), "bear" if i % 5000 == 0 else rnd.choice(["buck", "doe"]))
            for i in range(1, 50001) if i % 5])
    steps = [0]
    con.set_progress_handler(lambda: steps.__setitem__(0, steps[0] + 1), 1000)

    def cost(f):
        steps[0] = 0
        return f(), steps[0]
    base = cost(lambda: gallery.days(con))[1]
    for cond in (gallery.with_animal(["bear"]), gallery.with_animal(["buck", "doe"]), gallery.NO_ANIMAL):
        assert cost(lambda: gallery.page(con, 200, may=cond))[1] < base * 1.5 and cost(lambda: gallery.days(con, may=cond))[1] < base * 2
    (by, deer), n = cost(lambda: gallery.animals(con))
    assert deer == by["buck"] + by["doe"] == 40000 and n < base * 4
