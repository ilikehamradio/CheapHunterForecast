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


# ------------------------------------------------------------------ shared helpers (made-up cameras and photos)
from datetime import datetime, timedelta  # noqa: E402

import pytest  # noqa: E402

from chforecast import fcmodel as M  # noqa: E402

ISO = "%Y-%m-%dT%H:%M:%S"
_n = [0]


def add_photo(con, camera, ts):
    _n[0] += 1
    t = ts.strftime(ISO)
    con.execute("INSERT OR IGNORE INTO cameras (camera, name, created_at) VALUES (?, ?, ?)", (camera, camera, t))
    return con.execute("INSERT INTO photos (path, size, status, camera, cam_time, ts, queued_at, processed_at) "
                       "VALUES (?, 1, 'done', ?, ?, ?, ?, ?)", (f"{camera}/r{_n[0]}.jpg", camera, t, t, t, t)).lastrowid


def season(con, camera, t0, days, hours=(6, 7, 17, 18), every=1):
    for d in days if not isinstance(days, int) else range(0, days, every):
        for h in hours:
            add_photo(con, camera, t0 + timedelta(days=d, hours=h))


def start(days_ago):
    return datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=days_ago)


def until(service, cams):
    with service.writer() as con:
        ps = M.gather(con, service.settings, set(cams))
    return ps[0].until if ps else "no hours"


# ------------------------------------------------------------------ F4: a camera that's gone doesn't hold the check
def test_a_replaced_camera_doesnt_freeze_the_property_for_a_season(service):
    """The reviewer's R5: the old camera ran 40 days, a new camera id alone for the 68 days since. Before: every
    hour the new one ran was left out (1,621 of 2,570), for up to 120 days."""
    t0 = start(110)
    with service.writer() as con:
        season(con, "old", t0, range(40))
        season(con, "new", t0, range(40, 108))
    assert until(service, {"old", "new"}) is None


def test_the_busy_sd_camera_is_still_waited_for_while_a_motion_camera_runs_on(service):
    """The approved behavior stays: the busy SD-card camera stops (card not pulled), the sparse motion-only camera
    that was there all along keeps going. Waited for at 30 and at 100 days, not after 120."""
    for ago, waits in ((60, True), (130, True), (155, False)):
        t0 = start(ago)
        with service.writer() as con:
            con.execute("DELETE FROM photos")
            season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
            season(con, "cell", t0, range(0, ago - 1, 2), hours=(12,))
        got = until(service, {"sd", "cell"})
        assert (got is not None) == waits, (ago, got)
        if waits:
            assert got == (t0 + timedelta(days=29, hours=19))


@pytest.mark.parametrize("case, waits", [
    ("a new sparse camera", True),              # one photo every other day: it doesn't take the busy one's place
    ("a new busy camera, 10 days in", True),    # too soon to call
    ("a new busy camera, 20 days in", False),
    ("a new camera's one burst", True),         # 200 photos in an hour, then nothing: not a replacement
    ("an equally busy camera from the start", True),   # it was always there: the stopped one is still out there
    ("a new busy camera up a week before", False),     # overlap: put up, then the old one taken down
])
def test_only_a_clear_replacement_ends_the_wait(service, case, waits):
    total = {"a new busy camera, 10 days in": 51, "a new busy camera, 20 days in": 61}.get(case, 80)
    t0 = start(total)
    with service.writer() as con:
        season(con, "sd", t0, range(40))
        if case != "an equally busy camera from the start":
            season(con, "cell", t0, range(0, total - 1, 3), hours=(12,))     # the motion-only one, there all along
        if case == "a new sparse camera":
            season(con, "new", t0, range(41, total - 1, 2), hours=(9,))
        elif case.startswith("a new busy camera,"):
            season(con, "new", t0, range(41, total))
        elif case == "a new camera's one burst":
            for i in range(200):
                add_photo(con, "new", t0 + timedelta(days=45, seconds=15 * i))
        elif case == "an equally busy camera from the start":
            season(con, "twin", t0, range(total - 1))
        else:
            season(con, "new", t0, range(34, total - 1))
    got = until(service, _cams(service))
    assert (got is not None) == waits, got
    if waits:
        assert got == t0 + timedelta(days=39, hours=18)                  # the busy camera's last photo


def _cams(service):
    return {r[0] for r in service.reader().execute("SELECT camera FROM cameras")}


def test_a_camera_that_was_removed_or_moved_away_holds_nothing(service):
    t0 = start(60)
    with service.writer() as con:
        season(con, "sd", t0, range(30), hours=(5, 6, 7, 17, 18, 19))
        season(con, "cell", t0, range(0, 59, 2), hours=(12,))
    assert until(service, {"sd", "cell"}) is not None
    with service.writer() as con:                       # moved to another property: this one no longer waits for it
        pid = con.execute("INSERT INTO properties (name, created_at) VALUES ('Back forty', '2026-01-01T00:00:00')").lastrowid
        con.execute("UPDATE cameras SET property_id = ? WHERE camera = 'sd'", (pid,))
        ps = {p.pl.property_id: p for p in M.gather(con, service.settings, {"sd", "cell"})}
    assert ps[1].until is None and ps[pid].until is None
    with service.writer() as con:                       # removed with its photos (a camera reset, a deleted folder)
        con.execute("DELETE FROM photos WHERE camera = 'sd'")
        con.execute("DELETE FROM cameras WHERE camera = 'sd'")
    assert until(service, {"cell"}) is None


def test_replaced_cameras_on_junk():
    t = datetime(2026, 11, 1)
    assert M.replaced_cameras([], {}, {}, set()) == set()
    assert M.replaced_cameras([], {}, {}, {"x"} - {"x"}) == set()
    one = [(t, {"camera": "a"})]                                   # one photo, one camera
    assert M.replaced_cameras(one, {}, {"a": t}, {"a"}) == set()
    same = [(t, {"camera": "a"}), (t, {"camera": "b"})]            # two cameras, the same second
    assert M.replaced_cameras(same, {}, {"a": t, "b": t}, {"a", "b"}) == set()
    # cameras that watch the same spot count as one key: a twin in the group isn't a replacement
    Pp = sorted([(t + timedelta(hours=6 * i), {"camera": "a"}) for i in range(80)]
                + [(t + timedelta(days=20, hours=6 * i), {"camera": "b"}) for i in range(160)], key=lambda x: x[0])
    last = {"g": Pp[-1][0]}
    assert M.replaced_cameras(Pp, {"a": "g", "b": "g"}, last, {"g"}) == set()
