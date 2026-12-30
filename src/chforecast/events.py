"""What the owner logged about a camera or a feeder ("I was at a camera", the feeder's settings), and what it means for
the hours a camera ran.

Photos alone can't say why a camera went quiet: a dead battery and a card still in the camera look the same. A logged
visit of one of these kinds (refills.kind) settles it:

    off        it had stopped: a dead battery, a full card, switched off
    on         it works again
    removed    taken down
    installed  put up
    moved      another spot, height or aim: its hours count as before, but it may see more or less than it did
    signal     a cellular camera stopped sending: what it takes meanwhile may still come
    awaiting   its card is still in it: what it took since its last photo here isn't in yet

From off (or removed, or signal) to the next on (or installed), or to its next photo when neither is logged, the camera
wasn't watching, or nobody knows what it saw: those hours are unknown, never "no deer". Another camera on the same ground
still covers them. A card is awaited until a photo taken after that comes in, or one of the first four is logged.

One more kind is about the feeder, not a camera: feeder (fixed or serviced). It's a trip there, like a refill.
"""
from __future__ import annotations

import json
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta

from . import db

STOPS, STARTS = ("off", "removed"), ("on", "installed")
SIGNAL, AWAITING, FEEDER = "signal", "awaiting", "feeder"
KINDS = (*STOPS, *STARTS, "moved", AWAITING, SIGNAL)           # each is about one camera
NOT_TRIPS = ("off", SIGNAL, AWAITING)        # nobody was at the spot for these: not "people were there"
TRIPS_SQL = f"SELECT ts, property_id FROM refills WHERE kind NOT IN {NOT_TRIPS}"
MINUTE = timedelta(minutes=1)
SETTLE_DAYS = 14                             # after a move, a new camera or a changed feeder: said beside the forecast
WORDS = {"off": "stopped working", "on": "works again", "removed": "was taken down", "installed": "was put up",
         "moved": "was moved or aimed differently", SIGNAL: "lost its signal", AWAITING: "still had its card in it"}


def of_cameras(con, cut: str | None = None) -> dict[str, list[tuple[datetime, str]]]:
    """camera -> [(when, kind)], oldest first. Not one dated after cut (a typo'd year: it hasn't happened)."""
    out = defaultdict(list)
    q = ",".join("?" * len(KINDS))
    for ts, cam, kind in con.execute(f"SELECT ts, camera, kind FROM refills WHERE camera IS NOT NULL AND kind IN ({q})", KINDS):
        t = db.visit_time(ts)
        if t is not None and (cut is None or t <= db.parse_ts(cut)):
            out[cam].append((t, kind))
    return {c: sorted(v) for c, v in out.items()}


def awaiting(evs, times: list[datetime]) -> datetime | None:
    """Since when (the time logged) one camera's card is still awaited, by its events and its photo times (both sorted). None:
    it isn't. A photo taken after that ends it (not one in the very minute it was logged for), and so does the next stop or start."""
    since = None
    for t, kind in evs:
        if kind == AWAITING:
            since = since or (t if not times or times[-1] < t + MINUTE else None)
        elif kind in STOPS or kind in STARTS:
            since = None
    return since


def stretches(evs, times: list[datetime], end: datetime | None = None, slack: timedelta = timedelta(0)) -> list[tuple[datetime, datetime | None, str]]:
    """[(from, to, why)] a camera wasn't watching, or what it saw isn't known: why "off" (or taken down), "signal" or "card".
    From its events and its photo times (both sorted). to None: still not. The time logged is rarely to the minute: with end (now)
    and slack, a camera silent for longer than slack whose last photo came within slack after it was logged as stopped has been
    off since that photo."""
    out, open_ = [], None
    silent = times[-1] if times and end is not None and end - times[-1] > slack else None

    def photo(a):          # a photo ends one too: it was running then, whatever the log says (not one in the very minute it was logged for)
        i = bisect_left(times, a + MINUTE)
        return times[i] if i < len(times) else None

    def close(to):
        a, why = open_
        got = photo(a)
        to = min((x for x in (to, got) if x is not None), default=None)
        if to is None or to > a:
            out.append((a, to, why))
    for t, kind in evs:
        why = "off" if kind in STOPS else "signal" if kind == SIGNAL else None
        if why and silent is not None and t < silent <= t + slack:
            t = silent
        if open_ is not None:
            got = photo(open_[0])
            if kind in STARTS or (got is not None and got <= t) or (why == "off" and open_[1] == "signal"):
                close(t)
                open_ = None
        if why and open_ is None:
            open_ = (t, why)
    if open_ is not None:
        close(None)
    card = awaiting(evs, times)
    if card is not None:
        out.append((min(card, times[-1]) if times else card, None, "card"))
    return out


def outages(evs, times: list[datetime], end: datetime | None = None, slack: timedelta = timedelta(0)) -> list[tuple[datetime, datetime | None]]:
    """stretches() without the why."""
    return [(a, b) for a, b, _ in stretches(evs, times, end, slack)]


def without(hours: list[datetime], outs, times=()) -> list[datetime]:
    """The hours of a camera less those that lie wholly in an outage. times: its photos; an hour with one in it always stays."""
    if not outs:
        return hours
    hour = timedelta(hours=1)
    return [h for h in hours if not any(a <= h and (b is None or h + hour <= b) for a, b, *_ in outs)
            or (times and (i := bisect_left(times, h)) < len(times) and times[i] < h + hour)]


def log_feeder(con, property_id: int, now: str, before: bool = False) -> None:
    """Keep the feeder's settings as they are now, when they differ from the last ones kept. In the caller's
    transaction, before a change and after it, so the first change keeps what was there too.
    before: it's how it was until now, so the first time it's dated by its own start, or "" (not known)."""
    cur = con.execute("SELECT enabled, since, times, seconds FROM feeders WHERE property_id = ?", (property_id,)).fetchone()
    last = con.execute("SELECT enabled, since, times, seconds FROM feeder_log WHERE property_id = ? ORDER BY log_id DESC LIMIT 1",
                       (property_id,)).fetchone()
    if cur is None or (last is None and not cur["enabled"] and cur["since"] is None) or (last is not None and tuple(last) == tuple(cur)):
        return
    if before and last is None:
        now = f"{cur['since'][:10]}T00:00:00" if cur["since"] else ""
    con.execute("INSERT INTO feeder_log (property_id, changed_at, enabled, since, times, seconds) VALUES (?, ?, ?, ?, ?, ?)",
                (property_id, now, *cur))


def feeder_began(since, changed_at, off: datetime | None) -> datetime | None:
    """When a feeder switched on began: the start the owner gave, unless that's from before it was last switched off (the form sends the old
    date back when it's switched on again): then when that was done."""
    began, done = (db.visit_time(x) if x else None for x in (since, changed_at))
    return began if began and (off is None or began > off) else done or began


def _feeder_changes(con, pids) -> list[tuple[datetime, str, int, str]]:
    """[(when, kind, property, text)] from the feeder's settings as they were kept, and from the ones of today where none were."""
    rows = defaultdict(list)
    for pid, at, on, since, times, secs in con.execute(
            "SELECT property_id, changed_at, enabled, since, times, seconds FROM feeder_log ORDER BY log_id"):
        rows[pid].append((at, on, since, times, secs))
    for pid, on, since, times, secs in con.execute("SELECT property_id, enabled, since, times, seconds FROM feeders WHERE enabled = 1"):
        if pid not in rows:
            rows[pid].append(("", on, since, times, secs))
    out = []
    for pid in sorted(set(rows) & set(pids)):
        was, start, off = None, None, None                   # start: where in out it was last started (its date can be corrected later)
        for at, on, since, times, secs in rows[pid]:
            t = db.visit_time(at)                 # "": how it was before the first change kept, since when isn't known
            began = db.visit_time(since[:10]) if on and since else None
            if on and not (was and was[0]):
                start = None
                first = min((x for x in (began, t) if x), default=None) if off is None else feeder_began(since and since[:10], at, off)
                if first:
                    start = len(out)
                    out.append((first, "feeder_on", pid, "The feeder was started"))
            elif on:
                if since != was[1] and began and start is not None and (off is None or began > off):
                    out[start] = (began, *out[start][1:])
                if t and (times, secs) != was[2:]:
                    out.append((t, "feeder_times", pid, f"The feeder’s times were changed{_at(times)}" if times != was[2]
                                else "How long the feeder runs was changed"))
            elif was and was[0] and t:
                off = t
                out.append((t, "feeder_off", pid, "The feeder was turned off"))
            was = (on, since, times, secs)
    return out


def _at(times) -> str:
    try:
        got = [f"{datetime.strptime(x, '%H:%M'):%-I:%M %p}" for x in json.loads(times)]
    except (ValueError, TypeError):
        return ""
    return " to " + ", ".join(got) if got else ""


def changes(con, sel, pids, cut: str) -> list[dict]:
    """What changed at the cameras sel and the feeders of the properties pids, oldest first: [{"date", "kind", "camera", "name",
    "property_id", "text"}]. For the owner: it names cameras. Not one dated after cut."""
    cams = {r[0]: (r[1] or r[0], r[2]) for r in con.execute("SELECT camera, name, property_id FROM cameras")}
    got = [(t, kind, c, *cams[c], f"{cams[c][0]} {WORDS[kind]}") for c, evs in of_cameras(con, cut).items() if c in sel and c in cams
           for t, kind in evs]
    got += [(t, kind, None, None, pid, text) for t, kind, pid, text in _feeder_changes(con, pids)]
    for ts, pid, cam in con.execute("SELECT ts, property_id, camera FROM refills WHERE kind = ?", (FEEDER,)):
        t = db.visit_time(ts)
        if t is not None and pid in pids:
            got.append((t, FEEDER, cam, cams[cam][0] if cam in cams else None, pid, "The feeder was fixed or serviced"))
    last = db.parse_ts(cut)
    return [{"date": t.isoformat(timespec="seconds"), "kind": kind, "camera": c, "name": name, "property_id": pid, "text": text}
            for t, kind, c, name, pid, text in sorted((x for x in got if x[0] <= last), key=lambda x: (x[0], x[1], x[2] or "", x[4]))]
