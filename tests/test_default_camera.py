"""The owner's default camera for new uploads: at most one, for the owner only, never left on a camera that's gone."""
import sqlite3

import pytest

from chforecast import db, photosync, reroot
from tests.oldschema import drop_columns
from tests.test_camera_views import cams  # noqa: F401  (fixture)
from tests.test_share_guard import ADMIN, client, keys_in, world  # noqa: F401  (fixtures)


def defaults(c):
    lists = [c.get("/api/v1/cameras", headers=ADMIN).json(), c.get("/api/v1/admin/uploads", headers=ADMIN).json()["cameras"],
             [x for p in c.get("/api/v1/properties", headers=ADMIN).json() for x in p["cameras"]],
             c.get("/web/api/season", headers=ADMIN).json()["cameras"]]
    assert all(isinstance(x["default"], bool) for xs in lists for x in xs)
    got = [[x["camera"] for x in xs if x["default"]] for xs in lists]
    assert got[0] == got[1] == got[2] == got[3], got
    return got[0]


def put(c, cam, on):
    r = c.patch(f"/api/v1/cameras/{cam}", headers=ADMIN, json={"default": on})
    assert r.status_code == 200, r.text
    return r.json()["default"]


def test_one_default_at_most(cams):  # noqa: F811
    c, _ = cams
    assert defaults(c) == []
    assert put(c, "north", True) is True and defaults(c) == ["north"]
    assert put(c, "creek", True) is True and defaults(c) == ["creek"]          # it moved
    assert put(c, "north", False) is False and defaults(c) == ["creek"]        # not the default: nothing changes
    c.patch("/api/v1/cameras/creek", headers=ADMIN, json={"name": "Creek two"})
    assert defaults(c) == ["creek"]                                            # a rename keeps it
    assert put(c, "creek", False) is False and defaults(c) == []
    for bad in ("yes", 1, "true"):
        assert c.patch("/api/v1/cameras/creek", headers=ADMIN, json={"default": bad}).status_code == 422
    assert c.patch("/api/v1/cameras/nope", headers=ADMIN, json={"default": True}).status_code == 404


def test_a_camera_that_goes_takes_it_along(cams, service):  # noqa: F811
    c, _ = cams
    put(c, "creek", True)
    with service.writer() as con:                       # its photos all went to another camera: it's dropped
        con.execute("UPDATE photos SET camera = 'north' WHERE camera = 'creek'")
        con.execute("UPDATE sightings SET camera = 'north' WHERE camera = 'creek'")
        assert photosync.drop_empty_cameras(con, set()) == ["creek"]
    assert defaults(c) == []
    with service.writer() as con:                       # a new camera of the same name starts without it
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('creek', 'Creek', '')")
    assert defaults(c) == []


def test_it_follows_a_camera_whose_folder_level_changes(service, source):
    from datetime import datetime
    source.add("trail/creek/1.jpg", datetime(2026, 11, 3, 6, 0))
    service.poll_once()
    service.work_once()
    with service.writer() as con:
        con.execute("UPDATE cameras SET is_default = 1 WHERE camera = 'trail'")
        size = con.execute("SELECT size FROM photos").fetchone()[0]
        got = reroot.apply(con, service.settings, "strip", "trail", {"creek/1.jpg": size})
        assert got["cameras_removed"] == ["trail"]
    rows = service.reader().execute("SELECT camera, is_default FROM cameras").fetchall()
    assert [tuple(r) for r in rows] == [("creek", 1)]


def test_never_two_even_in_the_database(cams, service):  # noqa: F811
    put(cams[0], "creek", True)
    with pytest.raises(sqlite3.IntegrityError), service.writer() as con:
        con.execute("UPDATE cameras SET is_default = 1 WHERE camera = 'north'")


@pytest.mark.parametrize("who", ["full", "fc_only", "act_only", "one_cam", "photos"])
def test_share_keys_neither_see_nor_set_it(world, who):  # noqa: F811
    c, hdr = world["client"], world[who]
    put(c, "creek", True)
    assert c.patch("/api/v1/cameras/creek", headers=hdr, json={"default": False}).status_code in (401, 403)
    seen = c.get("/web/api/season", headers=hdr)
    if seen.status_code == 200:
        assert all("default" not in x for x in seen.json()["cameras"])
    for p in c.get("/api/v1/properties", headers=hdr).json() or []:
        assert all("default" not in x for x in p["cameras"])


def test_schema_20_gets_it_and_runs_twice(tmp_path):
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('creek', 'Creek', '')")
        con.execute("DROP INDEX cameras_default")
    drop_columns(con, "cameras", "is_default")
    with con:
        con.execute("UPDATE meta SET value = '20' WHERE key = 'schema_version'")
    con.close()
    con = db.init(path)
    db._migrate_20_to_21(con)
    assert con.execute("SELECT is_default FROM cameras").fetchall()[0][0] == 0
    con.close()
