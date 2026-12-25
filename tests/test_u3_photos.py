"""U3: one copy of deer-by-hour and one Photos tab.

The Bucks vs does chart repeated Patterns › Time of day, so it's gone (and the season answer no longer carries
bucks_does). The Bucks tab is folded into Photos: bucks first, then the less common visitors, with one line saying when
bucks show up and a link to Time of day. The old #bucks address opens Photos. The Time of day intro is plain words.
"""
import json
import re
import subprocess
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
APP = (WEB / "app.js").read_text()
HTML = (WEB / "index.html").read_text()


def test_the_menu_has_no_bucks_tab_and_no_bucks_section():
    tabs = HTML[HTML.index('<nav class="tabs"'):HTML.index("</nav>")]
    names = re.findall(r"<a [^>]*>([^<]+)</a>", tabs)
    assert names == ["This week", "Season log", "Patterns", "Photos", "Teach", "Settings"]
    assert 'id="bucks"' not in HTML and "navbucks" not in APP + HTML and '$("bucks")' not in APP


def test_old_bucks_address_opens_photos():
    i = APP.index("function route() {")
    assert 'if (location.hash === "#bucks") history.replaceState(null, "", "#photos");' in APP[i:i + 300]
    assert 'bucks: "activity"' not in APP   # a share key's sections: Photos only behind the photos scope


def test_photos_tab_shows_bucks_first_then_the_rare_visitors():
    i = APP.index("function renderGalleries() {")
    body = APP[i:APP.index("\n}\n", i)]
    assert body.index('gallery("buck", "Buck visits"') < body.index("rare.map(g => gallery(")
    assert "Bucks first, then the less common visitors, rarest first." in body
    assert '<a href="#tod">Compare with does in Patterns › Time of day</a>' in body and "When bucks show up: " in body
    assert 'id="tod"' in APP   # the link's target: the Time of day section


def test_no_bucks_vs_does_chart_and_no_bucks_does_in_the_season_answer(tmp_path):
    for gone in ("Bucks vs does", "bucks_does", "function grouped(", "function bdCards", "Compare with does</button>"):
        assert gone not in APP, gone
    src = (WEB.parent / "web.py").read_text()
    assert "bucks_does" not in src


def test_time_of_day_intro_is_plain_words():
    i = APP.index('<section id="tod"><h3>Time of day</h3><p class="note">') + len('<section id="tod"><h3>Time of day</h3><p class="note">')
    intro = APP[i:APP.index("</p>", i)]
    assert "When each animal shows up most, by hour. Bold = its best hour." in intro
    assert not any(ch.isdigit() for ch in intro), intro   # no "0.3 at 7a" decimals


def test_best_hours_line_reads_like_the_phone_sentence():
    i, j = APP.index("function bestHours(g) {"), APP.index("function todCards()")
    js = ("globalThis.window = globalThis; require(%r); const S = {tod: {buck: Array(24).fill(0)}};" % str(WEB / "plain.js")
          + "S.tod.buck[7] = 0.33; S.tod.buck[18] = 0.25; S.tod.buck[2] = 0.2;" + APP[i:j]
          + "console.log(JSON.stringify([bestHours('buck'), bestHours('doe')]))")
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out[0].startswith("most often 7–8 AM (about 1 visit every 3 days), 6–7 PM (about 1 visit every 4 days) and 2–3 AM")
    assert out[1] == ""


def test_on_touch_screens_the_page_says_tap_not_click():
    # every "Click a …" the web app shows has its touch twin ("Tap a photo to enlarge it" on a phone): the words come
    # from TOUCH() (no hover = a finger). Only the Windows/Mac drive steps say right-click/click, about a computer.
    import glob
    for f in glob.glob(str(WEB / "*.js")):
        lines = Path(f).read_text().splitlines()
        for n, line in enumerate(lines, 1):
            code = "" if line.lstrip().startswith("//") else re.sub(r"\s+//\s.*$", "", line)   # code, not its comments
            for m in re.finditer(r"[\"'>][^\"'<]*\b[Cc]lick\b[^\"'<]*[\"'<]", code):
                text = m.group(0)
                if re.search(r"onclick|\.click\(|\"click\"|'click'", text) or "right-click" in text or "Finder" in text:
                    continue
                near = line + (lines[n - 2] if n > 1 else "")   # a ternary may start on the line before
                assert '(TOUCH() ? "Tap" : "Click")' in near or "pointer: coarse" in near, f"{Path(f).name}:{n}: {text}"
    assert '(TOUCH() ? "Tap" : "Click") + " a photo to enlarge it.' in APP
