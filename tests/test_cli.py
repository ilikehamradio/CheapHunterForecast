"""The command line: share keys and status."""
import json

import pytest

from chforecast import access, cli, db


@pytest.fixture
def env(settings, monkeypatch):
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    con = db.init(settings.db_path)
    with con:
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('River farm', '2026-01-01')").lastrowid
        con.execute("INSERT INTO cameras (camera, property_id, name, created_at) VALUES ('creek', ?, 'Creek', "
                    "'2026-01-01')", (pid,))
        con.execute("INSERT INTO cameras (camera, name, created_at) VALUES ('north', 'North', '2026-01-01')")
    return settings, pid


def keys(s):
    return access.list_keys(db.init(s.db_path))


def test_share_create_with_camera_and_property(env, capsys):
    # regression: create passed the camera list where the time belongs, so --camera stored garbage
    s, pid = env
    cli.main(["share", "create", "Neighbor", "--camera", "north"])
    cli.main(["share", "create", "Buddy", "--scope", "activity", "--property", str(pid)])
    cli.main(["share", "create", "Everyone"])
    out = capsys.readouterr().out
    assert "camera north" in out and "every camera at River farm" in out and "all cameras" in out
    k = keys(s)
    assert [(x["label"], x["properties"], x["cameras"]) for x in k] == [
        ("Neighbor", None, ["north"]), ("Buddy", [pid], None), ("Everyone", None, None)]
    assert k[0]["created_at"][:2] == "20" and k[1]["scopes"] == ["activity"]


def test_share_create_rejects_unknown_property(env):
    with pytest.raises(SystemExit, match="no property"):
        cli.main(["share", "create", "Neighbor", "--property", "99"])


def test_share_create_rejects_a_blank_label(env):
    # a blank label showed as an empty row in Sharing & access (QA round 2)
    with pytest.raises(SystemExit, match="label: can't be empty"):
        cli.main(["share", "create", "   "])


def test_status_lists_properties(env, capsys):
    _, pid = env
    cli.main(["status"])
    st = json.loads(capsys.readouterr().out)
    assert [(p["property_id"], p["name"], [c["camera"] for c in p["cameras"]]) for p in st["properties"]] == [
        (1, "Main property", ["north"]), (pid, "River farm", ["creek"])]


def test_share_list_and_revoke(env, capsys):
    s, pid = env
    cli.main(["share", "create", "Neighbor", "--property", str(pid), "--camera", "north"])
    capsys.readouterr()
    cli.main(["share", "list"])
    listed = json.loads(capsys.readouterr().out)
    assert [(k["label"], k["properties"], k["cameras"]) for k in listed] == [("Neighbor", [pid], ["north"])]
    cli.main(["share"])                                               # list is the default
    assert json.loads(capsys.readouterr().out) == listed
    cli.main(["share", "revoke", str(listed[0]["key_id"])])       # revoked: kept, grayed, until deleted
    assert [k["revoked_at"] is not None for k in keys(s)] == [True]
    cli.main(["share", "delete", str(listed[0]["key_id"])])
    assert keys(s) == []
    for action in ("revoke", "delete"):
        with pytest.raises(SystemExit, match="no share key"):
            cli.main(["share", action, "99"])


def test_share_create_prints_the_activity_notice(env, capsys):
    cli.main(["share", "create", "Neighbor", "--scope", "activity"])
    assert access.ACTIVITY_NOTICE in capsys.readouterr().out
    cli.main(["share", "create", "Buddy", "--scope", "forecast", "--scope", "activity"])
    assert access.ACTIVITY_NOTICE in capsys.readouterr().out
    cli.main(["share", "create", "Friend"])                          # forecast only: no notice
    assert access.ACTIVITY_NOTICE not in capsys.readouterr().out
