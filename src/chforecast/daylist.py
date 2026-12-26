"""The next 7 days, one line a day: the best 2 hours in shooting light, the chance in % and a margin of error.

Kept simple on purpose (docs/forecast-math.md, "The next 7 days"): the chance is how often a visit started in those
2 hours, counted from sunrise or sunset, on the days the cameras ran, recent days counting more, pulled toward the
average of all windows when days are few. Weather and the moon move a day by what past days support and no more: each
slope is pulled toward zero by its own uncertainty. The margin is how far this same method missed on past weeks,
less the luck of seven yes-or-no days. Every camera's newest photos count at once; nothing waits for an SD card or
the self-check.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import numpy as np

from . import astro, fcmodel as M

ISO = "%Y-%m-%dT%H:%M:%S"
DAYS = 7                  # the list covers this many days
WIDTH = 120               # minutes in a window
STEP = 30                 # a window starts on the hour or the half hour
HALF_LIFE = 28            # days: a day 4 weeks old counts half (the hourly model's half-life too)
LOOKBACK = 120            # days: older days don't count (fcmodel.PENDING_DAYS: about a season)
PULL = 15                 # the average of all windows weighs as much as this many days
MIN_DAYS = 10             # countable days a window takes before it gets a %
STALE_DAYS = 28           # with nothing newer than this, last season's rate isn't next week's
BASIS_DAYS = 28           # the count in words: the last days that count, this many at most
# past days are lined up by the sun: a morning window by its start after sunrise, an evening one by its start before
# sunset, in STEPs (a window is morning when its middle is before the middle of the day)
MORNING, EVENING = np.arange(-1, 14) * STEP, np.arange(3, 18) * STEP
SLOTS = len(MORNING) + len(EVENING)
# the margin: 80% of misses, from their mean square (Z80; T80 widens it while the misses are few, as Student's t does),
# in units of p(1 - p) and without the luck of a week's yes-or-no days. Until a server has many weeks of its own
# misses, MISS0 (a real season's) weighs as much as MISS_WEEKS
Z80, T80 = 1.2816, 0.7
MISS0, MISS_WEEKS = 0.25, 4
MISS_P = (0.02, 0.98)
TEST_STEP = 2             # days between the past weeks it's checked on
MIN_TEST_DAYS = 5         # of a past week's 7 days that must be countable for its miss to count
# several cameras: how many hits each side starts with before its own days say otherwise, and the bounds
SHARE_PULL, SHARE = 15, (0.25, 1.5)
# what may move a day against the rest of its week, each in a typical week's spread: degrees F warmer than the day
# before, mph of wind, rain, the moon's fullness. SLOPE_SD: how big such an effect is expected to be before looking
# (in log odds: about 4 points at 50%); the fewer days there are, the more a slope is held to 0
UNITS = (10.0, 6.0, 0.4, 0.25)
SLOPE_SD = 0.15
NO_DAY = "No day really stands out this week."
NO_LIGHT = "No location is set, so daylight is taken as 6 AM to 6 PM."
# how the count in words names an animal; another label is "A turkey came ..."
WHO = {"deer_all": "Deer", "deer": "Deer", "doe": "Does", "buck": "Bucks", "fawn": "Fawns", "any": "Animals",
       "other": "Other animals", "animal": "Animals", "bird": "Birds"}


class Sun:
    """n days from first at one place: sunrise, sunset, which windows are in shooting light and the slot of each."""

    def __init__(self, first: date, n: int, pl, zone):
        self.first, self.n, self.located = first, n, pl.has_location
        rise, sset = np.full(n, 390.0), np.full(n, 1050.0)         # no location: light from 6 AM to 6 PM
        for i in range(n if pl.has_location else 0):
            d = first + timedelta(days=i)
            midnight = datetime(d.year, d.month, d.day)
            rise[i], sset[i] = ((x - midnight).total_seconds() / 60 for x in astro.sun_times(d, pl.lat, pl.lon, zone))
        self.rise, self.sset = rise, sset
        start = np.arange(0, 1440 - WIDTH + 1, STEP)               # windows by the clock
        self.am = start + WIDTH / 2 < ((rise + sset) / 2)[:, None]
        # all of the 2 hours between sunrise - 30 min and sunset + 30 min (astro.shooting_light's limits)
        self.legal = (start >= rise[:, None] - 30) & (start + WIDTH <= sset[:, None] + 30)
        near = lambda x, slots: np.clip(np.round(x / STEP) - slots[0] / STEP, 0, len(slots) - 1).astype(int)
        self.slot = np.where(self.am, near(start - rise[:, None], MORNING),
                             len(MORNING) + near(sset[:, None] - start, EVENING))
        # the slots' own start on each day, in minutes
        self.at = np.concatenate([rise[:, None] + MORNING, sset[:, None] - EVENING], 1)


class Table:
    """One property's history for one animal, as arrays over (camera, day, window): windows by the sun (Sun.at) for
    the rates, windows by the clock for what really happened in a window that was picked."""

    def __init__(self, keyhours: dict, visits: dict, any_visits, sun_of, skip_ref=()):
        """keyhours: running hours by camera (or same-spot group); visits: when visits started, by camera; any_visits:
        the same with every camera together (one deer past two cameras is one visit); sun_of(first, n): the Sun for
        those days; skip_ref: cameras logged as taken down, not used as the yardstick."""
        self.keys = [k for k in sorted(keyhours) if keyhours[k]]
        self.skip = [k in skip_ref for k in self.keys]
        ends = [f(keyhours[k]) for k in self.keys for f in (min, max)]
        self.d0 = min(ends).date() if ends else None
        self.n = n = (max(ends).date() - self.d0).days + 1 if ends else 0
        self.sun = sun_of(self.d0 or date(2000, 1, 1), n)
        on = np.zeros((len(self.keys), n, 25), np.int32)
        for i, k in enumerate(self.keys):
            o = np.array([((h.date() - self.d0).days, h.hour) for h in keyhours[k]])
            on[i, o[:, 0], o[:, 1] + 1] = 1
        on = on.cumsum(2)
        clock = np.broadcast_to(np.arange(0, 1440 - WIDTH + 1, STEP, dtype=float), (n, self.sun.legal.shape[1]))
        self.run, self.hit, self.y = self._fill(on, visits, any_visits, self.sun.at)
        self.crun, _, self.cy = self._fill(on, {}, any_visits, clock)
        self.ran, self.cran = self.run.any(0), self.crun.any(0)

    def _fill(self, on, visits, any_visits, at):
        """run, hit [camera, day, window] and y [day, window] for windows starting at minute at[day, window]."""
        a, b = np.floor(at / 60).astype(int), np.floor((at + WIDTH - 1) / 60).astype(int)
        inside = (a >= 0) & (b < 24)
        a, b = np.clip(a, 0, 23), np.clip(b, 0, 23)
        day = np.arange(self.n)[:, None]
        # a day counts for a camera only when it ran through every hour the window touches
        run = ((on[:, day, b + 1] - on[:, day, a]) == b - a + 1) & inside
        hit = np.zeros(run.shape, bool)
        for i, k in enumerate(self.keys):
            hit[i] = self._hits(visits.get(k, ()), at) & run[i]
        return run, hit, self._hits(any_visits, at) & run.any(0)

    def _hits(self, times, at) -> np.ndarray:
        out = np.zeros(at.shape, bool)
        e = [((x.date() - self.d0).days, x.hour * 60 + x.minute + x.second / 60) for x in times] if self.n else []
        e = np.array([x for x in e if 0 <= x[0] < self.n]).reshape(-1, 2)
        d = e[:, 0].astype(int)
        np.logical_or.at(out, d, (at[d] <= e[:, 1:]) & (e[:, 1:] < at[d] + WIDTH))
        return out


def shares(t: Table, lo: int, hi: int) -> np.ndarray:
    """What each camera catches next to the busiest one (1.0), from the windows both ran, pulled toward 1 when they
    shared few: so a day with three cameras isn't read as three times the deer, and a slower camera's quiet days
    aren't read as fewer deer. Cameras that never ran together can't be compared: they count the same."""
    if len(t.keys) < 2:
        return np.ones(len(t.keys))
    run, hit = t.run[:, lo:hi, ::4], t.hit[:, lo:hi, ::4]   # windows that don't overlap
    total = hit.sum((1, 2)) + 1e-6 * run.sum((1, 2))
    if not all(t.skip):
        total = np.where(t.skip, -1, total)
    r = int(np.argmax(total))
    both = run & run[r]
    e = ((hit & both).sum((1, 2)) + SHARE_PULL) / ((hit[r] & both).sum((1, 2)) + SHARE_PULL)
    e = np.clip(e, *SHARE)
    e[r] = 1.0
    return e


def rates(t: Table, uptos, gap: int = 0):
    """For each day number in uptos, from the days before it only: every slot's chance of a visit at the busiest
    camera [upto, slot], how many days it could be counted on, how many equal days the weighted ones are worth, and
    what each camera counts for (shares; None: a day is a day). gap: days without photos between then and the first
    day asked about: they age the counts."""
    uptos = np.asarray(uptos)
    age = uptos[:, None] - 1 - np.arange(t.n)[None, :]                # [upto, day]
    use = (age >= 0) & (age < LOOKBACK)
    ran = t.ran.astype(np.float64)
    cnt = np.rint(use @ ran).astype(int)
    w = np.where(use, 0.5 ** ((np.maximum(age, 0) + gap) / HALF_LIFE), 0.0)
    n = w @ ran
    eff = np.divide(n ** 2, w ** 2 @ ran, out=np.zeros_like(n), where=n > 0)
    share = None
    if len(t.keys) > 1:
        share = np.array([shares(t, max(0, u - LOOKBACK), u) for u in uptos]).reshape(len(uptos), -1)
        if (t.run.sum(0) <= 1).all() and (share == 1).all():
            share = None
    if share is None:
        hits, seen = w @ t.y, n[:, ::4].sum(1)
        m = np.divide(hits[:, ::4].sum(1), seen, out=np.zeros(len(uptos)), where=seen > 0)[:, None]
        return (hits + PULL * m) / (n + PULL), cnt, eff, None
    # several cameras: a visit's chance on a day whose cameras add up to E is 1 - exp(-a E); the a that fits the days
    # best, plus PULL pretend days at the average with one camera
    wt = w[:, :, None] * t.ran                                        # [upto, day, slot]
    E = np.einsum("uc,cdw->udw", share, t.run)
    flat = lambda x: x[:, :, ::4].reshape(len(uptos), -1, 1)          # windows that don't overlap
    m = 1 - np.exp(-_solve(flat(wt), flat(np.broadcast_to(t.y, wt.shape)), flat(E), 0.0, 0))
    return 1 - np.exp(-_solve(wt, t.y[None], E, m, PULL)), cnt, eff, share


def _solve(w, y, E, m, pull) -> np.ndarray:
    """The rate a that makes the days (axis 1) most likely, for each upto and window: where
    sum(w y E / (e^(aE) - 1)) + pull m / (e^a - 1) = sum(w (1 - y) E) + pull (1 - m). The left side falls and bends
    up, so Newton's steps from a start that is too low (1 / (e^x - 1) >= 1 / x - 1 / 2) only climb to it."""
    yes, no = w * y, (w * ~y * E).sum(1) + pull * (1 - m)
    hits = yes.sum(1) + pull * m
    a = np.divide(hits, no + ((yes * E).sum(1) + pull * m) / 2, out=np.zeros_like(hits), where=hits > 0)
    on = np.where(yes > 0, E, 1.0)
    for _ in range(4):
        a = np.clip(a, 1e-6, 8.0)
        e, e1 = np.expm1(a[:, None] * on), np.expm1(a)
        r, r1 = yes * on / e, pull * m / e1
        a = a + (r.sum(1) + r1 - no) / ((r * on * (1 + 1 / e)).sum(1) + r1 * (1 + 1 / e1) + 1e-12)
    return np.clip(a, 1e-6, 8.0)


def _logit(p):
    p = np.clip(p, 0.005, 0.995)
    return np.log(p / (1 - p))


def _expit(z):
    return 1 / (1 + np.exp(-z))


def conditions(sun: Sun, *weather: dict) -> np.ndarray:
    """[day, fact]: what may tell one day of a week from another, in UNITS; NaN: not known. The average of an hour after
    sunrise and an hour before sunset: one value a day, so weather never flips a day between morning and evening (on a
    real season that did harm). weather: stored hours, the first that has one counts."""
    def of(h, key):
        for wx in weather:
            v = (wx.get(h) or {}).get(key)
            if v is not None and abs(v) < 1e4:
                return v
        return float("nan")
    out = np.full((sun.n, 2, len(UNITS)), np.nan)
    for i in range(sun.n):
        day = sun.first + timedelta(days=i)
        moon = (1 - np.cos(2 * np.pi * astro.moon_age(day) / astro.SYNODIC)) / 2
        for k, m in enumerate((sun.rise[i] + 60, sun.sset[i] - 60)):
            h = (datetime(day.year, day.month, day.day) + timedelta(minutes=float(m))).replace(minute=0, second=0, microsecond=0)
            rain = of(h, "precip_in")
            out[i, k] = (of(h, "temp_f") - of(h - timedelta(days=1), "temp_f"), of(h, "wind_mph"),
                         rain if rain != rain else float(rain >= 0.01), moon)
    known = np.isfinite(out)
    n = known.sum(1)
    return np.where(n > 0, np.where(known, out, 0).sum(1) / np.maximum(n, 1), np.nan) / UNITS


def centered(x: np.ndarray) -> np.ndarray:
    """A week's facts less the week's average ([day, ..., fact]); not known: 0, an average day."""
    known = np.isfinite(x)
    n = known.sum(0)
    mean = np.divide(np.where(known, x, 0).sum(0), n, out=np.zeros(x.shape[1:]), where=n > 0)
    return np.where(known, x - mean, 0.0)


def around(x: np.ndarray) -> np.ndarray:
    """Each past day's facts less the average of the week around it (3 days either side): what the slopes learn from,
    so that a season's slow change isn't taken for the weather's doing. Not known: 0."""
    known = np.isfinite(x)
    zero = np.zeros((1, *x.shape[1:]))
    total = np.concatenate([zero, np.where(known, x, 0).cumsum(0)])
    count = np.concatenate([zero, known.cumsum(0)])
    i = np.arange(len(x))
    a, b = np.maximum(i - 3, 0), np.minimum(i + 4, len(x))
    n = count[b] - count[a]
    return np.where(known, x, 0) - np.where(known, np.divide(total[b] - total[a], n, out=np.zeros_like(n), where=n > 0), 0)


def pick(p: np.ndarray, ok: np.ndarray, am: np.ndarray):
    """The best window of each morning and each evening: (window, its chance, there is one), each [..., half]. p: the
    windows' chances, ok: the ones to pick from, am: the morning ones. A tie: the earlier."""
    good = np.stack([ok & am, ok & ~am], -2)
    w = np.where(good, p[..., None, :], -1.0).argmax(-1)
    return w, np.take_along_axis(p, w, -1), good.any(-1)


class Replay:
    """This method on past weeks: for every step-th day, the list for the 7 days after it from the days before it
    only. weeks: rows of (day number, said, seen, the luck in seen: its variance if said were exactly right). slopes:
    what each fact is worth (log odds per UNITS), learned from how each day's two windows turned out."""

    def __init__(self, t: Table, x: np.ndarray, gap: int = 0, step: int = TEST_STEP, adjust: bool = True):
        k = len(UNITS)
        self.slope_a, self.slope_b = np.eye(k) / SLOPE_SD ** 2, np.zeros(k)
        self.weeks, self.days = np.zeros((0, 4)), []
        uptos = np.arange(max(MIN_DAYS, t.n - LOOKBACK), t.n - gap, step)
        if not len(uptos):
            return
        q, cnt, _, share = rates(t, uptos, gap)
        u, sun = np.arange(len(uptos))[:, None], t.sun
        ds = uptos[:, None] + gap + np.arange(DAYS)                    # [week, day]
        there = ds < t.n
        ds = np.minimum(ds, t.n - 1)
        slot = sun.slot[ds]
        ok = sun.legal[ds] & there[:, :, None] & (cnt[u[:, :, None], slot] >= MIN_DAYS)
        w, p, any_ = pick(q[u[:, :, None], slot], ok, sun.am[ds])      # [week, day, half]
        dh = ds[:, :, None]
        ran, y = t.cran[dh, w] & any_, t.cy[dh, w].astype(np.float64)
        E = 1.0 if share is None else np.einsum("uc,cudh->udh", share, t.crun[:, dh, w])
        # the slopes: each day's two windows once (from the last list made before it), against the days around it
        z, flat = around(x)[ds[:, :step]], 1 - (1 - p[:, :step]) ** (E if share is None else E[:, :step])
        use = ran[:, :step]
        A = np.einsum("udh,udi,udj->uij", use * flat * (1 - flat), z, z).cumsum(0)
        B = np.einsum("udh,udi->ui", use * (y[:, :step] - flat), z).cumsum(0)
        late = -(-(gap + step) // step)                                # the lists whose days are over by then
        a, b = np.repeat(self.slope_a[None], len(uptos), 0), np.zeros((len(uptos), k))
        a[late:] += A[:-late]
        b[late:] += B[:-late]
        self.slope_a, self.slope_b = self.slope_a + A[-1], B[-1]
        if adjust:
            beta = np.linalg.solve(a, b[:, :, None])[:, :, 0]
            week = np.where(there[:, :, None], x[ds], np.nan).swapaxes(0, 1)
            p = _expit(_logit(p) + np.einsum("dui,ui->ud", centered(week), beta)[:, :, None])
        best = np.where(any_, p, -1.0).argmax(-1)[:, :, None]          # the morning's or the evening's
        at = lambda v: np.take_along_axis(np.broadcast_to(v, p.shape), best, -1)[:, :, 0]
        said, ran, y = 1 - (1 - at(p)) ** at(E), at(ran), at(y)
        n = ran.sum(1)
        keep = n >= MIN_TEST_DAYS
        mean = lambda v: (v * ran).sum(1)[keep] / n[keep]
        self.weeks = np.stack([uptos[keep], mean(said), mean(y), mean(said * (1 - said)) / n[keep]], 1)
        self.days = [(uptos[i], [(ds[i, j], said[i, j], y[i, j]) for j in np.where(ran[i])[0]]) for i in np.where(keep)[0]] \
            if step == 1 else []                                       # for the backtest's tables only

    @property
    def slopes(self) -> np.ndarray:
        """One step of the usual logistic fit from "no effect", each slope held to 0 by SLOPE_SD."""
        return np.linalg.solve(self.slope_a, self.slope_b)


def miss_size(weeks: np.ndarray, luck: bool = False, step: int = TEST_STEP) -> float:
    """How far the chance itself is off: the mean square miss in units of p(1 - p), less the luck of the week's few
    yes-or-no days (luck: with it, for the backtest's tables). MISS0 weighs as much as MISS_WEEKS weeks. The weeks
    overlap (one starts every TEST_STEP days), so they count as the weeks they cover. Few weeks widen it (T80)."""
    n, base = len(weeks) * step / DAYS, MISS0 + (1 / DAYS if luck else 0)
    mean = 0.0
    if len(weeks):
        p = np.clip(weeks[:, 1], *MISS_P)
        mean = float((((weeks[:, 1] - weeks[:, 2]) ** 2 - (0 if luck else weeks[:, 3])) / (p * (1 - p))).mean())
    size = (n * max(0.0, mean) + MISS_WEEKS * base) / (n + MISS_WEEKS)
    return float(size * (1 + T80 / (n + MISS_WEEKS)) ** 2)


def margin(p: float, size: float, eff: float = np.inf) -> int:
    """Points either side of p that hold the real chance about 8 times out of 10. eff: the days behind the count: never
    narrower than what that many days alone can tell."""
    p = min(MISS_P[1], max(MISS_P[0], p))
    size = max(size, 1 / (eff + PULL))
    return max(1, min(98, round(100 * Z80 * (size * p * (1 - p)) ** 0.5)))


def _clock(a: datetime) -> str:
    b = a + timedelta(minutes=WIDTH)
    f = lambda x: f"{x:%-I:%M}" if x.minute else f"{x:%-I}"
    return f"{f(a)}–{f(b)} {b:%p}" if a.strftime("%p") == b.strftime("%p") else f"{f(a)} {a:%p}–{f(b)} {b:%p}"


def who(g: str, name: str) -> str:
    low = name.lower()
    return WHO.get(g) or f"{'An' if low[:1] in 'aeiou' else 'A'} {low}"


def basis(t: Table, w: int, start: datetime, g: str, name: str) -> str:
    """A plain count at the window's own clock time: the last BASIS_DAYS days the cameras ran through it."""
    ds = np.where(t.cran[:, w])[0][-BASIS_DAYS:]
    return f"{who(g, name)} came {_clock(start)} on {int(t.cy[ds, w].sum())} of the last {len(ds)} days your cameras ran."


def _mean(fc: dict, start: datetime, key: str, lo: float, hi: float):
    """The two hours' average of a forecast value; None unless both hours have a sensible one."""
    v = [(fc.get(start.replace(minute=0) + timedelta(hours=i)) or {}).get(key) for i in range(2)]
    return sum(v) / 2 if all(x is not None and lo <= x <= hi for x in v) else None


def sky(cloud, rain, temp) -> str | None:
    if rain is not None and rain >= 0.01:
        return "Snow" if temp is not None and temp <= 33 else "Rain"
    if cloud is None:
        return None
    return "Clear" if cloud < 20 else "Partly cloudy" if cloud < 60 else "Mostly cloudy" if cloud < 90 else "Cloudy"


def weather_of(fc: dict, start: datetime) -> dict:
    temp, wind = _mean(fc, start, "temp_f", -100, 150), _mean(fc, start, "wind_mph", 0, 250)
    return {"temp": None if temp is None else round(temp), "wind": None if wind is None else round(wind),
            "sky": sky(_mean(fc, start, "cloud_pct", 0, 100), _mean(fc, start, "precip_in", 0, 50), temp)}


def ranked(days: list[dict]) -> list[dict]:
    """rank: 1 for the highest % (days with the same % share one)."""
    pcts = [x["pct"] for x in days if x["pct"] is not None]
    for x in days:
        x["rank"] = None if x["pct"] is None else 1 + sum(p > x["pct"] for p in pcts)
    return days


def finish(days: list[dict], reason: str | None, through: date | None, first: date, located: bool) -> dict:
    """The answer's four fields, with the line that says when no day stands out."""
    shown = [x for x in days if x["pct"] is not None]
    notes = []
    if len(shown) > 1 and max(x["pct"] for x in shown) - min(x["pct"] for x in shown) < max(x["margin"] for x in shown):
        notes.append(NO_DAY)
    if shown and through and (first - through).days > 3:
        notes.append(f"The newest photo is from {through:%b} {through.day}.")
    if days and not located:
        notes.append(NO_LIGHT)
    return {"days": ranked(days), "days_note": " ".join(notes) or None, "days_reason": None if shown else reason,
            "days_through": through.isoformat() if through else None}


def _numbers(p: float, size: float, eff: float) -> dict:
    m, pct = margin(p, size, eff), max(1, min(99, round(100 * p)))
    return {"pct": pct, "margin": m, "low": max(1, pct - m), "high": min(99, pct + m)}


def build(t: Table, x: np.ndarray, ahead: Sun, ahead_x: np.ndarray, pl, fc: dict, now: datetime, g: str, name: str) -> dict:
    """The list for one property and animal. x: conditions() of t's days; ahead, ahead_x: the Sun and the conditions of
    today and the DAYS days after it (one more than the list: today can have nothing left). now: the local time."""
    today = now.date()
    start_of = lambda i, w: datetime.combine(today, time()) + timedelta(days=i, minutes=w * STEP)
    ok = ahead.legal.copy()
    ok[0] &= np.array([start_of(0, w) >= now for w in range(ok.shape[1])])
    first = 0 if ok[0].any() else 1
    through = t.d0 + timedelta(days=t.n - 1) if t.n else None
    gap = max(0, (today + timedelta(days=first) - through).days - 1) if through else 0
    (q,), (cnt,), (eff,), _ = rates(t, [t.n], gap)
    stale = through is None or (today - through).days > STALE_DAYS
    enough = np.zeros_like(ok) if stale else ok & (cnt[ahead.slot] >= MIN_DAYS)
    reason, days = None, []
    if enough[first:first + DAYS].any():
        past = Replay(t, x, gap)
        size = miss_size(past.weeks)
        move = centered(ahead_x[first:first + DAYS]) @ past.slopes
    for i in range(first, first + DAYS):
        if not ok[i].any():                               # no 2 hours of light that day (far north in winter)
            continue
        good = bool(enough[i].any())
        halves = []                                       # (chance, window), the morning's and the evening's best
        for w, p, there in zip(*pick(q[ahead.slot[i]], (enough if good else ok)[i], ahead.am[i])):
            if there:
                halves.append((float(_expit(_logit(p) + move[i - first])) if good else float(p), int(w)))
        halves.sort(key=lambda h: -h[0])
        p, w = halves[0]
        start = start_of(i, w)
        span = lambda s: {"start": s.strftime(ISO), "end": (s + timedelta(minutes=WIDTH)).strftime(ISO)}
        e = {"date": start.date().isoformat(), **span(start), "pct": None, "margin": None, "low": None, "high": None,
             "rank": None, "basis": None, "other": None, **weather_of(fc, start), "property_id": pl.property_id,
             "property": pl.name}
        if good:
            e.update(_numbers(p, size, eff[ahead.slot[i, w]]), basis=basis(t, w, start, g, name))
            if len(halves) > 1:
                p2, w2 = halves[1]
                e["other"] = {**span(start_of(i, w2)), **_numbers(p2, size, eff[ahead.slot[i, w2]]),
                              "basis": basis(t, w2, start_of(i, w2), g, name)}
        elif stale:
            reason = (f"No %: the newest photo is from {through:%b} {through.day}, too long ago to say much about "
                      "this week.") if through else "No % yet: no photos."
        else:
            n = int(cnt[ahead.slot[i]][ok[i]].max())
            reason = (f"No % yet: the cameras have run through these hours on {n} {'day' if n == 1 else 'days'} so far. "
                      f"It takes {MIN_DAYS}.")
        days.append(e)
    return finish(days, reason, through, today + timedelta(days=first), pl.has_location)


def combine(lists: list[dict]) -> dict:
    """Several properties' lists as one: each day's best window, and which property it's at."""
    if len(lists) == 1:
        return {**lists[0], "days": [dict(x) for x in lists[0]["days"]]}
    best: dict[str, dict] = {}
    for one in lists:
        for x in one["days"]:
            y = best.get(x["date"])
            if y is None or (x["pct"] or 0) > (y["pct"] or 0):
                best[x["date"]] = dict(x)
    days = [best[d] for d in sorted(best)]
    through = max((o["days_through"] for o in lists if o["days_through"]), default=None)
    got = finish(days, next((o["days_reason"] for o in lists if o["days_reason"]), None),
                 date.fromisoformat(through) if through else None,
                 date.fromisoformat(days[0]["date"]) if days else date.min, all(
                     NO_LIGHT not in (o["days_note"] or "") for o in lists))
    if NO_LIGHT in (got["days_note"] or "") and not all(NO_LIGHT in (o["days_note"] or "") for o in lists):
        got["days_note"] = got["days_note"].replace("No location is set", "One property has no location")
    return got


def trim(a: dict, n: int) -> None:
    """Only the first n days, in place: the API's days parameter."""
    if isinstance(a.get("days"), list):
        a["days"] = ranked(a["days"][:n])
        if len(a["days"]) < 2 and a.get("days_note"):         # one day has nothing to stand out from
            a["days_note"] = a["days_note"].replace(NO_DAY, "").strip() or None
