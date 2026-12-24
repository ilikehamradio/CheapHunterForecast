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
