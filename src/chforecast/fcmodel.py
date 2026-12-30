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
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np

from . import astro, clock, db, places, views, weather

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
VALUES = {"block": [f"{h:02d}" for h in range(0, 24, 2)], "light": astro.LIGHTS,
          "temp": [b[2] for b in TEMP_BANDS], "moon": astro.MOON_BUCKETS, "moonpos": astro.MOON_SPOTS, "since": [b for _, b in SINCE],
          "cams": CAMS, "tanom": [b[2] for b in TANOM], "rut": [b[2] for b in RUT] + ["not rut"],
          "opener": ["before the opener"] + [b[2] for b in OPENER]}
SEASON_FEATS = ("rut", "opener")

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
# whichever scores better on the server's own photos. Where the moon is in the hour (moonpos) always counts: the owner's
# choice, and it cost next to nothing in the backtest; the photos decide how much. The phase (moon) made deer worse there. LEGACY is the model before v0.1.38, kept for the backtest's "before" column.
DEFAULT = {"feats": ["block", "light", "temp", "moonpos", "since", "prop"], "half_life_days": 28, "c": 0.5}
LEGACY = {"feats": ["block", "light", "temp", "moon", "since"], "half_life_days": None, "c": 0.5}


def config_key(cfg: dict) -> str:
    return "{}|{}|{}".format(",".join(cfg["feats"]), cfg.get("half_life_days"), cfg.get("c"))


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


def active_hours(times: list[datetime]) -> list[datetime]:
    """The clock hours one camera was running: between two photos at most ACTIVE_GAP_H apart, or with a photo in them.
    A longer silence is unknown from end to end (a dead battery, a full card): none of its hours count."""
    if not times:
        return []
    times = sorted(times)
    out, j = [], 0
    h = times[0].replace(minute=0, second=0)
    end = times[-1].replace(minute=0, second=0)
    gap = timedelta(hours=ACTIVE_GAP_H)
    while h <= end:
        while j < len(times) and times[j] < h:
            j += 1
        prev = times[j - 1] if j else None
        nxt = times[j] if j < len(times) else None
        if (prev and nxt and nxt - prev <= gap) or (nxt and nxt - h < timedelta(hours=1)):
            out.append(h)
        elif nxt:                                 # a break longer than that (or one photo dated 2099): straight to its end
            h = nxt.replace(minute=0, second=0)
            continue
        h += timedelta(hours=1)
    return out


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
    dates: dict = field(default_factory=dict)     # its season dates (season_dates)
    keyhours: dict = field(default_factory=dict)  # running hours of each camera, or same-spot group (views.py)
    # hours that only copy another property's: run only by cameras watching the same spot as that property's
    # cameras, while those ran too. Its own forecast keeps them; a view's combined numbers count them once
    dup_hours: set = field(default_factory=set)
    # the fit and the self-check use the hours up to this one only: a camera's photos haven't arrived yet (None: all)
    until: datetime | None = None
    # busy cameras that stopped within PENDING_DAYS and aren't waited for, with why: (last photo, "taken_down"),
    # oldest first. The forecast says so (gone_note); no card pull is coming for them
    gone: list = field(default_factory=list)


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


def taken_down(con, vkey: dict, last_photo: dict, cut: str | None = None) -> set:
    """The keys whose camera the owner logged as taken down ("I was at a camera" → Took the camera down) at or
    after its last photo (or up to ACTIVE_GAP_H before it: the time logged is rarely to the minute). Its photos
    aren't coming, so it isn't waited for. Photos it takes later (it went back out) end that: it waits like any
    other camera again. A visit dated after cut (db.future_cutoff: a typo'd year) hasn't happened and ends nothing.
    This, deleting the camera and PENDING_DAYS are the only things that end a wait: a newer camera never does by
    itself, however busy it is (an SD-card camera and a cellular one put up after its last photo is a common
    setup, and the card is still out there)."""
    out = set()
    latest = datetime.fromisoformat(cut) if cut else None
    for ts, cam in con.execute("SELECT ts, camera FROM refills WHERE kind = ? AND camera IS NOT NULL", (TAKEN_DOWN,)):
        k = vkey.get(cam, cam)
        try:
            t = datetime.fromisoformat(ts).replace(tzinfo=None)
        except (TypeError, ValueError):
            continue
        if latest is not None and t > latest:
            continue
        if k in last_photo and t >= last_photo[k] - timedelta(hours=ACTIVE_GAP_H):
            out.add(k)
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
    return (f"{cams} on {t:%b} {t.day}, and {'it was' if n == 1 else 'they were'} logged as taken down: no card "
            "pull is waited for, and the forecast learns from the cameras running since.")


# for the owner, beside a cutoff: a wait ends only when the card comes in, when the camera is logged as taken down
# (or deleted), or after PENDING_DAYS. Never guessed from a newer camera, so it's said what to do
WAIT_HINT = "Took that camera down? Log it and the check catches up."


def visit_runs(csight, labs, gap: timedelta) -> list[tuple[datetime, datetime, list[str]]]:
    """Visits of one animal group at one property: (start, end, cameras) of runs no more than gap apart."""
    out = []
    for t, c, lab in sorted(x for x in csight if x[2] in labs):
        if out and t - out[-1][1] <= gap:
            s, _, cs = out[-1]
            out[-1] = (s, t, cs if c in cs else cs + [c])
        else:
            out.append((t, t, [c]))
    return out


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
    sightings = [(db.parse_ts(r["ts"]), r["camera"], r["label"])
                 for r in con.execute("SELECT ts, camera, label FROM sightings WHERE " + db.TS_OK) if r["camera"] in sel
                 and r["ts"] <= cut]
    refills = defaultdict(list)
    for ts, pid in con.execute("SELECT ts, property_id FROM refills"):
        t = db.visit_time(ts)             # a junk stored time (a hand edit, an odd restore) is skipped, not fatal
        if t is not None:
            refills[pid].append(t)
    feeders = {r["property_id"]: r for r in con.execute("SELECT property_id, enabled, since FROM feeders")}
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
        own = {c: set(active_hours(cam_times[c])) for c in cams}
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
        auto = datetime.fromisoformat(fr["since"]) if fr and fr["enabled"] and fr["since"] else None
        # cameras running now: those with a photo in the 72 h before the property's last one
        end, last_photo = Pp[-1][0], {vkey.get(r["camera"], r["camera"]): t for t, r in Pp}
        cams_now = sum(1 for k in keys if end - last_photo[k] <= timedelta(hours=ACTIVE_GAP_H)) or 1
        p = Prop(pl, cams, act, dict(ncam), weather.recorded(con, pl.point), weather.forecast(con, pl.point),
                 people, [(t, lab) for t, c, lab in sightings if cp[c] == pid], auto, cams_now)
        p.dates = dates
        p.rows = [attrs(p, h, s.zone, dates) for h in act]
        p.shoot = [astro.shooting_light(h, pl.lat, pl.lon, s.zone) for h in act]
        p.csight = [(t, c, lab) for t, c, lab in sightings if cp[c] == pid]
        p.keyhours = {k: set(v) for k, v in per_cam.items()}
        main = main_cameras(Pp, vkey, last_photo)
        down = taken_down(con, vkey, last_photo, cut)
        p.until = waiting_until(end, last_photo, main - down)
        # the ones that would have been waited for: said in plain words (gone_note), never "after the next card pull"
        p.gone = sorted((last_photo[k], "taken_down") for k in main & down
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


def _tanom(p: Prop, h: datetime, t, wx: dict):
    """The hour's temperature less the mean of the same hour on the 7 days before (at least 3 of them known)."""
    if t is None:
        return None
    past = []
    for k in range(1, 8):
        g = h - timedelta(days=k)
        w = p.rec.get(g) or wx.get(g)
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
    wx = p.fc if future else p.rec
    t = _temp(h, wx)
    return {"block": f"{(h.hour // 2) * 2:02d}",
            "light": astro.light(h + timedelta(minutes=30), pl.lat, pl.lon, zone, not (6 <= h.hour < 18)),
            "temp": temp_band(t), "moon": astro.moon_bucket(h.date()),
            "moonpos": astro.moon_spot(h, pl.lat, pl.lon, zone),
            "since": (future_since(p, h, shoot, known_until or h) if future
                      else since_bucket(since_people(h, p.people))),
            "cams": cams_bucket(p.cams_now if future else p.ncam.get(h, 0)),
            "tanom": _tanom(p, h, t, wx if future else {}),
            "rut": rut_bucket(h.date(), dates.get("rut")), "opener": opener_bucket(h.date(), dates.get("opener")),
            "prop": pl.property_id}


def as_forecast(row: dict, p: Prop, h: datetime, shoot: bool, known_until: datetime) -> dict:
    """A past hour's row as the forecast would have seen it at known_until (its weather is the recorded one)."""
    return dict(row, since=future_since(p, h, shoot, known_until))


def columns(cfg: dict, prop_ids) -> list[tuple[str, object]]:
    cols = []
    for f in cfg["feats"]:
        if f == "prop":
            if len(prop_ids) > 1:          # one property: the intercept is its baseline
                cols += [("prop", v) for v in sorted(prop_ids)]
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
