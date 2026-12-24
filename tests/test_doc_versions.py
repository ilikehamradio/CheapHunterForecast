"""The README, docs and compose examples pin only the current release (pyproject.toml's version).

tools/release.sh moves these pins to the new version on every release, so a doc that names any other version
(an old one, or one that was never released, like a made-up "0.2.0") is a stale example. Lines that name a
past version on purpose are left alone: screenshot lines (![...], whose pictures show the version they were taken
with) and "vX or older" notes. Other software's versions (Docker, Compose) only appear in screenshot lines.
Examples that aren't about a real release use the placeholder X.Y.Z.
"""
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
VERSION = re.compile(r"(?<![0-9A-Za-z.])v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]*[0-9A-Za-z])?)(?![0-9]|\.[0-9])")
EXEMPT = re.compile(r"^\s*!\[|or older")


def current_version() -> str:
    m = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M)
    assert m, "no version in pyproject.toml"
    return m.group(1)


def doc_files() -> list[Path]:
    files = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md")), ROOT / "docker-compose.yml",
             ROOT / "compose.dev.yml"]
    return [f for f in files if f.is_file()]


def stale_pins(text: str, current: str) -> list[tuple[int, str]]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if EXEMPT.search(line):
            continue
        out += [(n, m.group(0)) for m in VERSION.finditer(line) if m.group(1) != current]
    return out


def test_docs_pin_only_the_current_version():
    current = current_version()
    bad = [f"{f.relative_to(ROOT)}:{n}: {v}" for f in doc_files() for n, v in stale_pins(f.read_text(), current)]
    assert not bad, (f"these examples name a version other than the current {current} (make it {current}, or "
                     "X.Y.Z if it's not about a real release):\n" + "\n".join(bad))


def test_docs_do_pin_the_current_version():
    # the guides' copy-paste examples are there, so the check above has something to check
    current = current_version()
    for rel in ["docs/setup-guide.md", "docs/install/compose/03-files.md", "docs/install/portainer/04-paste.md",
                "docs/install/desktop/02-file.md"]:
        assert current in (ROOT / rel).read_text(), rel


@pytest.mark.parametrize("line,stale", [
    ("VERSION=v0.1.8", ["v0.1.8"]),
    ("    image: ghcr.io/ilikehamradio/cheaphunter-forecast:0.2.0   # newest", ["0.2.0"]),
    ("set `CHF_IMAGE_TAG=0.2.1` in `.env`", ["0.2.1"]),
    ("a pre-release such as `v1.3.0-rc.1`", ["v1.3.0-rc.1"]),
    ("VERSION=v1.0.0 and VERSION=v1.0.0", []),
    ("tools/release.sh X.Y.Z, then the tag vX.Y.Z.", []),
    ("![The terminal: Docker Compose version v5.8.1, Release v0.1.5](images/x.webp)", []),
    ("your `docker-compose.yml` is from v0.1.8 or older", []),
    ("an address like 10.0.0.1 or 172.16.0.10", []),
    ("version 1.0.0.", []),
])
def test_stale_pin_detection(line, stale):
    assert [v for _, v in stale_pins(line, "1.0.0")] == stale


def test_release_bumps_doc_pins(tmp_path):
    """tools/release.sh moves the docs' pins and leaves screenshot lines and "or older" notes alone."""
    if shutil.which("bash") is None or shutil.which("git") is None:
        pytest.skip("needs bash and git")
    from tests.test_release_tools import copy_tree, git, release
    root = copy_tree(tmp_path / "repo")
    v = current_version()
    doc = (f"VERSION=v{v}\n"
           f"    image: ghcr.io/ilikehamradio/cheaphunter-forecast:{v}   # newest\n"
           f"`{v}` and {v}. and {v} {v}\n"
           f"![The installer: Release v{v}](images/x.webp)\n"
           f"from v{v} or older\n"
           f"not 1{v}, {v}.1 or {v}-rc.1\n")
    (root / "docs").mkdir()
    (root / "docs/guide.md").write_text(doc)
    (root / "README.md").write_text(f"VERSION=v{v}\n")
    (root / "notes.md").write_text(f"VERSION=v{v}\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    r = release(root, "7.8.9")
    assert r.returncode == 0, r.stderr
    assert (root / "docs/guide.md").read_text() == (
        "VERSION=v7.8.9\n"
        "    image: ghcr.io/ilikehamradio/cheaphunter-forecast:7.8.9   # newest\n"
        "`7.8.9` and 7.8.9. and 7.8.9 7.8.9\n"
        f"![The installer: Release v{v}](images/x.webp)\n"
        f"from v{v} or older\n"
        f"not 1{v}, {v}.1 or {v}-rc.1\n")
    assert (root / "README.md").read_text() == "VERSION=v7.8.9\n"
    assert (root / "notes.md").read_text() == f"VERSION=v{v}\n"      # only README.md and docs/
    assert {"README.md", "docs/guide.md"} <= set(git(root, "show", "--name-only", "--format=", "HEAD").splitlines())
    assert git(root, "status", "--porcelain") == ""
    # failing tests undo the docs too
    r = release(root, "8.0.0", test_cmd="false")
    assert r.returncode != 0
    assert (root / "README.md").read_text() == "VERSION=v7.8.9\n"
    assert git(root, "status", "--porcelain") == ""


def test_update_notice_screenshots_keep_their_versions():
    """The update-check screenshots' alt texts name two versions ("Version A is out (you have B)"). They're on
    screenshot lines, so tools/release.sh leaves them alone and this file's check skips them: a bump never turns them
    into "B is out (you have B)". Prose names them with placeholders ("Version X.Y.Z is out (you have ...)")."""
    notice = re.compile(r"\d+\.\d+\.\d+ is out \(you have v?\d")
    lines = [(f, line) for f in doc_files() for line in f.read_text().splitlines() if notice.search(line)]
    assert lines, "no update-notice screenshots found"
    bad = [f"{f.relative_to(ROOT)}: {line}" for f, line in lines if not re.match(r"^\s*!\[", line)]
    assert not bad, "name the versions only in screenshot lines (![...]):\n" + "\n".join(bad)
