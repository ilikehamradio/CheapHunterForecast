"""Privileged share keys: a tier for a property's owner that can be given everything the admin reads outside Settings,
item by item, and nothing that changes anything. Every rule is checked on the server's answers, never on a page."""
import io
import json
import re
import sqlite3
import zipfile
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import access, db, forecast, web
from chforecast.api import create_app
from tests.conftest import api_routes
from tests.oldschema import drop_columns
from tests.test_properties import two_properties
from tests.test_share_guard import ADMIN, STREAMS, gps_jpeg, no_hidden_details

K, G = "/api/v1/share-keys", "/api/v1/gallery"
OK = {"accept": True, "version": access.PRIVILEGED_NOTE_VERSION}
ALL = list(access.ITEMS)
USUAL = [s for s, v in access.ITEMS.items() if v[2]]            # as the form starts: everything but people
PLACE = ("lat", "lon", "facing", "fov", "range_m")


def make(client, scopes=USUAL, tier="privileged", want=201, ack=OK, label="Joe", **more):
    body = {"label": label, "tier": tier, "scopes": list(scopes), "properties": None, "cameras": None, **more}
    if tier == "privileged" and ack:
        body["privileged_ack"] = ack
    r = client.post(K, headers=ADMIN, json=body)
    assert r.status_code == want, r.text
    return r.json()


def h(key):
    return {"Authorization": "Bearer " + key["token"]}


def patch(client, key, want=200, **body):
    r = client.patch(f"{K}/{key['key_id']}", headers=ADMIN, json=body)
    assert r.status_code == want, r.text
    return r.json()


@pytest.fixture
def world(service, source):
    """Property 1 (cameras north, south) and property pid (camera creek), with a person photo, a vehicle photo, one with
    a GPS position and one without an animal at creek."""
    client = TestClient(create_app(service))
    pid = two_properties(client, service, source)
    source.add("creek/people.jpg", datetime(2026, 11, 3, 7), color=(250, 10, 10))      # FakeDetector: a person
    source.add("creek/truck.jpg", datetime(2026, 11, 4, 7))
    source.files["creek/secret-place-name.jpg"] = gps_jpeg()
    service.poll_once()
    service.work_once()
    c = service.reader()
    ids = {p: i for i, p in c.execute("SELECT photo_id, path FROM photos WHERE status = 'done'")}
    truck = ids["creek/truck.jpg"]
    with service.writer() as w:
        w.execute("INSERT INTO detections (photo_id, cat, conf, x, y, w, h) VALUES (?, 'vehicle', 0.9, .1, .1, .2, .2)", (truck,))
        w.execute("UPDATE cameras SET lat = 33.31, lon = -108.44, facing = 90, note = 'gate code 4321' WHERE camera = 'creek'")
    forecast.rebuild(c, service.settings)
    cams = dict(c.execute("SELECT photo_id, camera FROM photos WHERE status = 'done'").fetchall())
    return {"client": client, "pid": pid, "cams": cams, "held": {ids["creek/people.jpg"], truck},
            "gps": ids["creek/secret-place-name.jpg"], "north": next(i for i, cam in cams.items() if cam == "north"),
            "creek": next(i for i, cam in cams.items() if cam == "creek" and i not in (truck, ids["creek/people.jpg"]))}


def gallery_ids(client, hdr, **params):
    r = client.get(G, headers=hdr, params={"limit": 200, **params})
    assert r.status_code == 200, r.text
    return {p["id"] for p in r.json()["photos"]}


# ------------------------------------------------------------------------------------------- every route, every caller
def test_every_route_for_standard_privileged_and_admin(world):
    """Walks the running app's own routes: a route added later without a decision here is refused to every share key."""
    client = world["client"]
    std = make(client, ["forecast", "activity", "photos"], tier="standard", photos_ack={"accept": True, "version": 2})
    priv, everything = make(client), make(client, ALL)
    old = dict(access.SCOPES)
    for method, path in api_routes(client.app):
        if (method, path) in access.PUBLIC_ROUTES:
            continue
        url = re.sub(r"\{[^}]+\}", str(world["creek"]) if "{pid}" in path else "1", path)
        body = {"ids": [world["creek"]]} if path == G + "/zip" else {}
        need = access.SHARE_ROUTES.get((method, path), "admin")
        for key, scopes in ((std, old), (priv, USUAL), (everything, ALL)):
            r = client.request(method, url, headers=h(key), json=body)
            want = 403 if need == "admin" or (need and need not in scopes) else 200
            assert r.status_code == want, (key["tier"], method, path, r.status_code, r.text[:200])
        if method == "GET" and (method, path) not in STREAMS:
            assert client.get(url, headers=ADMIN).status_code not in (401, 403) or "/zip/" in path, path


def test_no_share_route_is_a_setting_or_changes_anything(world, service):
    for method, path in access.SHARE_ROUTES:
        assert not any(w in path for w in ("admin", "setting", "status", "teach", "upload", "backup", "sync", "device", "pair",
                                           "share-keys", "refill", "feeder", "storage", "correction", "info")), path
    # reading everything a Privileged key can, the zip's POST included, leaves the database as it was
    client, key = world["client"], make(world["client"], ALL)
    client.get("/api/v1/whoami", headers=h(key))             # the "last used" time, once
    c = service.reader()
    dump = lambda: [c.execute(f"SELECT count(*), total(rowid) FROM {t}").fetchone()[:] for (t,) in
                    c.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE '%WITHOUT ROWID%'").fetchall()]
    before = dump()
    for (method, path) in access.SHARE_ROUTES:
        client.request(method, path.replace("{pid}", str(world["creek"])), headers=h(key), json={"ids": [world["creek"]]})
    assert dump() == before


# ------------------------------------------------------------------------------------------- the checklist
@pytest.mark.parametrize("off", ALL)
def test_each_unchecked_item_is_refused_by_the_server(world, off):
    client = world["client"]
    key = make(client, ALL)
    all_ids = gallery_ids(client, h(key))
    assert world["held"] <= all_ids
    scopes = access.settle(set(ALL) - {off}, "privileged")           # with it goes what needs it
    assert off not in scopes
    patch(client, key, scopes=scopes, tier="privileged")
    me = client.get("/api/v1/whoami", headers=h(key)).json()
    assert me["role"] == "share" and me["tier"] == "privileged" and me["scopes"] == sorted(scopes)
    for (method, path), need in access.SHARE_ROUTES.items():
        r = client.request(method, path.replace("{pid}", str(world["creek"])), headers=h(key), json={"ids": [world["creek"]]})
        assert r.status_code == (200 if need is None or need in scopes else 403), (off, path)
    s = client.get("/web/api/season", headers=h(key)).json()
    props = client.get("/api/v1/properties", headers=h(key)).json()
    creek = [c for c in s["cameras"] if c["camera"] == "creek"] + [c for p in props for c in p["cameras"] if c["camera"] == "creek"]
    assert len(creek) == 2 and all((c.get("lat") == 33.31) == ("places" in scopes) for c in creek)
    assert all(set(PLACE) <= set(c) if "places" in scopes else not set(PLACE) & set(c) for c in creek)
    assert bool(s["summary"]) == bool(s["tod"]) == ("patterns" in scopes)
    assert bool(s["log"]) == ("activity" in scopes)
    if "gallery" in scopes:
        assert (world["held"] <= gallery_ids(client, h(key))) == ("people" in scopes)


def test_never_the_owners_notes_or_to_dos(world):
    client, key = world["client"], make(world["client"], ALL)
    for path in ("/api/v1/whoami", "/api/v1/properties", "/api/v1/forecast?days=8", "/web/api/season", "/api/v1/visits",
                 "/api/v1/sightings", G, G + "/days"):
        text = client.get(path, headers=h(key)).text
        for bad in ("gate code", "4321", "secret-place-name", ".jpg", key["token"], "test-token", "offset_hours", "Property owner"):
            assert bad not in text, (path, bad)
    assert client.get("/web/api/season", headers=h(key)).json()["people"] == []


def test_a_standard_key_is_as_it_was(world):
    client = world["client"]
    for bad in (["gallery"], ["forecast", "places"], ["forecast", "activity", "patterns"], ["forecast", "people"]):
        r = client.post(K, headers=ADMIN, json={"label": "B", "scopes": bad, "privileged_ack": OK})
        assert r.status_code == 422 and "Privileged" in r.json()["detail"], bad
    k = client.post(K, headers=ADMIN, json={"label": "B", "scopes": ["forecast", "activity"]}).json()     # as older apps send it
    assert k["tier"] == "standard" and k["relation"] == ""
    s = client.get("/web/api/season", headers=h(k)).json()
    assert s["summary"] and s["tod"] and not set(PLACE) & set(s["cameras"][0])      # patterns come with the season log
    assert set(client.get(K, headers=ADMIN).json()["scopes"]) == {"forecast", "activity", "photos"}   # what older apps list


# ------------------------------------------------------------------------------------------- its own property only
def test_a_property_limit_holds_everywhere(world):
    client, pid = world["client"], world["pid"]
    key = make(client, ALL, properties=[pid])
    mine = {i for i, cam in world["cams"].items() if cam == "creek"}
    assert gallery_ids(client, h(key)) == mine
    d, full = client.get(G + "/days", headers=h(key)).json(), client.get(G + "/days", headers=ADMIN).json()
    assert d["total"] == len(mine) < full["total"] and sum(n for _, n in d["days"]) + d["undated"] == len(mine)
    for cam in ("north", "no-such-camera"):         # one it can't see is like one that isn't there
        assert gallery_ids(client, h(key), camera=cam) == set()
        assert client.get(G + "/days", headers=h(key), params={"camera": cam}).json() == {"days": [], "undated": 0, "total": 0}
    for photo in (world["north"], 999999, 0, -1, "x"):
        for what in ("thumb", "full", "clean", "original"):
            r = client.get(f"{G}/{photo}/{what}", headers=h(key))
            assert r.status_code == 403 and set(r.json()) == {"detail"} and "north" not in r.text, (photo, what)
        assert client.get(f"/web/api/photos/{photo}", headers=h(key)).status_code == 403
    assert client.post(G + "/zip", headers=h(key), json={"ids": [world["north"]]}).status_code == 404
    z = zipfile.ZipFile(io.BytesIO(client.post(G + "/zip", headers=h(key), json={"ids": [world["north"], world["creek"]]}).content))
    assert len([n for n in z.namelist() if n.endswith(".jpg")]) == 1
    for path in ("/api/v1/forecast", "/api/v1/visits", "/api/v1/sightings", "/web/api/season"):
        assert client.get(path, headers=h(key), params={"properties": "1"}).status_code == 403
        assert "north" not in client.get(path, headers=h(key)).text
    # its camera moved to another property: nothing, never everything
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"property_id": 1}).status_code == 200
    assert gallery_ids(client, h(key)) == set() and client.get(G + "/days", headers=h(key)).json()["total"] == 0
    assert client.get(f"{G}/{world['creek']}/thumb", headers=h(key)).status_code == 403


def test_with_several_properties_which_one_must_be_said(world, service):
    client = world["client"]
    base = {"label": "Joe", "tier": "privileged", "scopes": USUAL, "privileged_ack": OK}
    r = client.post(K, headers=ADMIN, json=base)
    assert r.status_code == 422 and "pick the property" in r.json()["detail"]
    assert client.post(K, headers=ADMIN, json={**base, "properties": None}).status_code == 201       # all of them, said
    k = client.post(K, headers=ADMIN, json={"label": "B", "scopes": ["forecast"]}).json()
    assert "pick the property" in patch(client, k, want=422, tier="privileged")["detail"]
    assert patch(client, k, tier="privileged", properties=[world["pid"]])["tier"] == "privileged"


def test_one_property_needs_no_choice(service):
    client = TestClient(create_app(service))
    assert client.post(K, headers=ADMIN, json={"label": "Joe", "tier": "privileged", "scopes": ["forecast"]}).status_code == 201


# ------------------------------------------------------------------------------------------- people and vehicles
def test_people_and_vehicles_only_when_checked(world):
    client = world["client"]
    key = make(client)                                          # as the form starts
    assert "people" not in key["scopes"]
    shown = gallery_ids(client, h(key))
    assert shown == set(world["cams"]) - world["held"]
    assert client.get(G + "/days", headers=h(key)).json()["total"] == len(shown)       # not even counted
    for photo in world["held"]:
        for url in (f"{G}/{photo}/thumb", f"{G}/{photo}/full", f"{G}/{photo}/clean", f"{G}/{photo}/original", f"/web/api/photos/{photo}"):
            assert client.get(url, headers=h(key)).status_code == 403, url
    assert client.post(G + "/zip", headers=h(key), json={"ids": sorted(world["held"])}).status_code == 404
    assert not world["held"] & {s["photo_id"] for s in client.get("/api/v1/sightings", headers=h(key)).json()}
    patch(client, key, scopes=ALL)
    assert gallery_ids(client, h(key)) == set(world["cams"])
    for photo in world["held"]:
        assert client.get(f"{G}/{photo}/thumb", headers=h(key)).status_code == 200
        assert client.get(f"/web/api/photos/{photo}", headers=h(key)).status_code == 200
    patch(client, key, scopes=USUAL)                            # off again: at once
    assert client.get(f"{G}/{min(world['held'])}/thumb", headers=h(key)).status_code == 403


# ------------------------------------------------------------------------------------------- copies
def test_every_copy_is_clean_and_never_kept(world):
    client, key, pid = world["client"], make(world["client"]), world["gps"]
    for what in ("thumb", "thumb", "full", "clean", "original"):
        r = client.get(f"{G}/{pid}/{what}", headers=h(key))
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store", what
        no_hidden_details(r.content)
        assert "secret-place-name" not in str(r.headers)
    r = client.post(G + "/zip", headers=h(key), json={"ids": [pid, world["creek"]]})
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert r.headers["cache-control"] == "no-store" and len(z.namelist()) == 2
    for n in z.namelist():
        assert re.fullmatch(r"trail-photo (\d{4}-\d\d-\d\d \d\d\.\d\d|no date)( \(\d+\))?\.jpg", n), n
        no_hidden_details(z.read(n))
    # the admin still gets the file itself; and the size of the original isn't told to a share key
    assert b"ExampleCam" in client.get(f"{G}/{pid}/original", headers=ADMIN).content
    assert {p["size"] for p in client.get(G, headers=h(key)).json()["photos"]} == {None}


# ------------------------------------------------------------------------------------------- the note, once per server
@pytest.mark.parametrize("scope", [["activity"], ["activity", "photos"], ["gallery"], ["gallery", "save"], ["gallery", "people"]])
def test_nothing_noted_without_the_owners_acceptance(world, service, scope):
    client = world["client"]
    c = service.reader()
    for bad in (None, {}, {"accept": False, "version": 1}, {"accept": True}, {"accept": True, "version": 99}):
        r = client.post(K, headers=ADMIN, json={"label": "Joe", "tier": "privileged", "scopes": scope, "properties": None,
                                                "privileged_ack": bad, "photos_ack": {"accept": True, "version": 2}})
        assert r.status_code == 422 and "accept the note" in r.json()["detail"], bad
    for junk in ("yes", {"accept": "true", "version": 1}, {"accept": 1, "version": 1}):
        assert client.post(K, headers=ADMIN, json={"label": "Joe", "tier": "privileged", "scopes": scope, "properties": None,
                                                   "privileged_ack": junk}).status_code == 422
    assert c.execute("SELECT count(*) FROM share_keys").fetchone()[0] == 0 and access.photos_ack(c) is None
    make(client, ["forecast", "places"], ack=None)              # no note needed for these
    k = make(client, scope)
    j = client.get(K, headers=ADMIN).json()
    assert j["privileged_accepted"]["version"] == 1 and j["photos_accepted"]           # it says what the photos note says
    make(client, scope, ack=None)                               # once for the server
    # the acceptance gone, or the note replaced: the key keeps only what needs none, before anyone saves anything
    with service.writer() as w:
        w.execute("DELETE FROM meta WHERE key = ?", (access.PRIV_KEY,))
    assert client.get("/api/v1/whoami", headers=h(k)).json()["scopes"] == []
    assert client.get(G, headers=h(k)).status_code == 403 and client.get("/api/v1/visits", headers=h(k)).status_code == 403
    assert "accept the note" in patch(client, k, want=422, scopes=scope)["detail"]
    patch(client, k, label="Joe B")                             # the rest can still be changed


def test_the_photos_note_stays_as_it_was(service):
    assert access.PHOTOS_DISCLAIMER_VERSION == 2 and access.PHOTOS_ACCEPT_COVERS == (1, 2)
    client = TestClient(create_app(service))
    k = make(client, ["activity", "photos"], tier="standard", photos_ack={"accept": True, "version": 2})
    assert access.privileged_ack(service.reader()) is None     # it doesn't stand for the Privileged one
    assert "accept the note" in patch(client, k, want=422, tier="privileged")["detail"]
    assert client.get("/api/v1/whoami", headers=h(k)).json() == {
        "role": "share", "tier": "standard", "key_id": k["key_id"], "label": "Joe", "scopes": ["activity", "photos"],
        "properties": None, "cameras": None}


# ------------------------------------------------------------------------------------------- changing, revoking, junk
def test_changing_the_tier_works_both_ways_at_once_with_the_same_key(world):
    client = world["client"]
    k = make(client, ["forecast", "activity"], tier="standard", properties=[world["pid"]])
    up = patch(client, k, tier="privileged", privileged_ack=OK)
    assert up["tier"] == "privileged" and up["scopes"] == ["activity", "forecast", "patterns"]       # what it had, no more
    patch(client, k, scopes=ALL)
    assert client.get(G, headers=h(k)).status_code == 200
    down = patch(client, k, tier="standard")
    assert down["scopes"] == ["activity", "forecast", "photos"] and down["properties"] == [world["pid"]]
    assert client.get(G, headers=h(k)).status_code == 403
    assert client.get(f"/web/api/photos/{min(world['held'])}", headers=h(k)).status_code == 403
    assert patch(client, k, tier="privileged")["scopes"] == ["activity", "forecast", "patterns", "photos"]   # people doesn't come back
    only = make(client, ["gallery"])
    assert "see nothing" in patch(client, only, want=422, tier="standard")["detail"]
    # an older app saving the key it knows as an ordinary one: only ever less
    assert patch(client, k, scopes=["forecast", "activity"])["tier"] == "privileged"


def test_revoked_and_remade(world):
    client, k = world["client"], make(world["client"], ALL)
    new = client.post(f"{K}/{k['key_id']}/rotate", headers=ADMIN).json()
    assert new["tier"] == "privileged" and client.get(G, headers=h(k)).status_code == 401
    assert client.get(f"{G}/{world['creek']}/thumb", headers=h(new)).status_code == 200
    client.post(f"{K}/{k['key_id']}/revoke", headers=ADMIN)
    for (method, path) in access.SHARE_ROUTES:
        assert client.request(method, path.replace("{pid}", str(world["creek"])), headers=h(new), json={"ids": [1]}).status_code == 401


@pytest.mark.parametrize("tier", ["Privileged", "admin", "", "privileged ", None, 1, ["privileged"], {"a": 1}])
def test_junk_tiers(world, service, tier):
    client = world["client"]
    r = client.post(K, headers=ADMIN, json={"label": "B", "tier": tier, "scopes": ["gallery"], "properties": None, "privileged_ack": OK})
    assert r.status_code == 422
    k = make(client, ALL)
    if isinstance(tier, (str, int)):               # in the database: the smaller tier, never more
        with service.writer() as w:
            w.execute("UPDATE share_keys SET tier = ?", (tier,))
        me = client.get("/api/v1/whoami", headers=h(k)).json()
        assert me["tier"] == "standard" and me["scopes"] == ["activity", "forecast", "photos"]
        assert client.get(G, headers=h(k)).status_code == 403


@pytest.mark.parametrize("raw", ["", "null", "{}", "[1, null, [\"save\"]]", "[\"save\", \"people\", \"patterns\", \"admin\"]", "not json", "7"])
def test_junk_scopes_in_the_database_give_nothing(world, service, raw):
    client, k = world["client"], make(world["client"], ALL)
    with service.writer() as w:
        w.execute("UPDATE share_keys SET scopes = ?", (raw,))
    assert client.get("/api/v1/whoami", headers=h(k)).json()["scopes"] == []
    assert client.get(K, headers=ADMIN).status_code == 200


def test_scopes_that_need_another(world):
    client = world["client"]
    for bad in (["photos"], ["save"], ["people"], ["patterns"], ["save", "photos", "activity"], ["settings"], ["admin", "gallery"]):
        make(client, bad, want=422)
    make(client, ["gallery", "people"])


# ------------------------------------------------------------------------------------------- who they are
def test_who_they_are_is_the_owners_note_only(world, service, caplog):
    client = world["client"]
    service.settings.public_url = "https://forecast.example.com"
    words = 'Property owner <img src=x onerror=alert(1)>'
    with caplog.at_level("DEBUG"):
        k = make(client, ["forecast"], tier="standard", relation="  Property\n owner <img src=x onerror=alert(1)> ")
        assert k["relation"] == words and k["tier"] == "standard"             # a label: it changes no access
        for path in ("/api/v1/whoami", "/api/v1/properties", "/api/v1/forecast", "/web/api/season"):
            assert "onerror" not in client.get(path, headers=h(k)).text and "relation" not in client.get(path, headers=h(k)).text
    assert "onerror" not in json.dumps(k["pairing"]) and "onerror" not in caplog.text
    assert "relation" not in access.Principal.__dataclass_fields__
    assert client.get(K, headers=h(k)).status_code == 403
    assert patch(client, k, label="Joe B")["relation"] == words                 # left out: kept
    assert patch(client, k, relation="Family")["relation"] == "Family"
    assert patch(client, k, relation="")["relation"] == ""
    patch(client, k, want=422, relation="x" * 81)
    patch(client, k, want=422, relation={"phone": 1})
    j = client.get(K, headers=ADMIN).json()
    assert j["relations"] == ["Property owner", "Hunting buddy", "Family"]


# ------------------------------------------------------------------------------------------- old databases, the command line
def test_an_older_database_gets_standard_keys(tmp_path):
    con = db.init(tmp_path / "a.db")
    with con:
        con.execute("INSERT INTO share_keys (label, token_hash, hint, scopes, created_at) VALUES ('B', 'x', 'abcd', '[\"forecast\"]', '2026-01-01')")
        drop_columns(con, "share_keys", "tier", "relation")
        con.execute("UPDATE meta SET value = '22' WHERE key = 'schema_version'")
    con.close()
    for _ in range(2):
        con = db.init(tmp_path / "a.db")
        k, = access.list_keys(con)
        assert k["tier"] == "standard" and k["relation"] == "" and k["scopes"] == ["forecast"]
        with con:                                       # a restored copy whose upgrade was cut short: run again
            con.execute("UPDATE meta SET value = '22' WHERE key = 'schema_version'")
        con.close()


def test_the_command_line(service, monkeypatch, capsys, world):
    from chforecast import cli
    monkeypatch.setattr(cli, "unclaimed_stop", lambda s: None)
    monkeypatch.setattr(cli, "drop_root", lambda: None)
    monkeypatch.setattr(cli.settings_store, "load_settings", lambda: service.settings)
    service.settings.public_url = ""

    def run(*argv):
        cli.main(["share", "create", "Joe", *argv])
        return capsys.readouterr().out
    with pytest.raises(SystemExit, match="pick the property"):
        run("--tier", "privileged")
    with pytest.raises(SystemExit, match="--accept-privileged-warning"):
        run("--tier", "privileged", "--property", str(world["pid"]))
    assert access.PRIVILEGED_NOTE["text"] in capsys.readouterr().out and not access.list_keys(service.reader())
    out = run("--tier", "privileged", "--property", str(world["pid"]), "--relation", "Property owner", "--accept-privileged-warning")
    assert "Privileged share key" in out and "(Property owner)" in out
    k, = access.list_keys(service.reader())
    assert k["scopes"] == sorted(USUAL) and k["properties"] == [world["pid"]] and k["relation"] == "Property owner"
    out = run("--tier", "privileged", "--all-properties", *[x for s in ALL for x in ("--scope", s)])
    assert access.PEOPLE_NOTICE in out and access.PRIVILEGED_NOTE["text"] not in out
    with pytest.raises(SystemExit, match="Privileged"):
        run("--scope", "gallery")
    assert "Standard share key" in run()


def test_what_the_forms_are_told(service):
    j = TestClient(create_app(service)).get(K, headers=ADMIN).json()
    std, priv = j["tiers"]
    assert (std["id"], priv["id"]) == ("standard", "privileged")
    assert [i["id"] for i in std["items"]] == ["forecast", "activity", "photos"]
    assert [i["id"] for i in priv["items"]] == ALL and [i["id"] for i in priv["items"] if not i["default"]] == ["people"]
    n = j["privileged_note"]
    assert "check your state's regulations" in n["text"] and n["accept"] and any("not legal advice" in p for p in n["points"])
    assert "privacy" in j["people_notice"].lower() and j["privileged_accepted"] is None
