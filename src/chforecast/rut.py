"""A property's typical peak of the rut, from its location, offline.

The server carries a small table (data/rut_presets.json): one typical peak-breeding date per US state and Canadian
province, from state wildlife agencies and rules of thumb (docs/data-sources.md, "Rut dates"). The state is found
from the property's latitude and longitude with a bundled public-domain US Census state outline
(data/us_states.json.gz, built by tools/build_us_states.py); Canada is a rough outline north of the border, split
into provinces by simple lines. Mexico and everywhere else have no date.
Nothing about the location leaves the server.

Each property stores its date (properties.rut_peak), where it came from (rut_source: "preset" from this table,
"manual" set by the owner, "" none) and the table's value (rut_preset, for "Reset to typical") with the region it
was for (rut_region). Every value is an estimate: the owner fine-tunes it.
"""
from __future__ import annotations

import gzip
import json
import logging
import math
from datetime import date
from functools import lru_cache
from importlib import resources

BORDER_KM = 1.5      # this close to the hand-drawn Canada or Mexico line, that line decides, not the rounded state outline
OFFSHORE_KM = 50     # outside every state, Canada and Mexico: the nearest state up to this far (an island, a bad tap)
MEDIUM = {"pgc", "vdwr", "scdnr"}  # one statewide date published by the state's own agency, read first-hand
RULES = {"northern", "upper_south"}   # a rule of thumb, not a date published for that state: a rough estimate
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
TABLE_PROBLEM = ("The server’s list of typical rut dates couldn’t be read. Enter your own date, and update or "
                 "reinstall the server to get it back.")
TUNE = "Change it to match what you see."

log = logging.getLogger(__name__)


def _read(name: str) -> bytes:
    return resources.files("chforecast").joinpath("data/" + name).read_bytes()


@lru_cache(maxsize=1)
def table() -> dict:
    """The table of typical dates. A missing or damaged file gives an empty table with "problem" set (said in plain
    words on the Properties card): never a crash, never a made-up date."""
    try:
        d = json.loads(_read("rut_presets.json").decode("utf-8"))
        if not isinstance(d, dict) or not isinstance(d.get("regions"), dict) or not d["regions"]:
            raise ValueError("no regions")
        regions = {k: v for k, v in d["regions"].items() if isinstance(v, dict) and isinstance(v.get("name"), str)}
        sources = {k: v for k, v in (d.get("sources") or {}).items() if isinstance(v, dict) and isinstance(v.get("name"), str)}
        return {"regions": regions, "sources": sources, "version": d.get("version"), "problem": None}
    except Exception as e:      # noqa: BLE001 (any damage to the file ends the same way)
        log.error("rut dates: data/rut_presets.json can't be read (%s): no typical rut dates until it's back", e)
        return {"regions": {}, "sources": {}, "version": None, "problem": TABLE_PROBLEM}


@lru_cache(maxsize=1)
def _states() -> tuple[int, list]:
    """The state outlines; damaged or missing: none (every location then reads as outside the table)."""
    try:
        d = json.loads(gzip.decompress(_read("us_states.json.gz")))
        scale, states = int(d["scale"]), list(d["states"])
        if scale <= 0 or not states:
            raise ValueError("empty")
        return scale, states
    except Exception as e:      # noqa: BLE001
        log.error("rut dates: data/us_states.json.gz can't be read (%s): no typical rut dates until it's back", e)
        return 1, []


def problem() -> str | None:
    """A plain sentence when the built-in files can't be read, else None."""
    return table()["problem"] or (None if _states()[1] else TABLE_PROBLEM)


def pretty(md: str | None) -> str | None:
    """'11-12' -> 'Nov 12'."""
    md = valid_md(md)
    return f"{MONTHS[int(md[:2]) - 1]} {int(md[3:])}" if md else None


def loose_md(v) -> str | None:
    """A date an older copy stored loosely ("11-5", " 11-05 ") as 'MM-DD'; anything else None."""
    if not isinstance(v, str) or not v.isascii():
        return None
    a, sep, b = v.strip().partition("-")
    if not sep or not (a.isdigit() and b.isdigit()) or len(a) > 2 or len(b) > 2:
        return None
    return valid_md(f"{int(a):02d}-{int(b):02d}")


def valid_md(v) -> str | None:
    """'MM-DD' if v is a real month and day (Feb 29 allowed: it is used as Feb 28 in other years), else None."""
    if not isinstance(v, str) or len(v) != 5 or v[2] != "-" or not (v.isascii() and (v[:2] + v[3:]).isdigit()):
        return None
    try:
        date(2000, int(v[:2]), int(v[3:]))      # a leap year, so 02-29 passes
    except ValueError:
        return None
    return v


def _inside(x: float, y: float, rings) -> bool:
    c = False
    for r in rings:
        n = len(r) // 2
        ax, ay = r[-2], r[-1]
        for i in range(n):
            bx, by = r[2 * i], r[2 * i + 1]
            if (by > y) != (ay > y) and x < (ax - bx) * (y - by) / (ay - by) + bx:
                c = not c
            ax, ay = bx, by
    return c


def _seg_km(lat, lon, a, b, c, d) -> float:
    """Distance in km from (lat, lon) to the segment (a, b)-(c, d), all in degrees (lon, lat order for points)."""
    k = math.cos(math.radians(lat))
    px, py = lon * k, lat
    x1, y1, x2, y2 = a * k, b, c * k, d
    dx, dy = x2 - x1, y2 - y1
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy)) * 111.2


def _nearest_state(lat, lon, limit_km) -> str | None:
    scale, states = _states()
    pad = limit_km / 111.2 / max(0.2, math.cos(math.radians(lat))) * scale
    best, code = limit_km, None
    x, y = lon * scale, lat * scale
    for st, _, (x0, y0, x1, y1), rings in states:
        if not (x0 - pad <= x <= x1 + pad and y0 - pad <= y <= y1 + pad):
            continue
        for r in rings:
            for i in range(0, len(r), 2):
                j = (i + 2) % len(r)
                dkm = _seg_km(lat, lon, r[i] / scale, r[i + 1] / scale, r[j] / scale, r[j + 1] / scale)
                if dkm < best:
                    best, code = dkm, st
    return code


def _near_line(lat, lon, flat, km) -> bool:
    """Within km of a closed line (flat [lon, lat, ...])."""
    n = len(flat)
    return any(_seg_km(lat, lon, flat[i], flat[i + 1], flat[(i + 2) % n], flat[(i + 3) % n]) <= km
               for i in range(0, n, 2))


# Canada: north of a line along the US border, closed far out at sea (west of Haida Gwaii and south of Alaska's
# panhandle, which is inside it: the state outline wins there). The line runs along the 49th and 45th parallels and
# the border rivers, and through the middle of the Great Lakes (flat [lon, lat, ...]). It is right to about a mile,
# closer at the border towns; next to it (BORDER_KM) it decides, since the rounded state outline spills over rivers.
CANADA = [-141.0, 84.0, -141.0, 54.4, -134.0, 54.4, -134.0, 51.5, -129.5, 49.5, -125.5, 48.5, -124.73, 48.5,
          -124.0, 48.27, -123.2, 48.25, -123.12, 48.42, -123.25, 48.69, -123.0, 48.83, -123.32, 49.0,
          -95.153, 49.0, -95.153, 49.38, -94.95, 49.37, -94.82, 49.3, -94.69, 49.0, -94.69, 48.83,     # Lake of the Woods
          -94.6, 48.7, -94.0, 48.62, -93.47, 48.6, -93.4, 48.608, -92.95, 48.6, -92.5, 48.4, -92.0, 48.3, -91.5, 48.03,  # Rainy River, the border lakes
          -90.8, 48.07, -89.9, 47.98, -89.62, 47.99, -89.34, 47.97, -88.37, 48.3, -84.86, 46.89,          # Lake Superior
          -84.6, 46.5, -84.36, 46.5, -84.12, 46.52, -84.11, 46.25, -83.9, 46.06, -83.6, 46.12,            # St. Marys River
          -83.47, 46.05, -83.44, 45.9, -82.5, 45.34, -82.12, 43.6, -82.4, 43.05, -82.416, 43.0, -82.418, 42.96, -82.47, 42.9,                        # Lake Huron
          -82.485, 42.8, -82.495, 42.72, -82.535, 42.62, -82.58, 42.58, -82.68, 42.52, -82.75, 42.45,     # St. Clair River and lake
          -82.95, 42.34, -83.0, 42.327, -83.045, 42.322, -83.075, 42.312, -83.105, 42.28, -83.13, 42.24,  # Detroit River
          -83.13, 42.03, -83.07, 41.96, -82.76, 41.7, -82.68, 41.675, -82.4, 41.68, -81.25, 42.2,         # Lake Erie
          -80.0, 42.35, -79.0, 42.78, -78.925, 42.87, -78.9, 42.9, -78.93, 42.95, -79.02, 42.99,          # Niagara River
          -79.03, 43.06, -79.065, 43.085, -79.065, 43.26, -79.2, 43.4, -78.7, 43.63, -76.8, 43.63,        # Lake Ontario
          -76.44, 44.1, -76.3, 44.2, -76.0, 44.33, -75.8, 44.43, -75.665, 44.59, -75.5, 44.705,           # St. Lawrence River
          -75.3, 44.83, -75.0, 44.97, -74.85, 45.005, -74.72, 45.0, -71.5, 45.01,                     # the 45th parallel
          -71.4, 45.22, -71.1, 45.27, -70.85, 45.22, -70.4, 45.72, -70.27, 45.93, -70.3, 46.1,            # the highlands
          -70.07, 46.4, -70.02, 46.7, -69.25, 47.44, -69.05, 47.28, -68.9, 47.17, -68.33, 47.355,         # St. Francis, St. John
          -67.95, 47.19, -67.8, 47.06, -67.8, 45.94, -67.76, 45.82, -67.45, 45.58, -67.47, 45.28,
          -67.34, 45.16, -67.3, 45.185, -67.28, 45.1915, -67.26, 45.19, -67.05, 45.1, -66.97, 44.87, -66.9, 44.6, -67.5, 43.0, -60.0, 40.0,              # St. Croix, the sea
          -50.0, 40.0, -50.0, 84.0]
# Mexico and the lands south of it: south of a line along the border. Outside the table (no date).
MEXICO = [-120.0, 32.4, -117.13, 32.534, -114.72, 32.718, -114.814, 32.494, -111.075, 31.332, -108.21, 31.332,
          -108.21, 31.784, -106.53, 31.784, -106.505, 31.757, -106.49, 31.745, -106.38, 31.745, -106.0, 31.4, -105.4, 30.86, -104.9, 30.6, -104.7, 30.2,
          -104.4, 29.57, -103.6, 29.16, -103.1, 28.99, -102.85, 29.25, -102.4, 29.77, -101.4, 29.78, -100.9, 29.33,
          -100.5, 28.7, -100.3, 28.25, -99.5, 27.5, -99.45, 27.0, -99.1, 26.4, -98.25, 26.07, -97.5, 25.88,
          -97.15, 25.96, -96.0, 25.96, -96.0, 5.0, -120.0, 5.0]
# the Ontario-Quebec line: up the Ottawa River to Lake Timiskaming ([lon, lat] going west), then due north
OTTAWA = [(-74.38, 45.57), (-74.62, 45.63), (-75.27, 45.58), (-75.70, 45.44), (-75.83, 45.375), (-76.3, 45.48),
          (-76.68, 45.585), (-76.9, 45.72), (-77.1, 45.85), (-77.5, 46.13), (-77.7, 46.2), (-78.3, 46.27),
          (-78.7, 46.33), (-79.115, 46.72), (-79.3, 47.1), (-79.45, 47.25), (-79.5, 47.4), (-79.517, 47.55)]
# Labrador (the mainland part of Newfoundland and Labrador), roughly
# Nova Scotia is south of this line (up the Bay of Fundy, across the isthmus, along Northumberland Strait), and
# Prince Edward Island north of the second one ([lon, lat] going east)
FUNDY = [(-66.4, 44.6), (-65.0, 45.3), (-64.5, 45.72), (-64.3, 45.84), (-64.05, 46.0), (-63.78, 46.02),
         (-63.45, 46.08), (-62.9, 45.93), (-62.4, 45.85), (-61.9, 46.1)]
STRAIT = [(-64.5, 46.85), (-64.15, 46.42), (-63.78, 46.24), (-63.45, 46.08), (-62.9, 45.93), (-62.4, 45.85),
          (-61.9, 46.1)]
LABRADOR = [-57.1, 51.4, -57.1, 52.0, -63.8, 52.0, -65.0, 52.1, -67.4, 52.9, -67.8, 54.0, -67.2, 55.0, -64.8, 56.2,
            -63.7, 58.9, -64.5, 60.0, -60.0, 60.0, -55.0, 53.0, -55.5, 51.4]


def _quebec(lat, lon) -> bool:
    """East of the Ontario-Quebec line."""
    if lon >= OTTAWA[0][0]:
        return True
    if lon <= OTTAWA[-1][0]:
        return False
    for (x1, y1), (x2, y2) in zip(OTTAWA, OTTAWA[1:]):
        if x2 <= lon <= x1:
            return lat > y1 + (y2 - y1) * (x1 - lon) / (x1 - x2)
    return False


def _line_lat(line, lon) -> float | None:
    """The latitude of a west-to-east line at lon; None outside its ends."""
    for (x1, y1), (x2, y2) in zip(line, line[1:]):
        if x1 <= lon <= x2:
            return y1 + (y2 - y1) * (lon - x1) / (x2 - x1)
    return None


def _canada(lat, lon) -> str | None:
    """A rough province for a point in Canada (the US is tested first). None: not Canada."""
    if not _inside(lon, lat, [CANADA]):
        return None
    if lat >= 60:
        return "CA-N"
    if lon < max(-120.0, -114.06 - (lat - 49) * 1.24):   # the BC-Alberta line follows the Rockies NW to 120 W
        return "BC"
    if lon < -110:
        return "AB"
    if lon < max(-102.0, -101.36 - (lat - 49) * 0.094):  # the Saskatchewan-Manitoba line steps west going north
        return "SK"
    if lon < -95.153 + max(0.0, lat - 52.84) * 1.54:     # north of 52.8 N the Manitoba-Ontario line runs NE
        return "MB"
    if _inside(lon, lat, [LABRADOR]) or lon > -59.8 and lat > 46.6:
        return "NL"
    if lon > -62.2 and 47.1 <= lat < 48.1:               # the Magdalen Islands
        return "QC"
    if lon > -69 and lat < 48.1:
        ns, pe = _line_lat(FUNDY, lon), _line_lat(STRAIT, lon)
        if lon > -61.9 or (lat < ns if ns is not None else lat < 44.6 and lon > -66.5):
            return "NS"
        if pe is not None and lat > pe:
            return "PE"
        return "NB"
    return "QC" if _quebec(lat, lon) else "ON"


def region_at(lat, lon) -> str | None:
    """The table's region code for a point (a US state, "NM-SW", a province), or None: nowhere in the table (no
    location, an impossible one, 0, 0, at sea, or outside the US and Canada). Within about a mile of a border the
    neighbor may be named (closer than that at the border towns)."""
    if isinstance(lat, bool) or isinstance(lon, bool):
        return None
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90 or abs(lon) > 180:
        return None
    scale, states = _states()
    if not states:
        return None
    x, y = lon * scale, lat * scale
    st = next((s for s, _, (x0, y0, x1, y1), rings in states
               if x0 <= x <= x1 and y0 <= y <= y1 and _inside(x, y, rings)), None)
    mexico, canada = _inside(lon, lat, [MEXICO]), _canada(lat, lon)
    if st is not None and (mexico and _near_line(lat, lon, MEXICO, BORDER_KM)
                           or canada and _near_line(lat, lon, CANADA, BORDER_KM)):
        st = None                                   # on the far bank of a border river the outline rounds off
    if st is None and mexico:
        return None
    st = st or canada or _nearest_state(lat, lon, OFFSHORE_KM)
    if st is None:
        return None
    for code, r in table()["regions"].items():      # a part of a state with its own value
        b = r.get("box")
        if b and r.get("state") == st and b[0] <= lon <= b[2] and b[1] <= lat <= b[3]:
            return code
    return st if st in table()["regions"] else None


def preset(lat, lon) -> dict:
    """The table's entry for a location: {"region", "region_name", "value" ("MM-DD" or None), "src", "source",
    "confidence", "varies", "note"}. region None: no location, or one outside the table."""
    code = region_at(lat, lon)
    return describe(code)


def describe(code: str | None) -> dict:
    r = table()["regions"].get(code or "")
    if r is None:
        return {"region": None, "region_name": None, "value": None, "src": None, "source": None, "source_url": None,
                "confidence": None, "varies": None, "note": None, "explained": False}
    src = table()["sources"].get(r.get("src") or "")
    value = valid_md(r.get("value"))
    varies = r.get("varies")
    varies = list(varies) if isinstance(varies, list) and len(varies) == 2 and all(valid_md(v) for v in varies) else None
    conf = None if value is None else "rough" if r.get("rough") or r.get("src") in RULES else "medium" if r.get("src") in MEDIUM and not varies else "low"
    return {"region": code, "region_name": r["name"], "value": value, "src": r.get("src"),
            "source": src["name"] if src else None, "source_url": (src or {}).get("url"),
            "confidence": conf, "varies": varies, "note": r.get("note") if isinstance(r.get("note"), str) else None,
            "explained": bool(r.get("rough"))}     # its own note says why it is rough


def _words(peak, source, d, located: bool) -> tuple[str, str | None]:
    """The card's words for a property's rut date: (label, advice)."""
    name = d["region_name"]
    if peak and source == "manual":
        kind = "a rough estimate" if d["confidence"] == "rough" else "an estimate"
        return "your own date", (f"Typical for {name}: {pretty(d['value'])}, {kind}." if d["value"] else None)
    if peak and source == "preset" and name:
        # one short line: why it is rough (its own note, or the rule of thumb), then what to do
        why = None if d["confidence"] != "rough" or d["explained"] else "Rough estimate from a rule of thumb" + (
            "." if d["note"] else f", not a date published for {name}.")
        kind = "rough estimate" if d["confidence"] == "rough" else "estimate"
        return f"typical for {name}, {kind}", " ".join(x for x in (why, d["note"], TUNE) if x)
    if peak:
        return "estimate", None
    if problem():
        return "enter yours", problem()
    if not located:
        return "no date yet", "Set this property’s location to get a typical date, or enter your own."
    if name and (d["note"] or "").startswith("The rut there "):     # months apart inside the state: the range says why
        return "enter yours", d["note"].replace("The rut there ", f"The rut in {name} ", 1)
    if name:
        return "enter yours", f"No typical date for {name}. " + (d["note"] or "Enter your own date.")
    return "enter yours", ("No typical date outside the United States and Canada. Check the location, or enter your "
                           "own date.")


def info(row, located: bool | None = None) -> dict:
    """What the Properties card shows about a stored property row (rut_peak, rut_source, rut_preset, rut_region).
    located: whether the property has its own location; default: read from the row."""
    keys = row.keys() if hasattr(row, "keys") else row
    get = (lambda k: row[k] if k in keys else None)
    if located is None:
        located = get("lat") is not None and get("lon") is not None
    d = describe(get("rut_region") or None)
    peak, source = valid_md(get("rut_peak")), get("rut_source") or ""
    label, advice = _words(peak, source, d, located)
    return {"peak": peak, "peak_text": pretty(peak), "source": source if peak else "",
            "preset": valid_md(get("rut_preset")), "preset_text": pretty(get("rut_preset")),
            "region": d["region"], "region_name": d["region_name"],
            "from": d["source"], "from_url": d.get("source_url"), "confidence": d["confidence"],
            "varies": d["varies"], "note": d["note"], "label": label, "advice": advice, "problem": problem()}


def apply(con, property_id: int) -> bool:
    """Look up a property's typical date from its own location (never a borrowed one: the server's, or the middle of
    its cameras, may be in another state) and store it: rut_preset and rut_region always; the date itself too unless the owner set one (rut_source
    "manual"). True if rut_peak changed (so the forecast's self-check runs again). With the built-in table
    unreadable nothing is touched: the dates already stored stay."""
    r = con.execute("SELECT lat, lon, rut_peak, rut_source FROM properties WHERE property_id = ?",
                    (property_id,)).fetchone()
    if r is None or problem():
        return False
    own = r["lat"] is not None and r["lon"] is not None
    p = preset(r["lat"], r["lon"]) if own else describe(None)
    peak, source = r["rut_peak"] or "", r["rut_source"] or ""
    if source != "manual" or not valid_md(peak):     # (a "manual" date that isn't a date counts as none)
        peak, source = (p["value"], "preset") if p["value"] else ("", "")
    con.execute("UPDATE properties SET rut_preset = ?, rut_region = ?, rut_peak = ?, rut_source = ? "
                "WHERE property_id = ?", (p["value"] or "", p["region"] or "", peak, source, property_id))
    return peak != (r["rut_peak"] or "")


def apply_all(con) -> bool:
    """Every property's typical date again, from its own location: at start-up (an upgrade, a newer table). True if
    any date changed."""
    changed = False
    for (pid,) in con.execute("SELECT property_id FROM properties").fetchall():
        changed |= apply(con, pid)
    return changed
