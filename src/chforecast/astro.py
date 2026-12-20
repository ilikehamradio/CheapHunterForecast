"""Sun, moon and camera-clock helpers. Times are naive local wall-clock datetimes in a ZoneInfo zone."""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

SYNODIC = 29.530588853
MOON_PHASES = ["New", "Waxing crescent", "First quarter", "Waxing gibbous",
               "Full", "Waning gibbous", "Last quarter", "Waning crescent"]
MOON_BUCKETS = ["New", "Waxing", "Full", "Waning"]
LIGHTS = ["Dawn", "Day", "Dusk", "Night"]


def moon_age(d: date) -> float:
    """Days since new moon (0-29.53) at local noon; mean synodic month from a known new moon."""
    ref = datetime(2000, 1, 6, 18, 14)
    return ((datetime(d.year, d.month, d.day, 12) - ref).total_seconds() / 86400) % SYNODIC


def moon_phase(d: date) -> str:
    return MOON_PHASES[int((moon_age(d) / SYNODIC * 8 + 0.5) % 8)]


def moon_bucket(d: date) -> str:
    a = moon_age(d)
    if a < 3.7 or a >= 25.8:
        return "New"
    if a < 11.1:
        return "Waxing"
    if a < 18.5:
        return "Full"
    return "Waning"


def sun_times(d: date, lat: float, lon: float, zone) -> tuple[datetime, datetime]:
    """NOAA approximation. Returns (sunrise, sunset) as naive local wall-clock datetimes."""
    n = d.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    lr = math.radians(lat)
    cosh = math.cos(math.radians(90.833)) / (math.cos(lr) * math.cos(decl)) - math.tan(lr) * math.tan(decl)
    ha = math.degrees(math.acos(max(-1, min(1, cosh))))
    noon_utc = 720 - 4 * lon - eqt                     # minutes after UTC midnight
    base = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    to_local = lambda m: (base + timedelta(minutes=m)).astimezone(zone).replace(tzinfo=None)
    return to_local(noon_utc - 4 * ha), to_local(noon_utc + 4 * ha)


def light(t: datetime, lat, lon, zone, ir=None) -> str:
    """Dawn / Dusk = within an hour of sunrise / sunset. Without a location, the camera's IR flag decides."""
    if lat is None or lon is None:
        return "Night" if ir else "Day"
    rise, sset = sun_times(t.date(), lat, lon, zone)
    if abs((t - rise).total_seconds()) <= 3600:
        return "Dawn"
    if abs((t - sset).total_seconds()) <= 3600:
        return "Dusk"
    return "Day" if rise < t < sset else "Night"


def shooting_light(h: datetime, lat, lon, zone) -> bool:
    """True if the clock hour h..h+1 is inside sunrise-30 min .. sunset+30 min. A common rule, not
    authoritative: hunters must check their state's regulations."""
    if lat is None or lon is None:
        return 6 <= h.hour < 18
    rise, sset = sun_times(h.date(), lat, lon, zone)
    mid = h + timedelta(minutes=30)
    return rise - timedelta(minutes=30) <= mid <= sset + timedelta(minutes=30)


def is_dst(t: datetime, zone) -> bool:
    return bool(t.replace(tzinfo=zone).dst())


def corrected_time(cam_time: datetime, clock: str, offset_hours: float, zone) -> datetime:
    """Camera stamp -> local wall-clock time.
    local: the camera follows DST (no change). always_dst: it stays on daylight time all year, so it reads
    1 h fast during standard time. always_std: it never moves to daylight time, so it reads 1 h slow in summer."""
    t = cam_time
    if clock == "always_dst":
        if not is_dst(t - timedelta(hours=1), zone):
            t -= timedelta(hours=1)
    elif clock == "always_std":
        if is_dst(t + timedelta(hours=1), zone):
            t += timedelta(hours=1)
    return t + timedelta(hours=offset_hours or 0)
