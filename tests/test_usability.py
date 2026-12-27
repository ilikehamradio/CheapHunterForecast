"""Usability fixes from the first-time-hunter review: plain words, fewer dead ends, buttons instead of directions.

Most checks read the web app's scripts. A few small pure functions are pulled out of app.js and run in node."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
APP = (WEB / "app.js").read_text()
SETUP = (WEB / "setup.js").read_text()
HTML = (WEB / "index.html").read_text()
CSS = (WEB / "app.css").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def one_liner(name: str, src: str = APP) -> str:
    """The source of a one-line `const name = ...;` arrow function."""
    m = re.search(r"^const " + re.escape(name) + r" = .*;$", src, re.M)
    assert m, name
    return m.group(0)


def run_node(defs: str, expr: str):
    out = subprocess.run(["node", "-e", defs + "\nconsole.log(JSON.stringify(" + expr + "));"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


# ------------------------------------------------------------------ the storage chooser
@needs_node
def test_storage_chooser_stays_closed_while_the_source_works():
    f = one_liner("sourceWorks")
    ok = {"storages": [{"enabled": True, "state": "ok", "photos": 1682}]}
    cases = {
        "working": ok,
        "no_photos": {"storages": [{"enabled": True, "state": "ok", "photos": 0}]},
        "down": {"storages": [{"enabled": True, "state": "down", "photos": 5}]},
        "stopped": {"storages": [{"enabled": False, "state": "stopped", "photos": 5}]},
        "problem": {**ok, "source_problem": {"message": "x"}},
        "nothing": {},
    }
    got = run_node(f, "Object.fromEntries(Object.entries(%s).map(([k, v]) => [k, sourceWorks(v)]))" % json.dumps(cases))
    assert got == {"working": True, "no_photos": False, "down": False, "stopped": False, "problem": False,
                   "nothing": False}
    assert "!sourceWorks(SRC)) chooser();" in APP


# ------------------------------------------------------------------ contrast and labels
def _lum(h: str) -> float:
    def f(v):
        v /= 255
        return v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4
    r, g, b = (int(h[i:i + 2], 16) for i in (1, 3, 5))
    return .2126 * f(r) + .7152 * f(g) + .0722 * f(b)


def test_primary_buttons_meet_aa_contrast():
    """White text on the primary button: at least 4.5:1 (WCAG AA for normal-size text)."""
    color = re.search(r"--btn-primary:(#[0-9a-f]{6})", CSS).group(1)
    assert 1.05 / (_lum(color) + .05) >= 4.5
    assert "button.btn.primary{background:var(--btn-primary);color:#fff" in CSS
    assert ".chg{" in CSS and "background:var(--btn-primary);color:#fff;margin-left" in CSS
    assert ".linkbtn{background:none;border:0;padding:2px 0;color:var(--link)" in CSS


def test_settings_fields_get_their_rows_name():
    assert "function labelFields(root)" in APP and 'watchLabels($("setgrid"))' in APP
    assert 'name="ts" required aria-label="Date and time"' in APP


# ------------------------------------------------------------------ time zones
@needs_node
def test_time_zone_lists_start_with_the_us_zones_by_their_usual_names():
    defs = "globalThis.window = globalThis; require(%s); const esc = s => String(s);" % json.dumps(str(WEB / "plain.js"))
    zones = ["Africa/Abidjan", "America/Chicago", "America/Denver", "America/New_York", "Europe/Berlin", "Pacific/Honolulu"]
    us = run_node(defs, "window.chfPlain.zoneOptions(%s, 'America/Denver', esc)" % json.dumps(zones))
    assert us.index('label="United States"') < us.index("Eastern (New York)") < us.index('label="All time zones"')
    assert us.count(" selected") == 1 and '"America/Denver" selected>Mountain (Denver)' in us
    other = run_node(defs, "window.chfPlain.zoneOptions(%s, 'Europe/Berlin', esc)" % json.dumps(zones))
    assert other.count(" selected") == 1 and '"Europe/Berlin" selected>Europe/Berlin' in other
    assert "window.chfPlain.zoneOptions(" in APP and "window.chfPlain.zoneOptions(zones, keep, esc)" in SETUP


def test_week_grid_says_tap_on_touch_screens_and_shows_the_tapped_square():
    assert "Hover a square" not in APP
    # a touch screen taps a day (its row; the squares are too small for a finger), a mouse clicks a square
    assert '(TOUCH() ? "Tap a day to see its hours." : "Click a square for details.")' in APP and 'matchMedia("(hover: none)")' in APP
    # the clicked square's words open in a bubble beside it (F1), not in a gray line under the grid
    assert 'td.onclick = TOUCH() ? null : () => {' in APP and "open(i);" in APP and "weektip" not in APP
    assert "c0.offsetLeft - th.offsetWidth" in APP   # starts at the first daylight hour when it scrolls (F2)


def test_deleting_a_logged_visit_goes_at_once():
    # QA round 2 (S2): a simple, repeatable edit asks nothing; test_qa2_decisions has the rest
    i = APP.index('$("refills").querySelectorAll("[data-del]")')
    assert "confirm(" not in APP[i:i + 700]


# ------------------------------------------------------------------ pairing on the same phone
@needs_node
def test_admin_pairing_text_holds_what_the_qr_code_holds():
    defs = "globalThis.window = globalThis; require(%s);" % json.dumps(str(WEB / "plain.js"))
    p = {"v": 1, "kind": "cheaphunter-forecast", "url": "https://forecast.example.com", "token": "made-up-token",
         "role": "admin", "svg": "<svg/>", "warning": None, "rotate_blocked": None}
    text = run_node(defs, "window.chfPlain.pairingText(%s)" % json.dumps(p))
    assert "tap Forecast (if it's connected to a server already, tap Server at the top right or in the ☰ menu there), then Someone sent me a key" in text
    assert "never send it to anyone" in text
    data = json.loads(text[text.index("{"):])
    assert data == {"v": 1, "kind": "cheaphunter-forecast", "url": "https://forecast.example.com",
                    "token": "made-up-token", "role": "admin"}
    # the app reads a pasted message from its first "{" when it names the kind (CheapHunter's parsePairing)
    assert text.index("{") > 0 and '"cheaphunter-forecast"' in text
    assert run_node(defs, "window.chfPlain.pairingText({url: 'x', token: 't'})") is None   # no QR code, no text
    assert 'id="copypair"' in APP and 'id="scopypair"' in SETUP


@needs_node
def test_localhost_address_message_is_plain_and_keeps_the_suggestion():
    from chforecast import pairing
    defs = "globalThis.window = globalThis; require(%s);" % json.dumps(str(WEB / "plain.js"))
    raw = pairing.WARN_LOOPBACK.format(host="localhost") + ", like http://10.0.0.7:8080."
    m = run_node(defs, "window.chfPlain.urlMessage(%s)" % json.dumps(raw))
    assert m["bad"] and m["text"].startswith("Your phone can’t reach this address: localhost only works")
    assert m["text"].endswith("Try http://10.0.0.7:8080.") and "PUBLIC_URL" not in m["text"]


# ------------------------------------------------------------------ sign-in help and "access key"
def test_sign_in_asks_who_you_are_in_plain_words():
    # F19: two big choices, one box, Lost your key? and Help as links; the Portainer steps live in the how-to
    login = HTML[HTML.index('<main id="login"'):HTML.index('<div id="app"')]
    assert "token" not in re.sub(r'(href|id|name|autocomplete)="[^"]*"', "", login).lower()
    assert login.index("<b>This is my server</b><small>Paste the key you saved at setup, or type a pairing code.</small>") \
        < login.index("<b>A friend shared this with me</b><small>Paste the key your friend sent you.</small>") \
        < login.index('placeholder="Paste your key here"') < login.index(">Sign in</button>") < login.index(">Lost your key?</a>")
    assert 'value="owner" checked' in login and 'href="howto#find-a-lost-admin-token"' in login
    assert "Portainer" not in login and "docker compose" not in login
    assert "Portainer" in (ROOT / "docs/howto/find-a-lost-admin-token.md").read_text()
    assert 'aria-label="Paste your key here"' in HTML and "Admin access key or share key" not in HTML
    assert '$("loginowner").hidden = friend; $("loginfriend").hidden = !friend;' in APP


def test_owner_sign_out_is_in_the_header():
    # F43: the same Sign out as the shared view's; Settings → Status keeps its own. QA round 2: one click, no confirm
    assert '<div class="hout"><button class="btn" type="button" id="hout">Sign out</button></div>' in APP
    assert '$("hout").onclick = () => signOutOwner($("hout"));' in APP and "Sign out of this browser?" not in APP
    assert '$("logout").onclick = () => signOutOwner($("logout"));' in APP


def test_shared_view_has_one_short_notice_with_the_full_text_behind_more():
    # F20: the state-law reminder in the short box, always shown; the notices word for word behind More
    src = (WEB / "guest.js").read_text()
    body = src[src.index("function banners(me) {"):src.index("\n}\n", src.index("function banners(me) {")) + 3]
    out = run_node("const esc = s => String(s); const ACTIVITY_NOTICE = 'ACT'; const PHOTOS_NOTICE = 'PHOTOS';\n" + body,
                   "[banners({scopes: ['forecast']}), banners({scopes: ['forecast', 'activity', 'photos']})]")
    for h in out:
        short = h[:h.index('<div class="gfull"')]
        assert "<b>Shared with you · read-only.</b> Follow your state’s hunting and trail-camera laws" in short
        assert '<div class="gfull" id="gfull" hidden>' in h and "not legal advice" in h and h.count('class="banner') == 1
    assert "don’t pass these photos on." in out[1][:out[1].index("gfull")] and "photos on" not in out[0]
    assert '<p id="gactnote">ACT</p>' in out[1] and 'id="gphotonote"><b>Shared photos.</b> PHOTOS' in out[1]
    assert "gphotonote" not in out[0] and "never photos" in out[0]


def test_the_owner_never_reads_token_on_screen():
    """User-facing words say "access key"; code names (p.token, API_TOKEN) stay."""
    for name in ("app.js", "setup.js", "backup.js", "guest.js", "plain.js"):
        src = (WEB / name).read_text()
        lines = [ln for ln in src.splitlines() if not ln.lstrip().startswith("//")]
        for ln in lines:
            for s in re.findall(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'', ln):
                if " " in s and "<" not in s[:1]:
                    assert not re.search(r"\b(admin token|new token|the token|wrong token)\b", s, re.I), (name, s)
    assert "Wrong access key." in APP and ">New access key</button>" in APP


def test_steps_in_the_app_use_the_apps_names():
    """The app calls it Forecast (on the map's toolbar), not Settings → Trail-cam forecast; the share and pairing
    messages say the same as the app's own share message."""
    docs = "".join(p.read_text() for p in (ROOT / "docs" / "howto").glob("*.md"))
    for src in (APP, SETUP, (WEB / "plain.js").read_text(), docs, (ROOT / "src/chforecast/cli.py").read_text()):
        assert "Trail-cam forecast →" not in src and "then Trail-cam forecast" not in src and "Hunt Wx" not in src
    for src in (APP, (WEB / "plain.js").read_text()):
        assert "tap Server at the top right or in the ☰ menu there), then Someone sent me a key" in src
    # the app's own words (its "How do you want to connect?"): no gear, no "Or paste the key someone sent you"
    for src in (APP, SETUP, (WEB / "plain.js").read_text()):
        assert "Or paste the key someone sent you" not in src and "then the gear" not in src and "tap the gear" not in src


# ------------------------------------------------------------------ the first-upload notice
def test_first_upload_notice_is_short_for_the_servers_own_disk():
    from chforecast import uploads
    lib = uploads.warning_for("the photo library on this server's own disk", "library")
    assert lib["short"]["title"] == "Photos are saved on this server"
    assert "the photo library on this server's own disk" in lib["short"]["points"][0]
    assert not any("login" in p for p in lib["short"]["points"])
    # the full text and the same checkbox come with it (folded under Details in the page)
    assert lib["points"] == uploads.warning_for("the photo library on this server's own disk")["points"]
    assert lib["accept"] == uploads.WRITE_WARNING["accept"] and lib["version"] == uploads.WRITE_WARNING_VERSION
    remote = uploads.warning_for("the share nas:trailcams", "remote")
    assert "short" not in remote and any("never your main account" in p for p in remote["points"])
    js = (WEB / "upload.js").read_text()
    assert '<details class="wrfull"><summary>Details</summary>' in js and "w.short ? w.short.title : w.title" in js


# ------------------------------------------------------------------ setup: the photos step
def test_setup_photos_step_offers_the_easy_ways_before_docker():
    i = SETUP.index("async function stepPhotos")
    step = SETUP[i:SETUP.index("\n}\n", i)]
    for words in ("Upload them from this computer or phone", "Put the cameras’ SD cards into the server",
                  "Copy them over your home network", "They’re on a NAS or in the cloud"):
        assert words in step
    # the Docker folder is the last, folded way, with no compose file named in the open
    assert step.index("They’re on a NAS") < step.index("<details") < step.index("volumes:")
    assert "docker-compose.yml" not in step
    # the choice decides where Open my forecast lands; #upload opens the upload dialog
    assert 'AFTER_HASH = {upload: "#upload", sd: "#settings/here", sftp: "#settings/here", source: "#settings/photos"}' in SETUP
    assert 'location.hash === "#upload" && $("upopen")' in APP and 'id === "here" && $("sethere")' in APP


# ------------------------------------------------------------------ next steps: banners and empty states
def test_banners_end_in_a_button_to_the_fix_instead_of_directions():
    i = APP.index("function renderBanners()")
    rb = APP[i:APP.index("\nfunction renderReport", i)]
    assert "Press Download models in Settings" not in rb and '["Download models", "#settings/advanced"]' in rb
    assert rb.count('["Open Photo source", "#settings/photos"]') >= 3 and '["Set the location", "#settings/location"]' in rb
    assert 'class="btn bannerbtn" href="' in rb
    assert "a.btn.primary{background:var(--btn-primary);color:#fff" in CSS


def test_a_new_server_says_what_to_do_next_and_how_long_a_forecast_takes():
    assert "usually 2 to 4 weeks of photos" in one_liner("FORECAST_NEEDS")
    assert "function startCard()" in APP and "Getting started" in APP and "const start = startCard();" in APP
    assert "No forecast for animal" not in APP and '"No forecast for " + esc(nameOf(animal).toLowerCase().replace' not in APP
    assert "No forecast yet: it needs photos first. " in APP
    # photos are in but not checked yet: "needs photos" would contradict the ticked step above it (not for a picked
    # camera with none: the other cameras' photos may be fine)
    assert 'photosWait() && !picked() ? "No forecast yet: your photos haven’t been checked for animals yet. "' in APP
    # and without a forecast, no words about odds, ratings or night hours
    assert 'if (!m) { $("weeklead").textContent = FACTS_LEAD; $("night").closest("label").hidden = true; }' in APP
    assert "data-upload" in one_liner("nextButtons") and 'e.target.closest("[data-upload]")' in APP


# ------------------------------------------------------------------ Settings: one section at a time
def test_settings_shows_one_section_at_a_time_with_every_name_in_view():
    assert "function showSection(id)" in APP and 'x.classList.toggle("cur", x.dataset.sec === id)' in APP
    assert "#setgrid:not(.allsec) .setmain>.setsec:not(.cur){display:none}" in CSS
    # a phone wraps the section list instead of a sideways strip that hides Advanced and Help
    assert "#setgrid:not(.allsec) .setnav{flex-wrap:wrap;overflow-x:visible;position:static}" in CSS
    # revealing a card elsewhere (a banner's button, Folders & cameras' Add a storage) switches to its section
    i = APP.index("function revealSetting(el, smooth)")
    assert "showSection(sec.dataset.sec)" in APP[i:i + 400]
    # the screenshot and layout tools still see every card on one page; layout.cjs checks the one-section view
    tools = ROOT / "tools" / "screenshots"
    assert 'localStorage.setItem("chf-allsec", "1")' in (tools / "allsec.cjs").read_text()
    for name in ("layout.cjs", "shoot.cjs", "setup.cjs", "storage.cjs", "tidy.cjs", "upload_big.cjs"):
        assert 'require("./allsec.cjs")(chromium)' in (tools / name).read_text(), name
    assert "async function oneSectionChecks(browser, problems)" in (tools / "layout.cjs").read_text()


def test_google_own_sign_in_app_is_folded_advanced():
    js = (WEB / "app.js").read_text()
    assert "<details open><summary>Recommended: your own Google" not in js
    assert '<summary>Advanced: your own Google sign-in app</summary>' in js


def test_folder_list_refreshes_after_an_upload_unless_unsaved():
    js = (WEB / "app.js").read_text()
    fj = (WEB / "folders.js").read_text()
    assert "openDialog({onDone: afterUpload})" in js
    assert "FOLDERS.refresh()" in js
    assert "const refresh = () => { if (JSON.stringify(now) === JSON.stringify(start)) load(true); };" in fj
    assert "return {reload: load, refresh};" in fj


def test_teach_tab_hidden_until_there_is_something_to_label():
    html = (WEB / "index.html").read_text()
    js = (WEB / "app.js").read_text()
    assert '<a href="#teach" data-view="teach" hidden>Teach</a>' in html
    worth = one_liner("teachWorth")
    out = run_node(worth, "[teachWorth(null), teachWorth({embedded: 0, labelled: 0, trained: null}),"
                   " teachWorth({embedded: 3, labelled: 0}), teachWorth({embedded: 0, labelled: 2}),"
                   " teachWorth({embedded: 0, labelled: 0, trained: {n: 60}})]")
    assert out == [False, False, True, True, True]
    assert "checkTeach();" in js and 'location.hash === "#teach"' in js


def test_how_it_works_is_in_the_footer_and_help_not_the_tabs():
    html = (WEB / "index.html").read_text()
    js = (WEB / "app.js").read_text()
    plain = (WEB / "plain.js").read_text()
    nav = html.split('<nav class="tabs"', 1)[1].split("</nav>", 1)[0]
    assert "How it works" not in nav and '<section id="method"></section>' in html
    assert 'data-test="settings-method-link"' in js and '"#method"));' in js
    fn = "function footer" + plain.split("function footer", 1)[1].split("\n}\n", 1)[0] + "\n}"
    out = run_node(fn, '[footer("x", "#method").includes(\'href="#method"\'), footer("x").includes("How it works")]')
    assert out == [True, False]


def test_sync_is_its_own_card_in_advanced():
    js = (WEB / "app.js").read_text()
    adv = js.split('setSection("advanced"', 1)[1].split('setSection("help"', 1)[0]
    assert 'card("Sync photos with storage", \'<div id="synclive" class="srclive"></div><div id="synccard">' in adv
    assert 'h += checkSection(' not in js
    assert '$("synccard").innerHTML = checkSection(' in js
    assert 'const liveEls = () => ["srclive", "synclive"]' in js


def test_server_address_is_inside_the_pairing_card():
    js = (WEB / "app.js").read_text()
    assert 'card("Server address"' not in js and "Pair CheapHunter" not in js
    assert 'card("Connect your phone (CheapHunter app)", pairCard(wait))' in js
    card = js[js.index("const pairCard = "):js.index("async function loadPair")]
    # the QR code first; the server's address and the background folded under it
    assert card.index('<div id="pair">') < card.index('<details class="pairmore" id="pairaddr"><summary>Change the server’s address</summary><div id="config-addr"') < card.index("<summary>What is this?</summary>")
    assert "Sharing &amp; access → Server address" not in js
    assert "Server address</b>" not in (WEB / "setup.js").read_text()


def test_cameras_are_folded_rows_with_photo_times_tucked_away():
    js = (WEB / "app.js").read_text()
    assert '<details class="camrow" data-cam="' in js and "CAM_OPEN.has(c.camera)" in js
    assert "<summary>Photo times wrong?</summary>" in js
    # the clock and offset sit under "Photo times wrong?", after Facing
    i = js.index("<summary>Photo times wrong?</summary>")
    assert js.index('name="clock"', i - 2000) > i and js.index("<td>Facing</td>") < i
    assert 'd.ontoggle = () => { if (d.open) CAM_OPEN.add(d.dataset.cam); else CAM_OPEN.delete(d.dataset.cam); }' in js
    summ = one_liner("camSummary")
    defs = ("const window = {chfFacing: {word: d => 'faces N'}}; const propName = id => 'Prop ' + id;\n" + summ)
    out = run_node(defs, "[camSummary({camera: 'A', name: 'Ridge', property_id: 2, facing: 0}, true),"
                         " camSummary({camera: 'A', name: '', facing: null}, false)]")
    assert out == ["Ridge · Prop 2 · faces N", "A"]


def test_log_a_visit_on_the_season_log():
    """A11/F16: "I was at a camera": which camera, what you did, when (Just now picked, the box filled in), a note,
    Save and Cancel."""
    html = (WEB / "index.html").read_text()
    js = (WEB / "app.js").read_text()
    head = html.split('<section id="log">', 1)[1].split("</div>", 1)[0]
    assert 'id="logvisit"' in head and "I was at a camera" in head and "ownonly" in head and "Log a visit" not in head
    assert '<div id="logvisitbox" class="ownonly logvisit" hidden></div>' in html
    assert 'visitForm("logvisitform", "Save", true)' in js and 'visitForm("refillform", "Save")' in js
    assert 'bindVisitForm($("refillform"), () => { afterSave({forecast: true}); return loadRefills(); });' in js
    assert js.count('api("api/v1/refills", {method: "POST"') == 1
    assert "bindLogVisit(); route();" in js
    form = js[js.index("function visitForm("):js.index("function bindLogVisit()")]
    for words in ("Which camera?", "What did you do?", "When?", "Pick a camera…", "data-cancel"):
        assert words in form
    assert 'radios("when", w.map(x => [x[0], x[1]]), "now")' in form and 'value="\' + isoMin(w[0][2])' in form
    for k, words in (("card", "Pulled the card"), ("refill", "Filled the feeder"), ("check", "Checked the camera"), ("other", "Something else")):
        assert f'["{k}", "{words}"]' in js
    assert '["now", "Just now"' in js and '"This morning"' in js and '"Yesterday"' in js
    assert "body.camera = where.slice(2); else body.property_id" in form


def test_photo_cards_use_the_apps_words_and_am_pm():
    js = (WEB / "app.js").read_text()
    assert '<em class="badge ok">Checked by you</em>' in js and "AI guess " not in js and "model guess" not in js
    out = run_node("const pad = n => String(n).padStart(2, '0');\n" + one_liner("clock"),
                   "[clock(Date.UTC(2026, 0, 1, 7, 10)), clock(Date.UTC(2026, 0, 1, 19, 5)), clock(Date.UTC(2026, 0, 1, 0, 0))]")
    assert out == ["7:10 AM", "7:05 PM", "12:00 AM"]


def test_recount_line_says_how_many_copies_were_counted_once():
    js = (WEB / "app.js").read_text()
    src = js.split("function recountText(rc) {", 1)[1].split("\n}\n", 1)[0]
    defs = "const longTime = t => t;\nfunction recountText(rc) {" + src + "\n}"
    base = {"at": "T", "photos": 10, "changed": 2, "full": True}
    out = run_node(defs, "[recountText({last: %s}), recountText({last: %s}), recountText({last: %s})]" % (
        json.dumps({**base, "copies": 3}), json.dumps({**base, "copies": 1}), json.dumps(base)))
    assert ", 3 copies counted once" in out[0] and ", 1 copy counted once" in out[1] and "counted once" not in out[2]


def test_pairing_card_shows_the_address_warning_once():
    js = (WEB / "app.js").read_text()
    body = js.split("async function loadPair() {", 1)[1].split("\n}\n", 1)[0]
    main = body.split("if (p.in_app || p.device)", 1)[1].split("\n", 3)[3]   # after the in-app branch
    assert '(p.warning && !$("config-addr") ?' in main


def test_upload_dialog_read_only_storage_is_no_dead_end():
    # F3: a photo folder the server can only read gets plain words and the one-tap way out, not a Settings path
    js = (WEB / "upload.js").read_text()
    fix = js[js.index("function drawFix"):js.index("// after Choose")]
    assert 't.fix && t.fix.kind === "use_library"' in js and "drawFix(t.fix)" in js
    assert 'api("web/api/admin/storage/use-library"' in fix and "toast: false" in fix
    assert '"Not now"' not in fix and ">Not now</button>" in fix and "opts.close()" in fix
    # it fails: the reason, and Try again (never a dead end); it works: the uploader, then the file picker
    assert 'failed ? "Try again" : fix.button' in fix and 'role="alert"' in fix
    assert "await load()" in fix and "[data-for=\"upfiles\"]" in fix and "pickBtn.click()" in fix
    # the dialog hands its close to the uploader (Not now); Esc closes it as before
    assert "close: () => d.close()" in js and 'd.addEventListener("cancel"' in js
    assert ".upfixbtns{" in CSS and "flex-wrap:wrap" in CSS[CSS.index(".upfixbtns{"):][:80]
    # a share key's page never offers Upload
    assert '(GUEST ? "" : \'<div class="ctl"><button class="btn primary" type="button" id="upopen">' in APP
    assert 'b && !GUEST && window.chfUpload' in APP


# ------------------------------------------------------------------ F5: connect your phone, easy to find
def test_connect_your_phone_is_in_the_header_and_first_in_settings():
    hero = HTML[HTML.index('<header class="top hero">'):HTML.index("</header>")]
    btn = re.search(r'<a class="([^"]*)" href="#settings/phone" id="hdrphone"[^>]*>Connect your phone</a>', hero)
    assert btn and "ownonly" in btn.group(1)                  # share keys never get it (startGuest drops .ownonly)
    assert hero.index("User guide") < hero.index("Connect your phone")
    assert 'if (CFG && CFG.in_app && $("hdrphone")) $("hdrphone").remove();' in APP
    assert 'const SET_SECTIONS = [["phone", "Connect your phone"], ["status", "Status"]' in APP


def test_pairing_card_puts_the_code_first_in_plain_words():
    body = APP.split("async function loadPair() {", 1)[1].split("\n}\n", 1)[0]
    main = body.split("if (p.in_app || p.device)", 1)[1].split("\n", 3)[3]
    assert main.index('<div class="qr pairqr">') < main.index("Open CheapHunter on your phone, tap <b>Forecast</b>, then <b>Scan the code</b>.")
    assert main.index("Scan the code") < main.index("<summary>Can’t scan? Copy a message to send to your phone</summary>") \
        < main.index("<summary>Type the address instead</summary>") < main.index('id="tok"')
    assert "<b>Someone sent me a key</b>" in main and "<b>Type the address</b>" in main
    # the admin key safety notes stay
    assert "Never send it to anyone else." in main and "it holds your admin access key" in main and "Only for your own phone" in main
    # no jargon outside the folds
    top = main[:main.index('<details class="pairmore"')]
    for w in ("pairing text", "setup link", "admin token", "Pair CheapHunter"):
        assert w.lower() not in top.lower() and w not in body
