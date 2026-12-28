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
INDEX = (WEB / "index.html").read_text()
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


def test_the_season_log_adds_no_cards_above_the_heading_a_tab_jumped_to():
    # cards added above a heading the Patterns or Photos tab jumped to push it thousands of pixels away
    # (tools/screenshots/layout.cjs rangeChecks does it in a browser)
    margin = re.search(r'rangeObs = new IntersectionObserver\(.*?rootMargin: "([^"]+)"\}', JS).group(1).split()
    assert int(margin[0].rstrip("%")) <= -25 and margin[2] == "800px", margin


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
    # in em, so the number still fits with large text (the field's own text is 14 px)
    w = re.search(r"table\.form input\.num\{width:(\d+)em\}", CSS)
    assert w and int(w.group(1)) * 14 >= 100


APP = (WEB / "app.js").read_text()


def test_settings_is_sections_with_a_section_list():
    # Settings: a few sections, one column of cards each, a section list that links to each (#settings/<id>), and
    # nothing hidden in place of being left out (layout.cjs checks the page itself)
    ids = re.findall(r'\["(\w+)", "[^"]+"\]', re.search(r"const SET_SECTIONS = \[(.*?)\];", APP, re.S).group(1))
    assert ids == ["phone", "status", "photos", "cameras", "location", "animals", "sharing", "backup", "advanced", "help"]
    for i in ids:
        assert f'setSection("{i}"' in APP
    assert "#settings/" in APP and r"/^#settings(\/|$)/" in APP
    assert ".setcol{display:flex;flex-direction:column" in CSS
    assert "auto-fill,minmax(min(420px" not in CSS          # the old grid of cards, with its holes


def test_time_zone_and_location_are_under_location_and_time():
    groups = dict(re.findall(r"(\w+): \"(\w+)\"", re.search(r"const SET_GROUP = \{(.*?)\};", APP, re.S).group(1)))
    assert {k for k, g in groups.items() if g == "loc"} == {"lat", "lon", "tz", "camera_clock", "weather_enabled",
                                                            "season_opener", "rut_peak"}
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
    assert 'if ($("setnav")) refreshSettings(o.quiet ? o.parts : undefined); else renderSettings();' in APP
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
    assert ".animals{margin:var(--s3) 0}" in CSS
    assert "#daycard .daycap{margin-top:var(--s4)}" in CSS and "#daycard .gallery{margin-top:var(--s2)}" in CSS
    lay = (ROOT / "tools" / "screenshots" / "layout.cjs").read_text()
    assert "function gapsInPage(" in lay and "await gapChecks(browser, problems);" in lay
    assert "page.evaluate(gapsInPage, [sel, MIN_GAP, MIN_TEXT_GAP])" in lay


def test_banner_meta_line_names_no_cameras():
    # the small line under the headline: the photos' dates and the forecast's age only; the headline and the camera
    # picker say which cameras (a list of four cameras ran off the banner at 1024 px)
    line = re.search(r'morph\(\$\("subtitle"\), (.*?)\]\)\);', APP, re.S).group(1)
    assert "c.name" not in line and "No cameras yet" not in line
    assert '"photos "' in line and '"forecast built "' in line


def test_settings_forms_say_when_changes_arent_saved():
    # Cameras, Properties, Feeder and Location and time zone: each form is watched by unsaved.js (its Save ringed,
    # "Not saved yet" above it, leaving Settings asks); the feeder's property picker only picks what's shown
    page = (WEB / "index.html").read_text()
    assert page.index("static/unsaved.js") < page.index("static/app.js")
    for form in ('<form class="camform" data-unsaved', '<form class="propform" data-unsaved', '<form id="feederform" data-unsaved',
                 '<form id="setform-addr" data-unsaved', '<form id="setform-det" data-unsaved'):
        assert form in APP, form
    # Location & time saves each change by itself (one save model on the card): nothing to leave unsaved there
    assert '<form id="setform" data-group="loc">' in APP and 'bindLocForm($("setform"), v)' in APP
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
def test_best_sit_shows_its_chance_as_the_headline_with_how_it_compares_under_it():
    # The percentage is back (after QA round 2's A7 took it away): each card shows the chance as its headline number
    # ("92%"), with "3 times better than usual" right under it in the same block, so the two read together. Screen
    # readers hear "92% chance of a visit". The server's own windows give the number (pct, calibrated) and the words
    # (ratio); while the server's check hasn't found its percentages reliable (show_pct false, pct null) the card says
    # why instead ("More weeks needed", "Not reliable yet"), never a number. The card's own code is run with made-up stand-ins.
    import json
    body = re.search(r"top\.map\(\(\[p, i, x, w\], k\) => \{\n(.*?)\n  \}\)\.join", APP, re.S).group(1)
    helpers = re.search(r"^const pctOk = .*?\nconst chanceCol = .*?\n};\n", APP, re.S | re.M).group(0)
    js = r"""
globalThis.window = globalThis; require(PLAIN); const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"), fmtDay = () => "Fri Dec 25",
  ampm = h => (h % 12 || 12) + (h < 12 ? "am" : "pm"), rate = () => ["much better than usual", "r5"], H = 3600000,
  wxText = () => "29°F · clear · breezy", dropHour = () => false, u2 = 0.3,
  timesUsual = (p, u, m) => Math.pow(p / u, (m && m.ratio_power) || 1),
  DAY = 24 * H, today = () => Date.UTC(2026, 11, 25), dow = t => (new Date(t).getUTCDay() + 6) % 7;
const nameOf = g => ({deer_all: "All deer", buck: "Buck", any: "Any animal"})[g] || g; let animal = "deer_all";
HELPERS
const card = (multi, p, w, m) => ((p, i, x, k, w) => {
BODY
})(p, 0, {hrs: [{t: Date.UTC(2026, 11, 25, 6)}], c: {name: "Clear <Creek>", fd: null, W: null}}, 0, w);
let F = null;
const on = {show_pct: true}, off = {show_pct: false, pct_reason: "more_weeks", pct_note: "Needs more weeks of photos …"},
  shaky = {show_pct: false, pct_reason: "not_reliable", pct_note: "No % yet: on your photos, the forecast’s percentages were too far off."},
  oldsrv = {show_pct: false, pct_note: "Not enough data yet for a percentage for this animal: … weren't reliable enough."},
  checking = {show_pct: false, pct_note: "Checking the forecast against your photos… (about 1 min)."};
console.log(JSON.stringify([card(false, 0.92, null, {}), card(true, 0.034, null, {}), card(false, 0.996, null, {}), card(false, 0.994, null, {}),
  card(false, 0.31, {pct: 31, p: 0.31, ratio: 2.4}, on), card(false, 0.31, {pct: null, p: null, ratio: 2.4}, off),
  card(false, 0.31, {pct: 31, p: 0.31, ratio: 2.4}, off), card(false, 0.31, {pct: null, p: null, ratio: 2.4}, checking),
  card(false, 0.31, {pct: null, p: null, ratio: 2.4}, shaky), card(false, 0.31, {pct: null, p: null, ratio: 2.4}, oldsrv),
  (F = {self_check: {pending: true}}, card(false, 0.31, {pct: null, p: null, ratio: 2.4}, {show_pct: false}))]));""".replace("BODY", body).replace("HELPERS", helpers).replace("PLAIN", json.dumps(str(WEB / "plain.js")))
    one, two, top, near, srv, gated, stale, checking, shaky, oldsrv, pending = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    # compact card: the text column (when, how it compares with usual, weather, See ...) then the % in its own column on
    # the right (the card's last part), so the card is short
    chance = '<span class="chance"><b>92%</b><span class="vh"> chance of a visit</span></span><span class="go" aria-hidden="true">›</span></button>'
    assert one.endswith(chance) and one.count("%") == 1      # one headline %, nothing else
    assert (one.index('<span class="when">') < one.index('<span class="rt">3 times better than usual</span>') < one.index('<span class="wx">')
            < one.index('<span class="see vh">') < one.index('<span class="chance">'))
    assert '<span class="wx">29°F · clear · breezy</span>' in one
    assert '<span class="rank">1</span>' in one and "×" not in one   # plain words, no "×3.1" (F4)
    assert "<b>3%</b>" in two and "Much worse than usual" in two
    # a near-certain sit still reads as a rough guess: never "100%" (display only; the model value is unchanged)
    assert "<b>99%</b>" in top and "100%" not in top and "<b>99%</b>" in near
    assert '<span class="when">Fri Dec 25 · <span>6–8am</span></span>' in one   # short, and never split at the dash
    assert '<span class="where">Clear &lt;Creek&gt;</span>' in two and "where" not in one
    # the server's window: its own pct and its ratio ("2 times better than usual" from 2.4), not worked out from p
    assert '<b>31%</b><span class="vh"> chance of a visit</span></span>' in srv and '<span class="rt">2 times better than usual</span>' in srv
    # no % yet: the real reason where the % goes (pct_reason), the words still under it; never a stale number
    for c in (gated, stale):
        assert '<span class="chance"><b class="nodata">More weeks needed</b><span class="vh"> for a percentage.</span></span>' in c and '<span class="rt">2 times better than usual</span>' in c
        assert "%" not in c
    # checked and found off: says so, never "not enough data" (an older server's note is read the same way)
    for c in (shaky, oldsrv):
        assert '<b class="nodata">Not reliable yet</b><span class="vh"> for a percentage.</span>' in c
        assert "Not enough data" not in c and "%" not in c
    # while the server's first check is still running (self_check.pending, or its "Checking…" note): "Checking…"
    for c in (checking, pending):
        assert '<b class="nodata">Checking…</b><span class="vh"> for a percentage.</span></span>' in c and '<span class="rt">2 times better than usual</span>' in c
        assert "Not enough data" not in c and "%" not in c
    assert ".sit .sbody{flex:1;min-width:0;overflow-wrap:anywhere}" in CSS and ".sit .when span{white-space:nowrap}" in CSS
    # the % is the biggest text on the card, in its own right column, vertically centered, a little smaller on a narrow
    # phone; the no-% reason is small text there (two short lines at most), never a headline
    assert ".sit .chance{flex:none;align-self:center;max-width:6.5em;text-align:right}" in CSS and re.search(r"\.sit \.chance b\{font-size:30px;font-weight:800", CSS)
    assert re.search(r"@media \(max-width:400px\)\{[^\n]*\.sit \.chance b\{font-size:28px\}", CSS)
    assert ".sit .chance b.nodata{max-width:6.2em;margin-left:auto;font-size:12px;" in CSS
    # one note under the cards: what the % is, with a usual 2 hours' own chance; or the server's reason there's no %
    # yet (pct_note); then how often it was right, from the server's self-check (accuracy_note)
    # one "usual" number only: the accuracy note's "against N% for a usual sit", none in this sentence
    assert ('"The % is the chance of at least one visit in the 2 hours: a rough guide, not a promise."\n'
            '        : pctNoteHtml(m))') in APP
    assert "Math.round(100 * u2)" not in APP
    assert "top.some(([p, , , w]) => sitPct(m, p, w))" in APP
    assert '+ (m.accuracy_note ? " " + esc(m.accuracy_note) : "")\n' in APP and '.join("")\n      + "</p>" + fitNoteHtml() : ""));' in APP
    # the grid's legend says it only when there are no cards to say it under
    assert "(pctOk(m) || top.length ? \"\" : '<p class=\"note pctnote\">' + pctNoteHtml(m)" in APP


def test_tab_bar_has_no_cold_hot_key():
    # The sticky tab bar no longer carries its own "cold ▮▮▮▮▮ hot" key next to the camera picker: each chart has its
    # own key under it. The picker sits at the bar's right end, on its own but in the Gallery (its animals beside it).
    html = (WEB / "index.html").read_text()
    assert "navkey" not in html and "navkey" not in CSS and "navkey" not in APP
    assert re.search(r"nav\.tabs \.selrow\{[^}]*margin-left:auto", CSS)
    assert '#app:not([data-view="gallery"]) #ganimal{display:none}' in CSS
    assert 'class="selbox" id="selbox"' in re.search(r'<nav class="tabs".*?</nav>', html, re.S).group(0)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_forecast_plain_words_are_shared_by_the_cards_and_the_grid_bubble():
    # F1/F4: "3 times better than usual", "27°F · cloudy · light wind": no "×2.6", no inHg (the model doesn't use
    # pressure). One helper (plain.js) for the best-sit cards and the week grid's bubble; the app matches its wording.
    import json
    js = r"""
globalThis.window = globalThis; require(%s); const P = window.chfPlain;
console.log(JSON.stringify({
  w: [3.1, 2.6, 2.4, 1.75, 1.6, 1.15, 1.0, 0.8, 0.5, 0.2, 0].map(P.oddsWords),
  l: [P.oddsLead(5, 2.6), P.oddsLead(4, 1.3), P.oddsLead(3, 1), P.oddsLead(1, 0.5)],
  x: [P.weatherWords({temp_f: 27.4, cloud_pct: 90, precip_in: 0, wind_mph: 8, pressure_inhg: 29.8}),
      P.weatherWords({temp_f: 25, cloud_pct: 90, precip_in: 0.02, wind_mph: 22}), P.weatherWords({temp_f: 50, cloud_pct: 10, wind_mph: 2}),
      P.weatherWords({temp_f: 50, cloud_pct: 50, wind_mph: 15}), P.weatherWords({temp_f: null}), P.weatherWords(undefined)],
  h: [7, 11, 12, 23, 0].map(P.hourSpan)}));""" % json.dumps(str(WEB / "plain.js"))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["w"] == ["3 times better than usual", "3 times better than usual", "2 times better than usual", "2 times better than usual",
                        "better than usual", "better than usual", "about usual", "a bit worse than usual", "about half as good as usual",
                        "much worse than usual", "much worse than usual"]
    assert out["l"] == ["Best time: 3 times better than usual", "Good time: better than usual", "About usual", "Slow: about half as good as usual"]
    assert out["x"] == [["27°F", "cloudy", "light wind"], ["25°F", "snow", "windy"], ["50°F", "clear", "calm"], ["50°F", "partly cloudy", "breezy"], [], []]
    assert out["h"] == ["7–8 AM", "11 AM–12 PM", "12–1 PM", "11 PM–12 AM", "12–1 AM"]
    assert "inHg" not in APP and "pressure_inhg" not in APP and '" <b>×" + r.toFixed(1)' not in APP
    assert "esc(cap(window.chfPlain.oddsWords(r)))" in APP and 'window.chfPlain.weatherWords(W && W[hkey(t)])' in APP


def test_week_grid_numbers_bubble_keys_and_phone_hours():
    # F1: the good squares (orange/red, in shooting light, not past) show their chance, capped at 99%; a tap, click or
    # Enter opens one bubble beside the square (✕ or Esc closes it, no tap-away); one plain legend line, no far-away
    # gray detail line and no jargon tooltips.
    assert "const num = q >= 4 && live && !x.past && pctOk(m) ? Math.max(1, Math.min(99, Math.round(100 * x.p))) : null;" in APP
    assert '<span class="pc" aria-hidden="true">' in APP
    assert 'id="weekbub" class="wkbub" role="group" aria-label="Hour details" hidden><button type="button" class="x" aria-label="Close"' in INDEX
    assert "weektip" not in APP and "weektip" not in INDEX and "td.title" not in APP and '"×" + r.toFixed(1)' not in APP
    assert "Red</b> = best time to sit." in APP and """<b>Blue</b> = slow. ' + (pctOk(m) ? "Numbers = chance of a visit that hour. " : "")""" in APP
    # no percentage yet (the server's self-check, p: null): no numbers, and a note under the legend says why
    assert "(pctOk(m) || top.length ? \"\" : '<p class=\"note pctnote\">' + pctNoteHtml(m)" in APP
    assert "×2 or more" not in APP and "<b>cold</b>" not in APP
    leg = APP[APP.index('morph($("weeklegend"), (DROPS'):]
    assert leg[:leg.index("\n}\n")].count('class="lrow"') == 2   # the feeder drop (when there is one) and the plain line
    # the bubble: under the square for the top rows, above it lower down (never over the buttons under the grid),
    # kept inside the card; one at a time; Esc and ✕ close it and give the keyboard back to the square
    assert "const below = row <= 2 &&" in APP and "Math.max(8, Math.min(cr.width - bw - 8, mid - bw / 2))" in APP
    assert 'if (e.key === "Escape") { e.preventDefault(); close(true); }' in APP and 'bub.querySelector(".x").onclick = () => close(true);' in APP
    assert "document.addEventListener(\"click\"" not in APP[APP.index("function weekBind"):APP.index("function weekBind") + 6000]
    # F32: one Tab stop (roving tabindex), arrow keys, Home/End, a label per square; hidden (phone) columns skipped
    assert '<table class="wk\'' in APP and 'role="grid" aria-label="Hour by hour, next 7 days' in APP
    assert "'<td role=\"gridcell\" class=\"hq' + q" in APP and "tabindex=\"' + (idx === first ? 0 : -1)" in APP and "aria-label=\"' + esc(say.join(\" \"))" in APP
    for k in ("ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"):
        assert 'e.key === "%s"' % k in APP
    assert "cand.map(at).find(shown)" in APP
    # F2: a phone shows the daylight hours only, says so, and offers all 24; when it scrolls, the start is the first
    # daylight hour after layout (a ResizeObserver, not at drawing time) and the page's own scroll isn't "moved"
    assert "Showing daylight hours (" in APP and 'id="weekmore">Show all 24 hours</button>' in APP and "Scroll sideways for more hours" in APP
    assert "table.wk:not(.all) .nh,table.wk:not(.all) .dsum{display:none}" in CSS
    assert "sc._ro = new ResizeObserver" in APP and "requestAnimationFrame(fit)" in APP and "Math.abs(sc.scrollLeft - sc._auto) > 2" in APP
    assert "position:sticky;left:0" in CSS   # the day names stay put while the hours scroll


def test_a_tapped_tab_lands_below_the_measured_tab_bar():
    """F12: on a phone the sticky tab bar wraps to two or three rows, so a fixed 56 px offset put the heading under
    it. Sections stop below the bar's measured height (--tabsh), measured on every page, not only in Settings."""
    assert "section{scroll-margin-top:56px}" not in CSS
    assert "section{scroll-margin-top:calc(var(--tabsh,52px) + 12px)}" in CSS
    app = (WEB / "app.js").read_text()
    assert "function watchTabs()" in app and 'style.setProperty("--tabsh", tabs.offsetHeight + "px")' in app
    route = app[app.index("function route() {"):app.index('window.addEventListener("hashchange", route);')]
    assert "watchTabs();" in route


def test_patterns_have_a_phone_layout():
    """F10, F11: under 600 px the wide Patterns tables give way to one card per animal and the time-of-day sentence
    (tools/screenshots/layout.cjs checks them in a browser). The Bucks vs does chart is gone (U3)."""
    m = re.search(r"@media \(max-width:600px\)\{\.patwide\{display:none\}([^@]*)\}", CSS)
    assert m and "div.phonecards{display:grid" in m.group(1) and "ul.phonecards{display:block}" in m.group(1)
    assert ".phonecards{display:none}" in CSS
    app = (WEB / "app.js").read_text()
    for s in ("function summaryCards()", "function todCards()", "function bestHours(g)",
              "Best time: <b>", "Likes: ", "Last seen ", "most often "):
        assert s in app, s
    assert app.count('class="scroll patwide"') == 1 and app.count('<div class="patwide">') == 1 and 'class="card patwide"' not in app
    for gone in ("function bdCards", "function grouped(", "Hide does", "bdtoggle"):
        assert gone not in app and gone not in CSS, gone


def test_one_cameras_picker_rules_the_whole_page():
    # F6: one picker for the whole page, in the tab bar, labeled "Cameras:" in a bigger font (it said "Showing"). The
    # Season log has no copy of its own, and the week grid's property tabs show only when the picker spans several
    # properties ("All"); on one property or camera the grid has a plain heading naming it, which follows the picker.
    html = (WEB / "index.html").read_text()
    assert '<span class="selword">Cameras:</span><select id="selpick"' in APP and ">Showing<" not in APP
    assert ".selpick .selword{font-size:17px;font-weight:700;color:var(--text-primary)}" in CSS
    assert "nav.tabs .selword{display:none}" not in CSS          # a phone shows the word too
    assert "calcam" not in APP and "calcam" not in CSS and "calcam" not in html
    log = APP[APP.index("function renderLog"):APP.index("function renderNoMonth")]
    assert "selOptions(" not in log and "selChange(" not in log
    assert APP.count("selOptions(") == 2                         # its definition and the one picker
    week = APP[APP.index("function weekTabs"):APP.index("const cap = s =>")]
    assert 'morph($("weektabs"), multi ? \'<div class="seg wtabs" role="group" aria-label="Property">\'' in week
    assert ": propsWithCams().length > 1 && c.name ? '<h3 class=\"wkhead\">' + esc(c.name)" in week
    assert "to see another place, change Cameras at the top" in week
    assert 'name: blocks[0] ? blocks[0].name || "" : ""' in APP  # one property's forecast still knows its name


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_best_sit_right_column_follows_the_servers_headline_and_never_shows_a_bad_number():
    # The card's right column (chanceCol) by the server's headline: "pct" a big % with "4 of 12 days" small under it;
    # "record" a big "4 of 12" with what it counts ("days deer came", the record counts past days the cameras ran, not
    # the user's sits) and the range small under it only when both ends are sent; "reason" the short reason. Null,
    # partial, inverted or out-of-range fields fall through, never a wrong number. Each card's record_basis (or
    # record_reason) goes in the note under the cards, one line per card.
    import json
    helpers = re.search(r"^const pctOk = .*?\nconst chanceCol = .*?\n};\n", APP, re.S | re.M).group(0)
    js = r"""
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"), nameOf = g => ({deer_all: "All deer", buck: "Buck", any: "Any animal", otter: "Otter"})[g] || g;
let F = null, animal = "deer_all";
HELPERS
const on = {show_pct: true}, off = {show_pct: false, pct_reason: "not_reliable"};
const c = (m, w, g = "deer_all") => chanceCol(m, 0.3, w, g);
console.log(JSON.stringify({
  pct: c(on, {headline: "pct", pct: 31, record_hits: 4, record_sits: 12}),
  pctNoRec: c(on, {headline: "pct", pct: 31, record_hits: null, record_sits: null}),
  rec: c(off, {headline: "record", pct: null, record_hits: 4, record_sits: 12}),
  recRange: c(off, {headline: "record", pct: null, record_hits: 4, record_sits: 12, pct_low: 20, pct_high: 55}),
  recBuck: c(off, {headline: "record", pct: null, record_hits: 0, record_sits: 5}, "buck"),
  recAny: c(off, {headline: "record", pct: null, record_hits: 2, record_sits: 5}, "any"),
  recOtter: c(off, {headline: "record", pct: null, record_hits: 2, record_sits: 5}, "otter"),
  reason: c(off, {headline: "reason", pct: null, record_hits: null, record_sits: null, record_reason: "Only 2 past days…"}),
  reasonWins: c(on, {headline: "reason", pct: 31, record_hits: 4, record_sits: 12}),
  bad: [[5, 4], [-1, 4], [1.5, 4], [1, 0], [null, 4], [4, null], ["4", "12"], [NaN, 12], [1, Infinity]].map(([h, s]) =>
    c(off, {headline: "record", pct: null, record_hits: h, record_sits: s, pct_low: 20, pct_high: 55})),
  badRange: [[55, 20], [30, 30], [-5, 40], [20, 140], [null, 55], [20, null], [undefined, undefined], ["20", "55"]].map(([lo, hi]) =>
    c(off, {headline: "record", pct: null, record_hits: 4, record_sits: 12, pct_low: lo, pct_high: hi})),
  noHeadline: c(on, {pct: 31, record_hits: 4, record_sits: 12}),
  rangeOnly: c(off, {pct: null, pct_low: 15, pct_high: 43}),
  rangeReason: c(off, {headline: "reason", pct: null, pct_low: 15, pct_high: 43}),
  rangeFrac: c(off, {pct: null, pct_low: 15.3333, pct_high: 43.5}),
  wide: c(off, {headline: "record", pct: null, record_hits: 100, record_sits: 365}),
  recToPct: c(on, {headline: "record", pct: 40, record_hits: null, record_sits: null}),
  pctToRec: c(on, {headline: "pct", pct: 150, record_hits: 4, record_sits: 12}),
  oldP: c(on, {p: 0.49}),
  wideK: [chanceWide(off, 0.3, {pct: null, pct_low: 15, pct_high: 43}), chanceWide(on, 0.3, {headline: "pct", pct: 99, record_hits: 120, record_sits: 365}),
    chanceWide(on, 0.3, {headline: "pct", pct: 31, record_hits: 4, record_sits: 12}), chanceWide(off, 0.3, {headline: "reason", record_hits: 120, record_sits: 365})],
  notes: [{record_basis: {a: 1}, record_reason: "Only 2 past days"}, {record_basis: 42}, {record_basis: "  Seen on 4  "}, null].map(recNote),
  reasonEsc: c({show_pct: false, pct_reason: "not_reliable"}, {headline: "reason"}),
  junkNoRec: [[43, 15], [-5, 150], [0, 100], [0, 40], [20, 100], [20, 20], [20.4, 20.2], [NaN, 40], [10, Infinity], ["15", "43"]].map(([lo, hi]) =>
    c(off, {pct: null, pct_low: lo, pct_high: hi})),
  oldNone: c(off, {pct: null}),
  nothing: c(off, null),
}));""".replace("HELPERS", helpers)
    o = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert o["pct"] == '<b>31%</b><span class="vh"> chance of a visit</span><span class="small wrap"><span class="nw">seen 4 of 12</span> <span class="nw">past days</span></span>'
    assert o["pctNoRec"] == '<b>31%</b><span class="vh"> chance of a visit</span>'
    assert o["rec"] == '<b class="rec">4 of 12</b><span class="cap">days deer came</span>'
    # F2: a record supplied (headline record) never reads "Not reliable yet", even when the animal's pct_reason says so
    for k in ("rec", "recRange", "recBuck", "recAny", "recOtter"):
        assert "Not reliable" not in o[k] and "nodata" not in o[k]
    assert o["recRange"] == '<b class="rec">4 of 12</b><span class="cap">days deer came</span><span class="small">about 20–55%</span>'
    assert '<b class="rec">0 of 5</b><span class="cap">days a buck came</span>' == o["recBuck"]
    assert "days an animal came" in o["recAny"] and "days an otter came" in o["recOtter"]
    assert o["reason"] == '<b class="nodata">Not reliable yet</b><span class="vh"> for a percentage.</span>'
    assert "31%" not in o["reasonWins"] and "4 of 12" not in o["reasonWins"]
    for b in o["bad"]:   # a bad record: the one rule falls to the (good) range, big with "rough chance" (M1), never a reason too
        assert b == '<b class="rec">20–55%</b><span class="cap">rough chance</span>'
    # M1/M4: a range with no record leads the right column; never a reason and a number together; "reason" means no number
    assert o["rangeOnly"] == '<b class="rec">15–43%</b><span class="cap">rough chance</span>'
    assert "%" not in o["rangeReason"] and "nodata" in o["rangeReason"]
    assert "15–44%" in o["rangeFrac"]            # whole percents
    assert o["wide"].startswith('<b class="rec wide">100 of 365</b>')     # L1: a wider column, a step smaller
    assert ".sit .chance.wide{max-width:7.6em}" in CSS and ".sit .chance b.rec.wide{font-size:18px}" in CSS
    assert '(chanceWide(m, p, w) ? " wide" : "")' in APP
    assert ".sit .chance .small.wrap{white-space:normal}.sit .chance .small .nw{white-space:nowrap}" in CSS
    assert o["recToPct"].startswith("<b>40%</b>") and o["pctToRec"].startswith('<b class="rec">4 of 12</b>')   # L2/L4
    assert o["oldP"].startswith("<b>49%</b>")   # L5: a window without pct, from p, the same as the app
    assert "THE RULE" in APP
    assert o["wideK"] == [True, True, False, False]   # a range headline and a three-digit record get the wider column
    assert o["notes"] == ["Only 2 past days", "", "Seen on 4", ""]   # L6: never "[object Object]"
    for b in o["junkNoRec"]:                     # junk ranges are never shown as sent
        assert b == '<b class="nodata">Not reliable yet</b><span class="vh"> for a percentage.</span>'
    for b in o["badRange"]:
        assert b == '<b class="rec">4 of 12</b><span class="cap">days deer came</span>'
    assert o["noHeadline"].startswith("<b>31%</b>")          # an older server without headline: its % as before
    assert "nodata" in o["oldNone"] and "nodata" in o["nothing"]
    # each card's record in full, or why it has none, in the note under the cards
    assert "const t = w && \"record_period\" in w ? (recPeriod(w) ? \"\" : recNote(w)) : recNote(w);" in APP
    assert ".sit .chance b.rec{font-size:22px;white-space:nowrap}" in CSS and ".sitnote .recnote{display:block;margin-top:var(--s1)}" in CSS


def test_best_sit_cards_are_buttons_that_show_the_sit_in_the_grid():
    # F7: each best-sit card is a real button (keyboard and screen readers get it for free) with a visible link
    # ("See this morning ›"); clicking picks that property's grid, outlines its two hours, gives the first one the
    # keyboard and opens its bubble, and brings it on screen (no smooth scroll for people who asked for less motion).
    import json
    js = r"""globalThis.window = globalThis; require(%s);
console.log(JSON.stringify([0, 4, 6, 10, 11, 14, 15, 19, 20, 23].map(h => window.chfPlain.sitLink(h))));""" % json.dumps(str(WEB / "plain.js"))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == ["See these hours ›", "See this morning ›", "See this morning ›", "See this morning ›", "See this afternoon ›",
                   "See this afternoon ›", "See this evening ›", "See this evening ›", "See these hours ›", "See these hours ›"]
    assert '\'<button type="button" class="sit \' + cls + \'" data-sit="\' + k + \'">' in APP and "+ '</span><span class=\"go\" aria-hidden=\"true\">›</span></button>';" in APP
    assert '<span class="see vh">\' + esc(window.chfPlain.sitLink(h, ' in APP   # and the sit's day (test_qa2_decisions)
    assert '$("best").querySelectorAll("[data-sit]").forEach(b => b.onclick = () => { const [, i, x] = top[+b.dataset.sit]; goSit(x.c.pid, i); });' in APP
    go = APP[APP.index("function goSit"):APP.index("function weekBind")]
    assert "if (pid !== null) weekProp = pid;" in go and "weekGo = i; renderWeek();" in go
    assert "const go = weekGo; weekGo = null;" in APP and "if (go !== null && weekShow) weekShow(go);" in APP   # once, even on an early return
    show = APP[APP.index("weekShow = i => {"):APP.index("close(false);   // a new drawing")]
    assert 'x.classList.toggle("go", +x.dataset.i === i || +x.dataset.i === i + 1)' in show
    assert "td.focus({preventScroll: true})" in show and "open(i);" in show and "prefers-reduced-motion: reduce" in show
    assert "button.sit{width:100%;font:inherit;color:inherit;text-align:left;cursor:pointer;margin:0}" in CSS
    assert "button.sit:focus-visible{outline:3px solid var(--link)" in CSS and ".sit .sbody>span{display:block}" in CSS
    assert "td.go{outline:3px solid var(--link);outline-offset:-3px}" in CSS


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_patterns_say_it_in_plain_words():
    # F9: no "camera days", "visit-hours", "Best 2 h" or "▲ Air temp: 40s ×1.3" on Patterns. The chips are sentences
    # whose size is plain.js's oddsWords, word for word (the best-sit cards' words); hours come from hourSpan.
    import json
    i, j = APP.index("const SINCE_WORDS"), APP.index("const visitsCount")   # oddsPct and oddsChip sit between
    part = APP[i:APP.index("\n", j)]
    js = r"""
globalThis.window = globalThis; require(%s); const esc = s => String(s);
%s
console.log(JSON.stringify({
  c: [["temp", "Below 30°F", 1.3], ["temp", "40s", 2.1], ["temp", "80°F+", 0.5], ["moon", "Waning", 0.7], ["moon", "New", 1.0],
      ["since", "5+ days", 1.4], ["since", "under 12 h", 0.2], ["since", "12–48 h", 1.3], ["since", "2–5 days", 1.7]].map(a => oddsChip(...a)), z: [1.25, 0.8, 1.04].map(oddsPct),
  n: [1, 1234].map(visitsCount), h: [window.chfPlain.hourSpan(17, 2), window.chfPlain.hourSpan(23, 2), window.chfPlain.hourSpan(7), ...[17, 2].map(window.chfPlain.hourSpan)]}));
""" % (json.dumps(str(WEB / "plain.js")), part)
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["c"] == ["When it’s below 30°F: better than usual (+30%)", "When it’s in the 40s: 2 times better than usual (+110%)",
                        "When it’s 80°F or warmer: about half as good as usual (−50%)", "On a waning moon: a bit worse than usual (−30%)",
                        "On a new moon: about usual", "When nobody’s been there for 5+ days: better than usual (+40%)",
                        "Within 12 hours of people being there: much worse than usual (−80%)",
                        "When people were there 12–48 hours before: better than usual (+30%)",
                        "When nobody’s been there for 2–5 days: better than usual (+70%)"]
    assert "-" not in "".join(out["c"]).replace("12–48", "")   # a real minus sign (−), never a hyphen
    assert out["z"] == [" (+30%)", " (−20%)", ""]
    assert out["n"] == ["1 visit", "1,234 visits"]
    assert out["h"] == ["5–7 PM", "11 PM–1 AM", "7–8 AM", "5–6 PM", "2–3 AM"]   # map passes the index: still one hour
    pat = APP[APP.index("// ------------------------------------------------------------------ patterns"):APP.index("// ------------------------------------------------------------------ photos")]
    for gone in ("visit-hours", "camera days", "Best 2 h", "Most at once", "most at once", "×", "▲", "▼", "Best temp", "Best moon", "Best light"):
        assert gone not in pat, gone
    for said in ('"days the cameras were on"', "<th>Best time</th><th>Light</th><th>Temperature</th><th>Moon</th>",
                 "<th>Most in one photo</th>", "Estimates, not a promise.", "not a promise.' + (S.temp_note",
                 "window.chfPlain.hourSpan(r.best_2h[0], 2)", "window.chfPlain.oddsWords(x)"):
        assert said in pat, said


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_week_without_percentages_works_back_from_the_ratio():
    # p: null (the server's self-check hasn't passed yet): the grid and the best sits still rank by the ratio, worked
    # back into a chance for drawing only (p = usual * ratio ^ (1 / ratio_power)); no number is shown (pctOk)
    import json
    defs = "\n".join(re.search(rf"^const {n} = .*$", APP, re.M).group(0) for n in ("hourP", "pctOk", "timesUsual"))
    js = defs + r"""
const m = {usual: 0.1, ratio_power: 0.8, show_pct: false};
console.log(JSON.stringify([hourP({p: null, ratio: 2}, m), hourP({p: 0.3, ratio: 2}, m), hourP({p: null}, m),
  pctOk(m), pctOk({}), timesUsual(hourP({p: null, ratio: 2}, m), 0.1, m)]));"""
    a, b, c, ok, ok_old, back = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert abs(a - 0.1 * 2 ** 1.25) < 1e-9 and b == 0.3 and c is None
    assert ok is False and ok_old is True and abs(back - 2) < 1e-9


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_best_sits_are_the_servers_windows():
    # the cards show the server's windows (their p, pct and ratio), so the web app and the CheapHunter app agree; a
    # window whose first hour has ended is skipped; an older server without ratio: worked out here (null)
    import json
    fn = re.search(r"^function serverSits\(m, weeks\) \{.*?^\}", APP, re.S | re.M).group(0)
    js = r"""const hkey = t => new Date(t).toISOString().slice(0, 13);
""" + fn + r"""
const H = 3600000, t0 = Date.UTC(2026, 10, 2, 0), hrs = [...Array(48).keys()].map(k => ({t: t0 + k * H, past: k < 7}));
const weeks = [{c: {pid: 1}, hrs}, {c: {pid: 2}, hrs}];
const w = (s, pid, p, ratio) => ({start: s, end: "x", p, pct: p == null ? null : Math.round(100 * p), ratio, property_id: pid});
const m = {windows: [w("2026-11-02T06:00:00", 1, 0.5, 3), w("2026-11-02T16:00:00", 2, null, 2.5), w("2026-11-03T06:00:00", 1, 0.3, 1.8),
  w("2026-11-03T16:00:00", 2, 0.2, 1.2)]};
const got = serverSits(m, weeks);
console.log(JSON.stringify([got.map(([v, i, x, ww]) => [v, i, x.c.pid, ww.ratio]), serverSits({windows: [{start: "a", p: 0.2}]}, weeks)]));"""
    got, old = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert got == [[2.5, 16, 2, 2.5], [0.3, 30, 1, 1.8], [0.2, 40, 2, 1.2]]
    assert old is None


def test_week_grid_on_a_touch_screen_opens_a_day_as_big_hour_blocks():
    # a touch screen: the whole day row is the target (the squares are too small for a finger), and the day opens as
    # hour blocks of at least 44 px (72 px tall here), three to a row, with ‹ › and ✕ Close; Back closes it first.
    # A mouse keeps each square's own click (layout.cjs checks both in a browser)
    assert 'tr[data-d]").forEach(tr => tr.onclick = () => openWeekDay(' in APP
    assert "td.onclick = TOUCH() ? null :" in APP
    hb = re.search(r"\.wkdaybox \.hb\{min-height:(\d+)px;min-width:(\d+)px", CSS)
    assert hb and int(hb.group(1)) >= 44 and int(hb.group(2)) >= 44
    assert re.search(r"table\.wk\.touch td\[data-i\]\{height:(4[4-9]|[5-9]\d)px", CSS)
    assert ".wkdaybox .drow{display:grid;grid-template-columns:repeat(3,minmax(0,1fr))" in CSS
    btn = re.search(r"\.wkdaybox \.btn\{min-height:(\d+)px", CSS)
    assert btn and int(btn.group(1)) >= 44
    assert 'id="wdclose"' in APP and 'id="wdprev"' in APP and 'id="wdnext"' in APP
    assert 'history.pushState({chfWeekDay: true}, "")' in APP and 'addEventListener("popstate"' in APP
    assert 'id="weekday"' in INDEX
    # the blocks read the grid's own colors and words (qs, words) and say "not enough data" without a chance
    assert '"not enough data"' in APP and "q = qs[i] || 0" in APP
    assert "if (pctOk(m)) return" in APP and "\" times usual\"" in APP   # a % only once the self-check passed


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_season_dates_are_month_and_day_pickers_and_no_location_says_so():
    """No typed "MM-DD": Month then Day selects (Feb has 29, never 30), a saved date loads into them, Not set clears.
    No location: the card's label is "Location needed", never "Not reliable yet"."""
    import json
    src = "\n".join(re.search(r"^" + re.escape(k) + r".*$", APP, re.M).group(0)
                    for k in ("const MONTHS", "const monthDays", "function mdDays"))
    picker = re.search(r"^function mdPicker.*?\n}\n", APP, re.S | re.M).group(0)
    label = re.search(r"^const noPctLabel = .*?\n};\n", APP, re.S | re.M).group(0)
    js = src + "\n" + picker + "\nlet F = {self_check: {pending: true}};\n" + label + """
const opts = (html, name) => (html.split('name="' + name + '"')[1].split("</select>")[0].match(/<option /g) || []).length;
const sel = (html, name) => ((html.split('name="' + name + '"')[1].split("</select>")[0].match(/value="(\\d*)" selected/) || [])[1]) || "";
const a = mdPicker("rut_peak", "02-29"), b = mdPicker("season_opener", ""), c = mdPicker("rut_peak", "11-10");
console.log(JSON.stringify({febDays: opts(a, "rut_peak_d") - 1, febSel: [sel(a, "rut_peak_m"), sel(a, "rut_peak_d")],
  novSel: [sel(c, "rut_peak_m"), sel(c, "rut_peak_d")], emptyDisabled: /name="season_opener_d" aria-label="Day" disabled/.test(b),
  clearHidden: /data-md="season_opener" hidden/.test(b), months: opts(b, "season_opener_m"),
  noLoc: noPctLabel({pct_reason: "no_location"}), checking: noPctLabel({pct_reason: "more_weeks"})}));"""
    got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert got == {"febDays": 29, "febSel": ["2", "29"], "novSel": ["11", "10"], "emptyDisabled": True,
                   "clearHidden": True, "months": 13, "noLoc": "Location needed", "checking": "Checking…"}
    assert 'type="text" id="set-\' + k + \'" name="\' + k + \'" class="num" maxlength="5" placeholder="MM-DD"' not in APP


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_best_sit_card_reads_the_same_as_the_phone_app_for_the_same_payloads():
    # tests/fixtures/sit-card-cases.json is kept identical in the app repo, whose card test reads the same lines from
    # its BestSitCard. Last 4 weeks big with the season small, the season fallback, a %, a range, reasons, old servers.
    import json
    cases = json.loads((Path(__file__).parent / "fixtures" / "sit-card-cases.json").read_text())["cases"]
    helpers = re.search(r"^const pctOk = .*?\nconst chanceCol = .*?\n};\n", APP, re.S | re.M).group(0)
    js = r"""
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"), nameOf = g => ({deer_all: "All deer"})[g] || g;
let F = null, animal = "deer_all";
HELPERS
const cases = CASES;
const lines = h => { h = h.replace(/<span class="vh">.*?<\/span>/g, ""); let o; do { o = h; h = h.replace(/<span class="nw">([^<]*)<\/span>/g, "$1"); } while (h !== o);
  return [...h.matchAll(/<(b|span)[^>]*>(.*?)<\/\1>/g)].map(x => x[2].replace(/&amp;/g, "&").replace(/\s+/g, " ").trim()); };
console.log(JSON.stringify(cases.map(c => lines(chanceCol(c.m, c.w.p, c.w, "deer_all")))));""".replace("HELPERS", helpers).replace("CASES", json.dumps(cases))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    for c, got in zip(cases, out):
        assert got == c["lines"], (c["name"], got)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_last_four_weeks_note_is_said_once_and_never_as_a_chance():
    import json
    helpers = re.search(r"^const pctOk = .*?\nconst chanceCol = .*?\n};\n", APP, re.S | re.M).group(0)
    js = r"""
const esc = s => String(s), nameOf = g => g; let F = null;
HELPERS
const r = (t, x = {}) => Object.assign({record_period: "recent", record_through: t, record_hits: 14, record_sits: 28}, x);
console.log(JSON.stringify([recentNote([r("2026-12-19")]), recentNote([r("2026-12-19"), r("2026-12-12")]), recentNote([r("2026-02-30")]),
  recentNote([r(42)]), recentNote([{record_period: "season", record_hits: 4, record_sits: 12}]), recentNote([r("2026-12-19", {record_hits: null})]),
  recentNote([{record_hits: 4, record_sits: 12}]), recentNote([])]));""".replace("HELPERS", helpers)
    o = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert o[0] == "Day counts are what your cameras saw in the last 4 weeks, through Dec 19, not next week’s odds."   # the app's recentNote, word for word
    assert "through Dec 12–Dec 19," in o[1] and "4 weeks, not next week’s odds" in o[2] and "through" not in o[3]
    assert o[4:] == ["", "", "", ""]
    assert not re.search(r"\d+%|chance of", o[0])
    assert "+ (recentNote(top.map(t => t[3])) ? '<span class=\"recnote recent\">' + esc(recentNote(top.map(t => t[3]))) + \"</span>\" : \"\")" in APP
