"""Hourly weather from Open-Meteo (open-meteo.com, CC BY 4.0), stored in SQLite.

Weather is fetched and cached per point: a property's location rounded to 0.1 degree (~10 km, places.Place.point),
so properties close together share it. Only those rounded coordinates and the date range are sent. Each install fetches weather for
its own owner, which is personal, non-commercial use of the free API.
"""
from __future__ import annotations

import json
import logging
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from . import __version__, db

log = logging.getLogger(__name__)
UA = f"cheaphunter-forecast/{__version__} (self-hosted)"
REC_VARS = ["temperature_2m", "relative_humidity_2m", "precipitation", "pressure_msl", "cloud_cover", "wind_speed_10m"]
FC_VARS = ["temperature_2m", "precipitation", "pressure_msl", "cloud_cover", "wind_speed_10m"]
UNITS = {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch"}


def _get(url, q):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(q), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["hourly"]


def _latlon(point: str) -> tuple[float, float]:
    a, b = point.split(",")
    return float(a), float(b)


def update_recorded(con, s, point: str | None, first: date, last: date):
    """Fill weather_hourly at point for first..last. Days already final (from the archive) aren't fetched again."""
    if not (s.weather_enabled and point):
        return
    final = {r[0][:10] for r in con.execute("SELECT ts FROM weather_hourly WHERE point = ? AND final = 1", (point,))}
    need = [first + timedelta(d) for d in range((last - first).days + 1)
            if (first + timedelta(d)).isoformat() not in final]
    if not need:
        return
    today = date.today()
    lat, lon = _latlon(point)
    # the archive API lags a few days; recent days come from the forecast API and are refetched later
    for a, b, url, is_final in [
        (min(need), min(max(need), today - timedelta(days=7)), "https://archive-api.open-meteo.com/v1/archive", 1),
        (max(min(need), today - timedelta(days=6)), max(need), "https://api.open-meteo.com/v1/forecast", 0)]:
        if a > b:
            continue
        try:
            h = _get(url, {"latitude": lat, "longitude": lon, "timezone": s.tz, "start_date": a.isoformat(),
                           "end_date": b.isoformat(), "hourly": ",".join(REC_VARS), **UNITS})
        except Exception as e:
            log.warning("weather: fetch %s %s..%s failed: %s", point, a, b, e)
            continue
        with con:
            for i, t in enumerate(h["time"]):
                if h["temperature_2m"][i] is None:
                    continue
                con.execute("INSERT INTO weather_hourly VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT(point, ts) DO UPDATE SET "
                            "temp_f=excluded.temp_f, humidity=excluded.humidity, precip_in=excluded.precip_in, "
                            "pressure_hpa=excluded.pressure_hpa, cloud_pct=excluded.cloud_pct, "
                            "wind_mph=excluded.wind_mph, final=excluded.final",
                            (point, t, *(h[k][i] for k in REC_VARS), is_final))
        log.info("weather: recorded %s %s..%s", point, a, b)


def update_forecast(con, s, point: str | None, max_age_hours=3):
    if not (s.weather_enabled and point):
        return
    key = "forecast_wx_fetched:" + point
    last = db.get_meta(con, key)
    if last and datetime.now() - datetime.fromisoformat(last) < timedelta(hours=max_age_hours):
        return
    lat, lon = _latlon(point)
    try:
        h = _get("https://api.open-meteo.com/v1/forecast",
                 {"latitude": lat, "longitude": lon, "timezone": s.tz, "hourly": ",".join(FC_VARS),
                  "forecast_days": 16, "past_days": 1, **UNITS})
    except Exception as e:
        log.warning("weather: forecast fetch for %s failed: %s", point, e)
        return
    now = datetime.now().isoformat(timespec="seconds")
    with con:
        con.execute("DELETE FROM weather_forecast WHERE point = ?", (point,))
        con.executemany("INSERT INTO weather_forecast VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        [(point, t, *(h[k][i] for k in FC_VARS), now) for i, t in enumerate(h["time"])])
        db.set_meta(con, key, now)
    log.info("weather: fetched 16-day forecast for %s", point)


def recorded(con, point: str | None) -> dict[datetime, dict]:
    return {datetime.fromisoformat(r["ts"]): dict(r)
            for r in con.execute("SELECT * FROM weather_hourly WHERE point = ?", (point,))}


def forecast(con, point: str | None) -> dict[datetime, dict]:
    return {datetime.fromisoformat(r["ts"]): dict(r)
            for r in con.execute("SELECT * FROM weather_forecast WHERE point = ?", (point,))}
