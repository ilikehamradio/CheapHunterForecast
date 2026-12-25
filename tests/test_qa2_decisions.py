"""QA round 2 decisions: plain units (visits a day everywhere), sit links that name the day, forms that close after
Save, fewer confirms, one notice in Detection models, 0 = automatic in both expert numbers, HEAD like GET.
Made-up data only."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast import forecast, settings_store
from chforecast.api import create_app
from chforecast.config import Settings

from tests.test_properties import H, two_properties

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
APP = (WEB / "app.js").read_text()
CSS = (WEB / "app.css").read_text()
MODELS = (WEB / "models.js").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def plain(expr: str):
    js = "globalThis.window = globalThis; require(" + json.dumps(str(WEB / "plain.js")) + ");\n"
    out = subprocess.run(["node", "-e", js + "const P = window.chfPlain; console.log(JSON.stringify(" + expr + "));"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


# ------------------------------------------------------------------ U1: the sit link names the day
@needs_node
def test_sit_link_names_tomorrow_and_later_days():
    assert plain("[P.sitLink(7, 0), P.sitLink(16, 0), P.sitLink(21, 0)]") == [
        "See this morning ›", "See this evening ›", "See these hours ›"]
    assert plain("[P.sitLink(7, 1), P.sitLink(12, 1), P.sitLink(16, 1), P.sitLink(21, 1)]") == [
        "See tomorrow morning ›", "See tomorrow afternoon ›", "See tomorrow evening ›", "See tomorrow ›"]
    assert plain("[P.sitLink(7, 3, P.DAYS[5]), P.sitLink(16, 6, P.DAYS[3]), P.sitLink(21, 2, P.DAYS[6])]") == [
        "See Saturday morning ›", "See Thursday evening ›", "See Sunday ›"]
    # the card passes the sit's day: days from today and its weekday (Monday first, as dow())
    assert "window.chfPlain.sitLink(h, Math.floor((hx.t - today()) / DAY), window.chfPlain.DAYS[dow(hx.t)])" in APP


# ------------------------------------------------------------------ U2: visits a day, one unit everywhere
@needs_node
def test_visits_a_day_in_plain_words():
    xs = [3, 2.6, 1, 1.3, 0.7, 0.5, 0.25, 0.01, 0]
    assert plain("[" + ",".join(f"P.perDay({x})" for x in xs) + "]") == [
        "3 visits a day", "about 3 visits a day", "1 visit a day", "about 1 visit a day", "about 1 visit a day",
        "about 1 visit every 2 days", "about 1 visit every 4 days", "less than 1 visit a month", "no visits yet"]
    assert plain("P.perDay(3, 'deer visit')") == "3 deer visits a day"
    assert plain("[P.perDayShort(2.44), P.perDayShort(0.25), P.perDayShort(0.01), P.perDayShort(0), P.perDayShort(12.4)]") == [
        "2.4", "0.3", "<0.1", "", "12"]


def test_no_screen_says_how_often_in_another_unit():
    # the old ways: "% of days", "hours with a visit a day", "days out of N", "Seen on N days (x% …)", "Days seen"
    for old in ["hours with a visit a day", "share of days", "% of the days the cameras were on", "<th>Days seen</th>",
                " of days\")", "Number of days (out of", "hoursWithVisit", "pctTable("]:
        assert old not in APP, old
    assert "perDayTable(S.groups.map(nameOf)" in APP and "window.chfPlain.perDay(v)" in APP
    assert "<th>How often</th>" in APP and "window.chfPlain.perDay(r.per_day)" in APP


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
def test_check_them_in_teach_follows_the_teach_tab():
    assert "'<span class=\"teachlink\"' + (TEACH_SHOWN ? \"\" : \" hidden\") + '> Check them in <a href=\"#teach\">Teach</a>.</span>'" in APP
    i = APP.index("async function checkTeach() {")
    assert "a.hidden = !TEACH_SHOWN; teachLinks();" in APP[i:i + 500]
    assert 'const teachLinks = () => document.querySelectorAll(".teachlink").forEach(x => { x.hidden = !TEACH_SHOWN; });' in APP


# ------------------------------------------------------------------ S1: forms close after Save
def test_camera_and_property_forms_close_after_a_save():
    # closed at once (before the server answers: S1, tests/test_quiet_saves.py); a refused save opens it again, as typed
    i = APP.index('document.querySelectorAll("form.camform").forEach(f => f.onsubmit')
    cam = APP[i:i + 3800]
    assert cam.index("d.open = false; CAM_OPEN.delete(c.camera)") < cam.index('ok: "Camera saved"')
    assert "if (d) { d.open = true; CAM_OPEN.add(c.camera); } oops(err); return; }" in cam
    assert "await reload()" not in cam and "head.focus({preventScroll: true})" in cam
    k = APP.index('box.querySelectorAll("form.propform").forEach(f => {')
    prop = APP[k:k + 1800]
    assert prop.index("PROP_OPEN = null; drawProps('.proprow[data-id=\"' + id + '\"] [data-propedit]')") < prop.index('ok: "Property saved"')
    assert "PROP_OPEN = id; drawProps(" in prop


def test_a_renamed_camera_stays_where_it_was_until_settings_is_opened_again():
    assert "camsInPlace().map(c => '<details class=\"camrow\"" in APP
    i = APP.index("function renderSettings() {")
    assert "CAM_ORDER = null;" in APP[i:i + 200]


# ------------------------------------------------------------------ S2: no confirm on a simple delete; key reminder once
def test_deleting_a_logged_visit_is_at_once_and_comes_back_if_refused():
    i = APP.index('$("refills").querySelectorAll("[data-del]")')
    block = APP[i:i + 700]
    assert "confirm(" not in block
    assert block.index("tr.hidden = true;") < block.index('api("api/v1/refills/"') < block.index("tr.hidden = false; oops(err);")


def test_done_hides_a_copied_key_at_once_and_reminds_only_before_a_copy():
    i = APP.index('$("freshdone").onclick')
    block = APP[i - 300:i + 400]
    assert "Done with this key?" not in APP
    assert '[$("copykey"), $("copyshare")].forEach(b => b && b.addEventListener("click", () => { if (SK_FRESH) SK_FRESH.copied = true; }));' in block
    assert "if (!SK_FRESH.copied && !confirm(\"You haven’t copied the key. It can’t be shown again: hide it anyway?" in block


# ------------------------------------------------------------------ U6: one orange notice in Detection models
@needs_node
def test_detection_models_shows_one_notice_the_most_pressing():
    i, j = MODELS.index("function oneNotice(root) {"), MODELS.index("function render(el, opts) {")
    js = ("class B { constructor(p) { this.dataset = {prio: p}; this.q = false; this.classList = {toggle: (c, on) => { this.q = on; }}; } }\n"
          + MODELS[i:j] + "\nconst bs = [new B('5'), new B('3'), new B('4')];"
          + " oneNotice({querySelectorAll: () => bs});")
    out = subprocess.run(["node", "-e", js + " console.log(JSON.stringify(bs.map(b => b.q)));"],
                         capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [True, False, True]        # BioCLIP 2 ready (3) stays orange; the others are plain notes
    for prio, what in [("1", "mfail"), ("2", "mnotice"), ("3", "mnew")]:
        assert f'class="banner {"bad " if what == "mfail" else ""}{what}" data-prio="{prio}"' in MODELS
    assert MODELS.count('data-prio="4"') == 1 and MODELS.count('data-prio="5"') == 1
    assert 'oneNotice(el.closest("[data-mroot]"));' in MODELS and ".banner.quiet{" in CSS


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
    assert '["thumb_warmup", "Background thumbnails", "bool",' in APP
    assert "0 = automatic (1 MB/s)" in APP and "0 = automatic (2 for SFTP, 4 for the others)" in APP
    assert "0 turns it off" not in APP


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
def test_head_answers_like_get_without_a_body(client):
    for path in ["/", "/api/v1/health", "/howto", "/favicon.ico"]:
        g, h = client.get(path), client.head(path)
        assert h.status_code == g.status_code == 200, path
        assert h.content == b"" and h.headers.get("content-type") == g.headers.get("content-type"), path
        assert h.headers.get("x-frame-options") == "DENY"
    # the same sign-in rules as its GET
    assert client.head("/api/v1/status").status_code == client.get("/api/v1/status").status_code == 401
    assert client.head("/api/v1/status", headers=H).status_code == 200


# ------------------------------------------------------------------ L1: long names in the picker; whole words in the table
def test_long_camera_names_wrap_in_the_picker_and_folders_keep_whole_words():
    i = APP.index("function openCustom() {")
    body = APP[i:i + 1200]
    assert '<label class="ck" title="\' + esc(c.name) + \'">' in body and '<span class="nm">\' + esc(c.name) + "</span>' in body
    assert ".seltree .nm{min-width:0;overflow-wrap:break-word;display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;" in CSS
    assert ".seltree label.ck{white-space:normal;" in CSS
    assert "table.summary td code{overflow-wrap:normal;word-break:normal}" in CSS
