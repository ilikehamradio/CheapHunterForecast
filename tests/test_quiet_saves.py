"""S1: a save in the web app updates what it changed at once and the rest of the page follows quietly. No full
reload with the 400 KB forecast after a save, no redraw of what didn't change (morph), the scroll and the focus
kept, a small spinner on the saved row, and the row put back if the server says no. Browser checks:
tools/screenshots/morph_check.cjs (here) and the round-2 perf report's save measurements."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = (ROOT / "src" / "chforecast" / "webapp" / "app.js").read_text()
TOOLS = Path(os.environ.get("SHOTS_TOOLS", Path.home() / ".cache" / "chforecast-screenshots"))


def body(start: str) -> str:
    i = APP.index(start)
    ends = [x for x in (APP.find("\nfunction ", i + 1), APP.find("\nasync function ", i + 1), APP.find("\nconst ", i + 1)) if x > 0]
    return APP[i:min(ends)]


def test_no_save_waits_for_a_full_reload():
    for start in ("function bindCamCards(", "function drawProps(", "function bindLogVisit(", "async function loadAdminSettings(",
                  "const afterUpload"):
        b = body(start)
        assert "await reload(" not in b and not re.search(r"[^.\w]reload\(\)", b), start
        assert "afterSave(" in b, start


def test_after_a_save_the_forecast_is_not_fetched_and_only_named_cards_redraw():
    a = body("function afterSave(")
    assert "forecast: false" in a and "quiet: true" in a and "soonForecast()" in a
    r = body("async function reload(")
    assert "wantF ? api(\"api/v1/forecast" in r and "wantS ? api(\"web/api/season" in r
    # the report is drawn only if it's on screen (else when it's shown: route), keeping the scroll and the focus
    assert 'else if (view() === "report") quietDraw(renderReport)' in r and "REPORT_STALE = true" in r
    assert "if (v === \"report\" && REPORT_STALE && S)" in APP
    assert "refreshSettings(o.quiet ? o.parts : undefined)" in r


def test_the_minute_check_fetches_only_what_changed():
    lk = body("async function look(")
    assert "season, forecast" in lk and "st.forecast_built_at !== F_AT" in lk
    assert "setInterval(look, 60e3)" in APP


def test_a_saved_row_closes_at_once_with_a_spinner_and_comes_back_if_refused():
    cam = body("function bindCamCards(")
    i_fold, i_spin, i_send = cam.index("d.open = false"), cam.index("rowSpin(head)"), cam.index('api("api/v1/cameras/"')
    assert i_fold < i_spin < i_send
    assert "catch (err) { done(); if (b) b.textContent = was; if (d) { d.open = true;" in cam
    prop = body("function drawProps(")
    assert prop.index("PROP_OPEN = null; drawProps(") < prop.index('api("api/v1/properties/" + id, {method: "PATCH"')
    assert "PROP_OPEN = id; drawProps(" in prop      # refused: open again, as typed
    assert "row.hidden = true" in prop and "row.hidden = false" in prop     # a delete: the row goes at once


def test_sections_are_drawn_again_by_morph():
    for el in ("today", "best", "weekgrid", "weektabs", "weeklegend", "weekhint", "logsum", "cal", "patterns",
               "cameras", "method", "banners", "subtitle", "foot", "camsbox", "feederbox", "refillbox", "config",
               "config-det", "config-addr"):
        assert f'morph($("{el}"), ' in APP, el
        assert f'$("{el}").innerHTML = ' not in APP.replace('$("banners").innerHTML = GUEST.banners()', "").replace(
            '$("banners").innerHTML = \'<div class="banner bad">Couldn', "").replace('$("banners").innerHTML = GUEST.banners() +', ""), el
    assert "if (el._html === sig) return;" in APP      # a gallery drawn again the same: untouched


def test_morph_never_closes_a_fold_the_owner_opened():
    # the morph redraw (f6ec71a) took "open" off Settings' Expert settings after every Save, as the new HTML has it
    # folded: the new HTML may open a fold or a dialog, never close one (a form that closes after Save does it itself)
    m = APP[APP.index("function patchKids("):APP.index("// A thumbnail comes through")]
    assert 'const KEEP_OPEN = /^(DETAILS|DIALOG)$/;' in APP
    assert '!(x.name === "open" && KEEP_OPEN.test(o.nodeName))' in m
    assert "d.open = false; CAM_OPEN.delete(c.camera)" in APP      # the saved camera's fold closes itself


@pytest.mark.skipif(not (shutil.which("node") and (TOOLS / "node_modules" / "playwright").is_dir()),
                    reason="browser check: needs node and Playwright (tools/screenshots/shoot.sh installs it)")
def test_morph_in_a_browser():
    env = {**os.environ, "NODE_PATH": str(TOOLS / "node_modules"), "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS / "browsers")}
    r = subprocess.run(["node", str(ROOT / "tools" / "screenshots" / "morph_check.cjs")], env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and "Morph check OK" in r.stdout, r.stdout[-2000:] + r.stderr[-2000:]
