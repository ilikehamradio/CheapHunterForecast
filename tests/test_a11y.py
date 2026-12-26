"""Accessibility pass: landmarks a screen reader can jump to, buttons read starting with the words they show, table
headers that say something, and headings in order. The checks read the web app's files."""
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "chforecast" / "webapp"
APP = (WEB / "app.js").read_text()
HTML = (WEB / "index.html").read_text()
CSS = (WEB / "app.css").read_text()


class Tree(HTMLParser):
    """Each element's tag, id, and the tags and ids of the elements around it (enough to check what holds what)."""
    VOID = {"meta", "link", "input", "img", "br", "hr", "source"}

    def __init__(self):
        super().__init__()
        self.stack, self.seen = [], []

    def _note(self, tag, attrs):
        self.seen.append((tag, dict(attrs).get("id"), [t for t, _ in self.stack], [i for _, i in self.stack if i]))

    def handle_starttag(self, tag, attrs):
        self._note(tag, attrs)
        if tag not in self.VOID:
            self.stack.append((tag, dict(attrs).get("id")))

    def handle_startendtag(self, tag, attrs):   # svg's <use .../>, <circle .../>: holds nothing
        self._note(tag, attrs)

    def handle_endtag(self, tag):
        for k in range(len(self.stack) - 1, -1, -1):
            if self.stack[k][0] == tag:
                del self.stack[k:]
                return


def parse(html: str) -> Tree:
    t = Tree()
    t.feed(html)
    return t


def test_every_screen_has_one_main_landmark():
    """Sign-in, setup and the signed-in page each are a <main> of their own (only one shows at a time); the report,
    Teach and Settings views sit inside the page's <main>, the header and tabs outside it, and the footer is a
    <footer>. Before, the signed-in page and the sign-in form had no main landmark at all."""
    seen = parse(HTML).seen
    mains = [i for tag, i, _, _ in seen if tag == "main"]
    assert sorted(mains) == ["login", "main", "setup"]
    where = {i: ids for tag, i, _, ids in seen if i}
    for view in ("view-report", "view-teach", "view-settings"):
        assert "main" in where[view], view
    for outside in ("theme", "banners", "foot"):
        assert "main" not in where[outside], outside
    assert "token" in where and "login" in where["token"]          # the key field is inside the sign-in landmark
    tags = {i: tags for tag, i, tags, _ in seen if i}
    assert "footer" in tags["foot"]
    assert "header" not in tags["main"] and "nav" not in tags["main"]


def test_see_this_day_is_read_starting_with_its_words():
    """Voice control ("click See this day") needs the visible words at the start of the name: the label says which
    day after them."""
    m = re.search(r'data-see="\' \+ d \+ \'" aria-label="([^"]*)">See this day</button>', APP)
    assert m, "See this day button"
    assert m.group(1).startswith("See this day, ")
    assert "on the calendar" in m.group(1)


def test_per_day_tables_name_their_corner_header():
    """The Patterns tables' empty top-left header cell reads its row label to screen readers (hidden on screen)."""
    body = APP[APP.index("function perDayTable"):]
    body = body[:body.index("\n}\n")]
    assert "'<tr><th><span class=\"vh\">' + esc(axes[0]) + '</span></th>'" in body
    assert "<tr><th></th>" not in body
    assert ".vh{position:absolute;" in CSS


def test_photo_galleries_are_level_3_under_the_photos_heading():
    """Photos (h2) then each animal's visits: h3, not h4 (no skipped level); it looks the same as before."""
    assert '<h3 class="gal">' in APP and '<h4 class="gal">' not in APP
    assert "<h2>Photos</h2>" in APP
    assert "h3.gal{font-size:13px;font-weight:600;" in CSS     # the old h4 look
    assert "h4.gal" not in CSS


def test_lightbox_and_toasts_keep_their_roles():
    """Already right before this pass, kept so: the photo box is a labeled modal dialog with a status line, and toasts
    sit in one live region (errors as alerts)."""
    assert re.search(r'<div class="lightbox" id="lightbox" hidden role="dialog" aria-modal="true" aria-label="Photo">', HTML)
    toast = (WEB / "toast.js").read_text()
    assert 'box.setAttribute("aria-live", "polite")' in toast
    assert 't.setAttribute("role", kind === "err" ? "alert" : "status")' in toast
