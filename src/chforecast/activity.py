"""When an animal came, straight from the photos: by clock hour, day and week, by camera and by spot, for the owner's activity
charts (GET /api/v1/activity). It's what was photographed, not a forecast.

Everything is out of the hours at least one of the cameras watched (fcmodel.active_hours less what the owner logged,
events.py): an hour nobody watched is never "no deer". Cameras on the same spot (views.py) count once for it, and one
animal past several cameras is one visit (fcmodel.visit_runs).

The ranges are for a rate over many hours, and hours in a row are alike: 100 hours of one busy week say less than 100 hours
spread over a season. So the counts are first made smaller by how much more the weeks differ (for a single week: its days)
than separate hours would (spread), then ranged like every other count here (odds.outside).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from . import clock, coverage, db, events, fcmodel as M, forecast, moments, odds, places, views

ISO = coverage.ISO
MIN_HOUR, MIN_HOURS = 14, 24      # watched hours before there's a %: of one clock hour, and of a week, a camera or a spot
MIN_BLOCKS, THIN = 3, 2.0         # with fewer weeks than this nobody knows how much they differ: at least this spread
MOST = 1000                       # hours a range is worked out from at most: about 2 points either way, and odds.outside can't take many more
LONG_AGO = timedelta(days=366)    # nothing watched for longer than this: what's before is another time, or a clock that was never set
OUTCOME = "at least one {} photographed in the hour"
RANGE_NOTE = ("Low and high: luck alone keeps the true share in between about 8 times out of 10. Hours of the same week are alike, "
              "so whole weeks are compared (days, for a single week) and the range is wider than so many hours would give.")
ONE = {"deer_all": "deer", "any": "animal", "deer": "deer"}


def spread(blocks: list) -> tuple[float, float, int]:
    """(how much the blocks' hits differ, how much separate hours would, how many blocks) for [(hits, hours)] of one rate."""
    blocks = [b for b in blocks if b[1]]
    k, n = sum(b[0] for b in blocks), sum(b[1] for b in blocks)
    if len(blocks) < 2:
        return 0.0, 0.0, len(blocks)
    p = k / n
    return sum((a - p * b) ** 2 for a, b in blocks) * len(blocks) / (len(blocks) - 1), n * p * (1 - p), len(blocks)


def deflate(parts: list[tuple[float, float, int]]) -> float:
    """By how much to divide the hours: spread() of one rate, or of several taken together. Never under 1."""
    num, den = sum(x[0] for x in parts), sum(x[1] for x in parts)
    return max(1.0 if max((x[2] for x in parts), default=0) >= MIN_BLOCKS else THIN, num / den if den else 1.0)


def rate(hit: int, watched: int, least: int, by: float) -> dict:
    if watched < least:
        return {"pct": None, "low": None, "high": None}
    by = max(by, watched / MOST)
    low, high = odds.outside(hit / by, watched / by)
    pct = odds.share(hit, watched)               # never outside its own range (odds keeps to 1-99)
    return {"pct": pct, "low": min(low, pct), "high": max(high, pct)}


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def skipped_hours(first: date, last: date, zone) -> set[datetime]:
    """The clock hours that never were: the ones the clocks jump over in spring."""
    out, day = set(), timedelta(days=1)
    d = datetime.combine(first, datetime.min.time())
    while d.date() <= last:
        if d.replace(tzinfo=zone).utcoffset() < (d + day).replace(tzinfo=zone).utcoffset():
            # there and back over UTC a skipped hour comes out as another one
            out |= {h for h in (d + timedelta(hours=i) for i in range(24))
                    if datetime.fromtimestamp(h.replace(tzinfo=zone).timestamp(), zone).replace(tzinfo=None) != h}
        d += day
    return out


def _select(con, prop, camera, spot) -> tuple[dict, dict, set]:
    """(camera -> property, camera -> same-spot key, the cameras asked for). LookupError: no such property, camera or spot."""
    cp, vkey = places.camera_props(con), views.camera_groups(con)
    if prop is not None and not con.execute("SELECT 1 FROM properties WHERE property_id = ?", (prop,)).fetchone():
        raise LookupError("no such property")
    if camera is not None and camera not in cp:
        raise LookupError("no such camera")
    if spot is not None and spot not in vkey.values():
        raise LookupError("no such spot")
    return cp, vkey, {c for c in cp if prop in (None, cp[c]) and camera in (None, c) and spot in (None, vkey[c])}


def _since(days: list[date]) -> date | None:
    """The first day that counts: after the last stretch of LONG_AGO with nothing watched."""
    return next((b for a, b in zip(days[-2::-1], days[::-1]) if b - a > LONG_AGO), days[0] if days else None)


def _confidence(weeks: int, visits: int) -> str:
    return "good" if weeks >= 6 and visits >= 40 else "fair" if weeks >= 3 and visits >= 12 else "limited"


def _n(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def build(con, s, animal: str = "deer_all", prop: int | None = None, camera: str | None = None, spot: str | None = None) -> dict:
    today, cut = clock.now(s.zone).date(), db.future_cutoff(s.zone)
    cp, vkey, sel = _select(con, prop, camera, spot)
    names = {r[0]: r[1] or r[0] for r in con.execute("SELECT camera, name FROM cameras")}
    at = {r[0]: (r[1], r[2]) for r in con.execute("SELECT camera, lat, lon FROM cameras WHERE lat IS NOT NULL AND lon IS NOT NULL")}
    evs = events.of_cameras(con, cut)
    times, seen, labels, exact = defaultdict(list), [], set(), {}
    for cam, ts in con.execute(f"SELECT camera, ts FROM photos WHERE status = 'done' AND {db.TS_OK} AND ts <= ? ORDER BY ts", (cut,)):
        if cam in sel:
            times[cam].append(db.parse_ts(ts))
    for r in con.execute(f"SELECT s.ts, s.camera, s.label, s.photo_id, s.light, p.ts_utc FROM sightings s LEFT JOIN photos p USING (photo_id) WHERE {db.TS_OK.replace('ts', 's.ts')}"):
        labels.add(r[2])                          # an animal seen at other cameras only is known, with nothing to show here
        if r[1] in sel and r[0] <= cut:
            seen.append((db.parse_ts(r[0]), *r[1:5]))
            t = seen[-1][0]
            exact[t, r[1]] = db.parse_ts(r[5]) if r[5] else moments.utc(t, s.zone)
    defs = forecast.group_defs(labels)
    if animal not in defs:
        raise LookupError("no such animal")

    # the hours each camera watched, in the time that counts
    own = {c: set(events.without(M.active_hours(ts, s.zone), events.outages(evs.get(c, ()), ts), ts)) for c, ts in times.items()}
    watched = set().union(*own.values())
    days = sorted({h.date() for h in watched})
    first = _since(days)
    if first is not None:
        never = skipped_hours(first, today, s.zone)
        for c, ts in times.items():
            if never:
                own[c] -= never - {t.replace(minute=0, second=0) for t in ts}
            if days[0] < first:
                own[c] = {h for h in own[c] if h.date() >= first}
        if days[0] < first:
            seen = [x for x in seen if x[0].date() >= first]
        watched = set().union(*own.values())
    last = max(today, max((h.date() for h in watched), default=today))
    first = first or today

    # cameras of one spot on two properties: its visits are counted at one of them (views.shared), not once at each
    home = {c: h for c, (_, h) in views.shared(con, sel).items()}
    by_prop = defaultdict(list)
    for t, c, lab, _, _ in seen:
        by_prop[home.get(c, cp[c])].append((t, c, lab))
    gap = timedelta(minutes=s.visit_gap_minutes)
    all_runs = {k: sorted((v for x in by_prop.values() for v in M.visit_runs(x, set(labs), gap, at, [exact[t, c] for t, c, _ in x])), key=lambda v: v[0])
                for k, (_, labs) in defs.items()}
    visits, (name, labs) = all_runs[animal], defs[animal]
    mine = [x for x in seen if x[2] in labs]
    hits_of = defaultdict(set)
    for t, c, *_ in mine:
        hits_of[c].add(t.replace(minute=0, second=0))
    hits = set().union(*hits_of.values())

    # [hits, watched] by week, by day, and by clock hour of each week
    week, day, cell = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    monday_of = {d: monday(d) for d in {h.date() for h in watched}}
    for h in watched:
        d = h.date()
        for x in (week[monday_of[d]], day[d], cell[monday_of[d], h.hour]):
            x[0] += h in hits
            x[1] += 1
    weeks = [monday(first) + timedelta(weeks=i) for i in range((monday(last) - monday(first)).days // 7 + 1)]
    hours = [[cell.get((w, h), (0, 0)) for w in weeks] for h in range(24)]
    by_clock = deflate([spread(x) for x in hours])
    in_week = defaultdict(list)
    for d, x in day.items():
        in_week[monday_of[d]].append(x)
    by_day = deflate([spread(x) for x in in_week.values()])
    starts, week_visits = Counter(v[0].date() for v in visits), Counter(monday(v[0].date()) for v in visits)

    def one(on: set, hit: set) -> dict:
        """A camera's or a spot's own share, with its weeks as blocks."""
        w = defaultdict(lambda: [0, 0])
        for h in on:
            x = w[monday_of[h.date()]]
            x[0] += h in hit
            x[1] += 1
        return {"watched_hours": len(on), "hit_hours": len(on & hit), **rate(len(on & hit), len(on), MIN_HOURS, deflate([spread(list(w.values()))]))}

    order = sorted(sel, key=lambda c: names[c].lower())
    shots, dark, newest = defaultdict(set), defaultdict(set), {}
    for t, c, _, pid, light in mine:
        shots[c].add(pid)
        if light == "Night":
            dark[c].add(pid)
        newest[c] = max(t, newest.get(c, t))
    saw = Counter(c for v in visits for c in v[2])
    cams = [{"camera": c, "name": names[c], "property_id": cp[c], "photos": len(shots[c]), **one(own.get(c, set()), hits_of[c]), "visits": saw[c],
             "photos_per_visit": round(len(shots[c]) / saw[c], 1) if saw[c] else None,
             "night_pct": odds.share(len(dark[c]), len(shots[c])) if shots[c] else None,
             "last_seen": newest[c].strftime(ISO) if c in newest else None} for c in order]
    groups = defaultdict(list)
    for c in order:
        groups[vkey[c]].append(c)
    at_spot = Counter(k for v in visits for k in {vkey[c] for c in v[2]})
    spots = [{"key": k, "name": coverage.spot_name(names[c] for c in cs), "cameras": cs, "visits": at_spot[k],
              **one(set().union(*(own.get(c, set()) for c in cs)), set().union(*(hits_of[c] for c in cs)))} for k, cs in groups.items()]

    n_weeks, across = sum(x[1] >= MIN_HOURS for x in week.values()), sum(len(v[2]) > 1 for v in visits)
    clocked = [(sum(x[0] for x in xs), sum(x[1] for x in xs)) for xs in hours]
    span = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    return {
        "from": first.isoformat(), "to": last.isoformat(), "animal": animal, "name": name,
        "animals": [{"key": k, "name": defs[k][0], "visits": len(v)} for k, v in all_runs.items() if v or k == animal],
        "outcome": OUTCOME.format(ONE.get(animal, name.lower())), "range_note": RANGE_NOTE,
        "clock": [{"hour": h, "hit": k, "watched": n, **rate(k, n, MIN_HOUR, by_clock)} for h, (k, n) in enumerate(clocked)],
        "heatmap": [{"start": w.isoformat(), "hits": [hours[h][i][0] for h in range(24)], "watched": [hours[h][i][1] for h in range(24)]}
                    for i, w in enumerate(weeks)],
        "days": [{"date": d.isoformat(), "visits": starts[d], "hit_hours": x[0], "watched_hours": x[1]} for d in span for x in [day.get(d, (0, 0))]],
        "weeks": [{"start": w.isoformat(), "visits": week_visits[w], "hit_hours": x[0], "watched_hours": x[1], **rate(*x, MIN_HOURS, by_day)}
                  for w in weeks for x in [week.get(w, (0, 0))]],
        "sample": {"watched_hours": len(watched), "hit_hours": len(hits), "visits": len(visits), "days": len(day), "confidence": _confidence(n_weeks, len(visits)),
                   "text": f"{_n(len(visits), 'visit')} in {_n(len(watched), 'hour')} a camera watched, on {_n(len(day), 'day')}." if watched
                   else "No camera has watched yet."},
        "cameras": cams, "spots": spots, "changes": events.changes(con, sel, {cp[c] for c in sel}, cut),
        "encounters": {"single": len(visits) - across, "across": across, "text": _encounters(across, len(visits), len(sel))}}


def _encounters(across: int, n: int, cams: int) -> str:
    if not n:
        return "No visits yet."
    if cams < 2:
        return f"{_n(n, 'visit')} at one camera."
    if not across:
        return f"None of {_n(n, 'visit')} {'was' if n == 1 else 'were'} seen by more than one camera."
    return f"{across:,} of {_n(n, 'visit')} {'was' if across == 1 else 'were'} seen by more than one camera and count{'s' if across == 1 else ''} once."
