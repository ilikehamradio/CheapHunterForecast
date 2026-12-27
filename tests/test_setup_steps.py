"""The storage picker's three big tiles (F14), the setup wizard's "Where will your phone use it?" step (F17, F30),
saving the admin key before leaving setup (F18), and Enter and focus in the wizard (F39)."""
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
PLAIN = (WEB / "plain.js").read_text()
CSS = (WEB / "app.css").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


def body(src: str, name: str) -> str:
    i = src.index("function " + name + "(")
    return src[i:src.index("\n}\n", i) + 2]


# ------------------------------------------------------------------ F14: the storage picker
def test_storage_picker_asks_where_the_photos_are_with_three_big_tiles():
    f = body(APP, "chooser")
    assert "Where are your trail-camera photos?" in f and "Choose your storage</h4>" not in f
    assert 'class="tile big" data-oauth=' in f                       # Google Drive and OneDrive, the sign-ins
    assert "On this computer</b><span>A USB drive or a folder here." in f
    assert "More choices for tech folks (NAS, Nextcloud, SFTP, S3…)" in f
    # everything else (share link, forms, the SFTP inbox) is folded; the details stay closed until opened
    i, j = f.index('<details class="chmore"'), f.index("</details>")
    assert f.index("data-link") > i and f.index("groups.map") > i and f.index("Why only these?") < j
    assert '(MORE_OPEN ? " open" : "")' in f and "MORE_OPEN = e.target.open" in f
    # the sign-ins and this computer's drive and SD-card import aren't repeated under "more"
    assert 'c.kind !== "oauth" && !(c.kind === "here" && (c.key === "drive" || c.key === "sdcard"))' in f


def test_on_this_computer_offers_the_same_ways_in_as_before():
    f = body(APP, "hereStep")
    assert 'data-here="drive"' in f and 'data-pick="local"' in f and 'data-here="sdcard"' in f
    assert "SRC.local_base &&" in f                                  # the folder only when the server has one
    assert 'backBtn("hrback")' in f and 'id="hrclose"' in f          # a way back and a way out
    b = body(APP, "bindTiles")
    for k in ("data-oauth", "data-prov", "data-pick", "data-here"):
        assert k in b
    assert 'revealSetting($({drive: "stcard", sftp: "sfcard", sdcard: "sdcard"}' in b


# ------------------------------------------------------------------ F17 / F30: the address step
def _url_defs() -> str:
    lines = [ln for ln in SETUP.splitlines() if re.match(r"^const (HOME_RE|LOOP_RE|hostOf|isHome) = ", ln)]
    assert len(lines) == 4
    return "\n".join(lines) + "\n" + body(SETUP, "homeGuess")


@needs_node
def test_only_at_home_fills_in_the_home_address():
    cases = {
        "lan_page": ({"public_url": None}, "http://192.168.50.50:8911", []),
        "dot_local": ({"public_url": None}, "http://forecast.local:8911", []),
        "saved_home": ({"public_url": "http://10.0.0.5:8911"}, "http://127.0.0.1:8911", []),
        "loopback_found": ({"public_url": None}, "http://127.0.0.1:8911", ["192.168.50.50"]),
        "loopback_none": ({"public_url": None}, "http://localhost:8911", []),
        "saved_web": ({"public_url": "https://forecast.example.com"}, "https://forecast.example.com", []),
    }
    out = {}
    for k, (info, page, found) in cases.items():
        u = page
        defs = ("const URL_ = new URL(%s); var location = {hostname: URL_.hostname, origin: URL_.origin, protocol: URL_.protocol, port: URL_.port};"
                % json.dumps(u)) + "var INFO = %s;\n" % json.dumps({**info, "home_addresses": found}) + _url_defs()
        r = subprocess.run(["node", "-e", defs + "\nconsole.log(JSON.stringify(homeGuess()));"], capture_output=True, text=True, check=True)
        out[k] = json.loads(r.stdout)
    assert out == {"lan_page": "http://192.168.50.50:8911", "dot_local": "http://forecast.local:8911",
                   "saved_home": "http://10.0.0.5:8911", "loopback_found": "http://192.168.50.50:8911",
                   "loopback_none": "", "saved_web": ""}


def test_first_step_has_no_back_button():
    """There's nothing before it once the server is claimed: Back threw an error there, and Save and continue then
    showed the same step again. The steps after it go back one."""
    assert "backBtn()" not in body(SETUP, "stepLocation") and "bindBack()" not in body(SETUP, "stepLocation")
    assert "backBtn()" in body(SETUP, "stepTz") and "bindBack()" in body(SETUP, "stepTz")


def test_address_step_asks_where_the_phone_will_use_it():
    f = body(SETUP, "stepUrl")
    assert 'page("url", "Where will your phone use it?"' in f
    assert "Only at home, on my Wi-Fi" in f and "Anywhere (I have a web address)" in f
    assert "Not sure? Pick “Only at home”. You can change it later." in f
    assert 'role="radiogroup"' in f and 'role="radio"' in f and "aria-checked" in f
    assert 'href="howto#use-https-away-from-home"' in f                # the guide link, only under "anywhere"
    # https-first: at home only real problems (127.0.0.1, http off the home network) show; "anywhere" shows them all
    assert '(mode === "anywhere" || c.problem || w.bad)' in f
    assert "reverse proxy, the built-in HTTPS" not in f.split('if (mode === "home")')[1].split("else box.innerHTML")[0]


def test_address_step_save_right_after_typing_does_not_throw():
    """F30: the check a moment after typing is canceled when the step is left, and does nothing if it's gone."""
    f = body(SETUP, "stepUrl")
    assert 'const inp = $("surl"), warn = $("surlwarn"); if (!inp || !warn) return;' in f
    assert "const leave = () => { clearTimeout(t); t = null; };" in f
    for h in ('$("snext").onclick', '$("sskip").onclick', '$("sback").onclick'):
        assert "leave()" in f[f.index(h):f.index("\n", f.index(h))] or "leave();" in f[f.index(h):f.index(h) + 400]


# ------------------------------------------------------------------ F18: save the admin key
def test_done_step_waits_until_the_key_is_saved():
    f = body(SETUP, "stepDone")
    assert 'id="skeyfile">Save key as a file' in f and 'id="skeyprint">Print it' in f
    assert 'id="ssaved"> I saved my key somewhere safe' in f
    assert 'b.disabled = !ok' in f and "gate();" in f
    assert 'window.chfPlain.saveKeyFile(tok, where); saved();' in f and 'window.chfPlain.printKey(tok, where); saved();' in f
    assert "console." not in SETUP and "console." not in PLAIN          # the key is never logged
    assert "#keyprint{display:none}" in CSS and "body.printkey>*:not(#keyprint){display:none!important}" in CSS


@needs_node
def test_key_file_has_the_key_the_address_and_one_plain_line():
    i = PLAIN.index("const KEY_TIP"); j = PLAIN.index("function saveKeyFile")
    r = subprocess.run(["node", "-e", PLAIN[i:j] + "console.log(JSON.stringify(keyText('chf_example', 'http://192.168.50.50:8911')));"],
                       capture_output=True, text=True, check=True)
    t = json.loads(r.stdout)
    assert "Key: chf_example\n" in t and "Server: http://192.168.50.50:8911\n" in t
    assert t.count("\n\n") == 2 and "don't share it" in t
    assert 'a.download = "cheaphunter-forecast-admin-key.txt"' in PLAIN and "URL.revokeObjectURL" in PLAIN


# ------------------------------------------------------------------ F39: Enter and focus
def test_enter_moves_on_and_focus_goes_to_the_step_heading():
    p = body(SETUP, "page")
    assert '<h2 tabindex="-1">' in p and 'h.focus({preventScroll: true})' in p
    e = body(SETUP, "onEnter")
    assert '["text", "url", "number", "search"].includes(el.type)' in e and "!b.disabled" in e and "e.isComposing" in e
    assert '$("setup").onkeydown = onEnter;' in SETUP
    # steps whose boxes are their own opt in; steps with shared cards (restore, drive, models, species) don't
    for step in ('"claim"', '"location"', '"tz"', '"url"'):
        assert re.search(r'page\(' + step + r'[\s\S]*?, true\);', SETUP), step
    for step in ('"restore"', '"models"'):
        i = SETUP.index("page(" + step)
        assert ", true);" not in SETUP[i:SETUP.index(";", SETUP.index("</button>'", i)) + 1]
