"""Security review, second round (made-up data only): Bring in results is all or nothing whatever stops it; a file
that would stop it is refused up front or merges whole; pages and the recount cope with odd times that are in a
database already; a species label named like something every JavaScript object has, or like a built-in group,
breaks nothing; and a real server's unchanged backup is never called damaged."""
import json
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import api, backup, cli, corrections, corrections_web, db, merge, models, pipeline, recount, web
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service
from chforecast.sources import LocalSource
from tests.conftest import FakeClassifier, FakeDetector, FakeSource, jpeg
from tests.test_merge import A, PW, T0, bring_in, check, counts, old_backup, photos_of, pick_top, processed_backup, server, stage
from tests.test_merge import client as merge_client, me, quick_kdf, wait_done  # noqa: F401  (fixtures)

WEB = Path(api.__file__).parent / "webapp"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node isn't installed")
# the season answer has a row for each day since the first photo: a camera that was never set (1970) makes that
# 56 years of days, about 1.4 MB, as it always has. Never more (year 5000 made it 72 MB).
SEASON_MOST = 2_000_000
READS = ("/web/api/season", "/api/v1/sightings", "/api/v1/visits", "/api/v1/cameras", "/api/v1/status")


def whole(path):
    """Every row of every table, and the ids the next rows would get: "exactly as it was" means all of it."""
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        return {t: sorted(con.execute(f"SELECT * FROM {t}").fetchall(), key=repr) for t in tables}
    finally:
        con.close()


def pages_work(sv):
    c = TestClient(create_app(sv), raise_server_exceptions=False)
    for path in READS:
        assert c.get(path, headers=A).status_code == 200, path
    return c


# --------------------------------------------------------------------------- all or nothing
class Stop(Exception):
    pass


def nth(real, n, exc=Stop):
    """real, but its n-th call raises instead (after the calls before it did their work)."""
    seen = []

    def f(*a, **k):
        seen.append(1)
        if len(seen) == n:
            raise exc("made to fail")
        return real(*a, **k)
    return f


def after(real, exc=Stop):
    def f(*a, **k):
        real(*a, **k)
        raise exc("made to fail")
    return f


def after_n(real, n):
    """real, but its n-th call raises once it has done its work."""
    seen = []

    def f(*a, **k):
        out = real(*a, **k)
        seen.append(1)
        if len(seen) == n:
            raise Stop("made to fail")
        return out
    return f


# where the merge is stopped: (module, name, a wrapper made afresh for each test). Early, in the middle of the
# photos, on the last photo, in the steps a photo takes, and at the very end; with ordinary errors, database errors
# and Ctrl-C.
STOPS = {
    "after the cameras were added": (merge, "_add_cameras", lambda: after(merge._add_cameras)),
    "first photo": (merge, "_merge_photo", lambda: nth(merge._merge_photo, 1)),
    "fourth photo": (merge, "_merge_photo", lambda: nth(merge._merge_photo, 4)),
    "last photo": (merge, "_merge_photo", lambda: nth(merge._merge_photo, 12)),
    "after the last photo": (merge, "_merge_photo", lambda: after_n(merge._merge_photo, 12)),
    "the note of how to undo the third": (merge, "_note_photo", lambda: nth(merge._note_photo, 3, TypeError)),
    "noted, then stopped": (merge, "_note_photo", lambda: after(merge._note_photo, sqlite3.IntegrityError)),
    "a photo's old results": (pipeline, "needs_models", lambda: nth(pipeline.needs_models, 9, sqlite3.OperationalError)),
    "the note of what was done": (db, "set_meta", lambda: nth(db.set_meta, 2)),
    "Ctrl-C in the middle": (merge, "_merge_photo", lambda: nth(merge._merge_photo, 7, KeyboardInterrupt)),
    "the progress line": (None, None, None),
}


@pytest.mark.parametrize("unseen", [False, True])
@pytest.mark.parametrize("where", list(STOPS))
def test_a_merge_that_is_stopped_anywhere_leaves_the_database_exactly_as_it_was(tmp_path, monkeypatch, where, unseen):
    def extra(con):                              # a camera with a location and a property of its own to bring along
        con.execute("INSERT INTO properties (name, note, created_at) VALUES ('North 40', '', '2026-01-01T00:00:00')")
        con.execute("UPDATE cameras SET property_id = 2, lat = 33.3, lon = -108.45 WHERE camera = 'ridge'")
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"), extra=extra)
    sv = server(tmp_path, "mine", FakeSource() if unseen else photos_of(cam_folder="ridge"))
    sv.poll_once()
    staged = stage(sv.settings, f, PW)
    before = whole(sv.settings.db_path)
    mod, name, wrapper = STOPS[where]
    progress = None
    with monkeypatch.context() as m:
        if where == "the progress line":
            def progress(done, total):
                if done:
                    raise Stop("made to fail")
        else:
            m.setattr(mod, name, wrapper())
        with pytest.raises((Stop, TypeError, sqlite3.Error, KeyboardInterrupt)):
            merge.apply(sv.settings, staged, unseen, progress=progress)
    assert whole(sv.settings.db_path) == before                    # every table, row for row
    pages_work(sv)
    res = merge.apply(sv.settings, stage(sv.settings, f, PW), unseen)   # and the same file then goes in whole
    assert res["merged"] == 12 and counts(sv.reader()) == {"done": 12}
    assert recount.recount(sv.reader(), sv.settings)["photos"] == 12
    pages_work(sv)


def test_animals_are_counted_only_once_everything_is_in(tmp_path):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    other = db.connect(sv.settings.db_path)
    seen = []
    merge.apply(sv.settings, stage(sv.settings, f, PW),
                progress=lambda done, total: seen.append(dict(other.execute(
                    "SELECT 'seen', count(*) FROM sightings UNION SELECT 'notes', count(*) > 0 FROM merge_undo").fetchall())))
    assert seen and all(x == {"seen": 0, "notes": 1} for x in seen)       # not even after the last photo
    assert counts(sv.reader()) == {"done": 6} and not merge.unfinished(other)
    # a server stopped right here counts them at its next start
    assert db.get_meta(other, "count_rules") is None
    recount.recount(other, sv.settings)
    assert other.execute("SELECT count(*) FROM sightings").fetchone()[0] == 6
    assert db.get_meta(other, "count_rules") == str(recount.RULES_VERSION)
    other.close()


def test_the_web_app_says_nothing_was_brought_in_and_it_is_true(merge_client, me, tmp_path, monkeypatch):  # noqa: F811
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"))
    before = whole(me.settings.db_path)
    j = check(merge_client, f).json()
    with monkeypatch.context() as m:
        m.setattr(merge, "_merge_photo", nth(merge._merge_photo, 9, sqlite3.OperationalError))
        assert merge_client.post("/web/api/admin/merge/apply", headers=A, json={"id": j["id"]}).status_code == 200
        j = wait_done(merge_client)
    assert j["state"] == "failed"
    assert j["error"] == ("Couldn't bring the results in. So nothing was brought in: this server's data is exactly as "
                          "it was. Check the file again and bring it in once more; if it stops again, the server's "
                          "log says where.")
    assert "busy or damaged" not in j["error"] and "made to fail" not in j["error"]     # no guess, no internals
    assert whole(me.settings.db_path) == before and not me.recount_pending
    j = check(merge_client, f).json()                              # what the message says to do works
    merge_client.post("/web/api/admin/merge/apply", headers=A, json={"id": j["id"]})
    assert wait_done(merge_client)["summary"]["merged"] == 12


def test_a_follow_up_that_fails_after_the_merge_doesnt_call_the_merge_failed(merge_client, me, tmp_path, monkeypatch):  # noqa: F811
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"))
    j = check(merge_client, f).json()
    monkeypatch.setattr(me, "request_recount", lambda *a, **k: (_ for _ in ()).throw(Stop("made to fail")))
    merge_client.post("/web/api/admin/merge/apply", headers=A, json={"id": j["id"]})
    j = wait_done(merge_client)
    assert j["state"] == "done" and j["summary"]["merged"] == 12 and counts(me.reader()) == {"done": 12}


def test_the_terminal_says_nothing_was_brought_in_and_it_is_true(tmp_path, monkeypatch, capsys):
    _, f = processed_backup(tmp_path, photos_of())
    sv = server(tmp_path, "me", photos_of())
    sv.poll_once()
    monkeypatch.setattr(cli.settings_store, "load_settings", lambda: sv.settings)
    pwf = tmp_path / "pw"
    pwf.write_text(PW + "\n")
    before = whole(sv.settings.db_path)
    with monkeypatch.context() as m:
        m.setattr(merge, "_merge_photo", nth(merge._merge_photo, 5, TypeError))
        with pytest.raises(SystemExit) as e:
            cli.main(["merge-results", str(f), "--password-file", str(pwf)])
    assert str(e.value) == ("merge failed (TypeError): nothing was brought in: this server's data is exactly as it "
                            "was. Check the file again and bring it in once more; if it stops again, the server's "
                            "log says where.")
    assert whole(sv.settings.db_path) == before and not list(sv.settings.data_dir.glob(".merge-*"))
    capsys.readouterr()
    # a recount that fails after the results are in: they stay, and the line says what to run
    monkeypatch.setattr(cli.recount, "recount", lambda *a, **k: (_ for _ in ()).throw(Stop("made to fail")))
    cli.main(["merge-results", str(f), "--password-file", str(pwf)])
    io = capsys.readouterr()
    assert "Brought in 6 photos" in io.out and "Run `chforecast recount`" in io.err
    assert counts(sv.reader()) == {"done": 6}


# --------------------------------------------------------------------------- refused up front, or merged whole
EDITS = [
    # R2-4: a species with no score, or with no source (the merge needs both)
    "UPDATE detections SET label_prob = NULL",
    "UPDATE detections SET label_source = NULL",
    "UPDATE detections SET label_prob = NULL WHERE det_id = (SELECT max(det_id) FROM detections)",
    # R2-5: a camera time before the year 1000 (written back as '1-01-05T00:00:00', which nothing can read)
    "UPDATE photos SET cam_time = '0001-01-05T00:00:00', ts = '0001-01-05T00:00:00'",
    "UPDATE photos SET cam_time = '0999-06-01T12:00:00', ts = '0999-06-01T12:00:00'",
    "UPDATE photos SET cam_time = '1-01-05T00:00:00', ts = '1-01-05T00:00:00'",
    # R2-6: the last days of 9999 (a week added overflows), and far-future years (a report years long)
    "UPDATE photos SET cam_time = '9999-12-27T23:59:59', ts = '9999-12-27T23:59:59'",
    "UPDATE photos SET cam_time = '5000-06-01T12:00:00', ts = '5000-06-01T12:00:00'",
    "UPDATE photos SET cam_time = '2200-01-01T00:00:00', ts = '2200-01-01T00:00:00' WHERE photo_id = 3",
    "UPDATE photos SET cam_time = '1969-12-31T23:59:59', ts = '1969-12-31T23:59:59' WHERE photo_id = 3",
    "UPDATE photos SET ts = '2200-01-06T00:00:00' WHERE photo_id = 3",
    # R2-7: an empty time
    "UPDATE photos SET cam_time = NULL, ts = ''",
    "UPDATE photos SET cam_time = '', ts = '' WHERE photo_id = 2",
    # the edges of what a server keeps: these are real and merge
    "UPDATE photos SET cam_time = '1970-01-01T00:00:00', ts = '1969-12-31T01:00:00'",
    "UPDATE photos SET cam_time = '2199-12-31T23:59:59', ts = '2200-01-01T22:59:59'",
]


@pytest.mark.parametrize("unseen", [False, True])
@pytest.mark.parametrize("sql", EDITS)
def test_a_file_is_refused_up_front_or_merges_whole_and_leaves_the_server_working(tmp_path, sql, unseen):
    other, _ = processed_backup(tmp_path, photos_of(cam_folder="ridge"))
    raw = sqlite3.connect(other.settings.db_path)
    with raw:
        raw.execute(sql)
    raw.close()
    f, _ = backup.create(other.settings, str(tmp_path / "edited.tar.gz.enc"), password=PW)
    sv = server(tmp_path, "mine", FakeSource() if unseen else photos_of(cam_folder="ridge"))
    sv.poll_once()
    before = whole(sv.settings.db_path)
    try:
        staged = stage(sv.settings, f, PW)
    except merge.MergeError as e:
        assert "nothing was merged" in str(e) and whole(sv.settings.db_path) == before
        assert "NULL" in sql or "'1-01-05" in sql, sql            # only a box without its score or source, or junk
        return
    merge.preview(sv.settings, staged, unseen)
    merge.apply(sv.settings, staged, unseen)
    recount.recount(sv.reader(), sv.settings)
    c = pages_work(sv)
    assert len(c.get("/web/api/season", headers=A).content) < SEASON_MOST
    con = sv.reader()                          # no time this server couldn't have written itself got in
    assert all(db.usable_ts(r[0]) for r in con.execute("SELECT ts FROM photos WHERE ts IS NOT NULL"))
    assert all(db.cam_time_ok(db.parse_ts(r[0])) for r in con.execute("SELECT cam_time FROM photos WHERE cam_time IS NOT NULL"))
    assert all(db.usable_ts(r[0]) for r in con.execute("SELECT ts FROM sightings"))


@pytest.mark.parametrize("sql,field", [
    ("UPDATE detections SET label_prob = NULL", "label_prob (the animal label's score)"),
    ("UPDATE detections SET label_source = NULL", "label_source (where the animal label came from)"),
])
def test_a_box_with_a_species_but_no_score_or_source_is_refused_in_plain_words(tmp_path, sql, field):
    _, f = processed_backup(tmp_path, photos_of(), extra=lambda con: con.execute(sql))
    sv = server(tmp_path, "mine", photos_of())
    with pytest.raises(merge.MergeError) as e:
        stage(sv.settings, f, PW)
    assert f"(a box's {field})" in str(e.value) and "Merge an unchanged backup instead" in str(e.value)


def test_a_photo_from_a_year_no_camera_has_is_left_for_this_server_and_the_rest_comes_in(tmp_path):
    # a server from before the rule did process a photo stamped year 3000: its real backup isn't called damaged
    def extra(con):
        con.execute("UPDATE photos SET cam_time = '3000-01-01T00:00:00', ts = '3000-01-01T00:00:00' WHERE photo_id = 2")
    _, f = processed_backup(tmp_path, photos_of(), extra=extra)
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    staged = stage(sv.settings, f, PW)
    pv = merge.preview(sv.settings, staged)
    assert (pv["match"], pv["not_processed"]) == (5, 1)
    assert "1 weren't processed in the file either (skipped)." in merge.describe(pv)
    assert merge.apply(sv.settings, staged)["merged"] == 5 and counts(sv.reader()) == {"done": 5, "queued": 1}


@pytest.mark.parametrize("version", [2, 3, 4])
def test_an_older_backup_stopped_halfway_changes_nothing_then_merges(tmp_path, monkeypatch, version):
    f = old_backup(tmp_path, version)
    sv = server(tmp_path, "mine", photos_of())
    sv.poll_once()
    staged = stage(sv.settings, f, None)
    before = whole(sv.settings.db_path)
    with monkeypatch.context() as m:
        m.setattr(merge, "_merge_photo", nth(merge._merge_photo, 4))
        with pytest.raises(Stop):
            merge.apply(sv.settings, staged)
    assert whole(sv.settings.db_path) == before
    assert merge.apply(sv.settings, staged)["merged"] == 6


# --------------------------------------------------------------------------- the photo reader keeps the same rule
def test_the_rule_for_camera_times_is_one_rule():
    ok = db.cam_time_ok
    assert ok(datetime(1970, 1, 1)) and ok(datetime(2000, 1, 1)) and ok(datetime(2199, 12, 31, 23, 59, 59))
    assert not ok(datetime(1969, 12, 31, 23, 59, 59)) and not ok(datetime(2200, 1, 1)) and not ok(datetime(1, 1, 5))
    assert not ok(datetime(9999, 12, 27)) and not ok(datetime.min) and not ok(datetime.max)
    for good in ("1970-01-01T00:00:00", "1969-12-28T00:00:00", "2200-01-04T23:59:59", "2026-10-03T06:00:00"):
        assert db.usable_ts(good), good
    for bad in ("", None, "1-01-05T00:00:00", "0999-06-01T12:00:00", "9999-12-27T23:59:59", "5000-06-01T12:00:00",
                "1969-12-27T23:59:59", "2200-01-05T00:00:00", "not a time", 5, b"2026-10-03T06:00:00"):
        assert not db.usable_ts(bad), bad
    con = sqlite3.connect(":memory:")                              # and the SQL form says the same
    for v in ("1970-01-01T00:00:00", "1969-12-28T00:00:00", "2200-01-04T23:59:59", "", None, "1-01-05T00:00:00",
              "0999-06-01T12:00:00", "9999-12-27T23:59:59", "1969-12-27T23:59:59", "2200-01-05T00:00:00"):
        assert bool(con.execute(f"SELECT {re.sub(r"\bts\b", "?1", db.TS_OK)}", (v,)).fetchone()[0]) == db.usable_ts(v), v


def test_a_photo_stamped_with_a_year_no_camera_has_fails_plainly_and_the_rest_are_processed(service, source):
    stamps = {"cam/y1.JPG": datetime(1, 1, 5), "cam/y999.JPG": datetime(999, 6, 1, 12), "cam/y1969.JPG": datetime(1969, 12, 31),
              "cam/y9999.JPG": datetime(9999, 12, 27, 23, 59, 59), "cam/y5000.JPG": datetime(5000, 6, 1),
              "cam/unset.JPG": datetime(1970, 1, 1), "cam/far.JPG": datetime(2199, 12, 31, 23, 59, 59),
              "cam/good.JPG": datetime(2026, 10, 3, 6)}
    for path, t in stamps.items():
        source.files[path] = jpeg(datetime(2026, 1, 1)).replace(b"2026:01:01 00:00:00", b"%04d:%02d:%02d %02d:%02d:%02d" % (
            t.year, t.month, t.day, t.hour, t.minute, t.second))
    service.poll_once()
    service.work_once()
    con = service.reader()
    got = {r["path"]: (r["status"], r["error"]) for r in con.execute("SELECT path, status, error FROM photos")}
    for path in ("cam/unset.JPG", "cam/far.JPG", "cam/good.JPG"):
        assert got[path][0] == "done", path
    for path in ("cam/y1.JPG", "cam/y999.JPG", "cam/y1969.JPG", "cam/y9999.JPG", "cam/y5000.JPG"):
        assert got[path][0] in ("error", "queued") and "no time in EXIF or file name" in got[path][1], path
    assert all(db.usable_ts(r[0]) for r in con.execute("SELECT ts FROM photos WHERE ts IS NOT NULL"))
    recount.recount(con, service.settings)
    pages_work(service)


# --------------------------------------------------------------------------- odd times already in a database
OLD = ["''", "'1-01-05T00:00:00'", "'0999-06-01T12:00:00'", "'9999-12-27T23:59:59'", "'5000-06-01T12:00:00'",
       "'2199-12-31T23:59:59'", "'1970-01-01T00:00:00'"]


@pytest.mark.parametrize("ts", OLD)
@pytest.mark.parametrize("which", ["one photo", "every photo"])
def test_an_odd_time_from_before_these_checks_stops_neither_the_report_nor_a_recount(tmp_path, ts, which):
    sv = server(tmp_path, "mine", photos_of(cam_folder="ridge"))
    sv.poll_once()
    sv.work_once()
    raw = sqlite3.connect(sv.settings.db_path)
    with raw:                                   # as a merge on an older version (no checks at all) could leave it
        where = "WHERE photo_id = 3" if which == "one photo" else ""
        raw.execute(f"UPDATE sightings SET ts = {ts} {where}")
        raw.execute(f"UPDATE photos SET ts = {ts} {where}")
    raw.close()
    recount.recount(sv.reader(), sv.settings)                      # R2-7: died on ''
    c = pages_work(sv)                                             # R2-6: /web/api/season was a 500
    r = c.get("/web/api/season", headers=A)
    days = r.json()["days"]
    today = datetime.now(sv.settings.zone).date()
    assert len(r.content) < SEASON_MOST and len(days) < (today.year - 1968) * 366 + web.DAYS_AHEAD
    assert max(days) <= (today + timedelta(days=web.DAYS_AHEAD + 7)).isoformat()
    if ts in ("'2199-12-31T23:59:59'", "'9999-12-27T23:59:59'") or which == "one photo":
        assert (today + timedelta(days=7)).isoformat() in days     # the coming week is always there
    if which == "one photo":
        assert r.json()["tiles"]["photos"] in (11, 12)             # the others are all there


# --------------------------------------------------------------------------- labels named like object members
MEMBERS = ["constructor", "toString", "hasOwnProperty", "__proto__", "valueOf", "prototype", "__defineGetter__"]
VISIT = ["2026-10-03T07:00:00", "2026-10-03T07:05:00", 2, "creek", 2, 0.9, "model", 50]


def node(js):
    r = subprocess.run(["node", "-e", "globalThis.window = globalThis; require(%s); const chfPlain = window.chfPlain;\n"
                        % json.dumps(str(WEB / "plain.js")) + js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr.strip().splitlines()[-4:]
    return json.loads(r.stdout)


def from_app(*names):
    """Top-level definitions of app.js, by name, as they are in the file."""
    lines = (WEB / "app.js").read_text().split("\n")
    out = []
    for n in names:
        hit = [i for i, x in enumerate(lines) if x.startswith((f"const {n} = ", f"function {n}("))]
        assert len(hit) == 1, n
        j = hit[0]
        while not lines[j].rstrip().endswith((";", "}")) or lines[j].count("{") > lines[j].count("}") and j == hit[0] \
                and lines[j + 1].startswith("  "):
            j += 1
        out.append("\n".join(lines[hit[0]:j + 1]))
    return "\n".join(out) + "\n"


@needs_node
@pytest.mark.parametrize("label", MEMBERS)
def test_a_label_named_like_an_object_member_does_not_stop_the_season_log(label):
    log = json.dumps({"doe": [VISIT], label: [VISIT]})             # as /web/api/season sends it
    got = node("const log = JSON.parse(%s), g = %s, d = '2026-10-03';"
               "console.log(JSON.stringify([chfPlain.onDay(log, 'doe', d).length, chfPlain.onDay(log, g, d).length,"
               " chfPlain.onDay({doe: log.doe}, g, d).length, chfPlain.dayUnits(log, ['doe', g], ['buck', 'doe'], d).length,"
               " chfPlain.dayUnits({[g]: log[g]}, [g], [g, 'doe'], d).length]));" % (json.dumps(log), json.dumps(label)))
    assert got == [1, 1, 0, 2, 1]        # its visit is found; where the label isn't in the log, nothing is


@needs_node
@pytest.mark.parametrize("label", MEMBERS)
def test_nothing_keyed_by_a_label_answers_with_what_every_object_has(label):
    # the season and forecast as the page keeps them (keyed, prepForecast): a label the server didn't send gives
    # nothing; one it did send gives the server's value, "__proto__" included; a tally starts at nothing
    js = (from_app("esc", "keyed", "prepForecast", "nameOf")
          + "const g = %s; let F = null;\n" % json.dumps(label)
          + "let S = keyed(JSON.parse(%s));\n" % json.dumps(json.dumps({"names": {"any": "Any animal"}, "log": {}, "tod": {}}))
          + "const empty = [nameOf(g), S.log[g] === undefined, S.tod[g] === undefined, chfPlain.own({}, g) === undefined];\n"
          + "F = prepForecast(JSON.parse(%s));\n" % json.dumps(json.dumps(
              {"animals": {"doe": {"name": "Doe"}}, "skipped": {}, "hours": [], "properties": [{"animals": {}}]}))
          + "const fc = [F.animals[g] === undefined, F.skipped[g] === undefined, F.properties[0].animals[g] === undefined, nameOf('doe')];\n"
          + "const sent = JSON.parse(%s);\n" % json.dumps(json.dumps({"names": {label: "Sent name"}, "log": {label: [VISIT]},
                                                                      "tod": {label: [1]}}))
          + "S = keyed(sent); F = prepForecast({animals: JSON.parse(%s).a, hours: []});\n" % json.dumps(json.dumps(
              {"a": {label: {"name": "Fc"}}}))
          + "const per = chfPlain.bare(); per[g] = (per[g] || 0) + 2;\n"
          + "console.log(JSON.stringify({empty, fc, full: [nameOf(g), S.log[g].length, S.tod[g][0], F.animals[g].name,"
          + " Object.keys(S.log)], per: [per[g], Object.keys(per)], clean: ({}).polluted === undefined && typeof ({}).toString === 'function'}));")
    got = node(js)
    assert got["empty"] == [label, True, True, True]
    assert got["fc"] == [True, True, True, "Doe"]
    assert got["full"] == ["Sent name", 1, 1, "Fc", [label]]
    assert got["per"] == [2, [label]] and got["clean"]


def test_every_page_script_keeps_label_keyed_things_off_plain_objects():
    app = (WEB / "app.js").read_text()
    for line in ("const galleryShown = chfPlain.bare();", "const galleryLists = chfPlain.bare();",
                 "const units = [], per = chfPlain.bare(); let deer = 0;",
                 'function keyed(s) { for (const k of ["names", "log", "tod"]) s[k] = chfPlain.bare(s[k]); return s; }',
                 'for (const k of ["animals", "skipped"]) if (o[k]) o[k] = chfPlain.bare(o[k]);'):
        assert line in app, line
    # the season is never kept as it came: each of the three places it is stored goes through keyed()
    assert app.count("S = keyed(s);") == 3 and "S = s;" not in app
    assert app.count("F = prepForecast(f)") + app.count("F = f ? prepForecast(f)") == 2 and "F = f;" not in app
    for name in ("models.js", "teach.js"):
        assert "const NAMES = Object.assign(Object.create(null), {" in (WEB / name).read_text(), name
    plain = (WEB / "plain.js").read_text()
    assert "r = new Map()" in plain and "log[g]" not in plain.split("const own = ")[1].replace("own(log, g)", "")


# --------------------------------------------------------------------------- a label named like a built-in group
@pytest.mark.parametrize("label", ["deer_all", "any", "label:deer_all"])
def test_a_label_named_like_a_built_in_group_does_not_replace_it(tmp_path, label):
    def one_box(con):
        con.execute("UPDATE detections SET label = ? WHERE det_id = (SELECT max(det_id) FROM detections)", (label,))
    _, f = processed_backup(tmp_path, photos_of(), extra=one_box)
    sv = server(tmp_path, "me", FakeSource())
    assert bring_in(sv.settings, stage(sv.settings, f, PW), add_unseen=True)["merged"] == 6
    season = TestClient(create_app(sv)).get("/web/api/season", headers=A).json()
    does = sum(v[2] for v in season["log"]["doe"])
    assert season["names"]["deer_all"] == "All deer" and season["names"]["any"] == "Any animal"
    assert sum(v[2] for v in season["log"]["deer_all"]) >= does > 0     # All deer still holds the does
    assert season["tiles"]["deer_all"] == len(season["log"]["deer_all"]) == len(season["log"]["doe"])
    assert season["groups"].count("deer_all") == 1 and "any" not in season["groups"]
    key = "label:" + label                                              # the animal is still there, on its own
    assert key in season["groups"] and len(season["log"][key]) == 1
    assert season["names"][key] == label.title()
    assert corrections.group_labels(key) == (label,)                    # "Wrong animal?" on its card finds its boxes


def test_group_keys_and_labels_map_one_to_one():
    labels = ["doe", "deer_all", "any", "label:any", "label:", "label:label:x", "other", "Mule deer", "constructor"]
    keys = [models.group_key(x) for x in labels]
    assert len(set(keys)) == len(labels) and [models.group_label(k) for k in keys] == labels
    assert not set(keys) & set(models.BUILT_IN_GROUPS)
    assert models.group_key("doe") == "doe" and models.group_key("Mule deer") == "Mule deer"   # ordinary ones unchanged
    assert set(web.group_defs({"doe", "deer_all", "any"})) == {"deer_all", "doe", "label:deer_all", "label:any"}
    assert corrections.group_labels("deer_all") == models.DEER and corrections.group_labels("any") is None
    long = "Odocoileus virginianus (white-tailed deer), adult male, antlered"       # its card can be fixed too
    assert corrections_web.Card(group=long, start="2026-10-03T06:00").group == long


# --------------------------------------------------------------------------- a real backup is never called damaged
def _round_trip(tmp_path, other, src_for_me):
    out, _ = backup.create(other.settings, str(tmp_path / "b.tar.gz"), password=None)
    sv = server(tmp_path, "me", src_for_me)
    sv.poll_once()
    staged = stage(sv.settings, out, None)
    return sv, merge.apply(sv.settings, staged)


@pytest.mark.parametrize("name", [
    "Odocoileus virginianus (white-tailed deer), adult male, antlered, " + "x" * 40,       # 106 characters
    "x" * 5000, "deer\tbuck", "line one\nline two", "bell\x07", "nbsp\x85end", "a\rb"])
def test_any_species_name_a_real_servers_list_can_hold_merges(tmp_path, name):
    class Named:
        def classify(self, crop):
            return name, 0.8, "model"
    src = photos_of()
    other = server(tmp_path, "other", src, token="other-server-token")
    other.classifier = Named()
    other.poll_once()
    other.work_once()
    assert other.reader().execute("SELECT DISTINCT label FROM detections").fetchall()[0][0] == name   # it stored it
    sv, res = _round_trip(tmp_path, other, src)
    assert res["merged"] == 6
    assert {r[0] for r in sv.reader().execute("SELECT label FROM detections")} == {name}
    recount.recount(sv.reader(), sv.settings)
    pages_work(sv)


@pytest.mark.parametrize("rel", ["ridge/IMG\t0001.JPG", "rid\tge/IMG_0001.JPG", "ridge/IMG\n0001.JPG", "rid\nge/IMG_0001.JPG",
                                 "ridge/IMG\x1b[2J.JPG", "rid ge/ IMG 0001 .JPG"])
def test_a_real_file_or_folder_name_with_a_tab_or_a_line_break_merges(tmp_path, rel):
    root = tmp_path / "photos"
    for i in range(3):
        p = root / "creek" / f"IMG_{i:04d}.JPG"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(jpeg(T0 + timedelta(minutes=i)))
    odd = root / rel
    odd.parent.mkdir(parents=True, exist_ok=True)
    odd.write_bytes(jpeg(T0 + timedelta(hours=1), color=(10, 20, 30)))
    d = tmp_path / "other"
    d.mkdir()
    s = Settings(data_dir=d, source="local:" + str(root), tz="America/Denver", weather_enabled=False,
                 api_token="other-server-token")
    other = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=LocalSource(str(root)))
    pick_top(other)
    other.poll_once()
    other.work_once()                           # the local source really lists and processes such a photo
    assert other.reader().execute("SELECT status FROM photos WHERE path = ?", (rel,)).fetchone()[0] == "done"
    sv, res = _round_trip(tmp_path, other, LocalSource(str(root)))
    assert res["merged"] == 4
    out = merge.describe(merge.preview(sv.settings, sv.settings.data_dir / ".merge-test.db", True))
    assert "\t" not in out and "\x1b" not in out                   # and the terminal shows such a name on its line
    pages_work(sv)


@pytest.mark.parametrize("path", ["cams//IMG_0001.JPG", "cams/./IMG_0001.JPG", "cams/IMG_0001.JPG/"])
def test_a_listed_path_with_an_empty_folder_name_merges(tmp_path, path):
    src = photos_of()
    src.add(path, T0 + timedelta(hours=5))      # an object store can hold such a key, and a server lists it
    other = server(tmp_path, "other", src, token="other-server-token")
    other.poll_once()
    other.work_once()
    _, res = _round_trip(tmp_path, other, src)
    assert res["merged"] >= 6


@pytest.mark.parametrize("sql,words", [
    ("UPDATE photos SET path = '../x.jpg' WHERE photo_id = 1", "a photo's path (it must stay inside the photo folder)"),
    ("UPDATE photos SET path = 'a/../../x.jpg' WHERE photo_id = 1", "a photo's path (it must stay inside the photo folder)"),
    ("UPDATE photos SET path = '/etc/passwd' WHERE photo_id = 1", "a photo's path (it must stay inside the photo folder)"),
    ("UPDATE photos SET path = '' WHERE photo_id = 1", "a photo's path (it is empty)"),
    ("UPDATE photos SET path = 'a' || char(0) || 'b' WHERE photo_id = 1", "a photo's path"),
])
def test_what_is_still_refused_about_a_path_is_said_truly(tmp_path, sql, words):
    def extra(con):
        con.execute("PRAGMA foreign_keys = OFF")
        con.execute(sql)
    _, f = processed_backup(tmp_path, photos_of(), extra=extra)
    sv = server(tmp_path, "mine", FakeSource())
    with pytest.raises(merge.MergeError) as e:
        stage(sv.settings, f, PW)
    assert f"({words})" in str(e.value)
    con = sqlite3.connect(":memory:")                              # a camera's folder is named as one
    assert merge._where(con, "cameras", None, "camera") == "a camera's folder name"
    assert merge._where(con, "photos", None, "camera") == "a photo's folder name"
    assert sv.reader().execute("SELECT count(*) FROM photos").fetchone()[0] == 0


# --------------------------------------------------------------------------- the terminal's preview
def test_the_terminals_preview_keeps_each_name_on_one_line(tmp_path, monkeypatch, capsys):
    def extra(con):
        con.execute("INSERT INTO properties (name, note, created_at) VALUES ('North' || char(10) || '40', '', '2026-01-01T00:00:00')")
        con.execute("UPDATE cameras SET property_id = 2, name = 'Creek' || char(10) || 'Cameras to add: fake' || char(9) "
                    "|| 'x' || char(13) WHERE camera = 'ridge'")
    _, f = processed_backup(tmp_path, photos_of(cam_folder="ridge"), extra=extra)
    sv = server(tmp_path, "me", FakeSource())
    monkeypatch.setattr(cli.settings_store, "load_settings", lambda: sv.settings)
    pwf = tmp_path / "pw"
    pwf.write_text(PW + "\n")
    cli.main(["merge-results", str(f), "--password-file", str(pwf), "--add-unseen", "--dry-run"])
    out = capsys.readouterr().out.splitlines()
    assert [x for x in out if x.startswith("Cameras to add: ")] == [
        "Cameras to add: Other name (main), Creek\\nCameras to add: fake\\tx\\r (ridge)"]
    assert "Properties to add: North\\n40" in out
    assert merge.shown("Cañón «norte» 鹿 <b>") == "Cañón «norte» 鹿 <b>"       # ordinary names as they are
    assert merge.shown("a\x1b[2Jb\x00") == "a\\x1b[2Jb\\x00"
    # stored as it is: only the terminal's line is changed
    cli.main(["merge-results", str(f), "--password-file", str(pwf), "--add-unseen"])
    assert sv.reader().execute("SELECT name FROM cameras WHERE camera = 'ridge'").fetchone()[0] \
        == "Creek\nCameras to add: fake\tx\r"


# --------------------------------------------------------------------------- docs
def test_the_reverse_proxy_page_says_how_the_owners_page_signs_in():
    doc = " ".join((Path(api.__file__).parents[2] / "docs/reverse-proxy.md").read_text().split())
    assert "sends the token in X-API-Token" not in doc
    assert "signs in with a cookie" in doc
