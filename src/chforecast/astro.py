"""Sun, moon and camera-clock helpers. Times are naive local wall-clock datetimes in a ZoneInfo zone."""
from __future__ import annotations

import functools
import math
from datetime import date, datetime, timedelta, timezone

SYNODIC = 29.530588853
MOON_PHASES = ["New", "Waxing crescent", "First quarter", "Waxing gibbous",
               "Full", "Waning gibbous", "Last quarter", "Waning crescent"]
MOON_BUCKETS = ["New", "Waxing", "Full", "Waning"]
# where the moon is in an hour (moon_spot)
MOON_SPOTS = ["Overhead", "Underfoot", "Rising or setting", "In between"]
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


def moon_at(utc: datetime, lat: float, lon: float) -> tuple[float, float]:
    """(hour angle, altitude) of the moon in degrees at a naive UTC time. Hour angle: 0 is overhead (its highest), 180 or
    -180 underfoot. The main terms of the moon's orbit only: within half a degree, so a couple of minutes."""
    r = math.radians
    d = (utc - datetime(2000, 1, 1, 12)).total_seconds() / 86400
    far, node = r(134.963 + 13.064993 * d), r(93.272 + 13.229350 * d)
    from_sun, sun = r(297.850 + 12.190749 * d), r(357.529 + 0.98560028 * d)
    lon_ = r(218.316 + 13.176396 * d + 6.289 * math.sin(far) + 1.274 * math.sin(2 * from_sun - far)
             + 0.658 * math.sin(2 * from_sun) + 0.214 * math.sin(2 * far) - 0.186 * math.sin(sun)
             - 0.114 * math.sin(2 * node))
    lat_ = r(5.128 * math.sin(node) + 0.281 * math.sin(far + node) + 0.278 * math.sin(far - node)
             + 0.173 * math.sin(2 * from_sun - node))
    tilt, here = r(23.4393), r(lat)
    ra = math.atan2(math.sin(lon_) * math.cos(tilt) - math.tan(lat_) * math.sin(tilt), math.cos(lon_))
    dec = math.asin(math.sin(lat_) * math.cos(tilt) + math.cos(lat_) * math.sin(tilt) * math.sin(lon_))
    ha = (280.46062 + 360.98564737 * d + lon - math.degrees(ra) + 180) % 360 - 180
    alt = math.asin(math.sin(here) * math.sin(dec) + math.cos(here) * math.cos(dec) * math.cos(r(ha)))
    return ha, math.degrees(alt)


MOON_UP = 0.125          # the moon's center at moonrise and moonset, degrees: its nearness, size and the air's bending


def _utc(t: datetime, zone) -> datetime:
    return t.replace(tzinfo=zone).astimezone(timezone.utc).replace(tzinfo=None)


def moon_spot(h: datetime, lat, lon, zone) -> str | None:
    """Where the moon is in the clock hour h..h+1 (at its middle): Overhead or Underfoot within about an hour of it,
    Rising or setting within 45 minutes, else In between. None without a location."""
    if lat is None or lon is None:
        return None
    mid = _utc(h, zone) + timedelta(minutes=30)
    ha, _ = moon_at(mid, lat, lon)
    if abs(ha) <= 15:
        return "Overhead"
    if abs(ha) >= 165:
        return "Underfoot"
    before, after = (moon_at(mid + timedelta(minutes=m), lat, lon)[1] > MOON_UP for m in (-45, 45))
    return "Rising or setting" if before != after else "In between"


@functools.lru_cache(maxsize=512)
def moon_times(d: date, lat: float, lon: float, zone) -> dict:
    """The first time that local day the moon is overhead, underfoot, rises and sets (naive local times). None: it
    doesn't that day (the moon comes about 50 minutes later each day, so now and then one falls out)."""
    t, end = (_utc(datetime(x.year, x.month, x.day), zone) for x in (d, d + timedelta(days=1)))
    out = dict.fromkeys(("overhead", "underfoot", "rise", "set"))
    step = timedelta(minutes=10)

    def found(key, share):
        if out[key] is None:
            at = t + step * share
            if at < end:
                out[key] = at.replace(tzinfo=timezone.utc).astimezone(zone).replace(tzinfo=None)
    ha, alt = moon_at(t, lat, lon)
    while t < end:
        ha2, alt2 = moon_at(t + step, lat, lon)
        if ha < 0 <= ha2:
            found("overhead", -ha / (ha2 - ha))
        elif ha2 < ha:                                 # past 180: it starts again at -180
            found("underfoot", (180 - ha) / (ha2 + 360 - ha))
        if (alt > MOON_UP) != (alt2 > MOON_UP):
            found("rise" if alt2 > alt else "set", (MOON_UP - alt) / (alt2 - alt))
        t, ha, alt = t + step, ha2, alt2
    return out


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


@functools.lru_cache(maxsize=512)
def _winter_offset(year: int, zone) -> timedelta:
    """The zone's offset from UTC outside daylight time that year (the smaller of January's and July's)."""
    return min(datetime(year, m, 1, 12, tzinfo=zone).utcoffset() for m in (1, 7))


def moment(stamp: datetime, clock: str, zone) -> datetime:
    """The UTC time of a stamp from a camera whose clock never changes (always_dst, always_std)."""
    off = _winter_offset(stamp.year, zone) + timedelta(hours=clock == "always_dst")
    return stamp.replace(tzinfo=timezone(off)).astimezone(timezone.utc).replace(tzinfo=None)


def corrected_time(cam_time: datetime, clock: str, offset_hours: float, zone) -> datetime:
    """Camera stamp -> local wall-clock time.
    local: the camera follows DST (no change). always_dst: it stays on daylight time all year, so it reads
    1 h fast during standard time. always_std: it never moves to daylight time, so it reads 1 h slow in summer.
    Those two never jump, so each reading is one exact moment (UTC), turned into local time: also right in the hours
    around both clock changes."""
    t = cam_time
    if clock in ("always_dst", "always_std"):
        t = moment(t, clock, zone).replace(tzinfo=timezone.utc).astimezone(zone).replace(tzinfo=None, fold=0)
    return t + timedelta(hours=offset_hours or 0)
