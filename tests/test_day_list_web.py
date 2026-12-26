"""The coming days under Best sits (webapp/daylist.js): one line a day with the % and its margin; junk never becomes a
number, and a server without `days` keeps the cards."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[1] / "src/chforecast/webapp"
APP, CSS, INDEX = ((WEB / f).read_text() for f in ("app.js", "app.css", "index.html"))

JS = r"""
globalThis.window = globalThis; require(WHERE); const D = window.chfDays, now = Date.UTC(2026, 11, 26, 20);
const day = (d, o) => ({date: "2026-12-" + d, start: "2026-12-" + d + "T07:00:00", end: "2026-12-" + d + "T09:00:00", pct: 24, margin: 15, rank: 1,
  basis: "Deer came 7–9 AM on 7 of the last 28 days your cameras ran.", temp: 38, wind: 6, sky: "Mostly cloudy", property_id: 1, property: "West <Fork>", ...o});
const L = a => D.lines(a, now), two = L([day(27, {pct: 25, rank: 2}), day(28, {pct: 35, rank: 1})]), m = {days_note: "No day <b>stands</b> out.", days_through: "2026-12-26"};
console.log(JSON.stringify({
  old: [undefined, null, "x", {}].map(L), empty: L([]),
  one: L([day(27, {start: "2026-12-27T06:30:00", end: "2026-12-27T08:30:00", pct: 35})])[0],
  noon: L([day(27, {start: "2026-12-27T11:00:00", end: "2026-12-27T13:00:00"})])[0].time,
  wide: L([day(27, {pct: 28, margin: 36, basis: null})])[0].opened,
  junk: ["24", 0, 100, -3, 24.5, null, {}, true].map(pct => L([day(27, {pct})])[0]).map(r => [r.pct, r.margin, r.rank, r.opened]),
  margins: ["15", 0, 99, 2.5, null].map(margin => L([day(27, {margin})])[0].margin),
  other: [{start: "2026-12-27T15:30:00", end: "2026-12-27T17:30:00", pct: 5, margin: 8}, null, "x", {}, {start: "2026-12-27T15:30:00", end: "2026-12-27T17:30:00", pct: "5", margin: 8},
    {start: "2026-12-28T15:30:00", end: "2026-12-28T17:30:00", pct: 5, margin: 8}, {start: "2026-12-27T15:30:00", end: null, pct: 5, margin: 8}].map(other => L([day(27, {other})])[0].other),
  morning: L([day(27, {start: "2026-12-27T15:00:00", end: "2026-12-27T17:00:00", other: {start: "2026-12-27T06:30:00", end: "2026-12-27T08:30:00", pct: 5, margin: 8}})])[0].other,
  days: L([null, "x", {}, day(28, {date: "2026-12-29"}), day(26), {...day(27), start: "2026-02-30T07:00:00"}, day(31), day(30), day(30, {pct: 90}), day(29, {end: null}), day(27),
    ...[1, 2, 3, 4].map(d => ({...day(27), date: "2027-01-0" + d, start: "2027-01-0" + d + "T07:00:00", end: "x"}))]).map(r => r.date.slice(5) + " " + r.pct),
  ranks: [i => [4, 1, null, 1, 3][i], () => "x"].map(f => D.inOrder(L([20, 35, null, 35, 28].map((pct, i) => day(27 + i, {pct, rank: f(i)}))), "best").map(r => [r.date.slice(8), r.rank])),
  by: D.html(m, two, "day", "All deer", true), best: D.html(m, two, "best", "Buck", false, new Set(["2026-12-28"]), "2026-12-28"),
  reason: D.html({days_reason: "No % yet: <5> days."}, L([day(27, {pct: null})]), "day", "All deer", false), means: ["Any animal", "Otter"].map(D.means), thru: ["2026-02-30", null, 5].map(D.through),
}));""".replace("WHERE", json.dumps(str(WEB / "daylist.js")))


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_days_are_checked_and_said_in_plain_words():
    o = json.loads(subprocess.run(["node", "-e", JS], capture_output=True, text=True, check=True).stdout)
    assert o["old"] == [None] * 4 and o["empty"] == []
    one = o["one"]
    assert (one["day"], one["time"], one["weather"]) == ("Sun, Dec 27", "6:30–8:30 AM", "38°F · mostly cloudy · light wind")
    assert (one["pct"], one["margin"]) == (35, "give or take 15%") and o["noon"] == "11 AM–1 PM"
    assert one["opened"].startswith("35%, give or take 15%. That means somewhere from 20% to 50%. Deer came")
    assert o["wide"] == "28%, give or take 36%. That means somewhere from 1% to 64%."   # as sent, the ends inside 1 to 99
    assert o["junk"] == [[None, "", None, ""]] * 8 and o["margins"] == [""] * 5
    assert o["other"] == ["Evening, 3:30–5:30 PM: 5%, give or take 8%"] + [""] * 6 and o["morning"] == "Morning, 6:30–8:30 AM: 5%, give or take 8%"
    assert o["days"] == ["12-27 24", "12-29 24", "12-30 24", "12-31 24", "01-01 24", "01-02 24", "01-03 24"]
    assert o["ranks"] == [[["28", 1], ["30", 1], ["31", 3], ["27", 4], ["29", None]]] * 2
    assert o["by"].index("25%") < o["by"].index("35%") and "dlrank" not in o["by"] and "West &lt;Fork&gt;" in o["by"]
    assert "No day &lt;b&gt;" in o["by"] and "The chance a deer comes by a camera in those 2 hours." in o["by"] and "Counting photos through Dec 26." in o["by"]
    assert o["best"].index("35%") < o["best"].index("25%") and '<span class="vh">Number </span>1' in o["best"] and "West" not in o["best"]
    # a day the grid can't open says its words under its own row
    assert o["best"].count("aria-expanded") == 1 and "somewhere from 20% to 50%" in o["best"] and "a buck comes" in o["best"]
    assert o["reason"] == '<p class="note daysreason">No % yet: &lt;5&gt; days.</p>'
    assert ["an animal" in o["means"][0], "an otter" in o["means"][1]] == [True, True] and o["thru"] == [""] * 3


def test_the_list_is_wired_in_and_the_cards_stay_for_older_servers():
    assert INDEX.index("static/daylist.js") < INDEX.index("static/app.js")
    assert "const top = sits || serverSits(m, weeks) || weeks" in APP and "if (rows) renderDays(m, rows, sits, multi);\n  else morph($(\"best\")" in APP
    assert 'store.set("dayorder", b.dataset.order); renderDays(' in APP   # remembered; the grid isn't drawn again
    assert ".dlchance{flex:none;max-width:45%;text-align:right}" in CSS and ".dlbody{flex:1;min-width:0;overflow-wrap:anywhere}" in CSS
