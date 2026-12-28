"""The How-to help: the /howto page and its pictures are served without a token (they hold no data), the banner
links to it and to the user guide, and the bundle (static/howto.json, static/howto/) is up to date with docs/howto/.
The search itself is plain JavaScript (webapp/howto-search.js); it runs here through Node.js when that's installed."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chforecast.api import create_app

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src/chforecast/webapp"
GUIDE = "https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/user-guide.md"   # the fallback (Settings → Help)
SITE_GUIDE = "https://ilikehamradio.github.io/CheapHunterForecast/user-guide.html"          # the help website
NODE = shutil.which("node")


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


def test_howto_page_and_pictures_need_no_token(client):
    r = client.get("/howto")
    assert r.status_code == 200 and "static/howto-page.js" in r.text and 'aria-label="Search the how-tos"' in r.text
    data = client.get("/static/howto.json").json()
    assert len(data["howtos"]) > 50
    name = next(iter(data["images"])).rsplit(".", 1)[0] + ".webp"
    r = client.get("/static/howto/" + name)
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    for bad in ("/static/howto/..%2Fapp.js", "/static/howto/nope.webp", "/static/howto/.hidden.webp", "/static/howto/x.js"):
        assert client.get(bad).status_code == 404
    assert client.get("/static/howto-search.js").status_code == 200


def test_banner_and_sign_in_link_to_howto_and_the_guide(client):
    page = client.get("/").text
    assert re.search(r'<a href="howto" data-test="howto-link">How to</a>', page)
    # the sign-in (F19): Lost your key? and Help, both How-to pages on this server (they work without internet)
    assert re.search(r'<a href="howto" data-test="login-howto-link">Help</a>', page)
    assert re.search(r'<a href="howto#find-a-lost-admin-token" data-test="login-lost-key">Lost your key\?</a>', page)
    for where in ("guide-link",):
        a = re.search(r'<a href="([^"]+)"([^>]*) data-test="' + where + '">User guide</a>', page)
        assert a and a.group(1) == SITE_GUIDE
        assert 'target="_blank"' in a.group(2) and 'rel="noopener noreferrer"' in a.group(2)
    howto = client.get("/howto").text
    a = re.search(r'<a href="([^"]+)"([^>]*) id="guide">User guide</a>', howto)
    assert a and a.group(1) == SITE_GUIDE and 'rel="noopener noreferrer"' in a.group(2)
    assert GUIDE not in page and GUIDE not in howto      # GitHub's copy only as the fallback in Settings → Help


def test_bundle_matches_the_pictures_it_names():
    data = json.loads((WEB / "howto.json").read_text())
    have = {p.name for p in (WEB / "howto").iterdir()}
    want = {n.rsplit(".", 1)[0] + ".webp" for n in data["images"]}
    assert have == want
    for h in data["howtos"]:
        assert h["title"] and h["summary"] and h["section"] in data["sections"], h["slug"]
        assert "<img" in h["html"], h["slug"]
        for d in h["disclaimers"]:
            assert d in data["disclaimers"], (h["slug"], d)
        for img in re.findall(r"\{\{IMG\}\}([\w.-]+)", h["html"]):
            assert img in data["images"], (h["slug"], img)
    # the outside links in a how-to open a new tab without telling the other site where they came from
    for h in data["howtos"]:
        for a in re.findall(r'<a href="https?://[^"]+"([^>]*)>', h["html"]):
            assert 'rel="noopener noreferrer"' in a, h["slug"]


def test_page_style_is_the_docs_site_style():
    assert (WEB / "howto-page.css").read_text() == (ROOT / "tools/docs/site.css").read_text()


@pytest.mark.skipif(not NODE, reason="needs Node.js")
def test_docs_sources_are_valid_and_the_guide_and_bundle_up_to_date():
    r = subprocess.run([NODE, str(ROOT / "tools/docs/build.mjs"), "--check"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.skipif(not NODE, reason="needs Node.js")
def test_search_finds_what_a_hunter_types(tmp_path):
    script = tmp_path / "s.mjs"
    script.write_text(
        "import { makeIndex, search } from " + json.dumps((WEB / "howto-search.js").as_uri()) + ";\n"
        "import { readFileSync } from 'node:fs';\n"
        "const d = JSON.parse(readFileSync(" + json.dumps(str(WEB / "howto.json")) + ", 'utf8'));\n"
        "const i = makeIndex(d.howtos);\n"
        "const out = {};\n"
        "for (const q of JSON.parse(process.argv[2])) out[q] = search(i, q).slice(0, 3).map((h) => h.entry.slug);\n"
        "console.log(JSON.stringify(out));\n")
    queries = {
        "share with a buddy": "make-a-share-key",
        "camra direction": "set-camera-facing-and-field-of-view",
        "photos not showing": "fix-photos-that-wont-show",
        "upload photos": "upload-photos",
        "forgot admin token": "find-a-lost-admin-token",
        "move loose photos": "move-loose-photos-into-a-folder",
        "back up the server": "download-a-backup",
        "gallery": "look-through-all-your-photos",
        "save photos to my phone": "look-through-all-your-photos",
        "property owner": "share-with-a-property-owner",
        "landowner": "look-at-your-property-with-a-key",
        "share from my trail camera app": "upload-photos-from-the-app",
        "open coordinates": "find-your-latitude-and-longitude",
    }
    r = subprocess.run([NODE, str(script), json.dumps(list(queries))], capture_output=True, text=True, check=True)
    got = json.loads(r.stdout)
    for q, slug in queries.items():
        assert slug in got[q], (q, got[q])
    r = subprocess.run([NODE, str(script), json.dumps(["zzqx wwvy"])], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout) == {"zzqx wwvy": []}



@pytest.mark.skipif(not NODE, reason="needs Node.js")
def test_search_puts_a_title_with_every_query_word_first(tmp_path):
    # the same rule as the CheapHunter app's copy (src/lib/howtoSearch.js): every query word in the title is +20, so
    # a how-to that only lists the words among its keywords and summary comes second
    script = tmp_path / "t.mjs"
    entries = [
        {"slug": "kw", "title": "Change the photo folder", "summary": "move spot photos to another spot folder",
         "keywords": ["move spot", "spot", "move"], "synonyms": ["move spot"], "section": "Photos", "text": "move spot move spot"},
        {"slug": "title", "title": "Move a spot on the map", "summary": "Drag it.", "keywords": [], "synonyms": [],
         "section": "Map", "text": ""},
    ]
    script.write_text(
        "import { makeIndex, search } from " + json.dumps((WEB / "howto-search.js").as_uri()) + ";\n"
        "const i = makeIndex(" + json.dumps(entries) + ");\n"
        "console.log(JSON.stringify(search(i, 'move spot').map((h) => h.entry.slug)));\n")
    r = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True)
    assert json.loads(r.stdout)[0] == "title"
    src = (WEB / "howto-search.js").read_text()
    assert "if (qs.every((q) => doc.fields.title.includes(q))) score += 20;" in src


APP = (WEB / "app.js").read_text()
CONFIG = (ROOT / "tools/docs/config.mjs").read_text()


def test_settings_has_a_help_section_with_the_how_tos_and_the_guide():
    # Settings → Help: the How to page on this server, and the user guide on the help website with GitHub as the fallback
    assert '["help", "Help"]' in APP and 'setSection("help"' in APP
    site = re.search(r"siteUrl: '([^']+)'", CONFIG).group(1)
    github = re.search(r"guideUrl: '([^']+)'", CONFIG).group(1)
    assert f'const GUIDE_SITE = "{site}user-guide.html";' in APP
    assert f'const GUIDE_GITHUB = "{github}";' in APP and github == GUIDE
    card = re.search(r"const HELP_CARD = (.*?);\n", APP, re.S).group(1)
    assert '<a href="howto" data-test="settings-howto-link">' in card
    for where, url in (("settings-guide-link", "GUIDE_SITE"), ("settings-guide-github-link", "GUIDE_GITHUB")):
        a = re.search(r"""<a href="' \+ (\w+) \+ '"([^>]*) data-test="%s">""" % where, card)
        assert a and a.group(1) == url, where
        assert 'target="_blank"' in a.group(2) and 'rel="noopener noreferrer"' in a.group(2)
    assert 'CFG.new_pages ? ' in card and 'href="next/"' in card          # only when this build has the new pages
    assert "help-website" not in card and "http://" not in card


def test_help_section_is_never_shown_to_a_share_key():
    # the shared view takes Settings (and so its Help section) out of the page altogether
    guest = re.search(r"async function startGuest\(g\) \{(.*?)\n\}", APP, re.S).group(1)
    assert '["view-settings", "view-teach"].forEach(id => drop($(id)))' in guest
    assert 'nav.tabs a[data-view="settings"]' in guest
    assert APP.index("const HELP_CARD") < APP.index("function renderSettings()")
    assert APP.count("HELP_CARD") == 2          # defined, and used only in renderSettings
    render = re.search(r"function renderSettings\(\) \{(.*?)\n\}", APP, re.S).group(1)
    assert "HELP_CARD" in render


TOOLS = Path.home() / ".cache" / "chforecast-screenshots"     # Playwright from tools/screenshots (shoot.sh)


def test_pictures_open_full_screen_to_zoom(client):
    # the How-to page and the help website share one picture zoom (tools/docs/zoom.js) and its style (site.css)
    assert (WEB / "howto-zoom.js").read_text() == (ROOT / "tools/docs/zoom.js").read_text()
    page = client.get("/howto").text
    assert '<script src="static/howto-zoom.js" defer></script>' in page
    r = client.get("/static/howto-zoom.js")
    assert r.status_code == 200 and "chfZoom" in r.text
    css = (ROOT / "tools/docs/site.css").read_text()
    assert ".zoombox {" in css and "touch-action: none" in css and ".zoomx" in css
    js = (ROOT / "tools/docs/zoom.js").read_text()
    assert "http" not in js and "import " not in js and "fetch(" not in js     # nothing loaded or sent anywhere


@pytest.mark.skipif(not NODE, reason="needs Node.js")
def test_the_docs_website_has_the_picture_zoom(tmp_path):
    site = tmp_path / "site"
    r = subprocess.run([NODE, str(ROOT / "tools/docs/build.mjs"), "--site", str(site)], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (site / "zoom.js").read_text() == (ROOT / "tools/docs/zoom.js").read_text()
    pages = list(site.rglob("*.html"))
    assert len(pages) > 50
    for p in pages:
        html = p.read_text()
        want = '<script src="' + ("../" * (len(p.relative_to(site).parts) - 1)) + 'zoom.js" defer></script>'
        assert want in html, p
    assert '<img src="' in (site / "howto" / "upload-photos.html").read_text()


@pytest.mark.skipif(not (NODE and (TOOLS / "node_modules" / "playwright").is_dir()),
                    reason="needs Node.js and Playwright (tools/screenshots/shoot.sh installs it)")
def test_picture_zoom_in_a_browser():
    env = {**os.environ, "NODE_PATH": str(TOOLS / "node_modules"), "PLAYWRIGHT_BROWSERS_PATH": str(TOOLS / "browsers")}
    r = subprocess.run([NODE, str(ROOT / "tools/screenshots/zoom_check.cjs"), str(ROOT / "tools/docs")],
                       capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0 and "Zoom OK" in r.stdout, r.stdout + r.stderr
