"""Layout guards for the web app's Settings cards and setup wizard.

The real check is tools/screenshots/layout.cjs (headless Chromium, 360 to 1280 px, every photo-source form open):
it runs here when Playwright from tools/screenshots is installed and CHF_LAYOUT=1 is set, and on every
tools/screenshots/shoot.sh. The static checks below always run and catch the usual causes of a form spilling out of
its card: grid columns that ask for more than a phone has, fixed-width fields, inline min-widths.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
CSS = (WEB / "app.css").read_text()
JS = "".join((WEB / n).read_text() for n in ("app.js", "setup.js", "species.js", "teach.js"))


def test_grid_columns_never_ask_for_more_than_the_row():
    # minmax(420px, 1fr) is wider than a phone; minmax(min(420px, 100%), 1fr) is not. Small fixed minimums (up to
    # 200 px) still fit a 360 px phone. The last rule for each selector wins, so look at the last one of each.
    last = {}
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)):
        m = re.search(r"grid-template-columns:([^;}]+)", body)
        if m:
            for s in sel.split(","):
                last[s.strip()] = m.group(1)
    fixed = {s: v for s, v in last.items() if any(int(n) > 200 for n in re.findall(r"minmax\((\d+)px", v))}
    assert not fixed, fixed


def test_grid_children_may_shrink_and_fields_fit_their_cell():
    assert re.search(r"\.setwrap>\*[^{]*\{min-width:0\}", CSS)
    assert "input,select,textarea{max-width:100%}" in CSS
    assert re.search(r"textarea\{width:100%", CSS)
    assert "overflow-wrap:anywhere" in CSS


def test_no_inline_fixed_min_widths():
    assert not re.findall(r'style="[^"]*min-width:\s*\d+px', JS)


def test_settings_have_no_use_env_button():
    # env vars are only starting values, set up by the wizard: Settings doesn't offer to go back to them
    assert "Use .env" not in JS and "data-reset" not in JS and "spreset" not in JS


@pytest.mark.skipif(os.environ.get("CHF_LAYOUT") != "1", reason="browser layout check: set CHF_LAYOUT=1 (needs node, magick, Playwright)")
def test_browser_layout_check():
    tools = Path(os.environ.get("SHOTS_TOOLS", Path.home() / ".cache" / "chforecast-screenshots"))
    if not (shutil.which("node") and (tools / "node_modules" / "playwright").is_dir()):
        pytest.skip("Playwright is not installed: run tools/screenshots/shoot.sh once")
    r = subprocess.run([str(ROOT / "tools" / "screenshots" / "shoot.sh")], env={**os.environ, "SHOTS_LAYOUT_ONLY": "1"},
                       capture_output=True, text=True, timeout=600)
    assert r.returncode == 0 and "Layout OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


def test_number_fields_fit_a_longitude():
    # 80 px cut "-108.45" off to "-108.4" next to the number spinner (Location & time, Properties, Cameras)
    w = re.search(r"table\.form input\.num\{width:(\d+)px\}", CSS)
    assert w and int(w.group(1)) >= 100


APP = (WEB / "app.js").read_text()


def test_settings_is_sections_with_a_section_list():
    # Settings: a few sections, one column of cards each, a section list that links to each (#settings/<id>), and
    # nothing hidden in place of being left out (layout.cjs checks the page itself)
    ids = re.findall(r'\["(\w+)", "[^"]+"\]', re.search(r"const SET_SECTIONS = \[(.*?)\];", APP, re.S).group(1))
    assert ids == ["status", "photos", "cameras", "location", "animals", "sharing", "backup", "advanced", "help"]
    for i in ids:
        assert f'setSection("{i}"' in APP
    assert "#settings/" in APP and r"/^#settings(\/|$)/" in APP
    assert ".setcol{display:flex;flex-direction:column" in CSS
    assert "auto-fill,minmax(min(420px" not in CSS          # the old grid of cards, with its holes


def test_time_zone_and_location_are_under_location_and_time():
    groups = dict(re.findall(r"(\w+): \"(\w+)\"", re.search(r"const SET_GROUP = \{(.*?)\};", APP, re.S).group(1)))
    assert {k for k, g in groups.items() if g == "loc"} == {"lat", "lon", "tz", "camera_clock", "weather_enabled"}
    assert groups["public_url"] == "addr"
    # every server setting is in one of the three forms
    fields = re.findall(r'^\s+\["(\w+)", "', re.search(r"const SET_FIELDS = \[(.*?)\n\];", APP, re.S).group(1), re.M)
    assert fields and set(fields) <= set(groups)
    assert 'card("Location and time zone", \'<div id="config">' in APP


def test_import_card_only_when_there_is_a_way_in():
    # added by storeLoaded once the SD cards or the SFTP inbox are on, never drawn empty and hidden
    assert 'id="impcard"' not in re.search(r"function renderSettings\(\)(.*?)\n}\n", APP, re.S).group(1)
    assert "importsFor: d => storeLoaded(d, hereEl)" in APP



def test_header_banner_art_is_inline_small_and_decorative():
    # the scenic header: one original inline SVG drawn once (#chf-art), shown by every banner with <use>; no outside
    # images, fonts or links, hidden from screen readers, and the title stays real text
    page = (WEB / "index.html").read_text()
    art = re.search(r'<svg[^>]*><symbol id="chf-art".*?</svg>', page, flags=re.S)
    assert art and len(art.group(0).encode()) < 6500
    assert 'aria-hidden="true"' in art.group(0)[:200]
    assert not re.search(r"https?:|<image|@import|font-face|xlink:href", art.group(0))
    assert '<header class="top hero">' in page and "<h1>CheapHunter Forecast</h1>" in page
    plain, guest, setup = ((WEB / n).read_text() for n in ("plain.js", "guest.js", "setup.js"))
    assert 'aria-hidden="true" focusable="false"><use href="#chf-art"/>' in plain
    assert "chfPlain.heroArt" in setup
    # the shared view is the owner's page (app.js guest mode): the same banner, with its read-only badge
    assert "guest.js" in page and 'class="gbadge">Shared view · read-only' in APP and "chfPlain.heroArt" not in guest
    # the theme-dependent colors come from the page, in light and dark
    for v in ("--sky1", "--h-text", "--hn"):
        assert CSS.count(v + ":") >= 3, v


def test_browser_tab_title_is_the_product_name():
    # one spelling everywhere: CheapHunter (no space), like the app
    """The browser tab says the product name, never a camera or property name."""
    import re
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    assert "<title>CheapHunter Forecast</title>" in (web / "index.html").read_text()
    for name in ("app.js", "guest.js", "setup.js"):
        for m in re.findall(r'document\.title\s*=\s*([^;]+);', (web / name).read_text()):
            assert m.strip().startswith('"CheapHunter Forecast'), (name, m)


def test_a_save_in_settings_keeps_the_owners_place():
    # a save draws only what changed, in place (refreshSettings), never the whole Settings page again; keep.js keeps
    # the card on screen, the focus and what was typed (the browser check, keepPlaceChecks in layout.cjs, shows it)
    page = (WEB / "index.html").read_text()
    assert page.index("static/keep.js") < page.index("static/app.js")
    assert 'if ($("setnav")) refreshSettings(); else renderSettings();' in APP
    keep = (WEB / "keep.js").read_text()
    assert "MutationObserver" in keep and "preventScroll: true" in keep and '"password"' in keep
    assert "focus({preventScroll: true})" in (WEB / "toast.js").read_text()
    assert "keepPlaceChecks(browser, problems)" in (ROOT / "tools" / "screenshots" / "layout.cjs").read_text()


def test_one_spacing_scale_for_the_whole_app():
    # the spacing steps live on :root (Settings used to own them, so #settings>h2 got no margin); layout.cjs
    # (gapsInPage) checks stacked blocks keep apart on every page
    root = re.search(r":root\{([^}]*)\}", CSS).group(1)
    for i, px in enumerate((4, 8, 12, 16, 24, 40), 1):
        assert f"--s{i}:{px}px" in root
    assert not re.search(r"\.setwrap\{--s1", CSS)
    # the day view: the hour legend, the "Animals spotted" chips, the heading over the photos and the photos keep apart
    assert "#daycard .daychips{margin:var(--s3) 0 0}" in CSS
    assert "#daycard .daycap{margin-top:var(--s4)}" in CSS and "#daycard .gallery{margin-top:var(--s2)}" in CSS
    lay = (ROOT / "tools" / "screenshots" / "layout.cjs").read_text()
    assert "function gapsInPage(" in lay and "await gapChecks(browser, problems);" in lay
    assert "page.evaluate(gapsInPage, [sel, MIN_GAP, MIN_TEXT_GAP])" in lay


def test_banner_meta_line_names_no_cameras():
    # the small line under the headline: the photos' dates and the forecast's age only; the headline and the camera
    # picker say which cameras (a list of four cameras ran off the banner at 1024 px)
    line = re.search(r'\$\("subtitle"\)\.innerHTML = (.*?)\]\);', APP, re.S).group(1)
    assert "c.name" not in line and "No cameras yet" not in line
    assert '"photos "' in line and '"forecast built "' in line


def test_settings_forms_say_when_changes_arent_saved():
    # Cameras, Properties, Feeder and Location and time zone: each form is watched by unsaved.js (its Save ringed,
    # "Not saved yet" above it, leaving Settings asks); the feeder's property picker only picks what's shown
    page = (WEB / "index.html").read_text()
    assert page.index("static/unsaved.js") < page.index("static/app.js")
    for form in ('<form class="camform" data-unsaved', '<form class="propform" data-unsaved', '<form id="feederform" data-unsaved',
                 '<form id="setform" data-group="loc" data-unsaved'):
        assert form in APP, form
    assert 'name="property" data-nodirty' in APP
    assert "window.chfUnsaved.pending($(\"setgrid\"))" in APP and "history.replaceState(null, \"\", LAST_HASH)" in APP
    assert "form[data-unsaved] .btn.pending{box-shadow" in CSS
    un = (WEB / "unsaved.js").read_text()
    assert "beforeunload" in un and "#fcsave.pending" in un
    assert "unsavedChecks(browser, problems, check)" in (ROOT / "tools" / "screenshots" / "layout.cjs").read_text()


def test_delete_and_new_token_say_why_before_they_are_pressed():
    assert "p.delete_blocked ?" in APP and "data-delprop disabled" in APP and "if (del && !del.disabled)" in APP
    assert "p.rotate_blocked ?" in APP and "if (!p.rotate_blocked) $(\"rotate\").onclick" in APP


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_what_counts_as_a_change_not_saved():
    import json
    js = r"""
globalThis.window = globalThis; require(%s); const U = window.chfUnsaved;
const inp = (value, def, extra) => Object.assign({tagName: "INPUT", type: "text", value, defaultValue: def, dataset: {}}, extra || {});
const box = (checked, def) => ({tagName: "INPUT", type: "checkbox", checked, defaultChecked: def, dataset: {}});
const sel = (value, opts, extra) => Object.assign({tagName: "SELECT", type: "select-one", value, dataset: {},
  options: opts.map(([v, d]) => ({value: v, defaultSelected: d, selected: v === value}))}, extra || {});
console.log(JSON.stringify([
  U.fieldDirty(inp("a", "a")), U.fieldDirty(inp("b", "a")), U.fieldDirty(inp("b", "a", {type: "password"})),
  U.fieldDirty(inp("b", "a", {disabled: true})), U.fieldDirty(box(true, false)), U.fieldDirty(box(true, true)),
  U.fieldDirty(sel("x", [["x", false], ["y", false]])),          // nothing marked selected: the first is as drawn
  U.fieldDirty(sel("y", [["x", false], ["y", false]])), U.fieldDirty(sel("y", [["x", false], ["y", true]])),
  U.fieldDirty(sel("x", [["x", false], ["y", true]], {dataset: {nodirty: ""}})),
  U.formDirty({elements: [inp("a", "a"), box(false, false)]}), U.formDirty({elements: [inp("a", "a"), box(true, false)]}),
]));""" % json.dumps(str(WEB / "unsaved.js"))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [False, True, False, False, True, False, False, True, False, False, False, True]


def test_keep_place_check_starts_watching_once_the_button_stands_still():
    # The flaky "Cameras Save: the card moved 384 px" was the check, not the page: it began watching the card right
    # after scrolling to the Save button, and Playwright's click found the button still moving by a pixel, so it
    # retried with its own scrolls (the bottom of the window, where a leftover toast covered the button, then back to
    # the middle), counted as the card moving. The watch now starts once the button is still for two frames running.
    lay = (ROOT / "tools" / "screenshots" / "layout.cjs").read_text()
    watch = re.search(r"const watch = \(sel\) => page\.evaluate\(async \(sel\) => \{(.*?)\n    \}, sel\);", lay, re.S).group(1)
    scroll, still, start = (watch.index(s) for s in ('el.scrollIntoView({ block: "center" })', "still < 2 && k < 120", "window.__keep = {"))
    assert scroll < still < start
    assert "requestAnimationFrame(r)" in watch and "never stood still" in watch
    assert "waitForTimeout" not in watch                 # no blind sleep


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_best_sit_shows_its_chance_big_on_the_right():
    # The best-sit cards show the chance of a visit as just a big "N%" on the right (no visible label: it's implied;
    # screen readers still hear "N% chance of a visit"), and the line under the rating is just the weather. The card's own code is run with made-up stand-ins.
    import json
    body = re.search(r"top\.map\(\(\[p, i, x\], k\) => \{\n(.*?)\n  \}\)\.join", APP, re.S).group(1)
    js = r"""
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"), fmtDay = () => "Fri Dec 25",
  ampm = h => (h % 12 || 12) + (h < 12 ? "am" : "pm"), rate = () => ["much better than usual", "r5"], H = 3600000,
  wxText = () => "29°F, 30.23 inHg rising, wind 13 mph, clear", dropHour = () => false, u2 = 0.3;
const card = (multi, p) => ((p, i, x, k) => {
BODY
})(p, 0, {hrs: [{t: Date.UTC(2026, 11, 25, 6)}], c: {name: "Clear <Creek>", fd: null, W: null}}, 0);
console.log(JSON.stringify([card(false, 0.92), card(true, 0.034), card(false, 0.996), card(false, 0.994)]));""".replace("BODY", body)
    one, two, top, near = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert '<div class="chance"><b>92%</b><span class="vh"> chance of a visit</span></div>' in one
    assert "<i>chance of</i>" not in one and "<i>a visit</i>" not in one        # no visible label under the %
    assert '<div class="wx">29°F, 30.23 inHg rising, wind 13 mph, clear</div>' in one
    assert "about" not in one and one.count("%") == 1                     # no "about 92% chance" left in the subtext
    assert '<div class="rank">1</div>' in one and "much better than usual <b>×3.1</b>" in one
    assert '<div class="when">Fri Dec 25 · <span>6am–8am</span></div>' in one   # the times never split at the dash
    assert '<div class="where">Clear &lt;Creek&gt;</div>' in two and "<b>3%</b>" in two and "where" not in one
    # a near-certain sit still reads as a rough guess: never "100%" (display only; the model value is unchanged)
    assert "<b>99%</b>" in top and "100%" not in top and "<b>99%</b>" in near
    # beside the text, never under it: the text column shrinks and wraps, the chance keeps its width
    assert ".sit .sbody{flex:1;min-width:0;overflow-wrap:anywhere}" in CSS
    assert re.search(r"\.sit \.chance\{flex:none;align-self:center;[^}]*text-align:right", CSS) and ".sit .when span{white-space:nowrap}" in CSS
    # with no label on the cards, one note under them says what the % is (a rough chance), as the app does
    assert re.search(r'top\.length \? \'<p class="note sitnote">Rough chance of at least one visit in the 2 hours\. A usual hour in shooting light: \' \+ \(u < 0\.01 \? "under 1" : Math\.round\(100 \* u\)\) \+ "%\.</p>"', APP)
    assert ".sit .chance span{" not in CSS and ".sit .chance i{" not in CSS     # the old visible label's styles are gone


def test_tab_bar_has_no_cold_hot_key():
    # The sticky tab bar no longer carries its own "cold ▮▮▮▮▮ hot" key next to the camera picker: each chart has its
    # own key under it. The picker sits at the bar's right end on its own.
    html = (WEB / "index.html").read_text()
    assert "navkey" not in html and "navkey" not in CSS and "navkey" not in APP
    assert "nav.tabs .selbox{margin-left:auto}" in CSS
    assert 'class="selbox" id="selbox"' in re.search(r'<nav class="tabs".*?</nav>', html, re.S).group(0)
