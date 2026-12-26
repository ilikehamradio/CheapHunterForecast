"""A property's typical rut date from its location (rut.py): the offline lookup, the API, upgrades, and every kind of
bad, incomplete and missing data. Each case ends in a plain message or a clear "no date": never a crash, never a
silent wrong date. The coordinates are round numbers inside a state or province, and public demo spots."""
import gzip
import json
import math
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from chforecast import db, rut
from chforecast.api import create_app
from tests.oldschema import drop_columns

H = {"X-API-Token": "test-token"}
TN = {"lat": 36.07, "lon": -84.87}          # the demo spot: Tennessee, typical date Nov 15
GILA = {"lat": 33.30, "lon": -108.45}       # the other demo spot: southwestern New Mexico (Coues deer), Jan 10


@pytest.fixture
def client(service):
    return TestClient(create_app(service))


@pytest.fixture(autouse=True)
def fresh_tables():
    rut.table.cache_clear()
    rut._states.cache_clear()
    yield
    rut.table.cache_clear()
    rut._states.cache_clear()


def add(client, name="Ridge", **loc):
    r = client.post("/api/v1/properties", headers=H, json={"name": name, **loc})
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------------ the table itself

def test_the_table_has_every_state_and_province_and_only_real_dates():
    t = rut.table()
    assert t["problem"] is None and rut.problem() is None
    states = {s[0] for s in rut._states()[1]}
    assert len(states) == 52 and states <= set(t["regions"])          # 50 states, DC, Puerto Rico
    assert {"BC", "AB", "SK", "MB", "ON", "QC", "NB", "NS", "PE", "NL", "CA-N"} <= set(t["regions"])
    for code, r in t["regions"].items():
        assert r["name"], code
        if r.get("value") is None:
            assert r.get("note"), code                                # no date: the card says why
        else:
            assert rut.valid_md(r["value"]) and r["src"] in t["sources"], code
        if r.get("varies"):
            assert all(rut.valid_md(v) for v in r["varies"]), code
    # every source is named; the ones with a page link to it; no commercial aggregator is a source
    for k, src in t["sources"].items():
        assert src["name"] and src["detail"], k
        assert not src.get("url") or src["url"].startswith("https://"), k
    # the user's decisions: Louisiana has no value (its site turns automated requests away), Arkansas is flagged
    assert t["regions"]["LA"]["value"] is None and t["regions"]["AR"].get("rough") is True


@pytest.mark.parametrize("lat,lon,want", [
    (36.07, -84.87, "TN"), (33.30, -108.45, "NM-SW"), (35.1, -106.0, "NM"), (33.5, -112.0, "AZ"),
    (31.0, -92.0, "LA"), (34.8, -92.3, "AR"), (31.0, -99.0, "TX"), (32.5, -86.8, "AL"), (32.6, -89.6, "MS"),
    (32.7, -83.4, "GA"), (28.5, -81.5, "FL"), (40.9, -77.8, "PA"), (37.5, -78.6, "VA"), (40.0, -89.2, "IL"),
    (44.6, -89.8, "WI"), (64.0, -150.0, "AK"), (19.6, -155.5, "HI"), (18.2, -66.4, "PR"),
])
def test_a_point_inside_a_state(lat, lon, want):
    assert rut.region_at(lat, lon) == want


@pytest.mark.parametrize("lat,lon,want", [
    # state borders: a few miles either side of the line
    (33.44, -94.00, "AR"), (33.44, -94.10, "TX"),          # the Arkansas-Texas line
    (35.12, -89.97, "TN"), (35.15, -90.25, "AR"),          # across the Mississippi
    (36.55, -84.87, "TN"), (36.68, -84.87, "KY"),          # the Tennessee-Kentucky line
])
def test_state_borders(lat, lon, want):
    assert rut.region_at(lat, lon) == want


def test_four_corners_is_one_of_the_four_states():
    for lat, lon in ((37.0, -109.045), (36.999, -109.046), (37.001, -109.044)):
        assert rut.region_at(lat, lon) in {"UT", "CO", "AZ", "NM", "NM-SW"}


@pytest.mark.parametrize("name,lat,lon,want", [
    ("Windsor, Ontario", 42.30, -83.02, "ON"),             # was named Michigan: same date, wrong label
    ("Amherstburg", 42.10, -83.10, "ON"), ("Sarnia", 42.97, -82.39, "ON"), ("Niagara Falls ON", 43.09, -79.08, "ON"),
    ("Fort Frances", 48.61, -93.40, "ON"), ("Sault Ste. Marie ON", 46.52, -84.33, "ON"),
    ("Pelee Island", 41.77, -82.65, "ON"), ("Cornwall", 45.02, -74.73, "ON"), ("Ottawa", 45.40, -75.70, "ON"),
    ("Gatineau", 45.48, -75.70, "QC"), ("Stanstead", 45.02, -72.10, "QC"), ("Montreal", 45.50, -73.57, "QC"),
    ("Emerson", 49.01, -97.21, "MB"), ("Coutts", 49.01, -111.96, "AB"), ("Regina", 50.45, -104.60, "SK"),
    ("Surrey", 49.05, -122.80, "BC"), ("Victoria", 48.43, -123.37, "BC"), ("Edmundston", 47.38, -68.33, "NB"),
    ("St. Stephen side", 45.22, -67.28, "NB"), ("Halifax", 44.65, -63.60, "NS"), ("Charlottetown", 46.24, -63.13, "PE"),
    ("St. John's", 47.56, -52.71, "NL"), ("Labrador City", 52.94, -66.91, "NL"), ("Whitehorse", 60.72, -135.05, "CA-N"),
    # and the American side of the same crossings stays American
    ("Detroit", 42.33, -83.05, "MI"), ("Port Huron", 42.97, -82.43, "MI"), ("Buffalo", 42.89, -78.87, "NY"),
    ("International Falls", 48.60, -93.41, "MN"), ("Calais side", 45.16, -67.28, "ME"), ("Isle Royale", 48.0, -88.9, "MI"),
    ("Point Roberts", 48.99, -123.06, "WA"), ("El Paso", 31.78, -106.44, "TX"),
])
def test_the_canadian_border_names_the_right_side(name, lat, lon, want):
    assert rut.region_at(lat, lon) == want, name


@pytest.mark.parametrize("name,lat,lon", [
    ("0, 0", 0, 0), ("mid Atlantic", 35.0, -50.0), ("mid Pacific", 30.0, -150.0), ("the Gulf, 100 km out", 28.0, -91.0),
    ("London", 51.5, -0.1), ("Mexico City", 19.4, -99.1), ("Ciudad Juarez", 31.70, -106.45), ("Tijuana", 32.50, -117.0),
    ("the North Pole", 90, 0), ("the South Pole", -90, 0), ("Sydney", -33.9, 151.2),
])
def test_oceans_and_other_countries_have_no_region(name, lat, lon):
    assert rut.region_at(lat, lon) is None, name
    p = rut.preset(lat, lon)
    assert p["region"] is None and p["value"] is None


def test_an_island_or_a_tap_just_offshore_still_gets_its_state():
    assert rut.region_at(24.56, -81.78) == "FL"          # the Florida Keys
    assert rut.region_at(41.28, -70.10) == "MA"          # an island off Massachusetts
    assert rut.region_at(30.20, -88.00) == "AL"          # a few miles off the Alabama coast


@pytest.mark.parametrize("lat,lon", [
    (None, None), (36.0, None), (None, -84.0), ("abc", "def"), ("", ""), ("36.07", "x"), (200, 10), (-91, 10),
    (10, 181), (10, -181), (float("nan"), 1.0), (1.0, float("nan")), (float("inf"), 0), (0, float("-inf")),
    (1e308, 1e308), ([], {}), (True, False), (object(), object()),
])
def test_junk_coordinates_are_no_region_never_a_crash(lat, lon):
    assert rut.region_at(lat, lon) is None
    assert rut.preset(lat, lon)["value"] is None


def test_coordinates_as_text_work_like_numbers():
    assert rut.region_at("36.07", "-84.87") == "TN"


@pytest.mark.parametrize("v,ok", [
    ("11-12", True), ("02-29", True), ("01-01", True), ("12-31", True),
    ("02-30", False), ("02-31", False), ("04-31", False), ("13-01", False), ("00-10", False), ("11-00", False),
    ("11-32", False), ("1-5", False), ("11/12", False), ("2026-11-12", False), ("", False), (None, False), (1112, False),
    ("ab-cd", False), ("11-1२", False), (" 11-12", False), ("11-12\n", False),
])
def test_valid_md(v, ok):
    assert rut.valid_md(v) == (v if ok else None)
    assert (rut.pretty(v) is not None) is ok


def test_pretty_dates():
    assert rut.pretty("11-12") == "Nov 12" and rut.pretty("01-07") == "Jan 7" and rut.pretty("02-29") == "Feb 29"


# ------------------------------------------------------------------ the words on the card

def row(**kw):
    return {"lat": 1.0, "lon": 1.0, "rut_peak": "", "rut_source": "", "rut_preset": "", "rut_region": "", **kw}


def test_labels_say_estimate_and_name_the_state():
    i = rut.info(row(rut_peak="11-15", rut_source="preset", rut_preset="11-15", rut_region="TN"))
    assert (i["peak_text"], i["label"], i["advice"]) == ("Nov 15", "typical for Tennessee, estimate", None)
    assert i["from"] == "Upper South rule of thumb" and i["problem"] is None


def test_arkansas_says_low_confidence():
    i = rut.info(row(rut_peak="11-17", rut_source="preset", rut_preset="11-17", rut_region="AR"))
    assert i["label"] == "typical for Arkansas, rough estimate" and i["confidence"] == "rough"
    assert i["advice"].startswith("Low confidence: this date comes from a press report")


@pytest.mark.parametrize("code", ["TX", "AL", "MS", "GA", "FL", "SC", "NC", "AR"])
def test_the_deep_south_and_texas_say_it_varies_by_county(code):
    d = rut.describe(code)
    i = rut.info(row(rut_peak=d["value"], rut_source="preset", rut_preset=d["value"], rut_region=code))
    assert f"The rut varies a lot by county in {d['region_name']} (" in i["advice"]
    assert i["advice"].endswith("fine-tune it for your spot.") and "estimate" in i["label"]


def test_louisiana_reads_enter_yours_with_where_to_look():
    i = rut.info(row(rut_region="LA"))
    assert i["peak"] is None and i["label"] == "enter yours"
    assert i["advice"].startswith("No typical date for Louisiana. ") and "enter your date" in i["advice"]


def test_no_location_and_outside_the_table_are_named():
    i = rut.info(row(lat=None, lon=None))
    assert i["label"] == "location needed" and "Add this property's location" in i["advice"]
    i = rut.info(row())
    assert i["label"] == "enter yours" and "outside the built-in table" in i["advice"]


def test_a_manual_date_says_so_and_shows_the_typical_one():
    i = rut.info(row(rut_peak="11-01", rut_source="manual", rut_preset="11-20", rut_region="TX"))
    assert (i["label"], i["advice"], i["preset_text"]) == ("your own date", "Typical for Texas: Nov 20, an estimate.", "Nov 20")


def test_junk_stored_values_read_as_no_date():
    for junk in ("junk", "13-45", "02-30", "11-1", None, 5):
        i = rut.info(row(rut_peak=junk, rut_source="manual", rut_preset=junk, rut_region="ZZ"))
        assert i["peak"] is None and i["peak_text"] is None and i["preset"] is None and i["source"] == ""
        assert i["label"] == "enter yours"
    assert rut.info({})["label"] == "location needed"                 # a row with nothing in it


# ------------------------------------------------------------------ the API

def test_a_new_property_gets_its_states_date(client):
    p = add(client, **TN)
    assert p["rut_peak"] == "11-15"
    r = p["rut"]
    assert (r["peak_text"], r["source"], r["preset"], r["region"], r["label"]) == \
        ("Nov 15", "preset", "11-15", "TN", "typical for Tennessee, estimate")
    g = add(client, "Gila", **GILA)["rut"]
    assert (g["peak_text"], g["label"]) == ("Jan 10", "typical for southwestern New Mexico, estimate")


@pytest.mark.parametrize("body,says", [
    ({}, "Every property needs its location: sunrise, sunset, the weather and the typical rut date come from it."),
    ({"lat": None, "lon": None}, "Every property needs its location"),
    ({"lat": 36.07}, "Give both the latitude and the longitude."),
    ({"lon": -84.87}, "Give both the latitude and the longitude."),
    ({"lat": 0, "lon": 0}, "0, 0 is in the ocean, not a hunting spot."),
    ({"lat": 200, "lon": 10}, "lat"), ({"lat": 10, "lon": -500}, "lon"), ({"lat": "abc", "lon": 1}, "lat"),
    ({"lat": [1], "lon": 1}, "lat"), 
])
def test_adding_a_property_needs_a_real_location(client, body, says):
    r = client.post("/api/v1/properties", headers=H, json={"name": "Ridge", **body})
    assert r.status_code == 422 and says in r.json()["detail"], r.text
    assert len(client.get("/api/v1/properties", headers=H).json()) == 1          # nothing was added


def test_nan_in_the_body_is_refused(client):
    r = client.post("/api/v1/properties", headers={**H, "Content-Type": "application/json"},
                    content='{"name": "Ridge", "lat": NaN, "lon": 1}')
    assert r.status_code in (400, 422)
    assert len(client.get("/api/v1/properties", headers=H).json()) == 1


def test_a_location_cant_be_taken_away_or_set_to_the_ocean(client):
    pid = add(client, **TN)["property_id"]
    for body in ({"lat": None, "lon": None}, {"lat": None}, {"lat": 0, "lon": 0}, {"lat": 91, "lon": 0}):
        assert client.patch(f"/api/v1/properties/{pid}", headers=H, json=body).status_code == 422, body
    p = client.get("/api/v1/properties", headers=H).json()[-1]
    assert (p["lat"], p["lon"], p["rut_peak"]) == (36.07, -84.87, "11-15")


def test_a_point_at_sea_or_abroad_is_saved_and_reads_enter_yours(client):
    p = add(client, "Boat", lat=35.0, lon=-50.0)
    assert p["rut_peak"] == "" and p["rut"]["label"] == "enter yours" and "outside the built-in table" in p["rut"]["advice"]
    p = add(client, "Abroad", lat=51.5, lon=-0.1)
    assert p["rut_peak"] == "" and p["rut"]["peak"] is None
    # the owner enters their own; Reset then clears it (there's no typical date to go back to)
    pid = p["property_id"]
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": "10-20"}).json()
    assert (r["rut_peak"], r["rut"]["label"], r["rut"]["advice"]) == ("10-20", "your own date", None)
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_reset": True}).json()
    assert r["rut_peak"] == "" and r["rut"]["label"] == "enter yours"


def test_louisiana_and_arkansas_through_the_api(client):
    la = add(client, "Bayou", lat=31.0, lon=-92.0)
    assert la["rut_peak"] == "" and la["rut"]["region_name"] == "Louisiana" and la["rut"]["label"] == "enter yours"
    r = client.patch(f"/api/v1/properties/{la['property_id']}", headers=H, json={"rut_peak": "12-10"}).json()
    assert r["rut"]["peak_text"] == "Dec 10" and r["rut"]["label"] == "your own date"
    ar = add(client, "Delta", lat=34.8, lon=-92.3)
    assert ar["rut_peak"] == "11-17" and ar["rut"]["label"] == "typical for Arkansas, rough estimate"


@pytest.mark.parametrize("bad", ["02-30", "02-31", "04-31", "13-01", "00-00", "11/10", "soon", "1112", "11-", "-",
                                 "11-12-13-14", "x" * 11, 1112, 11.12, ["11-12"], {"m": 11}, True])
def test_invalid_rut_dates_are_refused_and_nothing_changes(client, bad):
    pid = add(client, **TN)["property_id"]
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": bad})
    assert r.status_code == 422 and r.json()["detail"], r.text
    assert client.get("/api/v1/properties", headers=H).json()[-1]["rut_peak"] == "11-15"


def test_feb_29_is_a_date_and_feb_28_in_other_years(client):
    from chforecast import fcmodel as M
    pid = add(client, **TN)["property_id"]
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": "02-29"}).json()
    assert r["rut_peak"] == "02-29" and r["rut"]["peak_text"] == "Feb 29"
    assert M.days_from(datetime(2027, 2, 28).date(), (2, 29)) == 0          # not a leap year: Feb 28
    assert M.days_from(datetime(2028, 2, 29).date(), (2, 29)) == 0
    assert M.rut_bucket(datetime(2027, 3, 1).date(), (2, 29)) == "peak rut"


def test_reset_and_a_new_date_together_is_refused(client):
    pid = add(client, **TN)["property_id"]
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_peak": "11-01", "rut_reset": True})
    assert r.status_code == 422 and r.json()["detail"] == "Send a new rut date or rut_reset, not both."
    for junk in ("yes", 3, [True]):
        assert client.patch(f"/api/v1/properties/{pid}", headers=H, json={"rut_reset": junk}).status_code == 422


def test_moving_across_states_changes_a_typical_date_but_keeps_the_owners(client, service, monkeypatch):
    asked = []
    monkeypatch.setattr(service, "request_selfcheck", lambda urgent=False: asked.append(urgent))
    pid = add(client, **TN)["property_id"]
    url = f"/api/v1/properties/{pid}"
    r = client.patch(url, headers=H, json={"lat": 37.5, "lon": -78.6}).json()          # to Virginia
    assert (r["rut_peak"], r["rut"]["label"]) == ("11-16", "typical for Virginia, estimate")
    r = client.patch(url, headers=H, json={"lat": 31.0, "lon": -92.0}).json()          # to Louisiana: no date there
    assert r["rut_peak"] == "" and r["rut"]["label"] == "enter yours"
    r = client.patch(url, headers=H, json={"lat": 35.0, "lon": -50.0}).json()          # out to sea
    assert r["rut_peak"] == "" and "outside the built-in table" in r["rut"]["advice"]
    r = client.patch(url, headers=H, json=TN).json()
    assert r["rut_peak"] == "11-15"
    # the owner's own date survives a move; the typical one behind Reset follows the new spot
    assert client.patch(url, headers=H, json={"rut_peak": "11-03"}).json()["rut"]["source"] == "manual"
    r = client.patch(url, headers=H, json=GILA).json()
    assert (r["rut_peak"], r["rut"]["source"], r["rut"]["preset"], r["rut"]["region"]) == ("11-03", "manual", "01-10", "NM-SW")
    assert r["rut"]["advice"] == "Typical for southwestern New Mexico: Jan 10, an estimate."
    r = client.patch(url, headers=H, json={"rut_reset": True}).json()
    assert (r["rut_peak"], r["rut"]["source"], r["rut"]["label"]) == ("01-10", "preset", "typical for southwestern New Mexico, estimate")
    # a move and a new date in one save; a move and Reset in one save
    r = client.patch(url, headers=H, json={**TN, "rut_peak": "11-09"}).json()
    assert (r["rut_peak"], r["rut"]["preset"]) == ("11-09", "11-15")
    r = client.patch(url, headers=H, json={"lat": 37.5, "lon": -78.6, "rut_reset": True}).json()
    assert r["rut_peak"] == "11-16"
    assert asked and all(asked)                          # every change asked for the self-check, at once


def test_a_changed_rut_date_reruns_the_self_check_at_once_and_an_unchanged_one_doesnt(client, service, monkeypatch):
    asked, built = [], []
    monkeypatch.setattr(service, "request_selfcheck", lambda urgent=False: asked.append(urgent))
    monkeypatch.setattr(service, "request_forecast", lambda: built.append(1))
    pid = add(client, **TN)["property_id"]
    url = f"/api/v1/properties/{pid}"
    client.patch(url, headers=H, json={"rut_peak": "11-08"})
    assert asked == [True]
    client.patch(url, headers=H, json={"rut_peak": "11-08"})
    client.patch(url, headers=H, json={"note": "north gate"})
    assert asked == [True] and built                     # no change to the date: only the forecast
    client.patch(url, headers=H, json={"rut_reset": True})
    assert asked == [True, True]
    client.patch(url, headers=H, json={"rut_reset": True})
    assert asked == [True, True]                         # already typical: nothing to check again


def test_share_keys_never_see_the_rut_block_or_the_location(client, service, source):
    from tests.test_properties import two_properties
    pid = two_properties(client, service, source, days=2)
    key = client.post("/api/v1/share-keys", headers=H, json={"label": "Neighbor", "scopes": ["forecast"],
                                                            "properties": [pid]}).json()
    props = client.get("/api/v1/properties", headers={"X-API-Token": key["token"]}).json()
    assert props and all(set(p) == {"property_id", "name", "cameras"} for p in props)


# ------------------------------------------------------------------ the server's own location, upgrades, start-up

def test_a_property_without_its_own_location_uses_the_servers(settings, source):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    settings.lat, settings.lon = 36.07, -84.87
    svc = Service(settings, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    c = TestClient(create_app(svc))
    p = c.get("/api/v1/properties", headers=H).json()[0]
    assert p["lat"] is None and p["rut_peak"] == "11-15" and p["rut"]["label"] == "typical for Tennessee, estimate"
    # the server's location moves: so does the date (the settings route asks for the self-check itself)
    r = c.put("/web/api/admin/settings", headers=H, json={"lat": 37.5, "lon": -78.6})
    assert r.status_code == 200, r.text
    assert c.get("/api/v1/properties", headers=H).json()[0]["rut_peak"] == "11-16"
    # Reset on a property that borrows the server's location goes back to that spot's date
    c.patch("/api/v1/properties/1", headers=H, json={"rut_peak": "10-30"})
    assert c.patch("/api/v1/properties/1", headers=H, json={"rut_reset": True}).json()["rut_peak"] == "11-16"


def test_no_location_anywhere_says_location_needed(client):
    """The user's real setup once: no server location, no property location. No date, and the reason is named."""
    p = client.get("/api/v1/properties", headers=H).json()[0]
    assert p["lat"] is None and p["rut_peak"] == "" and p["rut"]["label"] == "location needed"
    assert "Add this property's location" in p["rut"]["advice"] and p["rut"]["fallback"] == ""
    # the owner can still enter a date, and the server-wide one is offered as what's used until then
    client.put("/web/api/admin/settings", headers=H, json={"rut_peak": "11-10"})
    assert client.get("/api/v1/properties", headers=H).json()[0]["rut"]["fallback"] == "11-10"
    r = client.patch("/api/v1/properties/1", headers=H, json={"rut_peak": "11-05"}).json()
    assert r["rut"]["label"] == "your own date"


def old_db(tmp_path, version, rows):
    """A database as an older server left it: schema 18 (no rut columns) or 19 (rut_peak only)."""
    path = tmp_path / "old.db"
    con = db.init(path)
    with con:
        for name, lat, lon, peak in rows:
            if name == "Main property":
                con.execute("UPDATE properties SET lat = ?, lon = ?, rut_peak = ? WHERE property_id = 1", (lat, lon, peak))
            else:
                con.execute("INSERT INTO properties (name, lat, lon, created_at, rut_peak) VALUES (?, ?, ?, '2026-01-01', ?)",
                            (name, lat, lon, peak))
    drop_columns(con, "properties", *(["rut_peak"] if version == 18 else []), "rut_source", "rut_preset", "rut_region")
    with con:
        con.execute("UPDATE meta SET value = ? WHERE key = 'schema_version'", (str(version),))
    con.close()
    return path


ROWS = [("Main property", None, None, ""), ("Farm", 36.07, -84.87, ""), ("Lease", 31.0, -99.0, "11-02"),
        ("Bayou", 31.0, -92.0, ""), ("Odd", 36.07, -84.87, "junk"), ("Sea", 35.0, -50.0, "")]


@pytest.mark.parametrize("version", [18, 19])
def test_upgrade_over_an_older_database(tmp_path, version):
    path = old_db(tmp_path, version, ROWS)
    con = db.init(path)
    assert db.get_meta(con, "schema_version") == str(db.SCHEMA_VERSION)
    got = {r["name"]: (r["rut_peak"], r["rut_source"], r["rut_preset"], r["rut_region"])
           for r in con.execute("SELECT * FROM properties")}
    assert got["Main property"] == ("", "", "", "")                     # no location yet: none (start-up fills it in)
    assert got["Farm"] == ("11-15", "preset", "11-15", "TN")            # its own location: the typical date
    # a date the owner had typed stays theirs (schema 19); schema 18 never had one
    assert got["Lease"] == (("11-02", "manual", "11-20", "TX") if version == 19 else ("11-20", "preset", "11-20", "TX"))
    assert got["Bayou"] == ("", "", "", "LA")
    assert got["Odd"] == ("11-15", "preset", "11-15", "TN")             # stored junk wasn't a date: the typical one
    assert got["Sea"] == ("", "", "", "")
    db._migrate_19_to_20(con)                                           # safe to run again
    assert [r[1] for r in con.execute("PRAGMA table_info(properties)")].count("rut_source") == 1
    assert con.execute("SELECT rut_peak, rut_source FROM properties WHERE name = 'Lease'").fetchone()[:] == \
        (("11-02", "manual") if version == 19 else ("11-20", "preset"))
    con.close()


def test_upgrade_then_start_up_fills_in_from_the_servers_location(tmp_path, source):
    from chforecast.config import Settings
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    path = old_db(tmp_path, 19, ROWS[:1])
    s = Settings(data_dir=tmp_path, source="local:" + str(tmp_path / "photos"), tz="America/Denver",
                 weather_enabled=False, api_token="test-token", lat=33.30, lon=-108.45)
    assert s.db_path == path or path.rename(s.db_path) is not None
    svc = Service(s, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    p = TestClient(create_app(svc)).get("/api/v1/properties", headers=H).json()[0]
    assert (p["rut_peak"], p["rut"]["source"], p["rut"]["region"]) == ("01-10", "preset", "NM-SW")


def test_start_up_never_overwrites_the_owners_date(settings, source):
    from chforecast.service import Service
    from tests.conftest import FakeClassifier, FakeDetector
    con = db.init(settings.db_path)
    with con:
        con.execute("UPDATE properties SET lat = 36.07, lon = -84.87, rut_peak = '10-31', rut_source = 'manual', "
                    "rut_preset = '01-01', rut_region = 'ZZ' WHERE property_id = 1")
    con.close()
    Service(settings, detector=FakeDetector(), classifier=FakeClassifier(), source=source)
    con = db.connect(settings.db_path)
    assert con.execute("SELECT rut_peak, rut_source, rut_preset, rut_region FROM properties").fetchone()[:] == \
        ("10-31", "manual", "11-15", "TN")                 # the stale typical date behind Reset is refreshed


# ------------------------------------------------------------------ the built-in files damaged or gone

def broken(monkeypatch, name, data):
    real = rut._read

    def read(n):
        if n == name:
            if data is None:
                raise OSError("no such file: " + n)
            return data
        return real(n)
    monkeypatch.setattr(rut, "_read", read)
    rut.table.cache_clear()
    rut._states.cache_clear()


@pytest.mark.parametrize("name", ["rut_presets.json", "us_states.json.gz"])
@pytest.mark.parametrize("data", [None, b"", b"{not json", b"[]", b"{}", b'{"regions": {}}', b'{"regions": 5}',
                                  b'{"scale": 0, "states": []}', b"\xff\xfe\x00", gzip.compress(b"{}"),
                                  gzip.compress(b'{"scale": "x", "states": 3}')])
def test_a_missing_or_corrupt_built_in_file_is_said_plainly(client, monkeypatch, name, data):
    pid = add(client, **TN)["property_id"]                  # (added while the files were fine)
    broken(monkeypatch, name, data)
    assert rut.problem() == rut.TABLE_PROBLEM and rut.region_at(36.07, -84.87) is None
    # the date already stored stays; a move doesn't wipe it; the card says what's wrong and what to do
    r = client.patch(f"/api/v1/properties/{pid}", headers=H, json={"lat": 37.5, "lon": -78.6})
    assert r.status_code == 200 and r.json()["rut_peak"] == "11-15"
    assert r.json()["rut"]["problem"].startswith("The server's built-in rut date table couldn't be read")
    new = add(client, "Later", **TN)
    assert new["rut_peak"] == "" and new["rut"]["label"] == "enter yours" and new["rut"]["advice"] == rut.TABLE_PROBLEM
    # the owner's own date still works
    r = client.patch(f"/api/v1/properties/{new['property_id']}", headers=H, json={"rut_peak": "11-11"}).json()
    assert r["rut_peak"] == "11-11" and r["rut"]["label"] == "your own date"
    assert client.get("/api/v1/properties", headers=H).status_code == 200


def test_a_table_entry_with_a_bad_date_or_range_is_left_out_not_trusted(monkeypatch):
    t = json.loads(rut._read("rut_presets.json"))
    t["regions"]["TN"]["value"] = "02-30"
    t["regions"]["TX"]["varies"] = ["13-01", "x"]
    t["regions"]["VA"] = "oops"
    t["regions"]["GA"]["src"] = "nobody"
    broken(monkeypatch, "rut_presets.json", json.dumps(t).encode())
    assert rut.problem() is None
    assert rut.preset(36.07, -84.87)["value"] is None and rut.preset(36.07, -84.87)["region"] == "TN"
    assert rut.describe("TX")["varies"] is None and rut.describe("TX")["value"] == "11-20"
    assert rut.region_at(37.5, -78.6) is None               # Virginia's entry isn't an entry
    assert rut.describe("GA")["source"] is None and rut.describe("GA")["value"] == "11-06"


def test_the_upgrade_runs_with_the_table_gone_and_keeps_stored_dates(tmp_path, monkeypatch):
    path = old_db(tmp_path, 19, ROWS)
    broken(monkeypatch, "rut_presets.json", None)
    con = db.init(path)
    got = {r["name"]: (r["rut_peak"], r["rut_source"]) for r in con.execute("SELECT * FROM properties")}
    assert got["Lease"] == ("11-02", "manual") and got["Farm"] == ("", "")
    con.close()


# ------------------------------------------------------------------ nothing leaves the server

def test_the_lookup_reads_only_the_two_bundled_files_and_opens_no_connection():
    import inspect
    src = inspect.getsource(rut)
    for banned in ("urllib", "requests", "httpx", "socket", "http://", "https://", "subprocess"):
        assert banned not in src, banned
    assert math.isclose(rut._seg_km(36.0, -84.0, -84.0, 36.0, -84.0, 37.0), 0.0, abs_tol=1e-6)


# ------------------------------------------------------------------ the web app's property card and the setup step

import re                 # noqa: E402
import shutil             # noqa: E402
import subprocess         # noqa: E402
from pathlib import Path  # noqa: E402

WEB = Path(__file__).resolve().parents[1] / "src" / "chforecast" / "webapp"
APP = (WEB / "app.js").read_text()
SETUP = (WEB / "setup.js").read_text()
CSS = (WEB / "app.css").read_text()


def _js(*names):
    """The named top-level pieces of app.js: a const is its one line, a function runs to its closing brace."""
    out = []
    for n in names:
        m = re.search(r"^" + re.escape(n) + (r"\b.*?\n}\n" if n.startswith("function") else r"\b.*$"), APP, re.S * n.startswith("function") | re.M)
        assert m, n
        out.append(m.group(0))
    return "\n".join(out)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_the_property_card_shows_the_date_on_the_right_with_month_and_day_pickers():
    js = "const esc = s => String(s == null ? '' : s);\n" + _js(
        "const MONTHS", "const monthDays", "function mdDays", "const RUT_MON", "const rutText", "const rutLabel",
        "const rutCap", "const NO_RUT", "const propRut", "const rutSum", "function rutRow") + """
const tn = {rut: {peak: "11-15", peak_text: "Nov 15", preset: "11-15", preset_text: "Nov 15", source: "preset", label: "typical for Tennessee, estimate", region_name: "Tennessee", from: "Upper South rule of thumb", advice: null, fallback: ""}};
const own = {rut: {...tn.rut, peak: "02-29", peak_text: "Feb 29", source: "manual", label: "your own date"}};
const la = {rut: {peak: null, peak_text: null, preset: null, preset_text: null, source: "", label: "enter yours", region_name: "Louisiana", advice: "No typical date for Louisiana. Look it up.", fallback: "11-10"}};
const opts = (h, n) => (h.split('name="' + n + '"')[1].split("</select>")[0].match(/<option value="\\d+"/g) || []).length;
const sel = (h, n) => ((h.split('name="' + n + '"')[1].split("</select>")[0].match(/value="(\\d*)" selected/) || [])[1]) || "";
const a = rutRow(tn), b = rutRow(own), c = rutRow(la), d = rutRow({});
console.log(JSON.stringify({
  line: a.includes('<div class="rutline"><span class="rutwhat">Typical for Tennessee, estimate</span><b class="rutdate">Nov 15</b></div>'),
  sel: [sel(a, "rut_m"), sel(a, "rut_d")], months: opts(a, "rut_m"), days: opts(a, "rut_d"), febDays: opts(b, "rut_d"),
  resetHidden: /data-rutreset hidden>Reset to typical \\(Nov 15\\)/.test(a), resetShown: /data-rutreset>Reset to typical \\(Nov 15\\)/.test(b),
  ownLabel: b.includes(">Your own date<"), noTyped: !/type="text"|placeholder="MM|pattern=/.test(a + b + c),
  laNone: c.includes('<b class="rutdate">None yet</b>') && c.includes(">Enter yours<") && c.includes("No typical date for Louisiana"),
  laDayOff: /name="rut_d"[^>]* disabled/.test(c), laClear: /data-rutreset hidden>Clear the date/.test(c),
  laFallback: c.includes("server-wide Peak of the rut (Nov 10"), regs: [a, b, c, d].every(x => x.includes("check your state’s regulations") && x.includes("estimate")),
  old: d.includes(">Location needed<"), sum: [rutSum(tn.rut), rutSum(la.rut)], text: [rutText("01-07"), rutText("junk"), rutText("")],
  label: [rutLabel(tn.rut, "11-15"), rutLabel(tn.rut, "11-16"), rutLabel(la.rut, "")]}));"""
    got = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert got == {"line": True, "sel": ["11", "15"], "months": 12, "days": 30, "febDays": 29, "resetHidden": True,
                   "resetShown": True, "ownLabel": True, "noTyped": True, "laNone": True, "laDayOff": True,
                   "laClear": True, "laFallback": True, "regs": True, "old": True,
                   "sum": ["Rut peak: typical for Tennessee, estimate", "Rut peak: none, enter yours"],
                   "text": ["Jan 7", "", ""],
                   "label": ["typical for Tennessee, estimate", "your own date", "enter yours"]}


def test_the_property_form_has_one_save_and_a_required_location():
    # the rut pickers and Reset live in the property's own form, saved by its one Save button (no auto-save here)
    assert 'window.chfLatLon.hint() + "</td></tr>" + rutRow(p)' in APP and "bindRut(f, P)" in APP
    assert 'const rut = f.dataset.rutreset ? {rut_reset: true} : md && md !== r0.peak ? {rut_peak: md} : {};' in APP
    assert '"Pick the day of the rut peak too."' in APP
    k = APP.index("function bindRut")
    assert "api(" not in APP[k:APP.index("// 📍 Use my location in a property's form")]
    # the list: the date in its own right-hand column, never a line of its own; a property without a location says so
    assert '\'<b class="proprut">\' + esc(propRut(p).peak_text) + "</b>"' in APP
    assert ".prophead{display:flex;align-items:center" in CSS and ".proprut{" in CSS
    assert ".rutline{display:flex;align-items:baseline;justify-content:space-between;gap:12px" in CSS
    assert '<span class="err">location needed</span>' in APP
    # Add a property: the location is asked for with the reason, and an empty one is refused in plain words
    assert 'const LOC_WHY = "Needed for sunrise, sunset, weather and the rut date. A rough spot is fine.";' in APP
    assert "<b>Its location</b> <span class=\"note\">' + LOC_WHY" in APP
    assert '"Add the location: sunrise, sunset, the weather and the rut date come from it.' in APP
    assert '"0, 0 is in the ocean, not a hunting spot. Type your spot’s numbers."' in APP
    assert "Leave the location empty to use the default location" not in APP and "or neither" not in APP[APP.index("const latlon = (f, msg)"):][:900]
    # no button is padded to a size by this card's styles
    rules = "".join(ln for ln in CSS.splitlines() if "rut" in ln or "llrow2" in ln or "newloc" in ln)
    assert "min-height" not in rules and "min-width:4" not in rules


def test_the_server_wide_rut_setting_says_it_is_only_a_fallback():
    assert '["rut_peak", "Peak of the rut (optional)", "md", "Only a fallback: each property has its own rut date' in APP
    assert "sources and how to fine-tune it" in APP and "check your state’s regulations" in APP


def test_setup_cant_skip_the_location_and_saves_it_to_the_first_property():
    k = SETUP.index("function stepLocation()")
    step = SETUP[k:SETUP.index("// ------------------------------------------------------------------ instead of the steps")]
    assert "sskip" not in step and "Skip" not in step and "skipLocation" not in SETUP
    assert "the weather and the typical rut date for your area all come from it" in step
    assert '"Add your location to go on: sunrise, sunset, the weather and the rut date come from it.' in step
    assert 'api("web/api/admin/settings", {method: "PUT", body: {lat: round2(lat), lon: round2(lon)}' in step
    assert 'api("api/v1/properties/1", {method: "PATCH", body: {lat: round2(lat), lon: round2(lon)}' in step
    assert "0, 0 is in the ocean" in step
    assert '" + rutLine()' in SETUP and "Check your state’s regulations." in step


def test_setup_saves_the_location_to_the_first_property_through_the_api(client):
    """What the setup step sends: the server's location, then the first property's own; its rut date comes back."""
    assert client.put("/web/api/admin/settings", headers=H, json=GILA).status_code == 200
    r = client.patch("/api/v1/properties/1", headers=H, json=GILA).json()
    assert (r["lat"], r["lon"], r["rut"]["peak_text"], r["rut"]["label"]) == \
        (33.3, -108.45, "Jan 10", "typical for southwestern New Mexico, estimate")
    st = client.get("/api/v1/status", headers=H).json()
    assert st["location_set"] and st["properties_without_location"] == []


def test_a_property_that_borrows_its_cameras_spots_gets_their_states_date(client, service, source):
    """No server location and no property location, but a camera has a spot on the map: that spot is used."""
    source.add("stand/a.jpg", datetime(2026, 11, 1, 7))
    service.poll_once()
    service.work_once()
    assert client.get("/api/v1/properties", headers=H).json()[0]["rut"]["label"] == "location needed"
    assert client.patch("/api/v1/cameras/stand", headers=H, json={"lat": 36.07, "lon": -84.87}).status_code == 200
    p = client.get("/api/v1/properties", headers=H).json()[0]
    assert p["lat"] is None and p["rut_peak"] == "11-15" and p["rut"]["label"] == "typical for Tennessee, estimate"
