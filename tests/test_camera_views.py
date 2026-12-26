"""Which cameras watch the same spot (views.py): the cone geometry, groups from the map, the owner's "Same view as…"
that always wins, the schema 18 upgrade, the API, and that no share key ever learns any of it."""
import math

import pytest

from chforecast import db, views
from chforecast.views import Cam
from tests.oldschema import drop_columns
from tests.test_share_guard import ADMIN, client, keys_in, world  # noqa: F401  (client, world: fixtures)
from tests.test_properties import two_properties

LAT, LON = 33.30, -108.45            # demo location (Gila, NM)
M_LAT = 1 / 110_540                  # one meter north, in degrees
M_LON = 1 / (111_320 * math.cos(math.radians(LAT)))


def at(name, east=0.0, north=0.0, facing=0, fov=50, range_m=None, group=None):
    return Cam(name, LAT + north * M_LAT, LON + east * M_LON, facing, fov, range_m, group)


# --------------------------------------------------------------------------- geometry
def test_the_same_tree_and_facing_is_the_same_view():
    assert views.overlap(at("a"), at("b")) == pytest.approx(1.0)


def test_back_to_back_cameras_see_nothing_in_common():
    assert views.overlap(at("a", facing=0), at("b", facing=180)) == 0.0


def test_far_apart_cameras_never_overlap():
    assert views.overlap(at("a"), at("b", east=200)) == 0.0


def test_facing_each_other_across_a_clearing_overlaps():
    # 40 m apart, each reaching 30 m toward the other: they share the middle of the clearing
    ov = views.overlap(at("a", facing=0), at("b", north=40, facing=180))
    assert views.MIN_OVERLAP < ov < 0.9
    assert views.overlap(at("a", facing=0), at("b", north=59, facing=180)) < views.MIN_OVERLAP   # only the tips meet


def test_overlap_is_symmetric_and_bounded():
    pairs = [(at("a", facing=10, fov=40), at("b", east=8, north=15, facing=300, fov=90)),
             (at("a", facing=90, fov=360, range_m=10), at("b", east=5, facing=270, fov=30))]
    for a, b in pairs:
        x, y = views.overlap(a, b), views.overlap(b, a)
        assert 0 <= x <= 1 and x == pytest.approx(y, abs=1e-9)


def test_a_small_cone_inside_a_wide_one_counts_fully():
    # a narrow, short camera on the same post as a wide one sees only land the wide one sees too
    assert views.overlap(at("a", fov=20, range_m=10), at("b", fov=120)) == pytest.approx(1.0)


def test_unplaced_cameras_never_overlap():
    a = at("a")
    for b in (Cam("b", None, None, 0, 50), Cam("b", LAT, LON, None, 50), Cam("b")):
        assert views.overlap(a, b) == 0.0 and views.overlap(b, a) == 0.0


def test_range_matters():
    a, b = at("a", facing=90), at("b", east=50, facing=90)
    assert views.overlap(a, b) == 0.0                                       # 30 m: no reach
    assert views.overlap(at("a", facing=90, range_m=80), b) > views.MIN_OVERLAP


def test_missing_fov_uses_the_typical_one():
    assert views.overlap(at("a", fov=None), at("b", fov=views.TYPICAL_FOV)) == pytest.approx(1.0)


# --------------------------------------------------------------------------- groups
def test_groups_link_through_a_shared_neighbor():
    cams = [at("a", facing=0), at("b", east=5, facing=0), at("c", east=10, facing=0), at("far", east=500)]
    gs = views.groups_of(cams)
    assert [(g.cameras, g.how) for g in gs] == [(["a", "b", "c"], "map")]


def test_hand_settings_always_win():
    # a and b would overlap from the map; the owner keeps b on its own and puts a with the far camera
    cams = [at("a", group=1), at("b", group=views.OWN), at("far", east=500, group=1), at("c", east=3)]
    gs = views.groups_of(cams)
    assert [(g.cameras, g.how) for g in gs] == [(["a", "far"], "hand")]   # c overlaps a, but a is set by hand


def test_sentence():
    assert views.sentence(["Creek camera", "Ridge cam"]) == "Creek camera and Ridge cam watch the same spot"
    assert views.sentence(["A", "B", "C"]) == "A, B and C watch the same spot"


def seed(con, rows):
    with con:
        for name, east, north, facing in rows:
            con.execute("INSERT INTO cameras (camera, name, created_at, lat, lon, facing, fov) "
                        "VALUES (?, ?, '2026-01-01', ?, ?, ?, 50)",
                        (name, name.title(), LAT + north * M_LAT, LON + east * M_LON, facing))


def test_set_view_same_brings_the_others_map_group(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, [("a", 0, 0, 0), ("b", 4, 0, 0), ("far", 900, 0, 0)])
    assert [g.cameras for g in views.groups(con)] == [["a", "b"]]
    with con:
        views.set_view(con, "far", "same", "a")
    gs = views.groups(con)
    assert [(g.cameras, g.how) for g in gs] == [(["a", "b", "far"], "hand")]
    assert views.camera_groups(con) == {"a": "view:a", "b": "view:a", "far": "view:a"}


def test_set_view_own_splits_and_a_lone_hand_camera_goes_back_to_the_map(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, [("a", 0, 0, 0), ("b", 4, 0, 0), ("far", 900, 0, 0)])
    with con:
        views.set_view(con, "far", "same", "a")
        views.set_view(con, "far", "own", None)
    assert [(g.cameras, g.how) for g in views.groups(con)] == [(["a", "b"], "hand")]
    with con:
        views.set_view(con, "b", "own", None)          # a is alone in its hand group now: back to the map
    got = dict(con.execute("SELECT camera, view_group FROM cameras"))
    assert got == {"a": None, "b": views.OWN, "far": views.OWN}
    assert views.groups(con) == []
    with con:
        views.set_view(con, "b", "auto", None)
    assert [g.cameras for g in views.groups(con)] == [["a", "b"]]


def test_set_view_refuses_bad_choices(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, [("a", 0, 0, 0)])
    with pytest.raises(LookupError):
        views.set_view(con, "nope", "own")
    with pytest.raises(LookupError):
        views.set_view(con, "a", "same", "nope")
    with pytest.raises(ValueError):
        views.set_view(con, "a", "same", "a")
    with pytest.raises(ValueError):
        views.set_view(con, "a", "sideways")


def hand(con):
    return [(g.cameras, g.how) for g in views.groups(con)]


FAR = [("a", 0, 0, 0), ("b", 900, 0, 0), ("c", 1800, 0, 0), ("d", 2700, 0, 0), ("e", 3600, 0, 0)]


@pytest.mark.parametrize("n", [2, 3, 4])
def test_set_group_takes_any_number_and_is_the_same_from_every_member(tmp_path, n):
    con = db.init(tmp_path / "v.db")
    seed(con, FAR)
    want = list("abcd")[:n]
    for me in want:                                     # saved again from each one's form: nothing changes
        with con:
            views.set_group(con, me, [c for c in want if c != me])
        assert hand(con) == [(want, "hand")]


def test_set_group_brings_the_other_group_along_and_unchecking_takes_only_that_camera_out(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, FAR)
    with con:
        views.set_group(con, "a", ["b"])
        views.set_group(con, "c", ["d"])
        views.set_group(con, "a", ["b", "c"])           # c brings d
    assert hand(con) == [(["a", "b", "c", "d"], "hand")]
    with con:
        views.set_group(con, "a", ["c", "d"])           # b unchecked
    assert hand(con) == [(["a", "c", "d"], "hand")]
    assert dict(con.execute("SELECT camera, view_group FROM cameras"))["b"] is None


def test_the_middle_of_a_chain_can_leave_and_the_ends_stay_together(tmp_path):
    chain = [("a", 0, 0, 0), ("b", 12, 0, 0), ("c", 24, 0, 0)]                # a-b and b-c overlap, a-c don't
    for how in ("unchecked", "own"):
        con = db.init(tmp_path / f"{how}.db")
        seed(con, chain)
        assert hand(con) == [(["a", "b", "c"], "map")]
        assert views.overlap(*[c for c in views._rows(con) if c.camera != "b"]) < views.MIN_OVERLAP
        with con:
            views.set_group(con, "a", ["c"]) if how == "unchecked" else views.set_view(con, "b", "own")
        assert hand(con) == [(["a", "c"], "hand")], how


def test_a_deleted_camera_leaves_the_group(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, [("a", 0, 0, 0), ("b", 4, 0, 0), *FAR[2:4]])
    with con:
        views.set_group(con, "a", ["c", "d"])           # b was with a on the map: unchecked
        con.execute("DELETE FROM cameras WHERE camera = 'd'")
    assert hand(con) == [(["a", "c"], "hand")]
    with con:
        con.execute("DELETE FROM cameras WHERE camera = 'c'")
    assert hand(con) == [(["a", "b"], "map")]            # a alone in its group: back to the map
    assert views.summary(con)["cameras"]["a"]["view"] == "auto"


def test_an_older_single_pick_shows_and_grows(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, FAR)
    with con:
        con.execute("UPDATE cameras SET view_group = 3 WHERE camera IN ('a', 'b')")     # as an older server stored it
        views.set_group(con, "b", ["a", "e"])
    assert hand(con) == [(["a", "b", "e"], "hand")]
    with con:
        views.set_view(con, "c", "same", "e")            # an older app's single pick
    assert hand(con) == [(["a", "b", "c", "e"], "hand")]


def test_set_group_refuses_bad_choices(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, FAR)
    for bad, err in ((["nope"], LookupError), ([], ValueError), (["a"], ValueError), (["a", "b"], ValueError)):
        with pytest.raises(err):
            views.set_group(con, "a", bad)
    assert hand(con) == []


def test_camera_groups_gives_every_camera_a_key(tmp_path):
    con = db.init(tmp_path / "v.db")
    seed(con, [("a", 0, 0, 0), ("b", 300, 0, 0)])
    assert views.camera_groups(con) == {"a": "a", "b": "b"}


# --------------------------------------------------------------------------- schema 18
def test_schema_17_gets_range_and_view_and_runs_twice(tmp_path):
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at, facing) VALUES ('creek', 'Creek', '2026-01-01', 90)")
    drop_columns(con, "cameras", "range_m", "view_group")
    with con:
        con.execute("UPDATE meta SET value = '17' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    r = con.execute("SELECT name, facing, range_m, view_group FROM cameras WHERE camera = 'creek'").fetchone()
    assert tuple(r) == ("Creek", 90, None, None)
    db._migrate_17_to_18(con)
    cols = [r[1] for r in con.execute("PRAGMA table_info(cameras)")]
    assert cols.count("range_m") == 1 and cols.count("view_group") == 1
    con.close()


# --------------------------------------------------------------------------- the API
@pytest.fixture
def cams(service, source):
    from fastapi.testclient import TestClient
    from chforecast.api import create_app
    client = TestClient(create_app(service))
    pid = two_properties(client, service, source, days=3)
    return client, pid


def place(client, cam, east, facing=0, **kw):
    body = {"lat": round(LAT, 6), "lon": round(LON + east * M_LON, 6), "facing": facing, "fov": 50, **kw}
    r = client.patch(f"/api/v1/cameras/{cam}", headers=ADMIN, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_range_is_saved_and_cleared(cams):
    client, _ = cams
    assert place(client, "creek", 0, range_m=45)["range_m"] == 45
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"note": "x"}).json()["range_m"] == 45
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"range_m": None}).json()["range_m"] is None


@pytest.mark.parametrize("bad", [0, 2, 151, 30.5, "30", True])
def test_any_other_range_is_422(cams, bad):
    client, _ = cams
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"range_m": bad}).status_code == 422


def test_groups_across_properties_from_the_map_and_by_hand(cams):
    client, pid = cams
    place(client, "north", 0)
    place(client, "creek", 3)          # another property, the same spot
    place(client, "south", 400)
    v = client.get("/api/v1/camera-views", headers=ADMIN).json()
    assert [(g["cameras"], g["how"]) for g in v["groups"]] == [(["creek", "north"], "map")]
    assert v["groups"][0]["text"].endswith("watch the same spot")
    assert v["cameras"]["south"] == {"view": "auto", "group": None, "placed": True, "range_m": None}
    assert v["default_range_m"] == views.DEFAULT_RANGE_M
    r = client.put("/api/v1/cameras/south/view", headers=ADMIN, json={"view": "same", "with": "north"})
    assert r.status_code == 200, r.text
    assert [(g["cameras"], g["how"]) for g in r.json()["groups"]] == [(["creek", "north", "south"], "hand")]
    assert {c["camera"]: c["view"] for c in client.get("/api/v1/cameras", headers=ADMIN).json()} == \
        {"north": "hand", "south": "hand", "creek": "hand"}
    r = client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "own"})
    assert [g["cameras"] for g in r.json()["groups"]] == [["north", "south"]]
    season = client.get("/web/api/season", headers=ADMIN).json()       # the web app's Cameras card reads this
    assert [g["cameras"] for g in season["views"]["groups"]] == [["north", "south"]]
    assert {c["camera"]: c["view"] for c in season["cameras"]}["creek"] == "own"


def test_view_put_takes_a_list_and_rebuilds_once_in_the_background(cams, service, monkeypatch):
    client, _ = cams
    asked = []
    monkeypatch.setattr(service, "setup_changed", lambda: asked.append(1))
    url = "/api/v1/cameras/creek/view"
    r = client.put(url, headers=ADMIN, json={"view": "same", "with": ["north", "south"]})
    assert r.status_code == 200 and [g["cameras"] for g in r.json()["groups"]] == [["creek", "north", "south"]]
    assert asked == [1]
    assert client.put(url, headers=ADMIN, json={"view": "same", "with": ["north", "south"]}).status_code == 200
    assert asked == [1]                                                         # nothing changed: nothing rebuilt
    for bad, code in (([], 422), (["creek"], 422), (["nope"], 404), ([1], 422), ({"a": 1}, 422)):
        assert client.put(url, headers=ADMIN, json={"view": "same", "with": bad}).status_code == code, bad
    assert client.put(url, headers=ADMIN, json={"view": "own"}).status_code == 200
    assert [g["cameras"] for g in client.get("/api/v1/camera-views", headers=ADMIN).json()["groups"]] == [["north", "south"]]


def test_view_put_errors(cams):
    client, _ = cams
    assert client.put("/api/v1/cameras/nope/view", headers=ADMIN, json={"view": "own"}).status_code == 404
    assert client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "same", "with": "nope"}).status_code == 404
    assert client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "same", "with": "creek"}).status_code == 422
    assert client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "same"}).status_code == 404
    assert client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "maybe"}).status_code == 422


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos", "one_cam_photos"])
def test_no_share_key_gets_views_or_can_set_them(world, who):
    client, hdr = world["client"], world[who]
    for cam, east in (("north", 0), ("creek", 3)):
        assert client.patch(f"/api/v1/cameras/{cam}", headers=ADMIN, json={
            "lat": LAT, "lon": LON + east * M_LON, "facing": 0, "range_m": 40}).status_code == 200
    assert client.get("/api/v1/camera-views", headers=hdr).status_code in (401, 403)
    assert client.put("/api/v1/cameras/creek/view", headers=hdr, json={"view": "own"}).status_code in (401, 403)
    assert client.patch("/api/v1/cameras/creek", headers=hdr, json={"range_m": 50}).status_code in (401, 403)
    for path in ("/api/v1/properties", "/web/api/season"):
        r = client.get(path, headers=hdr)
        if r.status_code == 200:
            leaked = keys_in(r.json()) & {"range_m", "view", "views", "view_group", "lat", "lon"}
            assert not leaked, (who, path, leaked)


# --------------------------------------------------------------------------- counting
def test_cameras_watching_one_spot_count_once_across_properties(cams, service):
    """north and south (property 1) and creek (property 2) catch the same deer at 06:00, 06:10 and 06:05 each day.
    Grouped as one spot, the combined view counts that morning once (creek's 06:05 is a copy of property 1's visit;
    property 1 is the home: six photos each, the lower id); creek's 17:00 visits stay. Each property keeps its own
    visits and running hours; the copied hours count once in the combined total."""
    from chforecast import fcmodel, places
    client, pid = cams
    def tiles(q=""):
        return client.get("/web/api/season" + q, headers=ADMIN).json()["tiles"]["visits"]
    before = tiles()
    assert client.put("/api/v1/cameras/north/view", headers=ADMIN, json={"view": "same", "with": "creek"}).status_code == 200
    assert client.put("/api/v1/cameras/south/view", headers=ADMIN, json={"view": "same", "with": "creek"}).status_code == 200
    c = service.reader()
    key = views.camera_groups(c)["creek"]
    assert views.shared(c) == {"north": (key, 1), "south": (key, 1), "creek": (key, 1)}
    assert views.shared(c, {"north", "creek"}) == {"north": (key, pid), "creek": (key, pid)}   # creek: more photos
    assert views.shared(c, {"north", "south"}) == {}                  # creek not selected: nothing to copy
    assert tiles() == before - 3                   # one morning visit a day instead of two, for 3 days
    blocks = fcmodel.gather(c, service.settings, set(places.camera_props(c)))
    assert [b.pl.property_id for b in blocks] == [1, pid]               # every property keeps its own
    assert set(blocks[0].ncam.values()) == {1}     # north and south, one spot: their running hours count once
    assert blocks[1].dup_hours and blocks[1].dup_hours <= set(blocks[1].act) and not blocks[0].dup_hours
    from chforecast import forecast
    fc = forecast.build(c, service.settings)
    assert fc["fit_hours"] == sum(p["fit_hours"] for p in fc["properties"]) - len(blocks[1].dup_hours)
    # one property's own view is never changed by a group
    assert tiles("?properties=1") == 3 and tiles(f"?properties={pid}") == 6


def test_a_property_whose_only_camera_is_grouped_keeps_its_own_forecast(client, service, source):
    """Regression: creek (the only camera of property 2) watching the same spot as north (property 1) must not take
    property 2 out of the combined forecast. It keeps its own forecast, from creek's own visits, as when alone."""
    from chforecast import fcmodel, forecast, places
    pid = two_properties(client, service, source, days=20)
    c = service.reader()
    allcams = set(places.camera_props(c))
    own = {b.pl.property_id: (b.sightings, b.act) for b in fcmodel.gather(c, service.settings, allcams)}
    fc0 = forecast.build(c, service.settings)
    assert client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "same", "with": "north"}).status_code == 200
    c = service.reader()
    fc = forecast.build(c, service.settings)
    assert [p["property_id"] for p in fc["properties"]] == [p["property_id"] for p in fc0["properties"]] == [1, pid]
    p2 = next(p for p in fc["properties"] if p["property_id"] == pid)
    assert p2["animals"] and p2["fit_hours"] == next(p for p in fc0["properties"] if p["property_id"] == pid)["fit_hours"]
    after = {b.pl.property_id: (b.sightings, b.act) for b in fcmodel.gather(c, service.settings, allcams)}
    assert after == own                            # each property's own visits and hours, unchanged
    alone = forecast.build(c, service.settings, cameras=["creek"])
    assert set(alone["animals"]) == set(p2["animals"])
    # the combined numbers never count more (creek is the home here, 40 photos to north's 20; north's visits are
    # with south's, a camera that isn't on the spot, so they aren't copies: the first test has the drop)
    assert fc["fit_hours"] <= fc0["fit_hours"]
    for g in fc["animals"]:
        assert fc["animals"][g]["visits"] <= fc0["animals"][g]["visits"]


def test_a_group_change_rebuilds_the_forecast_and_self_check(cams, service, monkeypatch):
    client, _ = cams
    calls = []
    # a saved default location: the camera spots don't move the property's location (that case: test_location.py)
    monkeypatch.setattr(service.settings, "lat", 33.30)
    monkeypatch.setattr(service.settings, "lon", -108.45)
    monkeypatch.setattr(service, "request_forecast", lambda *a, **k: calls.append("forecast"))
    monkeypatch.setattr(service, "request_selfcheck", lambda *a, **k: calls.append("selfcheck"))
    assert client.patch("/api/v1/cameras/creek", headers=ADMIN, json={"facing": 45}).status_code == 200
    assert calls == []                              # no location: no group changed
    place(client, "north", 0)
    assert calls == []
    place(client, "creek", 3)                       # now they overlap
    assert calls == ["forecast", "selfcheck"]
    client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "auto"})   # already from the map
    assert calls == ["forecast", "selfcheck"]
    client.put("/api/v1/cameras/creek/view", headers=ADMIN, json={"view": "own"})
    assert calls == ["forecast", "selfcheck"] * 2
