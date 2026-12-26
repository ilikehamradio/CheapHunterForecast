"""Fixes for the round-3 review's findings (F1, F4-F7, F9, F13-F22). Made-up data only."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ F1: the suite collects from the repo root
def test_tests_import_each_other_as_a_package():
    """tests/ is a package: a bare `from test_x import y` (or conftest, oldschema) only works with tests/ itself on
    the path, and stops the whole suite at collection with the documented command."""
    bad = []
    for f in sorted((ROOT / "tests").glob("*.py")):
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if re.match(r"\s*(from|import)\s+(test_\w+|conftest|oldschema|lagproxy)\b", line):
                bad.append(f"{f.name}:{n}: {line.strip()}")
    assert not bad, "import these as tests.<module>:\n" + "\n".join(bad)


def test_the_documented_command_collects_every_test_file():
    """`python -m pytest` from the repo root, as the README, HANDOFF.md and CI run it: no collection error, and every
    test file is in."""
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"], cwd=ROOT,
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    seen = set(re.findall(r"^tests/(test_\w+\.py)::", r.stdout, re.M))
    files = {f.name for f in (ROOT / "tests").glob("test_*.py")}
    assert files - seen == set(), f"not collected: {sorted(files - seen)}"
