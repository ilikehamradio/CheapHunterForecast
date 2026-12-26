"""Bad, empty and missing settings (bad-data sweep): from the web app, from .env and from a database an older
server, a bad restore or a hand edit left. Never a crash, a stored value that breaks the server later, or a silent
wrong number: a plain message that names the setting and says how to fix it."""
import json
import math
from dataclasses import fields

import pytest
from fastapi.testclient import TestClient

from chforecast import settings_store
from chforecast.api import create_app
from chforecast.config import Settings
from chforecast.service import Service

A = {"X-API-Token": "test-token"}
NOT_NULL = ["source", "tz", "poll_minutes", "visit_gap_minutes", "min_animal_conf", "recheck_below",
            "repeat_filter", "species_off", "camera_clock", "weather_enabled", "photo_reads", "thumb_warmup",
            "thumb_warmup_mb_s", "update_check"]


@pytest.fixture
def client(service):
    return TestClient(create_app(service), raise_server_exceptions=False)


# ---------------------------------------------------------------- the web app's Settings
@pytest.mark.parametrize("key", NOT_NULL)
def test_null_for_a_setting_that_needs_a_value_is_refused_and_not_saved(client, service, key):
    before = getattr(service.settings, key)
    r = client.put("/web/api/admin/settings", headers=A, json={key: None})
    assert r.status_code == 422
    assert key in r.json()["detail"] and "Reset" in r.json()["detail"]
    assert getattr(service.settings, key) == before
    assert key not in settings_store.load(service.reader())


@pytest.mark.parametrize("key", ["public_url", "season_opener", "rut_peak"])
def test_null_clears_a_text_setting_like_empty(client, service, key):
    r = client.put("/web/api/admin/settings", headers=A, json={key: None})
    assert r.status_code == 200
    assert getattr(service.settings, key) == ""


@pytest.mark.parametrize("body", [
    {"lat": 200, "lon": 0}, {"lat": 0, "lon": -181}, {"lat": "abc", "lon": 1}, {"lat": 33.3},
    {"lon": -108.45}, {"lat": None, "lon": 5}, {"lat": True, "lon": 5},
    {"tz": "Mars/Base"}, {"tz": ""}, {"tz": "EST5EDT; rm -rf"}, {"tz": 5},
    {"poll_minutes": 0}, {"poll_minutes": -5}, {"poll_minutes": 1.5}, {"poll_minutes": "ten"}, {"poll_minutes": 10 ** 12},
    {"visit_gap_minutes": 0}, {"visit_gap_minutes": 181}, {"min_animal_conf": 0}, {"min_animal_conf": 1.5},
    {"recheck_below": 0.1}, {"camera_clock": "sometimes"}, {"camera_clock": ""}, {"species_off": "bear"},
    {"species_off": ["Bear"]}, {"species_off": ["doe"]}, {"species_off": [1]}, {"photo_reads": 17},
    {"thumb_warmup_mb_s": -1}, {"season_opener": "02-30"}, {"season_opener": "13-01"}, {"season_opener": "soon"},
    {"rut_peak": "11-31"}, {"public_url": "not a url"}, {"public_url": "ftp://x"}, {"source": "ftp://x"},
    {"source": ""}, {"weather_enabled": "maybe"},
])
def test_junk_settings_get_a_plain_422_and_change_nothing(client, service, body):
    before = settings_store.snapshot(service.settings)
    r = client.put("/web/api/admin/settings", headers=A, json=body)
    assert r.status_code in (400, 422), (body, r.status_code, r.text)
    d = r.json()["detail"]
    assert isinstance(d, str) and d.strip() and "Traceback" not in d
    assert settings_store.snapshot(service.settings) == before
    assert settings_store.load(service.reader()) == {}


def test_nan_and_infinity_are_refused(client, service):
    for raw in (b'{"lat": NaN, "lon": 1}', b'{"min_animal_conf": NaN}', b'{"lat": Infinity, "lon": 1}',
                b'{"thumb_warmup_mb_s": Infinity}'):
        r = client.put("/web/api/admin/settings", headers={**A, "Content-Type": "application/json"}, content=raw)
        assert r.status_code == 422, raw
    assert service.settings.lat is None and math.isfinite(service.settings.min_animal_conf)


def test_resetting_an_unknown_or_odd_key(client):
    for k in ("nope", "api_token", "data_dir", "..", "%00"):
        assert client.delete(f"/web/api/admin/settings/{k}", headers=A).status_code == 404


# ---------------------------------------------------------------- saved settings an older server left behind
@pytest.mark.parametrize("key,raw", [
    ("visit_gap_minutes", "null"), ("poll_minutes", "null"), ("poll_minutes", '"5"'), ("poll_minutes", "0"),
    ("poll_minutes", "2.5"), ("min_animal_conf", "7"), ("recheck_below", '"high"'), ("tz", '"Mars/Base"'),
    ("tz", "null"), ("tz", '""'), ("camera_clock", '"sometimes"'), ("repeat_filter", '"yes"'),
    ("repeat_filter", "1"), ("species_off", '"bear"'), ("species_off", "[1, 2]"), ("lat", "200"),
    ("lat", '"33.3"'), ("source", "null"), ("public_url", "5"), ("photo_reads", "99"), ("thumb_warmup", "null"),
    ("sftp_mode", '"everything"'), ("weather_enabled", "{}"), ("lat", "not json"), ("season_opener", "[]"),
])
def test_a_bad_saved_value_is_skipped_with_a_warning_and_the_server_starts(settings, source, key, raw, caplog):
    Service(settings, detector=None, classifier=None, source=source)          # makes the database
    import sqlite3
    con = sqlite3.connect(settings.db_path)
    con.execute("INSERT INTO settings (key, value) VALUES (?, ?)", (key, raw))
    con.commit()
    con.close()
    caplog.set_level("WARNING")
    fresh = Settings(**{f.name: getattr(settings, f.name) for f in fields(Settings)})
    svc = Service(fresh, detector=None, classifier=None, source=source)
    assert getattr(svc.settings, key) == getattr(settings, key)                 # the .env value, not the junk
    assert key in caplog.text and "set it again in Settings" in caplog.text
    svc.poll_once()
    svc.work_once()
    c = TestClient(create_app(svc), raise_server_exceptions=False)
    assert c.get("/web/api/admin/settings", headers=A).status_code == 200
    assert c.get("/api/v1/status", headers=A).status_code == 200


def test_good_saved_values_still_load(service):
    with service.writer() as con:
        settings_store.save(con, {"poll_minutes": 7, "lat": 33.3, "lon": -108.45, "tz": "America/Chicago",
                                  "species_off": ["bear"], "camera_clock": "always_dst", "season_opener": "11-15"})
    got = settings_store.load(service.reader())
    assert got["poll_minutes"] == 7 and isinstance(got["poll_minutes"], int)
    assert got["lat"] == 33.3 and got["tz"] == "America/Chicago" and got["species_off"] == ["bear"]


def test_every_editable_setting_has_a_check():
    # a new setting added to EDITABLE gets a type check from its default; this keeps the two in step
    for k in settings_store.EDITABLE:
        assert settings_store.problem(k, getattr(Settings(), k)) is None, k


# ---------------------------------------------------------------- .env
ENV_JUNK = [
    ("LAT", "abc", "lat", None), ("LAT", "200", "lat", None), ("LON", "nan", "lon", None),
    ("TZ", "Mars/Base", "tz", "America/Denver"), ("TZ", "../../etc/passwd", "tz", "America/Denver"),
    ("POLL_MINUTES", "0", "poll_minutes", 5), ("POLL_MINUTES", "five", "poll_minutes", 5),
    ("POLL_MINUTES", "2.5", "poll_minutes", 5), ("VISIT_GAP_MINUTES", "-3", "visit_gap_minutes", 10),
    ("MIN_ANIMAL_CONF", "5", "min_animal_conf", 0.6), ("MIN_ANIMAL_CONF", "inf", "min_animal_conf", 0.6),
    ("RECHECK_BELOW", "x", "recheck_below", 0.6), ("CAMERA_CLOCK", "sometimes", "camera_clock", "local"),
    ("SFTP_PORT", "99999", "sftp_port", 2222), ("SFTP_PORT", "ssh", "sftp_port", 2222),
    ("PHOTO_READS", "lots", "photo_reads", 0), ("THUMB_WARMUP_MB_S", "fast", "thumb_warmup_mb_s", 0.0),
]


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for k in ("LAT", "LON", "TZ", "POLL_MINUTES", "VISIT_GAP_MINUTES", "MIN_ANIMAL_CONF", "RECHECK_BELOW",
              "CAMERA_CLOCK", "SFTP_PORT", "PHOTO_READS", "THUMB_WARMUP_MB_S", "THUMB_WARMUP"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return monkeypatch


@pytest.mark.parametrize("name,value,field,want", ENV_JUNK)
def test_junk_in_env_starts_with_the_default_and_says_which_line(clean_env, name, value, field, want):
    clean_env.setenv(name, value)
    if name == "LAT":
        clean_env.setenv("LON", "-108.45")
    if name == "LON":
        clean_env.setenv("LAT", "33.3")
    s = Settings.from_env()
    assert getattr(s, field) == want
    if name in ("LAT", "LON"):
        assert s.lat is None and s.lon is None          # half a location is no location
    assert any(p.startswith(f"{name}=") and "Fix it in .env" in p for p in s.env_problems), s.env_problems


@pytest.mark.parametrize("have,gone", [("LAT", "LON"), ("LON", "LAT")])
def test_half_a_location_in_env_is_named(clean_env, have, gone):
    clean_env.setenv(have, "33.3" if have == "LAT" else "-108.45")
    s = Settings.from_env()
    assert s.lat is None and s.lon is None
    assert any(f"but {gone} isn't" in p for p in s.env_problems)


def test_empty_and_blank_env_values_are_defaults_without_a_warning(clean_env):
    for k in ("LAT", "LON", "TZ", "POLL_MINUTES", "MIN_ANIMAL_CONF", "CAMERA_CLOCK"):
        clean_env.setenv(k, "  " if k != "TZ" else "")
    s = Settings.from_env()
    assert s.lat is None and s.tz == "America/Denver" and s.poll_minutes == 5 and s.camera_clock == "local"
    assert s.env_problems == []


def test_good_env_values_still_work(clean_env):
    for k, v in {"LAT": "33.3", "LON": "-108.45", "TZ": "America/Chicago", "POLL_MINUTES": " 7 ",
                 "CAMERA_CLOCK": "ALWAYS_DST", "PHOTO_READS": "50"}.items():
        clean_env.setenv(k, v)
    s = Settings.from_env()
    assert (s.lat, s.lon, s.tz, s.poll_minutes, s.camera_clock, s.photo_reads) == \
        (33.3, -108.45, "America/Chicago", 7, "always_dst", 16)
    assert s.env_problems == []


def test_env_problems_reach_the_settings_page(clean_env, source):
    clean_env.setenv("POLL_MINUTES", "often")
    s = Settings.from_env()
    s.source, s.weather_enabled, s.api_token = "local:/nowhere", False, "test-token"
    svc = Service(s, detector=None, classifier=None, source=source)
    r = TestClient(create_app(svc)).get("/web/api/admin/settings", headers=A).json()
    assert any("POLL_MINUTES=often" in p for p in r["warnings"]["env"])
    json.dumps(r)
