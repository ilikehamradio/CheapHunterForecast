"""Review round 2 of feat/rut-lookup: remaining problems as failing tests. Made-up data only."""
import json
import shutil
import subprocess

import pytest

from chforecast import rut
from chforecast.web import WEB_DIR


# FAILS (Medium): South Carolina's stored range (Oct 16 to Nov 30) isn't in the cited source. The 2022 Deer Harvest
# Report's Figure 3 reads "Average conception date = Oct. 30. Peak breeding is Oct. 6-Nov. 16 with 83% of females
# breeding", statewide, and says nothing by county, coast or mountains.
def test_south_carolinas_range_is_the_one_its_source_gives():
    assert rut.table()["regions"]["SC"]["value"] == "10-30"
    assert rut.table()["regions"]["SC"].get("varies") in (None, ["10-06", "11-16"])


def _parse(text):
    js = ("global.window = {}; require(process.argv[1]); "
          "console.log(JSON.stringify(window.chfLatLon.parse(process.argv[2])))")
    r = subprocess.run(["node", "-e", js, str(WEB_DIR / "latlon.js"), text], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# FAILS (Medium, older code that this branch now leans on): "lon, lat" pasted for any spot east of 90 W (East
# Tennessee, the whole East) is taken as given: latitude -84.87, a point in Antarctica, saved with no question.
# The parser only says "That looks swapped" when the first number is past 90.
@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
@pytest.mark.parametrize("text", ["-84.87, 36.07", "-84.87 36.07", "-75.5, 40.1"])
def test_lon_lat_pasted_for_an_eastern_spot_isnt_saved_as_antarctica(text):
    got = _parse(text)
    assert got is None or "error" in got or got["lat"] > 0, got


# FAILS (Low): the list row and the label of a rule-of-thumb state read like an agency date. Kentucky's Nov 15 comes
# from the author's own "Upper South rule of thumb" (no Kentucky data), yet says "estimate", where Tennessee's
# studied date says "rough estimate".
@pytest.mark.parametrize("code", ["KY", "MO", "OK", "WV", "MD", "DE"])
def test_a_rule_of_thumb_date_is_called_rough(code):
    d = rut.describe(code)
    assert d["confidence"] == "rough", (code, d["confidence"])
