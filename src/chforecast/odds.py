"""The odds by time of day: on how many of the last 3 weeks' days an animal came in the first 2 hours of shooting
light, in the last 2, and in between.

The % is a plain count anyone can check against the photos (docs/forecast-math.md, "The odds by time of day"): days with
a visit out of days a camera ran, nothing weighted, scaled or guessed. low and high say how far luck alone can move a count that
small. trend compares it with the 3 weeks before. Every camera's newest photos count at once; nothing waits
for an SD card or the self-check. It's what was seen, not a forecast. The coming days carry weather, light and the
moon's times, and from the hourly model (set_ranks) a rank for the "Best first" order and the day's best 2 hours.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from math import atan2, comb, cos, degrees, radians, sin

import numpy as np

from . import astro

ISO = "%Y-%m-%dT%H:%M:%S"
DAYS = 7                  # days in the weather list
WIDTH = 120               # minutes: the first and the last 2 hours of shooting light
STRETCH = 21              # the count: the days up to the newest photo, this many. The same for every part of the day
LONGER = 56               # instead, when a camera ran on fewer than MIN_DAYS of those (basis says so)
MIN_DAYS = 7              # days a camera ran through the hours, before there's a %
STALE_DAYS = 28           # with no photo newer than this, last season's count isn't next week's
RECENT = 14               # days in the list of visits
PARTS = ("morning", "midday", "evening")
WORDS = {"morning": ("morning", "mornings", "in the first 2 hours of shooting light"),
         "midday": ("midday", "middays", "between the first and the last 2 hours of light"),
         "evening": ("evening", "evenings", "in the last 2 hours of shooting light")}
# low and high: the usual 80% range for a share of a few days (half a day with a visit and half a day without added)
HALF, RANGE = 0.5, (0.1, 0.9)
GRID = np.linspace(0.0005, 0.9995, 1000)
CLEAR = 0.05              # a trend, or one part better than another: chance alone would do it less often than this
EVEN = 5                  # "about even": within this many points
CHANGED = 2 / 3           # the camera that saw most of one stretch ran on less of the other than this: say so
NEAR, NEAR_SHARE = 3, 0.2  # visits in the hour beside the window are said from this many days, and this share of them
NO_LIGHT = "No location is set, so daylight is taken as 6 AM to 6 PM."
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
# how the count in words names an animal; another label is "A turkey came ..."
WHO = {"deer_all": "Deer", "deer": "Deer", "doe": "Does", "buck": "Bucks", "fawn": "Fawns", "any": "Animals",
       "other": "Other animals", "animal": "Animals", "bird": "Birds"}


def light(d: date, pl, zone) -> tuple[float, float] | None:
    """First and last shooting light in minutes after midnight (sunrise - 30 min, sunset + 30 min; astro.shooting_light);
    None: the sun doesn't rise. No location: 6 AM to 6 PM."""
    if not pl.has_location:
        return 360.0, 1080.0
    midnight = datetime(d.year, d.month, d.day)
    a, b = ((x - midnight).total_seconds() / 60 for x in astro.sun_times(d, pl.lat, pl.lon, zone))
    return (max(0.0, a - 30), min(1440.0, b + 30)) if b > a else None


def moon(d: date, pl, zone) -> dict:
    """The day's moon: its phase, and when it's overhead, underfoot, rises and sets (null: not that day, or no location)."""
    at = (astro.moon_times(d, pl.lat, pl.lon, zone) if pl.has_location
          else dict.fromkeys(("overhead", "underfoot", "rise", "set")))
    return {"phase": astro.moon_phase(d), **{k: t and t.strftime("%Y-%m-%dT%H:%M:00") for k, t in at.items()}}


def spans(lit) -> dict:
    """Each part of the day as (from, to) in minutes; a day too short for a part has none."""
    if lit is None or lit[1] - lit[0] < 2 * WIDTH:
        return {}
    a, b = lit
    out = {"morning": (a, a + WIDTH), "evening": (b - WIDTH, b)}
    if b - a >= 3 * WIDTH:
        out["midday"] = (a + WIDTH, b - WIDTH)
    return out


class History:
    """One property's days, for one animal: which hours each camera ran, when visits started, and the light."""

    def __init__(self, keyhours: dict, starts, light_of):
        """keyhours: running hours by camera (or same-spot group); starts: when visits started, all cameras together (one
        deer past two cameras is one visit); light_of(day): light() there."""
        self.hours: dict[date, dict] = {}                          # day -> camera -> its hours
        for k, hs in keyhours.items():
            for h in hs:
                self.hours.setdefault(h.date(), {}).setdefault(k, set()).add(h.hour)
        self.through = max(self.hours, default=None)
        self.light_of = light_of
        self.starts: dict[date, list] = {}
        for t in sorted(starts):
            if t.date() in self.hours:
                self.starts.setdefault(t.date(), []).append(t)

    def day(self, d: date, part: str):
        """None: no camera ran through all of the part that day. Else (a visit started in it, one started in the hour
        before, one in the hour after, the cameras that ran)."""
        span = spans(self.light_of(d)).get(part)
        if span is None or d not in self.hours:
            return None
        a, b = span
        need = set(range(int(a // 60), int(-(-b // 60))))
        if not need <= set().union(*self.hours[d].values()):
            return None
        at = [t.hour * 60 + t.minute + t.second / 60 for t in self.starts.get(d, ())]
        some = lambda x, y: any(x <= m < y for m in at)
        return some(a, b), some(a - 60, a), some(b, b + 60), {k for k, hs in self.hours[d].items() if hs & need}

    def stretch(self, part: str, last: date, n: int) -> list:
        """The days that count among the n up to last."""
        return [x for x in (self.day(last - timedelta(days=i), part) for i in range(n)) if x is not None]


def outside(hits: int, days: int) -> tuple[int, int]:
    """low, high in whole percent: what luck alone can make of a count this small, 8 times out of 10."""
    a, b = hits + HALF, days - hits + HALF
    w = (a - 1) * np.log(GRID) + (b - 1) * np.log(1 - GRID)
    w = np.exp(w - w.max()).cumsum()               # less its top: thousands of days would round to 0 everywhere
    low, high = (round(100 * float(x)) for x in np.interp(RANGE, w / w[-1], GRID + 0.0005))
    pct = share(hits, days)
    return max(1, min(low, pct)), min(99, max(high, pct))


def share(hits: int, days: int) -> int:
    return int(100 * hits / days + 0.5)


def differ(a: int, n: int, b: int, m: int) -> bool:
    """Whether a of n and b of m differ by more than chance would explain: Fisher's exact test, both sides."""
    ways = [comb(n, i) * comb(m, a + b - i) if 0 <= a + b - i <= m else 0 for i in range(n + 1)]
    return sum(x for x in ways if x <= ways[a]) < CLEAR * sum(ways)


def _main(days: list):
    """The camera that ran on most of the days, and on what share of them."""
    n = {}
    for x in days:
        for k in x[3]:
            n[k] = n.get(k, 0) + 1
    return max(sorted(n), key=n.get)


def _on(k, days: list) -> float:
    return sum(k in x[3] for x in days) / len(days)


def who(g: str, name: str) -> str:
    low = name.lower()
    return WHO.get(g) or f"{'An' if low[:1] in 'aeiou' else 'A'} {low}"


def one(h: History, part: str, g: str, name: str) -> dict | None:
    """The count for one part of the day, None with too few days."""
    long = False
    now = h.stretch(part, h.through, STRETCH)
    if len(now) < MIN_DAYS:
        now, long = h.stretch(part, h.through, LONGER), True
        if len(now) < MIN_DAYS:
            return None
    hits, days = sum(x[0] for x in now), len(now)
    low, high = outside(hits, days)
    single, plural, words = WORDS[part]
    basis = (f"{who(g, name)} came {words} on {hits} of the {days} days a camera ran, in the {LONGER // 7 if long else STRETCH // 7} "
             f"weeks through {h.through:%b} {h.through.day}" + (f" (too few days in the last {STRETCH // 7})." if long else "."))
    # the hours beside it: midday's are the other two parts
    near = [sum(x[i] and not x[0] for x in now) for i in (1, 2)] if part != "midday" else [0, 0]
    side = int(near[1] > near[0])
    if near[side] >= max(NEAR, NEAR_SHARE * days):
        basis += f" On {near[side]} other days, one came in the hour {('before', 'after')[side]} that."
    old = [] if long else h.stretch(part, h.through - timedelta(days=STRETCH), STRETCH)
    was, trend, said = sum(x[0] for x in old), None, None
    if len(old) >= MIN_DAYS:
        trend = "steady"
        if differ(hits, days, was, len(old)):
            trend = "up" if hits * len(old) > was * days else "down"
            said = f"{hits} of the last {days} {plural}, {was} of {len(old)} before that."
            if _on(_main(old), now) < CHANGED or _on(_main(now), old) < CHANGED:
                said += " The cameras changed in that time, which can be part of it."
    return {"pct": share(hits, days), "low": low, "high": high, "hits": hits, "days": days, "basis": basis, "trend": trend,
            "before_hits": was if old else None, "before_days": len(old) or None, "trend_basis": said}


def by_hour(h: History) -> dict:
    """hour -> (the days a camera ran through it, those a visit started in it), by the rule of the odds (one()): the last
    3 weeks, or 8 for an hour with fewer than MIN_DAYS days in those."""
    out = {}
    for n in (LONGER, STRETCH):                                    # the shorter count replaces the longer where it's enough
        got: dict[int, tuple[set, set]] = {}
        for d in (h.through - timedelta(days=i) for i in range(n)):
            came = {t.hour for t in h.starts.get(d, ())}
            for x in set().union(*h.hours.get(d, {}).values()):
                ran, hit = got.setdefault(x, (set(), set()))
                ran.add(d)
                if x in came:
                    hit.add(d)
        out.update({x: v for x, v in got.items() if n == LONGER or len(v[0]) >= MIN_DAYS})
    return out


def recent(h: History, today: date, pid: int, moon_of=None) -> list[dict]:
    """The last RECENT days, newest first: the light, the hours a camera ran, and when the visits started."""
    out = []
    for i in range(RECENT):
        d = today - timedelta(days=i)
        lit, ran = h.light_of(d), sorted(set().union(*h.hours.get(d, {}).values()))
        runs = []
        for x in ran:                                             # hours in a row, as [from, to)
            if runs and runs[-1][1] == x:
                runs[-1][1] = x + 1
            else:
                runs.append([x, x + 1])
        out.append({"date": d.isoformat(), **_light(d, lit), "running": runs, "moon": moon_of(d) if moon_of else None,
                    "visits": [{"ts": t.strftime(ISO), "daylight": _lit(t, lit), "property_id": pid}
                               for t in h.starts.get(d, ())]})
    return out


def _lit(t: datetime, lit) -> bool:
    return lit is not None and lit[0] <= t.hour * 60 + t.minute + t.second / 60 < lit[1]


def _light(d: date, lit) -> dict:
    at = lambda m: (datetime.combine(d, time()) + timedelta(minutes=round(m))).strftime(ISO)
    return {"light_start": lit and at(lit[0]), "light_end": lit and at(lit[1])}


def sky(cloud, rain, temp) -> str | None:
    if rain is not None and rain >= 0.01:
        return "Snow" if temp is not None and temp <= 33 else "Rain"
    if cloud is None:
        return None
    return "Clear" if cloud < 20 else "Partly cloudy" if cloud < 60 else "Mostly cloudy" if cloud < 90 else "Cloudy"


def compass(deg) -> str | None:
    """Degrees the wind blows from, as a compass point; None: not known, or not a direction."""
    return COMPASS[round(deg / 45) % 8] if deg is not None and 0 <= deg <= 360 else None


def coming(d: date, lit, fc: dict, moon_of=None) -> dict:
    """One coming day's light and its weather in that light. flag: always None for now. rank and
    best: set_ranks()."""
    out = {"date": d.isoformat(), **_light(d, lit), "temp_low": None, "temp_high": None, "wind_mph": None, "wind_dir": None,
           "sky": None, "flag": None, "moon": moon_of(d) if moon_of else None, "rank": None, "best": None}
    hs = [fc.get(datetime.combine(d, time(h))) or {} for h in range(24) if lit and h * 60 < lit[1] and h * 60 + 60 > lit[0]]

    def of(key, lo, hi):                                          # a sensible value for every hour of light, or none
        v = [x.get(key) for x in hs]
        return v if v and all(x is not None and lo <= x <= hi for x in v) else None
    mean = lambda v: None if v is None else sum(v) / len(v)
    temp, wind, way, rain = of("temp_f", -100, 150), of("wind_mph", 0, 250), of("wind_dir", 0, 360), of("precip_in", 0, 50)
    if temp:
        out.update(temp_low=round(min(temp)), temp_high=round(max(temp)))
    if wind:
        out["wind_mph"] = round(mean(wind))
    if wind and way:                                              # where it blows from, the stronger hours counting more
        x, y = (sum(w * f(radians(a)) for w, a in zip(wind, way)) for f in (cos, sin))
        if out["wind_mph"] and (x * x + y * y) ** 0.5 > 0.3 * sum(wind):       # else it goes round: no one direction
            out["wind_dir"] = compass(degrees(atan2(y, x)) % 360)
    out["sky"] = sky(mean(of("cloud_pct", 0, 100)), max(rain) if rain else None, mean(temp))
    return out


def build(h: History, pl, fc: dict, now: datetime, g: str, name: str, moon_of=None) -> dict:
    """The odds for one property and animal, for combine(). now: the local time. moon_of(day): moon() there."""
    today = now.date()
    lit = h.light_of(today)
    over = lit is None or now >= datetime.combine(today, time()) + timedelta(minutes=lit[1])
    lights = [(d, h.light_of(d)) for d in (today + timedelta(days=int(over) + i) for i in range(DAYS))]
    seen = [t for ts in h.starts.values() for t in ts if _lit(t, h.light_of(t.date()))]
    out = {"parts": dict.fromkeys(PARTS), "reason": None, "through": h.through, "today": today, "located": pl.has_location,
           "days": [coming(d, x, fc, moon_of) for d, x in lights], "hours": {}, "recent": recent(h, today, pl.property_id, moon_of),
           "last_daylight": {"ts": max(seen).strftime(ISO), "property_id": pl.property_id} if seen else None}
    if h.through is None:
        return out | {"reason": "No % yet: no photos."}
    if (today - h.through).days > STALE_DAYS:
        return out | {"reason": f"No %: the newest photo is from {h.through:%b} {h.through.day}, too long ago to say much "
                                "about this week."}
    out["hours"] = by_hour(h)
    for part in PARTS:
        # its hours on the next day it hasn't started
        day = next((d for d in (today + timedelta(days=i) for i in range(DAYS + 1)) if part in spans(h.light_of(d))
                    and now <= datetime.combine(d, time()) + timedelta(minutes=spans(h.light_of(d))[part][0])), None)
        x = one(h, part, g, name) if day else None
        if x:
            a, b = (datetime.combine(day, time()) + timedelta(minutes=round(m)) for m in spans(h.light_of(day))[part])
            out["parts"][part] = {"start": a.strftime(ISO), "end": b.strftime(ISO), **x, "property_id": pl.property_id,
                                  "property": pl.name}
    if not any(out["parts"].values()):
        n = max(len(h.stretch(p, h.through, LONGER)) for p in PARTS)
        out["reason"] = (f"No % yet: a camera has run through the morning or evening hours on {n} "
                         f"{'day' if n == 1 else 'days'} so far. It takes {MIN_DAYS}.")
    return out


def note(parts: dict) -> str | None:
    """One line on morning and evening (midday is far longer, so it isn't compared), only when the counts support it."""
    m, e = parts["morning"], parts["evening"]
    if not (m and e):
        return None
    if differ(m["hits"], m["days"], e["hits"], e["days"]):
        return f"{'Mornings' if m['pct'] > e['pct'] else 'Evenings'} are clearly better right now."
    return "Morning and evening are about even." if abs(m["pct"] - e["pct"]) <= EVEN else None


def _together(days: list[dict]) -> dict:
    """The same day at several properties, as one: when any camera ran, and every visit once."""
    hours = sorted({x for d in days for a, b in d["running"] for x in range(a, b)})
    runs = [[a, b + 1] for a, b in zip([x for x in hours if x - 1 not in hours], [x for x in hours if x + 1 not in hours])]
    visits = {v["ts"]: v for d in reversed(days) for v in d["visits"]}
    return {**days[0], "running": runs, "visits": [visits[t] for t in sorted(visits)]}


def combine(lists: list[dict]) -> dict:
    """The answer's fields from one property's odds, or several: each part of the day at the best property."""
    parts = {}
    for k in PARTS:
        have = [o["parts"][k] for o in lists if o["parts"][k]]
        parts[k] = dict(max(have, key=lambda x: x["pct"])) if have else None
    some = any(parts.values())
    through = max((o["through"] for o in lists if o["through"]), default=None)
    hours: dict[int, tuple[set, set]] = {}
    for o in lists:
        for x, (ran, hit) in o["hours"].items():
            both = hours.setdefault(x, (set(), set()))
            both[0].update(ran)
            both[1].update(hit)
    lines = [note(parts)]
    if some and (lists[0]["today"] - through).days > 3:
        lines.append(f"The newest photo is from {through:%b} {through.day}.")
    located = [o["located"] for o in lists]
    if not all(located):
        lines.append(NO_LIGHT.replace("No location is set", "One property has no location") if any(located) else NO_LIGHT)
    return {"odds": parts, "by_hour": [{"hour": x, "hits": len(hours[x][1]), "days": len(hours[x][0])} for x in sorted(hours)],
            "odds_note": " ".join(x for x in lines if x) or None,
            "odds_reason": None if some else next((o["reason"] for o in lists if o["reason"]), None),
            "odds_through": through.isoformat() if through else None, "days": [dict(x) for x in lists[0]["days"]],
            "recent": [_together(list(x)) for x in zip(*(o["recent"] for o in lists))],
            "last_daylight": max((o["last_daylight"] for o in lists if o["last_daylight"]), key=lambda x: x["ts"], default=None)}


def set_ranks(a: dict, best: dict, sits: dict | None = None) -> dict:
    """The coming days' rank, 1 = best, by the hourly model's chance for each day's best 2 hours (best: date -> chance).
    Equal chances share one; a day without a chance has none. sits: date -> that sit (start, end, property_id, property),
    for the day's best: cut to its shooting light, so it never names a minute outside it."""
    of = {x["date"]: round(best[x["date"]], 4) for x in a["days"] if best.get(x["date"]) is not None}
    for x in a["days"]:
        mine = of.get(x["date"])
        x["rank"] = None if mine is None else 1 + sum(v > mine for v in of.values())
        sit = (sits or {}).get(x["date"]) if mine is not None else None
        if sit:
            a_, b_ = sit["start"].strftime(ISO), sit["end"].strftime(ISO)
            x["best"] = {**sit, "start": max(a_, x["light_start"] or a_), "end": min(b_, x["light_end"] or b_)}
    return a


def hide_visits(a: dict) -> None:
    """For a share key without the season log (access.py's activity scope): no visit's time, in place."""
    if "recent" in a:
        a.update(recent=[], last_daylight=None)


def trim(a: dict, n: int) -> None:
    """Only the first n days, in place: the API's days parameter."""
    if isinstance(a.get("days"), list):
        a["days"] = a["days"][:n]
