"""Docs link check: every image a page shows exists, and every relative link and #anchor resolves.

Covers README.md and every Markdown file under docs/ (the install guides in docs/install/ included). Links to
other sites are not fetched. Anchors follow GitHub's heading ids, plus explicit <a id="..."> targets.
"""

import re
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = sorted([ROOT / "README.md", *(ROOT / "docs").rglob("*.md")])
INSTALL = ROOT / "docs" / "install"

FENCE = re.compile(r"^\s*(```|~~~).*?^\s*\1", re.S | re.M)
INLINE_CODE = re.compile(r"`[^`\n]*`")
MD_LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HTML_REF = re.compile(r"""<(?:img|a|source)\b[^>]*?\b(?:src|href|srcset)\s*=\s*["']([^"']+)["']""", re.I)
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$", re.M)
EXPLICIT_ID = re.compile(r"""<a\s+(?:id|name)\s*=\s*["']([^"']+)["']""", re.I)


def _strip_code(text: str) -> str:
    return INLINE_CODE.sub("", FENCE.sub("", text))


def _slug(heading: str) -> str:
    """GitHub's id for a heading."""
    h = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", heading)        # images
    h = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", h)          # links: keep the text
    h = re.sub(r"<[^>]+>", "", h)                            # html tags
    h = h.replace("`", "").lower()
    h = re.sub(r"[^\w\- ]", "", h)                           # punctuation goes, letters/digits/_/- stay
    return h.replace(" ", "-")


def anchors(page: Path) -> set[str]:
    text = FENCE.sub("", page.read_text(encoding="utf-8"))
    seen: dict[str, int] = {}
    out = set(EXPLICIT_ID.findall(text))
    for _, title in HEADING.findall(text):
        s = _slug(title)
        n = seen.get(s, 0)
        out.add(s if n == 0 else f"{s}-{n}")
        seen[s] = n + 1
    return out


def links(page: Path) -> list[str]:
    text = _strip_code(page.read_text(encoding="utf-8"))
    return MD_LINK.findall(text) + HTML_REF.findall(text)


def _problems(page: Path) -> list[str]:
    bad = []
    for target in links(page):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I):     # https:, mailto:, ...: not checked here
            continue
        path_part, _, frag = target.partition("#")
        dest = page if not path_part else (page.parent / unquote(path_part)).resolve()
        if not dest.exists():
            bad.append(f"{target}: no such file")
            continue
        if ROOT not in dest.parents and dest != ROOT:
            bad.append(f"{target}: outside the repository")
            continue
        if frag and dest.suffix == ".md" and unquote(frag) not in anchors(dest):
            bad.append(f"{target}: no #{frag} in {dest.relative_to(ROOT)}")
    return bad


@pytest.mark.parametrize("page", PAGES, ids=lambda p: str(p.relative_to(ROOT)))
def test_links_and_images_resolve(page):
    assert _problems(page) == []


def test_slugs_follow_github():
    assert _slug("Step 1 of 7: where are your cameras?") == "step-1-of-7-where-are-your-cameras"
    assert _slug("Route C: a box on your home network") == "route-c-a-box-on-your-home-network"
    assert _slug("7. Storage on the server: drive, SFTP inbox, SD cards") == \
        "7-storage-on-the-server-drive-sftp-inbox-sd-cards"
    assert _slug("[Docker](https://docker.com) `compose` setup") == "docker-compose-setup"


def test_checker_catches_broken_links(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    (tmp_path / "a.md").write_text("# Title\n\n[ok](b.md#there) [bad](c.md) ![img](x.webp) [anchor](#nope)\n"
                                   "```\n[in code](ignored.md)\n```\n")
    (tmp_path / "b.md").write_text("## There\n")
    assert sorted(_problems(tmp_path / "a.md")) == ["#nope: no #nope in a.md", "c.md: no such file",
                                                     "x.webp: no such file"]


# ---------------------------------------------------------------- the step-by-step install pages

def _install_pages():
    return sorted(INSTALL.rglob("*.md")) if INSTALL.exists() else []


@pytest.mark.parametrize("page", _install_pages(), ids=lambda p: str(p.relative_to(ROOT)))
def test_install_pages_link_back_and_on(page):
    """Every install page leads back up (a breadcrumb or Back link) and onward, so nobody is stuck."""
    text = page.read_text(encoding="utf-8")
    targets = [t for t in links(page) if not re.match(r"^[a-z]+:", t)]
    assert targets, "a page with no links to go on"
    if page.name != "start.md":
        assert "start.md" in text, "no way back to the start"
    if "<!-- nav -->" in text:   # a numbered step page: breadcrumb at the top, Back and Next at the bottom
        assert "<!-- nav-bottom -->" in text and "← Back" in text and "Next →" in text


def test_every_install_page_is_reachable_from_start():
    if not INSTALL.exists():
        pytest.skip("no install guides")
    seen, todo = set(), [INSTALL / "start.md"]
    while todo:
        page = todo.pop()
        if page in seen or not page.exists() or INSTALL not in page.parents:
            continue
        seen.add(page)
        for t in links(page):
            p = t.partition("#")[0]
            if p.endswith(".md") and not re.match(r"^[a-z]+:", p):
                todo.append((page.parent / unquote(p)).resolve())
    missing = [str(p.relative_to(ROOT)) for p in _install_pages() if p not in seen]
    assert missing == []
