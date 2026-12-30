"""Which hours each camera, and each piece of ground, was watched, and how it's known: for the owner's "Cameras and
accuracy" screen (GET /api/v1/coverage). The same hours the forecast learns from (fcmodel.gather).

A camera's silence is never read as "no deer" past ACTIVE_GAP_H: a gap is off (the owner logged it), waiting for a card or
a signal (logged too), or unknown. Cameras that watch the same spot (views.py) cover for each other: the ground was watched
while any of them ran.

Also how reliable each camera has been, how its photos get here and how long they take. A photo got here when the server
first queued it (photos.queued_at), or when it was read (processed_at) where that's earlier or all there is: a photo read again years later didn't come
late. Both are the server's local time; the imports table is in UTC.
"""
from __future__ import annotations

import json
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta

import numpy as np

from . import clock, db, events, fcmodel as M, places, views

ISO = "%Y-%m-%dT%H:%M:%S"
HOUR = timedelta(hours=1)
STATES = ("running", "waiting", "signal", "quiet", "off", "removed", "none")
DELAY_DAYS, MIN_DELAYS = 28, 5               # how long photos take: from the ones that got here in the last 4 weeks, at least this many
LIVE_H, BATCH_H = 3, 72                      # 9 in 10 photos here within 3 hours: live. Half of them later than 3 days: in batches
IMPORTS = 10                                 # the newest imports listed for each camera
READ_LAG, BATCH_GAP = timedelta(hours=1), timedelta(minutes=30)      # a photo is queued within this after its import; arrivals closer than that are one batch


def runs(hours) -> list[list[datetime]]:
    """Hours in a row as [from, to)."""
    out: list[list[datetime]] = []
    for h in sorted(hours):
        if out and out[-1][1] == h:
            out[-1][1] = h + HOUR
        else:
            out.append([h, h + HOUR])
    return out


def _span(a, b) -> dict:
    return {"start": a.strftime(ISO), "end": b.strftime(ISO), "hours": int((b - a) / HOUR)}


def _why(outs, a: datetime, b: datetime) -> str:
    """Why nothing is known about a to b: "card", "off" or "signal" as logged, else "unknown"."""
    got = {why for x, y, why in outs if x < b and (y is None or y > a)}
    return next((w for w in ("card", "off", "signal") if w in got), "unknown")


def _gaps(segs, why, end: datetime) -> list[dict]:
    """The stretches between the running ones, up to end. why(from, to): _why."""
    out = []
    for (_, a), b in zip(segs, [s[0] for s in segs[1:]] + [end]):
        w = why(a, b)
        # nothing since the last photo is a gap only once it's been silent too long, or was logged
        if b - a >= HOUR and (w != "unknown" or b != end or b - a > timedelta(hours=M.ACTIVE_GAP_H)):
            out.append({**_span(a, b), "why": w})
    return out


def _state(last, now, evs, outs, awaited, card: bool) -> tuple[str, str]:
    if awaited is not None:
        return "waiting", f"Waiting for its card, as you logged {_day(awaited)}"
    if last is None:
        return "none", "No photos yet"
    if outs and outs[-1][1] is None:
        a, _, why = outs[-1]
        if why == "signal":
            return "signal", f"No signal since {_day(a)}, as you logged: photos may still come"
        kind = next(k for t, k in reversed(evs) if k in events.STOPS)
        return ("removed", f"Taken down {_day(a)}") if kind == "removed" else ("off", f"Off since {_day(a)}, as you logged")
    quiet = now - last
    if quiet <= timedelta(hours=M.ACTIVE_GAP_H):
        return "running", "Sending photos"
    if card and quiet <= timedelta(days=M.PENDING_DAYS):
        return "waiting", f"Nothing since {_day(last)}: photos may still be on its card"
    return "quiet", f"Nothing since {_day(last)}: it may be off, or nothing came by"


def _day(t: datetime) -> str:
    return f"{t:%b} {t.day}"


def _local(v, zone) -> datetime | None:
    """A stored time as the server's local time: one with an offset (the imports') moved there, one without as it is."""
    try:
        t = datetime.fromisoformat(v)
        return t.astimezone(zone).replace(tzinfo=None) if t.tzinfo else t
    except (TypeError, ValueError, OverflowError):
        return None


def _delays(ts, got, now: datetime, zone) -> tuple[float | None, float | None]:
    """(median, 90th percentile) hours from a photo's time to the server getting it, for those that came in the last DELAY_DAYS.
    Photos taken before the camera's first ones got here are left out: that was everything it had taken until then, brought in at once."""
    came = [g for g in got if g is not None]
    if not came:
        return None, None
    first, since = min(came), now - timedelta(days=DELAY_DAYS)
    # real hours, also over a clock change; a camera's clock a little ahead: none, not less than none
    late = [max(0.0, g.replace(tzinfo=zone).timestamp() - t.replace(tzinfo=zone).timestamp()) / 3600
            for t, g in zip(ts, got) if g is not None and since <= g and t > first]
    if len(late) < MIN_DELAYS:
        return None, None
    return tuple(round(float(x), 1) for x in np.quantile(late, (0.5, 0.9)))


def _said(source: str, n: int, skipped: int) -> str:
    if not n and skipped:
        return f"Nothing new: {'the 1 photo was' if skipped == 1 else f'all {skipped:,} photos were'} already here"
    return f"{n:,} photo{'' if n == 1 else 's'} " + {"sd": "from a card", "upload": "uploaded", "sftp": "sent over SFTP"}.get(source, "from the photo folder")


def _imports(rows, sent, ts, got) -> list[dict]:
    """The newest IMPORTS ways photos of one camera came in. rows: its own finished imports, sent: the SFTP ones (they
    don't say the camera), both [(from, to, source, photos, skipped)] oldest first. What came outside all of those was read from
    the photo folder ("sync"): arrivals close together are one."""
    out = [{"at": b, "photos": n, "skipped": k, "source": src, "first": None, "last": None} for _, b, src, n, k in rows]
    starts, sent_starts = [x[0] for x in rows], [x[0] for x in sent]
    batch = None
    for g, t in sorted(((g, t) for g, t in zip(got, ts) if g is not None), reverse=True):       # newest first
        i = bisect_right(starts, g) - 1
        if i >= 0 and g <= rows[i][1] + READ_LAG:
            x = out[i]
        else:
            j = bisect_right(sent_starts, g) - 1
            key = j if j >= 0 and g <= sent[j][1] + READ_LAG else None
            if batch is None or batch[0] != key or (key is None and batch[1] - g > BATCH_GAP):
                if len(out) - len(rows) >= IMPORTS:
                    break
                batch = [key, g, {"at": g if key is None else sent[key][1], "photos": 0, "skipped": 0, "source": "sync" if key is None else "sftp",
                                  "first": None, "last": None}]
                out.append(batch[2])
            batch[1], x = g, batch[2]
            x["photos"] += 1
        x["first"], x["last"] = min(t, x["first"] or t), max(t, x["last"] or t)
    out.sort(key=lambda x: x["at"], reverse=True)
    iso = lambda t: t and t.strftime(ISO)
    return [{**x, "at": iso(x["at"]), "first": iso(x["first"]), "last": iso(x["last"]), "text": _said(x["source"], x["photos"], x["skipped"])}
            for x in out[:IMPORTS]]


def _reliability(ts, hours, gaps, end, now, delays) -> dict:
    month = max(ts[0].replace(minute=0, second=0), now - timedelta(days=30)) if ts else now
    whole = (end - month) / HOUR
    return {"outages": len(gaps), "off_hours": sum(g["hours"] for g in gaps if g["why"] == "off"),
            "unknown_hours": sum(g["hours"] for g in gaps if g["why"] != "off"), "longest_gap_hours": max((g["hours"] for g in gaps), default=None),
            "photos_per_day": round(24 * len(ts) / len(hours), 1) if len(hours) >= 24 else None,
            "last_30d_pct": min(100, round(100 * sum(month <= h < end for h in hours) / whole)) if whole >= 1 else None,
            "delay_hours": delays[0], "delay_p90_hours": delays[1]}


def _delivery(delays, cards: bool, uploads: bool) -> str:
    """live, late or batches (cards: most of its photos came on SD cards; uploads: or were uploaded, where a phone passing on a
    cellular camera's photos right away isn't a batch), or unknown."""
    half, most = delays
    if most is not None and most <= LIVE_H:
        return "live"
    if cards or (uploads and (half is None or half > LIVE_H)) or (half is not None and half > BATCH_H):
        return "batches"
    return "unknown" if half is None else "late"


def _spots(cams, own, outs, ends, now) -> list[dict]:
    """The places watched: the cameras of each same-spot group together, and every other camera by itself."""
    groups = defaultdict(list)
    for c in cams:
        groups[c["group"]].append(c)
    out = []
    for key, mine in groups.items():
        ids = [c["camera"] for c in mine]
        hours = set().union(*(own[c] for c in ids))
        segs = runs(hours)
        end = max((ends[c] for c in ids if own[c]), default=now)
        whole = max(1, int((end - segs[0][0]) / HOUR)) if segs else 0

        def why(a, b):                            # said only when it's the same for all of them
            got = {_why(outs[c], a, b) for c in ids if own[c]}
            return got.pop() if len(got) == 1 else "unknown"
        best = min(mine, key=lambda c: STATES.index(c["state"]))
        home = max(mine, key=lambda c: (c["photos"], -c["property_id"]))
        out.append({"key": key, "name": spot_name(c["name"] for c in mine), "property_id": home["property_id"], "cameras": ids, "hours": len(hours),
                    "covered_pct": min(100, round(100 * len(hours) / whole)) if whole else None, "bridged_hours": _bridged(mine, own, hours),
                    "last_photo": max((c["last_photo"] for c in mine if c["last_photo"]), default=None),
                    "last_received": max((c["last_received"] for c in mine if c["last_received"]), default=None), "state": best["state"],
                    "state_text": best["state_text"] if len(mine) == 1 or best["state"] in ("running", "none") else f"{best['name']}: {best['state_text']}",
                    "segments": [_span(a, b) for a, b in segs], "gaps": _gaps(segs, why, max(end, now)) if segs else []})
    return out


def spot_name(names) -> str:
    """"Creek", "Creek and Ridge", "Creek, Oak and Ridge"."""
    ns = list(names)
    return ns[0] if len(ns) == 1 else ", ".join(ns[:-1]) + " and " + ns[-1]


def build(con, s, sel=None) -> dict:
    """Every camera's and every property's coverage, from the first photo to now."""
    now = clock.now(s.zone).replace(tzinfo=None, microsecond=0)
    cut = db.future_cutoff(s.zone)
    cp = places.camera_props(con)
    sel = set(cp) if sel is None else set(sel) & set(cp)
    pls, evs = places.places(con, s), events.of_cameras(con, cut)
    vkey = views.counting_keys(con, sel)
    times, got = defaultdict(list), defaultdict(list)
    for cam, ts, at, queued in con.execute(f"SELECT camera, ts, processed_at, queued_at FROM photos WHERE status = 'done' AND {db.TS_OK} AND ts <= ? "
                                   "ORDER BY ts", (cut,)):
        if cam in sel:
            times[cam].append(db.parse_ts(ts))
            a, q = _local(at, s.zone), _local(queued, s.zone)
            got[cam].append(min(a, q) if a and q else a or q)
    seen = defaultdict(set)
    for cam, ts in con.execute(f"SELECT camera, ts FROM sightings WHERE {db.TS_OK} AND ts <= ?", (cut,)):
        if cam in sel:
            seen[cam].add(db.parse_ts(ts[:13] + ":00:00"))
    cards = {r[0] for r in con.execute("SELECT DISTINCT camera FROM imports WHERE camera IS NOT NULL AND source IN ('sd', 'upload')")}
    done, sent, by_hand, on_card = defaultdict(list), [], defaultdict(int), defaultdict(int)
    for cam, src, n, skipped, a, b in con.execute("SELECT camera, source, files_done, files_skipped, started_at, finished_at FROM imports WHERE state = 'done'"):
        a, b = _local(a, s.zone), _local(b, s.zone)
        if cam is not None and src in ("sd", "upload"):
            by_hand[cam] += n or 0
            on_card[cam] += (n or 0) * (src == "sd")
        if a and (cam is not None or src == "sftp"):
            (sent if cam is None else done[cam]).append((a, max(a, b or a), src, n or 0, skipped or 0))
    sent.sort()
    names = {r[0]: r[1] or r[0] for r in con.execute("SELECT camera, name FROM cameras")}
    cams, own, outs_of, ends = [], {}, {}, {}
    for c in sorted(sel, key=lambda c: names[c].lower()):
        ts, ev = times.get(c, []), evs.get(c, [])
        outs = outs_of[c] = events.stretches(ev, ts, now, timedelta(hours=M.ACTIVE_GAP_H))
        hours = own[c] = events.without(M.active_hours(ts, s.zone), outs, ts)
        segs = runs(hours)
        state, words = _state(ts[-1] if ts else None, now, ev, outs, events.awaiting(ev, ts), c in cards)
        # from the first photo to now, or to the day it was taken down
        end = ends[c] = (max(outs[-1][0], segs[-1][1] if segs else outs[-1][0]) if state == "removed" else segs[-1][1] if state == "running" and segs else now)
        whole = max(1, int((end - segs[0][0]) / HOUR)) if segs else 0
        hit = seen[c].intersection(hours)
        gaps = _gaps(segs, lambda a, b: _why(outs, a, b), max(end, now)) if segs else []
        delays, came = _delays(ts, got[c], now, s.zone), _imports(sorted(done[c]), sent, ts, got[c])
        latest = max((g for g in got[c] if g), default=None)
        cams.append({
            "camera": c, "name": names[c], "property_id": cp[c], "group": vkey.get(c, c), "state": state, "state_text": words,
            "photos": len(ts), "first_photo": ts[0].strftime(ISO) if ts else None, "last_photo": ts[-1].strftime(ISO) if ts else None,
            "last_received": latest and latest.strftime(ISO), "hours": len(hours), "covered_pct": min(100, round(100 * len(hours) / whole)) if whole else None,
            "animal_hours": len(hit), "segments": [_span(a, b) for a, b in segs],
            "gaps": gaps, "events": [{"ts": t.strftime(ISO), "kind": k} for t, k in ev],
            "reliability": _reliability(ts, hours, gaps, end, now, delays), "delivery": _delivery(delays, 0 < len(ts) <= 2 * on_card[c], 0 < len(ts) <= 2 * by_hand[c]),
            "last_import": {k: came[0][k] for k in ("at", "photos", "skipped", "source", "text")} if came else None,
            "imports": [{k: x[k] for k in ("at", "photos", "source", "text", "first", "last")} for x in came]})
    sites = []
    for pid in sorted({cp[c] for c in sel}):
        mine = [c for c in cams if c["property_id"] == pid]
        hours = set().union(*(own[c["camera"]] for c in mine))
        if not hours:
            continue
        segs = runs(hours)
        end = max(datetime.fromisoformat(c["last_photo"]) for c in mine if c["last_photo"])
        whole = max(1, int((now - segs[0][0]) / HOUR))
        groups = {c["group"] for c in mine}
        sites.append({"property_id": pid, "name": pls[pid].name, "cameras": [c["camera"] for c in mine], "spots": len(groups),
                      "hours": len(hours), "covered_pct": min(100, round(100 * len(hours) / whole)), "through": end.strftime(ISO),
                      "bridged_hours": _bridged(mine, own, hours), "segments": [_span(a, b) for a, b in segs],
                      "gaps": _gaps(segs, lambda a, b: "unknown", now)})
    feeders = [{"property_id": r["property_id"], "changed_at": r["changed_at"], "enabled": bool(r["enabled"]), "since": r["since"],
                "times": r["times"], "seconds": r["seconds"]}
               for r in con.execute("SELECT * FROM feeder_log ORDER BY log_id DESC LIMIT 100") if r["property_id"] in {x["property_id"] for x in sites}]
    logged = {f["property_id"] for f in feeders}
    feeders += [{"property_id": r["property_id"], "changed_at": None, "enabled": True, "since": r["since"], "times": r["times"], "seconds": r["seconds"]}
                for r in con.execute("SELECT * FROM feeders WHERE enabled = 1") if r["property_id"] not in logged]
    for f in feeders:
        try:
            f["times"] = json.loads(f["times"])
        except (ValueError, TypeError):
            f["times"] = []
    first = min((c["segments"][0]["start"] for c in cams if c["segments"]), default=None)
    return {"from": first, "to": now.strftime(ISO), "gap_hours": M.ACTIVE_GAP_H, "cameras": cams, "properties": sites, "feeders": feeders,
            "spots": _spots(cams, own, outs_of, ends, now), "changes": events.changes(con, sel, {cp[c] for c in sel}, cut)}


def _bridged(mine, own, hours) -> int:
    """Hours the busiest camera didn't watch but another one did."""
    if len(mine) < 2:
        return 0
    main = max(mine, key=lambda c: c["hours"])
    on = set(own[main["camera"]])
    return sum(h not in on for h in hours)
