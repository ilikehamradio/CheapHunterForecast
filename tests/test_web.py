from datetime import datetime, timedelta
from pathlib import Path

import json
import re
import pytest
from fastapi.testclient import TestClient

from chforecast import access
from chforecast.api import create_app


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_page_and_static_files_serve_without_data(client):
    r = client.get("/")
    assert r.status_code == 200 and "static/app.js" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/../api.py").status_code == 404
    assert client.get("/static/nope.js").status_code == 404


def test_every_page_credits_open_meteo_with_links(client):
    # CC BY 4.0, and Open-Meteo asks for an attribution link wherever its data is shown (docs/data-sources.md)
    # the footer lives in plain.js; both the admin report (app.js) and the shared view (guest.js) show it
    js = client.get("/static/plain.js").text
    assert 'href=\\"https://open-meteo.com/\\"' in js and "Weather data by Open-Meteo.com" in js
    assert 'href=\\"https://creativecommons.org/licenses/by/4.0/\\"' in js
    # the shared view is app.js in its guest mode: the same footer, its own lead line
    app = client.get("/static/app.js").text
    assert "chfPlain.footer(" in app and "a read-only shared view" in app


def test_general_text_does_not_assume_a_feeder(client):
    # people marks and logged trips are about the camera spot; only the Feeder card itself talks about a feeder
    page, js = client.get("/").text, client.get("/static/app.js").text
    assert "someone was at the camera (a card pull, a refill, a check)" in page
    assert "People at the camera" in js and "(a card pull, a refill, a check)" in js
    for text in (page, js):
        assert "at the feeder" not in text.lower() and "refills, card pulls" not in text
        assert "refill log" not in text and "logged refill" not in text and "refills you log" not in text


def test_cookie_login_unlocks_web_and_api_routes(client):
    assert client.get("/web/api/season").status_code == 401
    assert client.post("/web/api/login", json={"token": "nope"}).status_code == 401
    r = client.post("/web/api/login", json={"token": "test-token"})
    assert r.status_code == 200 and "chf_token" in r.cookies
    assert client.get("/web/api/season").status_code == 200
    assert client.get("/api/v1/status").status_code == 200
    client.post("/web/api/logout")
    client.cookies.clear()
    assert client.get("/web/api/season").status_code == 401


def test_season_stats_and_thumbnails(client, service, source):
    start = datetime(2026, 11, 1)
    for d in range(15):
        source.add(f"feeder/{d:02d}.jpg", start + timedelta(days=d, hours=6))
    service.poll_once()
    service.work_once()
    h = {"X-API-Token": "test-token"}
    s = client.get("/web/api/season", headers=h).json()
    assert s["groups"] == ["deer_all", "doe"]
    assert len(s["log"]["doe"]) == 15 and s["tiles"]["camera_days"] >= 14
    doe = next(r for r in s["summary"] if r["group"] == "doe")
    assert doe["visits"] == 15 and doe["best_2h"][0] in (5, 6)
    pid = s["log"]["doe"][0][4]
    t = client.get(f"/web/api/photos/{pid}/thumb", headers=h)
    assert t.status_code == 200 and t.headers["content-type"] == "image/jpeg"
    assert client.get(f"/web/api/photos/{pid}", headers=h).status_code == 200
    assert client.get("/web/api/photos/99999/thumb", headers=h).status_code == 404
    # the CheapHunter API itself never serves photos
    paths = client.get("/api/openapi.json", headers=h).json()["paths"]
    assert not any("photo" in p for p in paths if p.startswith("/api/v1"))
    assert any(p.startswith("/web/api/photos") for p in paths)


def test_season_names_any_animal_before_anything_is_counted(client, service, source):
    # a new server (no photos, or photos still waiting for the models) shows "Not enough animal visits", never
    # the raw group id ("Not enough any visits")
    h = {"X-API-Token": "test-token"}
    assert client.get("/web/api/season", headers=h).json()["names"]["any"] == "Any animal"
    source.add("feeder/00.jpg", datetime(2026, 11, 1, 6))
    service.poll_once()
    assert client.get("/web/api/season", headers=h).json()["names"]["any"] == "Any animal"
    # and the week and day cards are hidden while empty, rather than shown as blank boxes
    js = client.get("/static/app.js").text
    assert '$("weekgrid").closest(".card").hidden = true' in js and '$("daycard").hidden = true' in js
    # "Any animal" reads "No forecast yet", never "No forecast for animal yet" or the raw id
    assert '(animal === "any" ? "No forecast yet." : "No forecast for " + esc(nameOf(animal).toLowerCase())' in js


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_web_app_scripts_parse():
    """A syntax error in a script leaves a blank page (it happened once while adding the setup wizard)."""
    import subprocess
    from chforecast.web import WEB_DIR
    for f in sorted(WEB_DIR.glob("*.js")):
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f.name}: {r.stderr}"


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_address_messages_are_plain_words_and_keep_the_http_warning():
    """The web app shows plain words for the server's PUBLIC_URL messages (pairing.py keeps its own for the CLI and
    the log); the plain-http warning stays, the strong one stays strong, and each links to the setup guide."""
    import json
    import subprocess
    from chforecast import pairing
    from chforecast.web import WEB_DIR
    raw = {"lan": pairing.WARN_LAN, "public": pairing.WARN_PUBLIC, "unset": pairing.NOT_SET, "invalid": pairing.INVALID}
    js = ("globalThis.window = globalThis; require(%s); const r = %s;"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(r).map(([k, v]) => [k, window.chfPlain.urlMessage(v)]))));"
          % (json.dumps(str(WEB_DIR / "plain.js")), json.dumps(raw)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    for k, m in out.items():
        assert "PUBLIC_URL" not in m["text"] + m["html"] and "docs/reverse-proxy.md" not in m["text"], k
    assert out["lan"]["text"].startswith("Your server’s address starts with http://, so the connection isn’t encrypted")
    assert "Fine at home" in out["lan"]["text"] and not out["lan"]["bad"]
    assert out["public"]["bad"] and "take control" in out["public"]["text"] and "Fine at home" not in out["public"]["text"]
    guide = (Path(__file__).resolve().parents[1] / "docs" / "setup-guide.md").read_text()
    assert "### Step 3 of 7: your server's address" in guide   # the anchor the link points at
    for k in ("lan", "public", "unset"):
        assert 'href="https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/setup-guide.md#step-3-of-7-your-servers-address"' in out[k]["html"]
    assert out["public"]["html"].count("<") == out["public"]["html"].count("</a>") * 2   # only the link is markup


def test_web_app_shows_address_messages_in_plain_words(client):
    page = client.get("/").text
    assert page.index("static/plain.js") < page.index("static/setup.js") < page.index("static/app.js")
    assert client.get("/static/plain.js").status_code == 200
    app, setup = client.get("/static/app.js").text, client.get("/static/setup.js").text
    for js in (app, setup):   # no raw server wording for the address
        assert "esc(p.warning)" not in js and "esc(k.pairing_warning)" not in js and "esc(f.pairing_warning)" not in js and "esc(m)" not in js
    assert "urlMsg(p.warning)" in app and "urlMsg(f.pairing_warning)" in app and "urlMsg(warn[f[0]])" in app
    assert setup.count("chfPlain.urlMessage") >= 2


def test_activity_scope_needs_an_explicit_turn_on(client):
    """As in the app: checking Activity opens the state-law notice and turns on only after "Turn on"."""
    app = client.get("/static/app.js").text
    i = app.index("function confirmActivity")
    dlg = app[i:app.index("function bindAllCams")]
    assert "showModal" in dlg and 'value="on">Turn on<' in dlg and 'value="cancel">Cancel<' in dlg and "ACT_NOTICE" in dlg
    assert 'ok = b.value === "on"' in dlg   # Esc or Cancel resolve false
    bind = app[app.index("function bindAllCams"):]
    bind = bind[:bind.index("if (!f.elements.places) return;")]
    # unchecked first, then on only if confirmed
    assert bind.index("act.checked = false") < bind.index("await confirmActivity()") < bind.index("act.checked = ok")
    # both the new-key form and every existing key's form get the handler
    assert app.count("bindAllCams(f)") >= 1 and "bindAllCams(nf)" in app


def test_trail_camera_photos_stay_opt_in_and_bring_the_season_log(client):
    """F13: three big rows in plain words. Photos are never checked on a new key; checking them checks the season log
    too. Until the server has the owner's one acceptance, the short photos note shows on the form with its own box,
    which covers the season log's notice too. Unchecking the season log unchecks photos."""
    app = client.get("/static/app.js").text
    words = app[app.index("const SCOPE_WORDS"):app.index("function shareFields")]
    for t in ("Best times to hunt", "Which days animals came", "The season log, without photos", "Trail-camera photos",
              "Only if you trust them: some states limit sharing these"):
        assert t in words, t
    fields = app[app.index("function shareFields"):app.index("function shareBody")]
    assert '(s === "forecast" ? " checked" : "")' in fields          # a new key: only the forecast is checked
    assert "What can they see?" in fields and "Which places?" in fields and "All my places" in fields and "Pick cameras…" in fields
    bind = app[app.index("function bindAllCams"):app.index("function shareMessage")]
    ph = bind[bind.index("if (ph) ph.addEventListener"):]
    # checking photos brings the season log with it, and asks nothing in a dialog: the short note is on the form
    assert "if (ph.checked && act && !act.checked) act.checked = true;" in ph and "confirm" not in ph
    assert "confirmPhotos" not in app
    assert "if (act && !act.checked) ph.checked = false;" in bind
    # the note: once for the server (gone once accepted), its own box, details folded, and saving needs the box
    box = app[app.index("const photoAckBox"):app.index("function shareBody")]
    assert "SK.photos_accepted" in box and '"photoack", "ackerr"' in box and "<summary>More about this</summary>" in box
    assert "w.text" in box and "w.accept" in box and "w.points" in box
    assert "photoAckMissing(nf)" in app and "photoAckMissing(f)" in app
    body = app[app.index("function shareBody"):app.index("function pickEmpty")]
    assert "f.elements.photoack.checked" in body and "photos_ack = {accept: true, version: PHOTO_WARN.version}" in body
    # Pick cameras… with nothing checked isn't saved
    assert "pickEmpty(nf)" in app and "pickEmpty(f)" in app


def test_a_privileged_key_is_set_up_on_the_same_form(client):
    """The kind of key, a checklist the server names, the note accepted in place (no pop-up) before anything is saved, a
    property that must be picked, and who they are: the owner's own words, escaped wherever they show."""
    app = client.get("/static/app.js").text
    tier = app[app.index("function relationField"):app.index("function shareFields")]
    assert "Who are they? (optional)" in tier and "Only you see this" in tier and 'maxlength="80"' in tier
    assert "esc((k && k.relation)" in tier and "esc(k.relation)" in app and app.count("k.relation") == 3
    assert "SK.people_notice" in tier and "SK.privileged_note" in tier and "Check your state’s regulations" in tier
    bind = app[app.index("function bindTier"):app.index("function bindAllCams")]
    assert "confirm" not in bind and "alert(" not in bind and 'pl.value = ""' in bind
    assert re.search(r'const NOTED = (\[.*?\]);', app).group(1) == json.dumps(
        [s for s in access.ITEMS if s in access.NOTED]).replace("'", '"')
    msg = app[app.index("function shareMessage"):app.index("// The share key list")]
    assert "relation" not in msg


def test_properties_card_is_a_short_list_with_one_editor_open(client):
    """F33: one line per property with Edit (Close when open), one open at a time, Find a property past five,
    Add a property at the end, Delete only inside the open form, and closing a changed form asks first."""
    app = client.get("/static/app.js").text
    p = app[app.index("const PROP_FIND_MIN"):app.index("async function loadRefills")]
    assert "const PROP_FIND_MIN = 5;" in p and 'placeholder="Find a property"' in p and "ps.length > PROP_FIND_MIN" in p
    assert '(open ? "Close" : "Edit")' in p and 'aria-expanded="\' + open' in p
    assert "+ Add a property" in p and 'id="newprop"' in p
    assert p.index("data-delprop") < p.index("const row = p =>")          # Delete is drawn by the form, not the row
    assert "window.chfUnsaved.formDirty(f)" in p and "Close without saving?" in p
    assert "don’t enter landowners’ names, addresses or other details about people" in p


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_copy_text_falls_back_without_the_clipboard_api():
    """navigator.clipboard is missing on plain http: copyText falls back to a hidden textarea and execCommand, and
    says false when that fails too, so the caller shows the text selected instead. The textarea is removed again."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    js = """
globalThis.window = globalThis; require(%s);
const added = [];
const setNav = v => Object.defineProperty(globalThis, "navigator", { value: v, configurable: true, writable: true });
function doc(ok) { return { body: { appendChild: el => added.push(el) }, execCommand: c => { if (ok === "throw") throw new Error("no"); return c === "copy" && ok; },
  createElement: () => { const el = { style: {}, setAttribute() {}, select() {}, setSelectionRange() {}, removed: false }; el.remove = () => { el.removed = true; }; return el; } }; }
(async () => {
  const out = {};
  let got = null;
  setNav({ clipboard: { writeText: async t => { got = t; } } }); globalThis.document = doc(false);
  out.clip = [await window.chfPlain.copyText("tok-1"), got];
  setNav({}); globalThis.document = doc(true);
  out.fallback = [await window.chfPlain.copyText("tok-2"), added[0].value, added[0].removed];
  setNav({ clipboard: { writeText: async () => { throw new Error("denied"); } } }); globalThis.document = doc(false);
  out.none = await window.chfPlain.copyText("tok-3");
  globalThis.document = doc("throw");
  out.throws = await window.chfPlain.copyText("tok-4");
  console.log(JSON.stringify(out));
})();
""" % json.dumps(str(WEB_DIR / "plain.js"))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == {"clip": [True, "tok-1"], "fallback": [True, "tok-2", True], "none": False, "throws": False}


def test_admin_token_has_a_copy_button_and_spaced_buttons(client):
    """Settings pairing and the setup wizard's token step share one Copy helper; Show, Copy and New token sit in
    one flex row (its gap spaces them). The token is never logged or put in a URL."""
    app, setup = client.get("/static/app.js").text, client.get("/static/setup.js").text
    plain = client.get("/static/plain.js").text
    i = app.index("async function loadPair")
    pair = app[i:app.index("\n}\n", i)]
    assert re.search(r'<div class="row tokbtns"><button[^>]*id="showtok">Show</button><button[^>]*id="copytok">Copy</button>'
                     r'\s*\'[^\n]*\n[^\n]*\n\s*\+\s*\(p\.rotate_blocked \? "" : \'<button class="btn danger"[^>]*id="rotate"', pair)
    assert ">New access key</button>" in pair and "p.rotate_blocked" in pair
    assert 'chfPlain.copyButton($("copytok"), () => p.token' in pair
    assert 'chfPlain.copyButton($("scopy"), () => tok' in setup
    assert 'chfPlain.copyButton($("copyshare")' in app
    assert "navigator.clipboard" not in app + setup and "execCommand" in plain
    assert re.search(r"\.row\{display:flex;gap:8px", client.get("/static/app.css").text)
    for js in (app, setup, plain):
        assert not re.search(r"console\.\w+\([^)]*tok", js, re.I) and "token=" not in js.replace("token = {", "")


def test_tip_link_is_a_plain_link_and_nothing_is_loaded_from_ko_fi(client):
    # optional tip jar: one plain link in the footer, opened in a new tab, no tracking, no widget, script or iframe
    page = client.get("/").text
    static = "".join(client.get("/static/" + n).text for n in re.findall(r'src="static/([\w.]+\.js)"', page))
    m = re.search(r'<a href=\\"https://ko-fi\.com/cheaphunter\\"([^>]*)>', static)
    assert m, "tip link missing from the footer"
    assert 'target=\\"_blank\\"' in m.group(1) and 'rel=\\"noopener noreferrer\\"' in m.group(1)
    assert static.count("ko-fi.com") == 1 and "ko-fi.com/cheaphunter?" not in static
    assert "donat" not in static.lower()
    assert "Tips are optional, aren’t tax-deductible, and don’t buy support or features" in static
    for text in (page, static, client.get("/static/app.css").text):
        low = text.lower()
        assert not re.search(r"<(script|iframe|img|link)[^>]*ko-fi", low) and "storage.ko-fi.com" not in low
        assert "kofiwidget" not in low and "ko-fi.com/widgets" not in low


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_species_card_survives_settings_being_drawn_again():
    """Settings is drawn again when the status changes (reload), while the first draw's loadSpecies still waits for
    its answer: that call must leave the old, detached card alone instead of throwing on its missing Save button
    (it did: "Cannot set properties of null (setting 'onclick')" on every Settings load)."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    app = (WEB_DIR / "app.js").read_text()
    i, j = app.index("let spTimer = null;"), app.index("// ------------------------------------------------------------------ admin: photo source")
    js = """
const els = {};
const mk = id => ({ id, isConnected: true, innerHTML: "" });
const $ = id => els[id] || null;
const esc = s => String(s);
globalThis.window = { chfSpecies: { html: () => "<ul></ul>", off: () => [], offNow: () => [] } };
let answer; const api = () => new Promise(r => { answer = r; });
%s
(async () => {
  els.species = mk("species");
  const first = loadSpecies();
  const old = els.species; old.isConnected = false;        // Settings drawn again: a new card, the old one detached
  els.species = mk("species");
  let error = null;
  answer({ species: [], always_on: [], classified: true, reclassify_pending: false, last_reclassify: null });
  try { await first; } catch (e) { error = String(e); }
  console.log(JSON.stringify({ error, oldTouched: old.innerHTML !== "" }));
})();
""" % app[i:j]
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == {"error": None, "oldTouched": False}


def test_photos_show_that_they_are_loading():
    # the browser check (tools/screenshots/layout.cjs, CHF_LAYOUT=1) drives these; CI keeps the pieces in place
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    js, css, html = ((web / n).read_text() for n in ("app.js", "app.css", "index.html"))
    assert 'loading="lazy" decoding="async"' in js and 'aria-busy="true"' in js and "Loading…" in js
    assert 'document.addEventListener("load", frameDone, true)' in js
    assert "Still fetching from your photo source…" in html and 'id="lbstatus" role="status"' in html
    assert "seq !== boxSeq" in js                                  # a stale photo is never shown
    assert "@media (prefers-reduced-motion:reduce){.spinner{display:none}" in css
    assert "/thumb?v=4" in js                                      # browsers drop thumbnails cached before v4


def test_the_season_logs_animals_rule_everything_below_them():
    js = (Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp" / "app.js").read_text()
    day = js[js.index("function renderDay"):js.index("// ------------------------------------------------------------------ patterns")]
    log = js[js.index("function renderLog"):js.index("function renderNoMonth")]
    # "Animals spotted" sits right under the month, over the calendar and its sentence, and not again in the day card
    assert log.index('class="calnav"') < log.index("animalChips(per, all, mName)") < log.index('id="logsum"') < log.index('<table class="cal"')
    assert "Animals spotted:" not in day and "Animals spotted:" in js
    # its own pick, one for the calendar and the ranges, which the animal picker at the top doesn't change
    assert "function setAnimal(a) { animal = a; renderReport(); }" in js
    assert "nameOf(animal)" not in log + day and "S.log[animal]" not in js
    assert "animalChips(per, all, words)" in js[js.index("function renderRange"):js.index("function bindRange")]
    # another day or month keeps the pick; a day without that animal offers all of them
    assert 'selDay = td.dataset.d; dayPicked = true; dayAuto = ""; renderLog();' in log
    assert '(all || shown.length ? "" : ALLBTN)' in day and "All animals</button>" in js
    # a day a camera ran without it shows a quiet 0; a day with no photos at all is striped, whatever is picked
    assert "off = cov === 0 && !A.n[d]" in log and '<span class="cn zero">0</span>' in log
    # the heading over the photos: the page's own day formatter, and the share key's scope
    assert "chfPlain.dayCaption({day: fmtDay(t)" in day and 'photos: can("photos")' in day
    assert "auto: start, month, today: d === iso(today())" in day
    assert "shown.forEach(([v]) => per[+v[0].slice(11, 13)]++)" in day   # the hours count what the panel shows
    # the heading's parts each stay whole on a phone when they fit (never "· 1" at a line's end, "other animal visit" next)
    assert "<h4>' + headParts(cap.head) + \"</h4>\"" in day
    assert 'const headParts = s => s.split(" · ")' in js
    css = (Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp" / "app.css").read_text()
    assert "#daycard .daycap h4 .hp{display:inline-block;max-width:100%;margin:1px 0}" in css


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_day_caption_ties_the_photos_to_the_day():
    """The Season log's day panel: its title says "Photos from <day>", the heading over the photos counts them, a
    day the page picked itself says why (today, or the latest day with photos in the month), and an empty day says
    no photos were found: never that no camera ran (the data only knows which photos came in)."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    base = {"day": "Wed Dec 23", "group": "All deer", "noun": "deer", "all": False, "n": 0, "auto": "", "month": "December",
            "today": False, "photos": True, "others": 0}
    cases = {
        "today_all": {"all": True, "n": 7, "auto": "today", "today": True},
        "latest_one": {"n": 1, "auto": "latest"},
        "picked_all": {"all": True, "n": 5},
        "picked_one_visit": {"n": 1},
        "picked_buck": {"n": 3, "group": "Buck", "noun": "buck"},
        "none_others": {"others": 4},
        "latest_buck": {"n": 1, "auto": "latest", "noun": "buck", "group": "Buck"},
        "none_buck_others": {"others": 2, "noun": "buck", "group": "Buck"},
        "none_alone": {"all": True},
        "none_one_alone": {},
        "none_today": {"today": True},
        "guest_nophotos": {"all": True, "n": 2, "photos": False},
        "guest_nophotos_default": {"n": 2, "auto": "latest", "photos": False},
        "guest_nophotos_none": {"photos": False, "others": 1},
        "guest_nophotos_alone": {"all": True, "photos": False},
        # with All, the heading starts with the picked animal's visits (cal, counted as on the calendar), then the rest
        "cal_all": {"all": True, "n": 3, "cal": 2, "others": 1, "auto": "today", "today": True},
        "cal_all_one": {"all": True, "n": 1, "cal": 1},
        "cal_all_buck": {"all": True, "n": 5, "cal": 2, "others": 3, "noun": "buck", "group": "Buck"},
        "cal_all_none": {"all": True, "n": 2, "cal": 0, "others": 2},
    }
    js = ("globalThis.window = globalThis; require(%s); const b = %s, c = %s;"
          "console.log(JSON.stringify(Object.fromEntries(Object.entries(c).map(([k, v]) => [k, window.chfPlain.dayCaption({...b, ...v})]))));"
          % (json.dumps(str(WEB_DIR / "plain.js")), json.dumps(base), json.dumps(cases)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["today_all"] == {"title": "Photos from Wed Dec 23 (today)", "head": "7 visits, all animals",
                                "note": "Today is picked to start. Pick any day on the calendar to see its photos."}
    assert out["latest_one"] == {"title": "Photos from Wed Dec 23", "head": "All deer · 1 visit",
                                 "note": "Picked to start: the latest day in December with deer photos. Pick any day on the calendar to see its photos."}
    assert out["picked_all"] == {"title": "Photos from Wed Dec 23", "head": "5 visits, all animals", "note": ""}
    assert out["picked_one_visit"]["head"] == "All deer · 1 visit"
    assert out["picked_buck"]["head"] == "Buck · 3 visits"
    assert out["none_others"] == {"title": "Photos from Wed Dec 23", "head": "No deer on this day", "note": "Other animals were spotted that day."}
    assert "the latest day in December with buck photos." in out["latest_buck"]["note"]
    assert out["none_buck_others"]["head"] == "No buck on this day"
    assert out["none_alone"] == {"title": "Photos from Wed Dec 23", "head": "No animal photos found for Wed Dec 23",
                                 "note": "The cameras may have been running but caught no animals, or that day’s photos haven’t been added yet."}
    assert out["none_one_alone"] == {**out["none_alone"], "head": "No deer on this day"}
    assert out["none_today"]["title"] == "Photos from Wed Dec 23 (today)"
    assert out["guest_nophotos"] == {"title": "Visits on Wed Dec 23", "head": "2 visits, all animals", "note": "Photos aren’t shared with this key."}
    assert out["guest_nophotos_default"]["note"] == ("Picked to start: the latest day in December with deer visits. Pick any day on the "
                                                     "calendar to see its visits. Photos aren’t shared with this key.")
    assert out["guest_nophotos_none"]["head"] == "No deer on this day"
    assert out["guest_nophotos_none"]["note"].endswith("that day. Photos aren’t shared with this key.")
    assert out["guest_nophotos_alone"]["head"] == "No visits found for Wed Dec 23"
    assert out["cal_all"]["head"] == "2 deer visits · 1 other animal visit"
    assert out["cal_all"]["note"] == "Today is picked to start. Pick any day on the calendar to see its photos."
    assert out["cal_all_one"]["head"] == "1 deer visit"
    assert out["cal_all_buck"]["head"] == "2 buck visits · 3 other animal visits"
    assert out["cal_all_none"]["head"] == "No deer visits · 2 other animal visits"
    for v in out.values():   # plain words: no "(the number on the calendar)", no note explaining a mismatch
        assert "calendar)" not in v["head"] and "came together" not in v["note"]
    for v in out.values():   # no ordinals; never a claim that no camera ran
        text = v["title"] + v["head"] + v["note"]
        assert not re.search(r"\d(st|nd|rd|th)\b", text)
        assert "camera was running" not in text.lower() and "no camera" not in text.lower()
    for k in ("guest_nophotos", "guest_nophotos_default", "guest_nophotos_none", "guest_nophotos_alone"):
        assert "photo" not in (out[k]["title"] + out[k]["head"]).lower()


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_day_units_count_like_the_calendar():
    """A clicked day's cards under All are counted the way the "All deer" calendar counts: a buck and a doe that came
    together are one card ("Buck + Doe"), so All equals the heading's total; the Buck and Doe pills (each kind's own
    visits) still count that visit under each kind. A visit with one kind of deer uses that kind's own visit."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    v = lambda s, e, cams, pid: [s, e, 1, cams, pid, 0.8, "model", 40]
    log = {
        # 06:00 a buck and a doe together at cam-a; 09:00 a doe alone; 20:00 a buck at cam-b on another property,
        # while a doe at cam-c is a deer visit of its own (different cameras: not the same visit)
        "deer_all": [v("2026-12-20T06:00:00", "2026-12-20T06:20:00", "cam-a", 1), v("2026-12-20T09:00:00", "2026-12-20T09:05:00", "cam-a", 3),
                     v("2026-12-20T20:00:00", "2026-12-20T20:10:00", "cam-b", 4), v("2026-12-20T20:02:00", "2026-12-20T20:04:00", "cam-c", 6),
                     v("2026-12-21T06:00:00", "2026-12-21T06:01:00", "cam-a", 7)],
        "buck": [v("2026-12-20T06:00:00", "2026-12-20T06:05:00", "cam-a", 1), v("2026-12-20T20:00:00", "2026-12-20T20:10:00", "cam-b", 4)],
        "doe": [v("2026-12-20T06:10:00", "2026-12-20T06:20:00", "cam-a", 2), v("2026-12-20T09:00:00", "2026-12-20T09:05:00", "cam-a", 3),
                v("2026-12-20T20:02:00", "2026-12-20T20:04:00", "cam-c", 6), v("2026-12-21T06:00:00", "2026-12-21T06:01:00", "cam-a", 7)],
        "turkey": [v("2026-12-20T12:00:00", "2026-12-20T12:30:00", "cam-a", 5)],
    }
    groups = ["deer_all", "buck", "doe", "turkey"]
    js = ("globalThis.window = globalThis; require(%s); const P = window.chfPlain, L = %s, G = %s, K = ['buck', 'doe', 'fawn', 'deer'];"
          "const nodeer = Object.fromEntries(Object.entries(L).filter(([g]) => g !== 'deer_all'));"
          "console.log(JSON.stringify({u: P.dayUnits(L, G, K, '2026-12-20').map(([x, g, ks]) => [x[4], g, ks]),"
          " none: P.dayUnits(L, G, K, '2026-12-22'), old: P.dayUnits(nodeer, G.slice(1), K, '2026-12-20').map(([x, g]) => [x[4], g])}));"
          % (json.dumps(str(WEB_DIR / "plain.js")), json.dumps(log), json.dumps(groups)))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["u"] == [[1, "deer_all", ["buck", "doe"]], [3, "doe", ["doe"]], [5, "turkey", None],
                        [4, "buck", ["buck"]], [6, "doe", ["doe"]]]
    # All 5 = the calendar's 4 deer visits + 1 turkey; the pills still say Buck 2, Doe 3 for that day
    deer = [u for u in out["u"] if u[2]]
    assert len(out["u"]) == 5 and len(deer) == 4
    assert sum("buck" in u[2] for u in deer) == 2 and sum("doe" in u[2] for u in deer) == 3
    assert out["none"] == []
    # without an "All deer" list (no deer group at all in older data), each kind's visits on their own
    assert out["old"] == [[1, "buck"], [2, "doe"], [3, "doe"], [5, "turkey"], [4, "buck"], [6, "doe"]]


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_season_log_ranges_helpers():
    """plain.js's ranges (the app's the same): Last 7, 14 and 30 days to today, the whole season from its first day,
    Custom kept inside the season and in order; the span in words; links (?range=…, ?view=calendar, the old
    ?view=recent is Last 14 days, as is anything else); and the day index finding a kind of deer past midnight."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    js = ("globalThis.window = globalThis; require(%s); const R = window.chfPlain.RANGE, P = window.chfPlain;"
          "const q = s => new URLSearchParams(s);"
          "const L = {deer_all: [['2026-11-14T23:50:00', '2026-11-15T00:20:00', 1, 'a', 5, 0.9, 'model']],"
          " buck: [['2026-11-15T00:05:00', '2026-11-15T00:10:00', 1, 'a', 6, 0.9, 'model']]};"
          "const big = {deer_all: [], doe: []}; for (const d of R.lastDays('2026-11-16', 365)) for (let i = 0; i < 15; i++) {"
          " const v = [d + 'T' + String(5 + i).padStart(2, '0') + ':00:00', d + 'T' + String(5 + i).padStart(2, '0') + ':00:00', 1, 'a', 1, 0.9, 'model'];"
          " big.deer_all.push(v); big.doe.push(v.slice()); }"
          "big.deer_all.sort((a, b) => a[0] < b[0] ? -1 : 1); big.doe.sort((a, b) => a[0] < b[0] ? -1 : 1);"
          "const t0 = Date.now(); let n = 0; for (const d of R.daysBetween('2025-11-17', '2026-11-16')) n += P.dayUnits(big, ['deer_all', 'doe'], ['buck', 'doe', 'fawn', 'deer'], d).length;"
          "const ms = Date.now() - t0;"
          "console.log(JSON.stringify({labels: R.RANGES.map(r => r[1]),"
          " s7: R.rangeSpan('7', '2026-11-16', '2026-09-01', '2026-11-16'), s14: R.rangeSpan('14', '2026-11-16', null, null),"
          " s30: R.rangeSpan('30', '2026-11-16', '2026-09-01', '2026-11-16'), season: R.rangeSpan('season', '2026-11-16', '2025-09-01', '2026-11-16'),"
          " ahead: R.rangeSpan('season', '2026-11-16', '2026-09-01', '2026-11-18'),"
          " c1: R.rangeSpan('custom', '2026-11-16', '2026-09-01', '2026-11-16', {from: '2026-10-05', to: '2026-10-01'}),"
          " c2: R.rangeSpan('custom', '2026-11-16', '2026-09-01', '2026-11-16', {from: '2026-01-01', to: '2027-05-01'}),"
          " between: R.daysBetween('2026-12-30', '2027-01-02'), back: R.daysBetween('2026-11-17', '2026-11-16'),"
          " f1: R.fmtSpan('2026-11-03', '2026-11-16', '2026-11-16'), f2: R.fmtSpan('2026-11-16', '2026-11-16', '2026-11-16'),"
          " f3: R.fmtSpan('2025-12-20', '2026-01-02', '2026-01-02'), w: ['7', 'season', 'custom'].map(R.rangeWords),"
          " p0: R.parseView(q('')), p1: R.parseView(q('view=recent')), p2: R.parseView(q('view=calendar')), p3: R.parseView(q('range=30')),"
          " p4: R.parseView(q('range=custom&from=2026-10-01&to=nope')), p5: R.parseView(q('range=9000')),"
          " v1: R.viewQuery('range', '7'), v2: R.viewQuery('calendar', '7'), v3: R.viewQuery('range', 'custom', {from: '2026-10-01', to: '2026-10-05'}),"
          " mid: P.dayUnits(L, ['deer_all', 'buck'], ['buck', 'doe', 'fawn', 'deer'], '2026-11-14').map(([v, g]) => [v[4], g]), n, ms}));"
          % json.dumps(str(WEB_DIR / "plain.js")))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["labels"] == ["Last 7 days", "Last 14 days", "Last 30 days", "Whole season", "Custom"]
    assert out["s7"] == {"from": "2026-11-10", "to": "2026-11-16"} and out["s14"] == {"from": "2026-11-03", "to": "2026-11-16"}
    assert out["s30"] == {"from": "2026-10-18", "to": "2026-11-16"} and out["season"] == {"from": "2025-09-01", "to": "2026-11-16"}
    assert out["ahead"]["to"] == "2026-11-18"                     # a camera clock ahead: the season runs to its photo
    assert out["c1"] == {"from": "2026-10-01", "to": "2026-10-05"} and out["c2"] == {"from": "2026-09-01", "to": "2026-11-16"}
    assert out["between"] == ["2027-01-02", "2027-01-01", "2026-12-31", "2026-12-30"] and out["back"] == []
    assert out["f1"] == "Nov 3 – Nov 16" and out["f2"] == "Nov 16" and out["f3"] == "Dec 20, 2025 – Jan 2, 2026"
    assert out["w"] == ["the last 7 days", "the whole season", "these days"]
    fourteen = {"view": "range", "range": "14", "custom": {}}
    assert out["p0"] == fourteen and out["p1"] == fourteen and out["p5"] == fourteen
    assert out["p2"]["view"] == "calendar" and out["p3"] == {"view": "range", "range": "30", "custom": {}}
    assert out["p4"] == {"view": "range", "range": "custom", "custom": {"from": "2026-10-01"}}
    assert out["v1"] == {"range": "7"} and out["v2"] == {"view": "calendar"}
    assert out["v3"] == {"range": "custom", "from": "2026-10-01", "to": "2026-10-05"}
    assert out["mid"] == [[6, "buck"]]                            # the buck after midnight is still in the 23:50 visit
    # a whole season of busy cameras (365 days, 15 deer visits a day): every day's cards quickly, from the day index
    assert out["n"] == 365 * 15 and out["ms"] < 1500, out["ms"]


def test_season_log_opens_on_last_14_days_with_every_range_a_click_away():
    """The Season log opens on Last 14 days (not remembered: only a link names another view); Last 7 and 30 days, the
    whole season, Custom and Calendar are one click each in one switch; Custom's From and To change the list at once
    (no Apply); the range's cards are newest first by day with See this day, totals in visits, a page at a time with
    the next as the end nears; the cards already shown are kept on a redraw (setKeeping), and the shared view's
    thumbnails aren't fetched again."""
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    js, html, css = (web / "app.js").read_text(), (web / "index.html").read_text(), (web / "app.css").read_text()
    rng = js[js.index("// ------------------------------------------------------------------ season log: a range of days"):js.index("function renderNoMonth")]
    assert 'let logView = "range", logRange = "14", logCustom = {}' in rng
    assert "RANGE.parseView(new URLSearchParams(location.search))" in rng        # a link opens its view
    assert "localStorage" not in rng and "store.set" not in rng                 # nothing remembered
    assert 'chip("calendar", "Calendar")' in rng and "RANGE.RANGES.map" in rng
    assert '$("logfrom").onchange = set("from"); $("logto").onchange = set("to");' in rng   # Custom: no Apply step
    assert "history.replaceState(history.state" in rng                          # the address follows, no new entry
    assert "setKeeping($(\"rangecard\"), h)" in rng and "new IntersectionObserver" in rng
    assert "u.slice().reverse()" in rng and "data-see=" in rng and "See this day" in rng
    assert "No animal visits in " in rng and 'data-view="season">Whole season' in rng and 'data-view="calendar">Open the calendar' in rng
    assert "Photos aren’t shared with this key." in rng
    assert 'if ($("lbday")) $("lbday").onclick' in js and 'seeDay(d, "day", g === logAnimal)' in js   # the viewer's day opens the calendar
    for el in ('id="logview" class="chips logview" role="group" aria-label="Show" hidden', 'id="logcustom"', 'type="date" id="logfrom"',
               'type="date" id="logto"', 'class="logwrap" id="logwrap"', 'class="card" id="rangecard" hidden'):
        assert el in html, el
    assert "It opens on the last 14 days" in html
    assert ".logview .chip{font-size:14px;padding:7px 14px;min-height:36px}" in css
    # the shared view: a thumbnail already fetched comes back at once, and is dropped with the rest when the cameras change
    assert "GSEEN.set(src, u)" in js and "GUEST && GSEEN.has(src)" in js and "GQ.length = 0; GSEEN.clear();" in js


def test_month_calendar_helpers():
    """The Season log shows one month at a time: Monday-first weeks, the months the selectors offer (first photo's
    month to this month; later ones can't be picked), the year boundary, and the day the panel opens on."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    js = r"""globalThis.window = globalThis; require(%s); const C = window.chfPlain.CAL, out = {};
    out.dec = C.monthWeeks(C.monthOf("2026-12-01"));
    out.feb = C.monthWeeks(C.monthOf("2027-02-01")).length;
    out.range = C.calRange("2025-11-03", "2026-12-20", "2026-12-24");
    out.ahead = C.calRange("2026-10-01", "2027-02-02", "2026-12-24");
    out.names = [C.monthName(C.monthOf("2026-01-15") - 1), C.monthName(C.monthOf("2025-12-31") + 1)];
    const ph = new Set(["2026-12-03", "2026-12-20", "2026-12-24", "2026-12-26", "2026-11-05"]);
    const cov = new Set(["2026-12-21", "2026-10-02"]);
    out.today = C.startDay(C.monthOf("2026-12-01"), "2026-12-24", ph, cov);
    out.notToday = C.startDay(C.monthOf("2026-12-01"), "2026-12-24", new Set(["2026-12-03", "2026-12-20"]), cov);
    out.past = C.startDay(C.monthOf("2026-11-01"), "2026-12-24", ph, cov);
    out.covOnly = C.startDay(C.monthOf("2026-10-01"), "2026-12-24", ph, cov);
    out.empty = C.startDay(C.monthOf("2026-03-01"), "2026-12-24", ph, cov);
    console.log(JSON.stringify(out));""" % json.dumps(str(WEB_DIR / "plain.js"))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["dec"][0] == [None, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05", "2026-12-06"]
    assert out["dec"][-1] == ["2026-12-28", "2026-12-29", "2026-12-30", "2026-12-31", None, None, None]
    assert all(len(w) == 7 for w in out["dec"]) and len(out["dec"]) == 5
    assert out["feb"] == 4                                      # Feb 2027 starts on a Monday: four whole weeks
    assert out["range"] == {"min": 2025 * 12 + 10, "max": 2026 * 12 + 11}
    assert out["ahead"]["max"] == 2027 * 12 + 1                 # a photo dated ahead (a camera clock) stays reachable
    assert out["names"] == ["December 2025", "January 2026"]
    assert out["today"] == {"day": "2026-12-24", "auto": "today"}
    assert out["notToday"] == {"day": "2026-12-20", "auto": "latest"}
    assert out["past"] == {"day": "2026-11-05", "auto": "latest"}
    assert out["covOnly"] == {"day": "2026-10-02", "auto": ""}
    assert out["empty"] == {"day": None, "auto": ""}


def test_month_calendar_controls_and_rules():
    """The calendar's month and year pickers, ‹ ›, the way back to this month (no camera picker of its own: the page's
    one "Cameras:" picker at the top rules it, F6), keyboard access, and no claim that a camera wasn't running."""
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    js, html = (web / "app.js").read_text(), (web / "index.html").read_text()
    log = js[js.index("function renderLog"):js.index("function renderNoMonth")]
    for piece in ('id="calmonth" aria-label="Month"', 'id="calyear" aria-label="Year"', 'aria-label="Previous month"',
                  'aria-label="Next month"', "Back to this month", '<span class="calnow">This month</span>',
                  'role="grid"', 'role="gridcell"', "aria-selected", "ArrowLeft", "PageUp",
                  "\"Season log: \" + what + \" by day\"", "Gray = no photos those days"):
        assert piece in log, piece
    assert "C.calRange(S.first, S.last, tIso)" in log and "out, k === m)" in log   # months outside the range are disabled
    assert '$("selpick").onchange = e => selChange(e.target.value);' in js        # one camera choice for the whole page
    assert "if (v[4] != null) ph[d]" in js            # the photo mark counts only photos the viewer may open
    assert "No photos found in" in js and "data-go=" in js   # an empty month offers the nearest months with photos
    for text in (js, html):
        assert "no camera running" not in text.lower() and "No camera was running" not in text
    assert "Gray = no\n  photos for 3 days or more around that day" in html


def test_day_formatter_has_no_ordinals_and_reads_the_server_day():
    js = (Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp" / "app.js").read_text()
    # the server's wall-clock values held as UTC millis, read back with getUTC*: the browser's zone never moves a day
    assert 'const fmtDay = t => { const d = new Date(t); return MON[dow(t)] + " " + MO[d.getUTCMonth()] + " " + d.getUTCDate(); };' in js


def test_share_keys_card_is_one_list_with_copy_and_remake(client):
    """Share keys: one row per key (aria-expanded, one open), + Share with a buddy with an inline name message and
    one Make a key to send button, the new key shown once in its row with a Copy button and the plain notice, Save only after a
    change, and Make a new key / Revoke / Restore / Delete behind a confirm. The key is only ever on screen."""
    app, plain = client.get("/static/app.js").text, client.get("/static/plain.js").text
    i = app.index("let SK = null")
    share = app[i:app.index("async function loadServer")]
    assert 'aria-expanded="\' + open' in share and 'aria-controls="skb' in share and 'role="region"' in share
    assert "SK_OPEN = SK_OPEN === id ? null : id" in share                     # one row open at a time
    assert ">+ Share with a buddy</button>" in share and ">Make a key to send</button>" in share and "Create key" not in share
    assert 'aria-describedby="sknameerr"' in share and "Type your buddy’s name" in share and "Buddy’s name" in share
    assert '"Key made for " + k.label' in share and '"New key made for "' in share
    assert "for safety the server keeps only a scrambled copy, so it can’t show it again" in share
    assert 'chfPlain.copyButton($("copykey"), () => SK_FRESH.token' in share
    assert 'chfPlain.copyButton($("copyshare")' in share
    assert "save.disabled = skState(f) === start" in share and 'ok: "Share key saved"' in share
    for path in ('"/revoke"', '"/restore"', '"/rotate"'):
        assert path in share
    assert share.count("=> act(\"") == 4 and "if (!confirm(q)) return;" in share   # revoke, restore, delete, remake ask first
    assert "ACT_NOTICE" in app and "shareFields(null, SK.scopes)" in share and "shareFields(k, SK.scopes)" in share
    # the key never goes to a URL, storage or the console
    assert not re.search(r"(localStorage|sessionStorage|console\.\w+|location)[^\n]*(token|SK_FRESH)", share)
    assert "Copied ✓" in plain and 'setAttribute("aria-live", "polite")' in plain


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_lat_lon_paste_parser():
    """A "lat, lon" pasted from a map app fills both boxes (latlon.js). Made-up coordinates only."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    ok = {
        "33.30, -108.45": (33.3, -108.45), "33.30,-108.45": (33.3, -108.45), "33.30 -108.45": (33.3, -108.45),
        "(33.30, -108.45)": (33.3, -108.45), "  33.30 ,\t-108.45\n": (33.3, -108.45),
        "33.30, \u2212108.45": (33.3, -108.45), "\u221233.30, 108.45": (-33.3, 108.45), "+33.3, -108.45": (33.3, -108.45),
        "https://www.google.com/maps/@33.3012,-108.4521,15z": (33.3012, -108.4521),
        "https://www.google.com/maps/@33.3,-108.45": (33.3, -108.45),
        "https://maps.google.com/?q=33.30,-108.45": (33.3, -108.45),
        "https://www.google.com/maps/search/?api=1&query=33.30%2C-108.45": (33.3, -108.45),
        "https://www.google.com/maps/place/33.30,-108.45/@33.2,-108.4,17z": (33.3, -108.45),
        "https://www.google.com/maps/place/33%C2%B018'00.0%22N+108%C2%B027'00.0%22W/@33.2,-108.4,17z/data=x": (33.3, -108.45),
        "geo:33.30,-108.45": (33.3, -108.45), "geo:33.30,-108.45;u=35": (33.3, -108.45),
        "33.3° N, 108.45° W": (33.3, -108.45), "N 33.3, W 108.45": (33.3, -108.45), "N33.3 W108.45": (33.3, -108.45),
        "33.3N 108.45W": (33.3, -108.45), "33.3 S 108.45 E": (-33.3, 108.45), "W 108.45, N 33.3": (33.3, -108.45),
        "33°18'00.0\"N 108°27'00.0\"W": (33.3, -108.45), "33°18\u203200.0\u2033N 108°27\u203200.0\u2033W": (33.3, -108.45),
        "33°18.5'N, 108°27.25'W": (33.308333, -108.454167), "90.0, 180.0": (90, 180),
    }
    bad = {"-108.45, 33.30": "swapped", "95.5, 200.1": "Out of range", "33.3, 108.45 N": "letters",
           "-91.0, -181.0": "Out of range"}
    normal = ["33.3", "-108.45", "", "hello", "33.3, abc", "33,30", "90, 180", "1,2,3", "-33.3 S, 108 W",
              "33.5°10' N, 108 W", "33°61'N 108°W", "https://example.com/", "33.3.3 108"]
    keys = list(ok) + list(bad) + normal
    js = "globalThis.window = globalThis; require(%s); console.log(JSON.stringify(%s.map(s => window.chfLatLon.parse(s))));" % (
        json.dumps(str(WEB_DIR / "latlon.js")), json.dumps(keys))
    got = dict(zip(keys, json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)))
    for s, (lat, lon) in ok.items():
        assert got[s] == {"lat": lat, "lon": lon}, s
    for s, word in bad.items():
        assert "lat" not in got[s] and word in got[s]["error"], s
    for s in normal:
        assert got[s] is None, s


def test_every_lat_lon_pair_takes_a_pasted_pair(client):
    """Cameras, properties (and New property), Server settings and the setup wizard mark their boxes for the one
    shared paste helper and show its tip; latlon.js loads before the scripts that use it."""
    page = client.get("/").text
    assert page.index("static/latlon.js") < page.index("static/setup.js") < page.index("static/app.js")
    app, setup = client.get("/static/app.js").text, client.get("/static/setup.js").text
    assert len(re.findall(r'name="lat" data-ll="lat"', app)) == 2 and len(re.findall(r'name="lon" data-ll="lon"', app)) == 2
    assert len(re.findall(r'name="l(?:at|on)"', app)) == 4              # cameras and properties; no unmarked box
    assert "'<input type=\"number\" name=\"' + k + '\" data-ll=\"' + k + '\"" in app   # Server settings (llBox)
    assert app.count("window.chfLatLon.hint()") == 4 and setup.count("window.chfLatLon.hint()") == 1
    assert 'id="slat" data-ll="lat"' in setup and 'id="slon" data-ll="lon"' in setup
    lj = client.get("/static/latlon.js").text
    assert 'addEventListener("paste"' in lj and "Tip: paste “lat, lon” from Google Maps into either box." in lj


def test_animal_picker_starts_at_all_deer_on_every_load(client):
    """The last pick isn't remembered across loads (the user saw "Deer (sex unknown)" come back): All deer first."""
    app = client.get("/static/app.js").text
    assert 'let animal = "deer_all",' in app and 'store.set("animal"' not in app and 'store.get("animal")' not in app


def test_every_chart_names_both_axes_and_the_week_legend_is_split(client):
    """Week grid, day strip and Patterns time of day: an axis title for rows and columns (or Y and X),
    with tooltips; the week legend keeps the feeder note and the color scale apart. (The season calendar's weekday
    row is its own title: F8 dropped its axis row and week column.)"""
    app = client.get("/static/app.js").text
    for call in ('axisRow("Day", "Hour of day", 24, 2)',
                 "Visits in each hour of the day ↓ · Hour of day →", '["Animal", "Hour of day", "in that hour"]'):
        assert call in app, call
    # how often, in visits a day (QA round 2, U2), in words in each square's tooltip
    assert 'P.perDay(Math.max(v, 0)) + " " + axes[2]' in app
    i = app.index('morph($("weeklegend"), (DROPS')
    leg = app[i:app.index("\n}\n", i)]
    assert leg.count('class="lrow"') == 2 and "Red</b> = best time to sit." in leg and "cold" not in leg


def test_a_buck_visit_with_one_sure_photo_is_in_the_gallery():
    # a visit of two photos: the first scores higher (a 70% buck, detector 0.99) but only the second (80%, detector
    # 0.80) is sure enough for the Buck visits gallery. The visit's best photo is the sure one, so the gallery
    # shows the visit; before, it picked the 70% one and the gallery left the visit out.
    from chforecast import web
    row = lambda pid, minute, conf, det, src="model": {
        "photo_id": pid, "ts": f"2026-12-18T07:{minute:02d}:00", "camera": "cam1", "label": "buck", "count": 1,
        "confidence": conf, "score": conf * det, "id_source": src, "temp_f": 30}
    gap = timedelta(minutes=10)
    [v] = web.group_log([row(1, 0, 0.70, 0.99), row(2, 3, 0.80, 0.80)], ("buck",), gap)
    assert v[4] == 2 and v[5] == 0.8 and v[5] >= web.GALLERY_MIN_PROB
    # otherwise the highest score still wins, and a photo checked by eye beats any model guess
    [v] = web.group_log([row(1, 0, 0.90, 0.99), row(2, 3, 0.95, 0.80)], ("buck",), gap)
    assert v[4] == 1
    [v] = web.group_log([row(1, 0, 0.60, 0.99), row(2, 3, 0.70, 0.80)], ("buck",), gap)
    assert v[4] == 1
    [v] = web.group_log([row(1, 0, 0.95, 0.99), row(2, 3, 0.30, 0.50, "user")], ("buck",), gap)
    assert v[4] == 2
    # the galleries filter on the same number
    js = (Path(web.__file__).parent / "webapp" / "app.js").read_text()
    assert js.count(f", {web.GALLERY_MIN_PROB}, ") == 2 and 'gallery("buck", "Buck visits", 0.75, 28)' in js


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_wrong_animal_only_on_cards_with_a_photo():
    """RS4: a season-log card with no photo (the visit as text) gives the owner nothing to judge the animal from, so
    it gets no "Wrong animal?"; a card with a photo keeps it, and a share key's view never has it."""
    import json
    import subprocess
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    js = (web / "app.js").read_text()
    src = js[js.index("const FIXV = {}"):js.index("// \"Wrong animal?\" on a card: the picker under it")]
    stubs = ("const esc = s => String(s); const checked = s => s === 'checked'; const sureText = (p, w) => 'Probably ' + w;"
             " const nounOf = g => g; const full = id => '/p/' + id; const thumb = id => '/t/' + id;"
             " const frameHtml = s => '<img src=\"' + s + '\">';")
    run = ("let GUEST = false;" + stubs + src + "; const list = [];"
           " const v = (photo) => ['2026-11-20T07:10:00', '2026-11-20T07:20:00', 2, 'cam-a', photo, 0.7, 'model'];"
           " const out = [shotHtml(v(null), 'text', list, 'doe'), shotHtml(v(7), 'pic', list, 'doe')];"
           " GUEST = true; out.push(shotHtml(v(8), 'guest', list, 'doe'));"
           " console.log(JSON.stringify(out));")
    text, pic, guest = json.loads(subprocess.run(["node", "-e", run], capture_output=True, text=True, check=True).stdout)
    assert "nophoto" in text and "Wrong animal?" not in text and "fixbtn" not in text
    assert 'data-fixkey="' in text                     # still a box, so a saved fix's Undo note can come back to it
    assert 'data-pid="7"' in pic and "Wrong animal?" in pic and 'class="btn fixbtn"' in pic and pic.index("</a>") < pic.index("fixbtn")
    assert 'data-pid="8"' in guest and "Wrong animal?" not in guest


def test_season_calendar_has_few_marks_and_plain_words():
    """F8, F28, F29: the season calendar shows a color, a count and a small "people" tag only (no camera mark, no week
    column, no today or day-shown keys), the key says what red and gray mean in one line, the empty month doesn't
    blame the cameras, and the summary says "deer visits on N of the M days a camera was on"."""
    web = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
    js, html, css = (web / "app.js").read_text(), (web / "index.html").read_text(), (web / "app.css").read_text()
    log = js[js.index("function renderLog"):js.index("function renderNoMonth")]
    empty = js[js.index("function renderNoMonth"):js.index("function shotHtml")]
    for gone in ("CAMSVG", "has photos", "wavg", "Week ↓", "Day of the week", "camera days", "people at the camera",
                 "● ", "pmark", "blue = few", "selkey", "dnow", "today</span>", "day shown"):
        assert gone not in log, gone
    for word in ("Visits that day (red = busiest):", " = someone was at the camera", "Gray = no photos those days",
                 'a camera was on in <b>"', " = camera on, no ", "someone was at the camera\""):
        assert word in log, word
    assert '<span class="ptag">people</span>' in js and "table.cal .ptag" in css and "youtag" not in js + css + html and "pmark" not in css + html
    assert "may have been off" not in empty + html and "No photos came in this month, or they haven’t been added to the server yet." in empty
    assert "none came in, or they haven’t been added yet" in html and "may have been off" not in html
    assert " camera days" not in js[js.index("function renderGalleries"):js.index("function renderGalleries") + 1500]
    assert "When each animal shows up most, by hour. Bold = its best hour." in js


def test_share_key_for_one_property_names_it_in_the_header():
    """F29: a share key limited to one property says the property in the header, not "All cameras"."""
    js = (Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp" / "app.js").read_text()
    sel = js[js.index("function selLabel"):js.index("function selOptions")]
    assert "GUEST && GUEST.me.properties" in sel and "lim.length === 1 ? propName(lim[0])" in sel


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_animal_nouns_say_deer_not_all_deer():
    """A card with a buck and a doe in one visit is the "All deer" group: its badge and count say "Probably deer" and
    "2 deer at once" (as the CheapHunter app does), never "all deer"."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    js = ("globalThis.window = globalThis; require(%s); const P = window.chfPlain;"
          "console.log(JSON.stringify(['All deer', 'Any deer', 'Bird (other)', 'Doe', 'Feral hog', 'Fox', 'Turkey']"
          ".map(n => [P.animalNoun(n), P.animalNouns(P.animalNoun(n))])));" % json.dumps(str(WEB_DIR / "plain.js")))
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [["deer", "deer"], ["deer", "deer"], ["bird", "birds"], ["doe", "does"], ["feral hog", "feral hogs"],
                   ["fox", "foxes"], ["turkey", "turkeys"]]
    app = (WEB_DIR / "app.js").read_text()
    assert "const nounOf = g => chfPlain.animalNoun(nameOf(g));" in app


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="needs node")
def test_season_log_counts_one_animal_from_the_visits_it_has():
    """The calendar's numbers for the animal picked come from the visits already in the answer (no new server field, so
    an older server or a share key without photos works the same), a buck and a doe together are one under All, and
    junk or missing lists count nothing."""
    import json
    import subprocess
    from chforecast.web import WEB_DIR
    app = (WEB_DIR / "app.js").read_text()
    fns = app[app.index("function logCounts(g)"):app.index("function fitChips(root)")]
    js = ("globalThis.window = globalThis; require(%s); const chfPlain = window.chfPlain, DEER_KINDS = ['buck', 'doe', 'fawn', 'deer'];"
          "const esc = s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;'), nameOf = g => S.names[g] || g; let logAnimal = 'all', logAnimalName = '', chipsOpen = false, S;"
          "const dayUnits = d => chfPlain.dayUnits(S.log, S.groups, DEER_KINDS, d);" % json.dumps(str(WEB_DIR / "plain.js"))
          + fns + """
const v = (d, id) => [d + "T06:00:00", d + "T06:05:00", 1, "cam-a", id, 0.9, "model", 40], out = {};
S = {groups: ["deer_all", "doe", "buck", "gone"], names: {doe: "Doe", buck: "Buck", x: "<b>Hog"},
  log: {deer_all: [v("2026-12-01", 1), v("2026-12-02", null)], doe: [v("2026-12-01", 1), v("2026-12-02", null)], buck: [v("2026-12-01", 1)]}};
for (const g of ["all", "doe", "buck", "gone"]) out[g] = logCounts(g);
out.proto = logCounts("__proto__");
out.word = [logWord()];
logAnimal = "x"; logAnimalName = "<b>Hog"; out.chips = animalChips({doe: 2, buck: 1}, 2, "December 2026"); out.word.push(logWord());
logAnimalName = "Deer (sex unknown)"; out.word.push(logWord());
S = {groups: [], names: {}, log: {}}; out.empty = logCounts("all");
out.fit = [chfPlain.chipsThatFit([0, 0], 0, 8, 2, 0, 0), chfPlain.chipsThatFit(Array(9).fill(90), 288, 8, 2, 90, 8), chfPlain.chipsThatFit([], 288, 8, 2, 90, 0)];
console.log(JSON.stringify(out));""")
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    both = {"2026-12-01": 1, "2026-12-02": 1}
    assert out["all"] == out["doe"] == {"n": both, "ph": {"2026-12-01": 1}}
    assert out["buck"]["n"] == {"2026-12-01": 1}
    assert out["gone"] == out["proto"] == out["empty"] == {"n": {}, "ph": {}}
    assert out["word"][0] == "animal" and out["word"][2] == "unknown-sex deer"
    chips = out["chips"]
    assert chips.index(">All 2<") < chips.index(">Doe 2<") < chips.index(">Buck 1<") < chips.index('aria-pressed="true">&lt;b>Hog 0<')
    assert "Animals spotted in December 2026" in chips
    assert out["fit"] == [[0, 1], [0, 1, 2, 3, 8], []]
