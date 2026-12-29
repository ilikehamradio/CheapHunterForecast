"""QA round 2 decisions: plain units (visits a day everywhere), sit links that name the day, forms that close after
Save, fewer confirms, one notice in Detection models, 0 = automatic in both expert numbers, HEAD like GET.
Made-up data only."""
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import forecast, settings_store
from chforecast.api import create_app
from chforecast.config import Settings

from tests.test_properties import H, two_properties

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


# ------------------------------------------------------------------ U1: the sit link names the day


# ------------------------------------------------------------------ U2: visits a day, one unit everywhere


def test_visits_a_day_count_visits_over_calendar_days(client, service, source):
    # property 1: one doe visit a day (north + south 10 min apart); property 2: two a day (creek 06:05 and 17:00).
    # 60 visits in 20 calendar days = 3 a day, as the season log counts them; before, it said 1.5 "hours with a
    # visit a day" (averaged over each property's days) with everything picked
    pid = two_properties(client, service, source)
    forecast.rebuild(service.reader(), service.settings)
    doe = client.get("/api/v1/forecast", headers=H).json()["animals"]["doe"]
    assert doe["visits"] == 60 and doe["season_per_day"] == 3.0 and doe["recent_per_day"] == 3.0
    assert doe["n_visits"] == 60       # the hours the model fits on, as before
    one = client.get("/api/v1/forecast", headers=H, params={"properties": str(pid)}).json()["animals"]["doe"]
    assert one["visits"] == 40 and one["season_per_day"] == 2.0
    s = client.get("/web/api/season", headers=H).json()
    row = next(r for r in s["summary"] if r["group"] == "doe")
    assert row["visits"] == 60 and row["per_day"] == 3.0 and "days_pct" not in row
    tod = s["tod"]["doe"]
    assert tod[6] == 2.0 and tod[17] == 1.0 and sum(1 for v in tod if v) == 2


# ------------------------------------------------------------------ U4: no "Check them in Teach" while Teach is hidden


# ------------------------------------------------------------------ S1: forms close after Save


# ------------------------------------------------------------------ S2: no confirm on a simple delete; key reminder once


# ------------------------------------------------------------------ U6: one orange notice in Detection models


# ------------------------------------------------------------------ U5: 0 = automatic in both, and an off switch
def test_background_thumbnails_zero_is_automatic_and_off_is_its_own_switch(monkeypatch, tmp_path):
    for k in ("THUMB_WARMUP", "THUMB_WARMUP_MB_S"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    s = Settings.from_env()
    assert s.thumb_warmup is True and s.thumb_warmup_mb_s == 0
    monkeypatch.setenv("THUMB_WARMUP_MB_S", "0")             # an older .env: 0 turned them off, and still does
    assert Settings.from_env().thumb_warmup is False
    monkeypatch.setenv("THUMB_WARMUP", "true")
    assert Settings.from_env().thumb_warmup is True
    monkeypatch.setenv("THUMB_WARMUP_MB_S", "0.5")
    monkeypatch.delenv("THUMB_WARMUP")
    s = Settings.from_env()
    assert s.thumb_warmup is True and s.thumb_warmup_mb_s == 0.5


def test_warmup_rate_follows_the_switch_and_automatic(service):
    from chforecast import warmup
    w = service.warmer
    s = service.settings
    s.thumb_warmup, s.thumb_warmup_mb_s = True, 0
    assert w._rate() == warmup.DEFAULT_MB_S
    s.thumb_warmup_mb_s = 0.25
    assert w._rate() == 0.25
    s.thumb_warmup = False
    assert w._rate() == 0


def test_saved_settings_keep_off_from_before_and_save_the_switch_with_the_speed(client, service):
    con = service.reader()
    # a server from before: a saved 0 meant off
    with service.writer() as w:
        settings_store.save(w, {"thumb_warmup_mb_s": 0})
    assert settings_store.load(con)["thumb_warmup"] is False
    with service.writer() as w:
        settings_store.reset(w, "thumb_warmup_mb_s")
    # now: a 0 saved from the web app is automatic, saved with the switch as it is
    r = client.put("/web/api/admin/settings", headers=H, json={"thumb_warmup_mb_s": 0})
    assert r.status_code == 200 and r.json()["values"]["thumb_warmup"] is True and r.json()["values"]["thumb_warmup_mb_s"] == 0
    assert settings_store.load(service.reader()) == {"thumb_warmup": True, "thumb_warmup_mb_s": 0}
    r = client.put("/web/api/admin/settings", headers=H, json={"thumb_warmup": False})
    assert r.json()["values"]["thumb_warmup"] is False and service.settings.thumb_warmup is False


# ------------------------------------------------------------------ L2: HEAD like GET
def test_head_answers_like_get_without_a_body(client, tmp_path, monkeypatch):
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<!doctype html><title>pages</title>")
    monkeypatch.setenv("CHF_UI_DIR", str(tmp_path / "ui"))
    for path in ["/", "/api/v1/health", "/howto", "/favicon.ico"]:
        g, h = client.get(path), client.head(path)
        assert h.status_code == g.status_code == 200, path
        assert h.content == b"" and h.headers.get("content-type") == g.headers.get("content-type"), path
        assert h.headers.get("x-frame-options") == "DENY"
    # the same sign-in rules as its GET
    assert client.head("/api/v1/status").status_code == client.get("/api/v1/status").status_code == 401
    assert client.head("/api/v1/status", headers=H).status_code == 200


# ------------------------------------------------------------------ L1: long names in the picker; whole words in the table
