"""The web page's words and field edges stay readable: 4.5:1 for text, 3:1 for a field's edge, in light and dark."""
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
CSS = (WEB / "app.css").read_text()


def tokens(start: str) -> dict[str, str]:
    i = CSS.index(start)
    return dict(re.findall(r"(--[\w-]+):(#[0-9a-f]{6})", CSS[i:CSS.index("}", i)]))


LIGHT = tokens("color-scheme:light")
THEMES = {"light": LIGHT, "dark": LIGHT | tokens(':root[data-theme="dark"]'),
          "dark by itself": LIGHT | tokens('@media (prefers-color-scheme:dark){:root:not([data-theme="light"])')}


def ratio(a: str, b: str) -> float:
    def lum(h: str) -> float:
        h = "#" + "".join(c * 2 for c in h[1:]) if len(h) == 4 else h
        v = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    lo, hi = sorted((lum(a), lum(b)))
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("theme", THEMES)
def test_words_and_field_edges(theme):
    t = THEMES[theme]
    for bg in ("--surface-1", "--page"):
        for fg in ("--text-primary", "--text-secondary", "--link"):
            assert ratio(t[fg], t[bg]) >= 4.5, (fg, bg)
        assert ratio(t["--field"], t[bg]) >= 3, bg
    assert "::placeholder{color:var(--text-secondary);opacity:1}" in CSS


@pytest.mark.parametrize("theme", THEMES)
def test_calendar_numbers_on_their_colors(theme):
    # the calendar's own cell rule sets a text color, so its color classes must be named as strongly as it is
    said = {}
    for sel, color in re.findall(r"([^{}\n]*table\.cal td\.cd\.hq\d[^{}]*)\{color:(#\w+)\}", CSS):
        said |= {n: color for n in re.findall(r"table\.cal td\.cd\.hq(\d)", sel)}
    assert sorted(said) == ["1", "2", "3", "4", "5"]
    for n, color in said.items():
        assert ratio(color, THEMES[theme]["--q" + n]) >= 4.5, n


def test_calendar_squares_grow_with_the_text():
    cell = re.findall(r"table\.cal td\.cd\{[^}]*?height:([\d.]+)(\w+)", CSS)
    assert cell and all(unit == "em" for _, unit in cell)


def test_title_keeps_clear_of_the_theme_button_once():
    # on phones one float makes the room; a second one pushed the title onto two lines at normal text size
    phone = CSS[CSS.index("@media (max-width:640px){.hero{"):]
    assert ".hero h1::before{display:none}" in phone[:700]
    assert re.search(r"\.hero-text::before\{[^}]*width:[\d.]+em;height:[\d.]+em\}", phone[:700])
