"""The forecast model's parts, shared by the forecast (forecast.build) and its self-check (selfcheck.py), so the
check scores exactly the model the forecast runs. Every formula is in docs/forecast-math.md.

- gather(): a selection's photos, sightings and weather, per property: the hours each property's cameras ran, how
  many ran, when people were there.
- attrs(): what the model knows about one hour (its categories).
- encode() / fit(): one-hot columns and an L2 logistic regression, recent weeks weighted more (half-life).
- Calibration (Platt scaling, learned by the self-check from its out-of-sample predictions), the 2-hour sit chance
  with the two hours linked (not independent), and the "usual" a sit is compared with.
"""
from __future__ import annotations

import bisect
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np

from . import astro, clock, db, events, places, views, weather

TEMP_BANDS = [(-99, 30, "Below 30°F"), (30, 40, "30s"), (40, 50, "40s"), (50, 60, "50s"),
              (60, 70, "60s"), (70, 80, "70s"), (80, 199, "80°F+")]
SINCE = [(12, "under 12 h"), (48, "12–48 h"), (120, "2–5 days"), (float("inf"), "5+ days")]
# the hour's temperature against the same hour over the 7 days before it (from the weather already stored)
TANOM = [(-99, -8, "much colder"), (-8, -3, "colder"), (-3, 3, "near the week's"), (3, 8, "warmer"),
         (8, 99, "much warmer")]
# the owner's season dates (Settings): days from the peak of the rut, days from the season opener
RUT = [(-21, -7, "pre-rut"), (-7, 8, "peak rut"), (8, 22, "post-rut")]
OPENER = [(0, 3, "opening days"), (3, 15, "first two weeks"), (15, 90, "later season")]
CAMS = ["1", "2", "3+"]
# one weather measure at a time, each tried by itself (FACTORS)
WIND = [(-1, 5, "calm"), (5, 10, "light"), (10, 15, "breezy"), (15, 999, "windy")]                 # mph
RAIN = [(-1, 0.005, "dry"), (0.005, 0.05, "light rain"), (0.05, 99, "rain")]                        # inches in the hour
CLOUD = [(-1, 25, "clear"), (25, 75, "some clouds"), (75, 101, "cloudy")]                           # %
PRESSURE = [(0, 1010, "low"), (1010, 1020, "middle"), (1020, 1200, "high")]                          # hPa
FRONT_H, FRONT = 6, [(-99, -2, "falling"), (-2, 2, "steady"), (2, 99, "rising")]                     # hPa over 6 hours
BUSY = [(0, 1, "nobody"), (1, 3, "1 or 2 visits"), (3, 999, "3 or more visits")]                    # people, in the last 7 days
# the sun's clock: hours from the nearer of sunrise and sunset, without steps (hats): 20 minutes after sunrise is 2/3 "sunrise"
# and 1/3 "an hour after". It moves with the season, as deer do; the clock hour doesn't
SUN = [f"rise{k:+d}" for k in range(-4, 5)] + [f"set{k:+d}" for k in range(-4, 5)]
# the season without steps: a knot about every 3 weeks of the year (the last runs into the first), and every 2 weeks around the owner's peak of the rut
RUT_STEP, RUT_KNOTS = 14, 3
SEASON = [str(k) for k in range(18)]
RUT_CURVE = [f"{k * RUT_STEP:+d}" for k in range(-RUT_KNOTS, RUT_KNOTS + 1)]
RUT_DAY = ["rut, by day", "rut, by night"]    # within 10 days of the peak: bucks move by day then
FEEDER = ["feeder on", "feeding hour", "feeder's first 2 weeks"]
VALUES = {"block": [f"{h:02d}" for h in range(0, 24, 2)], "light": astro.LIGHTS,
          "temp": [b[2] for b in TEMP_BANDS], "moon": astro.MOON_BUCKETS, "moonpos": astro.MOON_SPOTS, "since": [b for _, b in SINCE],
          "cams": CAMS, "tanom": [b[2] for b in TANOM], "rut": [b[2] for b in RUT] + ["not rut"],
          "opener": ["before the opener"] + [b[2] for b in OPENER],
          "wind": [b[2] for b in WIND], "rain": [b[2] for b in RAIN], "cloud": [b[2] for b in CLOUD], "pressure": [b[2] for b in PRESSURE],
          "front": [b[2] for b in FRONT], "busy": [b[2] for b in BUSY], "sun": SUN, "season": SEASON, "rutcurve": RUT_CURVE, "rutday": RUT_DAY,
          "feeder": FEEDER}
SEASON_FEATS = ("rut", "opener")
DATED_FEATS = SEASON_FEATS + ("rutcurve", "rutday")      # nothing to go by without the owner's dates
# What the self-check tries one at a time, on top of (or taken out of) the version that did best, each on weeks it hadn't seen:
# key -> (its name, what kind of thing it is, the facts it adds). One is used only where it earned its place (selfcheck.factors)
FACTORS = {
    "sun": ("Hours from sunrise and sunset", "time", ("sun",)),
    "temp": ("Temperature", "weather", ("temp",)),
    "tanom": ("Warmer or colder than the week before", "weather", ("tanom",)),
    "wind": ("Wind", "weather", ("wind",)),
    "rain": ("Rain", "weather", ("rain",)),
    "cloud": ("Clouds", "weather", ("cloud",)),
    "pressure": ("Air pressure", "weather", ("pressure",)),
    "front": ("Pressure rising or falling", "weather", ("front",)),
    "moonpos": ("Where the moon is", "moon", ("moonpos",)),
    "moon": ("Moon phase", "moon", ("moon",)),
    "season": ("Time of year", "season", ("season",)),
    "rut": ("The rut and the opener, in stretches", "season", SEASON_FEATS),
    "rutcurve": ("The rut, day by day", "season", ("rutcurve", "rutday")),
    "since": ("Time since people were there", "people", ("since",)),
    "busy": ("How many people visits that week", "people", ("busy",)),
    "feeder": ("The feeder and its hours", "feeder", ("feeder",)),
    "gear": ("Each camera, and where it was aimed", "camera", ("gear",)),
}

# persons: the detector's, or a box the owner said is a person ("Wrong animal?", corrections.py)
PHOTOS_SQL = ("SELECT ts, camera, temp_f, ir, persons + EXISTS (SELECT 1 FROM user_labels u WHERE u.photo_id = "
              "photos.photo_id AND u.counted = 'person') AS persons FROM photos WHERE status = 'done' "
              "AND " + db.TS_OK + " ORDER BY ts")
ACTIVE_GAP_H = 72        # camera hours count as "running" inside stretches with photos at least every 72 h
# a camera whose photos stop more than ACTIVE_GAP_H before the property's last photo, but less than PENDING_DAYS,
# is "waiting": most likely an SD card not pulled yet. The property's hours after its last photo are left out of the
# fit and the self-check (Prop.until) until its photos arrive; silent for longer, it counts as removed
MAIN_SHARE = 0.5          # a camera that took at least this share of a property's photos in its last 4 weeks
PENDING_DAYS = 120       # about a season: within one, a camera that stops is waited for, so taking its hours back
                         # in (and the motion-only cameras' hours alone) never swings the forecast mid-season
                         # (a newer camera never ends that by itself: only the owner knows the card is gone)
SIT_K = (0.5, 1.5)       # bounds of the linked-hours factor k

# The model the forecast runs: which facts it uses, how fast old weeks fade (half-life in days, None: never) and
# the L2 strength (C: smaller pulls the weights harder toward 0). DEFAULT was picked by the backtest in
# docs/forecast-math.md; the self-check keeps it, or the version with the season dates or the moon's phase, per animal,
# whichever scores better on the server's own photos. No weather and no moon are in it: they count only where
# the check shows they make the forecast better (FACTORS), like every other extra. LEGACY is the model before v0.1.38, kept for the backtest's "before" column.
DEFAULT = {"feats": ["block", "light", "since", "prop"], "half_life_days": 28, "c": 0.5}
# two more the self-check can pick: old weeks fading twice as fast, for a place that changes quickly, and the clock and the
# light alone, for an animal with too few visits to learn more from
RECENT = dict(DEFAULT, half_life_days=14)
SIMPLE = dict(DEFAULT, feats=["block", "light", "prop"])
LEGACY = {"feats": ["block", "light", "temp", "moon", "since"], "half_life_days": None, "c": 0.5}


# after a change that alters what the cameras see (Prop.changes): the hours before it count this much, so the new ones lead sooner.
# Tried by the check like the rest ("before": None: they count in full)
BEFORE_CHANGE = 0.25


def config_key(cfg: dict) -> str:
    return "{}|{}|{}".format(",".join(cfg["feats"]), cfg.get("half_life_days"), cfg.get("c")) + (f"|{cfg['before']}" if cfg.get("before") else "")


def has_factor(cfg: dict, key: str) -> bool:
    return all(f in cfg["feats"] for f in FACTORS[key][2])


def toggled(cfg: dict, key: str) -> dict:
    """cfg with the factor put in, or taken out if it's in."""
    mine = FACTORS[key][2]
    rest = [f for f in cfg["feats"] if f not in mine]
    return dict(cfg, feats=rest if has_factor(cfg, key) else rest + list(mine))


def with_season(cfg: dict) -> dict:
    return dict(cfg, feats=[f for f in cfg["feats"] if f not in SEASON_FEATS] + list(SEASON_FEATS))


def with_phase(cfg: dict) -> dict:
    return dict(cfg, feats=[f for f in cfg["feats"] if f != "moon"] + ["moon"])


def temp_band(v):
    if v is None:
        return None
    return next((n for lo, hi, n in TEMP_BANDS if lo <= v < hi), None)


def band(bands, v, other=None):
    if v is None:
        return None
    return next((n for lo, hi, n in bands if lo <= v < hi), other)


def since_bucket(hours):
    return None if hours is None else next(b for lim, b in SINCE if hours < lim)


def since_people(h: datetime, people: list[datetime]):
    """Hours from the last people visit that began before hour h started, to h (None: none yet). A visit later in
    hour h doesn't count for h: the forecast can't know it at the start of the hour, and counting it let a person
    who came after the deer that hour look like the cause."""
    i = bisect.bisect_left(people, h)
    return None if i == 0 else (h - people[i - 1]).total_seconds() / 3600


def hats(x: float, step: float, lo: int, hi: int) -> dict[int, float]:
    """x as shares of the two knots around it (every step, numbered lo to hi; beyond them, the end knot): a curve with no steps."""
    v = min(max(x / step, lo), hi)
    k = min(int(np.floor(v)), hi - 1)
    return {i: w for i, w in ((k, k + 1 - v), (k + 1, v - k)) if w > 0}


def sun_shares(h: datetime, pl, zone) -> dict | None:
    if not pl.has_location:
        return None
    rise, sset = astro.sun_times(h.date(), pl.lat, pl.lon, zone)
    mid = h + timedelta(minutes=30)
    a, b = (mid - rise).total_seconds() / 3600, (mid - sset).total_seconds() / 3600
    name, x = ("rise", a) if abs(a) <= abs(b) else ("set", b)
    return {f"{name}{k:+d}": w for k, w in hats(x, 1, -4, 4).items()}


def season_shares(d: date) -> dict:
    return {str(k % len(SEASON)): w for k, w in hats((d - date(d.year, 1, 1)).days, (date(d.year + 1, 1, 1) - date(d.year, 1, 1)).days / len(SEASON), 0, len(SEASON)).items()}


def rut_shares(d: date, md) -> dict | None:
    if md is None:
        return None
    k = days_from(d, md)
    return {f"{i * RUT_STEP:+d}": w for i, w in hats(k, RUT_STEP, -RUT_KNOTS, RUT_KNOTS).items()} if abs(k) <= RUT_STEP * (RUT_KNOTS + 1) else {}


def busy_bucket(h: datetime, people: list[datetime]) -> str:
    """How many visits by people began in the 7 days before h."""
    return band(BUSY, bisect.bisect_left(people, h) - bisect.bisect_left(people, h - timedelta(days=7)))


def cams_bucket(n: int) -> str | None:
    return None if n <= 0 else CAMS[min(n, 3) - 1]


def month_day(v) -> tuple[int, int] | None:
    """A season date the owner entered ("2026-11-14" or "11-14"): its month and day, the same every year."""
    if not v:
        return None
    m = re.fullmatch(r"(?:\d{4}-)?(\d{1,2})-(\d{1,2})", str(v).strip())
    if not m:
        return None
    mo, d = int(m.group(1)), int(m.group(2))
    try:
        date(2024, mo, d)            # a leap year: Feb 29 is allowed
    except ValueError:
        return None
    return mo, d


def md_text(v) -> str:
    """A season date as stored: "MM-DD", or "" if it isn't one."""
    md = month_day(v)
    return f"{md[0]:02d}-{md[1]:02d}" if md else ""


def days_from(d: date, md: tuple[int, int]) -> int:
    """Days from the date md (month, day) nearest to d: negative before it, positive after."""
    best = None
    for y in (d.year - 1, d.year, d.year + 1):
        try:
            x = date(y, *md)
        except ValueError:            # Feb 29 in a year without one
            x = date(y, md[0], 28)
        k = (d - x).days
        if best is None or abs(k) < abs(best):
            best = k
    return best


def days_since(d: date, md: tuple[int, int]) -> int:
    """Days since this season's date md (the last one on or before d)."""
    for y in (d.year, d.year - 1):
        try:
            x = date(y, *md)
        except ValueError:
            x = date(y, md[0], 28)
        if x <= d:
            return (d - x).days
    return 366


def rut_bucket(d: date, md) -> str | None:
    return None if md is None else band(RUT, days_from(d, md), "not rut")


def opener_bucket(d: date, md) -> str | None:
    return None if md is None else band(OPENER, days_since(d, md), "before the opener")


def active_hours(times: list[datetime], zone=None) -> list[datetime]:
    """The clock hours one camera was running: between two photos at most ACTIVE_GAP_H apart, or with a photo in them.
    A longer silence is unknown from end to end (a dead battery, a full card): none of its hours count. zone: the hours between two
    photos are the real ones, also across a clock change."""
    if not times:
        return []
    times = sorted(times)
    out, j = [], 0
    h = times[0].replace(minute=0, second=0)
    end = times[-1].replace(minute=0, second=0)
    gap = timedelta(hours=ACTIVE_GAP_H)
    near = lambda a, b: b - a <= gap if zone is None or abs(b - a - gap) > timedelta(hours=2) else _utc(b, zone) - _utc(a, zone) <= gap
    while h <= end:
        while j < len(times) and times[j] < h:
            j += 1
        prev = times[j - 1] if j else None
        nxt = times[j] if j < len(times) else None
        if (prev and nxt and near(prev, nxt)) or (nxt and nxt - h < timedelta(hours=1)):
            out.append(h)
        elif nxt:                                 # a break longer than that (or one photo dated 2099): straight to its end
            h = nxt.replace(minute=0, second=0)
            continue
        h += timedelta(hours=1)
    return out


def _utc(t: datetime, zone) -> datetime:
    return t.replace(tzinfo=zone).astimezone(timezone.utc)


def group_visits(times: list[datetime], gap: timedelta) -> list[datetime]:
    """Start times of runs of photos no more than gap apart."""
    starts, last = [], None
    for t in sorted(times):
        if last is None or t - last > gap:
            starts.append(t)
        last = t
    return starts


@dataclass
class Prop:
    """One property's part of a selection."""
    pl: places.Place
    cams: list[str]
    act: list[datetime]                       # the hours a camera was running, sorted
    ncam: dict[datetime, int]                 # cameras running in each of them
    rec: dict                                 # recorded weather by hour
    fc: dict                                  # forecast weather by hour
    people: list[datetime]
    sightings: list[tuple[datetime, str]]
    auto: datetime | None                     # an automatic feeder's start
    cams_now: int                             # cameras running at the end of the data (for the coming week)
    rows: list[dict] = field(default_factory=list)
    shoot: list[bool] = field(default_factory=list)
    csight: list[tuple[datetime, str, str]] = field(default_factory=list)   # the sightings with their camera
    moments: list | None = None                   # the UTC time of each of csight (moments.py)
    dates: dict = field(default_factory=dict)     # its season dates (season_dates)
    keyhours: dict = field(default_factory=dict)  # running hours of each camera, or same-spot group (views.py)
    # hours that only copy another property's: run only by cameras watching the same spot as that property's
    # cameras, while those ran too. Its own forecast keeps them; a view's combined numbers count them once
    dup_hours: set = field(default_factory=set)
    # the fit and the self-check use the hours up to this one only: a camera's photos haven't arrived yet (None: all)
    until: datetime | None = None
    # busy cameras that stopped within PENDING_DAYS and aren't waited for, with why: (last photo, "taken_down" or "stopped"),
    # oldest first. The forecast says so (gone_note); no card pull is coming for them
    gone: list = field(default_factory=list)
    gear: dict = field(default_factory=dict)      # hour -> the cameras that ran, each with its number of moves so far ("creek#1")
    gear_now: list = field(default_factory=list)  # the same for the coming week
    gear_hours: list = field(default_factory=list)      # gear's hours in order
    feed: list = field(default_factory=list)      # the feeder's settings over time: (from, on, {"HH", ...})
    # what changed what the cameras see, oldest first: (when, kind): a camera moved or put up, one that first sent photos while
    # others had, a feeder started, stopped or set to other times
    changes: list = field(default_factory=list)
    spots: dict = field(default_factory=dict)     # camera -> (lat, lon), where known
    wxi: dict = field(default_factory=dict)       # day a weather forecast was made -> {hour: weather}, as it was then (issued.py)


def waiting_until(end: datetime, last_photo: dict, main: set | None = None) -> datetime | None:
    """The hour of the earliest last photo among cameras that are waiting (PENDING_DAYS): the property's hours after
    it would count as watched by the other cameras only, with the waiting camera's visits still on its card. Only a
    main camera waits (main: the keys that took most of the property's photos before they stopped, MAIN_SHARE): a
    sparse motion-only camera that goes quiet for weeks leaves the busy camera's hours as they are."""
    pend = [t for k, t in last_photo.items()
            if timedelta(hours=ACTIVE_GAP_H) < end - t <= timedelta(days=PENDING_DAYS) and (main is None or k in main)]
    return min(pend).replace(minute=0, second=0, microsecond=0) if pend else None


def left_out(p: "Prop") -> tuple[int, int]:
    """What a waiting camera keeps out of the fit and the self-check at property p: the running hours after its last
    photo (Prop.until), and how many cameras (a same-spot group counts once) ran in them. (0, 0): nothing waits."""
    if p.until is None:
        return 0, 0
    return (sum(h > p.until for h in p.act),
            sum(any(h > p.until for h in hs) for hs in p.keyhours.values()))


def cutoff_note(p: "Prop") -> str | None:
    """The cutoff in plain words: the day the forecast is checked through, and whose photos wait. None: no cutoff."""
    if p.until is None:
        return None
    _, n = left_out(p)
    return (f"Checked through {p.until:%b} {p.until.day}, when one camera’s photos stop. Newer photos from {n} "
            f"camera{'' if n == 1 else 's'} count after its next card pull.")


LATE_H = 12          # a camera whose photos usually come this many hours late: its silence isn't news yet


def late_cameras(con, cams, zone) -> set:
    """The cameras whose photos mostly get here LATE_H or more after they were taken (a card pulled now and then, a cellular one
    that sends in batches), by their last 4 weeks of photos. What came in on a camera's first day here is left out: its history
    was copied in then, late whatever the camera."""
    out = set()
    for c in cams:
        rows = con.execute(f"SELECT ts, processed_at FROM photos WHERE camera = ? AND status = 'done' AND {db.TS_OK} AND processed_at IS NOT NULL AND "
                           "substr(processed_at, 1, 10) > (SELECT substr(min(processed_at), 1, 10) FROM photos WHERE camera = ? AND status = 'done') "
                           "ORDER BY ts DESC LIMIT 500", (c, c)).fetchall()
        late = []
        for ts, at in rows:
            a, b = db.visit_time(at), db.parse_ts(ts)
            if a is not None and db.parse_ts(rows[0][0]) - b <= timedelta(days=28):
                late.append((a - b).total_seconds() / 3600)
        if len(late) >= 10 and float(np.median(late)) >= LATE_H:
            out.add(c)
    return out


def main_cameras(Pp, vkey: dict, last_photo: dict, days=28) -> set:
    """The keys that took at least MAIN_SHARE of the property's photos in the 4 weeks before their own last photo."""
    out = set()
    for k, t in last_photo.items():
        lo = t - timedelta(days=days)
        win = [vkey.get(r["camera"], r["camera"]) for ts, r in Pp if lo <= ts <= t]
        if win and win.count(k) >= MAIN_SHARE * len(win):
            out.add(k)
    return out


TAKEN_DOWN = "removed"     # a logged visit of this kind (refills.kind) with a camera: the owner took it down


def taken_down(con, vkey: dict, last_photo: dict, cut: str | None = None) -> dict:
    """The keys (with why: "taken_down" or "stopped") whose camera the owner logged as taken down ("I was at a camera" → Took the camera down), or as stopped
    (a dead battery: events.py), at or after its last photo (or up to ACTIVE_GAP_H before it: the time logged is rarely to the minute). Its photos
    aren't coming, so it isn't waited for. Photos it takes later (it went back out) end that: it waits like any
    other camera again. One logged as stopped long after its last photo is still waited for: what it took until then is
    on its card. A visit dated after cut (db.future_cutoff: a typo'd year) hasn't happened and ends nothing.
    This, deleting the camera and PENDING_DAYS are the only things that end a wait: a newer camera never does by
    itself, however busy it is (an SD-card camera and a cellular one put up after its last photo is a common
    setup, and the card is still out there)."""
    out = {}
    latest = datetime.fromisoformat(cut) if cut else None
    slack = timedelta(hours=ACTIVE_GAP_H)
    back = {}               # the newest time each camera was logged as running again or put up
    for ts, cam, _ in con.execute("SELECT ts, camera, kind FROM refills WHERE kind IN (?, ?) AND camera IS NOT NULL", events.STARTS):
        t = db.visit_time(ts)
        if t is not None and (latest is None or t <= latest):
            back[cam] = max(t, back.get(cam, t))
    for ts, cam, kind in con.execute("SELECT ts, camera, kind FROM refills WHERE kind IN (?, ?) AND camera IS NOT NULL", events.STOPS):
        k = vkey.get(cam, cam)
        try:
            t = datetime.fromisoformat(ts).replace(tzinfo=None)
        except (TypeError, ValueError):
            continue
        if latest is not None and t > latest:
            continue
        if back.get(cam, t) > t:           # it ran again since: whatever it took is still to come
            continue
        if kind == "off" and k in last_photo and last_photo[k] - t > timedelta(hours=24):       # it took photos for a day more: it was running
            continue
        if k in last_photo and t >= last_photo[k] - slack and (kind == TAKEN_DOWN or t <= last_photo[k] + slack):
            out[k] = "taken_down" if kind == TAKEN_DOWN else out.get(k, "stopped")
    return out


def behind(con, sel, cut: str, now: datetime) -> list[dict]:
    """The cameras whose newest photo here is more than ACTIVE_GAP_H old (and less than PENDING_DAYS): [{"camera",
    "name", "property_id", "last_photo"}], the longest wait first. Only what the server has: a camera that sent nothing
    may have seen nothing, or its card isn't in yet, and nothing here tells which. Not one logged as taken down, nor one
    without a photo. cut: photos dated later (a wrong clock) don't count."""
    rows = [r for r in con.execute(
        "SELECT c.camera, c.name, c.property_id, (SELECT max(p.ts) FROM photos p WHERE p.camera = c.camera AND p.status = "
        f"'done' AND {db.TS_OK} AND p.ts <= ?) AS last_photo FROM cameras c", (cut,)) if r["camera"] in sel and r["last_photo"]]
    last = {r["camera"]: db.parse_ts(r["last_photo"]) for r in rows}
    down = taken_down(con, {}, last, cut)
    return sorted(({**{k: r[k] for k in ("camera", "property_id", "last_photo")}, "name": r["name"] or r["camera"]}
                   for r in rows if r["camera"] not in down
                   and timedelta(hours=ACTIVE_GAP_H) < now - last[r["camera"]] <= timedelta(days=PENDING_DAYS)),
                  key=lambda x: (x["last_photo"], x["camera"]))


def behind_note(rows: list[dict], most: int = 3) -> str | None:
    """Which cameras these counts wait for, in plain words with the day of each one's newest photo. None: none."""
    if not rows:
        return None
    said = [f"{r['name']}’s newest photo is from {db.parse_ts(r['last_photo']):%b} {db.parse_ts(r['last_photo']).day}"
            for r in rows[:most]]
    if len(rows) > most:
        n = len(rows) - most
        said.append(f"{n} more camera{'' if n == 1 else 's'} {'is' if n == 1 else 'are'} behind too")
    text = said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]
    return text + f". Any photos {'it' if len(rows) == 1 else 'they'} took since aren’t in yet, so these counts leave them out."


def gone_note(p: "Prop") -> str | None:
    """What's true for a busy camera that stopped and isn't waited for (Prop.gone), in plain words: the day its
    photos stop and why nothing is held back for it. No camera is named. None: no such camera."""
    if not p.gone:
        return None
    t, n = p.gone[0][0], len(p.gone)
    cams = "One camera’s photos stop" if n == 1 else f"{n} cameras’ photos stop, the first"
    why = {w for _, w in p.gone}
    how = "taken down or stopped" if len(why) > 1 else "stopped" if why == {"stopped"} else "taken down"
    return (f"{cams} on {t:%b} {t.day}, and {'it was' if n == 1 else 'they were'} logged as {how}: no card "
            "pull is waited for, and the forecast learns from the cameras running since.")


# for the owner, beside a cutoff: a wait ends only when the card comes in, when the camera is logged as taken down
# (or deleted), or after PENDING_DAYS. Never guessed from a newer camera, so it's said what to do
WAIT_HINT = "Took that camera down? Log it and the check catches up."


def camera_spots(con) -> dict[str, tuple[float, float]]:
    """camera -> (lat, lon), for those on the map."""
    return {r[0]: (r[1], r[2]) for r in con.execute("SELECT camera, lat, lon FROM cameras WHERE lat IS NOT NULL AND lon IS NOT NULL")}


WALK_MPS, ACROSS_MAX = 0.5, timedelta(minutes=30)     # a deer feeding along; a longer gap than this is another visit
ACROSS = timedelta(minutes=5)                          # added to the gap between two cameras that aren't on the map


def across(gap: timedelta, a, b) -> timedelta:
    """How long after camera a's last photo one at camera b is still the same visit: the gap, and the time to walk there."""
    if a is None or b is None:
        more = ACROSS
    else:
        k = np.cos(np.radians(a[0]))
        more = timedelta(seconds=float(np.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * k)) / WALK_MPS)
    return max(gap, min(gap + more, ACROSS_MAX))


def visit_runs(csight, labs, gap: timedelta, spots: dict | None = None, moments: list | None = None) -> list[tuple[datetime, datetime, list[str]]]:
    """Visits of one animal group at one property: (start, end, cameras). Photos no more than gap apart are one visit, whatever
    camera took them; so are photos at another camera as long after as it takes to walk there (across): the same animals
    passing along, not new ones. spots: camera -> (lat, lon), where known. moments: the UTC time of each (Prop.moments), which the gaps
    are measured in; None: the local ones."""
    out, last, end = [], {}, None
    spots = spots or {}
    for u, (t, c, lab) in sorted((u, x) for u, x in zip(moments or [x[0] for x in csight], csight) if x[2] in labs):
        if out and (u - end <= gap or any(k != c and u - at <= across(gap, spots.get(k), spots.get(c)) for k, at in last.items())):
            s, _, cs = out[-1]
            out[-1] = (s, t, cs if c in cs else cs + [c])
        else:
            out.append((t, t, [c]))
            last = {}
        last[c] = end = u
    return out


def visit_starts(p: "Prop", labs, gap: timedelta) -> list[datetime]:
    """When each visit of the group began at p, one that passed several cameras counted once."""
    return [s for s, _, _ in visit_runs(p.csight, set(labs), gap, p.spots, p.moments)]


def seen_hours(p: "Prop", labs) -> set[datetime]:
    """The hours with a photo of the group: an animal that stays counts in each of them, not only in the one it came in."""
    return {t.replace(minute=0, second=0, microsecond=0) for t, lab in p.sightings if lab in labs}


def gather(con, s, sel: set[str]) -> list[Prop]:
    """Every property in the camera selection sel that has running hours, with its history rows (attrs)."""
    pls = places.places(con, s)
    cp = places.camera_props(con)
    # cameras that watch the same spot (views.py): their running hours count once on a property, and across
    # properties the copies are marked (dup_hours), never taken away from a property's own forecast
    vkey = views.counting_keys(con, sel)
    sh = views.shared(con, sel)
    cut = db.future_cutoff(s.zone)        # photos dated in the future (a wrong camera clock) aren't history
    photos = [(db.parse_ts(r["ts"]), r) for r in con.execute(PHOTOS_SQL) if r["camera"] in sel and r["ts"] <= cut]
    sightings, utc = [], []
    for ts, at, cam, lab in con.execute("SELECT s.ts, p.ts_utc, s.camera, s.label FROM sightings s LEFT JOIN photos p USING (photo_id) WHERE " + db.TS_OK.replace("ts", "s.ts")):
        if cam in sel and ts <= cut:
            sightings.append((db.parse_ts(ts), cam, lab))
            utc.append(db.parse_ts(at) if at else _utc(sightings[-1][0], s.zone).replace(tzinfo=None))
    evs = events.of_cameras(con, cut)
    refills = defaultdict(list)
    for ts, pid in con.execute(events.TRIPS_SQL):     # not the ones nobody was there for
        t = db.visit_time(ts)             # a junk stored time (a hand edit, an odd restore) is skipped, not fatal
        if t is not None:
            refills[pid].append(t)
    feeders = {r["property_id"]: r for r in con.execute("SELECT property_id, enabled, since, times FROM feeders")}
    fed, at = feeder_times(con, feeders), camera_spots(con)
    # each property's photos and each camera's photo times, in one pass (not one pass per property and camera: a
    # second or more a build with 300,000 photos and 30 cameras)
    by_prop, cam_times = defaultdict(list), defaultdict(list)
    for t, r in photos:
        by_prop[cp[r["camera"]]].append((t, r))
        cam_times[r["camera"]].append(t)
    out = []
    for pid in sorted({cp[c] for c in sel}):
        pl = pls[pid]
        dates = season_dates(s, pl)
        Pp = by_prop.get(pid, [])
        cams = sorted({r["camera"] for _, r in Pp})
        keys = sorted({vkey.get(c, c) for c in cams})
        own = {c: set(events.without(active_hours(cam_times[c], s.zone), events.outages(evs.get(c, ()), cam_times[c]), cam_times[c])) for c in cams}
        # a spot watched by several cameras ran whenever one of them did, and counts once
        per_cam = {k: sorted(set().union(*(own[c] for c in cams if vkey.get(c, c) == k))) for k in keys}
        ncam = Counter(h for hs in per_cam.values() for h in hs)
        act = sorted(ncam)
        if not act:
            continue
        trips, last = [], None
        for t, r in Pp:
            if r["persons"]:
                if last is None or t - last >= timedelta(hours=1):
                    trips.append(t)
                last = t
        people = sorted(set(trips) | set(refills.get(pid, [])))
        fr = feeders.get(pid)
        try:
            auto = datetime.fromisoformat(fr["since"]) if fr and fr["enabled"] and fr["since"] else None
        except ValueError:                    # a junk stored date (a hand edit, an odd restore): not known
            auto = None
        # cameras running now: those with a photo in the 72 h before the property's last one
        end, last_photo = Pp[-1][0], {vkey.get(r["camera"], r["camera"]): t for t, r in Pp}
        cams_now = sum(1 for k in keys if end - last_photo[k] <= timedelta(hours=ACTIVE_GAP_H)) or 1
        p = Prop(pl, cams, act, dict(ncam), weather.recorded(con, pl.point), weather.forecast(con, pl.point),
                 people, [(t, lab) for t, c, lab in sightings if cp[c] == pid], auto, cams_now)
        p.dates = dates
        p.spots, p.feed, p.wxi = {c: at[c] for c in cams if c in at}, fed.get(pid, []), weather.issued(con, pl.point)
        moves = {c: sorted(t for t, k in evs.get(c, ()) if k in ("moved", "installed")) for c in cams}
        for c in cams:
            for h in own[c]:
                p.gear.setdefault(h, []).append(f"{c}#{bisect.bisect_right(moves[c], h)}")
        p.gear_hours = sorted(p.gear)
        p.gear_now = [f"{c}#{len(moves[c])}" for c in cams if end - cam_times[c][-1] <= timedelta(hours=ACTIVE_GAP_H)]
        p.changes = changes_of(p, evs, {c: cam_times[c][0] for c in cams}, act[0])
        p.rows = [attrs(p, h, s.zone, dates) for h in act]
        p.shoot = [astro.shooting_light(h, pl.lat, pl.lon, s.zone) for h in act]
        p.csight = [(t, c, lab) for t, c, lab in sightings if cp[c] == pid]
        p.moments = [u for u, (_, c, _) in zip(utc, sightings) if cp[c] == pid]
        p.keyhours = {k: set(v) for k, v in per_cam.items()}
        main = main_cameras(Pp, vkey, last_photo)
        down = taken_down(con, vkey, last_photo, cut)
        p.until = waiting_until(end, last_photo, main - set(down))
        # one the owner said still has photos on its card, and a main one whose photos always come late, are waited for from
        # their last photo on, not only after a long silence: another camera's hours since would count without what it saw
        late = {vkey.get(c, c) for c in cams if events.awaiting(evs.get(c, []), cam_times[c]) is not None}
        late |= {vkey.get(c, c) for c in late_cameras(con, cams, s.zone)} & main
        for k in late - set(down):
            if timedelta(hours=1) < end - last_photo[k] <= timedelta(days=PENDING_DAYS):
                p.until = min(p.until or datetime.max, last_photo[k].replace(minute=0, second=0, microsecond=0))
        # the ones that would have been waited for: said in plain words (gone_note), never "after the next card pull"
        p.gone = sorted((last_photo[k], down[k]) for k in main & set(down)
                        if timedelta(hours=ACTIVE_GAP_H) < end - last_photo[k] <= timedelta(days=PENDING_DAYS))
        out.append(p)
    if sh:
        homes = {key: home for key, home in sh.values()}
        by_pid = {p.pl.property_id: p for p in out}
        for p in out:
            away = {k for k, home in homes.items() if home != p.pl.property_id and k in p.keyhours}
            if not away:
                continue
            for h in p.act:
                on = [k for k, hs in p.keyhours.items() if h in hs]
                if on and all(k in away and homes[k] in by_pid and h in by_pid[homes[k]].keyhours.get(k, ())
                              for k in on):
                    p.dup_hours.add(h)
    return out


def feeder_times(con, feeders: dict) -> dict[int, list]:
    """property -> [(from, on, the hours it feeds)], oldest first, from the log of its settings (events.log_feeder) or, for one
    never changed since the log exists, from what it's set to."""
    rows = defaultdict(list)
    for r in con.execute("SELECT property_id, changed_at, enabled, since, times FROM feeder_log ORDER BY log_id"):
        rows[r["property_id"]].append(dict(r))
    for pid, r in feeders.items():
        if pid not in rows:
            rows[pid].append({**dict(r), "changed_at": ""})
    out = {}
    for pid, rs in rows.items():
        got = []
        for r in rs:
            # its own start counts for one switched on; a change is dated when it was made
            t = events.feeder_began(r["since"], r["changed_at"], got[-1][0] if got else None) if r["enabled"] and (not got or not got[-1][1]) else db.visit_time(r["changed_at"] or r["since"] or "")
            try:
                times = {str(x)[:2] for x in json.loads(r["times"] or "[]") if re.fullmatch(r"\d\d:\d\d", str(x))}
            except ValueError:
                times = set()
            if t is None and not got:
                t = datetime.min                 # how it was before the log: from the beginning
            if t is not None:
                got.append((t, bool(r["enabled"]), frozenset(times)))
        out[pid] = sorted(got, key=lambda x: x[0])
    return out


def feeder_shares(p: Prop, h: datetime) -> dict:
    """{} with no feeder on; else that it's on, whether it feeds in the hour or did in the one before, and whether it's new there."""
    on = None
    for t, enabled, times in p.feed:
        if t <= h:
            on = (on[0] if on and enabled else t, times) if enabled else None
    if on is None:
        return {}
    near = {f"{h.hour:02d}", f"{(h.hour - 1) % 24:02d}"} & on[1]
    return {FEEDER[0]: 1.0, **({FEEDER[1]: 1.0} if near else {}), **({FEEDER[2]: 1.0} if h - on[0] < timedelta(days=events.SETTLE_DAYS) else {})}


def changes_of(p: Prop, evs: dict, first_photo: dict, start: datetime) -> list[tuple[datetime, str]]:
    got = [(t, k) for c in p.cams for t, k in evs.get(c, ()) if k in ("moved", "installed")]
    # a camera nobody logged as put up: its first photo, when others had sent some for a while by then
    logged = {c for c in p.cams if any(k == "installed" for _, k in evs.get(c, ()))}
    got += [(t, "new_camera") for c, t in first_photo.items() if c not in logged and t - start > timedelta(days=events.SETTLE_DAYS)]
    was = None
    for t, on, times in p.feed:
        kind = None if (on, times) == was or (was is None and not on) else "feeder_on" if on and (was is None or not was[0]) else "feeder_off" if not on else "feeder_times"
        if kind:
            got.append((t, kind))
        was = (on, times)
    return sorted(x for x in got if x[0] > start)


CHANGE_WORDS = {"moved": "A camera was moved or aimed differently", "installed": "A camera was put up", "new_camera": "A new camera started sending photos",
                "feeder_on": "A feeder was started", "feeder_off": "The feeder was switched off", "feeder_times": "The feeder’s times changed"}


def last_change(props: list[Prop], now: datetime) -> tuple[datetime, str] | None:
    """The newest change of the last SETTLE_DAYS (Prop.changes)."""
    return max((x for p in props for x in p.changes if timedelta(0) <= now - x[0] <= timedelta(days=events.SETTLE_DAYS)), default=None)


def season_dates(s, pl=None) -> dict:
    """The season dates for a property: its own peak of the rut, else the server-wide one (a date that isn't one
    counts as none: that property gets no rut stretch), and the server's season opener."""
    rut = month_day(getattr(pl, "rut_peak", None)) or month_day(getattr(s, "rut_peak", None))
    return {"rut": rut, "opener": month_day(getattr(s, "season_opener", None))}


SEASON_FROM = (7, 1)       # a season runs from July 1 to June 30


def season_start(s, newest: date) -> date:
    """The first day of "this season": the season of the newest photo (one dated after today, the server's time zone,
    counts as today's), so between two seasons it's still the last one. A season runs from July 1 to June 30. The one
    thing of the owner's that moves it: a "Deer season opens" date in March through June (a spring opener) starts it
    that day; an opener from July on lies inside it. Everything called "this season" goes by this."""
    day, opener = min(newest, clock.now(s.zone).date()), month_day(getattr(s, "season_opener", None))
    md = opener if opener and (3, 1) <= opener < SEASON_FROM else SEASON_FROM
    first = date(day.year, *md)
    return first if first <= day else date(day.year - 1, *md)


def _temp(h: datetime, wx: dict):
    """The hour's air temperature from the stored weather, or None: unknown, the same for every hour without it.
    Never the camera's own thermometer: a camera only reads it when it takes a photo, so "temperature known" would
    mean "something walked by this hour" and hand the model the answer (with no location saved, or no weather
    stored for the hour, it once did: the self-check then passed on photos where nothing predicted anything)."""
    w = wx.get(h)
    return w["temp_f"] if w and w.get("temp_f") is not None else None


def _tanom(p: Prop, h: datetime, t, wx: dict, known_until: datetime | None = None):
    """The hour's temperature less the mean of the same hour on the 7 days before (at least 3 of them known). known_until: from then on only
    wx, the forecast there was, says how warm a day before was."""
    if t is None:
        return None
    past = []
    for k in range(1, 8):
        g = h - timedelta(days=k)
        w = (p.rec.get(g) if known_until is None or g < known_until else None) or wx.get(g)
        if w and w.get("temp_f") is not None:
            past.append(w["temp_f"])
    return None if len(past) < 3 else band(TANOM, t - sum(past) / len(past))


FED = {b: 1 / 3 for _, b in SINCE[:-1]}     # an automatic feeder: the average of the fed buckets (under 5 days)
SIT = SINCE[0][1]                              # "under 12 h": the hunter's own sit counts as people at the spot


def future_since(p: Prop, h: datetime, shoot: bool, known_until: datetime):
    """"Since people" for an hour of the coming week, known only up to known_until. In shooting light the hunter
    is there for the sit ("count your sit itself": under 12 h). Other hours: from an automatic feeder's start, the
    average of the fed buckets; else counted on from the last people visit known, as if nobody goes meanwhile."""
    if shoot:
        return SIT
    if p.auto is not None and h >= p.auto:
        return FED
    i = bisect.bisect_left(p.people, known_until)
    return None if i == 0 else since_bucket((h - p.people[i - 1]).total_seconds() / 3600)


def attrs(p: Prop, h: datetime, zone, dates: dict, future: bool = False, shoot: bool = False,
          known_until: datetime | None = None) -> dict:
    """What the model knows about hour h at property p. future: an hour of the coming week (forecast weather, the
    cameras running now, "since people" as future_since() guesses it from what's known up to known_until)."""
    pl = p.pl
    lit = astro.light(h + timedelta(minutes=30), pl.lat, pl.lon, zone, not (6 <= h.hour < 18))
    rut = dates.get("rut")
    near = rut is not None and abs(days_from(h.date(), rut)) <= 10
    return {"block": f"{(h.hour // 2) * 2:02d}",
            "light": lit, "sun": sun_shares(h, pl, zone), "moon": astro.moon_bucket(h.date()), **weather_facts(p, h, p.fc if future else p.rec, future),
            "moonpos": astro.moon_spot(h, pl.lat, pl.lon, zone),
            "since": (future_since(p, h, shoot, known_until or h) if future
                      else since_bucket(since_people(h, p.people))),
            "cams": cams_bucket(p.cams_now if future else p.ncam.get(h, 0)),
            "busy": busy_bucket(min(h, known_until) if future and known_until else h, p.people), "feeder": feeder_shares(p, h),
            "gear": dict.fromkeys(p.gear_now if future else p.gear.get(h, ()), 1.0),
            "season": season_shares(h.date()), "rutcurve": rut_shares(h.date(), rut), "rutday": (RUT_DAY[lit == "Night"] if near else None),
            "rut": rut_bucket(h.date(), rut), "opener": opener_bucket(h.date(), dates.get("opener")),
            "prop": pl.property_id}


def weather_facts(p: Prop, h: datetime, wx: dict, future: bool = True, known_until: datetime | None = None) -> dict:
    """The hour's weather, each measure as its own fact, None where it isn't stored."""
    at = h - timedelta(hours=FRONT_H)
    w, before = wx.get(h) or {}, wx.get(at) or (p.rec.get(at) if known_until is None or at < known_until else None) or {}
    t, hpa, was = _temp(h, wx), w.get("pressure_hpa"), before.get("pressure_hpa")
    return {"temp": temp_band(t), "tanom": _tanom(p, h, t, wx if future else {}, known_until), "wind": band(WIND, w.get("wind_mph")), "rain": band(RAIN, w.get("precip_in")),
            "cloud": band(CLOUD, w.get("cloud_pct")), "pressure": band(PRESSURE, hpa), "front": None if hpa is None or was is None else band(FRONT, hpa - was)}


def issued_weather(p: Prop, h: datetime, known_until: datetime) -> dict | None:
    """The weather forecast there was for h at known_until: the newest one made in the day before. None: none was kept."""
    day = known_until.date()
    kept = p.wxi.get(day if known_until.hour else day - timedelta(days=1)) or p.wxi.get(day - timedelta(days=1))
    return kept if kept and h in kept else None


def gear_at(p: Prop, t: datetime) -> dict:
    """The cameras that were running at t, as they were aimed then: what a forecast made at t goes by for the days after it."""
    ran = {}
    for h in p.gear_hours[max(0, bisect.bisect_left(p.gear_hours, t) - ACTIVE_GAP_H):bisect.bisect_left(p.gear_hours, t)]:
        if t - h <= timedelta(hours=ACTIVE_GAP_H):
            ran.update({c.rsplit("#", 1)[0]: c for c in p.gear[h]})
    return dict.fromkeys(ran.values(), 1.0)


def as_forecast(row: dict, p: Prop, h: datetime, shoot: bool, known_until: datetime) -> dict:
    """A past hour's row as the forecast would have seen it at known_until. Its weather is what was forecast for it then, where
    that was kept (issued.keep_weather), else what was recorded."""
    kept = issued_weather(p, h, known_until)
    return dict(row, since=future_since(p, h, shoot, known_until), busy=busy_bucket(min(h, known_until), p.people), gear=gear_at(p, known_until), **(weather_facts(p, h, kept, known_until=known_until) if kept else {}))


def weights(times, props, by_id: dict, now: datetime, cfg: dict) -> np.ndarray | None:
    """How much each hour counts in the fit at now: recent ones more (recency), and with cfg's "before", the ones before the
    property's newest change (Prop.changes, only those there had been by now) less."""
    wt = recency(times, now, cfg.get("half_life_days"))
    if not cfg.get("before"):
        return wt
    cut = {pid: max((t for t, _ in p.changes if t <= now), default=None) for pid, p in by_id.items()}
    old = np.array([cut.get(pid) is not None and t < cut[pid] for t, pid in zip(times, props)], bool)
    return (np.ones(len(old)) if wt is None else wt) * np.where(old, cfg["before"], 1.0)


def columns(cfg: dict, prop_ids, rows=()) -> list[tuple[str, object]]:
    """rows: where the cameras' own columns (gear) come from, the only fact whose values aren't known beforehand."""
    cols = []
    for f in cfg["feats"]:
        if f == "prop":
            if len(prop_ids) > 1:          # one property: the intercept is its baseline
                cols += [("prop", v) for v in sorted(prop_ids)]
        elif f == "gear":
            cols += [(f, v) for v in sorted({v for r in rows for v in r.get("gear") or ()})]
        else:
            cols += [(f, v) for v in VALUES[f]]
    return cols


def encode(rows: list[dict], cols: list) -> np.ndarray:
    idx = {c: i for i, c in enumerate(cols)}
    feats = list(dict.fromkeys(f for f, _ in cols))
    X = np.zeros((len(rows), len(cols)), np.float64)
    for i, r in enumerate(rows):
        for f in feats:
            v = r.get(f)
            if isinstance(v, dict):            # an average of categories: {category: share}
                for vv, share in v.items():
                    j = idx.get((f, vv))
                    if j is not None:
                        X[i, j] = share
                continue
            j = idx.get((f, v))
            if j is not None:
                X[i, j] = 1
    return X


def fit(X, y, c=0.5, wt=None, iters=50, offset=None):
    """L2-regularized logistic regression (intercept not penalized), Newton's method. With weights wt, each row's
    log loss counts wt times; offset is added to every row's z unweighted. Minimizes sum(wt * logloss) +
    ||w||^2 / (2c): with wt = 1 and no offset the objective of scikit-learn's LogisticRegression(C=c).

    Each Newton step is halved until it doesn't raise the objective. A full step from a start that is far off (a
    rare animal the model gave 0.2% an hour that came 5% of the time: almost no curvature, a steep slope) overshot
    by orders of magnitude, exp() overflowed and the weights never came back in iters steps. Where the full step
    already lowers the objective, which is every ordinary fit, nothing changes."""
    n, d = X.shape
    off = np.zeros(n) if offset is None else np.asarray(offset, np.float64)
    wt = np.ones(n) if wt is None else np.asarray(wt, np.float64)
    A = np.hstack([X, np.ones((n, 1))])
    w = np.zeros(d + 1)
    reg = np.full(d + 1, 1 / c)
    reg[-1] = 0

    def loss(v):
        z = A @ v + off
        return float(np.sum(wt * (np.logaddexp(0, z) - y * z)) + 0.5 * np.sum(reg * v * v))

    f = loss(w)
    for _ in range(iters):
        p = sigmoid(A @ w + off)
        g = A.T @ (wt * (p - y)) + reg * w
        H = (A * (wt * p * (1 - p))[:, None]).T @ A + np.diag(reg) + 1e-9 * np.eye(d + 1)
        step = np.linalg.solve(H, g)
        slack = 1e-12 * (1 + abs(f))               # rounding only: at the optimum a full step changes nothing
        for _half in range(60):
            f_new = loss(w - step)
            if f_new <= f + slack:
                break
            step = step / 2
        w -= step
        f = f_new
        if np.abs(step).max() < 1e-8:
            break
    return w[:-1], float(w[-1])


def recency(times, now: datetime, half_life_days) -> np.ndarray | None:
    """Row weights 0.5 ** (age in days / half-life): a row half_life_days old counts half. None: all count the same."""
    if not half_life_days:
        return None
    age = np.array([(now - t).total_seconds() / 86400 for t in times])
    return 0.5 ** (np.maximum(age, 0) / half_life_days)


def sigmoid(z):
    """1 / (1 + exp(-z)). Scores beyond +-700 are held there: exp() overflows past 709, and the result is the same
    to the last digit (0 or 1)."""
    return 1 / (1 + np.exp(-np.clip(z, -700, 700)))


def logit(p):
    p = np.clip(np.asarray(p, np.float64), 1e-4, 1 - 1e-4)
    return np.log(p / (1 - p))


def platt(p, y, wt=None, prior: float | None = None) -> dict:
    """Platt scaling: p' = sigmoid(a + b * logit(p)), fitted to outcomes y. prior: pull b toward 1 (no change in
    spread) with L2 strength 1 / (2 prior); None: barely regularized. a is never pulled."""
    z = logit(p)
    y = np.asarray(y, np.float64)
    if prior is None:
        w, b0 = fit(z[:, None], y, c=100.0, wt=wt)
        return {"a": round(b0, 5), "b": round(float(w[0]), 5)}
    w, b0 = fit(z[:, None], y, c=prior, wt=wt, offset=z)
    return {"a": round(b0, 5), "b": round(1 + float(w[0]), 5)}


def calibrate(p, cal: dict | None):
    if not cal:
        return np.asarray(p, np.float64)
    return sigmoid(cal["a"] + cal["b"] * logit(p))


def sit_k(y, starts, nxt) -> tuple[float, int]:
    """How the second hour of a sit is linked to the first: k = P(visit in hour 2 | none in hour 1) / P(visit in
    hour 2), over the pairs of back-to-back hours (indexes starts, nxt). Visits come in runs, so k < 1. Returned with
    the number of pairs; clamped to SIT_K."""
    y = np.asarray(y)
    if not len(starts):
        return 1.0, 0
    y1, y2 = y[starts], y[nxt]
    quiet = y1 == 0
    if not quiet.any() or y2.mean() <= 0:
        return 1.0, len(starts)
    k = y2[quiet].mean() / y2.mean()
    return float(min(SIT_K[1], max(SIT_K[0], k))), len(starts)


def sit_p(p1, p2, k: float = 1.0):
    """The chance of at least one visit in a 2-hour sit: 1 - (1 - p1)(1 - min(1, k p2)). k can be over 1 (SIT_K), and
    a chance can't."""
    return 1 - (1 - np.asarray(p1)) * (1 - np.minimum(1.0, k * np.asarray(p2)))


def pairs(hours: list[datetime], shoot: list[bool], props=None) -> tuple[np.ndarray, np.ndarray]:
    """Back-to-back hours both in shooting light (same property): indexes of the first and the second. The rows of
    several properties can be interleaved (sorted by hour)."""
    props = props if props is not None else [0] * len(hours)
    at = {(h, pr): i for i, (h, pr) in enumerate(zip(hours, props))}
    a, b = [], []
    for i, (h, pr) in enumerate(zip(hours, props)):
        j = at.get((h + timedelta(hours=1), pr))
        if j is not None and shoot[i] and shoot[j]:
            a.append(i)
            b.append(j)
    return np.array(a, int), np.array(b, int)


def wmean(x, wt=None) -> float:
    x = np.asarray(x, np.float64)
    if not len(x):
        return 0.0
    return float(np.average(x, weights=wt)) if wt is not None and np.sum(wt) > 0 else float(x.mean())


# the grid's color bands and the words' lead (the web app's qOfRatio, the app's too): r = p / usual
Q_CUTS = (0.6, 0.87, 1.15, 2.0)


def q_of_ratio(r: float) -> int:
    return 1 + sum(r >= c for c in Q_CUTS)


def heat(ratio: float) -> str:
    """The grid's band as a word, for older apps: cold (the web's two blues), usual (gray), warm (orange), hot (red).
    The cut points are the web's, so the same hour reads the same everywhere."""
    q = q_of_ratio(ratio)
    return "cold" if q <= 2 else "usual" if q == 3 else "warm" if q == 4 else "hot"
