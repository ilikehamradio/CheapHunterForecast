"""The next 7 days, one line a day: the best 2 hours in shooting light, the chance in % and a margin of error.

Kept simple on purpose (docs/forecast-math.md, "The next 7 days"): the chance is how often a visit started in those
2 hours on the days the cameras ran, recent days counting more, pulled toward the average of all the day's windows
when days are few. The margin is how far this same method missed on past weeks. Weather, moon and the hourly model
don't move a day: on a real season none of them helped by more than one season can prove, so days with the same best
window get the same number. Every camera's newest photos count at once; nothing waits for an SD card or the self-check.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import numpy as np

from . import astro, fcmodel as M

ISO = "%Y-%m-%dT%H:%M:%S"
DAYS = 7                  # the list covers this many days
WIDTH = 2                 # hours in a window
HALF_LIFE = 28            # days: a day 4 weeks old counts half (the hourly model's half-life too)
LOOKBACK = 120            # days: older days don't count (fcmodel.PENDING_DAYS: about a season)
PULL = 15                 # the average of all windows weighs as much as this many days
MIN_DAYS = 10             # countable days a window takes before it gets a %
STALE_DAYS = 28           # with nothing newer than this, last season's rate isn't next week's
BASIS_DAYS = 28           # the count in words: the last days that count, this many at most
# the margin: 80% of misses, from their mean square (Z80; T80 widens it while the misses are few, as Student's t does),
# in units of p(1 - p). Until a server has many weeks of its
# own misses, MISS0 (a real season's, about 2.5 times what chance alone gives over 7 days) weighs as much as MISS_WEEKS
Z80, T80 = 1.2816, 0.7
MISS0, MISS_WEEKS = 0.4, 4
MISS_P = (0.02, 0.98)
TEST_STEP = 2             # days between the past weeks it's checked on
MIN_TEST_DAYS = 5         # of a past week's 7 days that must be countable for its miss to count
# several cameras: how many hits each side starts with before its own days say otherwise, and the bounds
SHARE_PULL, SHARE = 15, (0.25, 1.5)
NO_DAY = "No day really stands out this week."
NO_LIGHT = "No location is set, so daylight is taken as 6 AM to 6 PM."
# how the count in words names an animal; another label is "A turkey came ..."
WHO = {"deer_all": "Deer", "deer": "Deer", "doe": "Does", "buck": "Bucks", "fawn": "Fawns", "any": "Animals",
       "other": "Other animals", "animal": "Animals", "bird": "Birds"}


class Table:
    """One property's history for one animal, as arrays over (camera, day, first hour of the window)."""

    def __init__(self, keyhours: dict, starts: dict, any_starts: set, skip_ref=()):
        """keyhours: running hours by camera (or same-spot group); starts: hours a visit started, by camera;
        any_starts: the same with every camera together (one deer past two cameras is one visit); skip_ref: cameras
        logged as taken down, not used as the yardstick."""
        self.keys = [k for k in sorted(keyhours) if keyhours[k]]
        self.skip = [k in skip_ref for k in self.keys]
        every = [h for k in self.keys for h in keyhours[k]]
        self.d0 = min(every).date() if every else None
        n = (max(every).date() - self.d0).days + 1 if every else 0
        run = np.zeros((len(self.keys), n, 24), bool)
        hit = np.zeros_like(run)
        both = np.zeros((n, 24), bool)
        at = lambda h: ((h.date() - self.d0).days, h.hour)
        for i, k in enumerate(self.keys):
            for h in keyhours[k]:
                run[(i, *at(h))] = True
            for h in starts.get(k, ()):
                if h in keyhours[k]:
                    hit[(i, *at(h))] = True
        for h in any_starts:
            if self.d0 and 0 <= (h.date() - self.d0).days < n:
                both[at(h)] = True
        # a day counts for a camera only when it ran through both hours
        self.run = run[:, :, :-1] & run[:, :, 1:]
        self.hit = (hit[:, :, :-1] | hit[:, :, 1:]) & self.run
        self.ran = self.run.any(0)
        self.y = (both[:, :-1] | both[:, 1:]) & self.ran
        self.n = n


def shares(t: Table, lo: int, hi: int) -> np.ndarray:
    """What each camera catches next to the busiest one (1.0), from the windows both ran, pulled toward 1 when they
    shared few: so a day with three cameras isn't read as three times the deer, and a slower camera's quiet days
    aren't read as fewer deer. Cameras that never ran together can't be compared: they count the same."""
    if len(t.keys) < 2:
        return np.ones(len(t.keys))
    run, hit = t.run[:, lo:hi, ::WIDTH], t.hit[:, lo:hi, ::WIDTH]
    total = hit.sum((1, 2)) + 1e-6 * run.sum((1, 2))
    if not all(t.skip):
        total = np.where(t.skip, -1, total)
    r = int(np.argmax(total))
    both = run & run[r]
    e = ((hit & both).sum((1, 2)) + SHARE_PULL) / ((hit[r] & both).sum((1, 2)) + SHARE_PULL)
    e = np.clip(e, *SHARE)
    e[r] = 1.0
    return e


def rates(t: Table, uptos, gap: int = 0, cols=None) -> tuple[np.ndarray, np.ndarray, np.ndarray | None]:
    """For each day number in uptos, from the days before it only: every window's chance of a visit at the busiest
    camera [upto, window], how many days it could be counted on, and what each camera counts for (shares; None: a day
    is a day). gap: days without photos between then and the first day asked about: they age the counts. cols: only
    these windows are wanted (the rest stay 0)."""
    uptos = np.asarray(uptos)
    age = uptos[:, None] - 1 - np.arange(t.n)[None, :]                # [upto, day]
    use = (age >= 0) & (age < LOOKBACK)
    cnt = use.astype(np.int64) @ t.ran.astype(np.int64)
    q = np.zeros((len(uptos), 23))
    if not t.n or not len(uptos):
        return q, cnt, None
    w = np.where(use, 0.5 ** ((np.maximum(age, 0) + gap) / HALF_LIFE), 0.0)
    share = None
    if len(t.keys) > 1:
        share = np.array([shares(t, max(0, u - LOOKBACK), u) for u in uptos])
        if (t.run.sum(0) <= 1).all() and (share == 1).all():
            share = None
    day = slice(6, 18)                                    # the pull is toward daytime windows, not the night's
    if share is None:
        n, hits = w @ t.ran, w @ t.y
        seen = n[:, day].sum(1)
        m = np.divide(hits[:, day].sum(1), seen, out=np.zeros(len(uptos)), where=seen > 0)[:, None]
        return (hits + PULL * m) / (n + PULL), cnt, None
    # several cameras: a visit's chance on a day whose cameras add up to E is 1 - exp(-a E); the a that fits the days
    # best, plus PULL pretend days at the average with one camera
    cols = np.arange(23) if cols is None else cols
    wt = w[:, :, None] * t.ran                            # [upto, day, window]
    E = np.einsum("uc,cdw->udw", share, t.run)
    flat = lambda x: x[:, :, day].reshape(len(uptos), -1, 1)
    m = 1 - np.exp(-_solve(flat(wt), flat(np.broadcast_to(t.y, wt.shape)), flat(E), 0.0, 0))
    q[:, cols] = 1 - np.exp(-_solve(wt[:, :, cols], t.y[None][:, :, cols], E[:, :, cols], m, PULL))
    return q, cnt, share


def _solve(w, y, E, m, pull) -> np.ndarray:
    """The rate a that makes the days (axis 1) most likely, for each upto and window. Bisection to 0.0001: the slope
    falls as a grows."""
    lo, hi = np.full((w.shape[0], w.shape[2]), 1e-6), np.full((w.shape[0], w.shape[2]), 8.0)
    yes, no = w * y * E, (w * ~y * E).sum(1) + pull * (1 - m)
    for _ in range(17):
        a = (lo + hi) / 2
        up = (yes / np.expm1(np.maximum(a[:, None] * E, 1e-9))).sum(1) + pull * m / np.expm1(a) > no
        lo, hi = np.where(up, a, lo), np.where(up, hi, a)
    return (lo + hi) / 2


def misses(t: Table, legal: np.ndarray, gap: int = 0, step: int = TEST_STEP) -> np.ndarray:
    """Walking forward (every step days): what this method said for each past week's best windows, from the days
    before it only, and how often a visit came. Rows of (day number, said, seen). legal[d, w]: day d's windows in
    shooting light. gap: the days between the newest photo and the week asked about, so a forecast from old photos is
    checked at the same distance. Several cameras: what was said is worked out for the cameras that ran each day."""
    uptos = np.arange(max(MIN_DAYS, t.n - LOOKBACK), t.n - gap - MIN_TEST_DAYS + 1, step)
    if not len(uptos):
        return np.zeros((0, 3))
    q, cnt, share = rates(t, uptos, gap, np.where(legal.any(0))[0])
    out = []
    for i, D in enumerate(uptos):
        ds = np.arange(D + gap, min(D + gap + DAYS, t.n))
        ok = legal[ds] & (cnt[i] >= MIN_DAYS)
        best = np.where(ok, q[i], -1.0).argmax(1)
        use = ok[np.arange(len(ds)), best] & t.ran[ds, best]
        if use.sum() < MIN_TEST_DAYS:
            continue
        ds, best = ds[use], best[use]
        p = q[i][best]
        if share is not None:
            p = 1 - (1 - p) ** (share[i] @ t.run[:, ds, best])
        out.append((D, p.mean(), t.y[ds, best].mean()))
    return np.array(out, np.float64).reshape(-1, 3)


def miss_size(m: np.ndarray) -> float:
    """How far this method misses: the mean square miss in units of p(1 - p), with MISS0 weighing as much as MISS_WEEKS weeks. The weeks overlap
    (one starts every TEST_STEP days), so they count as the weeks they cover. Few weeks widen it (T80)."""
    if not len(m):
        return MISS0 * (1 + T80 / MISS_WEEKS) ** 2
    p = np.clip(m[:, 1], *MISS_P)
    z = (m[:, 1] - m[:, 2]) ** 2 / (p * (1 - p))
    n = len(m) * TEST_STEP / DAYS
    size = (n * z.mean() + MISS_WEEKS * MISS0) / (n + MISS_WEEKS)
    return float(size * (1 + T80 / (n + MISS_WEEKS)) ** 2)


def margin(p: float, size: float) -> int:
    """Points either side of p that hold the coming week's real share about 8 times out of 10."""
    p = min(MISS_P[1], max(MISS_P[0], p))
    return max(1, min(98, round(100 * Z80 * (size * p * (1 - p)) ** 0.5)))


def light_windows(first: date, n: int, pl, zone) -> np.ndarray:
    """[day, first hour]: both hours of the window in shooting light (astro.shooting_light), n days from first."""
    out = np.zeros((n, 23), bool)
    half, hour = timedelta(minutes=30), np.arange(24)
    for i in range(n):
        d = first + timedelta(days=i)
        if pl.has_location:
            rise, sset = astro.sun_times(d, pl.lat, pl.lon, zone)
            noon = datetime(d.year, d.month, d.day)
            mid = hour + 0.5
            ok = (mid >= (rise - half - noon).total_seconds() / 3600) & (mid <= (sset + half - noon).total_seconds() / 3600)
        else:
            ok = (hour >= 6) & (hour < 18)
        out[i] = ok[:-1] & ok[1:]
    return out


def _clock(h: datetime) -> str:
    a, b = h, h + timedelta(hours=WIDTH)
    return f"{a:%-I}–{b:%-I %p}" if a.strftime("%p") == b.strftime("%p") else f"{a:%-I %p}–{b:%-I %p}"


def who(g: str, name: str) -> str:
    low = name.lower()
    return WHO.get(g) or f"{'An' if low[:1] in 'aeiou' else 'A'} {low}"


def basis(t: Table, w: int, start: datetime, g: str, name: str) -> str:
    """The count behind a window, in words: the last BASIS_DAYS days the cameras ran through it."""
    ds = np.where(t.ran[:, w])[0][-BASIS_DAYS:]
    return f"{who(g, name)} came {_clock(start)} on {int(t.y[ds, w].sum())} of the last {len(ds)} days your cameras ran."


def _mean(fc: dict, start: datetime, key: str, lo: float, hi: float):
    """The two hours' average of a forecast value; None unless both hours have a sensible one."""
    v = [(fc.get(start + timedelta(hours=i)) or {}).get(key) for i in range(WIDTH)]
    return sum(v) / WIDTH if all(x is not None and lo <= x <= hi for x in v) else None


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


def build(t: Table, pl, fc: dict, zone, now: datetime, g: str, name: str, legal: np.ndarray, ahead: np.ndarray) -> dict:
    """The list for one property and animal. now: the local time. legal: light_windows() of t's days; ahead: the same
    of today and the DAYS days after it (one more than the list: today can have nothing left)."""
    today = now.date()
    ahead = ahead.copy()
    ahead[0] &= np.array([datetime.combine(today, time(w)) >= now for w in range(23)])
    first = 0 if ahead[0].any() else 1
    through = t.d0 + timedelta(days=t.n - 1) if t.n else None
    gap = max(0, (today + timedelta(days=first) - through).days - 1) if through else 0
    (q,), (cnt,), _ = rates(t, [t.n], gap)
    stale = through is None or (today - through).days > STALE_DAYS
    enough = cnt >= MIN_DAYS
    size = None
    reason, days = None, []
    for i in range(first, first + DAYS):
        ws = np.where(ahead[i])[0]
        if not len(ws):                                   # no 2 hours of light that day (far north in winter)
            continue
        good = [w for w in ws if enough[w]] if not stale else []
        w = int(max(good or ws, key=lambda w: q[w]))      # a tie: the earlier window
        start = datetime.combine(today + timedelta(days=i), time(w))
        x = {"date": start.date().isoformat(), "start": start.strftime(ISO),
             "end": (start + timedelta(hours=WIDTH)).strftime(ISO), "pct": None, "margin": None, "low": None,
             "high": None, "rank": None, "basis": None, **weather_of(fc, start),
             "property_id": pl.property_id, "property": pl.name}
        if good:
            if size is None:
                size = miss_size(misses(t, legal, gap))
            m = margin(float(q[w]), size)
            pct = max(1, min(99, round(100 * float(q[w]))))
            x.update(pct=pct, margin=m, low=max(1, pct - m), high=min(99, pct + m), basis=basis(t, w, start, g, name))
        elif stale:
            reason = (f"No %: the newest photo is from {through:%b} {through.day}, too long ago to say much about "
                      "this week.") if through else "No % yet: no photos."
        else:
            n = int(cnt[ws].max())
            reason = (f"No % yet: the cameras have run through these hours on {n} {'day' if n == 1 else 'days'} so far. "
                      f"It takes {MIN_DAYS}.")
        days.append(x)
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
