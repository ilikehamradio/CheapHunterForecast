"""Fresh-eyes review of the web best-sit card (qa-r3/review-card): junk that still reaches the screen.
All cases are made up; the real server clamps to 1..99 and never sends these."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = (Path(__file__).parent.parent / "src" / "chforecast" / "webapp" / "app.js").read_text()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_junk_never_reaches_the_right_column():
    helpers = re.search(r"^const pctOk = .*?\nconst chanceCol = .*?\n};\n", APP, re.S | re.M).group(0)
    js = r"""
const esc = s => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;"), nameOf = g => "All deer";
let F = null, animal = "deer_all";
HELPERS
const on = {show_pct: true}, off = {show_pct: false, pct_reason: "not_reliable"};
const c = (m, w) => chanceCol(m, 0.3, w, "deer_all");
console.log(JSON.stringify({
  badPct: [150, -3, 53.7, "<img src=x onerror=alert(1)>"].map(pct => c(on, {headline: "pct", pct})),
  recordFallsToPct: c(on, {headline: "record", pct: 40, record_hits: 15, record_sits: 12}),
  wideRange: c(off, {pct: null, pct_low: 0, pct_high: 100}),
  hugeRecord: c(off, {headline: "record", pct: null, record_hits: 4, record_sits: 1e308}),
}));""".replace("HELPERS", helpers)
    o = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    for b in o["badPct"]:                      # R1: only a whole 1..99 is a percentage; never raw HTML
        assert not re.search(r"150%|-3%|53\.7%|<img", b), b
    assert "<b>40%</b>" in o["recordFallsToPct"], o["recordFallsToPct"]   # R2
    assert "0–100" not in o["wideRange"]       # R3
    assert "1e+308" not in o["hugeRecord"]     # R3
