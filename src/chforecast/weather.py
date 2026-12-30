"""Hourly weather from Open-Meteo (open-meteo.com, CC BY 4.0), stored in SQLite.

Weather is fetched and cached per point: a property's location rounded to 0.1 degree (~10 km, places.Place.point),
so properties close together share it. Only those rounded coordinates and the date range are sent. Each install fetches weather for
its own owner, which is personal, non-commercial use of the free API.
"""
from __future__ import annotations

import json
import logging
import math
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from . import __version__, db

log = logging.getLogger(__name__)
UA = f"cheaphunter-forecast/{__version__} (self-hosted)"
REC_VARS = ["temperature_2m", "relative_humidity_2m", "precipitation", "pressure_msl", "cloud_cover", "wind_speed_10m"]
FC_VARS = ["temperature_2m", "precipitation", "pressure_msl", "cloud_cover", "wind_speed_10m"]
FC_MAYBE = ["wind_direction_10m"]        # nice to have: an answer without it is still a forecast
# Hours are asked for in UTC and turned into local time here. Asked for in the owner's time zone, the service answers
# every date with the zone's offset of today: in December, July's hours came back an hour off
ASK_ZONE = "GMT"
HOURS_META = "wx_hours_utc:"             # + point: its stored hours were fetched that way (older ones are fetched again)
UNITS = {"temperature_unit": "fahrenheit", "wind_speed_unit": "mph", "precipitation_unit": "inch"}


def _get(url, q):
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(q), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["hourly"]


def _number(x) -> bool:
    return x is None or (isinstance(x, (int, float)) and not isinstance(x, bool))


def _hourly(h, names, maybe=()) -> dict:
    """The answer's hourly lists, checked before anything is stored: a list of times (plain local times, each
    once) and one list as long for each name, holding numbers or nothing. Anything else (an error page, an empty
    answer, lists that don't line up, words where a number belongs, times with an offset) is a failed fetch, said
    as one: ValueError. A NaN or an infinity is "no value". maybe: lists that may be missing
    or unusable: no values then."""
    if not isinstance(h, dict) or not isinstance(h.get("time"), list) or not h["time"]:
        raise ValueError("the weather service sent no hours")
    seen = set()
    for t in h["time"]:
        try:
            ok = isinstance(t, str) and datetime.fromisoformat(t).tzinfo is None and t not in seen
        except ValueError:
            ok = False
        if not ok:
            raise ValueError("the weather service's answer has a time that isn't a plain local time, or has one twice")
        seen.add(t)
    out = {"time": h["time"]}
    for k in names:
        if not isinstance(h.get(k), list) or len(h[k]) != len(h["time"]) or not all(_number(x) for x in h[k]):
            raise ValueError(f"the weather service's answer has no usable {k}")
        out[k] = [None if x is None or not math.isfinite(x) else x for x in h[k]]
    for k in maybe:
        v = h.get(k)
        ok = isinstance(v, list) and len(v) == len(h["time"]) and all(_number(x) for x in v)
        out[k] = [None if x is None or not math.isfinite(x) else x for x in v] if ok else [None] * len(h["time"])
    return out


def _local(h: dict, zone) -> dict:
    """An answer's UTC hours as local clock hours, each once: the hour the clocks go back over keeps its first pass. (In a
    zone half an hour off, the clock hour each one falls in.)"""
    at, keep = [], []
    for i, t in enumerate(h["time"]):
        x = datetime.fromisoformat(t).replace(tzinfo=timezone.utc).astimezone(zone)
        x = x.replace(tzinfo=None, minute=0, second=0, microsecond=0, fold=0).strftime("%Y-%m-%dT%H:%M")
        if not at or x > at[-1]:
            at.append(x)
            keep.append(i)
    return {"time": at, **{k: [v[i] for i in keep] for k, v in h.items() if k != "time"}}


def _stored(con, table: str, point: str | None) -> dict[datetime, dict]:
    """The stored hours at point. A row that isn't usable (a time that isn't a plain local time, a word where a
    number belongs: an old server's junk, a hand edit) is skipped, never a reason for the forecast to stop."""
    out = {}
    for r in con.execute(f"SELECT * FROM {table} WHERE point = ?", (point,)):
        d = dict(r)
        try:
            t = datetime.fromisoformat(d["ts"]) if isinstance(d.get("ts"), str) else None
        except ValueError:
            t = None
        if t is None or t.tzinfo is not None or not all(_number(v) for k, v in d.items() if k not in ("point", "ts", "fetched_at")):
            continue
        out[t] = d
    return out


def _latlon(point: str) -> tuple[float, float]:
    a, b = point.split(",")
    return float(a), float(b)


def update_recorded(con, s, point: str | None, first: date, last: date) -> bool:
    """Fill weather_hourly at point for first..last. Days already final (from the archive) aren't fetched again.
    False: a fetch failed (the caller tries again sooner than usual)."""
    if not (s.weather_enabled and point):
        return True
    ok = True
    mark = HOURS_META + point
    fresh = db.get_meta(con, mark) is None           # stored by an older version, an hour off for part of the year: again
    final = set() if fresh else {r[0][:10] for r in con.execute("SELECT ts FROM weather_hourly WHERE point = ? AND final = 1", (point,))}
    need = [first + timedelta(d) for d in range((last - first).days + 1)
            if (first + timedelta(d)).isoformat() not in final]
    if not need:
        return True
    today = date.today()
    lat, lon = _latlon(point)
    # the archive API lags a few days; recent days come from the forecast API and are refetched later
    for a, b, url, is_final in [
        (min(need), min(max(need), today - timedelta(days=7)), "https://archive-api.open-meteo.com/v1/archive", 1),
        (max(min(need), today - timedelta(days=6)), max(need), "https://api.open-meteo.com/v1/forecast", 0)]:
        if a > b:
            continue
        try:
            # a day more on each side: the local days a..b lie in the UTC days around them
            h = _local(_hourly(_get(url, {"latitude": lat, "longitude": lon, "timezone": ASK_ZONE,
                                          "start_date": (a - timedelta(days=1)).isoformat(),
                                          "end_date": (b + timedelta(days=1)).isoformat(),
                                          "hourly": ",".join(REC_VARS), **UNITS}), REC_VARS), s.zone)
        except Exception as e:
            log.warning("weather: fetch %s %s..%s failed: %s", point, a, b, e)
            ok = False
            continue
        with con:
            for i, t in enumerate(h["time"]):
                if h["temperature_2m"][i] is None or not a.isoformat() <= t[:10] <= b.isoformat():
                    continue
                con.execute("INSERT INTO weather_hourly VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT(point, ts) DO UPDATE SET "
                            "temp_f=excluded.temp_f, humidity=excluded.humidity, precip_in=excluded.precip_in, "
                            "pressure_hpa=excluded.pressure_hpa, cloud_pct=excluded.cloud_pct, "
                            "wind_mph=excluded.wind_mph, final=excluded.final",
                            (point, t, *(h[k][i] for k in REC_VARS), is_final))
        log.info("weather: recorded %s %s..%s", point, a, b)
    if fresh and ok:
        with con:
            db.set_meta(con, mark, "1")
    return ok


def update_forecast(con, s, point: str | None, max_age_hours=3) -> bool:
    """The 16-day forecast at point, fetched again when the stored one is older than max_age_hours. False: the
    fetch failed (nothing stored changes, and the caller tries again sooner than usual)."""
    if not (s.weather_enabled and point):
        return True
    key = "forecast_wx_fetched:" + point
    last = db.get_meta(con, key)
    if last and datetime.now() - datetime.fromisoformat(last) < timedelta(hours=max_age_hours):
        return True
    lat, lon = _latlon(point)
    try:
        h = _local(_hourly(_get("https://api.open-meteo.com/v1/forecast",
                                {"latitude": lat, "longitude": lon, "timezone": ASK_ZONE,
                                 "hourly": ",".join(FC_VARS + FC_MAYBE), "forecast_days": 16, "past_days": 1, **UNITS}),
                           FC_VARS, FC_MAYBE), s.zone)
        if all(x is None for x in h["temperature_2m"]):
            raise ValueError("the weather service sent no temperatures")
    except Exception as e:
        log.warning("weather: forecast fetch for %s failed: %s", point, e)
        return False
    now = datetime.now().isoformat(timespec="seconds")
    with con:
        con.execute("DELETE FROM weather_forecast WHERE point = ?", (point,))
        con.executemany("INSERT INTO weather_forecast (point, ts, temp_f, precip_in, pressure_hpa, cloud_pct, wind_mph, "
                        "wind_dir, fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [(point, t, *(h[k][i] for k in FC_VARS + FC_MAYBE), now) for i, t in enumerate(h["time"])])
        db.set_meta(con, key, now)
    log.info("weather: fetched 16-day forecast for %s", point)
    return True


ISSUED_DAYS, KEEP_ISSUED = 7, 400      # days ahead kept of each day's weather forecast, and for how long
ISSUED_VARS = ("temp_f", "precip_in", "pressure_hpa", "cloud_pct", "wind_mph")


def keep_issued(con, point: str | None, today: date) -> None:
    """Keep the weather forecast as it is today (the day's last one wins), so a check of past weeks can use what was known then,
    not what the weather turned out to be. In the caller's transaction."""
    if not point:
        return
    end = datetime.combine(today + timedelta(days=ISSUED_DAYS + 1), datetime.min.time())
    rows = [[t.strftime("%Y-%m-%dT%H"), *(w.get(k) for k in ISSUED_VARS)] for t, w in sorted(forecast(con, point).items())
            if today <= t.date() and t < end and w.get("temp_f") is not None]
    if rows:
        con.execute("INSERT INTO weather_issued (point, made_on, hours) VALUES (?, ?, ?) ON CONFLICT(point, made_on) DO UPDATE SET hours = excluded.hours",
                    (point, today.isoformat(), json.dumps(rows, separators=(",", ":"))))
        con.execute("DELETE FROM weather_issued WHERE made_on < ?", ((today - timedelta(days=KEEP_ISSUED)).isoformat(),))


def issued(con, point: str | None) -> dict[date, dict[datetime, dict]]:
    """The kept weather forecasts at point: the day each was made -> {hour: weather}. Junk rows are skipped."""
    out = {}
    for r in con.execute("SELECT made_on, hours FROM weather_issued WHERE point = ?", (point,)):
        try:
            hours = {datetime.fromisoformat(x[0] + ":00"): dict(zip(ISSUED_VARS, x[1:])) for x in json.loads(r["hours"]) if all(_number(v) for v in x[1:])}
            out[date.fromisoformat(r["made_on"])] = hours
        except (ValueError, TypeError, IndexError):
            continue
    return out


def recorded(con, point: str | None) -> dict[datetime, dict]:
    return _stored(con, "weather_hourly", point)


def forecast(con, point: str | None) -> dict[datetime, dict]:
    return _stored(con, "weather_forecast", point)
