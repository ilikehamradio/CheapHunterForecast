"""What the cameras saw, as plain counts (webapp/deertimes.js): the share is the count's own, junk never becomes a
number or "no camera", and a server without `odds` keeps the best-sit cards."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[1] / "src/chforecast/webapp"
APP, CSS, INDEX = ((WEB / f).read_text() for f in ("app.js", "app.css", "index.html"))

JS = r"""
globalThis.window = globalThis; require(PLAIN); require(WHERE); const T = window.chfTimes;
const part = o => ({start: "2026-12-27T06:30:00", end: "2026-12-27T08:30:00", hits: 7, days: 18, pct: 44, low: 20, high: 55, basis: "Deer <b>came</b>.", trend: "steady", property_id: 1, property: "West <Fork>", ...o});
const eve = o => part({start: "2026-12-27T15:00:00", end: "2026-12-27T17:00:00", hits: 1, trend: "down", trend_basis: "1 of 18, 12 of 21 before.", ...o});
const r = (d, visits, running, o) => ({date: "2026-12-" + d, light_start: "2026-12-" + d + "T06:25:00", light_end: "2026-12-" + d + "T17:05:00", running: running === undefined ? [[0, 24]] : running, visits: visits || [], ...o});
const v = (d, t, daylight) => ({ts: "2026-12-" + d + "T" + t + ":00", daylight});
const day = (d, o) => ({date: "2026-12-" + d, light_start: "2026-12-" + d + "T06:25:00", light_end: "2026-12-" + d + "T17:05:00", temp_low: 31, temp_high: 40, sky: "Cloudy", wind_mph: 5, wind_dir: "NW", flag: null, ...o});
const hr = (t, o) => ({ts: "2026-12-27T" + t + ":00:00", temp_f: 30.4, cloud_pct: 90, precip_in: 0, wind_mph: 5.2, wind_dir: "NW", moon: "Waning gibbous", ...o});
const m = {odds: {morning: part(), midday: part({hits: 4}), evening: eve()}, odds_note: "Mornings <i>are</i> better.", odds_reason: null}, rows = T.parts(m.odds), now = Date.UTC(2026, 11, 27, 9);
const c = T.chart([r("25", [], []), r("26", [v("26", "06:38", true), v("26", "06:45", true), v("26", "07:00", true), v("26", "23:24", false)], [[0, 17]]), r("24", [], [[0, 6], [14, 24]]), r("23", [], "x")], "All deer");
const w = T.week([day("28", {temp_low: null, temp_high: 36, wind_mph: 0}), day("27"), day("27", {sky: "Rain"}), day("26"), null, day("29", {temp_low: "x", temp_high: {}, sky: 4, wind_mph: "5", light_end: "x"}), day("30", {wind_dir: "up", flag: "<b>"})], now);
console.log(JSON.stringify({
  has: [undefined, {}, {odds: null}, {odds: []}, {odds: "x"}, m].map(T.has), rows: rows.map(x => [x.name, x.time, x.share, x.count, x.trend]), behind: rows.map(x => x.behind),
  bad: [{hits: 19}, {hits: "7"}, {hits: -1}, {days: 0}, {start: "x"}, {end: null}].map(o => T.parts({morning: part(o)}).length), ends: T.parts({morning: part({hits: 0}), evening: eve({hits: 18})}).map(x => x.share),
  mid: [T.midday(m.odds, "All deer"), T.midday({midday: "x"}), T.midday({midday: null})],
  closed: T.movingHtml(m, rows, null, true, "All deer"), open: T.movingHtml(m, rows, "morning", false, "All deer"), none: T.movingHtml({odds: {}, odds_reason: "No count yet: <5> days."}, [], null, false, "Buck"),
  labels: c.map(d => d.label), nones: c.map(d => d.none), off: c.map(d => d.off), lanes: c[0].dots.map(d => [d.lane, d.day]), said: c.map(d => d.said), sum: T.summary(c, "All deer"), html: T.chartHtml(c, "All deer", "Sat, Dec 26, 6:38 AM"),
  hide: [undefined, null, [], "x", [null, {}, {date: "2026-02-30"}]].map(x => T.chart(x)), quiet: T.chartHtml(T.chart([r("26"), r("25", [], [])]), "Buck", ""), off14: T.empty(T.chart([r("26", [], [])])),
  last: [{ts: "2026-12-23T06:38:00", property_id: 1}, null, {}, {ts: 5}, "x"].map(T.lastDaylight), week: w.map(x => [x.date.slice(8), x.weather, x.light]), wh: T.weekHtml(w),
  hours: T.hours([{hour: 5, hits: 9, days: 20}, {hour: 6, hits: 5, days: 20}, {hour: 7, hits: 6, days: 20}, {hour: 8, hits: 2, days: 20}, {hour: 9, hits: 21, days: 20}, null], [6.4, 10]).map(h => [h.label, h.count, h.top]),
  nohours: [undefined, null, [], "x", [{hour: 7, hits: 1, days: 0}]].map(x => T.hours(x, [6, 9])), dayw: T.weather([hr("06"), hr("07", {wind_dir: null}), hr("08", {temp_f: "x", wind_mph: null}), null], "2026-12-27", [6.4, 9]), moon: [T.moon([hr("06")], "2026-12-27"), T.moon("x", "y")],
  opened: T.dayHtml(w[0], {prev: null, next: w[1], moon: "full <moon>", weather: T.weather([hr("06")], "2026-12-27", [6.4, 9]), hours: T.hours([{hour: 7, hits: 6, days: 20}], [6.4, 9]), feeder: "drops 7am"}, "All deer"),
  best: [[3, 1, 1, null, 4], ["1", 2, -1, 5, 1.5], [null, null], [2, 2], [1, null]].map(q => { const x = T.bestFirst(T.week(q.map((rank, i) => day(String(27 + i), {rank})), now)); return x && x.map(r => [r.date.slice(8), r.rank]); }),
  orders: [["day", 2, 1], ["best", 2, 1], [null, 2, 1], ["junk", 2, 1], ["best", null, null], ["best"]].map(([k, a, b]) => T.weekHtml(T.week([day("27", a === undefined ? {} : {rank: a}), day("28", b === undefined ? {} : {rank: b})], now), k)),
  thru: ["2026-12-26", null, "2026-02-30"].map(T.through), titles: [T.title("All deer"), T.title("Turkey"), T.timesTitle("Buck")],
}));""".replace("PLAIN", json.dumps(str(WEB / "plain.js"))).replace("WHERE", json.dumps(str(WEB / "deertimes.js")))


@pytest.fixture(scope="module")
def o():
    if shutil.which("node") is None:
        pytest.skip("needs node")
    return json.loads(subprocess.run(["node", "-e", JS], capture_output=True, text=True, check=True).stdout)


def test_the_share_is_the_counts_own_and_the_range_shows_only_in_an_opened_row(o):
    assert o["has"] == [False] * 5 + [True]
    assert o["rows"] == [["Morning", "6:30–8:30 AM", 39, "7 of 18 mornings", ""], ["Evening", "3–5 PM", 6, "1 of 18 evenings", "down"]]
    assert o["behind"][0][1] == "It could be anywhere from 20% to 55% over the long run." and "12 of 21 before." in o["behind"][1][1]
    assert o["bad"] == [0] * 6 and o["ends"] == [100, 0]
    assert o["mid"] == ["Midday: deer on 4 of 18 days", "", ""]
    assert "20%" not in o["closed"] and "20% to 55%" in o["open"] and o["open"].count('aria-expanded="true"') == 1
    assert "Mornings &lt;i&gt;" in o["closed"] and "West &lt;Fork&gt;" in o["closed"] and "Deer &lt;b&gt;" in o["open"] and "West" not in o["open"]
    assert not re.search(r"chance|odds|forecast", o["closed"] + o["open"], re.I)
    assert o["none"] == '<p class="mvreason">No count yet: &lt;5&gt; days.</p>'


def test_the_chart_says_no_camera_only_when_none_ran(o):
    assert o["labels"] == ["Sat 26", "Fri 25", "Thu 24", "Wed 23"] and o["nones"] == [False, True, False, False]
    assert o["off"] == [[], [], [[6, 14]], []]          # the newest day's last hours may still be to come
    assert o["lanes"] == [[0, True], [-1, True], [1, True], [0, False]]   # close visits, each on a line of its own
    assert o["said"][0] == "Sat, Dec 26: 4 deer visits, 3 in daylight (6:38 AM, 6:45 AM, 7:00 AM)"
    assert o["said"][1:3] == ["Fri, Dec 25: no camera running", "Thu, Dec 24: no deer seen, a camera ran only part of the day"]
    assert o["sum"] == "4 deer visits in the last 14 days, 3 of them in daylight. No camera ran on 1 day."
    assert o["html"].count('class="dtrow"') == 4 and o["html"].count("no camera running</span>") == 1 and "Last deer in daylight: <b>Sat, Dec 26, 6:38 AM</b>" in o["html"]
    # nothing sent (a share key without the season log): no chart, not "no camera"; nothing seen: said so
    assert o["hide"] == [None] * 5
    assert o["quiet"] == '<p class="dtempty">No buck on the cameras in the last 14 days.</p>' and o["off14"] == "No camera ran in the last 14 days."
    assert o["last"] == ["Wed, Dec 23, 6:38 AM", "", "", "", ""]


def test_the_days_carry_weather_wind_and_light_only(o):
    lt = "6:25 AM – 5:05 PM"
    assert o["week"] == [["27", "31–40°F · cloudy · wind NW 5 mph", lt], ["28", "36°F · cloudy · calm", lt], ["29", "", ""], ["30", "31–40°F · cloudy · wind 5 mph", lt]]
    assert o["wh"].count("<button") == 4 and o["wh"].count("data-wd") == 4 and "%" not in o["wh"] and "&lt;b&gt;" in o["wh"]
    assert o["thru"] == ["Counted from photos through Dec 26.", "", ""]
    assert o["titles"] == ["When deer are moving · All deer", "When animals are moving · Turkey", "Buck times, last 14 days"]


def test_best_first_is_a_rough_order_with_no_percentages(o):
    assert o["best"] == [[["28", 1], ["29", 1], ["27", 3], ["31", 4], ["30", None]], [["28", 1], ["30", 2], ["27", None], ["29", None], ["31", None]]] + [None] * 3
    by_day, best, *other, flat, old = o["orders"]
    assert by_day == other[0] == other[1] and "warank" not in by_day and "rough guess" not in by_day
    assert by_day.index('data-wd="2026-12-27"') < by_day.index('data-wd="2026-12-28"') and 'data-order="day" aria-pressed="true"' in by_day
    assert best.index('data-wd="2026-12-28"') < best.index('data-wd="2026-12-27"') and best.count("warank") == 2 and 'data-order="best" aria-pressed="true"' in best
    assert "A rough guess from the temperature and time of year." in best and "%" not in best
    assert "No day stands out" in flat and "warank" not in flat and flat.index('data-wd="2026-12-27"') < flat.index('data-wd="2026-12-28"')
    assert "data-order" not in old                       # an older server doesn't rank them
    assert 'store.set("dayorder", b.dataset.order)' in APP and 'T.weekHtml(list, store.get("dayorder"))' in APP


def test_an_opened_day_is_facts_only(o):
    assert o["hours"] == [["6 AM", "5 of 20 days", True], ["7 AM", "6 of 20 days", True], ["8 AM", "2 of 20 days", False], ["9 AM", "no camera", False]]
    assert o["nohours"] == [None] * 5 and o["moon"] == ["waning gibbous", ""]
    assert [[w["label"], w["temp"], w["sky"], w["wind"]] for w in o["dayw"]] == [["6 AM", "30°F", "cloudy", "NW 5 mph"], ["7 AM", "30°F", "cloudy", "5 mph"]]
    h = re.sub(r'style="[^"]*"', "", o["opened"])
    assert "Deer by hour, last 3 weeks" in h and "6 of 20 days" in h and "full &lt;moon&gt;" in h and "drops 7am" in h and "disabled>‹ Prev" in h
    assert not re.search(r"%|chance|odds|usual|quiet", h)
    assert "if (weekFacts) { renderFactDay(); return; }" in APP


def test_it_is_wired_in_and_older_servers_keep_the_cards():
    assert INDEX.index("static/deertimes.js") < INDEX.index("static/app.js") and "check your state’s regulations" in INDEX
    week = APP[APP.index("function renderWeek() {"):APP.index("const cap = s =>")]
    assert "if (window.chfTimes.has(facts)) { renderFacts(facts); return; }" in week and "Best sits for " in week
    # a share key without the season log gets no chart, whatever a server sends (CLAUDE.md, rule 7)
    assert 'const draw = can("activity") ? T.chart(m.recent, name) : null' in APP
    assert ".mvnum{flex:0 1 auto;max-width:50%;text-align:right}" in CSS and ".mvbody,.wabody{flex:1;min-width:0;overflow-wrap:anywhere}" in CSS
