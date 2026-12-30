"""The browser web app: season statistics (a port of the DeerCam report), photos and settings.

Routes live under /web/api and need the admin token: in a header, or the cookie /web/api/login sets so that <img>
tags work. Share keys are refused here, except for /season and the two photo routes (access.SHARE_ROUTES). /season
gives a share key (the web app's shared view) only its own cameras, without anything admin-only (share_season).
The photo routes answer only a key the owner gave the opt-in photos scope (access.py): then only photos of the
cameras that key can see, with no person or vehicle spotted in them (share_photo), 403 for any other id. Photos are
served here and by the Gallery (gallery_web.py; the admin, and a Privileged key given it). Every photo and thumbnail is re-encoded
(render), so none carries the original file's hidden details (EXIF, GPS, maker notes, ICC profile).
Photo bytes are always read from the source by this server and passed through (never a link to the source itself), so
they show wherever the web app is opened, even when the source is only reachable from home.
"""
from __future__ import annotations

import asyncio
import gzip
import io
import json
import threading
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image, ImageOps
from pydantic import Field

from .body import Body
from . import (__version__, access, appsignin, astro, clock, db, devices, events, fcmodel, forecast, model_download, moments, pairing,
               photocache, places, views, weather)
from .models import DEER, LABELS, group_key, inside_crop
from .sources import pool

COOKIE = "chf_token"
# New token can't replace a token set in .env (it would come back at the next start)
ROTATE_ENV = "the access key is set in the server's settings (API_TOKEN in .env or the stack's environment variables): change it there, then restart the server"
ISO = "%Y-%m-%dT%H:%M:%S"
WEB_DIR = Path(__file__).parent / "webapp"
THUMB_PX = 360
FULL_PX = 1600
MIN_EXPOSURE_H = 24          # condition buckets with less camera time than this don't count as "best"
MAIN_GROUPS = ["deer_all", "buck", "doe", "fawn", "deer"]


class Login(Body):
    token: str = Field(..., max_length=200)


def token_of(authorization: str, x_api_token: str) -> str:
    """The key a request carries in its headers: X-API-Token, else Authorization when it is `Bearer <key>`. Any
    other Authorization (a proxy's HTTP Basic sign-in, a bare "Bearer") carries no key: '' then, and the sign-in
    cookie is used. The one place this is decided, for the sign-in check and for api.SameSiteOnly."""
    return x_api_token or (authorization[7:] if authorization.lower().startswith("bearer ") else "")


def header_token(request: Request) -> str:
    return token_of(request.headers.get("authorization", ""), request.headers.get("x-api-token", ""))


def request_token(request: Request) -> str:
    return header_token(request) or request.cookies.get(COOKIE, "")


# --------------------------------------------------------------------------- season statistics
INF = float("inf")
DAYS_AHEAD = 366        # how far past today the season's day table goes (a camera set a year ahead still fits)


def group_defs(labels_present: set[str]) -> dict[str, tuple[str, tuple[str, ...]]]:
    g = {"deer_all": ("All deer", DEER), "buck": ("Buck", ("buck",)), "doe": ("Doe", ("doe",)),
         "fawn": (LABELS["fawn"], ("fawn",)), "deer": (LABELS["deer"], ("deer",))}
    for lab in sorted(labels_present - set(DEER) - {"none"}):
        # a label named like a built-in group ("deer_all", "any") never takes its place: models.group_key
        g[group_key(lab)] = (LABELS.get(lab, lab.title()), (lab,))
    return {k: v for k, v in g.items() if set(v[1]) & labels_present}


def group_order(n: dict) -> list[str]:
    """The Season log's order of the animal groups with any (n: how many each has): the deer, then the others, most
    first, "Other animal" last."""
    return [g for g in MAIN_GROUPS if n.get(g)] + sorted(
        (g for g in n if g not in MAIN_GROUPS and n[g] and g != "other"), key=lambda g: -n[g]) + (["other"] if n.get("other") else [])


def checked(id_source: str) -> bool:
    return id_source not in ("model", "zero-shot")


# the web app's galleries (Buck visits, the rarer animals' visits) show a visit only if its best photo was checked by
# eye or the model is at least this sure of it
GALLERY_MIN_PROB = 0.75


def rank(r):
    """A visit's best photo: one checked by eye, then one the model is sure enough of for the galleries, then the
    highest score (label confidence times detector confidence). Without the middle step a visit whose top-scoring
    photo was a 70% guess was left out of the gallery even though another photo of it was 80%."""
    return checked(r["id_source"]), round(r["confidence"], 2) >= GALLERY_MIN_PROB, r["score"]   # as sent


def in_order(rows, zone) -> list[tuple]:
    """[(its exact moment, row)], oldest first. The moment is the stored one (moments.py) or, for a photo that has none yet (new, or its
    time was just corrected), worked out from its local time: never one kind compared with the other."""
    return sorted(((db.parse_ts(r["ts_utc"]) if r["ts_utc"] else moments.utc(db.parse_ts(r["ts"]), zone), r) for r in rows), key=lambda x: (x[0], x[1]["ts"]))


def group_log(sightings, labs, gap: timedelta, when: dict | None = None, spots: dict | None = None) -> list[list]:
    """Visits of one animal group: runs of its sightings no more than gap apart (any camera), or at another camera within the
    walk there (fcmodel.across: the forecast counts the same way; spots: camera -> (lat, lon)).
    Each: [start, end, most at once, cameras, best photo id, its confidence, its id source, its camera temp, how many
    photos are counted in it].
    The best photo is a hand-checked one if there is any, else the best of the gallery-sure ones (rank).
    sightings: rows in order, or in_order()'s (moment, row) pairs, whose gaps are measured between the exact moments.
    when: stored time -> parsed, shared by the calls for every group (each time is parsed once, not once a group)."""
    out, cur = [], None
    when = {} if when is None else when
    for x in sightings:
        u, r = x if type(x) is tuple else (None, x)
        if r["label"] not in labs:
            continue
        ts = r["ts"]
        t = when.get(ts)
        if t is None:
            t = when[ts] = db.parse_ts(ts)
        u = u or t
        if cur is None or u - cur["last_at"] > gap and not any(
                k != r["camera"] and u - at <= fcmodel.across(gap, (spots or {}).get(k), (spots or {}).get(r["camera"])) for k, at in cur["last"].items()):
            if cur:
                out.append(cur)
            cur = {"start": t, "end": t, "per_photo": Counter(), "cams": set(), "last": {}, "last_at": u, "best": None, "rank": None}
        cur["end"] = t
        cur["per_photo"][r["photo_id"]] += r["count"]
        cur["cams"].add(r["camera"])
        cur["last"][r["camera"]] = cur["last_at"] = u
        rk = rank(r)
        if cur["best"] is None or rk > cur["rank"]:
            cur["best"], cur["rank"] = r, rk
    if cur:
        out.append(cur)
    return [[v["start"].strftime(ISO), v["end"].strftime(ISO), max(v["per_photo"].values()),
             ",".join(sorted(v["cams"])), v["best"]["photo_id"], round(v["best"]["confidence"], 2),
             v["best"]["id_source"], v["best"]["temp_f"], len(v["per_photo"])] for v in out]


def visit_card(con, ts: str, rows, gap_minutes: int, zone) -> dict | None:
    """The Season log visit a photo is in, as a "Wrong animal?" on its card names it: {"group", "start", "end", "cameras",
    "photos"}. rows: the photo's sightings. None: it's the only photo, or its animals have cards of their own (a doe and a
    turkey), so there's no one visit."""
    labels = {r["label"] for r in rows}
    if not labels or len(labels) > 1 and not labels <= set(DEER):
        return None
    group = "deer_all" if len(labels) > 1 else group_key(next(iter(labels)))
    seen = [r for r in con.execute(
        "SELECT s.photo_id, s.ts, s.camera, s.label, s.count, s.confidence, s.score, s.id_source, p.temp_f, p.ts_utc FROM sightings s "
        "JOIN photos p USING (photo_id) JOIN cameras c ON c.camera = s.camera, (SELECT property_id, start_ts, end_ts FROM visits WHERE visit_id = ?) v "
        "WHERE c.property_id = v.property_id AND s.ts BETWEEN strftime('%Y-%m-%dT%H:%M:%S', v.start_ts, '-3 hours') AND strftime('%Y-%m-%dT%H:%M:%S', v.end_ts, '+3 hours') "
        "ORDER BY s.ts", (rows[0]["visit_id"],)) if db.usable_ts(r["ts"])]
    v = next((v for v in group_log(in_order(seen, zone), set(DEER) if len(labels) > 1 else labels, timedelta(minutes=gap_minutes), spots=fcmodel.camera_spots(con))
              if v[0] <= ts <= v[1]), None)
    return {"group": group, "start": v[0], "end": v[1], "cameras": v[3].split(","), "photos": v[8]} if v and v[8] > 1 else None


def season(con, s, cameras=None) -> dict:
    """Season statistics for a camera selection (None: every camera). Weather, sun times and the feeder are the
    first selected property's (the only one, usually); `week` and `feeders` have every selected property's."""
    zone = s.zone
    cp = places.camera_props(con)
    sel = set(cp) if cameras is None else set(cameras) & set(cp)
    pids = sorted({cp[c] for c in sel}) or [places.DEFAULT_PROPERTY]
    # the first property the forecast has hours for (one with photos): a camera that never sent a photo, on a
    # property without a location, mustn't leave the week grid without weather
    focus = places.place_of(con, s, (places.photo_properties(con, sel) or pids)[0])
    # a photo time that can't be used (empty, not a time, a year no camera has: data from before the checks that
    # keep those out, db.usable_ts) is left out of the report, never an error page
    photos = [r for r in con.execute(forecast.PHOTOS_SQL) if r["camera"] in sel and db.usable_ts(r["ts"])]
    cams = [dict(r) for r in con.execute("SELECT camera, name, note, clock, offset_hours, property_id, lat, lon, "
                                         "facing, fov, range_m, is_default FROM cameras ORDER BY name")]
    spots = {c["camera"]: (c["lat"], c["lon"]) for c in cams if c["lat"] is not None and c["lon"] is not None}
    vs = views.summary(con)        # which cameras watch the same spot (the owner's only: share_season leaves it out)
    for c in cams:
        c["default"] = bool(c.pop("is_default"))
        c["view"] = vs["cameras"][c["camera"]]["view"]
    feeders = {r["property_id"]: {"property_id": r["property_id"], "enabled": bool(r["enabled"]), "since": r["since"],
                                  "times": json.loads(r["times"]), "seconds": r["seconds"]}
               for r in con.execute("SELECT property_id, enabled, since, times, seconds FROM feeders")
               if r["property_id"] in pids}
    allp = places.places(con, s)
    props = [{"property_id": q.property_id, "name": q.name, "location_set": q.has_location,
              "own_location": q.own_location} for q in allp.values()]
    today = clock.now(zone).date()
    base = {"version": __version__, "tz": s.tz, "cameras": cams, "properties": props, "views": vs,
            "feeder": feeders.get(focus.property_id), "feeders": feeders,
            # the coming week at each selected property (sun times, daily weather) for the week grid's tabs
            "week": {q: day_info(con, s, {}, today, today + timedelta(days=7), allp[q]) for q in pids},
            "selection": {"all": cameras is None, "cameras": sorted(sel), "properties": pids},
            "visit_gap_minutes": s.visit_gap_minutes,       # as a share key gets it: a fix shows at once with it
            "focus_property": focus.property_id,
            # weather and sun times need a location at every selected property (its own, or the server default)
            "location_set": not (missing := places.missing_locations(con, s, sel)),
            "properties_without_location": missing,
            "groups": [], "names": {"any": "Any animal"}, "log": {}, "days": {}, "people": [], "summary": [], "tod": {},
            "first": None, "last": None, "newest": None, "season_start": None, "tiles": {"photos": len(photos)},
            # photos dated in the future (a wrong camera clock): in the log, left out of Patterns, and said there
            "future_note": db.future_note([r for r in db.future_photos(con, zone) if r["camera"] in sel])}
    if not photos:
        base["days"] = day_info(con, s, {}, today, today + timedelta(days=7), focus)
        return base
    P = [(db.parse_ts(r["ts"]), r) for r in photos]
    first, last = P[0][0].date(), P[-1][0].date()
    # "this season" (the tiles, Patterns, the log's Whole season) starts here; the log and the calendar have every photo
    cut = db.future_cutoff(zone)
    newest = next((t.date() for t, r in reversed(P) if r["ts"] <= cut), None)    # not one from a wrong clock
    since = fcmodel.season_start(s, newest or today)
    base.update(first=first.isoformat(), last=last.isoformat(), newest=newest and newest.isoformat(), season_start=since.isoformat())
    base["tiles"]["photos"] = sum(t.date() >= since and r["ts"] <= cut for t, r in P)

    # camera coverage: hours inside stretches with photos at least every 72 h, on any camera
    by_cam = defaultdict(list)
    for t, r in P:
        by_cam[r["camera"]].append(t)
    evs = events.of_cameras(con, cut)                     # hours a camera was logged as off aren't watched hours
    ran = lambda c, ts: events.without(forecast.active_hours(ts, zone), events.outages(evs.get(c, ()), ts), ts)
    act = sorted(set().union(*(ran(c, ts) for c, ts in by_cam.items())))
    cov = Counter(h.date() for h in act)
    if photos[-1]["ts"] > cut:
        act = sorted(set().union(*(ran(c, [t for t in ts if t.strftime(ISO) <= cut]) for c, ts in by_cam.items())))
    act = [h for h in act if h.date() >= since]           # Patterns: this season, nothing dated in the future
    season_days = {h.date() for h in act}
    hour_days = defaultdict(set)
    for h in act:
        hour_days[h.hour].add(h.date())

    # people: person detections an hour or more apart, plus logged visits to the spot
    people, lastp = [], None
    for t, r in P:
        if r["persons"]:
            if lastp is None or t - lastp >= timedelta(hours=1):
                people.append(t)
            lastp = t
    people += [t for t in (db.visit_time(r[0]) for r in con.execute(events.TRIPS_SQL)
                           if r[1] in pids) if t is not None]          # a junk stored time is skipped
    base["people"] = sorted(t.strftime(ISO) for t in people)

    # per-hour conditions for "best light / temp / moon"
    rec = weather.recorded(con, focus.point)

    def hour_temp(h):
        """The hour's temperature from the stored weather only. Never the camera's own thermometer: it's read only
        when a photo is taken, so the hours "the cameras ran" at a temperature would be just the hours with a
        photo, and the band where the wind set the camera off least would win (as in the model: fcmodel._temp)."""
        w = rec.get(h)
        return w["temp_f"] if w and w.get("temp_f") is not None else None

    hour_light = {h: astro.light(h + timedelta(minutes=30), focus.lat, focus.lon, zone, not 6 <= h.hour < 18)
                  for h in act}
    hour_band = {h: forecast.temp_band(hour_temp(h)) for h in act}
    ex_light, ex_temp = Counter(hour_light.values()), Counter(b for b in hour_band.values() if b)
    ex_moon = Counter(astro.moon_bucket(d) for d in season_days)

    sightings = [r for r in con.execute("SELECT s.photo_id, s.ts, s.camera, s.label, s.count, s.confidence, "
                                        "s.score, s.id_source, s.light, p.temp_f, p.ts_utc FROM sightings s "
                                        "JOIN photos p USING (photo_id) ORDER BY s.ts")
                 if r["camera"] in sel and db.usable_ts(r["ts"])]
    present = {r["label"] for r in sightings}
    defs = group_defs(present)
    gap = timedelta(minutes=s.visit_gap_minutes)
    # visits never span properties: group each property's sightings on their own, then merge by start time. A
    # camera that watches the same spot as a camera on another property (views.py) makes copies of that property's
    # visits: in a view with both, the copies are dropped, so the spot's deer count once
    sh = views.shared(con, sel)
    by_prop = {q: in_order([r for r in sightings if cp[r["camera"]] == q], zone) for q in pids}
    # where each label's sightings are in its property's list: a group's log reads only its own labels' sightings,
    # in the same order (by position), instead of every sighting once per group
    at = {q: defaultdict(list) for q in pids}
    for q, rs in by_prop.items():
        for i, (_, r) in enumerate(rs):
            at[q][r["label"]].append(i)
    when: dict = {}

    def only(q, labs):
        pos = [at[q][lab] for lab in labs if lab in at[q]]
        rs = by_prop[q]
        return [rs[i] for i in (pos[0] if len(pos) == 1 else sorted(i for p in pos for i in p))]

    def log_of(labs):
        vs = [(q, v) for q in by_prop for v in group_log(only(q, labs), labs, gap, when, spots)]
        if sh:
            drop = views.copies([(db.parse_ts(v[0]), db.parse_ts(v[1]), v[3].split(",")) for _, v in vs],
                                [q for q, _ in vs], sh, gap)
            vs = [x for i, x in enumerate(vs) if i not in drop]
        return sorted((v for _, v in vs), key=lambda v: v[0])
    logs = {g: log_of(labs) for g, (_, labs) in defs.items()}
    first_light = {}
    for r in sightings:
        first_light.setdefault((r["ts"], r["label"]), r["light"])
    order = group_order({g: len(vs) for g, vs in logs.items()})
    base.update(groups=order, names={**base["names"], **{g: defs[g][0] for g in order}}, log={g: logs[g] for g in order})

    def best(counter, exposure, per, min_exp):
        rates = [(counter[k] / exposure[k] * per, k) for k in exposure if exposure[k] >= min_exp and counter[k]]
        return max(rates)[1] if rates else None

    for g in order:
        vs = [v for v in logs[g] if since.isoformat() <= v[0] <= cut]
        starts = [db.parse_ts(v[0]) for v in vs]
        # visits a day that start in each hour (as the season log counts visits), over the days the cameras ran then
        hn = Counter(t.hour for t in starts)
        tod = [round(hn[h] / len(hour_days[h]), 3) if hour_days[h] else 0 for h in range(24)]
        base["tod"][g] = tod
        if not vs:                               # only in an earlier season, or dated in the future
            continue
        bh = max(range(24), key=lambda h: tod[h] + tod[(h + 1) % 24])
        c_light, c_temp, c_moon = Counter(), Counter(), Counter()
        for t, v in zip(starts, vs):
            hk = t.replace(minute=0, second=0)
            labs = defs[g][1]
            c_light[next((first_light[(v[0], lab)] for lab in labs if (v[0], lab) in first_light),
                         hour_light.get(hk, "Day"))] += 1
            if hour_band.get(hk):
                c_temp[hour_band[hk]] += 1
            c_moon[astro.moon_bucket(t.date())] += 1
        days_seen = len({t.date() for t in starts})
        base["summary"].append({
            "group": g, "name": defs[g][0], "visits": len(vs), "days_seen": days_seen,
            "per_day": round(len(vs) / max(1, len(season_days)), 3), "most": max(v[2] for v in vs),
            "best_2h": [bh, (bh + 2) % 24], "best_light": best(c_light, ex_light, 24, MIN_EXPOSURE_H),
            "best_temp": best(c_temp, ex_temp, 24, MIN_EXPOSURE_H), "best_moon": best(c_moon, ex_moon, 1, 1),
            "last": vs[-1][0]})
    # no stored weather for any hour the cameras ran: no best temperature, and the reason in plain words
    base["temp_note"] = (None if ex_temp or not base["summary"] else
                         "No best temperature: it needs the weather for the hours your cameras ran, and none is "
                         "stored. Set the location and turn the weather on in Settings → Location & time.")
    # visits of any animal, counted the way the log counts them (cameras that watch the same spot: once)
    n = lambda vs: sum(since.isoformat() <= v[0] <= cut for v in vs)
    base["tiles"].update(visits=n(log_of(set(present))), camera_days=len(season_days),
                         **{g: n(logs.get(g, [])) for g in ("deer_all", "buck", "doe")})
    # the day table runs a week past the newest photo, and never more than DAYS_AHEAD past today: a camera whose
    # clock is years ahead doesn't make the answer years long (its visits stay in the log; those days just have no
    # weather or sun times, which the pages take as "not known")
    ahead = today + timedelta(days=DAYS_AHEAD)
    base["days"] = day_info(con, s, cov, first if first <= ahead else today, min(max(last, today), ahead)
                            + timedelta(days=7), focus)
    return base


def json_body(data) -> bytes:
    """data as FastAPI sends a plain dict, without its jsonable_encoder pass over every value (most of the time of
    a big answer: 115 ms of the season's 2.6 MB). data holds JSON values only (str, int, float, bool, None, lists,
    tuples and dicts), so the bytes are the same."""
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


PLACE = ("lat", "lon", "facing", "fov", "range_m")      # a camera's place, as Camera places shares it


def share_season(con, p: access.Principal, full: dict, today: date, gap_minutes: int, cut: str = "9999") -> dict:
    """What a share key gets of the season statistics (full: season() for a selection inside the key's cameras).
    Built afresh, never by editing full (it's cached for the admin too). Only the key's cameras and their
    properties; no notes, clocks, offsets, property locations, server version or missing-location names, and no camera
    locations without the places scope;
    no people at the camera (person detections and logged trips) ever. The history (log, patterns, coverage,
    newest photo) only with the activity scope; without it, just what the week's forecast needs (sun times, daily
    weather, the feeder's drop times). A visit's photo, and how many it has, only with the photos scope, and only from
    the photos this key may open (shown_photos: its cameras, nothing with a person or a vehicle in it): the best of
    those, or None when there are none (open_visits). The total of photos counts the same ones (open_total). How a
    sighting was labeled says only "checked" (by eye) or "model", never the label head behind it."""
    allowed = p.allowed(con)
    # where the cameras are: only a Privileged key with Camera places
    keep = ("camera", "name", "property_id", *(PLACE if p.can("places") else ()))
    cams = [{k: c[k] for k in keep} for c in full["cameras"]
            if allowed is None or c["camera"] in allowed]
    mine = {c["property_id"] for c in cams}
    sel = full["selection"]
    shown = [c for c in sel["cameras"] if allowed is None or c in allowed]
    pids = [q for q in sel["properties"] if q in mine]
    out = {"tz": full["tz"], "cameras": cams,
           "properties": [{"property_id": q["property_id"], "name": q["name"], "location_set": q["location_set"]}
                          for q in full["properties"] if q["property_id"] in mine],
           "feeder": full["feeder"] if full["focus_property"] in pids else None,
           "feeders": {q: v for q, v in full["feeders"].items() if q in pids},
           "week": {q: v for q, v in full["week"].items() if q in pids},
           "selection": {"all": sel["all"] and allowed is None, "cameras": shown, "properties": pids},
           "focus_property": full["focus_property"] if full["focus_property"] in pids else (pids or [None])[0],
           "location_set": full["location_set"], "properties_without_location": [], "people": [],
           "visit_gap_minutes": gap_minutes,
           "groups": [], "names": {"any": "Any animal"}, "log": {}, "summary": [], "tod": {}, "first": None,
           "last": None, "newest": None, "season_start": None, "tiles": {}}
    if not p.can("activity"):
        t = today.isoformat()
        out["days"] = {d: [0, *v[1:]] for d, v in full["days"].items() if d >= t}
        return out
    log = full["log"]
    # a visit's photo and how many it has: only with the photos scope, and only the ones this key may open (one held back
    # for a person in it isn't even counted). Without it a row has no photo and ends before the count, as it always did
    seen = open_visits(con, p, shown) if p.can("photos") else None
    coarse = lambda src: "checked" if checked(src) else "model"
    out.update({k: full[k] for k in ("groups", "names", "summary", "tod", "first", "last", "newest", "season_start", "tiles", "days")})
    out["tiles"] = {k: v for k, v in full["tiles"].items() if k != "photos"}
    if not p.patterns:
        out["summary"], out["tod"] = [], {}
    if seen:
        out["tiles"]["photos"] = open_total(con, p, shown, full["season_start"], cut) if full["season_start"] else 0
    row = lambda g, v: seen(g, v) if seen else [None, *v[5:8]]
    out["log"] = {g: [[*v[:4], x[0], x[1], coarse(x[2]), *x[3:]] for v in vs for x in [row(g, v)]] for g, vs in log.items()}
    return out


def open_visits(con, p: access.Principal, cameras):
    """seen(group, visit): a season log visit's photo as this caller may see it: [best photo id, its confidence, its id
    source, its camera temp, how many of the visit's photos the caller may open] (shown_photos). The best one is picked
    as group_log picks it, among those photos only. No photo of it to open: no id and no count, the visit stays."""
    at = defaultdict(list)                                   # (camera, label) -> [(ts, photo id, sighting)], by time
    for i in range(0, len(cameras), 500):
        part = cameras[i:i + 500]
        for r in con.execute("SELECT s.camera, s.label, s.ts, s.photo_id, s.confidence, s.score, s.id_source, p.temp_f "
                             "FROM sightings s JOIN photos p USING (photo_id) WHERE s.camera IN "
                             f"({','.join('?' * len(part))}) ORDER BY s.ts, s.photo_id", part):
            at[r["camera"], r["label"]].append((r["ts"], r["photo_id"], r))
    mine = shown_photos(con, p, [x[1] for xs in at.values() for x in xs]) or set()
    defs = group_defs({lab for _, lab in at})

    def seen(g: str, v) -> list:
        got, best, top = set(), None, None
        for cam in v[3].split(","):
            for lab in defs[g][1] if g in defs else ():
                xs = at.get((cam, lab), ())
                for _, pid, r in xs[bisect_left(xs, (v[0],)):bisect_right(xs, (v[1], INF))]:
                    if pid not in mine:
                        continue
                    got.add(pid)
                    rk = rank(r)
                    if best is None or rk > top or (rk == top and pid == v[4]):
                        best, top = r, rk
        if best is None:
            return [None, v[5], v[6], v[7], None]
        if v[4] in mine:                                     # the visit's own: as the owner sees it
            return [*v[4:8], len(got)]
        return [best["photo_id"], round(best["confidence"], 2), best["id_source"], best["temp_f"], len(got)]
    return seen


def open_total(con, p: access.Principal, cameras, since: str, cut: str) -> int:
    """How many photos of these cameras since this day, none dated in the future (cut), the share key may open."""
    n, (sql, args) = 0, open_photo(p)
    for i in range(0, len(cameras), 500):
        part = cameras[i:i + 500]
        n += sum(db.usable_ts(r["ts"]) for r in con.execute(
            f"SELECT p.ts FROM photos p WHERE p.camera IN ({','.join('?' * len(part))}) AND p.ts >= ? AND p.ts <= ? AND {sql}",
            (*part, since, cut, *args)))
    return n


def day_info(con, s, cov, first: date, last: date, place) -> dict:
    """Per day at place: [camera hours, max temp, min temp, max wind, rain, mean cloud, sunrise, sunset, moon phase]."""
    wx = defaultdict(list)
    for r in con.execute("SELECT ts, temp_f, wind_mph, precip_in, cloud_pct FROM weather_hourly WHERE point = ? "
                         "AND ts >= ? UNION ALL SELECT ts, temp_f, wind_mph, precip_in, cloud_pct FROM weather_forecast "
                         "WHERE point = ? AND ts >= ?", (place.point, first.isoformat(), place.point, first.isoformat())):
        wx[r["ts"][:10]].append(r)
    out = {}
    d = first
    while d <= last:
        k = d.isoformat()
        rows = wx.get(k, [])
        temps = [r["temp_f"] for r in rows if r["temp_f"] is not None]
        winds = [r["wind_mph"] for r in rows if r["wind_mph"] is not None]
        rain = [r["precip_in"] for r in rows if r["precip_in"] is not None]
        cloud = [r["cloud_pct"] for r in rows if r["cloud_pct"] is not None]
        rise = sset = None
        if place.has_location:
            r0, r1 = astro.sun_times(d, place.lat, place.lon, s.zone)
            rise, sset = r0.strftime("%H:%M"), r1.strftime("%H:%M")
        out[k] = [cov.get(d, 0), round(max(temps)) if temps else None, round(min(temps)) if temps else None,
                  round(max(winds)) if winds else None, round(sum(rain), 2) if rain else None,
                  round(sum(cloud) / len(cloud)) if cloud else None, rise, sset, astro.moon_phase(d)]
        d += timedelta(days=1)
    return out


# --------------------------------------------------------------------------- photos
class Unavailable(Exception):
    """The photo is in the database but can't be shown: the source isn't connected or failed, or the file is gone
    or unreadable. kind and reason come from photocache.classify (no secrets)."""
    def __init__(self, kind: str, reason: str):
        super().__init__(reason)
        self.kind, self.reason = kind, reason


def photo_row(con, pid: int):
    """(path, size, best animal box or None, storage id) of a processed photo; 404 for an unknown one."""
    row = con.execute("SELECT path, size, source_id FROM photos WHERE photo_id = ? AND status = 'done'",
                      (pid,)).fetchone()
    if row is None:
        raise HTTPException(404, "no such photo")
    det = con.execute("SELECT x, y, w, h FROM detections WHERE photo_id = ? AND cat = 'animal' "
                      "ORDER BY conf DESC LIMIT 1", (pid,)).fetchone()
    return row["path"], row["size"], tuple(det) if det else None, row["source_id"]


# A photo with a person or a vehicle spotted in it is never sent to a share key (people's pictures, number plates).
HIDDEN_CATS = ("person", "vehicle")
HIDE_CONF = 0.3          # lower than the person count's 0.5 (pipeline.PERSON_CONF): when unsure, it's held back


# a photo (photos p) a share key with photos may open: read, and with no person or vehicle in it, nor one the owner said
# shows a person or a vehicle ("Wrong animal?", corrections.py). Its camera is checked apart (Principal.allowed)
_CATS = ",".join("?" * len(HIDDEN_CATS))
OPEN_PHOTO = ("p.status = 'done' AND p.persons = 0 AND NOT EXISTS (SELECT 1 FROM detections d WHERE d.photo_id = p.photo_id "
              f"AND d.cat IN ({_CATS}) AND d.conf >= ?) AND NOT EXISTS (SELECT 1 FROM user_labels u WHERE "
              f"u.photo_id = p.photo_id AND u.counted IN ({_CATS}))")
OPEN_ARGS = (*HIDDEN_CATS, HIDE_CONF, *HIDDEN_CATS)


def open_photo(p: access.Principal) -> tuple[str, tuple]:
    """(condition on photos p, its values) for the photos this caller may open, whatever their camera: a share key's
    are without people and vehicles, unless the owner checked those on that Privileged key."""
    return (OPEN_PHOTO, OPEN_ARGS) if p.held_back else ("p.status = 'done'", ())


# the others: the photos with a person or a vehicle in them, by the same rule
PEOPLE_PHOTO = (f"NOT ({OPEN_PHOTO})", OPEN_ARGS)


def shown_photos(con, p: access.Principal, ids) -> set[int] | None:
    """Of these photo ids, the ones this caller may open. None: a caller without photos (it gets no photo ids at
    all). The admin may open every one; a share key only those of its cameras, by open_photo."""
    if not (p.can("photos") or p.can("gallery")):
        return None
    ids = sorted({i for i in ids if i is not None})
    if p.admin or not ids:
        return set(ids)
    allowed, out, (sql, args) = p.allowed(con), set(), open_photo(p)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in con.execute(
                f"SELECT p.photo_id, p.camera FROM photos p WHERE p.photo_id IN ({','.join('?' * len(part))}) "
                f"AND {sql}", (*part, *args)):
            if allowed is None or r["camera"] in allowed:
                out.add(r["photo_id"])
    return out


NOT_YOURS = "this share key can't see that photo"


def share_photo(con, p: access.Principal, pid) -> None:
    """403, with nothing about the photo, unless this caller may open photo pid. Run by the central guard
    (api.share_gate) and again by the photo routes themselves."""
    if p is None or p.admin:
        return
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        raise HTTPException(403, NOT_YOURS) from None
    if pid not in (shown_photos(con, p, [pid]) or set()):
        raise HTTPException(403, NOT_YOURS)


def load_photo(source, path: str) -> Image.Image:
    """The photo, read from the source and turned upright; Unavailable (the reason without secrets) when it can't be."""
    try:
        raw = source.read(path)
    except pool.Cancelled:
        raise                                    # the browser left: not the source's fault
    except Exception as e:
        raise Unavailable(*photocache.classify(source, e)) from None
    try:
        return ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    except Exception:
        raise Unavailable(photocache.UNREADABLE, "a photo file couldn't be read as an image") from None


def render(source, path: str, box, size: int, crop: bool) -> bytes:
    """The photo, read from the source by this server (never linked to directly), as a JPEG of at most size px.
    Always re-encoded from the pixels alone: no EXIF, GPS, maker notes, comments or ICC profile from the original
    file reach the browser (Pillow's save writes only what it's given)."""
    im = load_photo(source, path)
    if crop:
        if box:
            im = inside_crop(im, box, pad=0.35)   # kept inside the photo: no black bands at the edges
        else:
            side = min(im.size)
            im = im.crop(((im.width - side) // 2, (im.height - side) // 2,
                          (im.width + side) // 2, (im.height + side) // 2))
    im.thumbnail((size, size))
    im.info = {}                                 # Pillow would write the original's JPEG comment back out
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82)
    return buf.getvalue()


# --------------------------------------------------------------------------- photo fetches, off the API's threads
# Photo and thumbnail reads wait on the photo source (seconds a photo on a slow NAS), so they run on these threads
# of their own, never the threadpool the other routes share: a page of 28 thumbnails can't hold up the rest of the
# web app. How many are read from the source at once is up to the source (sources/pool.py Gate).
PHOTO_THREADS = 16
_photo_threads = ThreadPoolExecutor(PHOTO_THREADS, thread_name_prefix="photo")
DISCONNECT_CHECK = 0.5          # seconds between looks at whether the browser is still there


class Gone(Exception):
    """The browser went away (it left the page) before its photo was read."""


async def off_loop(request: Request, fn, *args, threads: ThreadPoolExecutor | None = None, level: int = pool.INTERACTIVE):
    """fn(*args) on the photo threads, as a page read (first in the source's queue). Not started, or dropped
    while still queued, when the browser has gone away: then Gone. threads, level: other threads, another place in
    the source's queue (gallery_web.py)."""
    if await request.is_disconnected():
        raise Gone()
    ev = threading.Event()

    def run():
        with pool.reading_as(level, ev):
            return fn(*args)
    fut = asyncio.get_running_loop().run_in_executor(threads or _photo_threads, run)
    try:
        while True:
            done, _ = await asyncio.wait({fut}, timeout=DISCONNECT_CHECK)
            if done:
                try:
                    return fut.result()
                except pool.Cancelled:
                    raise Gone() from None
            if await request.is_disconnected():
                raise Gone()
    except BaseException:
        ev.set()                  # a read still waiting for its turn is dropped; one already reading finishes
        fut.cancel()
        raise


def gone() -> Response:
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


# --------------------------------------------------------------------------- routes
def router(service, admin, resolve, photos, anyone, signins=None) -> APIRouter:
    """admin: the dependency that lets only the admin token through. resolve(token) -> access.Principal | None.
    signins: the app sign-ins (appsignin.AppSignin), ended by Sign out too.
    photos: the admin token, or a share key with the photos scope (api.scope("photos")). anyone: any valid token.
    Every route here is admin-only but the two photo routes, which also check the photo against the share key
    (share_photo), and /season, which gives a share key only share_season's part of it."""
    s = service.settings
    r = APIRouter(prefix="/web/api", tags=["web app"])
    # data: selection key -> season stats, for one fingerprint; body: (selection key, zipped) -> the admin's
    # answer as sent (json_body, gzipped when the browser takes it)
    cache = {"key": None, "data": {}, "body": {}}
    lock = threading.Lock()
    thumbs = photocache.cache_dir(s.data_dir)
    photocache.drop_old(s.data_dir)         # id-named thumbnails from before v0.1.8 could show the wrong photo
    trouble = getattr(service, "photo_trouble", None)
    if trouble is None:
        trouble = service.photo_trouble = photocache.PhotoTrouble()

    def fingerprint(c):
        return (tuple(c.execute("SELECT count(*), max(sighting_id) FROM sightings").fetchone()),
                tuple(c.execute("SELECT count(*), max(processed_at) FROM photos WHERE status = 'done'").fetchone()),
                tuple(c.execute("SELECT count(*), max(refill_id) FROM refills").fetchone()),
                # the owner's labels ("Wrong animal?" and Undo): a person they marked changes the people log
                tuple(c.execute("SELECT count(*), max(correction_id), max(undone_at) FROM corrections").fetchone()),
                tuple(c.execute("SELECT count(*), max(labeled_at) FROM user_labels").fetchone()),
                c.execute("SELECT group_concat(camera || name || note || clock || offset_hours || property_id || '|' "
                          "|| ifnull(lat, '') || ',' || ifnull(lon, '') || ',' || ifnull(facing, '') || ',' "
                          "|| ifnull(fov, '') || ',' || ifnull(range_m, '') || ',' || ifnull(view_group, '') || ',' || is_default) "
                          "FROM cameras").fetchone()[0],
                c.execute("SELECT group_concat(property_id || name || ifnull(lat, '') || ifnull(lon, '')) "
                          "FROM properties").fetchone()[0],
                c.execute("SELECT group_concat(property_id || enabled || ifnull(since, '') || times) "
                          "FROM feeders").fetchone()[0],
                (s.lat, s.lon, s.season_opener),
                c.execute("SELECT max(fetched_at) FROM weather_forecast").fetchone()[0],
                clock.now(s.zone).date())

    @r.post("/login")
    def login(body: Login, request: Request, response: Response):
        tok = body.token.strip()
        p = resolve(tok)
        if p is None and devices.looks_like_code(tok):
            # a pairing code (Add another device): this browser gets its own device key, in the cookie only
            try:
                with db.transaction(service.reader()) as c:   # the lock first: a busy database never uses up the code
                    try:
                        ok = service.pair_codes.redeem(tok)
                    except devices.RateLimited as e:
                        raise HTTPException(429, str(e), headers={"Retry-After": str(int(e.wait) + 1)})
                    if not ok:
                        raise HTTPException(400, devices.BAD_CODE)   # 400: the sign-in page shows these words
                    _, tok = devices.create(c, devices.device_label("Browser", request.headers.get("user-agent", "")),
                                            db.now_local(s.zone))
            except devices.TooMany as e:
                raise HTTPException(409, str(e))
            p = resolve(tok)
        if p is None:
            raise HTTPException(401, "wrong token")
        if not p.admin:
            # 403, not 401, and no cookie: a share key never signs in to the admin pages. The web app then opens
            # its read-only shared view (guest.js), which sends the key itself, only to the share routes.
            raise HTTPException(403, "That's a read-only share key: it opens the shared view, not the admin pages.")
        response.set_cookie(COOKIE, tok, max_age=365 * 86400, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", path="/")
        return {"ok": True}

    @r.post("/logout")
    def logout(request: Request, response: Response):
        # a browser added with a pairing code: signing out removes its device key too (nothing left in the list)
        tok = request.cookies.get(COOKIE, "")
        if tok.startswith(devices.PREFIX):
            dev = devices.lookup(service.reader(), tok)
            if dev is not None:
                with service.writer() as c:
                    devices.remove(c, dev)
        if signins is not None:
            signins.end(request.cookies.get(appsignin.COOKIE, ""))
        response.delete_cookie(COOKIE, path="/")
        response.delete_cookie(appsignin.COOKIE, path="/")
        return {"ok": True}

    @r.get("/season")
    def get_season(request: Request, cameras: str | None = None, properties: str | None = None,
                   p: access.Principal = Depends(anyone)):
        """The season statistics. The admin gets all of it; a share key (the web app's shared view) only its own
        cameras, filtered by share_season."""
        c = service.reader()
        try:
            sel = places.resolve(c, [x for x in (cameras or "").split(",") if x],
                                 [int(x) for x in (properties or "").split(",") if x], p.allowed(c))
        except ValueError:
            raise HTTPException(422, "properties are numbers, comma-separated")
        except LookupError as e:
            if not p.admin:          # a share key learns nothing about cameras it can't see, not even that they exist
                raise HTTPException(403, "this share key can't see that camera or property") from None
            raise HTTPException(404, str(e))
        except PermissionError:
            raise HTTPException(403, "this share key can't see that camera or property") from None
        # no cameras at all (a key whose cameras moved away) is not "every camera", whose key is ''
        key, sk = fingerprint(c), ("-none-" if sel == [] else places.selection_key(sel))
        with lock:
            if cache["key"] != key:
                cache.update(key=key, data={}, body={})
            if sk not in cache["data"]:
                cache["data"][sk] = season(c, s, sel)
            full = cache["data"][sk]
            zipped = p.admin and "gzip" in request.headers.get("accept-encoding", "")
            body = None
            if p.admin:           # a season of many photos is megabytes: encoded (and zipped) once, not every load
                key_ = (sk, zipped)
                if key_ not in cache["body"]:
                    raw = cache["body"].get((sk, False)) or json_body(full)
                    cache["body"][(sk, False)] = raw
                    if zipped:
                        cache["body"][key_] = gzip.compress(raw, compresslevel=6)
                body = cache["body"][key_]
        if body is not None:
            # api.Compress leaves an answer that says its encoding as it is, and adds its own Vary to any other
            return Response(body, media_type="application/json", headers={
                "Vary": "Accept-Encoding", "Content-Encoding": "gzip"} if zipped else None)
        return share_season(c, p, full, clock.now(s.zone).date(), s.visit_gap_minutes, db.future_cutoff(s.zone))

    def unavailable(px: int) -> Response:
        # 200 with an image body: every browser shows it in the <img>; the header tells scripts and tests apart
        return Response(photocache.placeholder(px), media_type="image/jpeg",
                        headers={"Cache-Control": "no-store", photocache.HEADER: "unavailable"})

    def fetch(path: str, box, px: int, crop: bool, sid: int | None = None) -> bytes | None:
        try:
            data = render(service.source_for(sid), path, box, px, crop)   # from the storage it's on
        except Unavailable as e:
            trouble.failed(e.kind, e.reason)
            return None
        trouble.ok()
        return data

    def make_thumb(path, box, name, sid=None) -> bytes | None:
        f = thumbs / f"{name}.jpg"
        with photocache.making(name):            # the same thumbnail asked for twice at once: one source read
            if f.exists():
                try:
                    return f.read_bytes()
                except OSError:
                    pass
            data = fetch(path, box, THUMB_PX, crop=True, sid=sid)
            if data is not None:
                photocache.store(s.data_dir, name, data)      # kept even if the browser left meanwhile
        return data

    # async, with the reads on their own threads (off_loop): the other routes are answered however many photos wait
    def viewer(pid: int, p: access.Principal = Depends(photos)) -> access.Principal:
        share_photo(service.reader(), p, pid)
        return p

    def cache_hdr(p: access.Principal) -> dict:
        # a share key's photos aren't kept by the browser: a revoked key sees none, even ones it saw before
        return {"Cache-Control": "private, max-age=86400" if p.admin else "no-store"}

    @r.get("/photos/{pid}/thumb")
    async def thumb(pid: int, request: Request, p: access.Principal = Depends(viewer)):
        path, size, box, sid = photo_row(service.reader(), pid)
        # named after what it shows, never the id alone: ids are reused after a restore or merge (photocache)
        name = photocache.key(service.spec_for(sid), path, size, box, THUMB_PX)
        f = thumbs / f"{name}.jpg"
        if f.exists():
            return FileResponse(f, media_type="image/jpeg", headers=cache_hdr(p))
        try:
            data = await off_loop(request, make_thumb, path, box, name, sid)
        except Gone:
            return gone()
        if data is None:
            return unavailable(THUMB_PX)
        return Response(data, media_type="image/jpeg", headers=cache_hdr(p))

    @r.get("/photos/{pid}")
    async def photo(pid: int, request: Request, p: access.Principal = Depends(viewer)):
        path, _, box, sid = photo_row(service.reader(), pid)
        try:
            data = await off_loop(request, fetch, path, box, FULL_PX, False, sid)
        except Gone:
            return gone()
        if data is None:
            return unavailable(FULL_PX // 2)
        return Response(data, media_type="image/jpeg", headers=cache_hdr(p))

    @r.post("/thumbs/warmup/cancel", dependencies=[Depends(admin)])
    def warmup_cancel():
        w = getattr(service, "warmer", None)
        return {"cancelled": bool(w and w.cancel())}

    @r.get("/photos/{pid}/info", dependencies=[Depends(admin)])
    def photo_info(pid: int):
        c = service.reader()
        p = c.execute("SELECT photo_id, path, camera, cam_time, ts, temp_f, ir, persons FROM photos "
                      "WHERE photo_id = ?", (pid,)).fetchone()
        if p is None:
            raise HTTPException(404, "no such photo")
        sights = [dict(x) for x in c.execute("SELECT label, count, confidence, id_source FROM sightings "
                                             "WHERE photo_id = ?", (pid,))]
        return {**dict(p), "sightings": sights}

    @r.get("/config")
    def config(who: access.Principal = Depends(admin)):
        models_dir = s.models_dir
        return {"tz": s.tz, "lat": None if s.lat is None else round(s.lat, 1),
                "lon": None if s.lon is None else round(s.lon, 1), "source": service.source.describe(),
                "poll_minutes": s.poll_minutes, "visit_gap_minutes": s.visit_gap_minutes,
                "min_animal_conf": s.min_animal_conf, "camera_clock": s.camera_clock,
                "weather_enabled": s.weather_enabled, "public_url": s.public_url,
                "models": model_download.visible(models_dir),
                "models_dir": str(models_dir), "version": __version__,
                # the CheapHunter app's own Server settings (an app session): no "Connect your phone" button there
                "in_app": bool(who.app)}

    @r.get("/pairing")
    def get_pairing(who: access.Principal = Depends(admin)):
        # the token is shown either way (it signs in browsers too); no QR code without a usable PUBLIC_URL. Never in
        # the CheapHunter app's Server settings (an app session, appsignin.py): no token, no QR code holding it.
        warning = pairing.url_warning(s.public_url)
        # why New token can't work here, said before it's pressed (rotate below refuses the same)
        blocked = ROTATE_ENV if s.api_token else None
        if who.keyless:      # the app's Server settings, or a device added with a pairing code: never the admin key
            return {"url": s.public_url, "token": None, "svg": None, "error": None, "warning": warning,
                    "in_app": who.app, "device": who.device is not None}
        try:
            p = pairing.payload(s)
        except pairing.PairingError as e:
            return {"url": s.public_url, "token": pairing.get_token(s), "svg": None, "error": str(e), "warning": None,
                    "rotate_blocked": blocked}
        return {**p, "svg": qr_svg(json.dumps(p, separators=(",", ":"))), "error": None, "warning": warning,
                "rotate_blocked": blocked}

    @r.post("/pairing/rotate")
    def rotate(request: Request, response: Response, who: access.Principal = Depends(admin)):
        if who.app:
            raise HTTPException(409, "Make a new access key in a browser: the app would lose its connection")
        if who.keyless:
            raise HTTPException(409, "Make a new access key where you're signed in with the admin access key")
        if s.api_token:
            raise HTTPException(409, ROTATE_ENV)
        tok = pairing.rotate_token(s)
        response.set_cookie(COOKIE, tok, max_age=365 * 86400, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", path="/")
        return {"ok": True}

    # Add another device (devices.py): a one-time pairing code, and the devices added that way
    @r.post("/pairing/code")
    def pairing_code(who: access.Principal = Depends(admin)):
        try:
            code = service.pair_codes.mint()
        except devices.RateLimited as e:
            raise HTTPException(429, str(e), headers={"Retry-After": str(int(e.wait) + 1)})
        svg = None
        if not pairing.url_problem(s.public_url):
            svg = qr_svg(json.dumps({"v": 1, "kind": "cheaphunter-forecast", "url": s.public_url, "code": code,
                                     "role": "admin"}, separators=(",", ":")))
        return JSONResponse({"code": code, "expires_in": devices.CODE_TTL, "url": s.public_url, "svg": svg},
                            headers={"Cache-Control": "no-store"})

    @r.delete("/pairing/code", dependencies=[Depends(admin)])
    def pairing_code_cancel():
        service.pair_codes.cancel()
        return {"ok": True}

    @r.get("/devices")
    def get_devices(who: access.Principal = Depends(admin)):
        """The devices added with a pairing code, and whether a code is waiting (the card closes it once used)."""
        rows = devices.list_devices(service.reader())
        for d in rows:
            d["this"] = d["device_id"] == who.device
        return {"devices": rows, "code_left": round(service.pair_codes.waiting())}

    @r.delete("/devices/{device_id}", dependencies=[Depends(admin)])
    def remove_device(device_id: int):
        with service.writer() as c:
            if not devices.remove(c, device_id):
                raise HTTPException(404, "no such device")
        return {"ok": True}

    return r


def qr_svg(text: str) -> str:
    import qrcode
    import qrcode.image.svg
    img = qrcode.make(text, image_factory=qrcode.image.svg.SvgPathImage, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode()
